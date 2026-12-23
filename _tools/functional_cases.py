"""Run only the bundled, synthetic functional cases as a private device user."""

import io
import json
import os
import re
import unittest
from pathlib import Path


class ObservedTests(unittest.TextTestResult):
    """Record actual method executions, including skipped and failed cases."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.methods = []

    def startTest(self, test):
        self.methods.append(test.id().removeprefix("test_feature."))
        super().startTest(test)


def main() -> None:
    """Run isolated application tests and emit counts and failed method names."""
    if os.getuid() != 61091 or not Path("/job").is_dir():
        raise RuntimeError("invalid test identity")
    os.chdir("/job")
    import test_feature

    tests = unittest.defaultTestLoader.loadTestsFromModule(test_feature)
    result = unittest.TextTestRunner(
        stream=io.StringIO(), resultclass=ObservedTests
    ).run(tests)
    print(
        json.dumps(
            {
                "tests": result.testsRun,
                "methods": result.methods,
                "successful": result.wasSuccessful(),
                "skipped": len(result.skipped),
                "checks": [
                    {
                        "method": case.id().split(".")[-1].split(" ")[0],
                        "lines": list(
                            map(
                                int,
                                re.findall(r'File "[^"]+", line (\d+)', trace)[
                                    -4:
                                ],
                            )
                        ),
                        "options": {
                            key: value
                            for key, value in getattr(
                                case, "params", {}
                            ).items()
                            if key in ("fmt", "mode")
                            and isinstance(value, str)
                            and re.fullmatch("[a-z0-9_-]{1,16}", value)
                        },
                    }
                    for case, trace in result.errors + result.failures
                ],
                "formats": (
                    sorted(test_feature.probe.profiles())
                    if hasattr(test_feature, "tone")
                    else []
                ),
                "failures": [
                    case.id().split(".")[-1]
                    for case, _ in result.errors + result.failures
                ],
            }
        )
    )


if __name__ == "__main__":
    main()
