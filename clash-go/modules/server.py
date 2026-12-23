"""Same-origin management, isolated local authority and serialized jobs."""

import asyncio
import errno
import hashlib
import hmac
import ipaddress
import logging
import os
import re
import secrets
import signal
import socket
import ssl
import struct
import subprocess
import time
from concurrent import futures
from pathlib import Path

import tornado.httpserver
import tornado.web
import tornado.websocket
from cryptography import x509
from cryptography.hazmat.primitives import hashes

from shared import home, lifecycle, quota, selftest, startup

from . import (
    core,
    dashboard,
    engine,
    external,
    media,
    network,
    packages,
    release,
    store,
)
from .codec import MIB, Rejected, decode, encode, require

WEB = core.ROOT / "assets/web"
FILES = {
    "": ("index.html", "text/html"),
    "app.js": ("app.js", "text/javascript"),
    "style.css": ("style.css", "text/css"),
    "web-port.js": ("web-port.js", "text/javascript"),
    "web-port.css": ("web-port.css", "text/css"),
    "storage.js": ("storage.js", "text/javascript"),
    "storage.css": ("storage.css", "text/css"),
    "settings-ui.js": ("settings-ui.js", "text/javascript"),
    "settings-ui.css": ("settings-ui.css", "text/css"),
    "dashboard.js": ("dashboard.js", "text/javascript"),
}
for leaf in (
    "monitor.js",
    "external.js",
    "components.js",
    "vendor/uplot.js",
    "vendor/table.js",
    "vendor/diff.js",
    "vendor/sortable.js",
    "vendor/uplot.css",
):
    FILES[leaf] = (
        leaf,
        "text/css" if leaf.endswith(".css") else "text/javascript",
    )
SESSION = "__Host-clash"


class Access:
    """One-time pairing, same-origin sessions and CSRF secrets in RAM."""

    def __init__(self):
        self.pending = None
        self.sessions = {}

    def issue(self) -> str:
        """Returns an eight-digit code exclusively to the touchscreen."""
        code = f"{secrets.randbelow(10**8):08d}"
        self.pending = [code, time.monotonic() + 120, 5]
        return code

    def pair(self, value: str) -> tuple:
        """Consumes an attempt and returns session ID and request proof."""
        now = time.monotonic()
        item = self.pending
        if not item or now >= item[1]:
            self.pending = None
            raise tornado.web.HTTPError(403)
        item[2] -= 1
        if (
            type(value) is not str
            or not value.isascii()
            or not hmac.compare_digest(item[0], value)
        ):
            if not item[2]:
                self.pending = None
            raise tornado.web.HTTPError(403)
        self.pending = None
        sid, proof = secrets.token_urlsafe(32), secrets.token_urlsafe(32)
        if len(self.sessions) >= 8:
            self.sessions.pop(next(iter(self.sessions)))
        self.sessions[sid] = [now, now, proof]
        return sid, proof

    def validate(
        self, sid: str, request_proof: str | None = None, touch: bool = True
    ) -> str:
        """Rejects expired, revoked or forged sessions."""
        now = time.monotonic()
        item = self.sessions.get(sid)
        if not item or now - item[0] >= 28800 or now - item[1] >= 900:
            self.sessions.pop(sid, None)
            raise tornado.web.HTTPError(403)
        if request_proof is not None and not hmac.compare_digest(
            item[2].encode(), request_proof.encode()
        ):
            raise tornado.web.HTTPError(403)
        if touch:
            item[1] = now
        return item[2]


