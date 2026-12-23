"""Bounded, serializable rules shared by both clients and offline removal."""

from __future__ import annotations

import json
import re

DEFAULT = {"groups": [{"count": 2, "sides": 6}], "modifier": 0}
MAX_CONFIG = 65536
STANDARD = (2, 4, 6, 8, 10, 12, 20, 100, "F")
_TOKEN = re.compile(
    r"(\d{0,3})d(10000|\d{1,4}|%|f)(?:(kh|kl|dh|dl)(\d{1,3}))?", re.IGNORECASE
)


class Invalid(ValueError):
    """A safe validation message for both clients."""


def require(valid: bool, message: str = "规则无效") -> None:
    """Raises Invalid for a malformed or out-of-budget input."""
    if not valid:
        raise Invalid(message)


def _integer(value, low: int, high: int) -> int:
    require(
        type(value) is int and low <= value <= high,
        f"请输入 {low} 至 {high} 的整数",
    )
    return value


def _keys(item, required: set, more: tuple = ()) -> None:
    require(
        isinstance(item, dict)
        and required <= item.keys() <= required.union(more)
    )


def match(value: int, cond: dict) -> bool:
    """Tests one outcome against a checked threshold."""
    limit = cond["target"]
    return {"=": value == limit, "<=": value <= limit, ">=": value >= limit}[
        cond["op"]
    ]


def outcomes(group: dict) -> range | list[int]:
    """Returns the supported values without expanding face weights."""
    sides = group["sides"]
    if sides == "custom":
        return [face["value"] for face in group["faces"]]
    if sides == "F":
        return [-1, 0, 1]
    return range(1, sides + 1)


def check(rule: dict, *, preview: bool = False) -> dict:
    """Validates a complete rule or raises Invalid before any sampling."""
    _keys(rule, {"groups", "modifier"})
    groups = rule["groups"]
    require(
        isinstance(groups, list) and 1 <= len(groups) <= 8,
        "请设置 1 至 8 个骰组",
    )
    _integer(rule["modifier"], -10000, 10000)
    total = extra = span = pool = 0
    for group in groups:
        _keys(
            group,
            {"count", "sides"},
            ("faces", "keep", "amount", "reroll", "explode", "success"),
        )
        count = _integer(group["count"], 1, 100)
        total += count
        sides = group["sides"]
        if sides == "custom":
            faces = group.get("faces")
            require(
                isinstance(faces, list) and 1 <= len(faces) <= 100,
                "自定义面数须在 1 至 100 之间",
            )
            values = set()
            for face in faces:
                _keys(face, {"value", "weight"})
                values.add(_integer(face["value"], -10000, 10000))
                _integer(face["weight"], 1, 10000)
            require(len(values) == len(faces), "相同面值请合并权重")
        else:
            require("faces" not in group)
            if sides != "F":
                _integer(sides, 2, 10000)
        values = outcomes(group)
        if "keep" in group:
            keep = group["keep"]
            require(keep in ("kh", "kl", "dh", "dl"))
            _integer(group.get("amount"), 1, count - int(keep.startswith("d")))
        else:
            require("amount" not in group)
        for key in ("reroll", "explode", "success"):
            if key not in group:
                continue
            cond = group[key]
            _keys(
                cond,
                {"op", "target"} | ({"depth"} if key != "success" else set()),
            )
            require(cond["op"] in ("=", "<=", ">="))
            _integer(cond["target"], -10000, 10000)
            if key != "success":
                _integer(cond["depth"], 1, 100)
                hits = sum(match(x, cond) for x in values)
                require(0 < hits < len(values), "重投和爆炸须匹配部分面值")
        cap = count * (1 + group.get("explode", {}).get("depth", 0))
        pool += cap
        extra += cap * (1 + group.get("reroll", {}).get("depth", 0)) - count
        if preview:
            span += cap * (max(0, max(values)) - min(0, min(values)))
            require(
                len(values) <= 100 and pool <= 20 and span <= 2000,
                "概率预算超限，请减少面数、颗数或爆炸深度",
            )
    require(total <= 100 and extra <= 100, "初始和额外抽样各限 100 次")
    return rule


