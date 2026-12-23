"""Read and atomically refresh self-contained documentation galleries."""

from __future__ import annotations

import base64
import fcntl
import functools
import hashlib
import io
import json
import os
import re
import tempfile
from pathlib import Path

from PIL import Image

if __package__:
    from _tools import privacy_rules
else:
    import privacy_rules

DOCS = Path(__file__).resolve().parents[1] / "docs" / "screenshots"
APPS = {
    "clash-go": "clash",
    "voice-record": "voice",
    "dice-go": "dice",
    "monitor-go": "monitor",
    "pet-go": "pet",
    "ai-dashboard": "ai",
}


def split(html: str) -> tuple[str, dict, str]:
    """Reads the inert JSON only, without running embedded scripts."""
    head, mark, tail = html.partition("const data=")
    if not mark:
        raise ValueError("Missing gallery data")
    items, end = json.JSONDecoder().raw_decode(tail)
    for row in items.values():
        if row["img"].startswith("@"):
            row["img"] = items[row["img"][1:]]["img"]
    return head + mark, items, tail[end:]


def read(path: Path) -> tuple[str, dict, str]:
    """Returns the document shell and expanded screenshot records."""
    return split(path.read_text(encoding="utf-8"))


def pixels(raw: bytes) -> str:
    """Identifies equal pixels independently of PNG encoding."""
    with Image.open(io.BytesIO(raw)) as img:
        if img.format != "PNG" or img.width * img.height > 16000000:
            raise ValueError("Invalid screenshot")
        return hashlib.sha256(
            str(img.size).encode() + img.convert("RGBA").tobytes()
        ).hexdigest()


@functools.lru_cache(maxsize=512)
def _validate(encoded):
    raw = base64.b64decode(encoded, validate=True)
    if privacy_rules.content_issues(io.BytesIO(raw)):
        raise ValueError("Inspect screenshot before archiving")
    return pixels(raw)


def pack(items: dict) -> str:
    """Stores each distinct image once while retaining paths and hotspots."""
    unique = {}
    entries = {}
    for key, row in items.items():
        if not re.fullmatch("[a-zA-Z0-9_-]+", key):
            raise ValueError("Invalid gallery key")
        sig = _validate(row["img"])
        original = unique.setdefault(sig, key)
        entries[key] = dict(
            row, img=row["img"] if key == original else "@" + original
        )
        for *_, target in row.get("targets", []):
            if items[target]["app"] != row["app"]:
                raise ValueError("Wrong application target")
    return json.dumps(
        entries, ensure_ascii=False, separators=(",", ":")
    ).replace("<", r"\u003c")


def write(path: Path, items: dict, shell: str | None = None) -> None:
    """Replaces a complete gallery after validation, retaining its viewer."""
    base = path.read_text() if shell is None else shell
    head, _, tail = split(base)
    html = head + pack(items) + tail
    if len(split(html)[1]) != len(items):
        raise ValueError("Incomplete gallery")
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as stream:
        temp = Path(stream.name)
        try:
            stream.write(html.encode())
            stream.flush()
            os.fsync(stream.fileno())
            temp.chmod(0o644)
            os.replace(temp, path)
        finally:
            temp.unlink(missing_ok=True)


def replace_sdk(path: Path, name: str, cards: dict) -> None:
    """Updates one SDK tree, preserving supplemental design plates."""
    _, old, _ = read(path)
    keep = {k: v for k, v in old.items() if v["app"] != name or v.get("plate")}
    if not cards or keep.keys() & cards.keys():
        raise ValueError("Missing or duplicate SDK cards")
    write(path, keep | cards)


