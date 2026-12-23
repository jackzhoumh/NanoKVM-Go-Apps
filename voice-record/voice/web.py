"""Authenticated UI, bounded microphone input and streamed downloads."""

from __future__ import annotations

import asyncio
import hashlib
import http.client
import io
import json
import os
import re
import struct
import zipfile
from pathlib import Path

from tornado import web, websocket

from shared import lifecycle, quota

from . import audio, engine, firmware

ASSETS = Path(__file__).resolve().parents[1] / "assets" / "web"
SESSION_FIELD = "nano-kvm-token"
AUTH = "Authorization"
PROFILE_ROUTE = "/api/auth/account"
VERIFY = "/api/auth/2fa/verify-sensitive-action"
ENABLE = "/api/ai/config"
LIMIT = 128 << 10


class Login:
    """Validates an existing OEM session without accepting passwords."""

    def __init__(self, cert: str, port: int) -> None:
        self.port = port
        self.tls = firmware.trust(cert)

    def _call(
        self, path: str, proof: str, payload: dict | None = None
    ) -> tuple:
        headers = {"Content-Type": "application/json"}
        if proof:
            headers[AUTH] = "Bearer " + proof
        conn = http.client.HTTPSConnection(
            firmware.LOOPBACK, self.port, context=self.tls, timeout=6
        )
        try:
            body = None if payload is None else json.dumps(payload)
            conn.request(
                "GET" if payload is None else "POST", path, body, headers
            )
            response = conn.getresponse()
            if response.status != 200:
                return response.status, {}
            return 200, json.loads(response.read(firmware.MAX))
        finally:
            conn.close()

    def check(self, proof: str) -> bool:
        """Requires both an authentication gate and a valid original account."""
        if (
            not proof
            or len(proof) > 4096
            or not re.fullmatch(r"[\w.-]+", proof)
        ):
            return False
        if self._call(PROFILE_ROUTE, "")[0] != 401:
            return False
        status, data = self._call(PROFILE_ROUTE, proof)
        return (
            status == 200
            and data.get("code") == 0
            and bool((data.get("data") or {}).get("username"))
        )

    def enable(self, proof: str, code: str) -> str:
        """Requests only the OEM enable action and honors its MFA challenge."""
        request = {"mcpEnabled": True}
        if code:
            if not isinstance(code, str) or len(code) > 64:
                return "challenge"
            status, result = self._call(
                VERIFY, proof, {"action": "mcp_enable", "code": code}
            )
            if status != 200 or result.get("code") != 0:
                return "challenge"
            request["challenge"] = result["data"]["challenge"]
        status, result = self._call(ENABLE, proof, request)
        if result.get("code") == -3:
            return "challenge"
        if (
            status != 200
            or result.get("code") != 0
            or not result["data"]["mcpEnabled"]
        ):
            return "failed"
        return "connecting"


class Context:
    """Keeps listeners and authorization separate from recording state."""

    def __init__(self, control: engine.Engine) -> None:
        self.control = control
        self.login = None
        self.hosts = set()
        self.clients = set()
        self.downloads = asyncio.Semaphore(2)
        self.mutations = asyncio.Lock()
        self.checks = asyncio.Semaphore(4)

    async def allowed(self, proof: str) -> bool:
        """Fails closed when original firmware authentication is unavailable."""
        if self.login is None:
            return False
        async with self.checks:
            try:
                return await asyncio.to_thread(self.login.check, proof)
            except (
                OSError,
                ValueError,
                TypeError,
                AttributeError,
                http.client.HTTPException,
            ):
                return False


class Base(web.RequestHandler):
    """Guards HTTP endpoints and websocket upgrades."""

    def initialize(self, ctx: Context) -> None:
        self.ctx = ctx
        self.control = ctx.control

    def set_default_headers(self) -> None:
        self.set_header("Cache-Control", "no-store")
        self.set_header("X-Content-Type-Options", "nosniff")
        self.set_header("Referrer-Policy", "no-referrer")
        self.set_header("Permissions-Policy", "microphone=(self), camera=()")
        self.set_header(
            "Content-Security-Policy",
            (
                "default-src 'self'; script-src 'self'; connect-src 'self'; "
                "frame-ancestors 'none'; object-src 'none'; base-uri 'none'; "
                "form-action 'none'"
            ),
        )

    def write_error(self, status_code: int, **kwargs) -> None:
        self.finish(
            {"error": "unauthorized" if status_code == 401 else "refused"}
        )

    async def prepare(self) -> None:
        host = self.request.host
        origin = self.request.headers.get("Origin")
        write = self.request.method != "GET"
        if (
            host not in self.ctx.hosts
            or (origin and origin != "https://" + host)
            or (
                write
                and (not origin or self.request.headers.get("X-Voice") != "1")
            )
        ):
            raise web.HTTPError(403)
        if isinstance(self, Assets):
            return
        if not await self.ctx.allowed(self.get_cookie(SESSION_FIELD, "")):
            raise web.HTTPError(401)


