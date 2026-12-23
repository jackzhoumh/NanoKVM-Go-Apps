"""Pet family relationships, local events and authorized care around epet."""

from __future__ import annotations

import hashlib
import time

from . import rules
from .rules import require

DAY = 86400
EGG_SECONDS = 600
TRAVEL_SECONDS = 1800
CARE_PERIOD = 900
CARE = {
    "feed": ("food", 55, "meal"),
    "drink": ("water", 50, None),
    "clean": ("hygiene", 35, None),
    "comfort": ("joy", 40, None),
    "medicine": ("health", 39, "pill"),
}
TRAITS = ("coat", "ears", "tail", "build", "temper", "preference")
TEMPER = ("安静", "活泼", "亲人", "好奇", "勇敢")
PLACES = ("河岸", "林间", "小屋")
OPS = {
    "social",
    "pair",
    "rehatch",
    "immortal",
    "learning",
    "autoCare",
    "daily",
    "letter",
    "incubate",
}


def fresh(seed: int) -> dict:
    """Return new personal data. Authorization is never inherited."""
    return {
        "version": 1,
        "genes": {k: (seed >> (i * 4)) % 5 for i, k in enumerate(TRAITS)},
        "parents": [],
        "previous": "",
        "learning": True,
        "experience": {},
        "lastFeedback": {},
        "bond": {},
        "egg": 0,
        "tripEnd": 0,
        "destination": 0,
        "returned": 0,
        "letter": -1,
        "taskDay": -1,
        "progress": 0,
        "reward": -1,
        "careDay": -1,
        "spent": 0,
        "limit": 0,
        "enabled": [],
        "offline": False,
        "lastCare": "",
        "branches": {},
        "lastPair": -1,
        "grace": 0,
        "misses": 0,
        "urgent": False,
    }


def ensure(pet: dict) -> dict:
    """Lazily upgrade old pet profiles inside an isolated draft."""
    if "life" not in pet:
        pet["life"] = fresh(pet["state"]["seed"])
    return pet["life"]


def validate(pets: dict) -> None:
    """Validate bounded, acyclic relations and local activity ledgers."""
    template = fresh(1)
    for uid, pet in pets.items():
        if "life" not in pet:
            continue
        data = pet["life"]
        require(isinstance(pet.get("state"), dict))
        require(type(data) is dict and data.keys() == template.keys())
        for key, default in template.items():
            value = data[key]
            require(type(value) is type(default))
            if type(default) is int:
                require(min(default, 0) <= value < 2**63)
        require(data["version"] == 1 and data["genes"].keys() == set(TRAITS))
        require(
            all(
                type(v) is int and v in range(5) for v in data["genes"].values()
            )
        )
        require(len(data["parents"]) in (0, 2))
        require(len(set(data["parents"])) == len(data["parents"]))
        require(not data["previous"] or data["previous"] in pets)
        require(uid not in data["bond"] and data["bond"].keys() <= pets.keys())
        require(
            all(type(v) is int and 0 <= v <= 100 for v in data["bond"].values())
        )
        for k in ("experience", "lastFeedback"):
            require(data[k].keys() <= rules.ACTIONS.keys())
            require(
                all(type(v) is int and 0 <= v < 2**63 for v in data[k].values())
            )
        require(data["limit"] <= 12 and data["spent"] <= 12)
        require(data["progress"] <= 3 and data["grace"] <= 3600)
        require(all(n <= 100 for n in data["experience"].values()))
        require(data["egg"] == 0 or pet["state"]["ageSeconds"] == 0)
        require(set(data["enabled"]) <= CARE.keys())
        require(len(set(data["enabled"])) == len(data["enabled"]))
        require(data["lastCare"] in ("", *CARE))
        require(data["destination"] in range(len(PLACES)))
        require(data["egg"] <= EGG_SECONDS)
        require(data["careDay"] <= 2**31 and data["taskDay"] <= 2**31)
        require(data["lastPair"] <= pet["state"]["ageSeconds"])
        require(data["tripEnd"] <= pet["state"]["ageSeconds"] + TRAVEL_SECONDS)
        if data["previous"]:
            require(not pets[data["previous"]]["state"]["alive"])

        require(data["branches"].keys() <= {"少年", "成年", "老年"})
        require(
            all(
                type(v) is int and 0 <= v <= 100
                for v in data["branches"].values()
            )
        )
        ancestors(pets, uid)


