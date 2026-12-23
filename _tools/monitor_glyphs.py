"""Pre-renders the fixed Monitor vocabulary from Noto Sans CJK SC."""

import argparse
import json
import re
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

APP = Path(__file__).resolve().parents[1] / "monitor-go"


def main() -> None:
    """Builds the small bitmap table from an explicit installed font path."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("font", type=Path)
    args = parser.parse_args()
    face = ImageFont.truetype(str(args.font), size=15, index=2)
    if "Noto Sans CJK SC" not in face.getname()[0]:
        raise ValueError("需要 Noto Sans CJK SC")
    code = (APP / "monitor/screen.py").read_text(encoding="utf-8")
    code += (APP / "monitor/rules.py").read_text(encoding="utf-8")
    for module in ("store", "collect", "server", "records"):
        code += (APP / "monitor" / (module + ".py")).read_text(encoding="utf-8")
    code += (APP.parent / "_shared/schedule.py").read_text(encoding="utf-8")
    code += (APP.parent / "_shared/port_editor.py").read_text(encoding="utf-8")
    code += (APP.parent / "_shared/startup.py").read_text(encoding="utf-8")
    code += (APP.parent / "_shared/touch_ui.py").read_text(encoding="utf-8")
    glyphs = {}
    for char in sorted(set(re.findall("[一-鿿]", code))):
        mask, offset = face.getmask2(char, mode="L", anchor="mm")
        rows = [0] * 16
        for y in range(mask.size[1]):
            for x in range(mask.size[0]):
                col = x + 8 + offset[0]
                row = y + 8 + offset[1]
                if (
                    0 <= col < 16
                    and 0 <= row < 16
                    and mask[y * mask.size[0] + x] >= 90
                ):
                    rows[row] |= 1 << col
        if not any(rows):
            raise ValueError("缺少必需字形")
        glyphs[char] = rows
    # The SDK text font omits arithmetic operators and lowercase URL text.
    small = ImageFont.truetype(str(args.font), size=12, index=2)
    narrow = {}
    for char in "abcdefghijklmnopqrstuvwxyz+=<>*~?_,()!":
        glyph = Image.new("L", (8, 16))
        ImageDraw.Draw(glyph).text(
            (4, 7), char, fill=255, font=small, anchor="mm"
        )
        narrow[char] = [
            sum((1 << x) for x in range(8) if glyph.getpixel((x, y)) >= 65)
            for y in range(16)
        ]
    glyphs["narrow"] = narrow
    (APP / "assets/glyphs.json").write_text(
        json.dumps(glyphs, ensure_ascii=False) + "\n"
    )


if __name__ == "__main__":
    main()
