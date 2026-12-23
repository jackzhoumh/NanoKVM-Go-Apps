"""Captures relative, replayable samples of isolated gateway fleets."""

from __future__ import annotations

import json
import os
import sys
import time
from collections.abc import Iterator
from pathlib import Path

from .runtime import CLOCK, TICKS, Fleet, check_isolation


class Window:
    """Keeps concurrent samples in milliseconds and CPU ticks since entry."""

    def __init__(self, fleet):
        self.fleet = fleet
        self.rows = []
        self.start = CLOCK()
        self.sample()

    def sample(self) -> None:
        """Appends a measurement without exposing host clock values."""
        row = self.fleet.sample()
        if not self.rows:
            self.base = row[:2]
        row[0] -= self.base[0]
        row[1] -= self.base[1]
        self.rows.append(row)

    def idle(self, seconds: int) -> None:
        """Measures a fixed window without compensating for dropped samples."""
        for n in range(1, seconds + 1):
            delay = self.start + n - CLOCK()
            if delay > 0:
                time.sleep(delay)
            elif delay <= -1:
                continue
            self.sample()
        self.fleet.check_ports()


def measure(
    fleet: Fleet, phase: str, count: int, duration: int
) -> Iterator[dict]:
    """Yields one independent record per completed startup or idle period."""
    for number in range(count):
        try:
            start_ms = fleet.start()
            window = Window(fleet)
            if phase == "idle":
                window.idle(duration)
            high_water = []
            if phase == "startup":
                for proc in fleet.children:
                    status = Path(f"/proc/{proc.pid}/status").read_text()
                    high_water.append(int(status.split("VmHWM:")[1].split()[0]))
        finally:
            stopped = fleet.stop()
        result = dict(
            round=number + 1,
            startMs=start_ms,
            stop=stopped,
            rows=window.rows,
            ticks=TICKS,
        )
        if high_water:
            result["highWaterKiB"] = high_water
        yield result


def main() -> None:
    """Measures the original processes inside a disposable container."""
    os.umask(0o077)
    check_isolation()
    arch, mode, phase = sys.argv[1:]
    fleet = Fleet(arch, mode)
    for row in measure(fleet, phase, 3 if phase == "idle" else 10, 600):
        print(json.dumps(row, separators=(",", ":")), flush=True)


if __name__ == "__main__":
    main()