class Manager:
    """One hardware-independent queue shared by the two authenticated UIs."""

    def __init__(self, app: engine.Engine, link: dict, fingerprint: str):
        self.app, self.link, self.fingerprint = app, link, fingerprint
        self.access = Access()
        self.life = lifecycle.Lifetime()
        self.startup = startup.Session()
        self.startup.runner = self._inspect_startup
        host = link["address"]
        self.origin = (
            "https://"
            + ("[" + host + "]" if ":" in host else host)
            + f":{app.web.default}"
        )
        self.pool = futures.ThreadPoolExecutor(max_workers=1)
        self.lock = asyncio.Lock()
        self.jobs = {}
        self.usage_jobs = set()
        self.requests = {}
        self.streams = set()
        self.uploading = False
        self.delay_task = None
        self.samples = dashboard.Samples()
        self.external = external.Controller(self)
        self.snapshot = self._snapshot()

    async def _inspect_startup(self, session):
        checks = selftest.Checks(session, self.app.budget, "modules", core.ROOT)
        await asyncio.to_thread(checks.load)
        groups = {}
        for name in packages.PROVIDERS:
            if name in packages.OPTIONAL and not session.forced:
                session.items[name] = "deferred"
                continue
            providers = ("yaml" if name == "yaml" else name,)
            sources = ("packages.py",)
            if name == "freetype":
                sources += (core.ROOT / "assets/fonts/base.otf",)
            if name in ("yaml", "jq"):
                sources += ("codec.py",)
            if name == "curl":
                sources += ("transfer.py",)
            groups[name] = sources, providers
        groups["core"] = (("release.py", core.CORE), ())
        await checks.batch(groups)
        await asyncio.to_thread(checks.commit)

    def _snapshot(self):
        return {
            **self.app.status(),
            **self.life.state(self.app.runtime["backgroundEnabled"]),
            "address": self.origin,
            "fingerprint": self.fingerprint,
        }

    async def call(self, func, *args, refresh=True):
        """Runs blocking work serially, leaving pairing and status responsive."""
        async with self.lock:
            try:
                return await asyncio.get_running_loop().run_in_executor(
                    self.pool, func, *args
                )
            finally:
                if refresh:
                    self.snapshot = self._snapshot()

    def _diagnostics(self):
        return {
            "directTraffic": self.samples.direct(self.app),
            "export": core.export_usage(),
            "backends": packages.optional(),
        }

    async def read(self, route: str, sid: str) -> dict:
        """Reads only whitelisted data, bound to the session."""
        if route == "startup":
            return startup.expose(self.startup, route)
        if route == "storage":
            return await self.call(self.app.budget.refresh, refresh=False)
        if route == "status":
            return self.snapshot | {
                "delayProbes": self.app.probes.state(),
                "storage": self.app.budget.snapshot(),
            }
        if route.startswith("jobs/"):
            job = self.jobs.get((sid, route[5:]))
            if not job:
                raise tornado.web.HTTPError(404)
            return job
        if route == "backups/status":
            return {
                "schedule": self.snapshot["backup"],
                "last": self.app.last_dav,
            }
        if route == "probes/catalog":
            return {"items": media.catalog()}
        if route == "probes/results":
            return {
                "results": self.app.monitor.results,
                "pending": len(self.app.monitor.pending),
                "delayProbes": self.app.probes.state(),
            }
        if route == "resources/catalog":
            return {
                "items": self.snapshot["resources"],
                "geo": self.snapshot["geo"],
            }
        if route == "updates/status":
            return await self.call(
                self.app.ops, "upgrade-status", refresh=False
            )
        if route == "external":
            return self.external.status(sid)
        if route == "monitor/logs":
            return {
                "logs": list(self.app.logs),
                "sequence": self.app.logs.sequence,
            }
        if route == "groups":
            return await self.call(self.app.groups, refresh=False)
        if route == "network/status":
            return {
                k: self.snapshot[k]
                for k in (
                    "desired",
                    "appliedScopes",
                    "remainingChanges",
                    "egressChecks",
                    "verifiedEntries",
                    "recoveryState",
                )
            }
        if route in ("interfaces", "network/interfaces"):
            return {"items": await self.call(network.interfaces, refresh=False)}
        if route == "diagnostics/direct":
            return await self.call(self.samples.direct, self.app, refresh=False)
        if route == "diagnostics":
            return await self.call(self._diagnostics, refresh=False)
        if route == "rules":
            return await self.call(
                dashboard.rule_page, self.app, {}, refresh=False
            )
        if route == "wifi":
            return await self.call(self.app.ops, "wifi", refresh=False)
        raise tornado.web.HTTPError(404)

    def submit(self, sid: str, route: str, args: dict, digest: str) -> str:
        """Coalesces exact repeats and limits both pending and finished jobs."""
        rid = args.get("requestId")
        if not isinstance(rid, str) or not re.fullmatch(
            "[A-Za-z0-9-]{12,64}", rid
        ):
            raise tornado.web.HTTPError(400)
        previous = self.requests.get((sid, rid))
        if previous:
            if previous[0] != digest:
                raise tornado.web.HTTPError(409)
            return previous[1]
        if args.get("baseRevision") != self.snapshot["activeRevision"]:
            raise tornado.web.HTTPError(409)
        if sum(j["stage"] == "running" for j in self.jobs.values()) >= 3:
            raise tornado.web.HTTPError(429)
        if route == "sources/usage":
            source = args.get("sourceId")
            if not isinstance(source, str):
                raise tornado.web.HTTPError(400)
            if source in self.usage_jobs or source == self.app.querying:
                raise tornado.web.HTTPError(429)
            self.usage_jobs.add(source)
        if len(self.jobs) >= 32:
            key = next(
                k for k, j in self.jobs.items() if j["stage"] != "running"
            )
            del self.jobs[key]
            self.requests = {
                k: v for k, v in self.requests.items() if v[1] != key[1]
            }
        job_id = secrets.token_hex(12)
        self.requests[sid, rid] = (digest, job_id)
        job = {"stage": "running"}
        self.jobs[sid, job_id] = job
        asyncio.create_task(self._run(sid, route, args, job))
        return job_id

    async def _run(self, sid, route, args, job):
        try:

            def run():
                self.access.validate(sid, touch=False)
                return self.app.action(route, args, sid)

            restoring = bool(
                self.app.plan
                and self.app.plan["summary"]["kind"] == "restore"
                and route
                == "plans/" + self.app.plan["summary"]["planId"] + "/apply"
            )
            result = await self.call(run)
            if restoring:
                self.external.invalidate("已恢复配置，请重新授权")
            job.update(stage="complete", result=result)
        except OSError as error:
            self.app.budget.event(
                "limit" if error.errno == errno.EDQUOT else "error"
            )
            job.update(
                stage="failed",
                error=(
                    "程序存储额度不足"
                    if error.errno == errno.EDQUOT
                    else "存储或系统操作失败"
                ),
            )
        except engine.Conflict:
            job.update(stage="conflict", error="修订冲突，请刷新")
        except Rejected as exc:
            job.update(stage="failed", error=str(exc))
        except Exception:  # noqa: BLE001 - never echo untrusted data
            job.update(
                stage="failed", error="操作未完成，请核对参数、设备和恢复状态"
            )
        finally:
            if route == "sources/usage":
                self.usage_jobs.discard(args["sourceId"])
        job["finished"] = time.monotonic()

    async def screen(self, reader, writer):
        """Handles only a root launcher peer on a private Unix socket."""
        try:
            peer = writer.get_extra_info("socket")
            _, uid, _ = struct.unpack(
                "3i", peer.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, 12)
            )
            require(uid == 0)
            msg = decode(await asyncio.wait_for(reader.readline(), 3), 32768)
            if msg.get("op") == "hold" and msg.get("kind") == "panel":
                self.startup.earlier(msg.get("coldStart"))
                await lifecycle.register(self.life, reader, writer, "panel")
                writer.close()
                return
            verb = msg.pop("action")
            if verb in ("startup", "startupRecheck"):
                result = startup.expose(self.startup, verb, local=True)
            elif verb == "code":
                result = {"code": self.access.issue()}
            elif verb == "storage":
                result = await self.call(self.app.budget.refresh, refresh=False)
            elif verb == "status":
                self.startup.earlier(msg.get("coldStart"))
                result = (
                    self.snapshot
                    | {
                        "startup": self.startup.state(),
                        "storage": self.app.budget.snapshot(),
                    }
                    | self.life.state(self.app.runtime["backgroundEnabled"])
                )
            elif verb in (
                "external/review",
                "external/approve",
                "external/reject",
                "external/revoke",
            ):
                result = await self.external.local(
                    verb.split("/")[1], msg, "screen"
                )
            elif verb == "plan":
                result = self.app.plan["summary"] if self.app.plan else {}
            elif verb in ("groups", "wifi"):
                result = await self.read(verb, "screen")
            else:
                result = await self.call(self.app.action, verb, msg, "screen")
        except Exception:  # noqa: BLE001 - keep RPC errors private
            result = {"error": "操作未完成"}
        try:
            writer.write(encode(result) + b"\n")
            await writer.drain()
        finally:
            writer.close()

    async def measure_delays(self, job: engine.DelayJob) -> None:
        """Runs at most one bounded batch and serializes its final decision."""
        results = await asyncio.gather(
            *(
                asyncio.to_thread(
                    self.app.probes.measure, self.app.ctrl, node, job.target
                )
                for node in job.nodes
            ),
            return_exceptions=True,
        )
        if not self.life.closing:
            try:
                await self.call(self.app.finish_delays, job, results)
            except (ValueError, OSError, KeyError, RuntimeError):
                await self.call(self.app.health, "节点测速", ValueError())

    async def maintain(self):
        """Checks trials, sessions, installed identity and stale proposals."""
        ticks = 0
        if self.app.readings and not core.pressure():
            await self.call(self.app.poll_usage)
        while True:
            await asyncio.sleep(1)
            ticks += 1
            packet = None
            kinds = self.external.watch()
            local = any(s.monitor for s in self.streams)
            if not self.lock.locked() and (local or kinds):
                try:
                    rights = self.external.grant.config["read"]
                    fields = tuple(
                        k
                        for k in core.DETAIL_FIELDS
                        if k in rights and "connections" in kinds
                    )

                    def sample():
                        return self.samples.packet(
                            self.app,
                            fields,
                            memory=local or "memory" in kinds,
                            traffic=local
                            or bool({"traffic", "connections"} & kinds),
                        )

                    packet = await self.call(sample, refresh=False)
                    packet["sequence"] = self.app.logs.sequence
                    if kinds:
                        await self.external.push(packet)
                    if packet["connections"] and fields:
                        clean = []
                        for row in packet["connections"]["connections"]:
                            meta = dict(row["metadata"])
                            for field in fields:
                                if field != "rulePayload":
                                    meta[field] = ""
                            clean.append(
                                dict(row, metadata=meta, rulePayload="")
                            )
                        packet = dict(
                            packet,
                            connections=dict(
                                packet["connections"], connections=clean
                            ),
                        )
                except (ValueError, OSError, KeyError):
                    self.samples.last = None
                    packet = None
            else:
                if not local and not kinds:
                    self.samples.last = self.samples.recent = None
            for stream in list(self.streams):
                try:
                    self.access.validate(stream.sid, touch=False)
                    if stream.monitor:
                        if packet is not None:
                            await asyncio.wait_for(
                                stream.write_message(
                                    dashboard.local_packet(
                                        packet, stream.summary
                                    )
                                ),
                                2,
                            )
                        continue
                    if stream.revision != self.snapshot:
                        stream.revision = self.snapshot
                        await asyncio.wait_for(
                            stream.write_message(self.snapshot), 2
                        )
                except (
                    OSError,
                    tornado.web.HTTPError,
                    tornado.websocket.WebSocketClosedError,
                ):
                    stream.close()
            for job in self.jobs.values():
                if (
                    time.monotonic() - job.get("finished", time.monotonic())
                    > 180
                ):
                    job.pop("result", None)
                    job["stage"] = "expired"
            if ticks % 10 == 0:
                try:
                    if not await asyncio.to_thread(
                        network.valid_management, self.link
                    ):
                        os.kill(os.getpid(), signal.SIGTERM)
                except (OSError, ValueError, subprocess.SubprocessError):
                    os.kill(os.getpid(), signal.SIGTERM)
            if self.lock.locked():
                continue
            try:
                pending = await self.call(self.app.maintain, ticks)
                if isinstance(pending, engine.DelayJob):
                    self.delay_task = asyncio.create_task(
                        self.measure_delays(pending)
                    )
            except Exception as error:  # noqa: BLE001 - keep recovery running
                self.app.health("健康检查", error)


