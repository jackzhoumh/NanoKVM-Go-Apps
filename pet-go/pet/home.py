"""Family, game and inventory transactions around one pet provider."""

from __future__ import annotations

import secrets

from . import core, games, life, rules
from .rules import Invalid, require

AWAY_LIMIT = 8 * 3600
SCENES = ("草地", "湖畔", "黄昏")


def fresh() -> dict:
    """Returns a new empty family, without adopting on the user's behalf."""
    return {
        "generation": secrets.token_hex(16),
        "revision": 0,
        "pets": {},
        "current": "",
        "defaults": rules.switches(),
        "vacation": False,
        "inventory": {"meal": 8, "snack": 3, "pill": 2},
        "coins": 30,
        "scene": 0,
        "game": {},
        "events": [],
        "awayUsed": 0,
        "last": 0,
    }


def check(home: dict) -> None:
    """Validates fixed layout and references before using a stored family."""
    require(isinstance(home, dict) and set(home) == set(fresh()))
    rules.identifier(home["generation"])
    pets = home["pets"]
    require(type(pets) is dict and len(pets) <= rules.MAX_PETS)
    require(home["current"] in pets if pets else home["current"] == "")
    life.validate(pets)
    require(type(home["vacation"]) is bool)
    require(type(home["events"]) is list and len(home["events"]) <= 8)
    for item in home["events"]:
        require(
            isinstance(item, dict)
            and item.get("source") in ("touch", "web")
            and isinstance(item.get("note"), str)
            and isinstance(item.get("op"), str)
            and type(item.get("at", 0)) is int
            and item.get("petId") in pets
        )
    require(type(home["game"]) is dict)
    if home["game"]:
        games.check(home["game"])
    require(type(home["scene"]) is int and home["scene"] in range(len(SCENES)))
    require(home["inventory"].keys() == rules.SHOP.keys())
    for value in (
        home["coins"],
        home["revision"],
        home["last"],
        home["awayUsed"],
        *home["inventory"].values(),
    ):
        require(type(value) is int and value >= 0)
    template = rules.switches()
    require(home["defaults"].keys() == template.keys())
    for group, values in home["defaults"].items():
        require(values.keys() == template[group].keys())
        require(all(type(v) is bool for v in values.values()))
    for uid, pet in pets.items():
        rules.identifier(uid)
        rules.display_name(pet["name"])
        require(pet["kind"] in rules.SPECIES)
        require(type(pet["color"]) is int and pet["color"] in range(5))
        require(isinstance(pet["overrides"], dict))
        for group, fields in pet["overrides"].items():
            require(
                group in template and fields.keys() <= template[group].keys()
            )
            require(all(type(v) is bool for v in fields.values()))
        require(type(pet["paused"]) is bool)
        require(type(pet["wins"]) is int and pet["wins"] >= 0)
        require(
            type(pet["claimed"]) is int
            and 0 <= pet["claimed"] <= pet["wins"] // 3
            and type(pet["medals"]) is list
            and all(key in rules.GAMES for key in pet["medals"])
        )
        require(
            pet["state"] is None
            and pet["provider"] is None
            or type(pet["state"]) is dict
            and type(pet["provider"]) is str
        )
        if pet["state"] is not None:
            require(pet["provider"] == core.Provider.name)
            core.validate(pet["state"])
        require(type(pet["memories"]) is list and len(pet["memories"]) <= 24)
        require(all(type(v) is str and len(v) <= 1024 for v in pet["memories"]))


