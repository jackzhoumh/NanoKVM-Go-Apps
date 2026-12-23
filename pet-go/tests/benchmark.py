"""Local development samples for the Pet SDK home and durable actions."""

import json
import platform
import resource
import secrets
import tempfile
import time
from pathlib import Path

from pet import store
from preview import simulator


def _sample(call, count):
    calls = []
    cpu = time.process_time_ns()
    for _ in range(count):
        start = time.perf_counter_ns()
        call()
        calls.append(round((time.perf_counter_ns() - start) / 1e6, 4))
    return {
        "wallMs": calls,
        "cpuMs": round((time.process_time_ns() - cpu) / 1e6, 3),
        "peakRssKiB": resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,
    }


def measure(root: Path) -> dict:
    """Exercises a synthetic family inside a new private temporary directory."""
    for name in ("data", "history"):
        (root / name).mkdir(mode=0o700)
    board = store.Board(root / "data", root / "history")

    def commit(op, args):
        current = board.family
        board.command(
            {
                "op": op,
                "args": args,
                "generation": current["generation"],
                "revision": current["revision"],
                "petId": current["current"],
                "requestId": secrets.token_hex(16),
            }
        )

    for kind in ("rabbit", "cat", "fox"):
        commit("adopt", {"kind": kind})
    shots = {}
    for angle in (0, 90, 180, 270):
        with simulator(angle) as panel:
            panel.status = board.state() | {"speech": {}}

            def frame(ui=panel):
                ui.dirty = True
                ui.draw(0.1)
                ui.fb.flush()

            frame()
            shots[str(angle)] = _sample(frame, 90)

    def change():
        commit("look", {"color": board.family["revision"] % 5})

    writes = [_sample(change, 30) for _ in range(3)]
    return {
        "app": "pet-go",
        "scope": "developmentWithNoCareProvider",
        "python": platform.python_version(),
        "arch": platform.machine(),
        "touch": shots,
        "sqlite": writes,
    }


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as tmp:
        print(json.dumps(measure(Path(tmp)), separators=(",", ":")))