class Base(tornado.web.RequestHandler):
    """Host, origin and source restrictions for static and API requests."""

    def prepare(self) -> None:
        """Validates the current listener and client subnet on every request."""
        self.manager = self.settings["manager"]
        request = self.request
        origin = self.manager.origin
        if (
            request.protocol != "https"
            or request.host != origin[8:]
            or request.query
            or ipaddress.ip_address(request.remote_ip)
            not in ipaddress.ip_network(self.manager.link["network"])
            or request.headers.get("Origin", origin) != origin
        ):
            raise tornado.web.HTTPError(403)
        if request.method == "PUT" and (
            request.headers.get("Origin") != origin
            or request.headers.get("Content-Type") != "application/octet-stream"
        ):
            raise tornado.web.HTTPError(403)
        if request.method == "POST" and (
            request.headers.get("Origin") != origin
            or request.headers.get("Content-Type") != "application/json"
        ):
            raise tornado.web.HTTPError(403)

    def set_default_headers(self) -> None:
        """Disallows caching, external resources and embedding."""
        self.set_header("Cache-Control", "no-store")
        self.set_header("X-Content-Type-Options", "nosniff")
        self.set_header("Referrer-Policy", "no-referrer")
        self.set_header(
            "Content-Security-Policy",
            "default-src 'self'; frame-ancestors 'none'; "
            "object-src 'none'; base-uri 'none'; form-action 'self'",
        )

    def write_error(self, status_code: int, **kwargs) -> None:
        """Never renders tracebacks, raw request fields or exception strings."""
        self.finish(
            {
                "error": {
                    403: "请重新配对或检查来源",
                    409: "修订冲突，请刷新",
                    413: "内容过大",
                    429: "任务繁忙",
                }.get(status_code, "请求未完成")
            }
        )


