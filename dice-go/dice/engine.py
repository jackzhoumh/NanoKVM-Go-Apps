"""Icepool distributions and traceable device-side samples."""

from __future__ import annotations

import json
import resource
import secrets
import signal
import subprocess
import sys
import time
from fractions import Fraction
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


def _check_preview(rule: dict, target: int) -> None:
    rules.check(rule, preview=True)
    rules.require(type(target) is int and abs(target) <= 3000000, "目标值超限")


class Preview:
    """Reuse one bounded successful distribution in this service only."""

    def __init__(self) -> None:
        self._key = None
        self._result = None

    def __call__(self, rule: dict, target: int) -> dict:
        """Recalculate a threshold using the original integer weights."""
        if self._result is not None:
            _check_preview(rule, target)
            if json.dumps(rule, sort_keys=True) == self._key:
                reply = json.loads(self._result)
                weight = sum(
                    int(n) for score, _, n in reply["points"] if score >= target
                )
                chance = Fraction(weight, int(reply["denominator"]))
                reply.update(
                    target=target, exact=str(chance), chance=float(chance)
                )
                reply.pop("timingsUs", None)
                return reply
        reply = preview(rule, target)
        if "points" in reply:
            raw = json.dumps(reply, separators=(",", ":"))
            if len(raw) <= 128 * 1024:
                self._key = json.dumps(rule, sort_keys=True)
                self._result = raw
        return reply


def preview(rule: dict, target: int) -> dict:
    """Runs one disposable analysis with hard time and memory limits."""
    _check_preview(rule, target)
    try:
        result = subprocess.run(
            [sys.executable, "-B", "-E", "-S", "-m", "dice.engine"],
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


def _small_pool(rule: dict) -> bool:
    """Bound work by ordered face combinations, independent of weights."""
    count = 1
    for group in rule["groups"]:
        if "reroll" in group or "explode" in group:
            return False
        count *= len(rules.outcomes(group)) ** group["count"]
        if count > 4096:
            return False
    return True


def _enumerate(rule: dict) -> list[tuple[int, int]]:
    """Score a multiset once and preserve the weight of every permutation."""
    import itertools
    import math
    from collections import Counter

    totals = {rule["modifier"]: 1}
    for group in rule["groups"]:
        sides = rules.outcomes(group)
        weights = {f["value"]: f["weight"] for f in group.get("faces", ())}
        count = group["count"]
        orders = math.factorial(count)
        partial = Counter()
        # Keep/drop and success counts depend only on values. Equal scores
        # have identical contributions, even when the cutoff splits a tie.
        for values in itertools.combinations_with_replacement(sides, count):
            mass = orders
            for face, repeats in Counter(values).items():
                mass //= math.factorial(repeats)
                mass *= weights.get(face, 1) ** repeats
            subtotal = score(group, [{"value": x} for x in values])["subtotal"]
            partial[subtotal] += mass
        combined = Counter()
        for left, freq in totals.items():
            for right, weight in partial.items():
                combined[left + right] += freq * weight
        totals = combined
    return sorted(totals.items())


def _summary(points: list[tuple[int, int]], target: int) -> dict:
    """Derive exact statistics from the same weights used for the graph."""
    size = sum(n for _, n in points)
    mean = Fraction(sum(v * n for v, n in points), size)
    hit = Fraction(sum(n for v, n in points if v >= target), size)
    return {
        "min": points[0][0],
        "max": points[-1][0],
        "mean": float(mean),
        "meanExact": str(mean),
        "target": target,
        "chance": float(hit),
        "exact": str(hit),
        "denominator": str(size),
        "points": [[v, n / size, str(n)] for v, n in points],
    }


def _worker() -> None:
    resource.setrlimit(resource.RLIMIT_AS, (64 << 20, 64 << 20))
    resource.setrlimit(resource.RLIMIT_CPU, (3, 3))
    started = time.monotonic_ns()
    rule, target = json.load(sys.stdin)
    _check_preview(rule, target)
    small = _small_pool(rule)
    if not small:
        library()
    loaded = time.monotonic_ns()
    points = _enumerate(rule) if small else list(distribution(rule).items())
    result = _summary(points, target)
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
