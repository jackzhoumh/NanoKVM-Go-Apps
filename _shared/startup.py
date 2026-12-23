"""Local start milestones and device-wide pacing for isolated self tests."""

from __future__ import annotations

import errno
import json
import os
import signal
import socket
import subprocess
import threading
import time
from contextlib import contextmanager
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    import asyncio


SLOT = 0.1
NORMAL = 0.05
BUSY = 0.01
RESERVE = 64 * 1024
WORK = "\0nanokvm.startup.work"
STALL = "\0nanokvm.startup.touch"
PRIORITY = "\0nanokvm.startup.priority"
CACHE = "startup-checks.json"
# A hung isolated child may consume at most this much scheduled time.
# Queueing, pressure pauses and earlier launch work never consume it.
PROBE_RUN_SECONDS = 45.0
ENCODER_STOPPED = -1


def origin() -> float:
    """Include interpreter imports and, for boot, the original launch helper."""
    now = time.monotonic()
    try:
        stamp = float(os.environ.get("NANOKVM_START", "0"))
        if 0 < stamp <= now:
            return stamp
        stat = Path("/proc/self/stat").read_text().rsplit(")", 1)[1].split()
        return min(now, int(stat[19]) / os.sysconf("SC_CLK_TCK"))
    except (OSError, IndexError, ValueError):
        return now


def _ticks() -> tuple[int, int]:
    with open("/proc/stat", encoding="ascii") as source:
        counts = list(map(int, source.readline().split()[1:9]))
    return sum(counts), counts[3] + counts[4]


def _video() -> int | None:
    """Only watch an active encoder. A stopped channel can retain its FPS."""
    path = Path("/proc/ax_proc/venc")
    try:
        with path.open(encoding="ascii") as source:
            for line in source:
                if line.split()[:2] == ["ID", "ChnStat"]:
                    for item in source:
                        cols = item.split()
                        if not cols or not cols[0].isdigit():
                            break
                        if cols[0] == "0":
                            if cols[1].upper() in ("STOPPED", "RESET"):
                                return ENCODER_STOPPED
                            return int(cols[4])
    except (OSError, ValueError, IndexError):
        pass
    return None


def _lease(name: str) -> socket.socket | None:
    sock = socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM)
    try:
        sock.bind(name)
        return sock
    except OSError as exc:
        sock.close()
        if exc.errno != errno.EADDRINUSE:
            raise
        return None


class Pressure:
    """Sample memory, CPU and encoder progress at most five times per second."""

    def __init__(self):
        self.next = self.allow = 0.0
        self.ticks = None
        self.video = None
        self.advanced = 0.0
        self.urgent = False

    def sample(self, now: float) -> float:
        """Return the allowed single-core seconds per shared 100 ms slot."""
        if now < self.next:
            return self.allow
        self.next = now + 0.2
        self.allow = 0.0
        try:
            with open("/proc/meminfo", encoding="ascii") as stream:
                free = next(
                    int(s.split()[1])
                    for s in stream
                    if s.startswith("MemAvailable:")
                )
            old = self.ticks
            self.ticks = total, idle = _ticks()
            frame = _video()
            if frame == ENCODER_STOPPED:
                self.video = None
            elif frame is not None and frame != self.video:
                self.advanced = now
                self.video = frame
            if free < RESERVE or (
                self.video is not None and now - self.advanced >= 1
            ):
                return 0.0
            slot = _lease(STALL)
            if slot is None:
                return 0.0
            slot.close()
            busy = (
                not old
                or total <= old[0]
                or (5 * (idle - old[1]) <= total - old[0])
            )
            self.allow = BUSY if busy else NORMAL
        except (OSError, IndexError, StopIteration, ValueError):
            pass
        return self.allow


def unlimited() -> float:
    """Queue until admitted or cancelled. Probes have a separate run guard."""
    return float("inf")


def _slice(meter, stop, deadline):
    """Lease only a common absolute time slice, never a full private budget."""
    while not stop.is_set():
        now = time.monotonic()
        if now >= deadline():
            raise TimeoutError("startup budget")
        width = meter.sample(now)
        end = min(now - now % SLOT + width, deadline())
        if end - now >= 0.002:
            if not meter.urgent:
                pending = _lease(PRIORITY)
                if pending is None:
                    stop.wait(0.01)
                    continue
                pending.close()
            lease = _lease(WORK)
            if lease:
                return lease, end
            stop.wait(0.005)
        else:
            stop.wait(max(0.001, SLOT - now % SLOT))
    raise InterruptedError("stopping")


