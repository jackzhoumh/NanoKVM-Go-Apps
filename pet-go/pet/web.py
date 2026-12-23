"""Authenticated board, fixed HTTPS resources and change notifications."""

from __future__ import annotations

import asyncio
import hashlib
import http.client
import json
import re
import subprocess
import time
from pathlib import Path

from shared import lifecycle, quota, startup, web_access, webport
from tornado import web, websocket
from tornado.httpserver import HTTPServer

from . import info, network, rules, speech, store

PORT = webport.ROUTES["pet-go"][1]
ASSETS = Path(__file__).resolve().parents[1] / "assets" / "web"
SESSION_FIELD = "nano-kvm-token"
AUTH = "Authorization"
PROFILE_ROUTE = "/api/auth/account"


class Login:
    """Validates an existing OEM session without accepting passwords."""

    def __init__(self, cert: str, port: int) -> None:
        self.port = port
        self.tls = info.trust(cert)

    def _call(self, path: str, proof: str) -> tuple:
        headers = {"Content-Type": "application/json"}
        if proof:
            headers[AUTH] = "Bearer " + proof
        conn = http.client.HTTPSConnection(
            info.LOOPBACK, self.port, context=self.tls, timeout=6
        )
        try:
            conn.request("GET", path, headers=headers)
            response = conn.getresponse()
            if response.status != 200:
                return response.status, {}
            return 200, json.loads(response.read(info.MAX))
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


class Context:
    """Keeps listeners and authorization separate from the device board."""

    def __init__(self, control) -> None:
        self.control = control
        self.login = None
        self.hosts = set()
        self.clients = set()
        self.voices = set()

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
                "default-src 'self'; script-src 'self'; "
                "media-src blob:; "
                "worker-src 'self' blob:; img-src 'self' blob: data:; "
                "connect-src 'self'; style-src 'self' 'unsafe-inline'; "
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
                and (not origin or self.request.headers.get("X-Pet") != "1")
            )
        ):
            raise web.HTTPError(403)
        if isinstance(self, Assets):
            return
        if not await self.ctx.allowed(self.get_cookie(SESSION_FIELD, "")):
            raise web.HTTPError(401)


FILES = {
    *(f"models/{key}.glb" for key in rules.SPECIES),
    *(f"models/{key}.frames" for key in rules.SPECIES),
    "index.html",
    "app.js",
    "model.js",
    "three.core.js",
    "three.module.js",
    "style.css",
    "settings-ui.css",
    "settings-ui.js",
    "web-port.js",
    "web-port.css",
    "storage.css",
    "storage.js",
}


class Assets(Base):
    """Serves only known public assets. No arbitrary path resolution."""

    async def get(self, path: str) -> None:
        if path in ("pet/", "pet"):
            self.redirect("/")
            return
        if path == "access":
            self.write({"port": self.control.web_port})
            return
        path = path or "index.html"
        if path not in FILES:
            raise web.HTTPError(404)
        file = (
            quota.asset(ASSETS, path)
            if path
            in {
                "settings-ui.css",
                "settings-ui.js",
                "web-port.js",
                "web-port.css",
                "storage.css",
                "storage.js",
            }
            else ASSETS / path
        )
        if file.is_symlink() or not file.is_file():
            raise web.HTTPError(404)
        kind = {
            ".glb": "model/gltf-binary",
            ".frames": "text/plain",
            ".html": "text/html",
            ".js": "text/javascript",
            ".css": "text/css",
        }
        charset = "" if file.suffix == ".glb" else "; charset=utf-8"
        self.set_header("Content-Type", kind[file.suffix] + charset)
        with file.open("rb") as f:
            while block := f.read(65536):
                self.write(block)
                await self.flush()


class VoiceGrant(Base):
    """Bind one short-lived grant to a user-approved destination."""

    async def post(self):
        try:
            rules.require(len(self.request.body) <= 4096)
            command = json.loads(self.request.body)
            rules.require(type(command) is dict)
            current = self.control.speech
            rules.require(current is None or current.end <= time.monotonic())
            self.control.cancel_speech()
            turn = speech.Turn(
                command, self.control, self.get_cookie(SESSION_FIELD)
            )
            self.control.speech = turn

            def expire():
                if self.control.speech is turn:
                    self.control.cancel_speech()

            asyncio.get_running_loop().call_later(30, expire)
            self.write({"proof": turn.proof})
        except (TypeError, ValueError, KeyError, RecursionError):
            raise web.HTTPError(400) from None


