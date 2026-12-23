"""Maps shared runtime sources into each standalone application archive."""

import hashlib
import io
import sys
import zipfile
from pathlib import Path

if __package__:
    from _shared.deployment import HELPERS
else:
    # Standalone builders start with only _tools on the import path.
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    try:
        from _shared.deployment import HELPERS
    finally:
        sys.path.pop(0)

ROOT = Path(__file__).resolve().parents[1] / "_shared"
WEB = (
    "assets/web/storage.js",
    "assets/web/storage.css",
    "assets/web/web-port.js",
    "assets/web/web-port.css",
    "assets/web/settings-ui.js",
    "assets/web/settings-ui.css",
)
LICENSES = {
    "assets/LICENSE": ROOT.parent / "LICENSE",
    "assets/THIRD_PARTY_NOTICES": ROOT.parent / "THIRD_PARTY_NOTICES.md",
}
FILES = (
    tuple(LICENSES)
    + WEB
    + ("shared/startup.py", "shared/selftest.py", "shared/early.py")
    + (
        "shared/lifecycle.py",
        "shared/web_access.py",
        "shared/port_editor.py",
        "shared/touch_ui.py",
    )
    + tuple(f"shared/{name}.py" for name in HELPERS)
)


SCHEDULE = (
    "shared/schedule.py",
    "assets/web/schedule.js",
    "assets/web/schedule.css",
)


def source(app: Path, leaf: str) -> Path:
    """Returns an allowlisted source path, never the development bridge."""
    if leaf in LICENSES:
        return LICENSES[leaf]
    if leaf in SCHEDULE and app.name in ("voice-record", "monitor-go"):
        return ROOT / Path(leaf).name
    if leaf in WEB:
        return ROOT / Path(leaf).name
    if not leaf.startswith("shared/"):
        return app / leaf
    if leaf not in FILES:
        raise ValueError("未登记的公共文件")
    return ROOT / Path(leaf).name


def verify(stream: io.BytesIO, app: Path) -> None:
    """Compares each bundled module with its source and resets the stream."""
    with zipfile.ZipFile(stream) as archive:
        timed = SCHEDULE if app.name in ("voice-record", "monitor-go") else ()
        for leaf in FILES + timed:
            data = archive.read(app.name + "/" + leaf)
            path = source(app, leaf)
            if path.resolve() != path or hashlib.sha256(data).digest() != (
                hashlib.sha256(path.read_bytes()).digest()
            ):
                raise ValueError("公共模块摘要不符")
    stream.seek(0)


def report(folder: Path, app: Path, current: str) -> None:
    """Warns about historical archives without renaming or deleting them."""
    if any(p.name != current for p in folder.glob(app.name + "-*.zip")):
        print(f"存在历史开发包，请使用 {current}。")
