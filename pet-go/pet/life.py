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
    "sleep": ("energy", 18, None),
    "wake": ("energy", 100, None),
    "light": ("energy", 100, None),
    "play": ("joy", 45, None),
}
# Optional local errands have separate grants. They are never purchases.
ERRANDS = {
    "dailyTask": "做日常",
    "daily": "领日奖",
    "explorationReward": "领探索",
    "claim": "领奖励",
}
PLAN = {key: rules.ACTIONS[key] for key in CARE} | ERRANDS
TRAITS = ("coat", "ears", "tail", "build", "temper", "preference")
TEMPER = ("安静", "活泼", "亲人", "好奇", "勇敢")
PLACES = ("河岸", "林间", "小屋")
PROMPTS = {
    "off": "关闭", "greeting": "问候", "story": "故事",
    "reminder": "提醒", "journal": "日记",
}
OPS = {
    "social",
    "gift",
    "pair",
    "rehatch",
    "immortal",
    "learning",
    "autoCare",
    "localPrompt",
    "daily",
    "celebrate",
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
        "localPrompt": "off",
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
        "celebration": -1,
        "journalDay": -1,
        "keepsakes": 0,
        "careDay": -1,
        "spent": 0,
        "usedItems": 0,
        "itemLimit": 12,
        "coinLimit": 0,
        "usedCoins": 0,
        "autoTasks": 0,
        "autoPlays": 0,
        "explored": -1,
        "explorationReward": -1,
        "limit": 0,
        "enabled": [],
        "offline": False,
        "lastCare": "",
        "lastCareAt": -1,
        "branches": {},
        "lastPair": -1,
        "grace": 0,
        "misses": 0,
        "urgent": False,
    }


ADDITIONS = {
    "journalDay": -1,
    "celebration": -1, "keepsakes": 0,
    "coinLimit": 0, "usedCoins": 0, "autoTasks": 0,
    "lastCareAt": -1, "usedItems": 0, "itemLimit": 12, "autoPlays": 0,
    "explored": -1, "explorationReward": -1, "localPrompt": "off",
}


def ensure(pet: dict) -> dict:
    """Lazily upgrade old pet profiles inside an isolated draft."""
    if "life" not in pet:
        pet["life"] = fresh(pet["state"]["seed"])
    if not ADDITIONS.keys() <= pet["life"].keys():
        pet["life"] = ADDITIONS | pet["life"]
    return pet["life"]


