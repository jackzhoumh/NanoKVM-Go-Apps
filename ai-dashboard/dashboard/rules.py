"""Standalone settings and ownership checks, also used after OEM removal."""

from __future__ import annotations

import json
import os
import re
import secrets
import stat
from pathlib import Path

# The deployment journal also stores the previous file in base64.
SETTINGS_LIMIT = 2 << 20
APP = "ai-dashboard"
PACKAGE = "io.github.jackzhoumh.ai_dashboard"
PROVIDERS = {
    "chat": "OpenAI Chat",
    "responses": "OpenAI Responses",
    "messages": "Anthropic Messages",
    "gemini": "Google Gemini",
    "xai": "xAI Responses",
}
SITES = {
    "OpenAI": "https://chatgpt.com/",
    "Claude": "https://claude.ai/",
    "Antigravity": "https://antigravity.google/",
    "Grok": "https://grok.com/",
}
RESTRICTIONS = {
    "OpenAI": "可在网页连接电脑端 Codex，会话功能待真账号验证",
    "Claude": "请在电脑端 Claude Code 登录，尚无可用的远程会话适配器",
    "Antigravity": "电脑端共用活动登录，远程切换与查额未接通",
    "Grok": "请在电脑端 Grok 登录，远程会话与查额未接通",
}
LABEL = re.compile(r"[\w. -]{1,40}")
MODEL = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,127}")
# For ownership checks during legacy cleanup only. Never resolve these paths.
_LEGACY = ("relay", "updater", "prices.json", "uplot.js", "uplot.css")
PRICE_FILES = ("a.json", "b.json", "c.json")
PRICE_LIMIT = 4 << 20
PRICE_ACTIONS = ("updatePrices", "importPrices", "rollbackPrices")


class Invalid(ValueError):
    """A sanitized refusal that can be displayed to the operator."""


class PriceRefusal(Invalid):
    """A paid target was refused before transmitting any content."""


class Conflict(Invalid):
    """A write against an outdated snapshot."""


def require(ok: object, reason: str = "参数无效") -> None:
    """Rejects failed checks with a fixed, safe message."""
    if not ok:
        raise Invalid(reason)


def number(value: object, least: int, most: int) -> int:
    """Accepts only bounded JSON integers, never booleans."""
    require(type(value) is int and least <= value <= most)
    return value


def text(value: object, pattern=LABEL) -> str:
    """Checks bounded names used for display or dispatch."""
    require(isinstance(value, str) and pattern.fullmatch(value))
    require(value.strip() == value and value not in (".", ".."))
    return value


VENDORS = {
    "chat": "OpenAI",
    "responses": "OpenAI",
    "messages": "Anthropic",
    "gemini": "Google",
    "xai": "xAI",
}


def initial_model(account: dict) -> dict:
    """Build a stable binding for a legacy single-model account."""
    return dict(
        ref=secrets.token_hex(8),
        target=account["target"],
        model=account["model"],
        enabled=True,
    )


def migrate_models(cfg: dict) -> None:
    """Preserve aliases, credential labels, history and route membership."""
    for name, account in cfg["accounts"].items():
        account.setdefault("alias", name)
        if "models" not in account:
            account["models"] = [initial_model(account)]
            account["defaultModelRef"] = account["models"][0]["ref"]
    for group in cfg["groups"].values():
        group["bindings"] = {
            a["id"]: a["defaultModelRef"]
            for n in group["members"]
            for a in (cfg["accounts"][n],)
        }
    cfg["version"] = 4


def defaults() -> dict:
    """Returns independent defaults for a new installation."""
    return dict(
        version=4,
        revision=0,
        autoStartEnabled=False,
        backgroundEnabled=True,
        externalEnabled=False,
        historyEnabled=False,
        historyEpoch=0,
        historyPauses=[],
        clearingHistory=False,
        accounts={},
        identities={},
        groups={},
        grants={},
        otp="",
        priceAutoUpdate=True,
        priceUpdateHours=24,
        pricePaused=False,
        priceSlots=[],
    )