class Static(Base):
    """No filesystem routing. Only approved prebuilt files are available."""

    def get(self, name: str) -> None:
        """Serves a single whitelisted, non-symlinked file."""
        if name not in FILES:
            raise tornado.web.HTTPError(404)
        leaf, kind = FILES[name]
        path = (
            quota.asset(WEB, leaf)
            if leaf
            in (
                "storage.js",
                "storage.css",
                "web-port.js",
                "web-port.css",
                "settings-ui.js",
                "settings-ui.css",
            )
            else WEB / leaf
        )
        require(not path.is_symlink())
        self.set_header("Content-Type", kind + "; charset=utf-8")
        self.finish(path.read_bytes())


@tornado.web.stream_request_body
class Asset(Base):
    """Admits one authenticated upload of the exact published compressed size."""

    accepted = False

    def prepare(self) -> None:
        """Reserves a bounded upload after authorization, before reading bytes."""
        super().prepare()
        headers = self.request.headers
        self.sid = self.get_cookie(SESSION)
        self.manager.access.validate(self.sid, headers.get("X-Clash-Proof", ""))
        if self.request.method != "PUT":
            raise tornado.web.HTTPError(405)
        if self.manager.uploading:
            raise tornado.web.HTTPError(429)
        self.size = int(headers.get("Content-Length", "0"))
        self.offer = None
        if self.request.path.endswith("/fonts/file"):
            offer = self.manager.app.font_offer
            if (
                not offer
                or self.sid != offer["owner"]
                or offer["id"] != headers.get("X-Clash-Offer")
                or self.size != offer["size"]
            ):
                raise tornado.web.HTTPError(409)
            self.offer = offer["id"]
        elif self.request.path.endswith("/resources/file"):
            offer = self.manager.app.upload
            if (
                not offer
                or self.sid != offer["owner"]
                or offer["id"] != headers.get("X-Clash-Offer")
                or not 0 < self.size <= 32 * MIB
            ):
                raise tornado.web.HTTPError(409)
            self.offer = offer["id"]
        elif self.request.path.endswith("/updates/file"):
            offer = self.manager.app.upgrade_offer
            if (
                not offer
                or self.sid != offer["owner"]
                or headers.get("X-Clash-Offer") != offer["id"]
                or self.size != offer["doc"]["bytes"]
            ):
                raise tornado.web.HTTPError(409)
            self.offer = offer["id"]
        elif not 18 <= self.size <= release.MAX_ARCHIVE:
            raise tornado.web.HTTPError(413)
        if headers.get("X-Clash-Revision") != str(
            self.manager.snapshot["activeRevision"]
        ):
            raise tornado.web.HTTPError(409)
        self.data = bytearray()
        self.manager.uploading = True
        self.accepted = True

    def data_received(self, chunk: bytes) -> None:
        """Rejects oversized or truncated bodies independently of metadata."""
        if len(self.data) + len(chunk) > self.size:
            raise tornado.web.HTTPError(413)
        self.data.extend(chunk)

    def put(self) -> None:
        """Uses the same queue as the official HTTPS download."""
        self.manager.access.validate(self.sid)
        if len(self.data) != self.size:
            raise tornado.web.HTTPError(400)
        args = {
            "baseRevision": int(self.request.headers["X-Clash-Revision"]),
            "requestId": self.request.headers.get("X-Clash-Request"),
            "binary": self.data,
            "offer": self.offer,
        }
        ident = self.manager.submit(
            self.sid,
            (
                self.request.path.removeprefix("/api/v1/")
                if self.offer
                else "cores/stage"
            ),
            args,
            hashlib.sha256(self.data).hexdigest(),
        )
        self.set_status(202)
        self.finish({"jobId": ident})

    def on_connection_close(self) -> None:
        """Releases the upload slot after a disconnect."""
        self.on_finish()

    def on_finish(self) -> None:
        """Allows a subsequent verified import."""
        if self.accepted:
            self.manager.uploading = self.accepted = False
            self.data = None


