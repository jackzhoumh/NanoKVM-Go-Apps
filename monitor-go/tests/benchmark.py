"""Exercise production scheduling, IPC-free sample delivery and persistence."""

import asyncio
import json
import os
import resource
import tempfile
import time
from pathlib import Path
from unittest.mock import patch

from monitor import rules, server, store


async def trial(others, seconds=6):
    with tempfile.TemporaryDirectory() as temp:
        root = Path(temp)
        data = root / "data"
        history = root / "history"
        data.mkdir()
        history.mkdir()
        b = store.Board(data, history, key=os.urandom(32))
        b.config["devices"]["local"].update(
            intervalMs=200, processes=True, processSeconds=5
        )
        for i in range(others):
            b.config["devices"][f"{i + 1:03x}" + "0" * 9] = rules.DEFAULT | {
                "mode": "adb",
                "platform": "android",
                "processes": True,
                "processSeconds": 5,
                "name": "lab",
            }
        ctl = server.Control(b)
        real = server.Agent.fetch

        async def feed(self, task):
            if self.key == "local":
                return await real(self, task)
            await asyncio.sleep(0.01)
            if task == 2:
                return [
                    {"pid": i, "cpuPct": i % 10, "name": "process"}
                    for i in range(150)
                ]
            if task == 1:
                return {"model": "simulation"}
            return {"cpuPct": 32.1, "ramPct": 52.5, "gpuPct": 25, "tempC": 41}

        cpu = time.process_time()
        start = time.monotonic()
        with patch.object(server.Agent, "fetch", feed):
            await ctl.start()
            await ctl.recording(0)
            await asyncio.sleep(seconds)
            await ctl.shutdown()
        wall = time.monotonic() - start
        used = time.process_time() - cpu
        gaps = [
            n[0] - m[0]
            for m, n in zip(b.series["local"], list(b.series["local"])[1:])
        ]
        count = sum(len(x) for x in b.series.values())
        assert (
            len(b.series) == others + 1
            and not ctl.faults
            and not b.archive.error
        )
        return {
            "devices": len(b.series),
            "wallMs": round(wall * 1000, 2),
            "processCpuMs": round(used * 1000, 2),
            "peakRssKiB": resource.getrusage(0).ru_maxrss,
            "writtenBytes": sum(x.stat().st_size for x in history.iterdir()),
            "allocatedBytes": b.archive.usage.current(),
            "missed": ctl.missed,
            "observations": count,
            "localGapsMs": gaps,
        }


async def main():
    print(
        json.dumps(
            {"app": "monitor-go", "cases": [await trial(0), await trial(10)]},
            indent=2,
        )
    )


if __name__ == "__main__":
    asyncio.run(main())