def run_child(
    args: list[str],
    root: Path,
    stop: threading.Event,
    deadline,
    meter: Pressure,
) -> dict:
    """Pace only a new private probe group. Never stop the app or OEM units."""
    proc = None
    remaining = PROBE_RUN_SECONDS
    try:
        while True:
            lease, end = _slice(meter, stop, deadline)
            with lease:
                began = time.monotonic()
                if remaining <= 0:
                    raise TimeoutError("probe unresponsive")
                if proc is None:
                    proc = subprocess.Popen(
                        args,
                        cwd=root,
                        stdin=subprocess.DEVNULL,
                        stdout=subprocess.PIPE,
                        stderr=subprocess.DEVNULL,
                        start_new_session=True,
                        close_fds=True,
                    )
                else:
                    os.killpg(proc.pid, signal.SIGCONT)
                try:
                    raw, _ = proc.communicate(
                        timeout=max(0, end - time.monotonic())
                    )
                except subprocess.TimeoutExpired:
                    if proc.poll() is None:
                        os.killpg(proc.pid, signal.SIGSTOP)
                        remaining -= time.monotonic() - began
                        continue
                    raw, _ = proc.communicate()
                if proc.returncode or len(raw) > 65536:
                    raise ValueError("probe failed")
                result = json.loads(raw)
                if not isinstance(result, dict):
                    raise ValueError("invalid reply")
                return result
    finally:
        if proc is not None:
            if proc.poll() is None:
                try:
                    os.killpg(proc.pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
                proc.wait()
            proc.stdout.close()


class Session:
    """Observe transitions. Only external tools judge launch performance."""

    def __init__(self, started: float | None = None):
        import asyncio

        self.started = origin() if started is None else started
        self.marks = {}
        self.stop = threading.Event()
        self.meter = Pressure()
        self.task = None
        self.finished = asyncio.Event()
        self.web_checked = asyncio.Event()
        self.web_imported = asyncio.Event()
        self.closed = asyncio.Event()
        self.runner = None
        self.notify = None
        self.report = {}
        self.items = {}
        self.reasons = {}
        self.phase = "waiting"
        self.write_failed = False
        self.forced = False
        self.web_ok = False
        self.web_meter = Pressure()
        # Get the initial CPU counters while the service prepares its socket.
        # The first expensive operation otherwise pays the high-load tariff
        # even when the device is idle.
        self.web_meter.sample(time.monotonic())

    @contextmanager
    def priority(self):
        """Prioritize selected output checks without increasing the CPU share."""
        import asyncio

        lease = None if self.forced else _lease(PRIORITY)
        self.meter.urgent = lease is not None

        def release():
            self.meter.urgent = False
            if lease is not None:
                lease.close()

        delay = 5.0
        timer = asyncio.get_running_loop().call_later(delay, release)
        try:
            yield
        finally:
            timer.cancel()
            release()

    def earlier(self, stamp: object) -> None:
        """Accept an earlier local cold launch, never reset a running clock."""
        if type(stamp) in (float, int) and 0 < stamp < self.started:
            self.started = stamp

    def mark(self, name: str) -> None:
        """Record an observed transition once, even if a later retry succeeds."""
        self.marks.setdefault(name, time.monotonic())

    def timings(self) -> dict:
        """Private, monotonic durations only. Never expose paths or credentials."""
        return {
            k: round((v - self.started) * 1000, 3)
            for k, v in self.marks.items()
        }

    def state(self) -> dict:
        """Small status safe to display on an authenticated management UI."""
        return dict(
            phase=self.phase,
            items=self.items.copy(),
            scope="full" if self.forced else "required",
            reasons=self.reasons.copy(),
            cacheWriteFailed=self.write_failed,
            forced=self.forced,
        )

    def launch(self, force: bool = False) -> dict:
        """Coalesce requests for the same in-flight inspection."""
        import asyncio

        if (
            self.runner
            and not self.stop.is_set()
            and (self.task is None or self.task.done() and force)
        ):
            self.forced = force
            self.finished.clear()
            self.items = {}
            self.reasons = {}
            self.write_failed = False
            self.phase = "checking"
            self.task = asyncio.create_task(self._execute())
        return {"startup": self.state()}

    async def _execute(self):
        import asyncio

        try:
            await self.runner(self)
            if self.stop.is_set():
                self.phase = "cancelled"
                return
            self.phase = (
                "failed"
                if any(
                    v in ("failed", "checking", "timeout")
                    for v in self.items.values()
                )
                else "done"
            )
            if not self.forced and self.phase == "done":
                self.mark("checks")
        except TimeoutError:
            self.phase = "timeout"
            for key, status in self.items.items():
                if status == "checking":
                    self.items[key] = "timeout"
        except asyncio.CancelledError:
            self.stop.set()
            raise
        except Exception:  # Never publish library diagnostics or paths.
            self.phase = "failed"
        finally:
            self.web_checked.set()
            self.finished.set()
            if self.notify and not self.stop.is_set():
                self.notify()

    async def wait_for(self, event: asyncio.Event) -> None:
        """Wait for a first live observation without delaying stop or removal."""
        import asyncio

        pending = [asyncio.create_task(e.wait()) for e in (self.closed, event)]
        try:
            await asyncio.wait(pending, return_when=asyncio.FIRST_COMPLETED)
            if self.closed.is_set():
                raise InterruptedError()
        finally:
            for task in pending:
                task.cancel()
            await asyncio.gather(*pending, return_exceptions=True)

    async def close(self) -> None:
        """Stop background work without holding the last UI open."""
        import asyncio

        self.stop.set()
        self.closed.set()
        if self.task:
            await asyncio.gather(self.task, return_exceptions=True)


def caption(state: dict) -> str:
    """Show status using existing compact touch glyphs."""
    phase = state.get("phase")
    if state.get("cacheWriteFailed"):
        return "检查缓存不可用"
    if phase == "done":
        items = state.get("items", {})
        hits = sum(v == "cached" for v in items.values())
        total = sum(v != "deferred" for v in items.values())
        return f"复用 {hits}/{total}"
    return {
        "checking": "检查中",
        "failed": "复检失败",
        "timeout": "复检超时",
    }.get(phase, "等待检查")


def detail(state: dict, index: int) -> str:
    """Cycle through the local check results without exposing system paths."""
    keys = list(state.get("items", {}))
    if not keys or index < 0 or index % (len(keys) + 1) == len(keys):
        return caption(state)
    key = keys[index % (len(keys) + 1)]
    value = state["items"][key]
    why = {
        "changed": "变更",
        "manual": "手动",
        "demand": "选用",
        "live": "实时",
        "new": "首次",
    }.get(state.get("reasons", {}).get(key), "")
    result = {
        "cached": "复用",
        "verified": "已检",
        "failed": "失败",
        "checking": "检查中",
        "timeout": "超时",
        "missing": "缺失",
        "deferred": "选用时检查",
    }
    return f"{key[:12]} {why}{result.get(value, '未知')}"


def _cooperate(fn, args, stop, meter):
    """Account atomic in-process web steps without freezing a live listener."""
    lease, end = _slice(meter, stop, unlimited)
    with lease:
        before = time.thread_time()
        try:
            return fn(*args)
        finally:
            # C library calls cannot be interrupted while they own live state.
            # Debit excess work against later slices before admitting a peer.
            spent = time.thread_time() - before
            width = max(BUSY, meter.allow)
            if spent > width:
                stop.wait(
                    max(0, end + (spent / width - 1) * SLOT - time.monotonic())
                )


async def paced(session, fn, *args):
    """Run one bounded web setup operation off both event loops."""
    import asyncio

    return await asyncio.to_thread(
        _cooperate, fn, args, session.stop, session.web_meter
    )


def expose(session: Session, op: str, *, local: bool = False) -> dict:
    """Use existing authenticated endpoints, with exact timings local only."""
    if op == "startupRecheck":
        return session.launch(force=True)
    state = {"startup": session.state()}
    if local:
        state["startupMs"] = session.timings()
    return state
