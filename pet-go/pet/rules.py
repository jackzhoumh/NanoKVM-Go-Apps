"""Pet protocol and deployment-safe settings. No imports from the application."""

from __future__ import annotations

import json
import re

SPECIES = {
    "fox": ("狐", "栗子"),
    "cat": ("猫", "小雨"),
    "rabbit": ("兔", "团团"),
    "dog": ("犬", "豆包"),
    "bear": ("熊", "松果"),
    "parrot": ("鹦鹉", "青柠"),
    "fish": ("金鱼", "泡泡"),
    "dolphin": ("海豚", "浪花"),
    "turtle": ("龟", "苔苔"),
    "gecko": ("守宫", "星点"),
    "dragon": ("龙", "云朵"),
    "unicorn": ("独角兽", "月牙"),
}
ACTIONS = {
    "feed": "喂食",
    "drink": "饮水",
    "stroke": "抚摸",
    "play": "玩耍",
    "wash": "洗护",
    "sleep": "睡觉",
    "wake": "唤醒",
    "medicine": "治疗",
    "snack": "零食",
    "light": "灯光",
    "clean": "清扫",
    "comfort": "安抚",
    "train": "管教",
    "travel": "旅行",
}
NEEDS = {
    "food": "饱腹",
    "water": "水分",
    "joy": "心情",
    "energy": "精力",
    "hygiene": "清洁",
    "health": "健康",
}
GAMES = {
    "catch": "抛接果实",
    "chase": "萤火追逐",
    "bubble": "泡泡消除",
    "pair": "翻牌记忆",
    "beat": "节拍脚印",
    "search": "草丛寻找",
    "rain": "雨滴反应",
    "puzzle": "回家拼图",
}
SHOP = {"meal": ("主食", 2), "snack": ("零食", 3), "pill": ("药品", 5)}
COLORS = ("湖绿", "蜜橙", "海蓝", "樱粉", "葡萄")
RUNTIME = ("autoStartEnabled", "backgroundEnabled")
DEFAULTS = {
    "autoStartEnabled": False,
    "backgroundEnabled": False,
    "runRevision": "0",
}
MAX_PETS = len(SPECIES)
MAX_CONFIG = 65536


class Invalid(ValueError):
    """A fixed, user-safe reason for a rejected command."""


def require(condition: object, reason: str = "请求无效") -> None:
    """Raises Invalid for a violated protocol invariant."""
    if not condition:
        raise Invalid(reason)


def identifier(value: object) -> str:
    """Returns a validated client request id or raises Invalid."""
    require(isinstance(value, str) and re.fullmatch("[a-f0-9]{32}", value))
    return value


def preferences(raw: bytes) -> dict:
    """Validates settings before startup and standalone removal."""
    require(len(raw) <= MAX_CONFIG)
    result = json.loads(raw)
    require(type(result) is dict and result.keys() == DEFAULTS.keys())
    require(all(type(result[k]) is bool for k in RUNTIME))
    if result["runRevision"] != "0":
        identifier(result["runRevision"])
    return result


def display_name(value: object) -> str:
    """Returns a short visible pet name, never markup or a path."""
    require(
        isinstance(value, str)
        and re.fullmatch(r"[一-鿿A-Za-z0-9]{1,6}", value),
        "名字限六个汉字或字母数字",
    )
    return value


def switches() -> dict:
    """Returns a fresh family template, separate from per-pet overrides."""
    return {
        "manual": dict.fromkeys(ACTIONS, True),
        "needs": dict.fromkeys(NEEDS, True),
        "auto": {"wander": True, "nap": True, "greet": True},
    }


def effective(home: dict, pet: dict) -> dict:
    """Resolves explicit per-pet settings over the current family defaults."""
    return {
        kind: defaults | pet["overrides"].get(kind, {})
        for kind, defaults in home["defaults"].items()
    }


def change_rule(home: dict, pet: dict, args: dict) -> None:
    """Updates one allowlisted switch, preserving other scopes."""
    group, field = args.get("group"), args.get("field")
    require(isinstance(group, str) and group in home["defaults"])
    require(isinstance(field, str) and field in home["defaults"][group])
    require(set(args) == {"group", "scope", "field", "enabled"})
    enabled = args["enabled"]
    if args["scope"] == "home":
        require(type(enabled) is bool)
        home["defaults"][group][field] = enabled
    else:
        require(args["scope"] == "pet")
        overrides = pet["overrides"].setdefault(group, {})
        if enabled is None:
            overrides.pop(field, None)
        else:
            require(type(enabled) is bool)
            overrides[field] = enabled
