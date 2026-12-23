"""Unicode cluster boundaries and byte-budgeted FreeType RGB565 rendering."""

import array
import base64
import bisect
import collections
import functools
import json
import unicodedata
from pathlib import Path

import appbase

FONTS = Path(__file__).resolve().parents[1] / "assets/fonts"


@functools.lru_cache(maxsize=1)
def _properties():
    data = json.loads((FONTS / "boundaries.json").read_bytes())
    return {
        k: (tuple(row[0] for row in rows), rows)
        for k, rows in data["tables"].items()
    }


def _prop(c, key):
    points, rows = _properties()[key]
    i = bisect.bisect_right(points, ord(c)) - 1
    return rows[i][2] if i >= 0 and ord(c) <= rows[i][1] else "Other"


def _joins(prev, cur, prefix, char):
    if prev == "CR" and cur == "LF":
        return True
    if {prev, cur}.intersection(("Control", "CR", "LF")):
        return False
    if prev == "L" and cur in ("L", "V", "LV", "LVT"):
        return True
    if prev in ("LV", "V") and cur in ("V", "T"):
        return True
    if prev in ("LVT", "T") and cur == "T":
        return True
    if cur in ("Extend", "ZWJ", "SpacingMark") or prev == "Prepend":
        return True
    if _prop(char, "indic") == "Consonant":
        linker = False
        for c in reversed(prefix):
            prop = _prop(c, "indic")
            if prop not in ("Extend", "Linker"):
                return linker and prop == "Consonant"
            linker |= prop == "Linker"
    if prev == "ZWJ" and _prop(char, "emoji") != "Other":
        for c in reversed(prefix[:-1]):
            if _prop(c, "break") != "Extend":
                return _prop(c, "emoji") != "Other"
    if prev == cur == "Regional_Indicator":
        return sum(_prop(c, "break") == cur for c in prefix) % 2 == 1
    return False


def clusters(text: str) -> list[str]:
    """Splits display copies at Unicode 16 extended grapheme boundaries."""
    result = []
    prev = None
    for c in text:
        cur = _prop(c, "break")
        if result and _joins(prev, cur, result[-1], c):
            result[-1] += c
        else:
            result.append(c)
        prev = cur
    return result


def bitmap(face: object, idx: int, size: int) -> tuple:
    """Loads one verified glyph, scaling fixed-size premultiplied BGRA strikes."""
    import freetype as ft

    scale = 1
    if face.is_scalable:
        face.set_pixel_sizes(0, size)
    else:
        strike = min(
            range(len(face.available_sizes)),
            key=lambda i: abs(face.available_sizes[i].y_ppem / 64 - size),
        )
        face.select_size(strike)
        scale = size * 64 / face.available_sizes[strike].y_ppem
    face.load_glyph(idx, ft.FT_LOAD_RENDER | ft.FT_LOAD_COLOR)
    slot = face.glyph
    src = slot.bitmap
    channels = 4 if src.pixel_mode == ft.FT_PIXEL_MODE_BGRA else 1
    if (
        src.pixel_mode not in (ft.FT_PIXEL_MODE_BGRA, ft.FT_PIXEL_MODE_GRAY)
        or abs(src.pitch) * src.rows > 256 * 1024
    ):
        raise ValueError()
    w, h = round(src.width * scale), round(src.rows * scale)
    import ctypes

    out = bytearray()
    if src.width and src.rows:
        address = ctypes.addressof(src._FT_Bitmap.buffer.contents)
        for y in range(h):
            row = ctypes.string_at(
                address + int(y / scale) * src.pitch, src.width * channels
            )
            if scale == 1:
                out.extend(row)
            else:
                for x in range(w):
                    offset = int(x / scale) * channels
                    out.extend(row[offset : offset + channels])
    return (
        w,
        h,
        round(slot.advance.x / 64 * scale),
        round(slot.bitmap_left * scale),
        round(slot.bitmap_top * scale),
        channels,
        bytes(out),
    )