class API(Base):
    """Exposes application jobs rather than arbitrary controller resources."""

    async def get(self, route: str) -> None:
        """Reads a snapshot, job or allowlisted view."""
        sid = self.get_cookie(SESSION)
        if route == "panel" or route.startswith("panel/"):
            raise tornado.web.HTTPError(404)
        proof = self.manager.access.validate(
            sid, touch=route not in ("storage", "external")
        )
        if route == "external/certificate" and self.manager.external.cert:
            self.set_header("Content-Type", "application/x-pem-file")
            self.set_header(
                "Content-Disposition", 'attachment; filename="clash.crt"'
            )
            self.finish(self.manager.external.cert)
            return
        result = await self.manager.read(route, sid)
        if route == "status":
            result = {**result, "proof": proof}
        self.set_header("Content-Type", "application/json; charset=utf-8")
        if "orjson" in self.manager.app.state["features"] and route == "status":
            try:
                import orjson

                self.finish(orjson.dumps(result))
                return
            except (ImportError, ValueError, TypeError):
                pass
        self.finish(encode(result))

    async def post(self, route: str) -> None:
        """Pairs, logs out or enqueues one idempotent, authenticated mutation."""
        if route == "panel" or route.startswith("panel/"):
            raise tornado.web.HTTPError(404)
        access = self.manager.access
        if route != "pair":
            sid = self.get_cookie(SESSION)
            access.validate(sid, self.request.headers.get("X-Clash-Proof", ""))
        limit = {"cores/stage": 1024, "restores": 18 * MIB, "pair": 256}.get(
            route, 3 * MIB
        )
        if len(self.request.body) > limit:
            raise tornado.web.HTTPError(413)
        try:
            args = decode(self.request.body, limit)
            require(isinstance(args, dict))
        except Rejected:
            raise tornado.web.HTTPError(400) from None
        if route == "pair":
            sid, proof = access.pair(args.get("code"))
            self.set_cookie(
                SESSION,
                sid,
                secure=True,
                httponly=True,
                samesite="Strict",
                path="/",
            )
            self.finish({"proof": proof})
        elif route == "startupRecheck":
            require(not args)
            self.finish(self.manager.startup.launch(force=True))
        elif route == "rules/query":
            try:
                self.finish(
                    await self.manager.call(
                        dashboard.rule_page,
                        self.manager.app,
                        args,
                        refresh=False,
                    )
                )
            except Rejected:
                raise tornado.web.HTTPError(400) from None
        elif route == "monitor/detail":

            def detail():
                self.manager.app._revision(args)
                return dashboard.detail(
                    self.manager.app, args.get("connection")
                )

            try:
                self.finish(await self.manager.call(detail, refresh=False))
            except (ValueError, KeyError):
                raise tornado.web.HTTPError(409) from None
        elif route in (
            "external/draft",
            "external/revoke",
            "external/rotate",
            "external/claim",
        ):
            try:
                self.finish(
                    await self.manager.external.local(
                        route.split("/")[1], args, sid
                    )
                )
            except Rejected as exc:
                self.set_status(409)
                self.finish({"error": str(exc)})
            except (ValueError, KeyError, TypeError, OSError):
                raise tornado.web.HTTPError(400) from None
        elif route == "logout":
            grant = self.manager.external.grant
            if grant.delivery and grant.delivery[0] == sid:
                grant.delivery = None
            if grant.pending and grant.pending["sid"] == sid:
                grant.pending = None
            access.sessions.pop(sid, None)
            for stream in list(self.manager.streams):
                if stream.sid == sid:
                    stream.close()
            self.clear_cookie(SESSION, secure=True, path="/")
            self.finish({})
        else:
            if route == "stop":
                if args.get("confirm") is False:
                    raise tornado.web.HTTPError(400)
                ok, reason = self.manager.life.begin_quit(
                    args.get("serviceInstance")
                )
                if not ok:
                    self.set_status(409)
                    self.finish(
                        {
                            "error": (
                                "系统共享包任务进行中，请等待收尾"
                                if reason == "setup_active"
                                else "服务实例已变化，请刷新"
                            )
                        }
                    )
                    return
                self.manager.life.mark_quit("draining")
                lifecycle.notify_websockets(
                    self.manager.streams | self.manager.life.logins,
                    phase="draining",
                )
            digest = hashlib.sha256(
                route.encode() + self.request.body
            ).hexdigest()
            job = self.manager.submit(sid, route, args, digest)
            self.set_status(202)
            self.finish({"jobId": job})