def advance(
    home: dict, now: int, away: bool, provider, *, automate: bool = True
) -> None:
    """Consumes an interval once, limiting only unattended care time."""
    last = home["last"] or now
    if now < last:
        return
    age = now - last
    home["last"] = now
    if home["vacation"]:
        return
    needs = age
    if away:
        needs = min(age, max(0, AWAY_LIMIT - home["awayUsed"]))
        home["awayUsed"] += needs
    if not age or not provider:
        return
    require(needs <= 7 * life.DAY, "请复核设备时钟")
    # Walk all pets in chronological order so a shared last meal cannot be
    # claimed by different pets when the same interval is split at restart.
    order = sorted(home["pets"])
    while age:
        step = (
            min(needs, life.CARE_PERIOD - last % life.CARE_PERIOD)
            if needs
            else age
        )
        for uid in order:
            pet = home["pets"][uid]
            if not pet["paused"] and pet["provider"]:
                policy = rules.effective(home, pet)
                life.update(
                    home,
                    pet,
                    last,
                    step,
                    min(needs, step),
                    away,
                    provider,
                    policy,
                    automate,
                )
        last += step
        age -= step
        needs = max(0, needs - step)


def _adopt(home, args, provider):
    require(len(home["pets"]) < rules.MAX_PETS, "家园已满")
    kind = args.get("kind")
    require(isinstance(kind, str) and kind in rules.SPECIES)
    name = rules.display_name(args.get("name", rules.SPECIES[kind][1]))
    uid = secrets.token_hex(16)
    home["pets"][uid] = {
        "kind": kind,
        "name": name,
        "color": len(home["pets"]) % len(rules.COLORS),
        "paused": False,
        "overrides": {},
        "wins": 0,
        "medals": [],
        "claimed": 0,
        "memories": [],
        "state": provider.create(kind, uid) if provider else None,
        "provider": provider.name if provider else None,
    }
    if provider:
        life.ensure(home["pets"][uid])
    home["current"] = uid
    home["game"] = {}
    return "欢迎新伙伴"


def _buy(home, args):
    key = args.get("item")
    require(isinstance(key, str) and key in rules.SHOP)
    cost = rules.SHOP[key][1]
    require(home["coins"] >= cost, "星币不足")
    require(home["inventory"][key] < 99, "背包已满")
    home["inventory"][key] += 1
    home["coins"] -= cost
    return "已放入背包"


def _game(home, pet, op, args, now):
    game = home["game"]
    if op == "stopGame":
        require(game and game["id"] == args.get("id"), "局次已变化")
        home["game"] = {}
        return "已结束游戏"
    require(rules.effective(home, pet)["manual"]["play"], "玩耍已关闭")
    if op == "startGame":
        require(not games.view(game, now), "已有进行中的游戏")
        home["game"] = games.start(args.get("key"), now)
        return "游戏开始"
    won, note = games.move(game, args, now)
    if not won:
        return note
    home["game"] = {}
    home["coins"] += 3
    pet["wins"] += 1
    if game["key"] not in pet["medals"]:
        pet["medals"].append(game["key"])
    return "完成游戏 星币加三"


