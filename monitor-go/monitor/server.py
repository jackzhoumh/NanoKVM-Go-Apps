"""Monitor service. Device scheduling is independent of every visual client."""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import os
import signal
import socket
import struct
import subprocess
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from shared import selftest, startup
from shared import home, lifecycle, schedule, web_access

from . import (
    collect,
    info,
    mobile,
    probe,
    records,
    remote,
    rules,
    store,
)


class Agent:
    """Independent deadlines and resettable baselines for a single peer."""

    def __init__(self, control, key):
        self.ctl = control
        self.board = control.board
        self.key = key
        self.cfg = self.board.config["devices"][key]
        self.mode = self.cfg["mode"]
        if self.mode == "auto":
            self.mode = rules.SOURCES[self.cfg["platform"]][0]
        self.rates = collect.Rates()
        self.local = collect.Local()
        self.provider = None
        self.tasks = []
        self.slow = {}
        self.refresh = asyncio.Event()
        self.wakeup = asyncio.Event()
        self.source = ""
        self.last_status = ""
        self.counter = None
        self.stopped = False
        self.cached = None
        self.ready = asyncio.Lock()
        self.workers = set()
        self.retry = 0
        self.fault = ""
        self.missed = 0
        self.failures = 0
        self.last_success = None
        self.recovered = None
        self.gap = False

    def _reset_rates(self):
        self.rates = collect.Rates()
        self.counter = None
        self.local.last.clear()
        if self.provider and self.mode in ("ssh", "adb"):
            self.provider.reset_rates()

    def start(self):
        self.tasks = [
            asyncio.create_task(self._loop(task))
            for task in range(4)
            if (
                task != 2
                or (
                    self.cfg["processes"]
                    and self.mode not in ("browser", "prometheus")
                )
            )
            and (task != 3 or self.mode == "local")
        ]

    async def close(self):
        self.stopped = True
        self.refresh.set()
        for t in self.tasks:
            t.cancel()
        await asyncio.gather(*self.tasks, return_exceptions=True)
        if self.workers:
            await asyncio.gather(*self.workers, return_exceptions=True)
        if self.provider and self.mode != "prometheus":
            with contextlib.suppress(Exception):
                if self.mode == "ios":
                    await self.provider.close()
                else:
                    await asyncio.to_thread(self.provider.close)

    async def _loop(self, task):
        interval = (
            self.cfg["intervalMs"] * 0.001,
            600,
            self.cfg["processSeconds"],
            5,
        )[task]
        due = time.monotonic()
        if self.mode == "local" and task != 0:
            # Let the first sample and the panel through before inventory.
            due += {1: 0.3, 2: 1.0, 3: 0.6}[task]
        if self.mode != "local":
            due += int(self.key[:3], 16) % 20 * 0.025
        while not self.stopped:
            delay = max(0, due - time.monotonic())
            if task in (0, 1):
                trigger = self.wakeup if task == 0 else self.refresh
                if not trigger.is_set() and delay > 0:
                    with contextlib.suppress(TimeoutError):
                        await asyncio.wait_for(trigger.wait(), delay)
                trigger.clear()
            else:
                await asyncio.sleep(delay)
            t = time.monotonic()
            if task in (0, 1) and t < due:
                due = t
            try:
                await self.poll(task, t, max(0, round((t - due) * 1000, 2)))
            except Exception:  # noqa: BLE001 - isolate provider faults and redact output
                self.ctl.diagnostic((self.key, task), "failed")
                if task == 0:
                    self.gap = True
            due += interval
            elapsed = time.monotonic() - due
            if elapsed >= 0:
                missed = 1 + int(elapsed / interval)
                due += missed * interval
                self.ctl.missed += missed
                if task == 0:
                    self.missed += missed
                    self.gap = True
                elif task == 2:
                    self.local.proc.clear()

    async def fetch(self, task):
        if self.mode == "local":
            if task and self.ctl.startup.phase in ("waiting", "checking"):
                return await startup.paced(
                    self.ctl.startup,
                    (
                        None,
                        collect.inventory,
                        self.local.processes,
                        collect.slow,
                    )[task],
                )
            return await asyncio.to_thread(
                (
                    self.local.sample,
                    collect.inventory,
                    self.local.processes,
                    collect.slow,
                )[task]
            )
        if self.mode == "browser":
            if task == 1:
                return {"platform": self.cfg["platform"]}
            if task:
                raise NotImplementedError
            return await self.ctl.browsers.request(self.key)
        async with self.ready:
            if not self.provider:
                private = self.board.secret(self.key)
                if self.mode == "adb":
                    self.provider = mobile.Android(self.key, self.cfg, private)
                elif self.mode == "ios":
                    self.provider = mobile.IOS(self.cfg, private)
                elif self.mode == "ssh":
                    if self.ctl.ssh_identity_blocked():
                        raise NotImplementedError
                    self.provider = remote.Desktop(self.cfg, private)
                else:
                    self.provider = private or {"enabled": True}
        if self.mode == "prometheus":
            if task == 1:
                return {
                    "platform": self.cfg["platform"],
                    "mapping": self.cfg["mapping"],
                }
            if task:
                raise NotImplementedError
            return await asyncio.to_thread(
                remote.prometheus, self.cfg, self.provider
            )
        if self.mode == "ios":
            value = await self.provider.get(task)
            if (
                task != 1
                and self.ctl.capture_since is not None
                and self.provider.last < self.ctl.capture_since
            ):
                raise ConnectionError
            return value
        worker = asyncio.create_task(asyncio.to_thread(self.provider.get, task))
        self.workers.add(worker)
        worker.add_done_callback(self.workers.discard)
        return await asyncio.shield(worker)

    async def poll(self, task, t, delay_ms=0):
        started = records.now()
        if task == 0 and self.gap:
            self._reset_rates()
        src = self.mode
        payload = None
        reason = ""
        if task == 0 and self.mode != "browser" and self.retry > t + 0.01:
            reason = self.fault
        else:
            try:
                payload = await self.fetch(task)
                if payload is None or payload == {}:
                    raise ValueError
                if task == 2:
                    if not isinstance(payload, list):
                        raise ValueError
                elif not isinstance(payload, dict):
                    raise ValueError
            except (TimeoutError, subprocess.TimeoutExpired):
                reason = "timeout"
            except PermissionError:
                reason = "denied"
            except (NotImplementedError, ImportError, FileNotFoundError):
                reason = "unsupported"
            except (OSError, subprocess.SubprocessError):
                reason = "offline"
            except Exception:  # noqa: BLE001 - isolate provider faults and redact output
                reason = "invalid"
            if task == 0:
                self.retry = t + 3 if reason else 0
                self.fault = reason
            if reason:
                payload = None
        if self.stopped:
            return
        if task == 3:
            if (
                self.ctl.capture_since is not None
                and t < self.ctl.capture_since
            ):
                return
            self.slow = (payload or {}) | {
                "sensorTimeMs": started,
                "sensorStatus": reason or "ok",
            }
            topology = await asyncio.to_thread(collect.topology)
            if self.cached is not None and self.cached != topology:
                self.refresh.set()
            self.cached = topology
            return
        self.ctl.diagnostic((self.key, task), reason)
        quality = reason or "ok"
        if (
            not task
            and reason
            and self.cfg["mode"] == "auto"
            and self.key in self.ctl.browsers.live
        ):
            try:
                payload = await self.ctl.browsers.request(self.key)
                quality = "fallback"
                src = "browser"
            except (TimeoutError, OSError, RuntimeError):
                payload = None
        if self.stopped:
            return
        # A provider may have been in flight when recording was enabled.
        item = {
            "timeMs": started,
            "plannedMs": started - round(delay_ms),
            "lateMs": delay_ms,
            "device": self.key,
            "name": self.cfg["name"],
            "source": src,
            "quality": quality,
            "durationMs": round((time.monotonic() - t) * 1000, 2),
            "kind": ("sample", "inventory", "process")[task],
        }
        if task == 0:
            if reason:
                self._reset_rates()
            if quality in ("ok", "fallback"):
                self.last_success = started
                if quality == "ok" and self.last_status not in ("", "ok"):
                    self.recovered = started
            else:
                self.failures += 1
            item.update(
                lastSuccessMs=self.last_success,
                recoveredAtMs=self.recovered,
                missedSamples=self.missed,
                failedSamples=self.failures,
                gapBefore=self.gap or bool(self.source and self.source != src),
            )
            if (
                self.mode == "ios"
                and src == "ios"
                and payload
                and self.provider
            ):
                item["sampleAgeMs"] = max(
                    0, round((time.monotonic() - self.provider.last) * 1000)
                )
            self.gap = False
            m = rules.clean(
                dict(payload or {}) | (self.slow if payload else {})
            )
            for key in rules.TOP:
                value = m.get(key)
                if key in m and type(value) not in (int, float):
                    m[key] = None
            if src == "prometheus" and all(
                type(m.get(k)) in (int, float) for k in ("cpuIdle", "cpuWork")
            ):
                idle = m["cpuIdle"]
                total = idle + m["cpuWork"]
                if (
                    self.counter
                    and total > self.counter[0]
                    and 0 <= idle - self.counter[1] <= total - self.counter[0]
                ):
                    m.setdefault(
                        "cpuPct",
                        round(
                            100
                            * (
                                1
                                - (idle - self.counter[1])
                                / (total - self.counter[0])
                            ),
                            2,
                        ),
                    )
                self.counter = (total, idle)
            else:
                self.counter = None
            self.rates.calculate(m, src, t)
            item.update(
                metrics=m,
                intervalMs=self.cfg["intervalMs"],
                missing={
                    k: (
                        reason
                        if not payload
                        else ("limited" if src == "browser" else "unavailable")
                    )
                    for k in rules.TOP
                    if m.get(k) is None
                },
            )
            if src == "browser" and payload:
                hints = {
                    k: v
                    for k, v in m.items()
                    if k
                    in (
                        "platform",
                        "browser",
                        "cores",
                        "ramHintGiB",
                        "screenWidth",
                        "screenHeight",
                        "scale",
                    )
                }
                if hints and hints != getattr(self, "browser_info", None):
                    self.browser_info = hints
                    before = self.board.inventory.get(self.key, {}).get(
                        "hardware", {}
                    )
                    if self.ctl.capture_since is not None:
                        before = {}
                    await self.ctl.save(
                        item
                        | {
                            "kind": "inventory",
                            "hardware": before | {"browser": hints},
                        },
                        t,
                    )
            if reason:
                item["primaryError"] = reason
            if (src, quality) != (self.source, self.last_status):
                if self.last_status and quality == "ok":
                    self.refresh.set()
                await self.ctl.save(
                    item | {"kind": "event", "event": "source"}, t
                )
                self.source, self.last_status = src, quality
        elif task == 1:
            item["hardware"] = payload or {}
            if getattr(self, "browser_info", None):
                item["hardware"]["browser"] = self.browser_info
            old = self.board.inventory.get(self.key, {})
            if (
                old.get("hardware") == item["hardware"]
                and old.get("quality") == quality
                and not self.ctl.board.archive.session
            ):
                if self.mode == "local":
                    self.ctl.inventory_checked.set()
                return
        else:
            if reason:
                self.local.proc.clear()
            item["rows"] = payload or []
        await self.ctl.save(rules.clean(item), t)
        if self.mode == "local":
            if (
                task == 0
                and quality in ("ok", "fallback")
                and any(v is not None for v in item.get("metrics", {}).values())
            ):
                self.ctl.startup.mark("core")
            elif task == 1:
                self.ctl.inventory_checked.set()


