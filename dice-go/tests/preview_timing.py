"""Measure unmodified four-second Dice previews against exact enumeration."""

from collections import Counter
from fractions import Fraction
import itertools
import json
import resource
import time

from dice import engine, rules


def measure() -> dict:
    """Run the same request ten times and retain all timeouts and mismatches."""
    rule = rules.parse("4d6kh3+2")
    counts = Counter(
        sum(sorted(row)[1:]) + 2
        for row in itertools.product(range(1, 7), repeat=4)
    )
    total = sum(counts.values())
    mean = Fraction(sum(v * n for v, n in counts.items()), total)
    chance = Fraction(sum(n for v, n in counts.items() if v >= 7), total)
    trials = []
    for _ in range(10):
        before = resource.getrusage(resource.RUSAGE_CHILDREN)
        start = time.monotonic_ns()
        try:
            result = engine.preview(rule, 7)
        except rules.Invalid as error:
            result = None
            status = "timeout" if "4 秒" in str(error) else "failed"
        elapsed = time.monotonic_ns() - start
        after = resource.getrusage(resource.RUSAGE_CHILDREN)
        cpu = (after.ru_utime + after.ru_stime) - (
            before.ru_utime + before.ru_stime
        )
        trial = dict(wallMs=round(elapsed / 1e6, 3), cpuMs=round(cpu * 1000, 3))
        if result is not None:
            points = result["points"]
            exact = (
                result["meanExact"] == str(mean)
                and result["exact"] == str(chance)
                and result["denominator"] == str(total)
                and len(points) == len(counts)
                and {v: int(n) for v, _, n in points} == counts
            )
            status = "exact" if exact else "mismatch"
            trial.update(result["timingsUs"])
        trials.append(trial | {"result": status})
    return {"outcomes": total, "bins": len(counts), "trials": trials}


if __name__ == "__main__":
    print(json.dumps(measure(), allow_nan=False))