def _blend(buf, i, channels, fg, bg):
    if channels == 4:
        blue, green, red, alpha = buf[i : i + 4]
        color = (red, green, blue)
    else:
        alpha = buf[i]
        color = tuple(v * alpha // 255 for v in fg)
    return appbase.rgb565(
        *(min(255, v + b * (255 - alpha) // 255) for v, b in zip(color, bg))
    )


class Text:
    """Foreground-only glyph cache. Missing faces use pre-rendered captions."""

    def __init__(self):
        self.cache = collections.OrderedDict()
        self.palettes = collections.OrderedDict()
        self.size = 0
        self.fallback = json.loads((FONTS / "rescue.json").read_bytes())
        self.faces = []
        self.extra = None
        self.mapping = {}
        self.limit = 512 * 1024
        try:
            import freetype

            self.load_error = freetype.FT_Exception
            try:
                from . import release

                meta, raw = release.load_font(FONTS.parents[1])
                self.extra = freetype.Face.from_bytes(raw)
                self.mapping = meta["mapping"]
                self.faces.append(self.extra)
            except Exception:  # noqa: BLE001 - fonts are optional
                self.mapping.clear()
            if (
                Path("/proc/meminfo").exists()
                and int(Path("/proc/meminfo").read_text().split()[1])
                >= 384 * 1024
            ):
                self.limit = 1024 * 1024

            for path in [
                FONTS / "base.otf",
                Path("/usr/share/fonts/NotoSans-Regular.ttf"),
                Path("/usr/share/fonts/SourceHanSansSC-Regular.otf"),
            ]:
                if path.is_file():
                    self.faces.append(freetype.Face(str(path)))
        except Exception:  # noqa: BLE001 - retain rescue UI on native failure
            self.faces.clear()

    def _get(self, c):
        if c in self.cache:
            self.cache.move_to_end(c)
            return self.cache[c]
        glyph = None
        sequence = c if c in self.mapping else c.replace("\ufe0f", "")
        if self.extra and sequence in self.mapping:
            try:
                glyph = bitmap(self.extra, self.mapping[sequence], 16)
            except (OSError, ValueError, self.load_error):
                glyph = None
        if len(sequence) == 1 and not glyph:
            for face in self.faces:
                idx = face.get_char_index(ord(sequence))
                if idx:
                    try:
                        glyph = bitmap(face, idx, 16)
                        break
                    except (ValueError, OSError, self.load_error):
                        glyph = None
        if not glyph:
            if c not in self.fallback:
                return None
            *metrics, pixels = self.fallback[c]
            glyph = (*metrics, base64.b64decode(pixels))
        cost = len(glyph[-1]) + 256
        # Reserve space for the eight small colour tables and their keys.
        while self.cache and self.size + cost > self.limit - 12 * 1024:
            self.size -= len(self.cache.popitem(last=False)[1][-1]) + 256
        self.cache[c] = glyph
        self.size += cost
        return glyph

    def _palette(self, fg: tuple, bg: tuple) -> array.array:
        """Precompute the same two integer divisions as the grayscale blend."""
        key = fg, bg
        if key in self.palettes:
            self.palettes.move_to_end(key)
            return self.palettes[key]
        if len(self.palettes) >= 8:
            self.palettes.popitem(last=False)
        red, green, blue = fg
        r, g, b = bg
        values = array.array(
            "H",
            (
                appbase.rgb565(
                    red * a // 255 + r * (255 - a) // 255,
                    green * a // 255 + g * (255 - a) // 255,
                    blue * a // 255 + b * (255 - a) // 255,
                )
                for a in range(256)
            ),
        )
        self.palettes[key] = values
        return values

    def draw(
        self,
        fb: appbase.FrameBuffer,
        rect: appbase.Rect,
        text: str,
        fg: tuple,
        bg: tuple,
        alias: str = "网页查看原名",
    ) -> None:
        """Centers and clips a label without splitting an extended cluster."""
        parts = clusters(unicodedata.normalize("NFC", text))
        letters = [self._get(c) for c in parts]
        if None in letters or any(
            unicodedata.bidirectional(c)
            in ("R", "AL", "RLO", "LRO", "RLE", "LRE")
            for c in text
        ):
            letters = [self._get(c) or self._get("?") for c in alias]
        width = sum(g[2] for g in letters)
        if width > rect.w - 6:
            ellipsis = self._get("…")
            while letters and width + ellipsis[2] > rect.w - 6:
                width -= letters.pop()[2]
            letters.append(ellipsis)
            width += ellipsis[2]
        x = rect.cx - width // 2
        background = appbase.rgb565(*bg)
        palette = self._palette(fg, bg)
        for w, h, advance, left, top, channels, buf in letters:
            # Clip once per glyph. Keep the public SDK in charge of rotation.
            ox, oy = x + left, rect.cy + 6 - top
            first = max(0, rect.x - ox)
            end = min(w, rect.x + rect.w - ox)
            for y in range(max(0, rect.y - oy), min(h, rect.y + rect.h - oy)):
                py = oy + y
                line, start = background, first
                offset = y * w
                for col in range(first, end + 1):
                    if col == end:
                        color = background
                    elif channels == 1:
                        color = palette[buf[offset + col]]
                    else:
                        color = _blend(buf, (offset + col) * 4, 4, fg, bg)
                    if color != line:
                        if line != background:
                            if col == start + 1:
                                fb.put_pixel(ox + start, py, line)
                            else:
                                fb.fill_rect(
                                    ox + start, py, col - start, 1, line
                                )
                        line, start = color, col
            x += advance

    def close(self) -> None:
        """Drops faces and cached bitmaps at the end of the foreground session."""
        self.faces.clear()
        self.extra = None
        self.mapping.clear()
        self.cache.clear()
        self.palettes.clear()
        self.size = 0
