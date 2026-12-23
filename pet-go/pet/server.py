"""Single device service. Visible panels and web clients share one executor."""

from __future__ import annotations

import asyncio
import json
import logging
import os
import secrets
import signal
import socket
import struct
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from urllib.parse import urlsplit

from shared import selftest, startup
from shared import home, lifecycle, web_access

from . import companion, info, life, motion, probe, rules, snapshots, store
from .home import DECOR


class Control:
    """Orders presence, time and mutations in a single bounded worker."""

    operations = (
        frozenset(rules.ACTIONS)
        | life.OPS
        | snapshots.OPS
        | {
            "adopt",
            "rename",
            "select",
            "look",
            "policy",
            "pause",
            "vacation",
            "startGame",
            "move",
            "stopGame",
            "takeGame",
            "decorate",
            "batchPolicy",
            "explorationReward",
            "buy",
            "claim",
            "remember",
            "deleteMemory",
            "previewTheme",
            "applyTheme",
            "removeTheme",
            "clearMemory",
        }
    )

    def __init__(self, board: store.Board):
        self.board = board
        self.life = lifecycle.Lifetime()
        self.worker = ThreadPoolExecutor(1, thread_name_prefix="pet")
        self.report = {}
        self.notify = lambda: None
        self.faults: dict[str, str] = {}
        self.web_error = ""
        self.urls = []
        self.fingerprint = ""
        self.web_port = 443  # OEM login hint only.
        self.access = web_access.Access("pet-go")
        self.pending = 0
        self.testing = asyncio.Lock()
        self.startup = startup.Session()
        self.startup.runner = self._inspect_startup
        self.reloaded = asyncio.Event()
        self.config = {}
        self.speech = None
        self.conversation = None
        self.last_reply = {}
        self.prompt_key = None
        self.prompt_at = None
        self.prompt_text = ""
        self.outreach = None
        self.last_outreach = None

    def diagnostic(self, task: str, fault: str) -> None:
        """Counts only fault transitions and verified recoveries."""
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
        """Rechecks web dependencies under the running service identity."""
        async with self.testing:
            self.report = await asyncio.to_thread(probe.inspect)
            self.startup.web_ok = self.report.get(
                "webReady", not self.report["problem"]
            )
            self.diagnostic("setup", self.report["problem"])
            self.reloaded.set()
            return self.report

    def _visible(self):
        return bool(self.life.pages or self.life.panels)

    def _transition(self, active):
        # Queue synchronously, so another client's first read cannot overtake
        # the final departure or the offline interval on the next arrival.
        self.pending += 1
        future = asyncio.get_running_loop().run_in_executor(
            self.worker, self.board.presence, active, int(self.board.clock())
        )

        def finished(done):
            self.pending -= 1
            self.life.changed.set()
            if done.cancelled() or done.exception():
                self.diagnostic("presence", "failed")
            else:
                self.diagnostic("presence", "")

        future.add_done_callback(finished)

    def attach(self, peer: object, kind: str) -> None:
        """Registers a verified connection, accounting only real UI presence."""
        before = self._visible()
        self.life.attach(peer, kind)
        if not before and self._visible():
            self._transition(True)

    def detach(self, peer: object) -> None:
        """Revokes session grants immediately when the last UI disappears."""
        before = self._visible()
        self.life.detach(peer)
        if self.speech and self.speech.card and not self.life.panels:
            self.cancel_speech()
        if before and not self._visible():
            self.forget()
            self._transition(False)

    def cancel_speech(self):
        """Invalidate the current voice grant immediately."""
        if self.speech:
            self.speech.cancel()
            self.speech = None

    def forget(self) -> None:
        """Cancels in-flight replies and discards volatile service credentials."""
        self.cancel_speech()
        if self.outreach:
            self.outreach.cancel()
            self.outreach = None
        self.config = {}
        self.last_reply = {}
        self.prompt_text = ""
        if self.conversation:
            self.conversation.cancel()
            self.conversation = None

    async def _work(self, cmd, device=False, grant=None):
        rules.require(self.pending < 16, "家园繁忙")
        self.pending += 1
        try:
            return await asyncio.get_running_loop().run_in_executor(
                self.worker, self.board.command, cmd, device, grant
            )
        finally:
            self.pending -= 1
            self.life.changed.set()

    def _target(self, cmd):
        family = self.board.family
        for key, field in (
            ("generation", "generation"),
            ("revision", "revision"),
            ("petId", "current"),
        ):
            if cmd.get(key) != family[field]:
                raise store.Conflict("家园已更新，请刷新")
        rules.require(self._visible() and family["current"], "请先进入家园")
        return family["pets"][family["current"]]

    async def _chat(self, cmd):
        pet = self._target(cmd)
        uid = cmd["petId"]
        text = cmd.get("text")
        rules.require(isinstance(text, str) and 0 < len(text.strip()) <= 500)
        rules.require(not self.conversation, "宠物正在回应")
        config = self.config
        answer = "我在这里，一起玩吧！"
        mode = "local"
        if config:
            # Re-authorize sending for each chosen pet and each turn.
            rules.require(cmd.get("grant") == config["grant"], "请重新确认外发")
            context = {"species": rules.SPECIES[pet["kind"]][0]}
            if config["recall"]:
                memories = await self._work({"op": "memories", "petId": uid})
                context["preferences"] = memories["items"][-3:]
            self._target(cmd)
            rules.require(config is self.config and not self.conversation)
            addresses = {urlsplit(url).hostname for url in self.urls}
            task = asyncio.create_task(
                companion.reply(config, text, context, addresses)
            )
            self.conversation = task
            try:
                result = await task
            except asyncio.CancelledError:
                raise rules.Invalid("对话已取消") from None
            except Exception:  # noqa: BLE001 - never expose upstream errors
                mode = "offline"
                self.diagnostic("chat", "offline")
            else:
                self._target(cmd)
                rules.require(config is self.config, "对话已取消")
                answer = result["reply"]
                mode = "model"
                self.diagnostic("chat", "")
                memory = result.get("memory") if config["remember"] else ""
                action = result.get("action")
                if action not in config.get("suggestions", ()):
                    action = ""
                if memory or action:
                    outcome = await self._work(
                        {
                            "op": "modelResult",
                            "args": {"memory": memory, "action": action},
                            "generation": cmd["generation"],
                            "revision": cmd["revision"],
                            "petId": uid,
                            "requestId": secrets.token_hex(16),
                        },
                        grant=lambda: config is self.config and self._visible(),
                    )
                    if action:
                        answer += " · " + rules.ACTIONS[action]
                        answer += "已执行" if outcome["applied"] else "未满足条件"
            finally:
                if self.conversation is task:
                    self.conversation = None
        rules.require(self._visible() and config is self.config, "对话已结束")
        rules.require(self.board.family["current"] == uid, "主宠已切换")
        self.last_reply = {"petId": uid, "text": answer, "mode": mode}
        self.notify()
        return self.last_reply

    def _prompt(self, result):
        """Share one brief message across viewers, without a timer or I/O."""
        now = int(self.board.clock())
        pet = result["pets"].get(result["current"], {})
        key = (result["generation"], result["current"],
               pet.get("life", {}).get("localPrompt"))
        if key != self.prompt_key:
            self.prompt_at = None
            self.prompt_key = key
        message = life.prompt(result, now, visible=self._visible())
        if not message or self.conversation and (not self.outreach or self.outreach.done()):
            self.prompt_text = ""
        elif self.prompt_at is None or now - self.prompt_at >= life.CARE_PERIOD:
            self.prompt_at, self.prompt_text = now, message
        if self.prompt_at is not None and 0 <= now - self.prompt_at < 30:
            return self.prompt_text
        return ""

    async def _invite(self, config, fixed, message, mode):
        """Send a short event summary only. Never run suggestions or tools."""
        try:
            pet = self._target(fixed)
            rules.require(config is self.config and config.get("proactive"))
            rules.require(not self.conversation and not self.speech)
            hosts = {urlsplit(url).hostname for url in self.urls}
            task = asyncio.create_task(companion.reply(
                config | dict(remember=False, recall=False, suggestions=[]),
                message, {"species": rules.SPECIES[pet["kind"]][0]}, hosts,
            ))
            self.conversation = task
            try:
                result = await task
            finally:
                if self.conversation is task:
                    self.conversation = None
            self._target(fixed)
            state = await self._work({"op": "state"})
            self._target(fixed)
            if config is not self.config or not life.prompt(
                state, int(self.board.clock()), visible=self._visible()
            ):
                return
            answer = result["reply"]
            self.prompt_text = answer
            if mode == "journal" and config.get("journal"):
                # Record a local daily summary, never conversation text.
                await self._work(
                    fixed | {
                        "op": "journalEntry", "requestId": secrets.token_hex(16),
                    },
                    grant=lambda: config is self.config and self._visible(),
                )
            self.notify()
            self.diagnostic("invitation", "")
        except Exception:  # Never log an endpoint or model response.
            self.diagnostic("invitation", "offline")

    async def invite(self):
        """One invitation per interval. A state read cannot trigger traffic."""
        config = self.config
        now = int(self.board.clock())
        if (
            not config.get("proactive") or not self._visible()
            or self.outreach and not self.outreach.done()
            or self.conversation or self.speech or self.life.closing
            or self.last_outreach is not None
            and now - self.last_outreach < life.CARE_PERIOD
        ):
            return
        state = await self._work({"op": "state"})
        if config is not self.config or self.conversation or self.speech:
            return
        message = life.prompt(state, now, visible=self._visible())
        if not message or state.get("clockWarning") or state.get("dataError"):
            return
        uid = state["current"]
        mode = state["pets"][uid]["life"]["localPrompt"]
        fixed = dict(generation=state["generation"], revision=state["revision"],
                     petId=uid)
        self._target(fixed)
        self._prompt(state)
        self.prompt_at = self.last_outreach = now
        self.outreach = asyncio.create_task(self._invite(config, fixed, message, mode))

    async def call(self, command: dict, device: bool = False) -> dict:
        """Routes authenticated commands and emits invalidations after commit."""
        rules.require(isinstance(command, dict))
        rules.require(not self.life.closing, "服务正在退出")
        op = command.get("op")
        rules.require(isinstance(op, str))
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
            self.forget()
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
        if op == "actions":
            return {
                "species": rules.SPECIES,
                "actions": rules.ACTIONS,
                "poses": motion.POSES,
                "movement": motion.FRAMES,
                "games": rules.GAMES,
                "needs": rules.NEEDS,
                "shop": rules.SHOP,
                "decor": DECOR,
                "prompts": life.PROMPTS,
                "plan": life.PLAN,
                "colors": rules.COLORS,
            }
        if op == "card" and device:
            rules.require(self.speech is not None)
            return self.speech.panel(self, command)
        if op == "companion":
            rules.require(self._visible())
            args = command.get("args")
            rules.require(type(args) is dict)
            if args.get("enabled") is False:
                self.forget()
            else:
                pet = self._target(command)
                config = companion.settings(args)
                actions = args.get("suggestions", [])
                rules.require(
                    type(actions) is list and len(actions) <= len(life.CARE)
                    and all(
                        type(key) is str and key in life.CARE
                        and key in pet["life"]["enabled"] for key in actions
                    )
                    and len(set(actions)) == len(actions),
                    "请先为当前伙伴开启对应的照料计划",
                )
                config["suggestions"] = sorted(actions)
                config["proactive"] = args.get("proactive") is True
                config["journal"] = args.get("journal") is True
                rules.require(not config["journal"] or (
                    config["proactive"] and self.board.memory_key is not None
                ), "日记需要在场陪伴授权和加密存储")
                self.forget()
                self.config = config | {"grant": secrets.token_hex(16)}
            self.notify()
            return {"enabled": bool(self.config)}
        if op == "chat":
            return await self._chat(command)
        if op in self.operations:
            rules.require(self._visible(), "请先进入家园")
        previous = self.board.family["current"]
        result = await self._work(command, device)
        if op in ("previewImport", "cancelImport", "export", "previewTheme"):
            return result
        if op in self.operations or op in ("runtime", "clearLogs"):
            if op in (
                "commitImport", "autoCare", "localPrompt", "pause", "vacation",
            ) or previous != self.board.family["current"]:
                self.forget()
            self.notify()
        if op != "state":
            return result
        result.update(self.life.state(result["backgroundEnabled"]))
        result["companion"] = {
            k: v for k, v in self.config.items() if k != "credential"
        }
        result["speech"] = self.last_reply
        result["localPrompt"] = self._prompt(result)
        result["webAccess"] = self.access.state()
        result["startup"] = self.startup.state()
        if device:
            turn = self.speech
            if turn and turn.card and turn.stream and not turn.started:
                result["card"] = {
                    "ref": turn.ref, "direction": turn.direction,
                    "host": urlsplit(turn.config["endpoint"]).hostname,
                }
            result.update(
                setup=self.report,
                urls=self.urls,
                port=self.web_port,
                fingerprint=self.fingerprint,
                webError=self.web_error,
            )
        return result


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
                control.attach(writer, kind)
                try:
                    writer.write(b"OK\n")
                    await asyncio.wait_for(writer.drain(), 3)
                    if kind == "panel":
                        control.notify()
                    await reader.read(1)
                finally:
                    control.detach(writer)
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
    data = home.Layout("pet-go").service_path()
    history = home.Layout("pet-go", history=True).service_path()

    def overhead():
        return info.dispatch(info.HELPER, {"op": "storage"})["bytes"]

    credentials = Path(os.environ["CREDENTIALS_DIRECTORY"])
    memory_key = (credentials / "memory.key").read_bytes()
    if len(memory_key) != 32:
        raise ValueError("invalid credential")
    board = store.Board(data, history, overhead, memory_key=memory_key)
    control = Control(board)
    listener = await asyncio.start_unix_server(
        lambda r, w: panel(control, r, w), info.PANEL, limit=32768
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
                if control._visible():
                    try:
                        if await asyncio.get_running_loop().run_in_executor(
                            control.worker, board.tick
                        ):
                            control.notify()
                        await control.invite()
                        control.diagnostic("clock", "")
                    except Exception:
                        control.diagnostic("clock", "failed")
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
        control.forget()
        if control._visible() or life.quit_requested:
            await asyncio.get_running_loop().run_in_executor(
                control.worker, board.presence, False, int(board.clock())
            )
        await asyncio.to_thread(control.worker.shutdown, wait=True)
        if life.quit_requested:
            life.mark_quit("completed")
        board.budget.event("stop")
        board.budget.flush()


if __name__ == "__main__":
    asyncio.run(serve())
