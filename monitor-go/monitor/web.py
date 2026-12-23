"""Authenticated board, fixed HTTPS resources and change notifications."""

from __future__ import annotations

import asyncio
import http.client
import json
import re
import subprocess
from pathlib import Path

from shared import startup
from shared import lifecycle, quota, web_access, webport
from tornado import iostream, web, websocket
from tornado.httpserver import HTTPServer

from . import info, network, rules, store

PORT = webport.ROUTES["monitor-go"][1]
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
        self.uploads = set()
        self.attempts = []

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
                "default-src 'self'; script-src 'self'; "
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
                and (not origin or self.request.headers.get("X-Monitor") != "1")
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
    "uplot.js",
    "schedule.js",
    "schedule.css",
    "uplot.css",
    "report.js",
    "report.html",
}


class Assets(Base):
    """Serves only known public assets. No arbitrary path resolution."""

    async def get(self, path: str) -> None:
        if path in ("monitor/", "monitor"):
            self.redirect("/")
            return
        if path == "report":
            path = "report.html"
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
                "schedule.js",
                "schedule.css",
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
            "app.js",
            "settings-ui.js",
            "storage.js",
            "web-port.js",
            "schedule.js",
            "report.js",
        ):
            self.set_header("Cache-Control", "private, max-age=86400")
        with file.open("rb") as f:
            while block := f.read(65536):
                self.write(block)
                await self.flush()


class Api(Base):
    """Every read, mutation and download requires the current OEM session."""

    async def post(self, path):
        try:
            cmd = json.loads(self.request.body)
            rules.require(type(cmd) is dict)
            cmd["op"] = path
            if path == "export":
                await self.download(cmd)
            else:
                self.write(await self.control.call(cmd))
        except (ValueError, KeyError, TypeError) as exc:
            self.set_status(409 if isinstance(exc, store.Conflict) else 400)
            self.write(
                {
                    "error": (
                        str(exc)
                        if isinstance(exc, rules.Invalid)
                        else "请检查输入及权限"
                    )
                }
            )
        except iostream.StreamClosedError:
            return
        except (
            Exception
        ):  # noqa: BLE001 - isolate provider faults and redact output
            if self._headers_written:
                self.request.connection.close()
                return
            self.set_status(503)
            self.write({"error": "服务不可用，请检查依赖与容量"})

    async def download(self, cmd):
        from . import server

        fmt = cmd["format"]
        ext = {"jsonl": "jsonl.gz", "csv": "zip", "sqlite": "sqlite"}[fmt]
        archive = self.control.board.archive
        self.control.pending += 1
        path = None
        try:
            build = asyncio.create_task(
                asyncio.to_thread(archive.export, server.selection(cmd), fmt)
            )
            try:
                path = await asyncio.shield(build)
            except asyncio.CancelledError:
                path = await build
                raise
            if not await self.ctx.allowed(self.get_cookie(SESSION_FIELD, "")):
                self.set_status(401)
                return
            self.set_header("Content-Type", "application/octet-stream")
            self.set_header(
                "Content-Disposition", "attachment; filename=monitor." + ext
            )
            with archive.download(path) as f:
                self.set_header("Content-Length", path.stat().st_size)
                while block := await asyncio.to_thread(f.read, 65536):
                    self.write(block)
                    await self.flush()
        finally:
            self.control.pending -= 1
            if path:
                await asyncio.to_thread(archive.release, path)


class Upload(websocket.WebSocketHandler):
    """This socket accepts only the requested, bounded browser fields."""

    def initialize(self, ctx):
        self.ctx = ctx
        self.sources = ctx.control.browsers
        self.key = None

    async def prepare(self):
        host = self.request.host
        if (
            host not in self.ctx.hosts
            or self.request.headers.get("Origin") != "https://" + host
            or len(self.ctx.uploads) >= 16
        ):
            raise web.HTTPError(403)

    def open(self):
        self.ctx.uploads.add(self)
        self.deadline = asyncio.get_running_loop().call_later(8, self.close)

    def on_message(self, raw):
        try:
            message = json.loads(raw)
            if not self.key:
                now = asyncio.get_running_loop().time()
                self.ctx.attempts = [
                    t for t in self.ctx.attempts if t > now - 60
                ]
                rules.require(len(self.ctx.attempts) < 30)
                try:
                    self.key, proof = self.sources.attach(
                        message["proof"], self
                    )
                except rules.Invalid:
                    self.ctx.attempts.append(now)
                    raise
                self.deadline.cancel()
                self.write_message({"proof": proof})
                agent = self.ctx.control.agents.get(self.key)
                if agent is not None and agent.cfg["mode"] in (
                    "auto",
                    "browser",
                ):
                    agent.wakeup.set()
                self.ctx.control.notify()
            else:
                self.sources.submit(self.key, self, message)
        except (ValueError, TypeError, KeyError, AttributeError):
            self.close(1008)

    def on_close(self):
        if hasattr(self, "deadline"):
            self.deadline.cancel()
        self.ctx.uploads.discard(self)
        if self.sources.live.get(self.key) is self:
            self.sources.detach(self.key, self)
            self.ctx.control.notify()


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
        self.ctx.control.life.attach(self, "web")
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
            (
                r"/login-wait",
                lifecycle.login_handler(),
                dict(
                    life=ctx.control.life,
                    hosts=lambda: ctx.hosts,
                    enabled=lambda: ctx.control.board.background,
                ),
            ),
            (r"/live", Live, params),
            (r"/send", Upload, params),
            (r"/api/v1/(.*)", Api, params),
            (r"/(.*)", Assets, params),
        ],
        websocket_max_message_size=4096,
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
                ctx.clients | ctx.uploads | control.life.logins,
                phase=control.life.quit_phase or "draining",
                detail=control.life.quit_detail,
            )
        else:
            for peer in list(ctx.clients | ctx.uploads | control.life.logins):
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