class VoiceStream(websocket.WebSocketHandler):
    """Only this socket can finish a claimed voice turn."""

    def initialize(self, ctx):
        self.ctx = ctx
        self.turn = None

    @property
    def max_message_size(self):
        return speech.MAX_FRAME + 4

    async def prepare(self):
        if (
            self.request.host not in self.ctx.hosts
            or self.request.headers.get("Origin")
            != "https://" + self.request.host
            or not await self.ctx.allowed(self.get_cookie(SESSION_FIELD, ""))
        ):
            raise web.HTTPError(403)

    def open(self):
        if self.ctx.control.life.closing:
            self.close(lifecycle.WS_QUIT_CODE, "app_quit")
            return
        self.ctx.voices.add(self)
        self.expiry = asyncio.get_running_loop().call_later(30, self.close)

    async def on_message(self, message):
        ctl = self.ctx.control
        try:
            if self.turn is None:
                turn = ctl.speech
                rules.require(
                    turn
                    and isinstance(message, str)
                    and turn.proof
                    and turn.proof == message
                    and turn.owner
                    == hashlib.sha256(
                        self.get_cookie(SESSION_FIELD, "").encode()
                    ).digest()
                    and turn.end > time.monotonic()
                )
                ctl._target(turn.identity)
                self.turn = turn
                turn.proof = None
                turn.owner = None
                if turn.card:
                    turn.stream = self
                    ctl.notify()
                self.write_message({"ready": True})
                return
            rules.require(ctl.speech is self.turn)
            rules.require(not self.turn.card)
            if isinstance(message, bytes):
                self.turn.accept(message)
                return
            rules.require(message == "finish")
            rules.require(
                await self.ctx.allowed(self.get_cookie(SESSION_FIELD, ""))
            )
            reply = await self.turn.finish(ctl)
            rules.require(
                await self.ctx.allowed(self.get_cookie(SESSION_FIELD, ""))
            )
            rules.require(ctl.speech is self.turn)
            ctl._target(self.turn.identity)
            await self.write_message(reply, binary=isinstance(reply, bytes))
            self.close()
        except (Exception, asyncio.CancelledError):
            self.close(1008)

    def begin_card(self):
        """Only a local panel request may initiate a card operation."""
        asyncio.get_running_loop().create_task(self._card())

    async def _card(self):
        ctl = self.ctx.control
        try:
            rules.require(await self.ctx.allowed(self.get_cookie(SESSION_FIELD, "")))
            rules.require(ctl.speech is self.turn and ctl.life.panels)
            result = await self.turn.finish(ctl)
            rules.require(await self.ctx.allowed(self.get_cookie(SESSION_FIELD, "")))
            rules.require(ctl.speech is self.turn and ctl.life.panels)
            ctl._target(self.turn.identity)
            if isinstance(result, bytes):
                self.turn.audio = result
            else:
                await self.write_message(result)
                self.close()
        except (Exception, asyncio.CancelledError):
            self.close(1008)

    def on_close(self):
        self.ctx.voices.discard(self)
        if hasattr(self, "expiry"):
            self.expiry.cancel()
        if self.turn and self.ctx.control.speech is self.turn:
            self.ctx.control.cancel_speech()


class Api(Base):
    """Dispatches explicit public operations, never local administrative ones."""

    async def _call(self, cmd: dict) -> None:
        try:
            result = await self.control.call(cmd)
        except (store.Conflict, rules.Invalid) as error:
            self.set_status(409 if isinstance(error, store.Conflict) else 400)
            result = {"error": str(error)}
        except (
            Exception
        ):  # noqa: BLE001 - sanitize failures at the process boundary
            self.set_status(503)
            result = {"error": "存储或服务不可用"}
        self.write(result)

    async def get(self, path: str) -> None:
        if path not in ("state", "startup", "storage", "actions"):
            raise web.HTTPError(404)
        await self._call({"op": path})

    async def post(self, path: str) -> None:
        if path != "command" and len(self.request.body) > 32768:
            raise web.HTTPError(413)
        allowed = {
            "command": None,
            "runtime": "runtime",
            "webport": "webport",
            "startupRecheck": "startupRecheck",
            "chat": "chat",
            "companion": "companion",
            "memories": "memories",
            "storage/clear-logs": "clearLogs",
            "quit": "quit",
        }
        if path not in allowed:
            raise web.HTTPError(404)
        try:
            body = json.loads(self.request.body)
        except (ValueError, RecursionError):
            raise web.HTTPError(400) from None
        if not isinstance(body, dict):
            raise web.HTTPError(400)
        if path == "command":
            if (
                body.get("op") != "previewImport"
                and len(self.request.body) > 32768
            ):
                raise web.HTTPError(413)
            if not isinstance(body.get("op"), str) or (
                body["op"] not in self.control.operations
            ):
                raise web.HTTPError(400)
        else:
            body["op"] = allowed[path]
        await self._call(body)


