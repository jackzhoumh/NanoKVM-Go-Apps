"""One persistent Dice board, accessed over private IPC and authenticated HTTPS."""

from __future__ import annotations

import asyncio
import json
import logging
import os
import signal
import socket
import struct
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from shared import selftest, startup
from shared import home, lifecycle, web_access

from . import engine, info, probe, rules, store


class Control:
    """Dispatches disk work in order. Preview never blocks ordinary rolls."""

    def __init__(self, board: store.Board):
        self.board = board
        self.life = lifecycle.Lifetime()
        self.worker = ThreadPoolExecutor(1, thread_name_prefix="table")
        self.report = {}
        self.notify = lambda: None
        self.faults: dict[str, str] = {}
        self.web_error = ""
        self.urls = []
        self.fingerprint = ""
        self.web_port = 443  # OEM login hint only.
        self.access = web_access.Access("dice-go")
        self.pending = 0
        self.analysis = None
        self.preview = engine.Preview()
        self.testing = asyncio.Lock()
        self.startup = startup.Session()
        self.startup.runner = self._inspect_startup
        self.reloaded = asyncio.Event()

    def diagnostic(self, task: str, fault: str) -> None:
        """Counts only actual fault changes and successful recoveries."""
        if fault:
            if self.faults.get(task) != fault:
                self.board.budget.event("error")
            self.faults[task] = fault
        elif self.faults.pop(task, None):
            self.board.budget.event("recovered")

    async def _inspect_startup(self, session):
        prior = session.web_ok
        async with self.testing:
            await selftest.inspect(
                self, __package__, Path(__file__).resolve().parents[1], session
            )
        if session.forced and prior != session.web_ok:
            self.reloaded.set()

    async def check(self) -> dict:
        """Refreshes provider information under the running service identity."""
        async with self.testing:
            self.report = await asyncio.to_thread(probe.inspect)
            self.startup.web_ok = self.report.get(
                "webReady", not self.report["problem"]
            )
            self.diagnostic("setup", self.report["problem"])
            self.reloaded.set()
            return self.report

    async def interactive(self, owner: object, cmd: dict) -> dict:
        """Queue a controller action on the same writer as ordinary throws."""
        if cmd.get("action") != "disconnect":
            rules.require(not self.life.closing and self.pending < 16)
        self.pending += 1
        try:
            result = await asyncio.get_running_loop().run_in_executor(
                self.worker, self.board.interactive, owner, cmd
            )
            self.notify()
            return result
        finally:
            self.pending -= 1
            self.life.changed.set()

    async def call(self, command: dict, device: bool = False) -> dict:
        """Enforces limits and signals listeners only after durable changes."""
        rules.require(isinstance(command, dict))
        rules.require(not self.life.closing, "服务正在退出")
        op = command.get("op")
        if op == "quit":
            rules.require(command.get("confirm") is True, "请先确认完全退出")
            ok, reason = self.life.begin_quit(command.get("serviceInstance"))
            if not ok:
                if reason == "instance_mismatch":
                    raise store.Conflict("服务实例已变化，请刷新后再试")
                if reason == "setup_active":
                    raise store.Conflict("依赖安装任务进行中，暂不可退出")
                raise store.Conflict("服务正在退出")
            self.life.mark_quit("draining")
            await asyncio.get_running_loop().run_in_executor(
                self.worker, self.board.cancel_table
            )
            return {
                "accepted": True,
                "quitPhase": self.life.quit_phase,
                "serviceInstance": self.life.instance_id,
            }
        if op == "webport":
            self.pending += 1
            try:
                return await self.access.edit(command, self.notify)
            finally:
                self.pending -= 1
                self.life.changed.set()
        if op in ("launchingJob", "launchFailed") and device:
            self.life.launching_job(op == "launchingJob")
            return {"accepted": True}
        if op in ("startup", "startupRecheck"):
            return startup.expose(self.startup, op, local=device)
        if op == "recheck" and device:
            return {"setup": await self.check()}
        if op == "probability":
            rules.require(
                not self.analysis or self.analysis.done(), "概率计算中"
            )
            self.analysis = asyncio.create_task(
                asyncio.to_thread(
                    self.preview,
                    command.get("rule"),
                    command.get("target", 0),
                )
            )
            return await asyncio.shield(self.analysis)
        rules.require(self.pending < 16, "骰桌繁忙")
        self.pending += 1
        try:
            reply = await asyncio.get_running_loop().run_in_executor(
                self.worker, self.board.command, command, device
            )
        except OSError as error:
            self.diagnostic(op, str(error.errno))
            raise
        else:
            if op == "storage":
                self.diagnostic(
                    "storage", "unknown" if reply["unknown"] else ""
                )
            elif op in (
                "config",
                "background",
                "roll",
                "clearHistory",
                "clearLogs",
            ):
                self.diagnostic(op, "")
        finally:
            self.pending -= 1
            self.life.changed.set()
        if op in (
            "roll",
            "config",
            "background",
            "clearHistory",
            "clearLogs",
            "visual",
        ):
            self.notify()
        if op in ("state", "background"):
            reply = reply | self.life.state(reply["backgroundEnabled"])
        if op == "state":
            reply["webAccess"] = self.access.state()
            reply["startup"] = self.startup.state()
        if device and op == "state":
            return reply | {
                "setup": self.report,
                "urls": self.urls,
                "port": self.web_port,
                "fingerprint": self.fingerprint,
                "webError": self.web_error,
            }
        return reply


