"""Profile the real Dice engine and local IPC with ephemeral inputs only."""

from __future__ import annotations

import argparse
import asyncio
import json
import platform
import resource
import secrets
import statistics
import subprocess
import sys
import tempfile
import time
from contextlib import contextmanager
from pathlib import Path
from unittest import mock

CASES = (
    "1d6",
    "2d6",
    "4d6kh3",
    "20d6",
    "100d6",
    "d20+2d6+d4-3",
    "weighted",
    "chain",
)
PROBES = ("2d6", "4d6kh3", "chain", "20d20", "20d100", "21d6")


def duration(start: float) -> float:
    """Returns elapsed monotonic milliseconds."""
    return round(1000 * (time.perf_counter() - start), 4)


def _cpu() -> float:
    return time.process_time() * 1000


def _peak() -> int:
    return resource.getrusage(resource.RUSAGE_SELF).ru_maxrss


def _case(name: str) -> dict:
    from dice import rules

    if name not in ("weighted", "chain"):
        return rules.parse(name)
    group = {
        "sides": "custom",
        "count": 4,
        "faces": [
            {"value": 1, "weight": 1},
            {"value": 2, "weight": 2},
            {"value": 4, "weight": 1},
        ],
    }
    if name == "chain":
        group.update(
            keep="kh",
            amount=3,
            reroll={"op": "=", "target": 1, "depth": 1},
            explode={"op": "=", "target": 4, "depth": 1},
            success={"op": ">=", "target": 3},
        )
    return {"groups": [group], "modifier": 0}


def _cold() -> dict:
    start = time.perf_counter()
    from dice import engine, server, store

    modules = duration(start)
    start = time.perf_counter()
    engine.library()
    library = duration(start)
    with tempfile.TemporaryDirectory() as folder:
        a, b = _folders(Path(folder))
        start = time.perf_counter()
        board = store.Board(a, b)
        ctl = server.Control(board)
        init = duration(start)
        started = time.perf_counter()
        board.command(_roll(board), True)
        first_write = duration(started)
        start = time.perf_counter()
        assert store.Board(a, b).latest
        reopen = duration(start)
        ctl.worker.shutdown()
    return {
        "modulesMs": modules,
        "icepoolMs": library,
        "emptyBoardMs": init,
        "firstWriteMs": first_write,
        "reopenMs": reopen,
        "peakRssKiB": _peak(),
        "cpuMs": round(_cpu(), 3),
    }


def _folders(root: Path) -> tuple[Path, Path]:
    data, history = root / "data", root / "history"
    for path in (data, history):
        path.mkdir(mode=0o700)
    return data, history


def _roll(board) -> dict:
    return {
        "op": "roll",
        "revision": board.revision,
        "generation": board.generation,
        "requestId": secrets.token_hex(16),
    }


async def _ipc(name: str) -> dict:
    from dice import engine, info, server, store

    with tempfile.TemporaryDirectory() as folder:
        root = Path(folder)
        board = store.Board(*_folders(root))
        ctl = server.Control(board)
        address = str(root / "panel.sock")
        listener = await asyncio.start_unix_server(
            lambda r, w: server.panel(ctl, r, w), address
        )

        async def send(cmd: dict) -> dict:
            reply = await asyncio.to_thread(info.dispatch, address, cmd)
            if "error" in reply:
                raise RuntimeError("unexpected IPC failure")
            return reply

        try:
            await send(
                {
                    "op": "config",
                    "revision": "0",
                    "requestId": secrets.token_hex(16),
                    "config": {"rule": _case(name), "presets": []},
                }
            )
            start = time.perf_counter()
            await send(_roll(board))
            first = duration(start)
            algorithm, writes, wall, sizes = [], [], [], []
            sample = engine.roll
            database = board._db

            def measure_sample(rule):
                before = time.perf_counter()
                record = sample(rule)
                algorithm.append(duration(before))
                return record

            @contextmanager
            def measure_db(**params):
                before = time.perf_counter()
                with database(**params) as db:
                    changes = db.total_changes
                    yield db
                    changed = db.total_changes != changes
                if changed:
                    writes.append(duration(before))

            before_bytes = board.file.stat().st_size
            cpu = _cpu()
            with (
                mock.patch.object(engine, "roll", measure_sample),
                mock.patch.object(board, "_db", measure_db),
            ):
                for _ in range(100):
                    cmd = _roll(board)
                    start = time.perf_counter()
                    result = await send(cmd)
                    wall.append(duration(start))
                    assert result["roundId"] == cmd["requestId"]
                    sizes.append(len(json.dumps(result).encode()) + 1)
            cpu_used = _cpu() - cpu
            assert len(algorithm) == len(writes) == len(wall) == 100
            return {
                "firstMs": first,
                "ipcMs": wall,
                "sampleMs": algorithm,
                "writeMs": writes,
                "replyBytes": sizes,
                "cpuMs": round(cpu_used, 3),
                "peakRssKiB": _peak(),
                "growthBytes": board.file.stat().st_size - before_bytes,
            }
        finally:
            listener.close()
            await listener.wait_closed()
            ctl.worker.shutdown()


