"""Icepool distributions and traceable device-side samples."""

from __future__ import annotations

import json
import resource
import secrets
import signal
import time
import subprocess
import sys
from pathlib import Path

from . import rules


def library():
    """Loads the pinned local Icepool, refusing module shadowing."""
    import icepool

    expected = Path(__file__).resolve().parents[1] / "icepool/__init__.py"
    if (
        Path(icepool.__file__).resolve() != expected
        or icepool.__version__ != "2.2.2"
    ):
        raise RuntimeError("Icepool 来源不符")
    return icepool


def _die(group: dict, ip=None):
    if ip is None:
        ip = library()
    if group["sides"] == "custom":
        return ip.Die({f["value"]: f["weight"] for f in group["faces"]})
    if group["sides"] in rules.STANDARD and group["sides"] != "F":
        return ip.d(group["sides"])
    # d(sides) is unboundedly cached upstream. Keep arbitrary sizes local.
    return ip.Die(rules.outcomes(group))


def _sample(group: dict, die) -> list[dict]:
    amount = die.denominator()
    reroll = group.get("reroll", {})
    explode = group.get("explode", {})
    rows = []
    for origin in range(group["count"]):
        for level in range(explode.get("depth", 0) + 1):
            attempts = []
            for _ in range(reroll.get("depth", 0) + 1):
                face = die.quantile_high(secrets.randbelow(amount), amount)
                attempts.append(face)
                if not reroll or not rules.match(face, reroll):
                    break
            rows.append(
                {
                    "origin": origin,
                    "level": level,
                    "attempts": attempts,
                    "value": face,
                }
            )
            if not explode or not rules.match(face, explode):
                break
    return rows


def score(group: dict, rows: list[dict]) -> dict:
    """Scores retained individual dice, breaking ties in draw order."""
    keep = group.get("keep", "")
    ranked = sorted(
        range(len(rows)),
        key=lambda i: rows[i]["value"],
        reverse=keep.endswith("h"),
    )
    selected = set(ranked[: group.get("amount", len(rows))])
    subtotal = 0
    for i, row in enumerate(rows):
        row["kept"] = (i in selected) != keep.startswith("d")
        value = row["value"]
        if "success" in group:
            row["success"] = rules.match(value, group["success"])
            value = int(row["success"])
        if row["kept"]:
            subtotal += value
    return {"dice": rows, "subtotal": subtotal}


def roll(rule: dict) -> dict:
    """Samples a validated rule and returns every raw outcome and subtotal."""
    rules.check(rule)
    ip = library()
    dice = {}
    groups = []
    for group in rule["groups"]:
        key = group["sides"]
        if key == "custom":
            key = tuple((f["value"], f["weight"]) for f in group["faces"])
        if key not in dice:
            dice[key] = _die(group, ip)
        groups.append(score(group, _sample(group, dice[key])))
    return {
        "groups": groups,
        "total": sum(x["subtotal"] for x in groups) + rule["modifier"],
    }


def distribution(rule: dict):
    """Builds the exact score distribution in the bounded preview worker."""
    rules.check(rule, preview=True)
    total = rule["modifier"]
    ip = library()
    for g in rule["groups"]:
        die = _die(g, ip)
        if "reroll" in g:
            cond = g["reroll"]
            die = die.reroll(
                [v for v in die.outcomes() if rules.match(v, cond)],
                depth=cond["depth"],
            )
        if "explode" in g:
            cond = g["explode"]
            pool = die.explode_to_pool(
                g["count"],
                [v for v in die.outcomes() if rules.match(v, cond)],
                depth=cond["depth"],
            )
        else:
            pool = die.pool(g["count"])
        if "keep" in g:
            mode = g["keep"]
            select = pool.highest if mode.endswith("h") else pool.lowest
            pool = select(
                **{"keep" if mode.startswith("k") else "drop": g["amount"]}
            )
        if "success" in g:
            threshold = g["success"]
            total += pool.sum(map=lambda x, c=threshold: int(rules.match(x, c)))
        else:
            total += pool.sum()
    return total


def preview(rule: dict, target: int) -> dict:
    """Runs one disposable analysis with hard time and memory limits."""
    rules.check(rule, preview=True)
    rules.require(type(target) is int and abs(target) <= 3000000, "目标值超限")
    try:
        result = subprocess.run(
            [sys.executable, "-B", "-s", "-m", "dice.engine"],
            cwd=Path(__file__).resolve().parents[1],
            input=json.dumps([rule, target]).encode(),
            capture_output=True,
            timeout=4,
            check=True,
        )
        reply = json.loads(result.stdout)
    except subprocess.TimeoutExpired:
        raise rules.Invalid("概率计算超过 4 秒，请简化规则") from None
    except subprocess.CalledProcessError as error:
        if error.returncode in (-signal.SIGXCPU, -signal.SIGPROF):
            raise rules.Invalid("概率计算超过 CPU 预算") from None
        if error.returncode == 73:
            raise rules.Invalid("概率计算内存不足") from None
        raise rules.Invalid("概率计算子进程异常退出") from None
    except (subprocess.SubprocessError, OSError):
        raise rules.Invalid("概率计算进程启动或通信失败") from None
    except (ValueError, RecursionError):
        raise rules.Invalid("概率计算结果无法解析") from None
    rules.require(
        isinstance(reply, dict)
        and reply.get("target") == target
        and isinstance(reply.get("points"), list)
        and {
            "min",
            "max",
            "mean",
            "meanExact",
            "chance",
            "exact",
            "denominator",
        }
        <= reply.keys(),
        "概率计算结果不完整",
    )
    return reply


def _worker() -> None:
    resource.setrlimit(resource.RLIMIT_AS, (64 << 20, 64 << 20))
    resource.setrlimit(resource.RLIMIT_CPU, (3, 3))
    started = time.monotonic_ns()
    rule, target = json.load(sys.stdin)
    library()
    loaded = time.monotonic_ns()
    dist = distribution(rule)
    hit = dist.probability(">=", target)
    result = {
        "min": dist.min_outcome(),
        "max": dist.max_outcome(),
        "mean": float(dist.mean()),
        "meanExact": str(dist.mean()),
        "target": target,
        "chance": float(hit),
        "exact": str(hit),
        "denominator": str(dist.denominator()),
        "points": [
            [v, float(dist.probability(v)), str(n)] for v, n in dist.items()
        ],
    }
    result["timingsUs"] = {
        "inputAndImport": (loaded - started) // 1000,
        "distributionAndPoints": (time.monotonic_ns() - loaded) // 1000,
    }
    print(json.dumps(result, separators=(",", ":")))


if __name__ == "__main__":
    try:
        _worker()
    except MemoryError:
        sys.exit(73)