class Control:
    """Serializes mutable requests, not independent acquisition or exports."""

    def __init__(self, board, *, launched=None):
        self.board = board
        self.life = lifecycle.Lifetime()
        legacy = board.config["storeUntilMs"]
        self.schedule = schedule.Schedule(
            budget=board.budget,
            life=self.life,
            launched=launched,
            legacy_until=legacy,
        )
        if legacy:
            # A stored wall deadline never authorizes recording after restart.
            board.config.update(storeUntilMs=0, storeDataEnabled=False)
            if not self.schedule.blocked:
                try:
                    board.update(
                        dict(
                            op="storagePreference",
                            revision=board.config["revision"],
                            enabled=False,
                            until=0,
                        )
                    )
                except (OSError, ValueError):
                    board.archive.error = "旧倒计时已停，请检查配置存储"
        self.worker = ThreadPoolExecutor(1, thread_name_prefix="recorder")
        self.report = {}
        self.notify = lambda: None
        self.faults = {}
        self.web_error = ""
        self.urls = []
        self.fingerprint = ""
        self.web_port = 443  # OEM login hint only.
        self.access = web_access.Access("monitor-go")
        self.pending = 0
        self.testing = asyncio.Lock()
        self.startup = startup.Session()
        self.startup.runner = self._inspect_startup
        self.inventory_checked = asyncio.Event()
        self.reloaded = asyncio.Event()
        self.changes = asyncio.Lock()
        self.browsers = mobile.Browsers()
        self.agents = {}
        self.running = False
        self.missed = 0
        self.timed = None
        self.wake_timer = asyncio.Event()
        self.has_sample = False
        self.capture_since = None
        self.timer = None
        self.pairing = {}
        self.pins = {}
        self.pair_state = {}

    def diagnostic(self, task, fault):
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
        async with self.testing:
            self.report = await asyncio.to_thread(probe.inspect)
            self.startup.web_ok = self.report.get(
                "webReady", not self.report["problem"]
            )
            self.diagnostic("setup", self.report["problem"])
            self.reloaded.set()
            return self.report

    async def write(self, fn, *args):
        return await asyncio.get_running_loop().run_in_executor(
            self.worker, fn, *args
        )

    async def save(self, item, started=None):
        self.board.accept(item)
        if (
            self.capture_since is not None
            and (started is None or started >= self.capture_since)
            and self.board.archive.session
            and not self._expired()
        ):
            await self.write(self._append, self.board.archive.session, item)
            if self.board.archive.error:
                self.wake_timer.set()
        if item["kind"] == "event":
            self.notify()

    def _append(self, session, item):
        archive = self.board.archive
        if archive.session != session or self._expired():
            return
        self._record(archive.add, item)
        if (
            archive.session
            and item["kind"] == "sample"
            and item.get("quality", "ok") in ("ok", "fallback")
            and any(
                value is not None for value in item.get("metrics", {}).values()
            )
        ):
            self.has_sample = True

    def _record(self, fn, *args):
        try:
            fn(*args)
        except Exception:  # noqa: BLE001 - isolate provider faults and redact output
            self.board.archive.stop("写入失败，请检查配额与存储")
            self.board.budget.event("error")

    def public_devices(self):
        return {
            k: {
                n: d[n]
                for n in (
                    "name",
                    "platform",
                    "mode",
                    "intervalMs",
                    "processSeconds",
                    "processes",
                    "host",
                    "port",
                )
                if n in d
            }
            for k, d in self.board.config["devices"].items()
        }

    async def recording(self, duration=0, *, timer=None):
        """Opens a new archive only after the timer is durably reserved."""
        rules.require(duration == 0, "倒计时须由录制入口受理")
        rules.require(self.running, "请先启动监控")

        def begin():
            a = self.board.archive
            a.start()
            try:
                a.add(
                    {
                        "timeMs": records.now(),
                        "kind": "event",
                        "name": "Monitor",
                        "device": "",
                        "source": "local",
                        "event": "start",
                        "devices": self.public_devices(),
                        "physical": self.board.config["physical"],
                    }
                )
                a.flush()
            except BaseException:
                a.stop("无法开始记录")
                raise

        since = time.monotonic()
        self.has_sample = False
        if timer and timer.expired():
            raise ValueError("expired")
        await self.write(begin)
        if timer:
            try:
                await self.schedule.recording(timer)
            except BaseException:
                await self.write(self._record, self.board.archive.stop)
                raise
        self.capture_since = since
        self.timed = timer
        self.wake_timer.set()
        self.board.budget.event("record")
        for agent in self.agents.values():
            agent.slow = {}
            agent.browser_info = None
            agent.refresh.set()
            agent.wakeup.set()

    @property
    def keep_running(self):
        """Holds only the accepted recording, never future windows."""
        return self.board.background or self.schedule.holding

    def _expired(self):
        return self.timed is not None and self.timed.expired()

    async def _preference(self, enabled):
        await self.write(
            self.board.update,
            {
                "op": "storagePreference",
                "revision": self.board.config["revision"],
                "enabled": enabled,
                "until": 0,
            },
        )

    async def _finish(
        self, state="cancelled", *, disable=True, quit_cancel=False
    ):
        self.capture_since = None
        timer = self.timed
        try:
            if disable and self.board.config["storeDataEnabled"]:
                await self._preference(False)
        finally:
            await self.write(self._record, self.board.archive.stop)
            if timer:
                if quit_cancel:
                    if self.board.archive.error:
                        state, reason = "failed", "storage"
                        self.life.mark_quit("failed", self.board.archive.error)
                    else:
                        state, reason = "cancelled", "quit"
                else:
                    reason = "stopped" if state == "interrupted" else ""
                    if state != "interrupted" and self.board.archive.error:
                        state, reason = "failed", "storage"
                    elif state == "completed" and not self.has_sample:
                        state, reason = "failed", "empty"
                await self.schedule.finish(timer, state, reason)
            elif quit_cancel and self.board.archive.error:
                self.life.mark_quit("failed", self.board.archive.error)
            self.timed = None
            self.life.changed.set()
            self.wake_timer.set()
            self.notify()
        self.board.budget.event("error" if state == "failed" else "saved")

    async def expire(self):
        """The queued deadline cannot close a replacement recording."""
        timer = self.timed
        if timer and (timer.expired() or not self.board.archive.session):
            async with self.changes:
                if timer is self.timed and (
                    timer.expired() or not self.board.archive.session
                ):
                    await self._finish("completed")

    async def _timer(self):
        while self.running:
            self.wake_timer.clear()
            await self.expire()
            if self.board.archive.session:
                await self.write(self._record, self.board.archive.tick)
                if self.timed and not self.board.archive.session:
                    continue
            delay = min(0.5, self.timed.delay()) if self.timed else 0.5
            try:
                await asyncio.wait_for(self.wake_timer.wait(), delay)
            except TimeoutError:
                pass

    async def _resume_storage(self):
        if self.board.config["storeDataEnabled"]:
            try:
                await self.recording()
            except (OSError, ValueError):
                self.board.archive.error = "存储异常，请检查配额与存储"
                self.board.budget.event("error")

    async def _begin_timed(self, timer):
        try:
            if self.life.closing or self.board.archive.session or self.timed:
                raise ValueError("busy")
            if not self.running:
                await self.start()
            await self.recording(timer=timer)
        except (OSError, ValueError, RuntimeError) as exc:
            await self.schedule.fail(timer, exc)
            raise
        self.life.changed.set()

    async def scheduled_start(self, end: float) -> None:
        """Only the calendar dispatcher may start a reserved occurrence."""
        async with self.changes:
            if (
                self.board.config["storeDataEnabled"]
                or self.board.archive.session
            ):
                raise ValueError("busy")
            await self._begin_timed(self.schedule.reserved(end))

    async def start(self):
        """Starts sampling; only the independent storage preference starts history."""
        if self.running:
            return
        self.running = True
        self.missed = 0
        await self._resume_storage()
        for key in self.board.config["devices"]:
            self.agents[key] = Agent(self, key)
            self.agents[key].start()
        self.timer = asyncio.create_task(self._timer())
        self.life.changed.set()

    async def stop(self, *, interrupted=False, quit_cancel=False):
        self.running = False
        self.capture_since = None
        if self.timer:
            self.timer.cancel()
            await asyncio.gather(self.timer, return_exceptions=True)
            self.timer = None
        await asyncio.gather(*(a.close() for a in self.agents.values()))
        self.agents.clear()
        await self._finish(
            "interrupted" if interrupted else "cancelled",
            disable=False,
            quit_cancel=quit_cancel,
        )
        self.life.changed.set()

    async def shutdown(self, *, quit_cancel=False):
        for t in self.pairing.values():
            t.cancel()
        await asyncio.gather(*self.pairing.values(), return_exceptions=True)
        await self.stop(interrupted=not quit_cancel, quit_cancel=quit_cancel)

    def ssh_identity_blocked(self) -> bool:
        """Whether the local OpenSSH client cannot resolve this service UID."""
        return (
            self.report.get("installed", {}).get("ssh", {}).get("problem")
            == "unresolvedIdentity"
        )

    def state(self, device):
        result = self.board.state()
        result.update(
            webAccess=self.access.state(),
            startup=self.startup.state(),
            sshIdentityBlocked=self.ssh_identity_blocked(),
            running=self.running,
            storeDataEnabled=self.board.config["storeDataEnabled"]
            or bool(self.timed),
            **self.schedule.state(),
            missed=self.missed,
            pairedBrowser=list(self.browsers.live),
            pairing=dict(self.pair_state),
            iosPins=dict(self.pins),
            **self.life.state(self.keep_running),
        )
        if device:
            result.update(
                setup=self.report,
                urls=self.urls,
                port=self.web_port,
                fingerprint=self.fingerprint,
                webError=self.web_error,
            )
        return result

    async def _replace(self, key, reset):
        if key in self.agents:
            await self.agents.pop(key).close()
        if reset:
            self.browsers.revoke(key)
            self.board.forget(key)
        if self.running and key in self.board.config["devices"]:
            self.agents[key] = Agent(self, key)
            self.agents[key].start()

    async def _pair(self, cmd):
        key = cmd["id"]
        cfg = self.board.config["devices"][key]
        self.pair_state[key] = "waiting"
        try:
            if cmd["op"] == "adbPair":
                client = mobile.Android(key, cfg, self.board.secret(key))
                try:
                    paired = {
                        "adbKey": await asyncio.to_thread(
                            client.pair, cmd["pairPort"], cmd["code"]
                        )
                    }
                finally:
                    await asyncio.to_thread(client.close)
            else:
                from . import network

                rules.require(
                    cmd["local"] in await asyncio.to_thread(network.addresses)
                )
                paired = {}
                async with contextlib.aclosing(
                    mobile.native(
                        {
                            "action": "pair",
                            "host": cfg["host"],
                            "local": cmd["local"],
                        }
                    )
                ) as messages:
                    async for value in messages:
                        if "pin" in value:
                            self.pins[key] = value["pin"]
                        if "pair" in value:
                            paired = {"iosPair": value}
            async with self.changes:
                await self.write(self.board.update, cmd, paired)
            self.pair_state[key] = "paired"
        except Exception:  # noqa: BLE001 - isolate provider faults and redact output
            self.pair_state[key] = "failed"
        finally:
            self.pins.pop(key, None)
            if self.running and key not in self.agents:
                await self._replace(key, False)
            self.notify()

    async def call(self, cmd, device=False):
        rules.require(isinstance(cmd, dict) and not self.life.closing)
        op = cmd.get("op")
        if op == "quit":
            rules.require(cmd.get("confirm") is True, "请先确认完全退出")
            ok, reason = self.life.begin_quit(cmd.get("serviceInstance"))
            if not ok:
                if reason == "instance_mismatch":
                    raise store.Conflict("服务实例已变化，请刷新后再试")
                if reason == "setup_active":
                    raise store.Conflict("依赖安装任务进行中，暂不可退出")
                raise store.Conflict("服务正在退出")
            self.life.mark_quit("draining")
            return {
                "accepted": True,
                "quitPhase": self.life.quit_phase,
                "serviceInstance": self.life.instance_id,
            }
        if op == "webport":
            self.pending += 1
            try:
                return await self.access.edit(cmd, self.notify)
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
        key = cmd.get("id", "local")
        if op == "schedule" and cmd.get("history") is True:
            return self.schedule.state(True)
        if op == "state":
            status = self.state(device)
            if device and cmd.get("timerHistory") is True:
                status.update(self.schedule.state(True))
            return status
        if op == "detail":
            view = cmd.get("view")
            if view not in ("overview", "hardware", "process", "series"):
                view = None
            return self.board.detail(
                key, 48 if device else 600, "panel" if device else view
            )
        if op == "storage":
            return await asyncio.to_thread(self.board.budget.refresh)
        if op == "history":
            return {
                "sessions": await asyncio.to_thread(self.board.archive.catalog)
            }
        if op == "playback":
            rules.require(
                self.board.archive.convert.acquire(False), "正在读取其他记录"
            )
            try:
                return await asyncio.to_thread(self.playback, cmd)
            finally:
                self.board.archive.convert.release()
        if op == "public":
            return {"public": self.board.secret(key).get("public", "")}
        rules.require(self.pending < 16, "正在处理其他请求")
        self.pending += 1
        try:
            async with self.changes:
                return await self._action(cmd, op, key)
        finally:
            self.pending -= 1
            self.life.changed.set()
            self.notify()

    async def _action(self, cmd, op, key):
        devices = self.board.config["devices"]
        archive = self.board.archive
        if op in ("device", "removeDevice", "settings"):
            rules.require(
                not any(not t.done() for t in self.pairing.values()),
                "配对进行中",
            )
            old = devices.get(key)
            saved = await self.write(self.board.update, cmd)
            if op != "settings":
                key = saved["id"]
                new = self.board.config["devices"].get(key, {})
                reset = not old or any(
                    old.get(k) != new.get(k)
                    for k in (
                        "host",
                        "platform",
                        "port",
                        "user",
                        "mode",
                        "hostKey",
                    )
                )
                await self._replace(key, reset)
            if archive.session:
                await self.save(
                    {
                        "kind": "event",
                        "device": "",
                        "source": "local",
                        "name": "Monitor",
                        "timeMs": records.now(),
                        "event": op,
                        "devices": self.public_devices(),
                        "physical": self.board.config["physical"],
                    }
                )
            return saved
        if op == "schedule":
            return await self.schedule.edit(cmd)
        if op == "start":
            await self.start()
        elif op == "stop":
            await self.stop()
        elif op in ("record", "finish"):
            if cmd.get("revision") != self.board.config["revision"]:
                raise store.Conflict("配置已更新，请刷新")
            if op == "finish":
                await self._finish()
            else:
                rules.require(not archive.session, "正在存储")
                duration = rules.integer(cmd.get("duration", 0), 0, 31536000)
                rules.require(not self.schedule.holding, "定时任务正在启动")
                if duration:
                    timer = await self.schedule.countdown(duration)
                    try:
                        await self._preference(False)
                        await self._begin_timed(timer)
                    except (ValueError, OSError, RuntimeError) as exc:
                        await self.schedule.fail(timer, exc)
                        raise
                    return self.state(False)
                await self._preference(True)
                if self.running:
                    await self._resume_storage()
                else:
                    await self.start()
        elif op == "clearLogs":
            rules.require(cmd.get("confirm") is True)
            return await asyncio.to_thread(self.board.budget.clear)
        elif op == "delete":
            rules.require(cmd.get("confirm") is True)
            await asyncio.to_thread(archive.delete, cmd["session"])
            self.board.budget.event("deleted")
        elif op == "refresh":
            rules.require(key in self.agents, "请先启动监控")
            self.agents[key].refresh.set()
        elif op in ("invite", "revoke"):
            rules.require(key in devices and key != "local")
            if op == "invite":
                return {"code": self.browsers.invite(key)}
            self.browsers.revoke(key)
        elif op in ("iosPair", "adbPair"):
            rules.require(
                key in devices
                and devices[key]["platform"]
                == ("android" if op == "adbPair" else "ios")
            )
            rules.require(
                devices[key].get("host")
                and cmd["revision"] == self.board.config["revision"]
            )
            rules.require(
                key not in self.pairing or self.pairing[key].done(), "已在配对"
            )
            if key in self.agents:
                await self.agents.pop(key).close()
            self.pairing[key] = asyncio.create_task(self._pair(cmd))
        else:
            raise rules.Invalid("操作无效")
        return {"accepted": True}

    def playback(self, cmd):
        from collections import deque

        result = {}
        for item in self.board.archive.read(**selection(cmd)):
            key = item["device"]
            if not key:
                continue
            entry = result.setdefault(
                key, {"series": deque(maxlen=600), "breaks": deque(maxlen=600)}
            )
            kind = item["kind"]
            if kind == "sample":
                entry["series"].append(store.point(item))
                if item.get("gapBefore"):
                    entry["breaks"].append(item["timeMs"])
                entry["latest"] = item
            elif kind in ("inventory", "process"):
                entry[kind] = item
        for entry in result.values():
            entry["series"] = list(entry["series"])
            entry["breaks"] = list(entry["breaks"])
        return result


