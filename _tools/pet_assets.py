"""Build SDK-ready Noto bitmaps and original character sprites for Pet."""

from __future__ import annotations

import argparse
import json
import re
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont
from playwright.sync_api import sync_playwright

ASSETS = Path(__file__).resolve().parents[1] / "pet-go/assets"

RASTER = """
async ({source, ids}) => {
  const colors = ['#000001', ...new Set(source.match(/#[0-9A-Fa-f]{6}/g))];
  const rgb = colors.map(hex => [1,3,5].map(i => parseInt(hex.slice(i,i+2),16)));
  const symbols = Array.from({length:rgb.length}, (_,i)=>String.fromCharCode(0x100+i));
  if (rgb.length > symbols.length) throw Error('palette too large');
  const sprites = {};
  const canvas = document.createElement('canvas');
  canvas.width = canvas.height = 48;
  const ctx = canvas.getContext('2d',{willReadFrequently:true});
  for (const id of ids) {
    const svg = '<svg xmlns="http://www.w3.org/2000/svg" color="#000001" ' +
      'width="48" height="48" viewBox="0 0 160 160">' + source +
      '<use href="#' + id + '"/></svg>';
    const img = new Image();
    img.src = 'data:image/svg+xml,' + encodeURIComponent(svg);
    await img.decode();
    ctx.clearRect(0,0,48,48);
    ctx.drawImage(img,0,0);
    const pixels = ctx.getImageData(0,0,48,48).data;
    const rows = [];
    for(let y=0; y<48; y++){
      let row = '';
      for(let x=0; x<48; x++){
        const i = (y * 48 + x) * 4;
        if(pixels[i+3]<100){ row += ' '; continue; }
        const distances = rgb.map(([r,g,b]) =>
          (r-pixels[i])**2 + (g-pixels[i+1])**2 + (b-pixels[i+2])**2);
        row += symbols[distances.indexOf(Math.min(...distances))];
      }
      rows.push(row);
    }
    if (!rows.join('').trim()) throw Error(id);
    sprites[id] = rows;
  }
  return {sprites, palette:Object.fromEntries(rgb.map(([r,g,b],i) =>
    [symbols[i],((r >> 3) << 11) | ((g >> 2) << 5) | (b >> 3)]))};
}
"""


def _sprites(browser):
    source = (ASSETS / "web/index.html").read_text().split("<defs>")[1]
    source = source.split('<symbol id="flower"')[0]
    ids = re.findall(r'<symbol id="(\w+)"', source)
    ids = [
        i for i in ids if i not in ("paw", "shade", "collar", "paws", "face")
    ]
    with sync_playwright() as tools:
        chrome = tools.chromium.launch(executable_path=browser)
        tab = chrome.new_page(offline=True)
        result = tab.evaluate(
            RASTER, {"source": "<defs>" + source + "</defs>", "ids": ids}
        )
        chrome.close()
    (ASSETS / "sprites.json").write_text(
        json.dumps(result, separators=(",", ":")) + "\n"
    )


def _font(path):
    face = ImageFont.truetype(str(path), size=15, index=2)
    narrow = ImageFont.truetype(str(path), size=12, index=2)
    if "Noto Sans CJK SC" not in face.getname()[0]:
        raise ValueError("需要 Noto Sans CJK SC")
    # Fixed-size rows keep Unicode lookup bounded on the device.
    out = bytearray()
    for n in (*range(32, 127), *range(0x4E00, 0xA000)):
        width = 8 if n < 128 else 16
        mask = Image.new("1", (width, 16))
        ImageDraw.Draw(mask).text(
            (width // 2, 7),
            chr(n),
            font=narrow if width == 8 else face,
            fill=255,
            anchor="mm",
        )
        out.extend(mask.tobytes())
    # Keep a diffable, fixed-width bitmap stream. Each CJK row is one glyph.
    rows = [out[i : i + 32].hex() for i in range(0, len(out), 32)]
    (ASSETS / "glyphs.hex").write_text("\n".join(rows) + "\n", encoding="ascii")


def main() -> None:
    """Builds static sprites and fixed-size character rows from local inputs."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("font", type=Path)
    parser.add_argument("--browser")
    args = parser.parse_args()
    _sprites(args.browser)
    _font(args.font)


if __name__ == "__main__":
    main()
