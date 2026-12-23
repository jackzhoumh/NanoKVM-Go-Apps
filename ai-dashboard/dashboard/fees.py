"""Conservative spend admission. Amounts are integer millionths of a USD."""

from __future__ import annotations

import datetime as dt
import hashlib
import json
import math
from pathlib import Path

from . import rules

FIELDS = ("inputPriceMicros", "outputPriceMicros", "monthCents")
PROVIDERS = dict(
    chat="openai",
    responses="openai",
    gemini="google",
    messages="anthropic",
    xai="x-ai",
)
VERSION = "v0.4.0"
BUNDLED_SHA256 = (
    "f71662e23d5139a6c38f4608a69afeeec71209341cab9d386cfd1dce6f72f999"
)


def policy(values: dict) -> dict:
    """Validate all three limits together. A missing policy disables dispatch."""
    caps = {k: rules.number(values.get(k, 0), 0, 10**10) for k in FIELDS}
    rules.require(
        not any(caps.values()) or all(caps.values()), "请完整设置单价及月预算"
    )
    return caps


def _maximum(value):
    if isinstance(value, dict):
        levels = [value["base"], *(v["price"] for v in value["tiers"])]
        rules.require(
            all(type(n) in (float, int) and 0 <= n <= 10000 for n in levels)
        )
        value = max(levels)
    rules.require(type(value) in (float, int) and 0 <= value <= 10000)
    return math.ceil(value * 10**6)


def ceilings(data: list) -> dict:
    """Extract exact-model bounds from reviewed standard token prices only."""
    result = {}
    for provider in data:
        vendor = provider["id"]
        if vendor not in PROVIDERS.values():
            continue
        result[vendor] = {}
        for model in provider["models"]:
            name = model["id"]
            context = model.get("context_window")
            if (
                not rules.MODEL.fullmatch(name)
                or type(context) is not int
                or not 0 < context <= 10**8
            ):
                continue
            values = model.get("prices")
            tables = (
                [t["prices"] for t in values]
                if isinstance(values, list)
                else [values]
            )
            inp, out = [], []
            for table in tables:
                if (
                    not table
                    or not {"input_mtok", "output_mtok"} <= table.keys()
                ):
                    break
                for key, v in table.items():
                    if key in (
                        "web_searches_kcount",
                        "storage_searches_kcount",
                        "input_audio_mtok",
                        "cache_audio_read_mtok",
                    ):
                        # Hosted tools and audio are not in the admitted input set.
                        continue
                    if key in (
                        "input_mtok",
                        "cache_read_mtok",
                        "cache_write_mtok",
                        "cache_write_1h_mtok",
                        "input_image_mtok",
                        "cache_image_read_mtok",
                    ):
                        inp.append(_maximum(v))
                    elif key == "output_mtok":
                        out.append(_maximum(v))
                    else:
                        break
                else:
                    continue
                break
            else:
                if inp and out and min(inp) >= 0 and max(inp) and max(out):
                    result[vendor][name] = [context, max(inp), max(out)]
    return result


def load() -> tuple[str, dict]:
    """Load the limits derived from the immutable bundled Go snapshot."""
    path = Path(__file__).resolve().parents[1] / "assets/limits.json"
    return VERSION, json.loads(path.read_bytes())


def _unique(pairs):
    row = dict(pairs)
    rules.require(len(row) == len(pairs), "价格数据字段重复")
    return row


def _number(value):
    n = float(value)
    rules.require(math.isfinite(n) and n >= 0, "价格数值无效")
    return n