def _probability(name: str, *, strict: bool = True) -> dict:
    from dice import engine, rules

    rule = _case(name)
    child = resource.RUSAGE_CHILDREN
    status = "ok"
    original = subprocess.run

    def observed(*args, **kwargs):
        nonlocal status
        try:
            return original(*args, **kwargs)
        except subprocess.CalledProcessError as error:
            status = (
                "memoryLimit"
                if b"MemoryError" in (error.stderr or b"")
                else "childExit"
            )
            raise
        except subprocess.TimeoutExpired:
            status = "timeout"
            raise

    with mock.patch.object(subprocess, "run", observed):
        before = time.perf_counter()
        try:
            result = engine.preview(rule, 7)
        except rules.Invalid:
            if name == "21d6":
                status = "refused"
            elif (strict and name != "20d100") or status == "ok":
                raise
            result = {"points": []}
    elapsed = duration(before)
    if status == "ok":
        assert name != "21d6"
        assert sum(int(p[2]) for p in result["points"]) == int(
            result["denominator"]
        )
    usage = resource.getrusage(child)
    return {
        "status": status,
        "ms": elapsed,
        "bins": len(result["points"]),
        "childCpuMs": round((usage.ru_utime + usage.ru_stime) * 1000, 3),
        "childPeakRssKiB": usage.ru_maxrss,
    }


def _history() -> list[dict]:
    from dice import store

    with tempfile.TemporaryDirectory() as folder:
        data, history = _folders(Path(folder))
        result = []
        for size in (10, 100, 1000):
            board = store.Board(data, history)
            board.command(
                {
                    "op": "config",
                    "requestId": secrets.token_hex(16),
                    "revision": board.revision,
                    "config": {"rule": _case("4d6kh3"), "presets": []},
                }
            )
            start = time.perf_counter()
            for _ in range(size):
                board.command(_roll(board))
            write = duration(start)
            size_bytes = board.file.stat().st_size
            start = time.perf_counter()
            board = store.Board(data, history)
            reopen = duration(start)
            allocated = board.budget.snapshot()["productBytes"]
            start = time.perf_counter()
            count = cursor = 0
            pages = []
            while True:
                before = time.perf_counter()
                data_page = board.command({"op": "history", "cursor": cursor})
                pages.append(duration(before))
                count += len(data_page["items"])
                cursor = data_page["next"]
                if not cursor:
                    break
            read = duration(start)
            assert count == size
            start = time.perf_counter()
            board.command(
                {
                    "op": "clearHistory",
                    "confirm": True,
                    "generation": board.generation,
                    "last": board.latest["roundId"],
                }
            )
            cleared = duration(start)
            assert not board.file.exists()
            result.append(
                {
                    "records": size,
                    "writeMs": write,
                    "readAllMs": read,
                    "reopenMs": reopen,
                    "pagesMs": pages,
                    "clearMs": cleared,
                    "databaseBytes": size_bytes,
                    "allocatedBytes": allocated,
                    "emptyDirectoryBytes": board.budget.snapshot()[
                        "productBytes"
                    ],
                }
            )
        return result


def _touch() -> dict:
    from preview import sample_record, simulator

    metrics = {}
    for angle in (0, 90, 180, 270):
        with simulator(angle) as ui:
            ui.status = {
                "config": {"rule": _case("4d6kh3")},
                "latest": sample_record("4d6kh3", [0, 4, 3, 5]),
            }
            ui.draw(0)
            for mode in ("idle", "animation", "menu", "details"):
                ui.detail = ui.status["latest"]
                samples = []
                redraws = 0
                cpu = _cpu()
                for i in range(160):
                    if mode == "animation" and i % 8 == 0:
                        ui.spin = 0.48
                    elif mode == "menu":
                        ui.goto("menu" if i % 2 == 0 else "home")
                    elif mode == "details":
                        ui.goto("detail")
                    redraws += int(ui.dirty or ui.spin > 0)
                    started = time.perf_counter()
                    ui.draw(1 / 16)
                    ui.fb.flush()
                    samples.append(duration(started))
                metrics[f"{angle}-{mode}"] = {
                    "ms": samples,
                    "cpuMs": round(_cpu() - cpu, 3),
                    "redraws": redraws,
                    "peakRssKiB": _peak(),
                }
    return metrics


def _run(phase: str, name: str = "") -> object:
    before = time.perf_counter()
    reply = subprocess.check_output(
        [sys.executable, "-B", __file__, "--worker", phase, name], timeout=120
    )
    elapsed = duration(before)
    result = json.loads(reply)
    if phase == "cold":
        result["processMs"] = elapsed
    return result


def profile() -> dict:
    """Runs each CPU/RSS measurement in an independent Python process."""
    output = {
        "python": platform.python_version(),
        "architecture": platform.machine(),
        "cold": [_run("cold") for _ in range(5)],
        "rolls": {},
        "probability": {},
    }
    for name in CASES:
        batches = [_run("ipc", name) for _ in range(3)]
        output["rolls"][name] = batches
        print(
            name,
            statistics.median(x for b in batches for x in b["ipcMs"]),
            flush=True,
        )
    for name in PROBES:
        output["probability"][name] = [
            _run("probability", name) for _ in range(5)
        ]
    output["history"] = _run("history")
    output["touch"] = _run("touch")
    return output


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--worker", nargs=2)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    if args.worker:
        phase, case = args.worker
        print(
            json.dumps(
                {
                    "cold": _cold,
                    "ipc": lambda: asyncio.run(_ipc(case)),
                    "probability": lambda: _probability(case),
                    "history": _history,
                    "touch": _touch,
                }[phase]()
            )
        )
    elif args.output:
        args.output.write_text(
            json.dumps(profile(), ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
    else:
        parser.error("--output required")