class Events(tornado.websocket.WebSocketHandler, Base):
    """Small coalesced status stream revoked with its owning session."""

    def check_origin(self, origin: str) -> bool:
        """Restricts browsers to the current HTTPS origin."""
        return origin == self.manager.origin

    def open(self) -> None:
        """Registers one bounded status subscription per session."""
        self.sid = self.get_cookie(SESSION)
        try:
            self.manager.access.validate(self.sid)
            require(self.request.headers.get("Origin") == self.manager.origin)
            self.monitor = self.request.path != "/api/v1/events"
            self.summary = self.request.path.endswith("/summary/events")
            require(sum(s.sid == self.sid for s in self.manager.streams) < 4)
        except (Rejected, tornado.web.HTTPError):
            self.close()
            return
        self.revision = None
        self.manager.streams.add(self)
        self.manager.life.attach(self, "web")

    def on_message(self, message: str) -> None:
        """Rejects writes on the read-only stream."""
        self.close()

    def on_close(self) -> None:
        """Drops all references when leaving the page."""
        self.manager.streams.discard(self)
        self.manager.life.detach(self)


def application(manager: Manager) -> tornado.web.Application:
    """Builds the same request handlers for integration tests and production."""
    return tornado.web.Application(
        [
            (
                r"/login-wait",
                lifecycle.login_handler(),
                dict(
                    life=manager.life,
                    hosts=lambda: {manager.origin[8:]},
                    enabled=lambda: manager.app.runtime["backgroundEnabled"],
                    allow=lambda req: (
                        req.protocol == "https"
                        and ipaddress.ip_address(req.remote_ip)
                        in ipaddress.ip_network(manager.link["network"])
                    ),
                ),
            ),
            (r"/api/v1/(?:(?:monitor|summary)/)?events", Events),
            (r"/api/v1/(?:cores|updates|resources|fonts)/file", Asset),
            (r"/api/v1/(.*)", API),
            (r"/(.*)", Static),
        ],
        manager=manager,
        websocket_max_message_size=1024,
        log_function=lambda handler: None,
    )


