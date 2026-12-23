"""Compare two competing, synthetic, isolated CPU workers on the host."""

import concurrent.futures
import json
from pathlib import Path
import sys
import threading
import time

from _shared import startup

WORKER = """
import json, time
start = time.process_time()
while time.process_time() - start < 0.24:
    pass
print(json.dumps({"cpu": time.process_time()}))
"""


def trial(width: float) -> dict:
    """Apply a fixed pressure sample to both workers and measure shared use."""
    started = time.monotonic()
    stop = threading.Event()

    def worker() -> float:
        meter = startup.Pressure()
        # Use a deterministic input rather than loading the whole computer.
        meter.allow = width
        meter.next = started + 20
        result = startup.run_child(
            [sys.executable, "-I", "-B", "-c", WORKER],
            Path.cwd(),
            stop,
            lambda: started + 20,
            meter,
        )
        return result["cpu"]

    with concurrent.futures.ThreadPoolExecutor(2) as executor:
        tasks = [executor.submit(worker) for _ in range(2)]
        cpu = [task.result() for task in tasks]
    seconds = time.monotonic() - started
    return {
        "budgetPct": round(100 * width / startup.SLOT),
        "cpuMs": [round(n * 1000, 3) for n in cpu],
        "wallMs": round(seconds * 1000, 3),
        "sharePct": round(sum(cpu) * 100 / seconds, 3),
    }


if __name__ == "__main__":
    for limit in (startup.NORMAL, startup.BUSY):
        print(json.dumps(trial(limit)), flush=True)
