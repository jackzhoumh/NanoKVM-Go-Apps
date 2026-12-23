"""Single device service. Visible panels and web clients share one executor."""

from __future__ import annotations

import asyncio
import json
import logging
import os
import signal
import socket
import struct
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from shared import home, lifecycle, selftest, startup, web_access

from . import (
    accounts,
    components,
    desktop,
    identity,
    info,
    ledger,
    probe,
    relay,
    rules,
    store,
)


class Control:
    """Orders presence, time and mutations in a single bounded worker."""

    def __init__(self, board: store.Board):
        self.board = board
        self.life = lifecycle.Lifetime()
        self.worker = ThreadPoolExecutor(1, thread_name_prefix="dashboard")
        self.report = {}
        self.notify = lambda: None
        self.faults: dict[str, str] = {}
        self.web_error = ""
        self.urls = []
        self.fingerprint = ""
        self.web_port = 443  # OEM login hint only.
        self.access = web_access.Access("ai-dashboard")
        self.pending = 0
        self.testing = asyncio.Lock()
        self.startup = startup.Session()
        self.startup.runner = self._inspect_startup
        self.reloaded = asyncio.Event()
        self.host = relay.Host(Path(info.PANEL).parent)
        self.updates = components.Manager(board)
        self.identities = identity.Identity(self)
        self.desktop = desktop.Sessions()
        self.scans = {}
        self.batches = {}
        self.batch_tasks = set()
        self.room = asyncio.Semaphore(32)
        self.calls = set()
        self.admissions = None
        self.exporting = False
        self.capacity = asyncio.Semaphore(3)
        self.update_task = None
        self.quit_operation = None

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
            root = Path(__file__).resolve().parents[1]
            if session.forced:
                await selftest.inspect(self, __package__, root, session)
            else:
                await probe.required(self, root, session)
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

    def attach(self, peer: object, kind: str) -> None:
        """Only the panel and authenticated visible pages satisfy presence."""
        was = self._visible()
        self.life.attach(peer, kind)
        if not was and self._visible():
            asyncio.create_task(
                asyncio.to_thread(self.board.budget.refresh, force=True)
            )

    def detach(self, peer: object) -> None:
        """Release without extending the lease for a model call."""
        was_panel = peer in self.life.panels
        self.life.detach(peer)
        if was_panel and not self.life.panels:
            self.board.seed = None

    async def work(self, fn, *args):
        """Orders writes, including results of concurrent account queries."""
        if self.room.locked():
            raise rules.Invalid("服务繁忙")
        return await self._ordered(fn, *args)

    async def reserve(self, *request) -> tuple:
        """Share one writer turn only among calls already waiting together."""
        if self.admissions is None:
            requests = []
            writer = asyncio.create_task(self._admit(requests))
            self.admissions = requests, writer
        requests, writer = self.admissions
        index = len(requests)
        requests.append(request)
        results = await asyncio.shield(writer)
        result = results[index]
        if isinstance(result, rules.Invalid):
            raise result
        return result

    async def _admit(self, requests):
        # Close the group before submission. Later arrivals must requeue
        # behind any intervening revocation, rotation or configuration edit.
        self.admissions = None
        return await self.work(self.board.begin_batch, requests)

    async def _ordered(self, fn, *args):
        """Wait for writer capacity for work which was already accepted."""
        async with self.room:
            self.pending += 1
            try:
                return await asyncio.get_running_loop().run_in_executor(
                    self.worker, fn, *args
                )
            finally:
                self.pending -= 1
                self.life.changed.set()

    async def _refresh(self, name, manual, entry=None):
        # Bound the whole transaction, including lookup and final write.
        async with self.capacity:
            if entry is not None:
                entry["status"] = "running"
                manual = entry["manual"]
            job = await self._ordered(
                relay.lookup_jobs,
                self.board,
                name,
                manual,
                entry["identity"] if entry else None,
            )
            if not job:
                if entry:
                    ref = entry["identity"][0]
                    last = self.board.state["readings"].get(ref, {})
                    until = last.get("blockedUntil", 0)
                    entry["detail"] = dict(
                        next=max(until, last.get("next", 0)),
                        reason="限流等待"
                        if until > self.board.clock()
                        else "账号无效、已停用、无授权或未到期",
                    )
                return "skipped"
            result = await relay.refresh(self.host, job[-1])
            status = await self._ordered(
                relay.save_reading, self.board, job, result
            )
            if entry and status in ("ok", "failed"):
                last = self.board.state["readings"].get(job[0], {})
                entry["detail"] = dict(
                    next=last.get("next"),
                    reason="、".join(
                        k + " " + v["error"]
                        for k, v in last.items()
                        if isinstance(v, dict) and v.get("error")
                    ),
                )
            if status in ("ok", "failed"):
                self.diagnostic(
                    "reading-" + job[0], "" if status == "ok" else status
                )
            return status

    async def _inspect_one(self, name, entry):
        try:
            entry["status"] = await self._refresh(name, entry["manual"], entry)
        except rules.Conflict:
            entry["status"] = "changed"
        except asyncio.CancelledError:
            entry["status"] = "interrupted"
            raise
        except Exception:
            entry["status"] = "failed"
            self.diagnostic("reading-" + entry["identity"][0], "failed")
        finally:
            self.scans.pop(name, None)
            self.notify()

    @staticmethod
    def _progress(batch):
        rows = {n: e["status"] for n, e in batch["items"].items()}
        counts = {
            k: list(rows.values()).count(k)
            for k in (
                "waiting",
                "running",
                "ok",
                "failed",
                "skipped",
                "changed",
                "interrupted",
            )
        }
        return dict(
            batchId=batch["id"],
            total=len(rows),
            items=rows,
            details={k: v.get("detail", {}) for k, v in batch["items"].items()},
            unfinished=counts["waiting"]
            + counts["running"]
            + counts["interrupted"],
            **counts,
        )

    async def _complete_batch(self, batch):
        await asyncio.gather(
            *(e["task"] for e in batch["items"].values()),
            return_exceptions=True,
        )
        for item in batch["items"].values():
            if item["status"] in ("waiting", "running"):
                item["status"] = "interrupted"
        stats = self._progress(batch)
        phase = (
            "interrupted"
            if stats["interrupted"]
            else "partial"
            if stats["failed"] or stats["changed"]
            else "ok"
        )
        try:
            await self._ordered(
                self.board.complete,
                batch["id"],
                phase,
                {k: v for k, v in stats.items() if type(v) is int},
            )
        except OSError:
            self.diagnostic("audit", "failed")
        self.notify()

    def scan(self, names, manual=False, batch_id=None):
        """Coalesce identical account generations, never rebind an old job."""
        if self.updates.busy or self.life.first_use or self.life.closing:
            raise rules.Invalid("服务暂不可刷新")
        if manual and len(self.batch_tasks) >= 16:
            raise rules.Invalid("刷新批次过多")
        entries = {}
        started = 0
        accounts = self.board.config["accounts"]
        for name in dict.fromkeys(names):
            account = accounts.get(name)
            if account is None:
                continue
            identity = (account["id"], account["generation"])
            entry = self.scans.get(name)
            if entry:
                if entry["identity"] != identity:
                    entries[name] = dict(status="changed", task=entry["task"])
                    continue
                entry["manual"] |= manual
            else:
                entry = dict(identity=identity, manual=manual, status="waiting")
                entry["task"] = asyncio.create_task(
                    self._inspect_one(name, entry)
                )
                self.scans[name] = entry
                started += 1
            entries[name] = entry
        if batch_id is None:
            return started
        batch = dict(id=batch_id, items=entries)
        self.batches[batch_id] = batch
        while len(self.batches) > 16:
            expired = next(
                (
                    k
                    for k, b in self.batches.items()
                    if k != batch_id
                    and all(e["task"].done() for e in b["items"].values())
                ),
                None,
            )
            if expired is None:
                break
            del self.batches[expired]
        task = asyncio.create_task(self._complete_batch(batch))
        self.batch_tasks.add(task)
        task.add_done_callback(self.batch_tasks.discard)
        self.notify()
        return self._progress(batch) | {"started": started}

    def update(self, cmd, actor, ref=None):
        """Reserve the price task before yielding to a concurrent client."""
        rules.require(not self.update_task, "价格更新任务繁忙")
        rules.require(not self.life.first_use and not self.life.closing)
        rules.require(
            cmd.get("revision") == self.board.config["revision"],
            "配置已变更，请重新确认",
        )
        raw = None
        if cmd["op"] == "importPrices":
            raw = self.updates.consume(cmd, actor)

        async def task():
            operation = ref
            outcome = "ok"
            try:
                if not operation:
                    operation = await self._ordered(
                        self.board.requested, actor, cmd
                    )
                await self.updates.run(self, cmd, raw)
            except Exception:
                if self.updates.next_check <= time.time():
                    self.updates.next_check = int(time.time()) + 3600
                self.diagnostic("prices", "failed")
                outcome = "failed"
            else:
                self.diagnostic("prices", "")
            finally:
                try:
                    if operation:
                        await self._ordered(
                            self.board.complete, operation, outcome
                        )
                finally:
                    self.update_task = None
                    self.notify()

        self.update_task = asyncio.create_task(task())

    async def call(
        self, cmd: dict, device: bool = False, actor="web", proof=None
    ) -> dict:
        """Run authenticated local or remote management commands."""
        rules.require(type(cmd) is dict and not self.life.closing)
        op = cmd.get("op")
        if device:
            actor = "panel"

        async def checked(fn, *args):
            def run():
                if proof is not None:
                    ref, _ = self.board.authorize(proof, "admin")
                    rules.require(ref == actor, "管理授权已失效")
                return fn(*args)

            return await self.work(run)

        if proof is not None and op in (
            "startup",
            "startupRecheck",
            "storage",
            "refreshStatus",
        ):
            await checked(lambda: None)
        if op == "ackOperation":
            rules.require(device)
            return await checked(self.board.acknowledge, cmd["operationId"])
        if op == "chooseDesktop":
            rules.require(device and self.board.config["otp"])
            self.desktop.select(cmd.get("ref"))
            self.notify()
            return {"selected": True}
        if op == "switchPreview":
            return await checked(accounts.switches, self.board, cmd)
        if op == "switchHistory":

            def history():
                offset = rules.number(cmd.get("offset", 0), 0, 200)
                items = [
                    i for i in self.board.audit if i["op"] == "switchAccount"
                ]
                return dict(
                    items=items[offset : offset + 30],
                    total=len(items),
                    selections=self.board.state["switches"],
                )

            return await checked(history)
        if op in ("providerAccounts", "accountModels"):

            def listing():
                snap = self.board.snapshot()
                if op == "accountModels":
                    name, _ = accounts.locate(self.board.config, cmd["ref"])
                    row = snap["accounts"][name]
                    return dict(
                        models=row["models"],
                        revision=snap["revision"],
                        defaultModelRef=row["defaultModelRef"],
                    )
                vendor = cmd.get("provider")
                rules.require(not vendor or vendor in rules.VENDORS.values())
                return dict(
                    revision=snap["revision"],
                    accounts={
                        n: a
                        for n, a in snap["accounts"].items()
                        if not vendor or a["provider"] == vendor
                    },
                    summary={
                        v: s
                        for v, s in snap["providerSummary"].items()
                        if not vendor or v == vendor
                    },
                )

            return await checked(listing)
        if op == "preview":

            def preview():
                fields = cmd["command"]
                result = dict(
                    impact=[]
                    if device and fields["op"] == "refresh"
                    else self.board.preview(fields),
                    revision=self.board.config["revision"],
                )
                if device:
                    result["operationId"] = self.board.reserve_panel(fields)
                return result

            return await checked(preview)
        if op == "identityDetail":
            rules.require(device)
            item = self.identities.view().get(cmd["name"])
            if (
                cmd["revision"] != self.board.config["revision"]
                or not item
                or item.get("ref") != cmd["ref"]
            ):
                raise rules.Conflict("授权已变更，请重新选择")
            return dict(revision=cmd["revision"], item=item)
        if op == "detail":

            def details():
                kind = cmd["kind"]
                rules.require(kind in ("account", "group"))
                snap = self.board.snapshot()
                if cmd["revision"] != snap["revision"]:
                    raise rules.Conflict("配置已变更，请重新加载")
                return dict(
                    item=snap[kind + "s"][cmd["name"]],
                    revision=snap["revision"],
                )

            return await checked(details)
        if op == "unsettled":

            def debts():
                offset = rules.number(cmd.get("offset", 0), 0, 2**53 - 1)
                entries = ledger.unsettled(self.board)
                return dict(
                    items=entries[offset : offset + 30], total=len(entries)
                )

            return await checked(debts)
        if op == "operationStatus":

            def status():
                for item in self.board.audit:
                    if item["operationId"] == cmd["operationId"]:
                        return item.copy()
                return dict(operationId=cmd["operationId"], result="unknown")

            return await checked(status)
        if op in ("launchingJob", "launchFailed") and device:
            self.life.launching_job(op == "launchingJob")
            return {"accepted": True}
        if op in ("startup", "startupRecheck"):
            return startup.expose(self.startup, op, local=device)
        if op == "recheck" and device:
            return {"setup": await self.check()}
        if op == "state":
            snap = await checked(self.board.snapshot)
            if not self.board.config["otp"]:
                self.desktop.close()
            if proof is None:
                snap["desktop"] = self.desktop.status(None if device else actor)
                if not device:
                    snap["desktopClients"] = desktop.capabilities()
            snap.update(self.life.state(snap["backgroundEnabled"]))
            snap.update(
                webAccess=self.access.state(),
                startup=self.startup.state(),
                priceUpdate=self.updates.state(actor),
                storage=self.board.budget.snapshot(),
                urls=self.urls,
                webError=self.web_error,
                systemChecks=self.report.get("system", {}),
                identities=self.identities.view(),
                refreshing=list(self.scans),
                refreshBatch=(
                    self._progress(next(reversed(self.batches.values())))
                    if self.batches
                    else None
                ),
                port=self.web_port,
                fingerprint=self.fingerprint,
            )
            if device:
                unread = await checked(self.board.unread)
                snap["unreadCount"] = len(unread)
                snap["unreadOperation"] = unread[0] if unread else None
                snap["setup"] = self.report
                if (
                    len(snap["accounts"])
                    + len(snap["groups"])
                    + len(snap["grants"])
                    >= 32
                    or sum(a["modelCount"] for a in snap["accounts"].values())
                    >= 64
                ):
                    snap.pop("unsettled", None)
                    snap["accounts"] = {
                        k: {
                            field: value
                            for field, value in a.items()
                            if field
                            not in (
                                "models",
                                "reading",
                                "usage",
                                "windows",
                                "health",
                                "tightest",
                                "rates",
                            )
                        }
                        for k, a in snap["accounts"].items()
                    }
                    snap["groups"] = {
                        name: {"id": g["id"]}
                        for name, g in snap["groups"].items()
                    }
                    for reg in snap["identities"].values():
                        reg.pop("models", None)
                    snap["compact"] = True
            return snap
        if op == "audit":
            start = rules.number(cmd.get("offset", 0), 0, 200)
            return await checked(
                lambda: {
                    "items": self.board.audit[start : start + 30],
                    "total": len(self.board.audit),
                }
            )
        if op == "storage":
            return await asyncio.to_thread(self.board.budget.refresh)
        if op == "history":
            return await checked(self.board.query, cmd.get("filters", {}))
        if op == "refresh":
            batch_id = await checked(self.board.requested, actor, cmd)
            try:
                names = self.board.config["accounts"]
                if "names" in cmd:
                    subset = cmd["names"]
                    rules.require(
                        type(subset) is list
                        and not cmd.get("name")
                        and 1 <= len(subset) <= 64
                        and all(
                            isinstance(n, str) and n in names for n in subset
                        )
                    )
                    names = list(dict.fromkeys(subset))
                if cmd.get("name"):
                    rules.require(
                        isinstance(cmd["name"], str) and cmd["name"] in names
                    )
                    names = [cmd["name"]]
                return self.scan(list(names), True, batch_id)
            except rules.Invalid:
                await self._ordered(self.board.complete, batch_id, "denied")
                raise
        if op == "refreshStatus":
            batch = self.batches.get(cmd.get("batchId"))
            rules.require(batch, "刷新批次已失效")
            return self._progress(batch)
        instance = cmd.get("serviceInstance")
        clean_cmd = cmd

        def apply():
            if op == "linkForget" and cmd.get("name") in self.identities.tasks:
                raise rules.Conflict("授权任务执行中，请先完成或取消")
            if op == "stop" and (
                instance != self.life.instance_id
                or self.life.jobs
                or self.life.handoff_until > self.life.clock()
                or self.life.closing
            ):
                ref = self.board.requested(actor, cmd)
                self.board.complete(ref, "conflict")
                raise rules.Conflict("服务实例已变化或补装中，暂不可退出")
            if (
                op == "importPrices"
                and cmd.get("revision") == self.board.config["revision"]
            ):
                try:
                    self.updates.check_offer(cmd, actor)
                except (rules.Conflict, rules.Invalid):
                    ref = self.board.requested(actor, cmd)
                    if type(cmd.get("challenge")) is str:
                        self.board.pending.pop(cmd["challenge"], None)
                    self.board.complete(ref, "denied")
                    raise
            return self.board.command(clean_cmd, actor)

        res = await checked(apply)
        if "operationId" in clean_cmd:
            clean_cmd = {
                k: v for k, v in clean_cmd.items() if k != "operationId"
            }
        if "challenge" in res:
            return res
        if op in identity.ACTIONS:
            return await self.identities.run(
                clean_cmd, actor, res["operationId"]
            )
        if op == "runtime":
            self.updates.reschedule()
        if op == "webport":
            ref = res["operationId"]
            try:
                res = await self.access.edit(clean_cmd, self.notify)
            except Exception:
                await self._ordered(self.board.complete, ref, "failed")
                raise
            await self._ordered(
                self.board.complete,
                ref,
                "failed" if res.get("portProblem") else "ok",
            )
            res["operationId"] = ref
        if op in rules.PRICE_ACTIONS:
            try:
                self.update(clean_cmd, actor, res["operationId"])
                res["started"] = True
            except (rules.Invalid, rules.Conflict) as error:
                await self._ordered(
                    self.board.complete,
                    res["operationId"],
                    "conflict"
                    if isinstance(error, rules.Conflict)
                    else "denied",
                )
                raise
        self.notify()
        if op == "stop":
            accepted, _ = self.life.begin_quit(instance)
            if not accepted:
                await self._ordered(
                    self.board.complete, res["operationId"], "conflict"
                )
                raise rules.Conflict("服务状态已变化，请刷新后再试")
            self.quit_operation = res["operationId"]
            self.life.mark_quit("draining")
            res.update(
                accepted=True,
                quitPhase=self.life.quit_phase,
                serviceInstance=self.life.instance_id,
            )
        return res

    async def schedule(self) -> None:
        """Checks independent due times only while the service is running."""
        while not self.life.closing:
            try:
                now = time.time()
                if self._visible():
                    await asyncio.to_thread(self.board.budget.refresh)
                if (
                    not self.board.uncertain
                    and self.board.time_valid()
                    and not self.life.first_use
                    and not self.report.get("problem", True)
                ):
                    await self.identities.due()
                    cfg = self.board.config
                    if (
                        cfg["priceAutoUpdate"]
                        and self.host.proc
                        and self.host.proc.returncode is None
                        and now >= self.updates.next_check
                        and not self.update_task
                    ):
                        self.update(
                            dict(op="updatePrices", revision=cfg["revision"]),
                            "scheduler",
                        )
                    if not self.update_task:
                        self.scan(
                            [
                                name
                                for name, a in cfg["accounts"].items()
                                if a["enabled"]
                                and a["monitor"]
                                and self.board.state["readings"]
                                .get(a["id"], {})
                                .get("next", 0)
                                <= now
                            ]
                        )
                self.diagnostic("schedule", "")
            except Exception:
                self.diagnostic("schedule", "failed")
            await asyncio.sleep(2)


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
        except Exception:  # noqa: BLE001 - sanitize failures at the process boundary
            reply = {"error": "操作失败"}
        raw = json.dumps(
            reply, ensure_ascii=False, separators=(",", ":")
        ).encode()
        if len(raw) >= info.MAX:
            raw = json.dumps({"error": "响应过大，请缩小查询范围"}).encode()
        writer.write(raw + b"\n")
        await asyncio.wait_for(writer.drain(), 3)
    finally:
        writer.close()