def preferences(raw: bytes) -> dict:
    """Validates recovered settings without ever decrypting user secrets."""
    data = json.loads(raw)
    basic = defaults()
    require(isinstance(data, dict))
    version = number(data.get("version"), 1, 4)
    if version < 3:
        if version == 1:
            require("identities" not in data)
            data["identities"] = {}
        # An older component approval never authorizes a price feed.
        require(
            not (
                {
                    "priceAutoUpdate",
                    "priceUpdateHours",
                    "pricePaused",
                    "priceSlots",
                }
                & data.keys()
            )
        )
        require(type(data.pop("checkUpdates", None)) is bool)
        require(type(data.pop("autoUpdate", None)) is bool)
        hours = number(data.pop("updateHours", None), 1, 720)
        data.update(
            priceAutoUpdate=False,
            priceUpdateHours=hours,
            pricePaused=False,
            priceSlots=[],
        )
    pauses = data.setdefault("historyPauses", [])
    require(type(pauses) is list and len(pauses) <= 128)
    for i, span in enumerate(pauses):
        require(type(span) is list and len(span) == 2)
        start = number(span[0], 0, 2**53 - 1)
        if span[1] is None:
            require(i == len(pauses) - 1 and not data["historyEnabled"])
        else:
            number(span[1], start, 2**53 - 1)
    data.setdefault("historyEpoch", 0)
    data.setdefault("clearingHistory", False)
    number(data["historyEpoch"], 0, 2**53 - 1)
    require(data.keys() == basic.keys())
    require(all(type(data[k]) is type(v) for k, v in basic.items()))
    number(data["revision"], 0, 2**53 - 1)
    number(data["priceUpdateHours"], 1, 720)
    require(not (data["priceAutoUpdate"] and data["pricePaused"]))
    slots = data["priceSlots"]
    require(len(slots) in (0, 2))
    seen = set()
    for item in slots:
        if item is None:
            continue
        require(
            type(item) is dict and set(item) == {"file", "sha256", "source"}
        )
        require(item["file"] in PRICE_FILES and item["file"] not in seen)
        seen.add(item["file"])
        require(item["source"] in ("official", "offline"))
        text(item["sha256"], re.compile("[a-f0-9]{64}"))
    for k in ("accounts", "groups", "grants", "identities"):
        require(len(data[k]) <= 64)
    identity_ids = set()
    for name, item in data["identities"].items():
        text(name)
        require(
            item["provider"] in SITES
            and item["status"] in ("valid", "failed", "revoked", "unknown")
        )
        require(re.fullmatch("[0-9a-f]{16}", item["id"]))
        require(item["id"] not in identity_ids)
        identity_ids.add(item["id"])
        require(
            type(item.get("models", [])) is list
            and len(item.get("models", [])) <= 64
        )
        for model in item.get("models", []):
            text(model, MODEL)
        require(
            type(item.get("permissions", [])) is list
            and set(item.get("permissions", []))
            <= {"usage", "invoke", "switch"}
        )
        if item["status"] != "revoked":
            number(item["expires"], 1, 2**53 - 1)
            require(item["access"] and item["renewal"])
    account_ids = set()
    aliases = set()
    bindings = {}
    for name, a in data["accounts"].items():
        require(
            re.fullmatch("[0-9a-f]{16}", a["id"]) and a["id"] not in account_ids
        )
        account_ids.add(a["id"])
        if a.get("identityRef"):
            require(a["identityRef"] in identity_ids)
            require(
                not any(
                    a.get(k)
                    for k in ("call", "billing", "project", "exportBilling")
                )
            )
        if a.get("exportBilling") or (
            a["target"] == "gemini" and a.get("billing")
        ):
            require(
                a["target"] == "gemini"
                and a.get("billing")
                and type(a.get("exportBilling")) is str
            )
            number(a["maxBytes"], 1, 1 << 40)
        text(name)
        require(a["target"] in PROVIDERS)
        if version < 4 or a["model"]:
            text(a["model"], MODEL)
        if version == 4:
            alias = text(a["alias"])
            vendor = VENDORS[a["target"]]
            require((vendor, alias) not in aliases, "同一供应商别名已存在")
            aliases.add((vendor, alias))
            models = a["models"]
            require(type(models) is list and len(models) <= 64)
            pairs = set()
            bound = {}
            for m in models:
                require(set(m) == {"ref", "target", "model", "enabled"})
                require(re.fullmatch("[0-9a-f]{16}", m["ref"]))
                require(m["ref"] not in bound)
                require(VENDORS.get(m["target"]) == vendor)
                require(type(m["enabled"]) is bool)
                pair = (m["target"], text(m["model"], MODEL))
                require(pair not in pairs, "重复的模型绑定")
                pairs.add(pair)
                bound[m["ref"]] = pair
            if models:
                require(
                    bound.get(a["defaultModelRef"]) == (a["target"], a["model"])
                )
            else:
                require(
                    not a["model"]
                    and not a["defaultModelRef"]
                    and not a.get("call")
                    and not a.get("identityRef")
                )
            bindings[a["id"]] = bound
        text(a["scope"])
        number(a["period"], 60, 604800)
        require(type(a.get("multiPeriod", False)) is bool)
        require(type(a["enabled"]) is bool and type(a["monitor"]) is bool)
    ids = set()
    for name, g in data["groups"].items():
        if data["version"] >= 2:
            require(
                re.fullmatch("[0-9a-f]{16}", g["id"]) and g["id"] not in ids
            )
            ids.add(g["id"])
            for key in ("monthCents", "inputPriceMicros", "outputPriceMicros"):
                number(g.get(key, 0), 0, 10**10)
        text(name, MODEL)
        items = g["members"]
        require(
            type(items) is list
            and 1 <= len(items) <= 32
            and len(set(items)) == len(items)
        )
        require(all(it in data["accounts"] for it in items))
        if version == 4:
            refs = {data["accounts"][n]["id"] for n in items}
            require(set(g["bindings"]) == refs)
            require(all(g["bindings"][r] in bindings[r] for r in refs))
        require(g["selected"] in items)
        require(type(g["auto"]) is bool)
        kinds = {bool(data["accounts"][n].get("identityRef")) for n in items}
        require(len(kinds) == 1, "订阅与开发者密钥不能混组")
    for grant in data["grants"].values():
        require(grant["role"] in ("invoke", "stats", "admin"))
        require(
            type(grant["groups"]) is list
            and set(grant["groups"]) <= data["groups"].keys()
        )
        # Older configurations may repeat a group. Never double its totals.
        grant["groups"] = list(dict.fromkeys(grant["groups"]))
        for field in ("accountTotals", "officialReadings"):
            require(type(grant.get(field, False)) is bool)
            require(not grant.get(field) or grant["role"] == "stats")
    return data