class Assets(Base):
    """Only public bootstrap files are available before login."""

    def get(self, path: str) -> None:
        if path == "access":
            self.write({"port": self.ctx.login.port if self.ctx.login else 443})
            return
        kind = {
            ".html": "text/html",
            ".js": "text/javascript",
            ".css": "text/css",
        }
        file = (
            quota.asset(ASSETS, path)
            if path
            in (
                "web-port.js",
                "web-port.css",
                "storage.css",
                "storage.js",
                "schedule.js",
                "schedule.css",
                "settings-ui.js",
                "settings-ui.css",
            )
            else ASSETS / (path or "index.html")
        )
        self.set_header("Content-Type", kind[file.suffix] + "; charset=utf-8")
        self.write(file.read_bytes())


class Api(Base):
    """Same-origin controls and library metadata."""

    async def get(self, name: str) -> None:
        if name in ("session", "status"):
            self.write({} if name == "session" else self.control.status())
            return
        try:
            if name in ("storage", "startup"):
                self.write(await self.control.command({"op": name}))
                return
            store = self.control.store
            if name == "recordings":
                page = int(self.get_argument("page", "0"))
                if page < 0:
                    raise ValueError()
                self.write(await asyncio.to_thread(store.list_page, page))
                return
            if name == "detail":
                item = await asyncio.to_thread(
                    store.detail,
                    self.get_argument("id"),
                    int(self.get_argument("cursor", "0")),
                )
                if item["state"] != "active":
                    self.write(item)
                    return
        except (OSError, ValueError, KeyError):
            pass
        raise web.HTTPError(404)

    async def post(self, name: str) -> None:
        try:
            req = json.loads(self.request.body)
            if not isinstance(req, dict):
                raise TypeError()
            if name in (
                "start",
                "stop",
                "settings",
                "runtime",
                "webport",
                "startupRecheck",
                "schedule",
                "retry",
                "clearlogs",
                "quit",
            ):
                self.write(await self.control.command(req | {"op": name}))
                return
            async with self.ctx.mutations:
                if name == "enable":
                    result = await asyncio.to_thread(
                        self.ctx.login.enable,
                        self.get_cookie(SESSION_FIELD),
                        req.get("code", ""),
                    )
                    if result == "connecting":
                        await self.control.command({"op": "retry"})
                    self.write({"result": result})
                    return
                if name in ("rename", "delete"):
                    label = req["name"] if name == "rename" else None
                    if name == "rename" and not isinstance(label, str):
                        raise ValueError()
                    if name == "delete" and req.get("confirm") is not True:
                        raise ValueError()
                    await asyncio.to_thread(
                        self.control.store.manage, req["id"], label
                    )
                    self.control.revision += 1
                    self.control.notify()
                    self.write({"ok": True})
                    return
        except (
            ValueError,
            KeyError,
            TypeError,
            OSError,
            http.client.HTTPException,
        ):
            raise web.HTTPError(409) from None
        raise web.HTTPError(404)


class Live(websocket.WebSocketHandler, Base):
    """Authenticated status and independently owned microphone slots."""

    def check_origin(self, origin: str) -> bool:
        return origin == "https://" + self.request.host

    async def open(self) -> None:
        if not self.request.headers.get("Origin") or len(self.ctx.clients) >= 6:
            self.close(4003)
            return
        self.browser = ""
        self.ctx.clients.add(self)
        self.changed = asyncio.Event()
        self.control.changes.add(self.changed)
        self.publisher = asyncio.create_task(self._publish())

    async def _publish(self) -> None:
        loop = asyncio.get_running_loop()
        due = loop.time() + 4
        try:
            while True:
                if loop.time() >= due:
                    if (
                        self.request.host not in self.ctx.hosts
                        or not await self.ctx.allowed(
                            self.get_cookie(SESSION_FIELD, "")
                        )
                    ):
                        self.close(4001)
                        return
                    due = loop.time() + 4
                self.changed.clear()
                data = self.control.broadcast()
                for name, info in data["inputs"].items():
                    info["mine"] = (
                        self.control.links.get(name, {}).get("owner") is self
                    )
                    record = self.control.live
                    info["canJoin"] = bool(
                        self.browser
                        and not info["armed"]
                        and (
                            not record
                            or record.reserved.get(name, self.browser)
                            == self.browser
                        )
                    )
                await asyncio.wait_for(self.write_message(data), 3)
                try:
                    await asyncio.wait_for(
                        self.changed.wait(), 0.25 if self.control.live else 0.8
                    )
                except TimeoutError:
                    pass
        except (websocket.WebSocketClosedError, OSError, TimeoutError):
            self.close()

    def on_message(self, message: str | bytes) -> None:
        """Accepts claims and checks frames against the current take."""
        if isinstance(message, bytes):
            if len(message) < 14:
                self.close(4003)
                return
            index, number, width = struct.unpack_from("<IBB", message, 8)
            slot = f"mic{number}"
            if (
                width not in (1, 2)
                or number not in (1, 2, 3)
                or len(message) != 14 + len(audio.SILENCE) * width
            ):
                self.close(4003)
                return
            live = self.control.live
            link = self.control.links.get(slot)
            if (
                not live
                or not link
                or link["owner"] is not self
                or message[:8] != bytes.fromhex(live.ident)
            ):
                return
            if 1 in (link["track"], link["maximum"]) and width == 2:
                self.close(4003)
                return
            link["actual"] = width
            live.microphone(index, message[14:], slot)
            return
        try:
            request = json.loads(message)
            op = request["op"]
            if op == "visibility" and self.browser:
                if request.get("visible") is True:
                    self.control.life.attach(self, "web")
                else:
                    self.control.life.detach(self)
                return
            if op == "hello" and not self.browser:
                proof = request["proof"]
                if not re.fullmatch(r"[a-f0-9]{64}", proof):
                    raise ValueError()
                self.browser = hashlib.sha256(proof.encode()).hexdigest()
                if request.get("visible", True) is True:
                    self.control.life.attach(self, "web")
                self.changed.set()
                return
            slot = request["slot"]
            if not self.browser or slot not in ("mic1", "mic2", "mic3"):
                raise ValueError()
            if op == "arm":
                try:
                    self.control.claim(self, self.browser, slot, request)
                except ValueError:
                    self.write_message({"notice": "occupied", "slot": slot})
            elif op == "release":
                self.control.release(self, slot)
            else:
                raise ValueError()
        except (TypeError, ValueError, KeyError):
            self.close(4003)

    def on_close(self) -> None:
        self.ctx.clients.discard(self)
        self.control.life.detach(self)
        self.control.release(self)
        if hasattr(self, "publisher"):
            self.control.changes.discard(self.changed)
            self.publisher.cancel()


