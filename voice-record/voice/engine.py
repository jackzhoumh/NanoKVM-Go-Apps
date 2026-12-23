"""Shared recorder with event-loop ownership of its state."""

from __future__ import annotations

import asyncio
import errno
import math
import secrets
import shutil
import time

from shared import lifecycle, quota, schedule, startup, web_access

from . import audio, library, media, probe, routing, sinks

_STOP_STATES = ("disabled", "initialize", "unauthorized")


class Recording:
    """A 20 ms monotonic source clock independent of both interfaces."""

    def __init__(self, plan: dict, links: dict) -> None:
        self.ident = secrets.token_hex(8)
        self.stop = asyncio.Event()
        self.stop_tick = None
        self.timer = None
        self.outcome = None
        self.plan = plan
        self.reserved = {slot: item["proof"] for slot, item in links.items()}
        self.tracks = {s["id"]: audio.Track() for s in plan["sources"]}
        self.speaker = self.tracks["speaker"]
        self.mics = tuple(
            (slot, track)
            for slot, track in self.tracks.items()
            if slot != "speaker"
        )
        self.failed = []
        self.epoch = None
        self.last_frame = time.monotonic()
        self.cursor = 0
        self.phase = "preparing"
        self.error = ""

    def position(self) -> int:
        """Returns current monotonic slot. Waiting time is not recorded."""
        if self.epoch is None:
            return 0
        return int((time.monotonic() - self.epoch) / audio.TICK)

    def receive(self, index: int, block: bytes) -> None:
        """Starts the clock on first audio and accepts decoded samples."""
        if self.stop.is_set() or self.expired():
            return
        self.last_frame = time.monotonic()
        if self.epoch is None:
            self.epoch = self.last_frame
        self.phase = "recording"
        self.speaker.feed(index, block, self.position(), self.cursor)

    def microphone(self, index: int, block: bytes, slot: str = "mic1") -> None:
        """Accepts optional microphone input only during this recording."""
        if (
            self.epoch is not None
            and not self.stop.is_set()
            and not self.expired()
        ):
            self.tracks[slot].feed(index, block, self.position(), self.cursor)

    def expired(self) -> bool:
        """Stops late input even if the event loop alarm has been delayed."""
        if self.timer and self.timer.expired():
            self.halt()
            return True
        return False

    def halt(self, reason: str = "", *, outcome: str = "") -> None:
        """Ends exactly this take without authorizing a new one."""
        self.error = self.error or reason
        if self.stop.is_set():
            return
        last = max(max(t.frames, default=-1) for t in self.tracks.values())
        self.outcome = outcome
        self.stop_tick = max(self.position(), last) + 1
        if self.timer and self.epoch is not None:
            end = self.timer.monotonic_end()
            # Frame k starts at epoch + k*TICK. Exclude the right endpoint.
            count = max(0, math.ceil((end - self.epoch) / audio.TICK - 1e-7))
            self.stop_tick = min(self.stop_tick, count)
        self.stop.set()
        self.phase = "saving"

    async def _receiver(self) -> None:
        delay = 1
        while not self.stop.is_set():
            try:
                ticket = await media.ask("open")
                if ticket["state"] in _STOP_STATES:
                    self.halt(ticket["state"])
                    break
                if ticket["state"] != "ready":
                    raise ConnectionError()
                self.speaker.reset()
                await media.subscribe(ticket, self.receive)
            except Exception:  # noqa: BLE001 - isolate transport failures
                # Transport errors can contain the bearer URL. Never log them.
                if (
                    self.epoch is not None
                    and not self.stop.is_set()
                    and not self.expired()
                ):
                    self.phase = "reconnecting"
                    self.speaker.reset()
            finally:
                await media.ask("close")
            if time.monotonic() - self.last_frame < 6:
                delay = 1
            await asyncio.sleep(delay)
            delay = min(8, delay * 2)

    async def run(self, store: library.Library, options: dict) -> None:
        """Captures until stopped, sealing as much as the filesystem permits."""
        if not await asyncio.to_thread(probe.ready, self.plan):
            self.halt("overload")
            return
        if self.stop.is_set():
            return
        receive = None
        workers = {}
        take = None
        try:
            if options["secondary"]:
                workers = await asyncio.to_thread(
                    sinks.warm_workers,
                    store.directory / self.ident,
                    self.plan["outputs"],
                )
                if self.stop.is_set():
                    return
            self.last_frame = time.monotonic()
            self.phase = "starting"
            receive = asyncio.create_task(self._receiver())
            while True:
                self.expired()
                if (
                    not self.stop.is_set()
                    and time.monotonic() - self.last_frame > 30
                ):
                    self.halt("sourceLost")
                if self.epoch is not None:
                    if take is None:
                        take = await asyncio.to_thread(
                            library.Take,
                            store,
                            self.ident,
                            options,
                            self.plan,
                            workers,
                        )
                    now = self.position()
                    end = self.stop_tick if self.stop.is_set() else now - 7
                    if end - self.cursor > audio.BUFFER_FRAMES:
                        self.halt("overload")
                        break
                    batch = []
                    while self.cursor < end:
                        batch.append(
                            (
                                self.speaker.take(self.cursor),
                                {s: t.take(self.cursor) for s, t in self.mics},
                            )
                        )
                        self.cursor += 1
                    if batch:
                        await asyncio.to_thread(take.extend, batch)
                        self.failed = [e["format"] for e in take.meta["errors"]]
                if self.stop.is_set():
                    if self.epoch is not None and self.cursor < self.stop_tick:
                        continue
                    break
                delay = audio.TICK
                if self.epoch is not None:
                    # Wake at the second eligible tick. Never accumulate
                    # encoding time in the playout clock.
                    due = self.epoch + (self.cursor + 9) * audio.TICK
                    delay = max(0, due - time.monotonic())
                try:
                    async with asyncio.timeout(delay):
                        await self.stop.wait()
                except TimeoutError:
                    pass
        except OSError as exc:
            self.halt(
                {errno.ENOSPC: "space", errno.EDQUOT: "quota"}.get(
                    exc.errno, "write"
                )
            )
        except Exception:  # noqa: BLE001 - seal a failed encoding session
            self.halt("encode")
        finally:
            self.phase = "saving"
            if receive:
                receive.cancel()
            try:
                if take is not None:
                    state = "interrupted" if self.error else "saved"
                    await asyncio.to_thread(take.finish, state)
                    if take.meta["errors"] and not self.error:
                        self.error = (
                            "partial" if take.meta["files"] else "encode"
                        )
            except Exception:  # noqa: BLE001 - still close every worker
                self.error = "write"
            for worker in workers.values():
                await asyncio.to_thread(worker.close)
            if receive:
                await asyncio.gather(receive, return_exceptions=True)