def image(raw: bytes) -> str:
    """Losslessly encodes a synthetic screenshot without device metadata."""
    with Image.open(io.BytesIO(raw)) as img:
        img.load()
        img.info.clear()
        # Different lossless PNG encodings avoid accidental matches inside
        # compressed pixel data. All variants require the same full review.
        for variant in (img, img.convert("RGBA")):
            for mode, level in (
                (0, 6),
                (0, 9),
                (0, 3),
                (1, 6),
                (1, 9),
                (0, 1),
                (0, 5),
                (0, 4),
                (0, 8),
                (0, 2),
                (0, 7),
                (3, 6),
            ):
                buf = io.BytesIO()
                variant.save(
                    buf, "PNG", compress_level=level, compress_type=mode
                )
                clean = buf.getvalue()
                if not privacy_rules.content_issues(io.BytesIO(clean)):
                    if pixels(clean) != pixels(raw):
                        raise ValueError("Pixel discrepancy")
                    return base64.b64encode(clean).decode()
    raise ValueError("Review screenshot before archiving")


def capture(
    app: str,
    name: str,
    raw: bytes,
    *,
    touch=False,
    title="",
    layout="",
    group="",
    pair="",
    docs: Path = DOCS,
) -> None:
    """Upserts one page from a temporary framebuffer or browser capture."""
    path = docs / ("touchscreen-menus.html" if touch else "web-menus.html")
    _, items, _ = read(path)
    short = APPS[app]
    key = short + "-" + name
    if touch:
        key = "plate-" + key
    record = items.get(
        key,
        {
            "app": short,
            "title": title or name,
            "group": group or "管理页面",
            "note": "本机合成数据",
            "labels": [title or name],
            "targets": [],
            "layout": layout or "桌面",
            "plate": touch,
            "pair": pair,
        },
    )
    record["img"] = image(raw)
    items[key] = record
    write(path, items)


class WebShots:
    """Collect pages in memory, then publish once after a successful run."""

    def __init__(self, app: str):
        self.app = APPS[app]
        self.pending = {}

    def add(
        self,
        key: str,
        raw: bytes,
        *,
        pair: str,
        narrow: bool,
        title: str = "",
        group: str = "管理页面",
    ) -> None:
        """Record one authenticated synthetic page or sign-in prompt."""
        try:
            encoded = image(raw)
        except ValueError as exc:
            raise ValueError("Inspect synthetic frame " + key) from exc
        self.pending[self.app + "-" + key] = dict(
            app=self.app,
            title=title,
            group=group,
            note="本机合成数据" if group != "规划示意" else "离线设计预览",
            layout="窄屏" if narrow else "桌面",
            pair=pair,
            img=encoded,
        )

    async def pair(
        self,
        page,
        key: str,
        title: str,
        selector: str | None = None,
        *,
        mobile: str | None = None,
        mask=None,
        height: int = 900,
    ) -> None:
        """Capture the same state after responsive reflow in both layouts."""
        original = page.viewport_size
        scroll = await page.evaluate("() => [scrollX, scrollY]")
        try:
            for narrow in (False, True):
                await page.set_viewport_size(
                    dict(width=375 if narrow else 1280, height=height)
                )
                await page.mouse.move(0, 0)
                await page.evaluate("document.fonts.ready")
                await page.wait_for_timeout(220)
                item = page.locator(selector).first if selector else page
                if mask:
                    await mask(page)
                raw = await item.screenshot(animations="disabled")
                self.add(
                    (mobile or key + "-mobile") if narrow else key,
                    raw,
                    pair=key,
                    narrow=narrow,
                    title=title,
                )
        finally:
            await page.set_viewport_size(original)
            await page.evaluate("p=>window.scrollTo(...p)", scroll)

    def save(self) -> None:
        """Merge just this run's entries into the latest gallery snapshot."""
        if not self.pending:
            return
        path = DOCS / "web-menus.html"
        fd = os.open(DOCS, os.O_RDONLY | os.O_DIRECTORY)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX)
            items = read(path)[1]
            for key, entry in self.pending.items():
                if not entry["title"]:
                    original = (
                        items.get(key) or items[self.app + "-" + entry["pair"]]
                    )
                    entry["title"] = original["title"]
                    entry["group"] = original["group"]
                items[key] = entry
            write(path, items)
        finally:
            os.close(fd)