def ancestors(pets: dict, uid: str, path=()) -> set:
    """Find all parents and grandparents, rejecting loops and missing links."""
    require(uid in pets and uid not in path and len(path) < rules.MAX_PETS)
    lineage = pets[uid].get("life", {})
    result = {uid}
    for parent in lineage.get("parents", []):
        result.update(ancestors(pets, parent, path + (uid,)))
    return result


def feedback(pet: dict, action: str) -> None:
    """Learn successful choices with diminishing returns for repetitions."""
    data = ensure(pet)
    if not data["learning"]:
        return
    age = pet["state"]["ageSeconds"]
    last = data["lastFeedback"].get(action, -DAY)
    amount = 1 if age - last < 600 else 3
    data["experience"][action] = min(
        100, data["experience"].get(action, 0) + amount
    )
    data["lastFeedback"][action] = age


def progress(pet: dict, now: int) -> None:
    """Count committed manual actions once in the current calendar window."""
    data = ensure(pet)
    day = now // DAY
    if day > data["taskDay"]:
        data["taskDay"], data["progress"] = day, 0
    if day == data["taskDay"]:
        data["progress"] = min(3, data["progress"] + 1)


def configure(pet: dict, op: str, args: dict) -> str:
    """Apply explicit per-pet authorizations without resetting spent credits."""
    data = ensure(pet)
    require(args.get("confirm") is True, "请确认变更")
    if op == "autoCare":
        enabled, limit = args.get("actions"), args.get("limit")
        require(isinstance(enabled, list) and len(enabled) <= len(CARE))
        require(all(isinstance(x, str) and x in CARE for x in enabled))
        require(len(set(enabled)) == len(enabled))
        require(type(limit) is int and 0 <= limit <= 12)
        require(type(args.get("offline")) is bool)
        require(not enabled or limit > 0, "请设置每日上限")
        data.update(
            enabled=sorted(enabled),
            limit=limit,
            offline=bool(enabled) and args["offline"],
        )
        return "已更新自动照料"
    enabled = args.get("enabled")
    require(type(enabled) is bool)
    if op == "immortal":
        require(pet["state"]["alive"], "请重孵新伙伴")
        pet["state"]["immortal"] = enabled
        return "已更新不死模式"
    data["learning"] = enabled
    return "已更新学习设置"


def _care(family, pet, now, provider, policy):
    data = ensure(pet)
    state = pet["state"]
    day = now // DAY
    if day > data["careDay"]:
        data.update(careDay=day, spent=0)
    if day != data["careDay"] or data["spent"] >= data["limit"]:
        return
    for key in ("medicine", "feed", "drink", "clean", "comfort"):
        need, threshold, item = CARE[key]
        if (
            key not in data["enabled"]
            or not policy["needs"][need]
            or state["needs"][need] > threshold
            or item
            and not family["inventory"][item]
        ):
            continue
        try:
            provider.apply(pet, key, policy)
        except rules.Invalid:
            continue
        if item:
            family["inventory"][item] -= 1
        data["spent"] += 1
        data["lastCare"] = key
        break


