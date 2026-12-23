"""Reproducible AI Dashboard runtime and deterministic local packaging."""

from __future__ import annotations

import argparse
import hashlib
import io
import json
import os
import shutil
import subprocess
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
APP = ROOT / "ai-dashboard"
SCRIPT = "scripts/install.sh"
NAME = "ai-dashboard-1.0.0.zip"
LOCK = json.loads(
    Path(__file__).with_name("ai_dashboard_checksums.json").read_bytes()
)
SOURCES = (
    "main.py",
    "app.json",
    SCRIPT,
    "assets/web/app.js",
    "assets/web/index.html",
    "assets/web/style.css",
    *LOCK,
    *(
        f"dashboard/{k}.py"
        for k in (
            "__init__",
            "accounts",
            "account_ui",
            "quota_scope",
            "components",
            "desktop",
            "fees",
            "history",
            "history_export",
            "identity",
            "ledger",
            "monitoring",
            "info",
            "install",
            "network",
            "probe",
            "relay",
            "rules",
            "screen",
            "server",
            "setup",
            "store",
            "web",
        )
    ),
    *shared_archive.FILES,
)
NATIVE = ("assets/bin/relay-armv7",)
TARGET_DEVICE = "Go+"


def sha(data: bytes) -> str:
    """Returns a lowercase SHA-256 for opaque bytes."""
    return hashlib.sha256(data).hexdigest()


def runtime() -> dict[str, bytes]:
    """Loads the device Python and web allowlist, without generating a ZIP."""
    result = {}
    for leaf in SOURCES:
        path = shared_archive.source(APP, leaf)
        if path.resolve() != path or not path.is_file():
            raise ValueError("运行文件缺失或不是普通文件")
        data = path.read_bytes()
        if leaf in LOCK and sha(data) != LOCK[leaf]:
            raise ValueError("开源资源校验失败")
        result[leaf] = data
    manifest, issues = privacy_rules.manifest_issues(
        result["app.json"], APP.name
    )
    if (
        issues
        or manifest.get("post_script") != SCRIPT
        or manifest.get("name") != "AI Dashboard"
        or manifest.get("version") != "1.0.0"
    ):
        raise ValueError("应用清单不匹配")
    return result


def native(folder: Path) -> dict[str, bytes]:
    """Rebuild only the pinned relay with its embedded prices."""
    if (
        subprocess.check_output(["go", "env", "GOVERSION"], text=True).strip()
        != "go1.27.5"
    ):
        raise ValueError("需要已核验的 Go 1.27.5")
    env = os.environ | dict(
        GOWORK="off",
        GOOS="linux",
        GOARCH="arm",
        GOARM="7",
        CGO_ENABLED="0",
        GOTOOLCHAIN="local",
        GOFLAGS="",
    )
    base = APP / "native"
    target = NATIVE[0]
    output = folder / Path(target).name
    # Callers such as startup_isolated emit a single JSON document on stdout.
    subprocess.run(
        ["go", "mod", "verify"], cwd=base, env=env, check=True,
        stdout=subprocess.DEVNULL,
    )
    subprocess.run(
        [
            "go",
            "build",
            "-mod=readonly",
            "-trimpath",
            "-buildvcs=false",
            "-ldflags=-s -w",
            "-o",
            output,
            ".",
        ],
        cwd=base,
        env=env,
        check=True,
    )
    return {target: output.read_bytes()}


def candidate(*, rebuild: bool = True) -> dict[str, bytes]:
    """Only packaged programs and immutable assets enter the candidate."""
    files = runtime()
    if rebuild:
        if not shutil.which("go"):
            raise ValueError("重建需要 Go 1.27.5")
        with tempfile.TemporaryDirectory() as tmp:
            recompiled = native(Path(tmp))
            if any(files[k] != v for k, v in recompiled.items()):
                raise ValueError("原生组件和锁定源码重建结果不同")
    if len(files) > 2048 or sum(map(len, files.values())) > 56 << 20:
        raise ValueError("超出实机隔离环境预算")
    return files


def mode(leaf: str) -> int:
    """Returns exact permissions for staging and distribution."""
    return 0o755 if leaf == SCRIPT or leaf in NATIVE else 0o644


def fingerprint(files: dict[str, bytes]) -> str:
    """Binds path, file mode and bytes for every installed file."""
    rows = [
        [k, mode(k), len(data), sha(data)] for k, data in sorted(files.items())
    ]
    return sha(json.dumps(rows, separators=(",", ":")).encode())


def inventory(files: dict[str, bytes]) -> dict:
    """Describe the exact payload without issuing a device receipt or ZIP."""
    return {
        "kind": "runtimeInventory",
        "device": TARGET_DEVICE,
        "archiveName": NAME,
        "manifest": fingerprint(files),
        "fileCount": len(files),
        "expandedBytes": sum(map(len, files.values())),
        "members": [
            {
                "path": path,
                "mode": f"{mode(path):04o}",
                "size": len(blob),
                "sha256": sha(blob),
            }
            for path, blob in sorted(files.items())
        ],
    }


def build() -> tuple[str, bytes]:
    """Rebuild and check the pinned ARM host before creating a candidate."""
    return NAME, _archive(candidate())


def checked_archive(files: dict[str, bytes]) -> bytes:
    """Verify the installed/tested artifact against its exact runtime."""
    path = ROOT / "dist" / NAME
    if path.resolve() != path or not path.is_file():
        raise ValueError("候选包缺失或路径异常")
    data = path.read_bytes()
    if data != _archive(files):
        raise ValueError("当前源码和候选包不一致")
    return data


def _archive(files: dict[str, bytes]) -> bytes:
    """Encode the identical, checked runtime for the local package."""
    expected = set(SOURCES) | set(NATIVE)
    if set(files) != expected or files != runtime():
        raise ValueError("运行白名单错误")
    raw = io.BytesIO()
    with zipfile.ZipFile(raw, "w") as archive:
        for leaf, data in sorted(files.items()):
            entry = zipfile.ZipInfo(f"{APP.name}/{leaf}")
            entry.create_system = 3
            entry.external_attr = (0o100000 | mode(leaf)) << 16
            archive.writestr(entry, data, zipfile.ZIP_DEFLATED, compresslevel=9)
    raw.seek(0)
    shared_archive.verify(raw, APP)
    failures = app_archive.check(raw, NAME)
    if failures or len(raw.getvalue()) > 64 << 20:
        raise ValueError(sorted(failures) or "ZIP 超限")
    return raw.getvalue()


def main() -> None:
    """Build a ZIP, or inspect a runtime inventory without publishing."""
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--inventory", type=Path, help="复建并输出运行清单 JSON")
    mode.add_argument("--check", action="store_true", help="仅核对锁定的运行文件")
    args = parser.parse_args()
    if args.check or args.inventory:
        files = candidate(rebuild=not args.check)
        print("运行文件", len(files), "字节", sum(map(len, files.values())))
        print("SHA-256", fingerprint(files))
        if args.inventory:
            if args.inventory.suffix != ".json":
                parser.error("运行清单仅允许 JSON")
            with args.inventory.open("x", encoding="utf-8") as stream:
                json.dump(inventory(files), stream, ensure_ascii=False, indent=2)
        return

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
    print(f"dist/{name} · {len(set(SOURCES) | set(NATIVE))} 项 · ZIP {len(data)} B")
    print("SHA-256", hashlib.sha256(data).hexdigest())


if __name__ == "__main__":
    main()