def parse(raw: bytes) -> tuple[str, dict]:
    """Accept only v2 provider arrays using the bundled unit definitions."""
    rules.require(0 < len(raw) <= rules.PRICE_LIMIT, "价格文件大小异常")
    try:
        data = json.loads(
            raw.decode("utf-8"),
            object_pairs_hook=_unique,
            parse_float=_number,
            parse_constant=_number,
        )
        rules.require(isinstance(data, list) and data)
        providers = set()
        for provider in data:
            vendor = provider["id"]
            rules.require(isinstance(vendor, str) and vendor)
            rules.require(vendor.casefold() not in providers)
            providers.add(vendor.casefold())
            models = set()
            rules.require(isinstance(provider["models"], list))
            for model in provider["models"]:
                name = model["id"]
                rules.require(isinstance(name, str) and name)
                rules.require(name.casefold() not in models)
                models.add(name.casefold())
                rules.require(isinstance(model["prices"], (dict, list)))
        catalog = ceilings(data)
        rules.require(any(catalog.values()), "没有可用于预算的模型")
    except (
        ValueError,
        KeyError,
        TypeError,
        AttributeError,
        OverflowError,
        RecursionError,
    ) as exc:
        raise rules.Invalid("需要有效的完整价格 JSON") from exc
    return hashlib.sha256(raw).hexdigest(), catalog


def month(stamp: float) -> str:
    """Use the request admission month, including for late completions."""
    return dt.datetime.fromtimestamp(stamp, dt.UTC).strftime("%Y-%m")


def summary(state: dict, group: dict, period: str) -> dict:
    """Calculate the remaining cap including unresolved reservations."""
    key = group["id"] + "/" + period
    settled = state.get("charges", {}).get(key, {})
    held = sum(
        a.get("holdMicros", 0)
        for a in state["active"].values()
        if a.get("budgetKey") == key
    )
    used = settled.get("used", 0)
    unknown = settled.get("unknown", 0)
    limit = group.get("monthCents", 0) * 10000
    return dict(
        period=period,
        usedMicros=used,
        heldMicros=held,
        unknownMicros=unknown,
        limitMicros=limit,
        remainingMicros=max(0, limit - used - held - unknown),
    )


def reserve(prices, state, group, account, stamp, body):
    """Return a durable upper-bound reservation or a refusal category."""
    version, catalog = prices
    if not group.get("monthCents"):
        return None, "unapproved"
    rates = catalog.get(PROVIDERS[account["target"]], {}).get(account["model"])
    if not rates or body.get("service_tier") not in (None, "default"):
        return None, "unknownPrice"
    generation = body.get("generationConfig", {})
    if (
        not isinstance(generation, dict)
        or generation.get("candidateCount", 1) != 1
        or body.get("n", 1) != 1
        or body.get("best_of", 1) != 1
        or any(
            k in body
            for k in (
                "serviceTier",
                "serviceTierConfig",
                "search_parameters",
                "web_search_options",
                "audio",
                "modalities",
                "batch",
                "generation_config",
                "inference_geo",
                "betas",
            )
        )
        or any(
            k in generation
            for k in ("responseModalities", "speechConfig", "imageConfig")
        )
    ):
        return None, "unknownPrice"
    context, inp, out = rates
    if inp > group["inputPriceMicros"] or out > group["outputPriceMicros"]:
        return None, "price"
    # Reserve a full input and output window. A byte count does not bound
    # image tokenization, implicit tool prompts or hidden reasoning.
    amount = (context * (inp + out) + 999999) // 1000000
    period = month(stamp)
    if amount > summary(state, group, period)["remainingMicros"]:
        return None, "budget"
    return (
        dict(
            budgetKey=group["id"] + "/" + period,
            holdMicros=amount,
            quoteVersion=version,
        ),
        "",
    )


def settle(state: dict, row: dict) -> None:
    """Keep uncertain attempts charged until an explicit reconciliation."""
    if not row.get("budgetKey") or not row["attempts"]:
        return
    ledger = state.setdefault("charges", {}).setdefault(row["budgetKey"], {})
    value = row.get("estimatedUsd")
    if (
        row["outcome"] == "ok"
        and type(value) in (int, float)
        and math.isfinite(value)
        and value >= 0
        and row["priceVersion"] == row["quoteVersion"]
    ):
        ledger["used"] = ledger.get("used", 0) + math.ceil(value * 10**6)
    else:
        ledger["unknown"] = ledger.get("unknown", 0) + row["holdMicros"]
