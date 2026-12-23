"""Run deterministic checks and time the unmodified app in private tmpfs."""

import io
import json
import subprocess
import sys
import traceback
import unittest

import profile_local as profile


def _emit(**fields):
    print(
        json.dumps(fields, separators=(",", ":"), allow_nan=False), flush=True
    )


def _functional():
    from dice import engine, probe, rules
    import test_dice

    suite = unittest.TestSuite(
        unittest.defaultTestLoader.loadTestsFromTestCase(group)
        for group in (test_dice.RuleTest, test_dice.StoreTest)
    )
    result = unittest.TextTestRunner(stream=io.StringIO()).run(suite)
    return {
        "probe": probe.inspect(),
        "icepool": engine.library().__version__,
        "tests": result.testsRun,
        "failed": [
            test._testMethodName for test, _ in result.failures + result.errors
        ],
        "skipped": len(result.skipped),
        "extra": {
            case: len(engine.roll(rules.parse(case))["groups"][0]["dice"])
            for case in ("d%", "4dF")
        },
    }


def main() -> None:
    """Emit each completed batch separately. Never export any board data."""
    _emit(functional=_functional())
    for _ in range(5):
        _emit(cold=profile._run("cold"))
    for name in profile.CASES:
        for _ in range(3):
            _emit(case=name, rolls=profile._run("ipc", name))
    for name in profile.PROBES:
        for _ in range(5):
            response = subprocess.check_output(
                [sys.executable, "-B", __file__, name], timeout=20
            )
            _emit(case=name, probability=json.loads(response))
    _emit(history=profile._run("history"))


if __name__ == "__main__":
    try:
        if len(sys.argv) == 2 and sys.argv[1] in profile.PROBES:
            print(json.dumps(profile._probability(sys.argv[1], strict=False)))
        else:
            main()
    except Exception as exc:
        _emit(
            failure=type(exc).__name__,
            lines=[
                frame.lineno
                for frame in traceback.extract_tb(exc.__traceback__)[-5:]
            ],
        )
        sys.exit(1)