def apply(home: dict, op: str, args: dict, now: int, provider) -> str:
    """Applies an authorized command to a disposable draft, returning a note."""
    if op != "adopt":
        require(home["current"], "请先领养")
    if op == "vacation":
        require(type(args.get("enabled")) is bool)
        home["vacation"] = args["enabled"]
        home["game"] = {}
        return "已休假" if home["vacation"] else "已结束休假"
    if op == "select":
        uid = args.get("target")
        require(isinstance(uid, str) and uid in home["pets"])
        if home["current"] != uid:
            home["current"] = uid
            home["game"] = {}
        return "已切换主宠"
    if op in ("adopt", "incubate"):
        require(not home["vacation"], "请先结束休假")
        note = _adopt(home, args, provider)
        if op == "incubate":
            life.ensure(home["pets"][home["current"]])["egg"] = life.EGG_SECONDS
            return "开始孵化"
        return note
    pet = home["pets"][home["current"]]
    if op in ("learning", "immortal", "autoCare"):
        return life.configure(pet, op, args)
    if op == "rename":
        pet["name"] = rules.display_name(args.get("name"))
        return "已改名"
    if op == "policy":
        rules.change_rule(home, pet, args)
        if not rules.effective(home, pet)["manual"]["play"]:
            home["game"] = {}
        return "已更新行为"
    if op == "pause":
        require(type(args.get("enabled")) is bool)
        pet["paused"] = args["enabled"]
        home["game"] = {}
        return "已暂停" if pet["paused"] else "已恢复"
    if op == "look":
        for key, values in (("color", rules.COLORS), ("scene", SCENES)):
            if key in args:
                require(
                    type(args[key]) is int and args[key] in range(len(values))
                )
                (pet if key == "color" else home)[key] = args[key]
        require(set(args) in ({"color"}, {"scene"}))
        return "装扮已更新"
    require(not home["vacation"] and not pet["paused"], "请先恢复养成")
    data = life.ensure(pet)
    state = pet["state"]
    uid = home["current"]
    if op == "rehatch":
        require(
            not state["alive"] and args.get("confirm") is True,
            "仅可为纪念伙伴重孵",
        )
        _adopt(home, {"kind": pet["kind"]}, provider)
        newborn = home["pets"][home["current"]]
        newborn["state"] = provider.revive(state, home["current"], pet["kind"])
        newborn["life"].update(egg=life.EGG_SECONDS, previous=uid)
        return "已保留纪念，开始重孵"
    require(state["alive"] and not data["egg"], "伙伴暂不可互动")
    if op in ("social", "pair"):
        other = args.get("target")
        peer = life.social(home, uid, other, op == "pair")
        if op == "pair":
            require(args.get("confirm") is True, "请确认双亲")
            _adopt(home, {"kind": pet["kind"]}, provider)
            life.inherit(home["pets"][home["current"]], pet, peer, uid, other)
            return "配对成功，开始孵化"
        for p, key in ((pet, other), (peer, uid)):
            require(rules.effective(home, p)["manual"]["play"], "玩耍已关闭")
            provider.apply(p, "play", rules.effective(home, p))
            life.feedback(p, "play")
            bonds = life.ensure(p)["bond"]
            bonds[key] = min(100, bonds.get(key, 0) + 1)
        life.progress(pet, now)
        return "一起玩耍"
    if op == "daily":
        require(
            now // life.DAY == data["taskDay"]
            and data["progress"] >= 3
            and data["reward"] < data["taskDay"],
            "今日任务未完成或已领取",
        )
        data["reward"] = data["taskDay"]
        home["coins"] += 2
        return "任务奖励两枚星币"
    if op == "letter":
        day = now // life.DAY
        require(day > data["letter"], "今日已读")
        data["letter"] = day
        detail = life.describe(pet, now)
        if detail["festival"]:
            return detail["festival"] + "快乐"
        return (
            "生日快乐"
            if detail["birthday"]
            else "来自" + life.PLACES[day % 3] + "的问候"
        )
    if op in ("startGame", "move", "stopGame"):
        require(not data["tripEnd"], "旅行尚未结束")
        before = pet["wins"]
        note = _game(home, pet, op, args, now)
        if pet["wins"] > before:
            life.progress(pet, now)
            life.feedback(pet, "play")
        return note
    if op == "claim":
        require(pet["wins"] // 3 > pet["claimed"], "再完成几局游戏")
        pet["claimed"] += 1
        home["coins"] += 5
        return "获得五枚星币"
    if op == "buy":
        return _buy(home, args)
    if op not in rules.ACTIONS:
        raise Invalid()
    policy = rules.effective(home, pet)
    require(policy["manual"][op], "该行为已关闭")
    require(provider and pet["state"] is not None, "养成核心不可用")
    item = {"feed": "meal", "snack": "snack", "medicine": "pill"}.get(op)
    if item:
        require(home["inventory"][item] > 0, "请先补充物品")
    if op == "travel":
        require(not data["tripEnd"] and not home["game"], "请先完成当前活动")
        destination = args.get("destination", home["scene"])
        require(
            type(destination) is int and destination in range(len(life.PLACES))
        )
        data.update(
            destination=destination,
            tripEnd=state["ageSeconds"] + life.TRAVEL_SECONDS,
        )
    message = provider.apply(pet, op, policy)
    life.feedback(pet, op)
    life.progress(pet, now)
    if item:
        home["inventory"][item] -= 1
    return message