def retain(raw: bytes) -> bytes:
    """Kept settings cannot silently enable external access after reinstall."""
    from shared import storage

    cfg = preferences(raw)
    if cfg["version"] < 4:
        migrate_models(cfg)
    cfg.update(
        version=4,
        externalEnabled=False,
        grants={},
        otp="",
        priceAutoUpdate=False,
        pricePaused=False,
        priceSlots=[],
        identities={},
    )
    for account in cfg["accounts"].values():
        if account.pop("identityRef", None):
            account["enabled"] = account["monitor"] = False
        if account.pop("exportBilling", None):
            account.pop("billing", None)
            account.pop("maxBytes", None)
    for g in cfg["groups"].values():
        g.setdefault("id", secrets.token_hex(8))
        g.update(monthCents=0, inputPriceMicros=0, outputPriceMicros=0)
    cfg["revision"] += 1
    return storage.encode(cfg)


def check_files(data: Path) -> None:
    """Refuses unknown objects before retiring a deployment."""
    from shared import cleanup, home

    for name in ("status.json", "audit.json", "guard.json"):
        if os.path.lexists(data / name):
            cleanup.private_file(data / name, 1 << 20)
    check_prices(data)
    base = data / "components"
    if not os.path.lexists(base):
        return
    home.check_data(base)
    cleanup.check_tree(
        base,
        {
            base / leaf
            for leaf in (
                "a",
                "b",
                "current.json",
                "metadata",
                "offline",
                "pending.json",
            )
        },
    )
    for item in base.iterdir():
        if item.name.endswith(".json"):
            cleanup.private_file(item, 65536)
            continue
        home.check_data(item)
        for leaf in item.iterdir():
            known = leaf.name in (*_LEGACY, "release.json")
            if item.name in ("metadata", "offline"):
                known = re.fullmatch(
                    r"(?:\d+\.)?(?:root|snapshot|timestamp|targets)\.json",
                    leaf.name,
                ) or (item.name == "offline" and known)
            require(known, "更新目录存在未知文件")
            if leaf.name in ("relay", "updater") and item.name in ("a", "b"):
                st = leaf.lstat()
                require(
                    leaf.resolve() == leaf
                    and stat.S_ISREG(st.st_mode)
                    and st.st_nlink == 1
                    and stat.S_IMODE(st.st_mode) == 0o700
                    and st.st_uid == item.stat().st_uid
                    and st.st_size <= 32 << 20
                )
            else:
                cleanup.private_file(leaf, 32 << 20)


def check_prices(data: Path) -> None:
    """Validate the exact private price tree before writing or removing it."""
    from shared import cleanup, home

    folder = data / "prices"
    if os.path.lexists(folder):
        home.check_data(folder)
        cleanup.check_tree(folder, {folder / key for key in PRICE_FILES})
        for leaf in folder.iterdir():
            cleanup.private_file(leaf, PRICE_LIMIT)
