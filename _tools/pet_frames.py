"""Bake 96 px transparent action frames from the production WebGL renderer.

Run with PYTHONPATH=_sdk:pet-go:pet-go/tests. Source artwork is generated in
memory. Only the compact, per-species indexed resources are written.
"""

import argparse
import base64
import io
from pathlib import Path
import struct
import zlib

import motion_check
from pet import motion, rules
from PIL import Image
from playwright.sync_api import sync_playwright


def compress(encoded: str) -> bytes:
    """Quantize the rendered artwork. Palette index zero is transparent."""
    with Image.open(io.BytesIO(base64.b64decode(encoded))) as image:
        if image.size != (96, 96):
            raise ValueError("立体帧尺寸错误")
        pixels = image.convert("RGBA")
        mask = pixels.getchannel("A").point(lambda a: 255 if a < 128 else 0)
        rgb = pixels.convert("RGB")
        rgb.paste((255, 255, 255), mask=mask)
        indexed = rgb.quantize(colors=31, method=Image.Quantize.MEDIANCUT)
        palette = bytes(indexed.getpalette()[:93]).ljust(93, b"\0")
        shifted = indexed.point([min(31, n + 1) for n in range(256)])
        shifted.paste(0, mask=mask)
        return zlib.compress(palette + shifted.tobytes(), level=9)


def bake(page, kind: str) -> bytes:
    """Write a bounded random-access table for one character's 48 actions."""
    rows = page.evaluate(
        motion_check.DRAW,
        dict(kind=kind, bake=True, fractions=[n / 8 for n in range(8)],
             poses=[motion.pose(kind, n) for n in range(48)]),
    )
    if len(rows) != 48 or any(len(row) != 8 for row in rows):
        raise ValueError("动作帧不完整")
    data = bytearray(b"PET1")
    body = bytearray()
    for row in rows:
        for frame in row:
            data.extend(struct.pack("<I", len(body)))
            body.extend(compress(frame))
    data.extend(struct.pack("<I", len(body)))
    if len(data) + len(body) > 1 << 20:
        raise ValueError("单物种帧表超限")
    return bytes(data + body)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--browser", required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    args.output.mkdir(mode=0o700)
    with sync_playwright() as pw:
        browser = pw.chromium.launch(
            executable_path=args.browser, args=["--enable-unsafe-swiftshader"]
        )
        page = browser.new_page()
        page.route("**/*", motion_check._route)
        page.goto(motion_check.ORIGIN)
        for kind in rules.SPECIES:
            bank = bake(page, kind)
            # Fixed-width hex is seekable by the SDK and needs no image codec.
            (args.output / (kind + ".frames")).write_text(
                bank.hex(), encoding="ascii"
            )
            print(kind, len(bank), flush=True)
        browser.close()


if __name__ == "__main__":
    main()
