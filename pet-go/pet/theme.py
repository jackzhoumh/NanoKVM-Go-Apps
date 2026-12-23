"""Inert, versioned pixel packs stored with the family, never executable."""

from __future__ import annotations

import hashlib
import json
import re

from . import rules

MAX_BYTES = 16 * 1024
SYMBOLS = "123456789abcdef"
LICENSES = ("Original", "CC0-1.0", "CC-BY-4.0")


def _unique(items):
    result = {}
    for key, value in items:
        rules.require(key not in result, "资源包字段重复")
        result[key] = value
    return result


def validate(pack: dict) -> None:
    """Validate the complete palette and all scene and character references."""
    rules.require(
        type(pack) is dict and set(pack) - {"materials"} == {
            "version", "title", "license", "palette", "actors", "scenery",
        }
    )
    version = pack["version"]
    rules.require(type(version) is int and version in (1, 2))
    rules.require(("materials" in pack) == (version == 2))
    rules.display_name(pack["title"])
    rules.require(pack["license"] in LICENSES)
    colors = pack["palette"]
    rules.require(
        type(colors) is list and 1 <= len(colors) <= len(SYMBOLS)
        and all(
            type(c) is str and re.fullmatch("#[a-fA-F0-9]{6}", c) for c in colors
        )
    )
    allowed = set("." + SYMBOLS[:len(colors)])
    if version == 2:
        materials = pack["materials"]
        rules.require(
            type(materials) is dict and materials
            and materials.keys() <= rules.SPECIES.keys()
        )
        for entry in materials.values():
            rules.require(
                type(entry) is dict
                and entry.keys() == {"accent", "roughness", "metalness"}
                and type(entry["accent"]) is int
                and 0 <= entry["accent"] < len(colors)
                and all(type(entry[f]) is int and 0 <= entry[f] <= 100
                        for f in ("roughness", "metalness")),
                "材质或调色板引用无效",
            )
    actors = pack["actors"]
    rules.require(
        type(actors) is dict and actors.keys() <= rules.SPECIES.keys()
        and len(actors) <= 4
    )
    for side, rows in [(16, pack["scenery"])] + [
        (48, value) for value in actors.values()
    ]:
        rules.require(
            type(rows) is list and len(rows) == side
            and all(
                type(row) is str and len(row) == side and set(row) <= allowed
                for row in rows
            )
            and any(row.strip(".") for row in rows),
            "资源包像素或调色板不匹配",
        )


def parse(raw: str) -> tuple[dict, str]:
    """Refuse oversized inputs, foreign objects, invalid rows and duplicate keys."""
    rules.require(type(raw) is str and len(raw) <= MAX_BYTES)
    try:
        data = raw.encode("utf-8")
        rules.require(len(data) <= MAX_BYTES)
        pack = json.loads(raw, object_pairs_hook=_unique)
        validate(pack)
    except (RecursionError, UnicodeError, ValueError, TypeError, KeyError):
        raise rules.Invalid("资源包格式错误，请核对版本、像素和许可") from None
    return pack, hashlib.sha256(data).hexdigest()


def palette(pack: dict) -> dict:
    result = {}
    for index, color in enumerate(pack["palette"]):
        r, g, b = bytes.fromhex(color[1:])
        result[SYMBOLS[index]] = (r >> 3) << 11 | (g >> 2) << 5 | (b >> 3)
    return result
