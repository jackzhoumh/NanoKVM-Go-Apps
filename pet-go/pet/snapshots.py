"""Bounded home transfer format. Never serialize service or memory credentials."""

from __future__ import annotations

import json
import secrets
from copy import deepcopy

from . import core, home, life, rules
from .rules import require

LIMIT = 192 * 1024
OPS = frozenset(
    ("backup", "export", "previewImport", "commitImport", "cancelImport")
)
PET_KEYS = {
    "kind",
    "name",
    "color",
    "paused",
    "overrides",
    "wins",
    "medals",
    "claimed",
    "memories",
    "state",
    "provider",
    "life",
}
STATE_KEYS = {
    "version",
    "raw",
    "phase",
    "seed",
    "ageSeconds",
    "light",
    "water",
    "waterRemainder",
    "affection",
    "training",
    "trips",
    "cooldowns",
    "immortal",
    "needs",
    "stage",
    "asleep",
    "alive",
    "sick",
    "waste",
}


def portable(family: dict) -> dict:
    """Build an explicit export without memories, grants or transient play."""
    draft = deepcopy(family)
    draft.update(events=[], game={})
    for pet in draft["pets"].values():
        pet["memories"] = []
        if pet.get("life"):
            pet["life"].update(enabled=[], limit=0, coinLimit=0, offline=False)
    home.check(draft)
    return {"version": 1, "provider": core.Provider.name, "family": draft}


def _unique(rows):
    result = {}
    for key, value in rows:
        require(key not in result, "重复字段")
        result[key] = value
    return result


def decode(raw: bytes, *, local: bool) -> dict:
    """Validate all references before accepting a local or portable snapshot."""
    try:
        require(0 < len(raw) <= (512 * 1024 if local else LIMIT))
        document = json.loads(raw, object_pairs_hook=_unique)
        if local:
            draft = document
        else:
            require(set(document) == {"version", "provider", "family"})
            require(
                type(document["version"]) is int and document["version"] == 1
            )
            require(document["provider"] == core.Provider.name)
            draft = document["family"]
            require(not draft["events"] and not draft["game"])
        require(0 <= draft["awayUsed"] <= home.AWAY_LIMIT)
        require(all(value <= 99 for value in draft["inventory"].values()))
        for uid, pet in draft["pets"].items():
            require(set(pet) == PET_KEYS)
            require(pet["provider"] == core.Provider.name)
            require(set(pet["state"]) == STATE_KEYS)
            require(pet["life"]["previous"] != uid)
            require(
                all(
                    isinstance(v, int) and 0 <= v <= 100
                    for v in pet["state"]["needs"].values()
                )
            )
            if not local:
                require(pet["memories"] == [])
                require(
                    pet["life"]["enabled"] == [] and not pet["life"]["offline"]
                )
                require(pet["life"]["limit"] == 0)
                require(pet["life"].get("coinLimit", 0) == 0)
        home.check(draft)
        return draft
    except (
        TypeError,
        ValueError,
        KeyError,
        AttributeError,
        RecursionError,
        UnicodeError,
        OverflowError,
    ):
        raise rules.Invalid("备份格式或引用无效") from None


def switch(draft: dict, now: int) -> dict:
    """Invalidate old requests and grants; never charge the imported absence."""
    result = deepcopy(draft)
    result.update(
        generation=secrets.token_hex(16), last=now, game={}, awayUsed=0
    )
    for pet in result["pets"].values():
        pet["life"].update(enabled=[], limit=0, coinLimit=0, offline=False)
    return result