async def panel(
    control: Control, reader: asyncio.StreamReader, writer: asyncio.StreamWriter
) -> None:
    """Accepts a single local command or a lifetime connection until EOF."""
    try:
        peer = writer.get_extra_info("socket").getsockopt(
            socket.SOL_SOCKET, socket.SO_PEERCRED, 12
        )
        if struct.unpack("3i", peer)[1] not in (0, os.getuid()):
            return
        try:
            cmd = json.loads(await asyncio.wait_for(reader.readline(), 3))
            if isinstance(cmd, dict) and cmd.get("op") == "hold":
                kind = cmd.get("kind")
                if kind == "panel":
                    control.startup.earlier(cmd.get("coldStart"))
                if control.life.closing or kind not in ("panel", "setup"):
                    return
                control.life.attach(writer, kind)
                try:
                    writer.write(b"OK\n")
                    await asyncio.wait_for(writer.drain(), 3)
                    if kind == "panel":
                        control.notify()
                    await reader.read(1)
                finally:
                    control.life.detach(writer)
                    if kind == "panel":
                        control.notify()
                return
            reply = await control.call(cmd, True)
        except (rules.Invalid, store.Conflict) as error:
            reply = {"error": str(error)}
        except (
            Exception
        ):  # noqa: BLE001 - sanitize failures at the process boundary
            reply = {"error": "操作失败"}
        writer.write(json.dumps(reply).encode() + b"\n")
        await asyncio.wait_for(writer.drain(), 3)
    finally:
        writer.close()


async def _network(control: Control) -> None:
    await selftest.serve_web(control, __package__)


async def serve() -> None:
    """Checks mounts and closes all listeners and writers on shutdown."""
    logging.disable(logging.CRITICAL)
    os.umask(0o077)
    root = Path(__file__).resolve().parents[1]
    identity = root.stat().st_ino
    data = home.Layout("dice-go").service_path()
    history = home.Layout("dice-go", history=True).service_path()

    def overhead():
        return info.dispatch(info.HELPER, {"op": "storage"})["bytes"]

    board = store.Board(data, history, overhead)
    control = Control(board)
    listener = await asyncio.start_unix_server(
        lambda r, w: panel(control, r, w), info.PANEL, limit=1 << 17
    )
    life = control.life
    control.startup.mark("panel")

    def stop():
        life.closing = True
        life.changed.set()

    for sig in (signal.SIGINT, signal.SIGTERM):
        asyncio.get_running_loop().add_signal_handler(sig, stop)
    control.startup.mark("core")
    web_task = asyncio.create_task(_network(control))
    next_check = life.clock() + 5
    try:
        while not life.closing:
            life.changed.clear()
            idle = life.remaining(board.background)
            if idle == 0 and not control.pending:
                break
            delay = next_check - life.clock()
            if delay <= 0:
                if (
                    not (root / "main.py").is_file()
                    or root.stat().st_ino != identity
                ):
                    break
                await asyncio.to_thread(board.budget.flush)
                next_check = life.clock() + 5
                continue
            if idle:
                delay = min(idle, delay)
            try:
                await asyncio.wait_for(life.changed.wait(), delay)
            except TimeoutError:
                pass
    finally:
        if life.quit_requested:
            await asyncio.sleep(0.08)
        await life.close_listener(listener)
        control.reloaded.set()
        web_task.cancel()
        await control.startup.close()
        control.access.close()
        await asyncio.gather(web_task, return_exceptions=True)
        if control.analysis:
            await asyncio.gather(control.analysis, return_exceptions=True)
        await asyncio.get_running_loop().run_in_executor(
            control.worker, board.cancel_table
        )
        await asyncio.to_thread(control.worker.shutdown, wait=True)
        if life.quit_requested:
            life.mark_quit("completed")
        board.budget.event("stop")
        board.budget.flush()


if __name__ == "__main__":
    asyncio.run(serve())
