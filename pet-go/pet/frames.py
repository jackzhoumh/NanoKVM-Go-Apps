"""Random access to an installed Pet frame bank. No on-device image codecs."""

from __future__ import annotations

import struct
import zlib
from pathlib import Path

from . import rules

SIDE = 96
STEPS = 8
COUNT = STEPS * 48
HEADER = 4 + (COUNT + 1) * 4
SIZE = 31 * 3 + SIDE * SIDE


def read(folder: Path, kind: str, pose: int) -> list:
    """Decode just one cycle in a background worker, failing closed on damage."""
    rules.require(kind in rules.SPECIES and type(pose) is int and 0 <= pose < 48)
    path = folder / (kind + ".frames")
    rules.require(path.resolve() == path and path.is_file())
    result = []
    with path.open("rb") as stream:
        size = stream.seek(0, 2)
        rules.require(size % 2 == 0)
        length = size // 2
        rules.require(HEADER < length <= 1 << 20)
        stream.seek(0)
        header = bytes.fromhex(stream.read(2 * HEADER).decode("ascii"))
        rules.require(header[:4] == b"PET1")
        offsets = struct.unpack(f"<{COUNT + 1}I", header[4:])
        rules.require(offsets[0] == 0 and HEADER + offsets[-1] == length)
        rules.require(all(a < b for a, b in zip(offsets, offsets[1:])))
        first = STEPS * pose
        stream.seek(2 * (HEADER + offsets[first]))
        for i in range(first, first + STEPS):
            inflater = zlib.decompressobj()
            block = stream.read(2 * (offsets[i + 1] - offsets[i]))
            raw = bytes.fromhex(block.decode("ascii"))
            data = inflater.decompress(raw, SIZE + 1)
            rules.require(
                len(data) == SIZE and inflater.eof and not inflater.unused_data
                and max(data[93:]) <= 31
            )
            palette = {}
            for index in range(31):
                r, g, b = data[3 * index:3 * index + 3]
                palette[chr(index + 1)] = (r >> 3) << 11 | (g >> 2) << 5 | (b >> 3)
            pixels = data[93:].decode("latin1")
            rows = [pixels[n:n + SIDE] for n in range(0, len(pixels), SIDE)]
            result.append((rows, palette))
    return result
