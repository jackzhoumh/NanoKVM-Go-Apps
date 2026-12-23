"""Local CPU, memory and mount reads for a repeatable log workload."""

import resource
import statistics
import tempfile
import time
from pathlib import Path
from unittest import mock

from _shared import quota, relocate


def measure() -> dict:
    """Returns process measurements using synthetic files and no device RPC."""
    with tempfile.TemporaryDirectory() as folder:
        root = Path(folder)
        for number in range(100):
            (root / str(number)).write_bytes(b"x")
        budget = quota.Budget(root)

        def flush():
            budget.event("start")
            budget.flush()

        flush()
        with mock.patch.object(
            relocate, "mounts", wraps=relocate.mounts
        ) as reads:
            flush()
            flush_reads = reads.call_count
            reads.reset_mock()
            budget.clear()
            clear_reads = reads.call_count
        flush()
        samples = []
        for _ in range(5):
            start = time.process_time_ns()
            for _ in range(20):
                flush()
            samples.append((time.process_time_ns() - start) / 20 / 1e6)
        return {
            "mountReadsFlush": flush_reads,
            "mountReadsClear": clear_reads,
            "cpuMsPerFlush": round(statistics.median(samples), 3),
            "peakRssKiB": resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,
        }


if __name__ == "__main__":
    print(measure())
