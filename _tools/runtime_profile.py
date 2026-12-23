"""Measure fixed application operations on disposable, fully synthetic data.

Run in a fresh interpreter for each application, with its directory, tests
and SDK on PYTHONPATH. No device services or external transports are used.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import math
import os
import resource
import secrets
import tempfile
import time
from collections import deque
from contextlib import AsyncExitStack
from pathlib import Path


def _workload(name, root, stack):
    data = root / "data"
    history = root / "history"
    for path in (data, history):
        path.mkdir(mode=0o700)

    if name == "dice-go":
        from dice import rules, store

        board = store.Board(data, history)
        rule = rules.parse("4d6kh3+2")
        board.command(
            {
                "op": "config",
                "revision": board.revision,
                "config": {"rule": rule, "presets": []},
                "requestId": secrets.token_hex(16),
            }
        )

        def roll():
            record = board.command(
                {
                    "op": "roll",
                    "generation": board.generation,
                    "revision": board.revision,
                    "requestId": secrets.token_hex(16),
                }
            )
            if not 5 <= record["total"] <= 20:
                raise ValueError("invalid roll")

        return roll

    if name == "pet-go":
        from pet import store

        board = store.Board(data, history)
        for kind in ("rabbit", "cat", "fox"):
            cfg = board.family
            board.command(
                {
                    "op": "adopt",
                    "args": {"kind": kind},
                    "generation": cfg["generation"],
                    "revision": cfg["revision"],
                    "petId": cfg["current"],
                    "requestId": secrets.token_hex(16),
                }
            )
        return board.state

    if name == "monitor-go":
        from monitor import server, store

        board = store.Board(data, history, key=secrets.token_bytes(32))
        board.series["local"] = deque(((i, i) for i in range(600)), maxlen=600)
        board.breaks["local"] = deque(range(30))
        board.inventory["local"] = {"hardware": {"cpu": "synthetic"}}
        ctl = server.Control(board)

        async def hardware():
            item = await ctl.call({"op": "detail", "view": "hardware"})
            if set(item) != {"latest", "inventory"}:
                raise ValueError("unexpected projection")

        return hardware

    if name == "ai-dashboard":
        from dashboard import store
        from test_dashboard import populate

        board = store.Board(data, history, secrets.token_bytes(32))
        populate(board)
        for account in board.config["accounts"].values():
            board.state["readings"][account["id"]] = {
                "quota": {"success": 1, "values": list(range(32))}
            }

        def totals():
            # A statistics-only grant never needs the underlying readings.
            view = board.snapshot(["pair", "shared"], {})
            if any("reading" in row for row in view["accounts"].values()):
                raise ValueError("unscoped reading")

        return totals

    if name == "clash-go":
        import lab
        from modules import engine, network, server

        fixture = lab.Lab(root)
        stack.callback(fixture.close)
        app = engine.Engine(fixture.vault, fixture.control, fixture.operations)
        link = {"address": network.LOCAL, "network": network.LOCAL + "/32"}
        manager = server.Manager(app, link, "fixture")
        stack.callback(manager.pool.shutdown)

        async def storage():
            await manager.read("storage", "")

        return storage

    if name == "voice-record":
        from voice import engine, library

        caps = {
            i: {"layout": key, "frameSize": 1024}
            for i, key in ((1, "mono"), (2, "stereo"))
        }
        ctl = engine.Engine(library.Library(data), {"m4a": caps})
        return ctl.status
    raise ValueError("unknown application")


def _usage():
    path = Path("/proc/self/smaps_rollup")
    if not path.is_file():
        path = path.with_name("smaps")
    pss = sum(
        int(s.split()[1])
        for s in path.read_text().splitlines()
        if s.startswith("Pss:")
    )
    # Some Go+ kernels omit task I/O accounting. Keep the missing counter
    # distinct from an observed interval with zero physical writes.
    try:
        io = Path("/proc/self/io").read_text().splitlines()
    except FileNotFoundError:
        return pss, None
    written = next(
        (int(s.split()[1]) for s in io if s.startswith("write_bytes:")), None
    )
    return pss, written


async def measure(name: str, seconds: int) -> dict:
    """Run a fixed 10 Hz workload. Return process costs, excluding setup."""
    with tempfile.TemporaryDirectory() as folder:
        async with AsyncExitStack() as stack:
            work = _workload(name, Path(folder), stack)
            is_async = asyncio.iscoroutinefunction(work)
            if is_async:
                await work()
            else:
                work()
            peak, written = _usage()
            samples = []
            cpu = 0
            started = time.monotonic()
            for index in range(seconds * 10):
                await asyncio.sleep(
                    max(0, started + index / 10 - time.monotonic())
                )
                before = time.perf_counter_ns()
                clock = time.process_time_ns()
                if is_async:
                    await work()
                else:
                    work()
                cpu += time.process_time_ns() - clock
                samples.append(time.perf_counter_ns() - before)
                if index % 10 == 0:
                    peak = max(peak, _usage()[0])
            await asyncio.sleep(max(0, started + seconds - time.monotonic()))
            elapsed = time.monotonic() - started
            end, final = _usage()
            samples.sort()
            return {
                "app": name,
                "count": len(samples),
                "seconds": round(elapsed, 3),
                "cpuUs": round(cpu / len(samples) / 1000, 3),
                "p50Us": round(samples[(len(samples) - 1) // 2] / 1000, 3),
                "maxUs": round(samples[-1] / 1000, 3),
                "p95Us": round(
                    samples[math.ceil(len(samples) * 0.95) - 1] / 1000, 3
                ),
                "peakPssKiB": max(peak, end),
                "peakRssKiB": resource.getrusage(
                    resource.RUSAGE_SELF
                ).ru_maxrss,
                "writeBytes": (
                    final - written
                    if final is not None and written is not None
                    else None
                ),
            }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("app")
    parser.add_argument("--seconds", type=int, default=60)
    parser.add_argument("--rounds", type=int, default=3)
    args = parser.parse_args()
    if not (1 <= args.seconds <= 600 and 1 <= args.rounds <= 10):
        parser.error("invalid workload")
    os.umask(0o077)
    for _ in range(args.rounds):
        print(
            json.dumps(asyncio.run(measure(args.app, args.seconds))), flush=True
        )
