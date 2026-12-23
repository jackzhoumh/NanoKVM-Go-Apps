"""Builds a small fixed font, rescue bitmaps and Unicode 16 boundary data."""

import argparse
import base64
import json
from pathlib import Path

import freetype
from fontTools import subset
from fontTools.ttLib import TTFont
from modules import glyphs


def _collect(data_dir):
    result = {"break": [], "indic": [], "emoji": []}
    for name, key in (
        ("GraphemeBreakProperty", "break"),
        ("DerivedCoreProperties", "indic"),
        ("emoji-data", "emoji"),
    ):
        for line in (data_dir / (name + ".txt")).read_text().splitlines():
            raw = line.split("#")[0].strip()
            if not raw:
                continue
            points, prop, *rest = map(str.strip, raw.split(";"))
            if key == "indic":
                if prop != "InCB":
                    continue
                prop = rest[0]
            if key == "emoji" and prop != "Extended_Pictographic":
                continue
            ranges = points.split("..")
            result[key].append([int(ranges[0], 16), int(ranges[-1], 16), prop])
        result[key].sort()
    return {"version": "16.0.0", "tables": result}


def _check(directory):
    tested = 0
    for line in (directory / "GraphemeBreakTest.txt").read_text().splitlines():
        parts = line.partition("#")[0].replace("×", "").split("÷")
        expected = [
            "".join(chr(int(c, 16)) for c in part.split())
            for part in parts
            if part.strip()
        ]
        if expected:
            if glyphs.clusters("".join(expected)) != expected:
                raise ValueError("Boundary mismatch", tested)
            tested += 1
    print("Verified Unicode sequences", tested)


def _subset(path, chars):
    font = TTFont(path, fontNumber=2, recalcTimestamp=False)
    if font["name"].getDebugName(1) != "Noto Sans CJK SC":
        raise ValueError("Expected Noto Sans CJK SC")
    options = subset.Options()
    options.layout_features = []
    options.name_IDs = [0, 1, 2, 4, 6, 13, 14]
    sub = subset.Subsetter(options)
    sub.populate(text=chars)
    sub.subset(font)
    font["head"].created = font["head"].modified = 0
    for i in (1, 4, 6):
        font["name"].setName("ClashScreen", i, 3, 1, 1033)
    cff = font["CFF "].cff
    cff.fontNames[0] = "ClashScreen"
    for field in ("FamilyName", "FullName"):
        setattr(cff.topDictIndex[0], field, "ClashScreen")
    font.save(glyphs.FONTS / "base.otf")


def main() -> None:
    """Reads the local distribution font and expanded Unicode data directory."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path, nargs="?")
    parser.add_argument(
        "--font-only",
        action="store_true",
        help="Refresh captions without changing Unicode tables",
    )
    parser.add_argument(
        "--font",
        default=("/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc"),
    )
    args = parser.parse_args()
    if not args.font_only and not args.directory:
        parser.error("Unicode data directory required")
    folder = glyphs.FONTS
    screen = (folder.parents[1] / "modules/screen.py").read_text()
    for name in ("permissions.py", "external.py", "resources.py", "sessions.py", "pairing.py"):
        screen += (folder.parents[1] / "modules" / name).read_text()
    screen += "接口或端口检查失败网络基线已变化接管内核核验重开修订触屏重新授权恢复条件审查"
    for shared_name in ("port_editor.py", "touch_ui.py", "startup.py"):
        screen += (folder.parents[2] / "_shared" / shared_name).read_text()
    chars = "".join(
        sorted(
            set(
                screen
                + "…中文网页查看原名探测增强版待验基础串行机型核实产各天头导小底彻急物离紧约藏读长隐"
                + "".join(map(chr, range(32, 127)))
            )
            - set("\n\t")
        )
    )
    _subset(args.font, chars)
    face = freetype.Face(str(folder / "base.otf"))
    atlas = {}
    for c in chars:
        index = face.get_char_index(ord(c))
        if not index:
            raise ValueError("Missing glyph", ord(c))
        *metrics, pixels = glyphs.bitmap(face, index, 16)
        atlas[c] = [*metrics, base64.b64encode(pixels).decode()]
    tables = {"rescue": atlas}
    if not args.font_only:
        tables["boundaries"] = _collect(args.directory)
    for name, data in tables.items():
        (folder / (name + ".json")).write_text(
            json.dumps(data, ensure_ascii=False, separators=(",", ":")) + "\n"
        )
    if not args.font_only:
        _check(args.directory)


if __name__ == "__main__":
    main()