def validate(pets: dict) -> None:
    """Validate bounded, acyclic relations and local activity ledgers."""
    template = fresh(1)
    for uid, pet in pets.items():
        if "life" not in pet:
            continue
        data = pet["life"]
        require(isinstance(pet.get("state"), dict))
        require(type(data) is dict)
        # Never mutate the loaded record. SQLite conflict checks compare
        # its original bytes until the first successful write.
        data = ADDITIONS | data
        require(data.keys() == template.keys())
        for key, default in template.items():
            value = data[key]
            require(type(value) is type(default))
            if type(default) is int:
                require(min(default, 0) <= value < 2**63)
        require(data["version"] == 1 and data["genes"].keys() == set(TRAITS))
        require(data["localPrompt"] in PROMPTS)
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
        require(data["itemLimit"] <= 12 and data["usedItems"] <= data["spent"])
        require(data["coinLimit"] <= 12 and data["usedCoins"] <= data["spent"])
        require(data["explorationReward"] <= data["explored"])
        require(data["progress"] <= 3 and data["grace"] <= 3600)
        require(all(n <= 100 for n in data["experience"].values()))
        require(data["egg"] == 0 or pet["state"]["ageSeconds"] == 0)
        require(set(data["enabled"]) <= PLAN.keys())
        require(len(set(data["enabled"])) == len(data["enabled"]))
        require(data["lastCare"] in ("", *PLAN))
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
    if op == "localPrompt":
        choice = args.get("mode")
        require(type(choice) is str and choice in PROMPTS)
        data["localPrompt"] = choice
        return "主动陪伴 " + PROMPTS[choice]
    if op == "autoCare":
        enabled, limit = args.get("actions"), args.get("limit")
        require(isinstance(enabled, list) and len(enabled) <= len(PLAN))
        require(all(isinstance(x, str) and x in PLAN for x in enabled))
        require(len(set(enabled)) == len(enabled))
        require(type(limit) is int and 0 <= limit <= 12)
        item_limit = args.get("itemLimit", data["itemLimit"])
        require(type(item_limit) is int and 0 <= item_limit <= 12)
        coin_limit = args.get("coinLimit", 0)
        require(type(coin_limit) is int and 0 <= coin_limit <= 12)
        require(type(args.get("offline")) is bool)
        require(not enabled or limit > 0, "请设置每日上限")
        data.update(
            enabled=sorted(enabled),
            limit=limit,
            itemLimit=item_limit,
            coinLimit=coin_limit,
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


def prompt(family: dict, now: int, *, visible: bool) -> str:
    """Generate only local, on-screen text for the selected active pet."""
    pet = family["pets"].get(family["current"])
    if not visible or not pet or family["vacation"] or family["game"] or pet["paused"]:
        return ""
    data = pet.get("life", {})
    mode = data.get("localPrompt", "off")
    state = pet.get("state")
    if (
        mode == "off" or not state or not state["alive"] or state["asleep"]
        or data["egg"] or not pet["policy"]["auto"]["greet"]
        or not 7 <= time.localtime(now).tm_hour < 22
    ):
        return ""
    detail = pet["activity"]
    if mode == "greeting":
        return (detail["festival"] + "快乐" if detail["festival"]
                else "今天也一起散步吧")
    if mode == "journal":
        return f"今日互动 {detail['task']}/3" + (" 已探索" if detail["explored"] else "")
    if mode == "reminder":
        for key in ("medicine", "drink", "feed", "sleep", "clean"):
            field, threshold, _ = CARE[key]
            if pet["policy"]["needs"][field] and state["needs"][field] <= threshold:
                return "需要" + rules.ACTIONS[key] + "啦"
        return ""
    return ("萤火虫照亮了林间小路", "小鱼把月光藏进水里", "云朵寄来一片树叶")[
        (now // CARE_PERIOD + state["seed"]) % 3
    ]


def reward(family, pet, now, key):
    """Settle a manual or delegated ordinary reward using the same ledger."""
    day = now // DAY
    data = ensure(pet)
    if key == "daily":
        require(
            day == data["taskDay"] and data["progress"] == 3
            and data["reward"] < day,
            "今日任务未完成或已领取",
        )
        data["reward"] = day
        family["coins"] += 2
        return "任务奖励两枚星币"
    if key == "explorationReward":
        require(data["explored"] == day and data["explorationReward"] < day,
                "今日旅行未完成或已经领取")
        require(family["inventory"]["snack"] < 99, "背包已满")
        data["explorationReward"] = day
        family["inventory"]["snack"] += 1
        return "今日探索奖励一份零食"
    require(key == "claim" and pet["wins"] // 3 > pet["claimed"], "再完成几局游戏")
    pet["claimed"] += 1
    family["coins"] += 5
    return "获得五枚星币"


def _errand(family, pet, now, policy, provider, data):
    """Try claims first, then one authorized local training session."""
    for key in ("daily", "explorationReward", "claim"):
        if key in data["enabled"]:
            try:
                reward(family, pet, now, key)
            except rules.Invalid:
                continue
            return key
    if (
        "dailyTask" not in data["enabled"]
        or data["taskDay"] > now // DAY
        or data["taskDay"] == now // DAY and data["progress"] >= 3
        or data["usedCoins"] >= data["coinLimit"]
        or not family["coins"] or not policy["needs"]["energy"]
        or not policy["needs"]["joy"] or pet["state"]["needs"]["energy"] < 30
    ):
        return ""
    try:
        provider.apply(pet, "play", policy)
    except rules.Invalid:
        return ""
    family["coins"] -= 1
    data["usedCoins"] += 1
    data["autoTasks"] += 1
    progress(pet, now)
    return "dailyTask"


def _care(family, pet, now, provider, policy, *, proposal=None):
    data = ensure(pet)
    state = pet["state"]
    day = now // DAY
    if day > data["careDay"]:
        data.update(careDay=day, spent=0, usedItems=0, usedCoins=0)
    if (
        day != data["careDay"]
        or data["spent"] >= data["limit"]
        or data["lastCareAt"] >= 0 and now - data["lastCareAt"] < CARE_PERIOD
    ):
        return False
    for key in ("medicine", "feed", "drink", "clean", "comfort",
                "sleep", "wake", "light", "play"):
        need, threshold, item = CARE[key]
        if (
            (proposal is not None and proposal != key)
            or key not in data["enabled"]
            or not policy["needs"][need]
            or state["needs"][need] > threshold
            or item and (not family["inventory"][item]
                         or data["usedItems"] >= data["itemLimit"])
            or state["asleep"] and key not in ("wake", "light")
            or key == "wake" and (not state["asleep"] or state["needs"]["energy"] < 85)
            or key == "light" and state["light"] != state["asleep"]
            or key == "play" and (
                not policy["needs"]["energy"] or state["needs"]["energy"] < 30
            )
        ):
            continue
        try:
            provider.apply(pet, key, policy)
        except rules.Invalid:
            continue
        if item:
            family["inventory"][item] -= 1
            data["usedItems"] += 1
        if key == "play":
            data["autoPlays"] += 1
        break
    else:
        if proposal is not None or state["asleep"]:
            return False
        key = _errand(family, pet, now, policy, provider, data)
        if not key:
            return False
    data["spent"] += 1
    data["lastCare"] = key
    data["lastCareAt"] = now
    return True


def propose(family, now: int, provider, action: str) -> bool:
    """Apply at most one authorized suggestion on the transaction draft."""
    require(isinstance(action, str) and action in CARE)
    pet = family["pets"][family["current"]]
    data = ensure(pet)
    if (
        family["vacation"] or family["game"] or pet["paused"]
        or data["egg"] or data["tripEnd"] or not pet["state"]["alive"]
        or now < family["last"]
    ):
        return False
    return _care(
        family, pet, now, provider, rules.effective(family, pet),
        proposal=action,
    )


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
        returned_at = start + age - (current - data["tripEnd"])
        data["explored"] = max(data["explored"], returned_at // DAY)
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
        season=("冬", "春", "夏", "秋")[date.tm_mon % 12 // 3],
        celebrated=data["celebration"] >= day,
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
        explored=data["explored"] == day,
        explorationClaimed=data["explorationReward"] >= day,
        mail=data["letter"] < day,
        period="白天" if 6 <= date.tm_hour < 18 else "夜晚",
        weather=("晴", "小雨", "多云")[(day + state["seed"]) % 3],
        birthday=bool(
            state["ageSeconds"] // DAY and state["ageSeconds"] // DAY % 365 == 0
        ),
    )