class _Sink(io.RawIOBase):
    """Non-seekable ZIP sink drained between writes."""

    def __init__(self) -> None:
        super().__init__()
        self.buffer = bytearray()

    def write(self, data: bytes) -> int:
        self.buffer.extend(data)
        return len(data)


class Download(Base):
    """Streams individual files or uncompressed ZIP64 with backpressure."""

    async def get(self, ident: str, leaf: str | None) -> None:
        async with self.ctx.downloads:
            try:
                paths = await asyncio.to_thread(
                    self.control.store.files, ident, leaf
                )
            except (ValueError, OSError):
                raise web.HTTPError(404) from None
            name = ident + ("-" + leaf if leaf else ".zip")
            self.set_header(
                "Content-Disposition", 'attachment; filename="' + name + '"'
            )
            self.set_header("Content-Type", "application/octet-stream")
            self.due = asyncio.get_running_loop().time() + 4
            if leaf:
                self.set_header("Content-Length", paths[0].stat().st_size)
                await self._copy(paths[0])
            else:
                sink = _Sink()
                with zipfile.ZipFile(sink, "w") as bundle:
                    for path in paths:
                        with bundle.open(
                            zipfile.ZipInfo(path.name), "w", force_zip64=True
                        ) as entry:
                            await self._copy(path, entry, sink)
                self.write(bytes(sink.buffer))

    async def _copy(self, path: Path, entry=None, sink=None) -> None:
        with os.fdopen(os.open(path, os.O_RDONLY | os.O_NOFOLLOW), "rb") as src:
            while block := await asyncio.to_thread(src.read, LIMIT):
                if asyncio.get_running_loop().time() >= self.due:
                    if not await self.ctx.allowed(
                        self.get_cookie(SESSION_FIELD, "")
                    ):
                        self.request.connection.close()
                        raise web.Finish()
                    self.due = asyncio.get_running_loop().time() + 4
                if entry:
                    entry.write(block)
                    block = bytes(sink.buffer)
                    sink.buffer.clear()
                self.write(block)
                await self.flush()


def application(ctx: Context) -> web.Application:
    """Returns the explicit public asset and protected API routes."""
    deps = {"ctx": ctx}
    return web.Application(
        [
            (
                r"/(|access|web-port\.js|web-port\.css|app\.js|mic\.js|schedule\.js|schedule\.css|settings-ui\.js|settings-ui\.css|style\.css|storage\.css|storage\.js)",
                Assets,
                deps,
            ),
            (r"/api/([a-z]+|startupRecheck)", Api, deps),
            (
                r"/login-wait",
                lifecycle.login_handler(),
                dict(
                    life=ctx.control.life,
                    hosts=lambda: ctx.hosts,
                    enabled=lambda: ctx.control.store.run["backgroundEnabled"],
                ),
            ),
            (r"/live", Live, deps),
            (r"/download/([a-f0-9]{16})(?:/([a-z0-9.-]+))?", Download, deps),
        ],
        websocket_max_message_size=4096,
        websocket_ping_interval=15,
        log_function=lambda handler: None,
    )