def settings(config: dict) -> dict:
    """Validates the current rule and named presets, including size."""
    _keys(config, {"rule", "presets"})
    check(config["rule"])
    presets = config["presets"]
    require(
        isinstance(presets, list) and len(presets) <= 32, "最多保存 32 个预设"
    )
    names = set()
    for preset in presets:
        _keys(preset, {"name", "rule"})
        name = preset["name"]
        require(
            isinstance(name, str)
            and 1 <= len(name) <= 32
            and name.strip() == name
            and name.isprintable()
            and name not in names,
            "请填写不重复的预设名称",
        )
        names.add(name)
        check(preset["rule"])
    require(
        len(json.dumps(config).encode()) <= MAX_CONFIG - 256, "配置容量已满"
    )
    return config


def preferences(raw: bytes) -> dict:
    """Validates legacy or current settings for both service and boot helper."""
    saved = json.loads(raw)
    require(isinstance(saved, dict))
    if set(saved) == {"revision", "config"}:
        saved.update(backgroundEnabled=False, backgroundRevision="0")
    if set(saved) == {
        "revision",
        "config",
        "backgroundEnabled",
        "backgroundRevision",
    }:
        saved["autoStartEnabled"] = saved["backgroundEnabled"]
    _keys(
        saved,
        {
            "revision",
            "config",
            "backgroundEnabled",
            "backgroundRevision",
            "autoStartEnabled",
        },
    )
    require(type(saved["autoStartEnabled"]) is bool)
    settings(saved["config"])
    require(type(saved["backgroundEnabled"]) is bool)
    for name in ("revision", "backgroundRevision"):
        value = saved[name]
        require(
            isinstance(value, str)
            and bool(re.fullmatch("0|[a-f0-9]{32}", value))
        )
    if saved["revision"] == "0":
        require(saved["config"] == {"rule": DEFAULT, "presets": []})
        require(saved["backgroundRevision"] != "0")
    if saved["backgroundRevision"] == "0":
        require(
            not saved["backgroundEnabled"] and not saved["autoStartEnabled"]
        )
    return saved


def parse(expression: str) -> dict:
    """Parses a restricted shortcut such as 4d6kh3+1d4-2 without eval."""
    require(
        isinstance(expression, str) and len(expression) <= 128,
        "公式最多 128 字符",
    )
    source = expression.replace(" ", "").lower()
    groups = []
    modifier = 0
    for part in re.split(r"(?=[+-])", source):
        piece = part.removeprefix("+")
        term = _TOKEN.fullmatch(piece)
        if term:
            count, side, keep, amount = term.groups()
            group = {
                "count": int(count or 1),
                "sides": "F"
                if side == "f"
                else 100
                if side == "%"
                else int(side),
            }
            if keep:
                group.update(keep=keep, amount=int(amount))
            groups.append(group)
        elif re.fullmatch(r"[+-]?\d{1,5}", part):
            modifier += int(part)
        else:
            raise Invalid("公式示例 4d6kh3+1d4-2")
    return check({"groups": groups, "modifier": modifier})


def label(rule: dict) -> str:
    """Produces a short read-only label. Advanced rules carry a star."""
    terms = []
    for g in rule["groups"]:
        side = "W" if g["sides"] == "custom" else g["sides"]
        text = (
            f"{g['count']}d{side}"
            + g.get("keep", "")
            + str(g.get("amount", ""))
        )
        if any(k in g for k in ("reroll", "explode", "success")):
            text += "*"
        terms.append(text)
    return "+".join(terms) + (
        f"{rule['modifier']:+d}" if rule["modifier"] else ""
    )