async def _network(control: Control) -> None:
    async def ready():
        await control.startup.web_checked.wait()
        if control.startup.web_ok:
            await control.updates.start(control)
            control.startup.mark("gateway")

    # The Go host validates the selected price snapshot on its own
    # startup. Keep the listener private until both startup paths succeeded.
    host_task = asyncio.create_task(ready())

    async def gateway():
        nonlocal host_task
        control.startup.mark("webImport")
        if host_task:
            try:
                await host_task
            finally:
                host_task = None
        if not control.host.proc or control.host.proc.returncode is not None:
            await control.updates.start(control)
            control.startup.mark("gateway")

    try:
        await selftest.serve_web(control, __package__, gateway)
    finally:
        if host_task:
            host_task.cancel()
            await asyncio.gather(host_task, return_exceptions=True)


def open_board(
    data: Path, history: Path, key: bytes, phases: dict
) -> store.Board:
    """Open durable state without racing the independently started helper.

    A first inventory can be unknown on a fresh install. A subsequent scan
    while restoring state precedes an actual write, so wait for the helper
    socket within its systemd start timeout. Never substitute an estimate.
    """
    initial = True
    restoring = True
    deadline = time.monotonic() + 45

    def overhead():
        nonlocal initial
        can_wait = restoring and not initial
        initial = False
        while True:
            try:
                size = info.dispatch(info.HELPER, {"op": "storage"})["bytes"]
            except (FileNotFoundError, ConnectionRefusedError):
                if not can_wait or time.monotonic() >= deadline:
                    raise
                time.sleep(0.1)
            else:
                if restoring:
                    phases.setdefault("storageReady", time.monotonic())
                return size

    try:
        return store.Board(
            data, history, key=key, overhead=overhead, phases=phases
        )
    finally:
        restoring = False