def update(family, pet, start, age, needs, away, provider, policy, automate):
    """Apply a deterministic time slice between calendar and care boundaries."""
    data = ensure(pet)
    state = pet["state"]
    if not state["alive"]:
        return
    if data["egg"]:
        remaining = min(age, data["egg"])
        data["egg"] -= remaining
        age -= remaining
        needs = max(0, needs - remaining)
        start += remaining
        if not age:
            return
    if not away and data["grace"]:
        protected = min(age, data["grace"])
        provider.advance(pet, protected, min(needs, protected), True, policy)
        data["grace"] -= protected
        age -= protected
        needs = max(0, needs - protected)
        start += protected
    provider.advance(pet, age, needs, away, policy)
    if away and state["needs"]["health"] <= 1:
        data["grace"] = 3600
    current = state["ageSeconds"]
    if data["tripEnd"] and current >= data["tripEnd"]:
        data["tripEnd"] = 0
        data["returned"] += 1
        family["coins"] += 2
    for stage, minimum in (
        ("少年", DAY),
        ("成年", 3 * DAY),
        ("老年", 30 * DAY),
    ):
        if current >= minimum and stage not in data["branches"]:
            data["branches"][stage] = max(
                0,
                min(
                    100,
                    state["affection"]
                    + state["training"] // 2
                    + len(pet["medals"]) * 4
                    + data["genes"]["temper"]
                    - data["misses"] * 2,
                ),
            )
    if not state["alive"] or not needs:
        return
    at = start + needs
    if at % CARE_PERIOD == 0:
        if (
            automate
            and data["enabled"]
            and (not away or data["offline"])
            and not family["game"]
            and not data["tripEnd"]
        ):
            _care(family, pet, at, provider, policy)
        urgent = any(
            enabled and state["needs"][key] < 15
            for key, enabled in policy["needs"].items()
        )
        if urgent and not data["urgent"]:
            data["misses"] += 1
        data["urgent"] = urgent


def social(family: dict, owner: str, other: str, pairing: bool) -> dict:
    """Validate both identities before any shared interaction or pairing."""
    pets = family["pets"]
    require(isinstance(other, str) and other in pets and owner != other)
    require(not family["game"], "请先结束游戏")
    for key in (owner, other):
        pet = pets[key]
        state = pet["state"]
        data = ensure(pet)
        require(
            not pet["paused"]
            and state["alive"]
            and not state["asleep"]
            and not data["egg"]
            and not data["tripEnd"],
            "伙伴忙碌",
        )
        if pairing:
            require(
                state["stage"] == "成年"
                and not state["sick"]
                and state["needs"]["health"] >= 60,
                "仅健康成年伙伴可配对",
            )
            require(
                data["lastPair"] < 0
                or state["ageSeconds"] - data["lastPair"] >= DAY,
                "配对冷却中",
            )
    if pairing:
        require(
            ancestors(pets, owner).isdisjoint(ancestors(pets, other)),
            "亲缘关系不允许配对",
        )
    return pets[other]


def inherit(child, left, right, first, second):
    """Sample inherited traits from the two parents only, with bounded mutations."""
    data = ensure(child)
    data["egg"] = EGG_SECONDS
    data["parents"] = [first, second]
    for key in TRAITS:
        roll = hashlib.sha256(
            f"{child['state']['seed']}:{key}".encode()
        ).digest()
        parent = left if roll[0] % 2 else right
        inherited = parent["life"]["genes"][key]
        data["genes"][key] = (inherited + int(roll[1] < 13)) % 5
    child["color"] = data["genes"]["coat"]
    for parent in (left, right):
        parent["life"]["lastPair"] = parent["state"]["ageSeconds"]


def describe(pet: dict, now: int) -> dict:
    """Return user-visible, non-secret activity details."""
    state = pet["state"]
    data = ensure(pet)
    day = now // DAY
    scores = data["experience"]
    best = max(scores, key=lambda k: (scores[k], k), default="")
    stage = state["stage"]
    date = time.localtime(now)
    return dict(
        festival={(1, 1): "新年", (5, 1): "劳动节", (10, 1): "国庆"}.get(
            (date.tm_mon, date.tm_mday), ""
        ),
        stage="蛋" if data["egg"] else stage,
        branch=(
            ("亲和" if data["branches"][stage] >= 30 else "独立")
            if stage in data["branches"]
            else ""
        ),
        nature=TEMPER[data["genes"]["temper"]],
        preference=rules.ACTIONS.get(best, "待观察"),
        location=PLACES[data["destination"]],
        remaining=max(0, data["tripEnd"] - state["ageSeconds"]),
        task=data["progress"] if day == data["taskDay"] else 0,
        claimed=data["reward"] >= day,
        mail=data["letter"] < day,
        period="白天" if 6 <= date.tm_hour < 18 else "夜晚",
        weather=("晴", "小雨", "多云")[(day + state["seed"]) % 3],
        birthday=bool(
            state["ageSeconds"] // DAY and state["ageSeconds"] // DAY % 365 == 0
        ),
    )