async def serve(app: engine.Engine, creds: Path) -> None:
    """Binds exactly the approved address and a private local socket."""
    link = decode((creds / "policy.json").read_bytes())
    require(network.valid_management(link))
    cert = creds / "tls.crt"
    fingerprint = (
        x509.load_pem_x509_certificate(cert.read_bytes())
        .fingerprint(hashes.SHA256())
        .hex()
        .upper()
    )
    tls = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    tls.minimum_version = ssl.TLSVersion.TLSv1_2
    tls.load_cert_chain(cert, creds / "tls.key")
    manager = Manager(app, link, fingerprint)
    host = link["address"]
    manager.origin = ""
    manager.snapshot["address"] = ""
    listener = await asyncio.start_unix_server(manager.screen, core.LOCAL)
    os.chmod(core.LOCAL, 0o600)
    manager.startup.mark("panel")
    app.web.launch = manager.startup
    manager.startup.mark("core")
    manager.startup.launch()
    servers = {}
    try:
        servers = await app.web.listen(
            [host],
            lambda: tornado.httpserver.HTTPServer(
                application(manager),
                ssl_options=tls,
                max_body_size=48 * MIB,
                max_buffer_size=31 * MIB,
                body_timeout=80,
                idle_connection_timeout=30,
            ),
            app.business_ports(),
        )
    except (OSError, ValueError, Rejected):
        app.budget.event("error")
    if servers:
        address = "[" + host + "]" if ":" in host else host
        manager.origin = f"https://{address}:{app.web.active}"
    manager.snapshot = manager._snapshot()
    if servers:
        manager.startup.mark("web")
        await manager.external.start(tls, cert.read_bytes())
    stop = asyncio.Event()
    loop = asyncio.get_running_loop()
    loop.add_signal_handler(signal.SIGTERM, stop.set)
    if Path("/run/clash-go/approved-boot").is_file():
        await manager.call(app.start_approved)
    maintenance = loop.create_task(manager.maintain())
    try:
        while not stop.is_set():
            idle = manager.life.remaining(app.runtime["backgroundEnabled"])
            if (
                idle == 0
                and not manager.uploading
                and not any(
                    j["stage"] == "running" for j in manager.jobs.values()
                )
            ):
                break
            try:
                await asyncio.wait_for(stop.wait(), min(0.5, idle or 0.5))
            except TimeoutError:
                pass
    finally:
        manager.life.closing = True
        if manager.life.quit_requested:
            manager.life.mark_quit("completed")
            lifecycle.notify_websockets(
                manager.streams | manager.life.logins, phase="completed"
            )
        await manager.startup.close()
        manager.external.stop()
        manager.access.sessions.clear()
        for server in servers.values():
            server.stop()
        app.web.close()
        maintenance.cancel()
        await asyncio.gather(maintenance, return_exceptions=True)
        if manager.delay_task:
            await asyncio.gather(manager.delay_task, return_exceptions=True)
        await manager.life.close_listener(listener)
        app.budget.event("stop")
        await manager.call(app.budget.flush)
        manager.pool.shutdown(wait=False, cancel_futures=True)


def main() -> None:
    """Loads device credentials only inside the systemd service."""
    logging.disable(logging.CRITICAL)
    creds = Path(os.environ["CREDENTIALS_DIRECTORY"])
    vault = store.Store(
        home.Layout("clash-go").service_path(),
        (creds / "device.key").read_bytes(),
        extra=lambda: core.rpc(core.OPS, {"action": "storage"}, timeout=6)[
            "bytes"
        ],
    )
    if Path("/run/clash-go/review-required").is_file():
        vault.revoke()
        core.operations("rebound")
    app = engine.Engine(vault)
    if "uvloop" in app.state["features"]:
        try:
            import uvloop

            uvloop.new_event_loop().close()
            uvloop.install()
        except (RuntimeError, ImportError, OSError, AttributeError):
            asyncio.set_event_loop_policy(asyncio.DefaultEventLoopPolicy())
    asyncio.run(serve(app, creds))


if __name__ == "__main__":
    main()