async def serve() -> None:
    """Checks mounts and closes all listeners and writers on shutdown."""
    logging.disable(logging.CRITICAL)
    phases = {"imports": time.monotonic()}
    os.umask(0o077)
    root = Path(__file__).resolve().parents[1]
    identity = root.stat().st_ino
    data = home.Layout("ai-dashboard").service_path()
    history = home.Layout("ai-dashboard", history=True).service_path()

    credentials = Path(os.environ["CREDENTIALS_DIRECTORY"])
    memory_key = (credentials / "device.key").read_bytes()
    if len(memory_key) != 32:
        raise ValueError("invalid credential")
    phases["mounts"] = time.monotonic()
    board = open_board(data, history, memory_key, phases)
    control = Control(board)
    control.startup.marks.update(phases)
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
    timer = asyncio.create_task(control.schedule())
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
                if (
                    control.host.proc
                    and control.host.proc.returncode is not None
                ):
                    control.reloaded.set()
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
        control.desktop.close()
        control.reloaded.set()
        web_task.cancel()
        await control.startup.close()
        control.access.close()
        await asyncio.gather(web_task, return_exceptions=True)
        tasks = [
            timer,
            *(e["task"] for e in control.scans.values()),
            *control.identities.tasks.values(),
            *control.calls,
        ]
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        await asyncio.gather(*control.batch_tasks, return_exceptions=True)
        if control.update_task:
            await asyncio.gather(control.update_task, return_exceptions=True)
        control.updates.discard()
        await control.host.close()
        if control.quit_operation:
            await control._ordered(
                board.complete,
                control.quit_operation,
                "partial" if board.state["active"] else "ok",
            )
        await asyncio.to_thread(control.worker.shutdown, wait=True)
        if life.quit_requested:
            life.mark_quit("completed")
        board.budget.event("stop")
        board.budget.flush()


if __name__ == "__main__":
    asyncio.run(serve())