class LoginWait(websocket.WebSocketHandler):
    """Bounded, same-origin login wait. Never joins the notification list."""

    def initialize(self, ctx: Context) -> None:
        self.ctx = ctx
        self.expiry = None

    async def prepare(self) -> None:
        host = self.request.host
        if (
            host not in self.ctx.hosts
            or self.request.headers.get("Origin") != "https://" + host
            or len(self.ctx.control.life.logins) >= 6
        ):
            raise web.HTTPError(403)

    def open(self) -> None:
        ctl = self.ctx.control
        if self.request.host not in self.ctx.hosts:
            self.close(1008)
            return
        delay = ctl.life.login(self, ctl.board.background)
        if delay <= 0:
            self.close(1008)
            return
        self.expiry = asyncio.get_running_loop().call_later(delay, self.close)

    def on_message(self, message) -> None:
        self.close(1008)

    def on_close(self) -> None:
        if self.expiry:
            self.expiry.cancel()
            self.ctx.control.detach(self)


class Live(websocket.WebSocketHandler):
    """Sends invalidations only. Clients fetch snapshots with fresh cookies."""

    def initialize(self, ctx: Context) -> None:
        self.ctx = ctx

    async def prepare(self) -> None:
        if (
            self.request.host not in self.ctx.hosts
            or self.request.headers.get("Origin")
            != "https://" + self.request.host
            or len(self.ctx.clients) >= 6
            or not await self.ctx.allowed(self.get_cookie(SESSION_FIELD, ""))
        ):
            raise web.HTTPError(403)

    def open(self) -> None:
        if (
            len(self.ctx.clients) >= 6
            or self.request.host not in self.ctx.hosts
            or self.ctx.control.life.closing
        ):
            self.close()
            return
        self.ctx.clients.add(self)
        self.ctx.control.attach(self, "web")
        self.check_task = asyncio.create_task(self._watch())
        self.ctx.control.notify()

    async def _watch(self) -> None:
        while True:
            await asyncio.sleep(10)
            if not await self.ctx.allowed(self.get_cookie(SESSION_FIELD, "")):
                self.close(1008)
                return

    def on_message(self, message) -> None:
        self.close(1008)

    def on_close(self) -> None:
        self.ctx.clients.discard(self)
        if hasattr(self, "check_task"):
            self.check_task.cancel()
            self.ctx.control.detach(self)
            self.ctx.control.notify()


def application(ctx: Context) -> web.Application:
    """Connects shared state invalidation to the authenticated clients."""

    def notify():
        for peer in list(ctx.clients):
            try:
                peer.write_message("refresh")
            except websocket.WebSocketClosedError:
                ctx.clients.discard(peer)

    ctx.control.notify = notify
    params = {"ctx": ctx}
    return web.Application(
        [
            (r"/api/v1/live", Live, params),
            (r"/api/v1/voice/stream", VoiceStream, params),
            (r"/api/v1/voice", VoiceGrant, params),
            (r"/login-wait", LoginWait, params),
            (r"/api/v1/(.*)", Api, params),
            (r"/(.*)", Assets, params),
        ],
        websocket_max_message_size=256,
        websocket_ping_interval=20,
    )


async def listen(control) -> None:
    """Binds only active private addresses. Invalid OEM state fails closed."""
    ctx = Context(control)
    app = application(ctx)
    listeners = {}
    previous = None
    current = None
    last = 0.0

    def release():
        ctx.hosts.clear()
        control.urls = []
        control.access.active = None
        control.fingerprint = ""
        for service in listeners.values():
            service.stop()
        listeners.clear()
        if control.life.quit_requested:
            lifecycle.notify_websockets(
                ctx.clients | ctx.voices | control.life.logins,
                phase=control.life.quit_phase or "draining",
                detail=control.life.quit_detail,
            )
        else:
            for peer in list(ctx.clients | ctx.voices | control.life.logins):
                peer.close()

    try:
        while not control.reloaded.is_set():
            try:
                endpoint = await asyncio.to_thread(
                    info.dispatch, info.HELPER, {"op": "endpoint"}
                )
                if endpoint != previous:
                    ctx.login = Login(endpoint["cert"], endpoint["port"])
                    control.web_port = endpoint["port"]
                    previous = endpoint
                found = await asyncio.to_thread(network.addresses)
                now = asyncio.get_running_loop().time()
                if current != found or now - last >= 86400:
                    release()
                    if found:
                        secure, control.fingerprint = await startup.paced(
                            control.startup,
                            network.tls,
                            control.board.data,
                            found,
                            control.board.budget,
                        )
                    current = found
                    last = now
                if found and not listeners:
                    listeners.update(
                        await web_access.bind(
                            ctx,
                            found,
                            lambda: HTTPServer(
                                app,
                                ssl_options=secure,
                                max_body_size=256 * 1024,
                                max_buffer_size=320 * 1024,
                            ),
                        )
                    )
                control.web_error = (
                    "port"
                    if len(found) != len(listeners)
                    else "" if found else "network"
                )
            except (OSError, ValueError, KeyError, subprocess.SubprocessError):
                current = previous = ctx.login = None
                release()
                control.web_error = "network"
            control.diagnostic("web", control.web_error)
            try:
                await asyncio.wait_for(control.reloaded.wait(), 5)
            except TimeoutError:
                pass
    finally:
        release()
