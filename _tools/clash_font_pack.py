"""Build a deterministic font package indexed against the exact final font."""

import argparse
import hashlib
import json
import struct
from pathlib import Path

from fontTools.ttLib import TTFont


def package(path: Path, license_file: Path) -> bytes:
    """Reads supported cmap variations and single-output ligatures."""
    font = TTFont(path, fontNumber=0, recalcTimestamp=False)
    reverse = {v: chr(k) for k, v in font.getBestCmap().items()}
    mapping = {}
    for sub in font["cmap"].tables:
        if sub.format != 14:
            continue
        for selector, rows in sub.uvsDict.items():
            for code, variant in rows:
                name = variant or font.getBestCmap().get(code)
                if name:
                    mapping[chr(code) + chr(selector)] = font.getGlyphID(name)
    if "GSUB" in font:
        features = font["GSUB"].table
        allowed = {
            i
            for row in features.FeatureList.FeatureRecord
            if row.FeatureTag in ("ccmp", "liga", "rlig")
            for i in row.Feature.LookupListIndex
        }
        for index in sorted(allowed):
            lookup = features.LookupList.Lookup[index]
            for sub in lookup.SubTable:
                for head, entries in getattr(sub, "ligatures", {}).items():
                    for lig in entries:
                        sequence = [head, *lig.Component]
                        if all(x in reverse for x in sequence):
                            label = "".join(reverse[x] for x in sequence)
                            mapping[label] = font.getGlyphID(lig.LigGlyph)
    raw = path.read_bytes()
    data = {
        "mappingVersion": 1,
        "face": 0,
        "unicode": "16.0.0",
        "mapping": mapping,
        "license": license_file.read_text(),
        "digest": hashlib.sha256(raw).hexdigest(),
    }
    header = json.dumps(data, sort_keys=True, separators=(",", ":")).encode()
    if (
        len(header) > 2 << 20
        or len(raw) > 30 << 20
        or not data["license"].strip()
    ):
        raise ValueError("字库、映射体积或许可异常")
    return struct.pack("!I", len(header)) + header + raw


def main() -> None:
    """Writes a public font pack and prints the SHA-256 of the entire pack."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("font", type=Path)
    parser.add_argument("license", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    raw = package(args.font, args.license)
    with args.output.open("xb") as stream:
        stream.write(raw)
    print(hashlib.sha256(raw).hexdigest())


if __name__ == "__main__":
    main()
