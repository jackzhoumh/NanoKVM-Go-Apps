"""Pre-renders the fixed Dice vocabulary from Noto Sans CJK SC."""

import argparse
import json
import re
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

APP = Path(__file__).resolve().parents[1] / "dice-go"


def main() -> None:
    """Builds the small bitmap table from an explicit installed font path."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("font", type=Path)
    args = parser.parse_args()
    face = ImageFont.truetype(str(args.font), size=15, index=2)
    if "Noto Sans CJK SC" not in face.getname()[0]:
        raise ValueError("需要 Noto Sans CJK SC")
    code = (APP / "dice/screen.py").read_text(encoding="utf-8")
    code += (APP / "dice/rules.py").read_text(encoding="utf-8")
    for module in ("store", "engine", "server"):
        code += (APP / "dice" / (module + ".py")).read_text(encoding="utf-8")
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
    image = Image.new("1", (32, 32), 0)
    ImageDraw.Draw(image).rounded_rectangle((1, 1, 30, 30), radius=6, fill=1)
    glyphs["tile"] = [
        "".join("x" if image.getpixel((x, y)) else " " for x in range(32))
        for y in range(32)
    ]
    (APP / "assets/glyphs.json").write_text(
        json.dumps(glyphs, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )


if __name__ == "__main__":
    main()