def selection(cmd):
    return {
        "sid": cmd["session"],
        "device": cmd.get("id", ""),
        "start": rules.integer(cmd.get("startMs", 0), 0, 2**53 - 1),
        "end": rules.integer(cmd.get("endMs", 2**53 - 1), 0, 2**53 - 1),
    }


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
        except Exception:  # noqa: BLE001 - sanitize failures at the process boundary
            reply = {"error": "操作失败"}
        writer.write(json.dumps(reply).encode() + b"\n")
        await asyncio.wait_for(writer.drain(), 3)
    finally:
        writer.close()


async def _network(control: Control) -> None:
    await selftest.serve_web(control, __package__)


async def serve() -> None:
    """Checks mounts and closes all listeners and writers on shutdown."""
    launched = time.time()
    logging.disable(logging.CRITICAL)
    os.umask(0o077)
    root = Path(__file__).resolve().parents[1]
    identity = root.stat().st_ino
    data = home.Layout("monitor-go").service_path()
    history = home.Layout("monitor-go", history=True).service_path()

    def overhead():
        return info.dispatch(info.HELPER, {"op": "storage"})["bytes"]

    board = store.Board(data, history, overhead)
    if (
        (board.data / schedule.FILE).exists()
        or board.config["storeUntilMs"]
        or board.config["storeDataEnabled"]
    ):
        await schedule.wait_for_accounting(board.budget)
    control = Control(board, launched=launched)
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
    await control.start()
    web_task = asyncio.create_task(_network(control))
    appointments = asyncio.create_task(
        control.schedule.run(control.scheduled_start, lambda: control.notify())
    )
    next_check = life.clock() + 5
    try:
        while not life.closing:
            life.changed.clear()
            idle = life.remaining(control.keep_running)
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
        appointments.cancel()
        await asyncio.gather(web_task, appointments, return_exceptions=True)
        await control.shutdown(quit_cancel=life.quit_requested)
        await asyncio.to_thread(control.worker.shutdown, wait=True)
        if life.quit_requested and life.quit_phase != "failed":
            life.mark_quit("completed")
        board.budget.event("stop")
        board.budget.flush()


if __name__ == "__main__":
    asyncio.run(serve())
