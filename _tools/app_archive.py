"""Read-only audit of single-application NanoKVM upload packages."""

from __future__ import annotations

import io
import lzma
import re
import stat
import struct
import zipfile
import zlib
from html.parser import HTMLParser
from typing import BinaryIO

if __package__:
    from _tools import privacy_rules
else:
    import privacy_rules


_VERSION = re.compile(r"\d+(?:\.\d+)*(?:[-+][a-zA-Z0-9.-]+)*")
_LOCAL_HEADER = struct.Struct("<4s5H3I2H")
_NON_RUNTIME = frozenset(
    {
        "tests",
        "test",
        "docs",
        "build",
        "dist",
        "tmp",
        "logs",
        "debug",
        "runtime",
        "staging",
        "__pycache__",
        "_sdk",
        "_tools",
        "appbase.py",
        "appbase.pyi",
    }
)
_UNWANTED = (
    ".log",
    ".tmp",
    ".bak",
    ".md",
    ".pyc",
    ".pyo",
    ".zip",
    ".tar",
    ".7z",
    ".rar",
    ".tgz",
    ".gz",
    ".bz2",
    ".xz",
    ".whl",
    ".part",
    ".dump",
    ".db",
    ".sqlite",
    ".sqlite3",
    "~",
)


def _has_metadata(stream: BinaryIO, item: zipfile.ZipInfo) -> bool:
    """Checks both ZIP headers. Local extra fields can differ from the index."""
    if item.comment or item.extra:
        return True
    if item.date_time != zipfile.ZipInfo().date_time:
        return True
    stream.seek(item.header_offset)
    header = _LOCAL_HEADER.unpack(stream.read(_LOCAL_HEADER.size))
    # The minimum DOS date encodes the first month and day with zero time.
    return header[4:6] != (0, (1 << 5) | 1) or header[-1] != 0


def _safe_entry(item: zipfile.ZipInfo) -> bool:
    """Rejects ambiguous names and links without extracting any entries."""
    name = item.orig_filename
    kind = stat.S_IFMT(item.external_attr >> 16)
    expected = stat.S_IFDIR if item.is_dir() else stat.S_IFREG
    return (
        kind in (0, expected)
        and name == item.filename
        and not item.flag_bits & 1
        and not any(char in name for char in "\\:\0")
        and all(
            part and not part.startswith(".")
            for part in name.removesuffix("/").split("/")
        )
    )


def _runtime_file(path: str, scripts: set[str]) -> bool:
    """Allows the manifest, runtime modules, resources and declared scripts."""
    parts = path.lower().split("/")
    if (
        _NON_RUNTIME.intersection(parts)
        or parts[-1].endswith(_UNWANTED)
        or ".local." in parts[-1]
    ):
        return False
    if path.startswith("scripts/"):
        return path in scripts
    return (
        path == "app.json"
        or path.endswith(".py")
        or path.startswith("assets/")
        or path in scripts
    )


def _check_layout(
    filename: str, app: str, files: set[str], manifest: dict
) -> set[str]:
    """Matches the package name and the runtime allowlist to the manifest."""
    problems = set()
    version = manifest.get("version")
    if not (
        isinstance(version, str)
        and _VERSION.fullmatch(version)
        and filename == f"{app}-{version}.zip"
    ):
        problems.add("按应用目录名和清单版本命名 ZIP")
    if not {"main.py", "app.json"}.issubset(files):
        problems.add("应用目录缺少 main.py 或 app.json")
    scripts = set()
    for key in ("icon", "pre_script", "post_script"):
        path = manifest.get(key, "")
        if path == "":
            continue
        if not isinstance(path, str) or path not in files:
            problems.add("请核对清单声明的图标和安装脚本路径")
        elif key != "icon":
            scripts.add(path)
    if any(not _runtime_file(path, scripts) for path in files):
        problems.add("仅打包运行模块、清单、应用资源和已声明的安装脚本")
    return problems


