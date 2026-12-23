"""Offline IPC, SQLite and probability costs on a temporary Dice board."""

import asyncio
import json
import resource
import secrets
import statistics
import tempfile
import time
from pathlib import Path


async def measure() -> None:
    """Times 40 serial IPC writes and one cold probability child."""
    started = time.perf_counter()
    from dice import info, rules, server, store

    with tempfile.TemporaryDirectory() as path:
        root = Path(path)
        for folder in ("data", "history"):
            (root / folder).mkdir(mode=0o700)
        board = store.Board(root / "data", root / "history")
        control = server.Control(board)
        address = str(root / "panel.sock")
        listener = await asyncio.start_unix_server(
            lambda r, w: server.panel(control, r, w), address
        )

        async def command(data):
            return await asyncio.to_thread(
                info.dispatch, address, json.loads(json.dumps(data))
            )

        try:
            rule = rules.parse("4d6kh3+2")
            await command(
                {
                    "op": "config",
                    "config": {"rule": rule, "presets": []},
                    "revision": "0",
                    "requestId": secrets.token_hex(16),
                }
            )
            timings = []
            for _ in range(40):
                before = time.perf_counter()
                reply = await command(
                    {
                        "op": "roll",
                        "revision": board.revision,
                        "generation": board.generation,
                        "requestId": secrets.token_hex(16),
                    }
                )
                timings.append((time.perf_counter() - before) * 1000)
                assert 5 <= reply["total"] <= 20
            before = time.perf_counter()
            result = await command(
                {"op": "probability", "rule": rule, "target": 7}
            )
            assert result["meanExact"] == "18461/1296", result
            print(
                "firstMs medianWarmMs previewMs elapsedMs",
                round(timings[0], 2),
                round(statistics.median(timings[1:]), 2),
                round((time.perf_counter() - before) * 1000, 2),
                round((time.perf_counter() - started) * 1000, 2),
            )
            for who in (resource.RUSAGE_SELF, resource.RUSAGE_CHILDREN):
                value = resource.getrusage(who)
                print(
                    "cpuMs peakKiB",
                    round((value.ru_utime + value.ru_stime) * 1000, 2),
                    value.ru_maxrss,
                )
            print("historyBytes", board.file.stat().st_size)
        finally:
            listener.close()
            await listener.wait_closed()
            control.worker.shutdown()


if __name__ == "__main__":
    asyncio.run(measure())