class Engine:
    """Serializes settings and recording operations for the two clients."""

    def __init__(
        self,
        store: library.Library,
        profiles: dict | None = None,
        *,
        launched=None,
    ) -> None:
        self.store = store
        self.startup_ms = {}
        self.startup = startup.Session()
        self.probing = set()
        self.layout_limits = {}
        self.media_fault = False
        self.setup_error = {}
        self.budget = store.budget
        self.budget.event("start")
        self.options = store.options()
        self.life = lifecycle.Lifetime()
        self.access = web_access.Access("voice-record")
        self.schedule = schedule.Schedule(
            budget=self.budget, life=self.life, launched=launched
        )
        self.timer = None
        if profiles is None:
            profiles = probe.profiles()
        self.by_rate = {audio.RATE: profiles}
        self._routing_key = None
        self._routing_plan = None
        self.format_rates = {
            fmt: list(routing.rates({"format": fmt})) for fmt in profiles
        }
        self.rate_job = None
        self.lock = asyncio.Lock()
        self.live = None
        self.job = None
        self.state = "checking"
        self.error = ""
        self.urls = []
        self.web_error = ""
        self.fingerprint = ""
        self.links = {}
        self.free = 0
        self.refresh = asyncio.Event()
        self.changes = set()
        self.revision = 0
        self.closing = False

    def notify(self) -> None:
        """Wakes subscribed screens when state changes between meter updates."""
        self._published = None
        for changed in self.changes:
            changed.set()

    async def _refresh_space(self):
        disk = await asyncio.to_thread(shutil.disk_usage, self.store.directory)
        self.free = disk.free

    async def monitor(self) -> None:
        """Combines OEM state events with bounded polling and recovery."""
        self._schedule_probe()
        due = 0
        flush = 0
        delay = 1
        fault = None
        while True:
            if time.monotonic() >= flush:
                await asyncio.to_thread(self.budget.flush)
                flush = time.monotonic() + 5
            changed = (await media.ask("events")).get("changed")
            if changed or self.refresh.is_set() or time.monotonic() >= due:
                op = "probe" if self.refresh.is_set() else "state"
                self.refresh.clear()
                result = await media.ask(op)
                if self.state != result["state"]:
                    self.state = result["state"]
                    if self.state == "ready" and fault:
                        self.budget.event("recovered")
                        fault = None
                    elif self.state != fault and self.state in (
                        "offline",
                        "unauthorized",
                        "unsupported",
                    ):
                        self.budget.event("offline")
                        fault = self.state
                    self.notify()
                if self.live and self.state in _STOP_STATES:
                    self.live.halt(self.state)
                if self.state in ("offline", "unauthorized"):
                    due = time.monotonic() + delay
                    delay = min(30, delay * 2)
                else:
                    due = time.monotonic() + 3
                    delay = 1
                await self._refresh_space()
                self.mark_core_ready()
            await asyncio.sleep(0.5)

    def mark_core_ready(self) -> None:
        """Never count an unavailable microphone transport or blocked store."""
        if (
            self.startup.runner
            and "core" not in self.startup.marks
            and self.state == "ready"
            and not self.media_fault
            and not self._pending()
        ):
            plan = self._plan()
            if (
                not plan["unavailable"]
                and self._capacity(plan)["writableBytes"]
            ):
                self.startup.mark("core")

    def _pending(self) -> tuple[str, int] | None:
        rate = self.options["sampleRateHz"] or audio.RATE
        caps = self.by_rate.get(rate, {})
        for fmt in (self.options["format"], self.options["secondary"]):
            if fmt and (
                (fmt, rate) in self.probing
                or fmt in self.format_rates
                and fmt not in caps
            ):
                return fmt, rate
        return None

    def _schedule_probe(self) -> None:
        if self._pending() and (not self.rate_job or self.rate_job.done()):
            self.rate_job = asyncio.create_task(self._check_rates())

    async def _check_rates(self) -> None:
        # Probe at most one format at once, even during rapid UI changes.
        while not self.closing and (pending := self._pending()):
            fmt, rate = pending
            if pending in self.probing:
                return
            caps = await asyncio.to_thread(probe.profile, fmt, rate)
            self.layout_limits.pop((fmt, rate), None)
            self.by_rate.setdefault(rate, {})[fmt] = caps
            key = f"{fmt}-{rate}"
            if self.startup.items.get(key) == "deferred":
                self.startup.items[key] = "verified" if caps else "failed"
                self.startup.reasons[key] = "demand"
            if not caps:
                choices = [hz for hz in self.format_rates[fmt] if hz != rate]
                self.format_rates = self.format_rates | {fmt: choices}
            self.notify()

    def _plan(self) -> dict:
        # Settings and tested profiles are replaced, never edited in place.
        # Widths may change independently when a browser microphone rejoins.
        opts = self.options
        widths = {k: v["actual"] for k, v in self.links.items()}
        caps = self.by_rate.get(opts["sampleRateHz"] or audio.RATE, {})
        key = (
            opts,
            widths,
            caps.get(opts["format"]),
            caps.get(opts["secondary"]),
        )
        if key != self._routing_key:
            self._routing_plan = routing.plan(opts, widths, caps)
            self._routing_key = key
        return self._routing_plan

    def claim(self, owner, proof: str, slot: str, info: dict) -> None:
        """Binds one authorized browser to a configured logical mic slot."""
        if self.lock.locked():
            raise ValueError("settings update")
        if slot not in [m["id"] for m in self.options["mics"]] or not proof:
            raise ValueError("slot")
        if slot in self.links and self.links[slot]["owner"] is not owner:
            raise ValueError("occupied")
        facts = {k: info.get(k, 0) for k in ("actual", "track", "maximum")}
        if any(
            type(n) is not int or n < 0 or n > 256 for n in facts.values()
        ) or facts["actual"] not in (1, 2):
            raise ValueError("channels")
        if 1 in (facts["track"], facts["maximum"]):
            facts["actual"] = 1
        if self.live:
            if self.live.reserved.setdefault(slot, proof) != proof:
                raise ValueError("reserved")
            self.live.tracks[slot].reset()
        self.links[slot] = facts | {"owner": owner, "proof": proof}
        self.notify()

    def release(self, owner, slot: str | None = None) -> None:
        """Releases live inputs while retaining claims until the take ends."""
        for key in list(self.links):
            if self.links[key]["owner"] is owner and slot in (key, None):
                del self.links[key]
                if self.live:
                    # Keep already accepted PCM for playout, hide stale levels.
                    self.live.tracks[key].reset()
        self.notify()

    def _capacity(self, plan):
        usage = self.budget.snapshot()
        if usage["unknown"]:
            return usage | {"productLow": False, "writableBytes": 0}
        index = self.budget.index_bytes if self.live else 0
        need = library.required_space(plan, index)
        left = (
            usage["productLimit"]
            - usage["productBytes"]
            - (need - library.RESERVE)
        )
        usage["productLow"] = left <= 0
        usage["writableBytes"] = max(0, min(self.free - need, left))
        return usage

    def broadcast(self) -> dict:
        """Share one event-loop snapshot, keeping viewer fields private."""
        if self._published is None:
            self._published = self.status()
            asyncio.get_running_loop().call_soon(
                setattr, self, "_published", None
            )
        data = self._published
        return data | {
            "inputs": {k: v.copy() for k, v in data["inputs"].items()}
        }

    def status(self, *, storage: dict | None = None) -> dict:
        """Returns public state, reusing capacity only in the start reply."""
        live = self.live
        plan = live.plan if live else self._plan()
        position = live.position() if live else 0
        inputs = {}
        for source in plan["sources"]:
            slot = source["id"]
            item = self.links.get(slot, {})
            track = live.tracks[slot] if live else None
            online = bool(
                track and track.last >= 0 and position - track.last < 15
            )
            actual = (
                track.width if online and track.width else item.get("actual", 0)
            )
            inputs[slot] = {
                "armed": bool(item),
                "online": online,
                "actual": actual,
                "track": item.get("track", 0),
                "maximum": item.get("maximum", 0),
                "reserved": bool(live and slot in live.reserved),
                "conversion": audio.adaptation(source, actual),
                "levels": track.levels if online else [],
            }
        storage = storage or self._capacity(plan)
        free = storage["writableBytes"]
        return {
            "mcp": self.state,
            "startup": self.startup.state(),
            "id": live.ident if live else "",
            "phase": live.phase if live else "idle",
            "ticks": live.cursor if live else 0,
            "plan": plan,
            "inputs": inputs,
            "failedFormats": live.failed if live else [],
            "secondsLeft": (
                int(free * 3600 / plan["bytesPerHour"])
                if plan["bytesPerHour"]
                else 0
            ),
            "error": "" if self.error == "quota" and free else self.error,
            "settings": self.options,
            **self.store.run,
            **self.schedule.state(),
            **self.life.state(self.keep_running),
            "formats": list(self.format_rates),
            "formatRates": self.format_rates,
            "ratePending": bool(self._pending()),
            "spaceReady": free > 0,
            "storage": storage,
            "urls": self.urls,
            "webAccess": self.access.state(),
            "webError": self.web_error,
            "fingerprint": self.fingerprint,
            "revision": self.revision,
        }

    @property
    def keep_running(self) -> bool:
        """Allows a temporary recording to outlive both UIs through sealing."""
        return self.store.run["backgroundEnabled"] or self.schedule.holding

    def _alarm(self, live: Recording) -> None:
        if self.live is not live or live.stop.is_set() or live.expired():
            return
        self.timer = asyncio.get_running_loop().call_later(
            live.timer.delay(), self._alarm, live
        )

    async def _record(self, live: Recording) -> None:
        try:
            with quota.product_writer(self.store.directory):
                await live.run(self.store, self.options)
        except OSError:
            live.halt("write")
        finally:
            self.error = live.error
            self.budget.index_bytes = 0
            self.budget.event(
                "limit"
                if live.error == "quota"
                else "error"
                if live.error
                else "saved"
            )
            if self.timer:
                self.timer.cancel()
            self.timer = None
            if live.timer:
                state = live.outcome or "completed"
                reason = (
                    "stopped"
                    if state == "interrupted"
                    else ("quit" if state == "cancelled" and self.life.quit_requested else "")
                )
                if state != "interrupted":
                    if live.error or live.failed:
                        state, reason = "failed", "media"
                    elif not live.cursor and not live.outcome:
                        state, reason = "failed", "empty"
                await self.schedule.finish(live.timer, state, reason)
            self.live = None
            self.revision += 1
            self.notify()

    async def scheduled_start(self, end: float) -> None:
        """Uses exactly the normal recording preflight, with a fixed end."""
        await self.command({"op": "start"}, scheduled_end=end)

    async def command(self, req: dict, *, scheduled_end: float = 0) -> dict:
        """Runs an allowlisted operation or rejects a stale request."""
        op = req["op"]
        if op == "startupRecheck":
            self.startup.launch(force=True)
            return self.status()
        if op == "startup":
            return startup.expose(self.startup, op)
        if op in ("storage", "clearlogs"):
            if op == "clearlogs" and req.get("confirm") is not True:
                raise ValueError("confirm")
            result = await asyncio.to_thread(
                self.budget.clear if op == "clearlogs" else self.budget.refresh
            )
            self.notify()
            return result
        if op == "status":
            status = self.status()
            if req.get("timerHistory") is True:
                status.update(self.schedule.state(True))
            return status
        if op == "quit":
            if req.get("confirm") is not True:
                raise ValueError("confirm")
            ok, reason = self.life.begin_quit(req.get("serviceInstance"))
            if not ok:
                raise ValueError(reason)
            self.life.mark_quit("draining")
            self.notify()
            return {
                "accepted": True,
                "quitPhase": self.life.quit_phase,
                "serviceInstance": self.life.instance_id,
            }
        storage = None
        async with self.lock:
            if self.closing:
                raise ValueError("closing")
            if op == "webport":
                return await self.access.edit(req, self.notify)
            if op == "retry":
                self.state = "connecting"
                self.refresh.set()
            elif op == "stop":
                if not self.live or self.live.ident != req.get("id"):
                    raise ValueError("stale")
                self.live.halt(outcome="cancelled")
            elif op == "schedule":
                result = await self.schedule.edit(req)
                if not req.get("history"):
                    self.notify()
                return self.status() | result
            elif op == "runtime":
                field = req["field"]
                if (
                    field not in ("autoStartEnabled", "backgroundEnabled")
                    or type(req["enabled"]) is not bool
                    or type(req["runRevision"]) is not int
                    or self.store.run["runRevision"] != req["runRevision"]
                ):
                    raise ValueError("stale")
                run = self.store.run | {
                    field: req["enabled"],
                    "runRevision": req["runRevision"] + 1,
                }
                await asyncio.to_thread(self.store.settings, self.options, run)
                self.store.run = run
                self.life.changed.set()
            elif self.live:
                raise ValueError("busy")
            elif op == "settings":
                if req.get("previous", self.options) != self.options:
                    raise ValueError("stale")
                new = audio.settings(req["settings"])
                if any(
                    (new["sampleRateHz"] or audio.RATE)
                    not in self.format_rates.get(f, ())
                    for f in (new["format"], new["secondary"])
                    if f
                ):
                    raise ValueError("format")
                if set(self.links) - {m["id"] for m in new["mics"]}:
                    raise ValueError("occupied")
                for mic in new["mics"]:
                    if (
                        mic["channels"] == 2
                        and self.links.get(mic["id"], {}).get("actual", 0) != 2
                    ):
                        raise ValueError("mono")
                await asyncio.to_thread(self.store.settings, new)
                self.options = new
                rate = new["sampleRateHz"] or audio.RATE
                for fmt in (new["format"], new["secondary"]):
                    if fmt and routing.layout_limit(
                        new, fmt
                    ) > self.layout_limits.get((fmt, rate), 8):
                        self.by_rate[rate].pop(fmt, None)
                self._schedule_probe()
            elif op == "start":
                if self.media_fault or self._pending():
                    raise ValueError("format")
                seconds = req.get("duration", 0)
                if type(seconds) is not int or not 0 <= seconds <= 31536000:
                    raise ValueError("duration")
                if scheduled_end:
                    timer = self.schedule.reserved(scheduled_end)
                else:
                    if self.schedule.holding:
                        raise ValueError("busy")
                    timer = (
                        await self.schedule.countdown(seconds)
                        if seconds
                        else None
                    )
                try:
                    if self.state != "ready":
                        raise ValueError("mcp")
                    if self.budget.known:
                        await asyncio.to_thread(self.store.products.scan)
                    else:
                        await asyncio.to_thread(self.budget.refresh, force=True)
                    await self._refresh_space()
                    # A microphone may disconnect during the asynchronous scans.
                    if self.closing or self.state != "ready":
                        raise ValueError("mcp")
                    plan = self._plan()
                    if plan["unavailable"]:
                        raise ValueError("format")
                    storage = self._capacity(plan)
                    if storage["unknown"]:
                        raise ValueError("storage")
                    if not storage["writableBytes"]:
                        raise ValueError(
                            "quota" if storage["productLow"] else "space"
                        )
                    if timer:
                        await self.schedule.recording(timer)
                    if self.closing:
                        raise ValueError("stopped")
                    self.budget.event("record")
                    self.error = ""
                    self.live = Recording(plan, self.links)
                    self.live.timer = timer
                    if timer:
                        self._alarm(self.live)
                    self.job = asyncio.create_task(self._record(self.live))
                except (ValueError, OSError, RuntimeError) as error:
                    if timer:
                        await self.schedule.fail(timer, error)
                    raise
            else:
                raise ValueError("unknown")
            self.notify()
            return self.status(storage=storage)

    async def shutdown(self) -> None:
        """Stops capture and waits for the final media trailer."""
        self.closing = True
        if self.live:
            self.live.halt(
                outcome=(
                    "cancelled" if self.life.quit_requested else "interrupted"
                )
            )
        if self.job:
            await self.job
        if self.rate_job:
            await self.rate_job
        if self.life.quit_requested:
            if self.error:
                self.life.mark_quit("failed", self.error)
            else:
                self.life.mark_quit("completed")
        self.budget.event("stop")
        await asyncio.to_thread(self.budget.flush)