class _PageAssets(HTMLParser):
    """Collects the local entry points of a packaged Monitor page."""

    def __init__(self):
        super().__init__()
        self.resources = set()

    def handle_starttag(self, tag: str, attrs: list[tuple]) -> None:
        """Records scripts and linked stylesheets without loading them."""
        fields = dict(attrs)
        if tag == "script" or (
            tag == "link" and fields.get("rel") == "stylesheet"
        ):
            value = fields.get("src" if tag == "script" else "href") or ""
            self.resources.add(value.removeprefix("/"))


def _monitor_pages(package, files):
    # This contract is deliberately independent of the builder's allowlist.
    for page, script in (("index", "app"), ("report", "report")):
        path = f"assets/web/{page}.html"
        if path not in files:
            return {"Monitor 缺少管理页或采集页"}
        parser = _PageAssets()
        parser.feed(package.read("monitor-go/" + path).decode())
        parser.close()
        if not {script + ".js", "style.css"} <= parser.resources or any(
            "assets/web/" + name not in files for name in parser.resources
        ):
            return {"Monitor 网页依赖不完整"}
    return set()


def _inspect(
    stream: BinaryIO, package: zipfile.ZipFile, filename: str
) -> set[str]:
    """Streams entries, verifying CRCs and keeping only manifest metadata."""
    problems = set()
    seen = set()
    files = set()
    manifest = {}
    app = ""
    if package.comment:
        problems.add("清空 ZIP 归档注释")
    # zipfile tolerates arbitrary content around an otherwise valid archive.
    stream.seek(-22, io.SEEK_END)
    if stream.read(4) != b"PK\x05\x06":
        problems.add("清除 ZIP 尾部附加数据")
    for number, item in enumerate(package.infolist(), 1):
        if number == 1 and item.header_offset:
            problems.add("清除 ZIP 前置数据")
        if not _safe_entry(item) or item.filename in seen:
            problems.add("移除重复路径、非法路径、链接、加密或特殊条目")
            continue
        seen.add(item.filename)
        if _has_metadata(stream, item):
            problems.add("还原 ZIP 默认时间并清空注释和扩展属性")
        root, _, path = item.filename.partition("/")
        app = app or root
        if (
            root != app
            or not privacy_rules.APP_NAME.fullmatch(root)
            or (not path and not item.is_dir())
        ):
            problems.add("ZIP 必须仅含一个顶层应用目录")
        issues = privacy_rules.path_issues(item.filename)
        if item.is_dir():
            if item.file_size or _NON_RUNTIME.intersection(path.split("/")):
                problems.add("移除含数据或非运行目录的条目")
        else:
            files.add(path)
            with package.open(item) as source:
                if path == "app.json":
                    data = source.read()
                    manifest, errors = privacy_rules.manifest_issues(data, root)
                    issues.update(errors)
                    raw = io.BytesIO(data)
                    issues.update(privacy_rules.content_issues(raw))
                else:
                    issues.update(
                        privacy_rules.content_issues(source, item.filename)
                    )
        # Report the entry ordinal instead of potentially private path text.
        problems.update(f"条目 #{number}，{issue}" for issue in issues)
    problems.update(_check_layout(filename, app, files, manifest))
    if app == "monitor-go" and not problems:
        problems.update(_monitor_pages(package, files))
    return problems


def check(stream: BinaryIO, filename: str) -> set[str]:
    """Rejects unreadable or damaged packages without echoing exception data."""
    try:
        with zipfile.ZipFile(stream) as package:
            return _inspect(stream, package, filename)
    except (
        OSError,
        EOFError,
        RuntimeError,
        ValueError,
        struct.error,
        zipfile.BadZipFile,
        zlib.error,
        lzma.LZMAError,
    ):
        return {"ZIP 无法完整读取，请检查格式、压缩方法和校验值"}
