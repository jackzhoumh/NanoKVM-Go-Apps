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

from . import info, network, rules

PORT = webport.DEFAULTS["ai-dashboard"]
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
                and (
                    not origin or self.request.headers.get("X-Dashboard") != "1"
                )
            )
        ):
            raise web.HTTPError(403)
        if isinstance(self, Assets):
            return
        cookie = self.get_cookie(SESSION_FIELD, "")
        self.actor = "web-" + hashlib.sha256(cookie.encode()).hexdigest()[:12]
        if not await self.ctx.allowed(cookie):
            raise web.HTTPError(401)


FILES = {
    "index.html",
    "app.js",
    "uplot.js",
    "uplot.css",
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
        with file.open("rb") as f:
            while block := f.read(65536):
                self.write(block)
                await self.flush()


class Api(Base):
    """Same-origin administrative endpoints. Never trust a panel flag."""

    async def _call(self, cmd, actor):
        try:
            result = await self.control.call(
                cmd, actor=actor, proof=getattr(self, "proof", None)
            )
        except rules.Conflict as e:
            self.set_status(409)
            result = {"error": str(e)}
        except rules.Invalid as e:
            self.set_status(400)
            result = {"error": str(e)}
        except (ValueError, KeyError, AttributeError, TypeError):
            self.set_status(400)
            result = {"error": "参数无效"}
        except Exception:
            self.set_status(503)
            result = {"error": "操作未完成，请回读"}
        self.write(result)

    async def get(self, path):
        if path not in ("state", "storage", "startup"):
            raise web.HTTPError(404)
        await self._call({"op": path}, self.actor)

    async def post(self, path):
        if path == "desktop":
            return await self.desktop()
        if path == "history/export":
            return await self._export()
        if path == "prices":
            if (
                self.request.query
                or self.request.headers.get("Content-Type", "").split(";")[0]
                != "application/json"
            ):
                raise web.HTTPError(400)
            try:
                offer = await self.control.updates.upload(
                    self.actor, self.request.body
                )
                self.write(offer)
                self.control.notify()
            except rules.Invalid as exc:
                self.set_status(400)
                self.write({"error": str(exc)})
            return
        if path != "command":
            raise web.HTTPError(404)
        await self._call(_body(self), self.actor)

    async def desktop(self):
        """Only a visible OEM admin page may operate its own paired client."""
        c = self.control
        if isinstance(self, Program) or self.request.query or len(self.request.body) > 24576:
            raise web.HTTPError(403)
        cmd = _body(self)
        otp = c.board.config["otp"]

        def active():
            return (
                otp and otp == c.board.config["otp"] and not c.board.uncertain
                and not c.life.closing and any(
                    getattr(peer, "owner", None) == self.actor
                    for peer in self.ctx.clients
                )
            )

        if not active():
            raise web.HTTPError(403)
        try:
            if cmd.get("op") == "pair":
                async def verify(value):
                    await c.work(c.board._verify, value)
                    rules.require(active(), "请重新连接")

                await c.desktop.pair(
                    self.actor, self.request.remote_ip, cmd, verify
                )
                result = {}
            else:
                result = await c.desktop.run(self.actor, cmd)
            if not active() or not await self.ctx.allowed(
                self.get_cookie(SESSION_FIELD, "")
            ):
                c.desktop.forget(self.actor)
                raise web.HTTPError(401)
            self.write(result)
        except web.HTTPError:
            raise
        except rules.Invalid as exc:
            self.set_status(400)
            self.write({"error": str(exc)})
        except Exception:
            self.set_status(503)
            self.write({"error": "电脑端未返回确认，请在电脑上核对，未自动重发"})
        finally:
            c.notify()

    async def _export(self):
        from .history_export import Export

        if self.request.query or (
            self.request.headers.get("Content-Type", "").split(";")[0]
            != "application/json"
        ):
            raise web.HTTPError(400)
        ctl = self.control
        if ctl.exporting or ctl.life.closing:
            raise web.HTTPError(409)
        stream = Export(ctl.board, self.actor, _body(self))
        ctl.exporting = True
        result = "denied"
        try:
            challenge = await ctl.work(stream.begin)
            if challenge:
                self.write(challenge)
                return
            result = "interrupted"
            name = "details" if stream.details else "summary"
            self.set_header("Content-Type", "text/csv; charset=utf-8")
            self.set_header(
                "Content-Disposition",
                f'attachment; filename="usage-{name}.csv"',
            )
            while not stream.done:
                if ctl.life.closing or self.request.connection.stream.closed():
                    raise web.HTTPError(503)
                block = await asyncio.to_thread(stream.chunk)
                if not await self.ctx.allowed(
                    self.get_cookie(SESSION_FIELD, "")
                ):
                    raise web.HTTPError(401)
                stream.check()
                if ctl.life.closing or self.request.host not in self.ctx.hosts:
                    raise web.HTTPError(403)
                self.write(block)
                await self.flush()
            result = "ok"
        except (rules.Invalid, KeyError, TypeError, ValueError) as exc:
            if self._headers_written:
                self.request.connection.close()
                return
            raise web.HTTPError(
                409 if isinstance(exc, rules.Conflict) else 400
            ) from None
        except Exception as exc:
            if self._headers_written:
                self.request.connection.close()
                return
            if isinstance(exc, web.HTTPError):
                raise
            raise web.HTTPError(503) from None
        finally:
            try:
                if stream.ref:
                    await ctl._ordered(ctl.board.complete, stream.ref, result)
                    ctl.notify()
            finally:
                ctl.exporting = False


def _body(handler):
    try:
        data = json.loads(handler.request.body)
    except (ValueError, RecursionError):
        raise web.HTTPError(400) from None
    if type(data) is not dict:
        raise web.HTTPError(400)
    return data


class Program(Api):
    """Dedicated grants are independent of browser cookies and OEM sessions."""

    async def prepare(self):
        uri = self.request.path
        role = (
            "admin"
            if uri.startswith("/manage/")
            else "stats"
            if uri.startswith("/stats/")
            else "invoke"
        )
        if (
            self.request.host not in self.ctx.hosts
            or self.request.headers.get("Origin")
            or self.control.life.first_use
            or self.control.life.closing
        ):
            raise web.HTTPError(403)
        h = self.request.headers
        key = h.get(AUTH, "")
        self.proof = (
            key[7:]
            if key.startswith("Bearer ")
            else (h.get("x-api-key") or h.get("x-goog-api-key", ""))
        )
        try:
            self.actor, self.groups = self.control.board.authorize(
                self.proof, role
            )
        except rules.Invalid:
            raise web.HTTPError(401) from None
        self.role = role

    async def get(self, path):
        board = self.control.board
        if self.role == "admin":
            return await super().get(path)
        if self.role == "invoke" and path == "models":
            try:
                self.write(await self.control.work(board.models, self.proof))
            except rules.Invalid:
                raise web.HTTPError(401) from None
        elif self.role == "stats" and path == "state":
            try:
                self.write(
                    await self.control.work(board.statistics, self.proof)
                )
            except rules.Invalid:
                raise web.HTTPError(401) from None
        elif self.role == "stats" and path == "history":
            filters = {
                k: self.get_query_argument(k) for k in self.request.arguments
            }
            try:
                for k in ("start", "end", "pageSize"):
                    if k in filters:
                        filters[k] = int(filters[k])
                self.write(
                    await self.control.work(
                        board.statistics, self.proof, filters
                    )
                )
            except (ValueError, KeyError):
                raise web.HTTPError(400) from None
        else:
            raise web.HTTPError(404)

    async def post(self, path):
        if self.role == "admin" and path == "command":
            return await super().post(path)
        raise web.HTTPError(403)


class Inference(Program):
    """Forward once. Never mark an incomplete SSE stream successful."""

    def _stream_delivery(self):
        # Flush small SSE events immediately. Tornado resets the socket option
        # when the HTTP response finishes.
        channel = getattr(self.request.connection, "stream", None)
        if channel is not None:
            channel.set_nodelay(True)

    def on_connection_close(self):
        task = getattr(self, "task", None)
        if task:
            task.cancel()

    async def post(self, path):
        c = self.control
        if self.role != "invoke" or c.updates.draining or len(c.calls) >= 4:
            raise web.HTTPError(503)
        body = _body(self)
        if path.startswith("models/"):
            model, action = path[7:].split(":")
            source = "gemini"
            stream = action == "streamGenerateContent"
            if stream and self.get_argument("alt", "sse") != "sse":
                raise web.HTTPError(422)
        else:
            source = {
                "chat/completions": "chat",
                "messages": "messages",
                "responses": "responses",
            }[path]
            model = body.get("model")
            stream = body.get("stream", False)
        if not isinstance(model, str) or type(stream) is not bool:
            raise web.HTTPError(400)
        if stream:
            self._stream_delivery()
        self.task = asyncio.current_task()
        c.calls.add(self.task)
        start = time.monotonic()
        first = None
        received = []
        outcome = {"outcome": "unknown", "attempts": 1}
        ref = None
        sent = False

        async def emit(m):
            nonlocal first, sent
            if not stream:
                received.append(m)
                return
            if first is None and isinstance(m, dict):
                if _content(source, m):
                    first = time.monotonic()
            self.set_header("Content-Type", "text/event-stream")
            wire = (
                "[DONE]"
                if m == "[DONE]"
                else json.dumps(m, separators=(",", ":"), ensure_ascii=False)
            )
            event = ""
            if source in ("responses", "messages"):
                label = m.get("type", "")
                if not re.fullmatch(r"[a-z0-9_.-]+", label):
                    raise ValueError("event")
                event = f"event: {label}\n"
            sent = True
            self.write((event + "data: " + wire + "\n\n").encode())
            await self.flush()

        try:
            try:
                # Cancellation while a queued write is being fsynced must not
                # leak a permanent reservation or submit an abandoned request.
                reservation = asyncio.create_task(
                    c.reserve(self.proof, source, model, stream, body)
                )
                try:
                    ref, job = await asyncio.shield(reservation)
                except asyncio.CancelledError:
                    ref, _ = await reservation
                    outcome = {"outcome": "cancelled", "attempts": 0}
                    raise
            except rules.PriceRefusal as error:
                self.set_status(402)
                self.finish({"error": str(error)})
                return
            except rules.Invalid:
                raise web.HTTPError(403) from None
            rules.require("adapter" not in job, "订阅不开放模型接口")
            outcome = await c.host.send("infer", job, emit)
            if outcome["status"] != 200:
                if sent:
                    self.request.connection.close()
                    return
                if outcome.get("retryAfter"):
                    self.set_header("Retry-After", str(outcome["retryAfter"]))
                raise web.HTTPError(outcome["status"])
            if stream:
                rules.require(sent, "未收到响应")
            else:
                rules.require(
                    len(received) == 1
                    and isinstance(received[0], dict)
                    and received[0],
                    "响应不完整",
                )
                self.write(received[0])
        except asyncio.CancelledError:
            if ref and outcome.get("attempts"):
                outcome.update(outcome="cancelled", reason="cancelled")
            # No retry and no success event after the downstream has left.
            # A dispatched provider call may still have been billed.
            self.request.connection.close()
            return
        except (OSError, EOFError, ValueError, IndexError, KeyError, TypeError):
            outcome = dict(outcome="unknown", reason="incomplete", attempts=1)
            if sent:
                self.request.connection.close()
                return
            raise web.HTTPError(502) from None
        finally:
            task = self.task
            self.task = None
            try:
                if ref:
                    outcome["elapsed"] = round(
                        (time.monotonic() - start) * 1000, 3
                    )
                    outcome["firstMs"] = (
                        round((first - start) * 1000, 3) if first else None
                    )
                    await asyncio.shield(
                        c._ordered(c.board.finish, ref, outcome)
                    )
            finally:
                c.calls.discard(task)
                c.notify()


def _content(source, m):
    if source == "chat":
        return any(
            v.get("delta", {}).get("content") for v in m.get("choices", [])
        )
    if source == "messages":
        return m.get("delta", {}).get("text")
    if source == "responses":
        return m.get("type") == "response.output_text.delta" and m.get("delta")
    return any(
        p.get("text")
        for v in m.get("candidates", [])
        for p in v.get("content", {}).get("parts", [])
    )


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
        cookie = self.get_cookie(SESSION_FIELD, "")
        self.owner = "web-" + hashlib.sha256(cookie.encode()).hexdigest()[:12]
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
        owner = getattr(self, "owner", None)
        if owner and not any(
            getattr(peer, "owner", None) == owner for peer in self.ctx.clients
        ):
            self.ctx.control.desktop.forget(owner)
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
            (r"/login-wait", LoginWait, params),
            (r"/api/v1/(.*)", Api, params),
            (r"/(?:manage|stats)/v1/(.*)", Program, params),
            (r"/v1/(models)", Program, params),
            (r"/v1/(chat/completions|responses|messages)", Inference, params),
            (
                r"/v1beta/(models/[A-Za-z0-9_.-]+:(?:streamGenerateContent|generateContent))",
                Inference,
                params,
            ),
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
                        control.startup.mark("tls")
                    current = found
                    last = now
                if found and not listeners:
                    listeners.update(
                        await web_access.bind(
                            ctx,
                            found,
                            lambda secure=secure: HTTPServer(
                                app,
                                ssl_options=secure,
                                max_body_size=4 << 20,
                                max_buffer_size=5 << 20,
                            ),
                        )
                    )
                control.web_error = (
                    "port"
                    if len(found) != len(listeners)
                    else ""
                    if found
                    else "network"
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
