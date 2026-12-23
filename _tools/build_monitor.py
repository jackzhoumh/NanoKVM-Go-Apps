"""Builds the reproducible, audited single-application Monitor archive."""

import hashlib
import io
import json
import os
import tempfile
import zipfile
from pathlib import Path

if __package__:
    from _tools import app_archive, privacy_rules, shared_archive
else:
    import app_archive
    import privacy_rules
    import shared_archive

ROOT = Path(__file__).resolve().parents[1]
APP = ROOT / "monitor-go"
SCRIPT = "scripts/install.sh"
LOCK = json.loads((ROOT / "_tools/monitor_checksums.json").read_bytes())
FILES = (
    (
        "app.json",
        "main.py",
        "assets/glyphs.json",
        "assets/web/index.html",
        "assets/web/style.css",
        "assets/web/app.js",
        "assets/web/report.html",
        "assets/web/report.js",
        SCRIPT,
        *LOCK,
        *(
            f"monitor/{name}.py"
            for name in (
                "__init__",
                "collect",
                "remote",
                "mobile",
                "records",
                "askpass",
                "ssh_identity",
                "info",
                "install",
                "network",
                "probe",
                "rules",
                "screen",
                "server",
                "setup",
                "store",
                "web",
            )
        ),
    )
    + shared_archive.FILES
    + shared_archive.SCHEDULE
)


# One reviewed set. A hand-edited Cargo.lock must not be packaged with
# executables or notices from the previous dependency graph.
NATIVE_REVIEW = (
    "6a4e690b859efdb1a3f96df9f6af2089c375f33cb77c91bd0f1c3706f299c0b6"
)


def native_fingerprint(app: Path) -> str:
    """Bind the build inputs, both deployed binaries and the notice set."""
    inputs = [
        "native/Cargo.lock",
        "native/Cargo.toml",
        "native/idevice/Cargo.toml",
        "assets/bin/ios-armv7",
        "assets/bin/ios-aarch64",
        "assets/NOTICES",
        *(
            p.relative_to(app).as_posix()
            for p in (app / "native/src").rglob("*.rs")
        ),
    ]
    digests = {}
    for leaf in inputs:
        path = app / leaf
        if path.resolve() != path or not path.is_file():
            raise ValueError("原生依赖核验文件缺失或存在链接")
        digests[leaf] = hashlib.sha256(path.read_bytes()).hexdigest()
    raw = json.dumps(digests, sort_keys=True, separators=(",", ":")).encode()
    return hashlib.sha256(raw).hexdigest()


def build() -> tuple[str, bytes]:
    """Returns the checked package name and bytes, rejecting untrusted input."""
    if native_fingerprint(APP) != NATIVE_REVIEW:
        raise ValueError("iOS 依赖锁、源码、程序与许可须一起复核")
    manifest, issues = privacy_rules.manifest_issues(
        (APP / "app.json").read_bytes(), APP.name
    )
    if (
        issues
        or manifest.get("post_script") != SCRIPT
        or manifest.get("name") != "Monitor"
        or manifest.get("category") != "tools"
        or manifest.get("version") != "1.0.0"
        or "env" in manifest
    ):
        raise ValueError("Monitor清单与交付规范不符")
    name = f"{APP.name}-{manifest['version']}.zip"
    raw = io.BytesIO()
    expanded = 0
    with zipfile.ZipFile(raw, "w") as archive:
        for leaf in sorted(FILES):
            path = shared_archive.source(APP, leaf)
            if path.resolve() != path or not path.is_file():
                raise ValueError("运行文件缺失或存在链接")
            data = path.read_bytes()
            if leaf in LOCK and hashlib.sha256(data).hexdigest() != LOCK[leaf]:
                raise ValueError("第三方原版文件校验失败")
            expanded += len(data)
            if expanded > 64 << 20:
                raise ValueError("展开大小超限")
            info = zipfile.ZipInfo(f"{APP.name}/{leaf}")
            info.create_system = 3
            info.external_attr = (
                0o100755
                if leaf == SCRIPT
                or leaf.startswith("assets/bin/")
                or leaf.endswith("/askpass.py")
                else 0o100644
            ) << 16
            archive.writestr(info, data, zipfile.ZIP_DEFLATED, compresslevel=9)
    raw.seek(0)
    shared_archive.verify(raw, APP)
    problems = app_archive.check(raw, name)
    if problems or len(raw.getvalue()) > 64 << 20:
        raise ValueError(sorted(problems) or "ZIP 超限")
    return name, raw.getvalue()


def main() -> None:
    """Publishes only the verified local ZIP to the ignored dist directory."""
    name, data = build()
    out = ROOT / "dist"
    out.mkdir(exist_ok=True)
    if out.resolve() != out:
        raise ValueError("发布目录不能为软链接")
    with tempfile.NamedTemporaryFile(dir=out, delete=False) as stream:
        temp = Path(stream.name)
        try:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
            os.replace(temp, out / name)
        finally:
            temp.unlink(missing_ok=True)
    shared_archive.report(out, APP, name)
    print(f"dist/{name} · {len(FILES)} 项 · ZIP {len(data)} B")
    print("SHA-256", hashlib.sha256(data).hexdigest())


if __name__ == "__main__":
    main()
