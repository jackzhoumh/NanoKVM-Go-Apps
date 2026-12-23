"""Builds and verifies the single-application, reproducible Clash ZIP."""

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
APP = ROOT / "clash-go"
FILES = (
    "app.json",
    "main.py",
    "scripts/install.sh",
    "modules/__init__.py",
    "modules/codec.py",
    "modules/core.py",
    "modules/dashboard.py",
    "modules/metrics.py",
    "modules/media.py",
    "modules/engine.py",
    "modules/geodata.py",
    "modules/glyphs.py",
    "modules/network.py",
    "modules/packages.py",
    "modules/policy.py",
    "modules/release.py",
    "modules/resources.py",
    "modules/screen.py",
    "modules/server.py",
    "modules/pairing.py",
    "modules/sessions.py",
    "assets/web/accounts.js",
    "assets/web/realtime.js",
    "modules/store.py",
    "modules/system.py",
    "modules/transfer.py",
    "modules/units.py",
    "modules/usage.py",
    "modules/wireless.py",
    "assets/fonts/OFL",
    "assets/fonts/UNICODE",
    "assets/fonts/base.otf",
    "assets/fonts/boundaries.json",
    "assets/fonts/rescue.json",
    "assets/web/LICENSE",
    "assets/web/index.html",
    "assets/web/style.css",
    "assets/web/dashboard.js",
    "assets/web/app.js",
    "assets/web/monitor.js",
    "assets/web/external.js",
    "assets/web/components.js",
    "modules/external.py",
    "modules/permissions.py",
)
CHECKS = json.loads(
    Path(__file__).with_name("clash_checksums.json").read_bytes()
)
FILES += shared_archive.FILES + tuple(CHECKS)
LIMIT = 64 << 20


def build() -> tuple[str, bytes, int]:
    """Returns the checked filename, ZIP data and expanded byte count."""
    manifest, issues = privacy_rules.manifest_issues(
        (APP / "app.json").read_bytes(), APP.name
    )
    if issues or manifest.get("post_script") != "scripts/install.sh":
        raise ValueError("清单校验失败")
    name = f"{APP.name}-{manifest['version']}.zip"
    buf = io.BytesIO()
    size = 0
    with zipfile.ZipFile(buf, "w") as archive:
        for leaf in sorted(FILES):
            path = shared_archive.source(APP, leaf)
            if path != path.resolve() or not path.is_file():
                raise ValueError("运行文件缺失或为链接")
            raw = path.read_bytes()
            if (
                leaf in CHECKS
                and hashlib.sha256(raw).hexdigest() != CHECKS[leaf]
            ):
                raise ValueError("管理页面第三方资源核验失败")
            size += len(raw)
            item = zipfile.ZipInfo(f"{APP.name}/{leaf}")
            item.create_system = 3
            item.external_attr = (
                0o100755 if leaf.endswith(".sh") else 0o100644
            ) << 16
            archive.writestr(
                item, raw, compress_type=zipfile.ZIP_DEFLATED, compresslevel=9
            )
    if size > LIMIT or buf.tell() > LIMIT or len(FILES) > 2048:
        raise ValueError("发布包超过空间或条目限制")
    buf.seek(0)
    shared_archive.verify(buf, APP)
    issues = app_archive.check(buf, name)
    if issues:
        raise ValueError(sorted(issues))
    return name, buf.getvalue(), size


def main() -> None:
    """Publishes the verified local artifact without staging it in Git."""
    name, raw, size = build()
    out = ROOT / "dist"
    out.mkdir(exist_ok=True)
    if out != out.resolve():
        raise ValueError("拒绝通过软链接发布")
    with tempfile.NamedTemporaryFile(dir=out, delete=False) as stream:
        tmp = Path(stream.name)
        try:
            stream.write(raw)
            stream.flush()
            os.fsync(stream.fileno())
            os.replace(tmp, out / name)
        finally:
            tmp.unlink(missing_ok=True)
    shared_archive.report(out, APP, name)
    print(f"dist/{name} · {len(FILES)} 项 · ZIP {len(raw)} B · 展开 {size} B")


if __name__ == "__main__":
    main()
