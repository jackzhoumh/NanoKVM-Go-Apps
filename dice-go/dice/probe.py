"""Service-identity subprocess test, isolated from the touch import path."""

import json
import subprocess
import sys
import tempfile
from pathlib import Path

from shared import dependencies

PROVIDERS = {
    "tornado": ("tornado", "python3-tornado"),
    "cryptography": ("cryptography", "python3-cryptography"),
}


def inspect() -> dict:
    """Runs a fresh probe. Unloadable code must not be treated as absence."""
    try:
        raw = subprocess.run(
            [sys.executable, "-B", "-s", "-m", "dice.probe"],
            cwd=Path(__file__).resolve().parents[1],
            check=True,
            capture_output=True,
            timeout=20,
        )
        return json.loads(raw.stdout)
    except (OSError, subprocess.SubprocessError, ValueError):
        return {"problem": "broken", "missing": [], "installed": {}}


def _snapshot(part="all") -> dict:
    if part == "dice":
        # The service has already checked web providers. Only the bundled
        # library runs here, inside the isolated startup worker.
        from . import engine

        valid = engine.library().d6.quantile_high(5, 6) == 6
        return {"problem": "" if valid else "broken"}
    snap = dependencies.runtime()
    installed = dependencies.inventory(PROVIDERS)
    missing = sorted(set(PROVIDERS) - installed.keys())
    problem = "missing" if missing else ""
    if any("problem" in entry for entry in installed.values()):
        problem = "shadow"
    try:
        if part != "web":
            from . import engine

            if engine.library().d6.quantile_high(5, 6) != 6:
                raise ValueError()
        if not problem:
            import tornado.web
            import tornado.websocket

            from . import info, network

            with tempfile.TemporaryDirectory() as tmp:
                network.tls(Path(tmp), [info.LOOPBACK])
            tornado.web.Application([])
    except (
        Exception
    ):  # noqa: BLE001 - sanitize failures at the process boundary
        problem = "broken"
    return snap | {
        "problem": problem,
        "installed": installed,
        "missing": missing,
    }


if __name__ == "__main__":
    print(json.dumps(_snapshot()))
