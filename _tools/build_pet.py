"""Builds the reproducible, audited single-application Pet archive."""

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
APP = ROOT / "pet-go"
SCRIPT = "scripts/install.sh"
LOCK = json.loads((ROOT / "_tools/pet_checksums.json").read_bytes())
FILES = (
    "app.json",
    "main.py",
    "assets/glyphs.hex",
    "assets/sprites.json",
    "assets/web/index.html",
    "assets/web/style.css",
    "assets/web/app.js",
    "assets/web/model.js",
    SCRIPT,
    *LOCK,
    *(
        f"pet/{name}.py"
        for name in (
            "__init__",
            "companion",
            "core",
            "frames",
            "games",
            "home",
            "info",
            "install",
            "life",
            "motion",
            "network",
            "probe",
            "rules",
            "screen",
            "server",
            "setup",
            "snapshots",
            "speech",
            "soundcard",
            "store",
            "theme",
            "web",
        )
    ),
) + shared_archive.FILES


def runtime() -> dict[str, bytes]:
    """Checks the source whitelist without producing an installable ZIP."""
    manifest, issues = privacy_rules.manifest_issues(
        (APP / "app.json").read_bytes(), APP.name
    )
    if (
        issues
        or manifest.get("post_script") != SCRIPT
        or manifest.get("name") != "Pet"
        or manifest.get("category") != "tools"
        or manifest.get("version") != "1.0.0"
        or "env" in manifest
    ):
        raise ValueError("Pet清单与交付规范不符")
    result = {}
    for leaf in sorted(FILES):
        path = shared_archive.source(APP, leaf)
        if path.resolve() != path or not path.is_file():
            raise ValueError("运行文件缺失或存在链接")
        data = path.read_bytes()
        if leaf in LOCK and hashlib.sha256(data).hexdigest() != LOCK[leaf]:
            raise ValueError("第三方原版文件校验失败")
        if privacy_rules.content_issues(
            io.BytesIO(data), APP.name + "/" + leaf
        ):
            raise ValueError("运行文件未通过隐私检查")
        result[leaf] = data
    if len(result) > 2048 or sum(map(len, result.values())) > 64 << 20:
        raise ValueError("展开大小或条目数超限")
    return result


def build() -> tuple[str, bytes]:
    """Rejects an unbound or unreviewed pet engine before writing any ZIP."""
    files = runtime()
    lib = "assets/bin/epet-armv7.so"
    if not {lib, "assets/licenses/epet"} <= LOCK.keys() or (
        LOCK[lib].encode() not in files["pet/core.py"]
        or files[lib][:5] != b"\x7fELF\x01"
        or files[lib][18:20] != b"\x28\x00"
    ):
        raise ValueError("epet_core 核心、架构或许可不匹配")
    name = f"{APP.name}-{json.loads(files['app.json'])['version']}.zip"
    raw = io.BytesIO()
    with zipfile.ZipFile(raw, "w") as archive:
        for leaf, data in files.items():
            info = zipfile.ZipInfo(f"{APP.name}/{leaf}")
            info.create_system = 3
            info.external_attr = (
                0o100755 if leaf == SCRIPT else 0o100644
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
    try:
        name, data = build()
    except ValueError as error:
        raise SystemExit(str(error)) from None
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
