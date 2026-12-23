"""Authenticated board, fixed HTTPS resources and change notifications."""

from __future__ import annotations

import asyncio
import base64
import hashlib
import http.client
import json
import re
import subprocess
from pathlib import Path

from shared import lifecycle, quota, startup, web_access, webport
from tornado import web, websocket
from tornado.httpserver import HTTPServer

from . import info, network, rules, store

PORT = webport.ROUTES["dice-go"][1]
IMPORT_MAP = (
    '{"imports":{"three":"/three.module.min.js","cannon-es":"/cannon-es.js"}}'
)
MAP_HASH = base64.b64encode(
    hashlib.sha256(IMPORT_MAP.encode()).digest()
).decode()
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
        self.set_header("Permissions-Policy", "microphone=(), camera=()")
        self.set_header(
            "Content-Security-Policy",
            (
                f"default-src 'self'; script-src 'self' 'sha256-{MAP_HASH}'; "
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
                and (not origin or self.request.headers.get("X-Dice") != "1")
            )
        ):
            raise web.HTTPError(403)
        if isinstance(self, Assets):
            return
        if not await self.ctx.allowed(self.get_cookie(SESSION_FIELD, "")):
            raise web.HTTPError(401)


FILES = {
    "index.html",
    "app.js",
    "style.css",
    "settings-ui.css",
    "settings-ui.js",
    "web-port.js",
    "web-port.css",
    "storage.css",
    "storage.js",
    "tray.js",
    "d3.min.js",
    "open-dice-dnd.es.js",
    "three.module.min.js",
    "three.core.min.js",
    "cannon-es.js",
}


class Assets(Base):
    """Serves only known public assets. No arbitrary path resolution."""

    async def get(self, path: str) -> None:
        if path in ("dice/", "dice"):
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
            ".html": "text/html",
            ".js": "text/javascript",
            ".css": "text/css",
        }
        self.set_header("Content-Type", kind[file.suffix] + "; charset=utf-8")
        if path.endswith(".js") and path not in (
            "tray.js",
            "app.js",
            "settings-ui.js",
            "storage.js",
            "web-port.js",
        ):
            self.set_header("Cache-Control", "private, max-age=86400")
        with file.open("rb") as f:
            while block := f.read(65536):
                self.write(block)
                await self.flush()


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
        if path not in ("state", "startup", "history", "storage"):
            raise web.HTTPError(404)
        cursor = self.get_argument("cursor", "0")
        if not re.fullmatch("[0-9]{1,19}", cursor):
            raise web.HTTPError(400)
        await self._call({"op": path, "cursor": int(cursor)})

    async def post(self, path: str) -> None:
        commands = {
            "parse": "parse",
            "roll": "roll",
            "webport": "webport",
            "startupRecheck": "startupRecheck",
            "probability": "probability",
            "history/clear": "clearHistory",
            "storage/clear-logs": "clearLogs",
            "presentation": "visual",
            "quit": "quit",
        }
        if path not in commands:
            raise web.HTTPError(404)
        await self._write(commands[path])

    async def put(self, path: str) -> None:
        if path not in ("config", "background"):
            raise web.HTTPError(404)
        await self._write(path)

    async def _write(self, op: str) -> None:
        try:
            body = json.loads(self.request.body)
        except (ValueError, RecursionError):
            raise web.HTTPError(400) from None
        if not isinstance(body, dict):
            raise web.HTTPError(400)
        await self._call(body | {"op": op})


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
            self.ctx.control.life.detach(self)


class Live(websocket.WebSocketHandler):
    """Keep authenticated observers and a single same-table controller."""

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
        self.ctx.control.life.attach(self, "web")
        self.check_task = asyncio.create_task(self._watch())
        self.ctx.control.notify()

    async def _watch(self) -> None:
        while True:
            await asyncio.sleep(10)
            if not await self.ctx.allowed(self.get_cookie(SESSION_FIELD, "")):
                self.close(1008)
                return

    async def on_message(self, message) -> None:
        """Accept typed table commands only from this live, authorized page."""
        if (
            self not in self.ctx.clients
            or self.request.host not in self.ctx.hosts
            or not isinstance(message, str)
            or not await self.ctx.allowed(self.get_cookie(SESSION_FIELD, ""))
            or self not in self.ctx.clients
        ):
            self.close(1008)
            return
        try:
            cmd = json.loads(message)
            rules.require(isinstance(cmd, dict))
            action = cmd.get("action")
            rules.require(
                action in ("begin", "add", "settle", "finish", "cancel")
            )
            reply = await self.ctx.control.interactive(self, cmd)
            self._deadline(
                {"add": 12, "finish": 0, "cancel": 0}.get(action, 60)
            )
        except (rules.Invalid, store.Conflict) as error:
            reply = {"error": str(error)}
        except (ValueError, RecursionError):
            self.close(1008)
            return
        except Exception:  # Keep internal failures private.
            reply = {"error": "同桌投掷未完成，请检查存储"}
        if self in self.ctx.clients:
            self.write_message({"table": reply})

    def _deadline(self, seconds: int) -> None:
        if getattr(self, "expiry", None):
            self.expiry.cancel()
        if seconds and self in self.ctx.clients:
            self.expiry = asyncio.get_running_loop().call_later(
                seconds, self.close, 1000
            )

    def on_close(self) -> None:
        self._deadline(0)
        self.ctx.clients.discard(self)
        if hasattr(self, "check_task"):
            # A failed broadcast can already have removed the peer. Release
            # ownership even in that case, after earlier writes on this queue.
            asyncio.create_task(
                self.ctx.control.interactive(self, {"action": "disconnect"})
            )
            self.check_task.cancel()
            self.ctx.control.life.detach(self)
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
            (r"/live", Live, params),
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
                ctx.clients | control.life.logins,
                phase=control.life.quit_phase or "draining",
                detail=control.life.quit_detail,
            )
        else:
            for peer in list(ctx.clients | control.life.logins):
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
                                max_body_size=131072,
                                max_buffer_size=262144,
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
