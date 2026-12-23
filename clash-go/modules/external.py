"""Separate, opt-in HTTPS subset used by remote MetaCubeXD clients."""

import asyncio
import ipaddress
import re
import secrets
import time
from collections import deque

import tornado.httpserver
import tornado.web
import tornado.websocket

from . import core, dashboard, engine, permissions
from .codec import MIB, Rejected, decode, encode, require

STREAMS = {"connections", "traffic", "memory", "logs"}
READS = {
    "configs",
    "version",
    "proxies",
    "rules",
    "providers/rules",
    "providers/proxies",
    "connections",
}


def _method(path):
    if path in READS:
        return {
            "connections": {"GET", "DELETE"},
            "configs": {"GET", "PATCH"},
        }.get(path, {"GET"})
    if path == "rules/disable":
        return {"PATCH"}
    if re.fullmatch("connections/[0-9a-fA-F-]{36}", path):
        return {"DELETE"}
    if re.fullmatch("proxies/[^/]+", path):
        return {"PUT", "GET"}
    if re.fullmatch("(proxies|group)/[^/]+/delay", path):
        return {"GET"}
    return set()


def _external_packet(packet, app, rights):
    """Produces a separate projection so local pages never inherit grants."""
    data = packet["connections"]
    if not data:
        return None
    aliases = {}
    if "names" not in rights:
        redacted = dashboard.names_for(app, False)
        aliases = {v: redacted[k] for k, v in dashboard.names_for(app).items()}
    rows = []
    for row in data["connections"]:
        metadata = dict(row["metadata"])
        for k in core.DETAIL_FIELDS:
            if k != "rulePayload" and k not in rights:
                metadata[k] = ""
        rows.append(
            dict(
                row,
                metadata=metadata,
                chains=[aliases.get(k, k) for k in row["chains"]],
                rulePayload=(
                    row["rulePayload"] if "rulePayload" in rights else ""
                ),
            )
        )
    out = dict(data, connections=rows)
    if "traffic" not in rights:
        out.pop("uploadTotal", None)
        out.pop("downloadTotal", None)
        for row in rows:
            row.pop("download", None)
            row.pop("upload", None)
    return out


def _allow(ok):
    if not ok:
        raise tornado.web.HTTPError(403)


class Controller:
    """Owns one HTTPS socket independent of local pairing and lifetime."""

    def __init__(self, manager):
        self.manager = manager
        self.app = manager.app
        self.grant = permissions.Grant(manager)
        self.listener = None
        self.sockets = set()
        self.tls = None
        self.cert = None
        self.host = ""
        self.window = deque()
        self.changes = deque()
        self.lock = asyncio.Lock()
        self.rule_revision = None
        self.rule_start = 0
        self.inflight = 0

    def _bind(self, port):
        require(self.tls and self.manager.origin, "管理未监听")
        ip = self.manager.link["address"]
        server = tornado.httpserver.HTTPServer(
            tornado.web.Application(
                [
                    (r"/(traffic|connections|memory|logs)", Stream),
                    (r"/(.+)", Api),
                ],
                controller=self,
                websocket_max_message_size=1024,
                websocket_ping_interval=20,
                log_function=lambda handler: None,
            ),
            ssl_options=self.tls,
            max_body_size=4096,
            max_buffer_size=65536,
            max_header_size=8192,
            body_timeout=5,
            idle_connection_timeout=15,
        )
        try:
            server.listen(port, address=ip)
        except OSError:
            server.stop()
            raise Rejected("外部端口绑定失败") from None
        return server

    def _install(self, server):
        self._drop_connections()
        if self.listener and self.listener != server:
            self.listener.stop()
        self.listener = server
        port = self.grant.config["port"]
        self.app.external_port = port
        ip = self.manager.link["address"]
        self.host = (f"[{ip}]" if ":" in ip else ip) + f":{port}"
        self.rule_revision = None
        self.manager.samples.recent = None

    def _drop_connections(self):
        for ws in tuple(self.sockets):
            ws.close()
        self.sockets.clear()

    def stop(self):
        """Drops external readers and the port without touching management."""
        self._drop_connections()
        if self.listener:
            self.listener.stop()
        self.listener = None
        self.host = ""
        self.app.external_port = None

    def invalidate(self, reason):
        """Revokes access before returning to the event loop."""
        self.stop()
        g = self.grant
        g.record = {}
        g.reason = reason
        g.generation = secrets.token_hex(12)
        g.pending = g.delivery = None
        self.manager.samples.recent = None
        g.persist({})

    async def start(self, tls, cert):
        """Starts only a still-valid grant, leaving local access on failure."""
        self.tls, self.cert = tls, cert
        g = self.grant
        try:
            await asyncio.to_thread(g.restore)
            if g.record:
                port = g.config["port"]
                await asyncio.to_thread(permissions.check_port, self.app, port)
                self._install(self._bind(port))
                g.reason = "已开启"
        except (OSError, KeyError, TypeError, ValueError):
            # Invalid or unknown on-disk objects must not be removed at startup.
            self.stop()
            g.record = {}
            g.reason = "授权失效或端口冲突，请重新审查"

    def status(self, sid=""):
        """Returns safe settings to a local authenticated browser or touchscreen."""
        return {
            **self.grant.view(sid),
            "address": ("https://" + self.host if self.host else ""),
        }

    async def local(self, verb, args, sid):
        """Stages an increase for the screen. Keys can only be claimed once."""
        async with self.lock:
            g = self.grant
            view = self.status(sid)
            if verb == "review":
                p = g.pending
                return {
                    **view,
                    "draft": p["config"] if p else None,
                    "reviewId": p["id"] if p else "",
                }
            require(
                args.get("generation") == g.generation, "权限已变化，请刷新"
            )
            if verb == "revoke":
                self.invalidate("已撤销")
                return self.status(sid)
            if verb == "claim":
                require(view["claimable"] and g.valid(), "无可领取的新密钥")
                key = g.delivery[1]
                g.delivery = None
                return {"key": key}
            if verb == "reject":
                require(
                    sid == "screen"
                    and g.pending
                    and g.pending["id"] == args["reviewId"]
                )
                g.pending = None
                return self.status(sid)
            async with self.manager.lock:
                config = g.config
                retain = rotate = False
                if verb == "draft":
                    config = permissions.validate(
                        args["config"], self.manager.link
                    )
                    if not g.valid() or not permissions.reduced(
                        g.config, config
                    ):
                        if config["port"] != self.app.external_port:
                            await asyncio.to_thread(
                                permissions.check_port, self.app, config["port"]
                            )
                        g.pending = {
                            "id": secrets.token_hex(16),
                            "until": time.monotonic() + 120,
                            "sid": sid,
                            "config": config,
                            "rev": self.app.state["revision"],
                        }
                        return self.status(sid)
                    retain = True
                    rotate = config["origins"] != g.config["origins"]
                elif verb == "rotate":
                    require(g.valid())
                    retain = rotate = True
                elif verb == "approve":
                    p = g.pending
                    require(
                        sid == "screen"
                        and p
                        and p["id"] == args["reviewId"]
                        and p["rev"] == self.app.state["revision"]
                        and time.monotonic() < p["until"]
                    )
                    sid = p["sid"]
                    self.manager.access.validate(sid, touch=False)
                    config = p["config"]
                    rotate = True
                else:
                    raise Rejected("未知授权操作")
                require(not self.app.trial and not self.app.quitting)
                require(
                    not self.app.plan
                    or self.app.plan["expires"] <= time.monotonic(),
                    "已有待审查计划，请完成或等其过期",
                )
                listener = self.listener
                if config["port"] != self.app.external_port:
                    await asyncio.to_thread(
                        permissions.check_port, self.app, config["port"]
                    )
                    listener = self._bind(config["port"])
                try:
                    self.manager.access.validate(sid, touch=False)
                    g.issue(config, sid, retain=retain, rotate=rotate)
                except Exception:
                    if listener is not self.listener:
                        listener.stop()
                    raise
                self._install(listener)
                return self.status(sid if verb != "approve" else "")

    def check(self, handler):
        """Applies client and origin bounds even for browser preflights."""
        req = handler.request
        g = self.grant
        config = g.config
        ip = ipaddress.ip_address(req.remote_ip)
        _allow(
            self.listener
            and g.valid()
            and req.protocol == "https"
            and req.host == self.host
        )
        _allow(
            any(
                ip in ipaddress.ip_network(value) for value in config["clients"]
            )
        )
        value = req.headers.get("Origin")
        _allow(value in config["origins"])
        _allow(config["private"] or not ip.is_private)
        now = time.monotonic()
        while self.window and self.window[0] < now - 10:
            self.window.popleft()
        if len(self.window) >= 240:
            raise tornado.web.HTTPError(429)
        self.window.append(now)
        handler.allowed_origin = value
        handler.set_header("Access-Control-Allow-Origin", value)
        handler.set_header("Vary", "Origin")
        handler.set_header("Cache-Control", "no-store")
        return g.generation

    def watch(self):
        """Revokes expired sessions before another sample is requested."""
        g = self.grant
        g.view()
        if self.listener and not g.valid():
            try:
                self.invalidate("授权已过期或设备状态已变化")
            except (OSError, ValueError):
                g.reason = "授权已关闭，持久记录待检查"
        return {s.kind for s in self.sockets if s.kind in g.config["read"]}

    async def push(self, packet):
        """Splits one snapshot into native streams, excluding disabled feeds."""
        if not self.sockets or not self.grant.valid():
            return
        rights = self.grant.config["read"]
        for ws in tuple(self.sockets):
            if ws.kind not in rights or ws.generation != self.grant.generation:
                continue
            rows = packet[ws.kind]
            if ws.kind == "connections":
                rows = _external_packet(packet, self.app, rights)
            if rows is None:
                continue
            for data in (rows if ws.kind == "logs" else [rows]):
                if ws.pending >= 32:
                    ws.close()
                    break
                try:
                    future = ws.write_message(data)
                    ws.pending += 1
                    future.add_done_callback(ws.sent)
                except tornado.websocket.WebSocketClosedError:
                    ws.close()
                    break

    def _rules(self, rights):
        if "rules" not in rights:
            return {"rules": {}}
        app = self.app
        if self.rule_revision != app.state["revision"]:
            # The stock UI echoes Number(key) from Object.entries(rules).
            self.rule_start = (1 + secrets.randbelow(2**36)) * 32768
            self.rule_revision = app.state["revision"]
        rows = dashboard.rule_rows(
            app,
            dashboard.names_for(app, "names" in rights),
            payload="payload" in rights,
            hits="hits" in rights,
        )
        return {
            "rules": {str(self.rule_start + row["index"]): row for row in rows}
        }

    def _mutate(self, path, data, rev):
        a = self.app
        if self.rule_revision != rev and path == "rules/disable":
            raise engine.Conflict("请刷新")
        if path == "configs":
            require(
                set(data) == {"mode"}
                and data["mode"] in ("rule", "global", "direct")
            )
            task = {"kind": "settings", "mode": data["mode"]}
            if a.state["mode"] == data["mode"]:
                return
        else:
            require(len(data) == 1)
            key, off = next(iter(data.items()))
            require(key.isdecimal() and len(key) < 17 and type(off) is bool)
            n = int(key) - self.rule_start
            if n < 0 or n >= len(a.policy["ruleKeys"]):
                raise engine.Conflict("请刷新规则")
            task = {"kind": "rule", "index": n, "disabled": off}
        args = {"baseRevision": rev}
        plan = a.preview({**args, **task}, "remote")
        try:
            require(not plan["requiresTouch"] and not plan["needsFallback"])
            a.apply(plan["planId"], args, "remote")
        finally:
            a.plan = None

    def perform(self, method, path, data, query, generation, rev):
        """Maps a small protocol subset to fixed, serialized engine calls."""
        a = self.app
        g = self.grant
        _allow(g.valid() and generation == g.generation)
        rights = g.config["read"]
        writes = g.config["write"]
        if a.state["revision"] != rev:
            raise engine.Conflict("请刷新")
        if method == "GET" and path in READS:
            if path == "rules":
                return self._rules(rights)
            if path == "connections":
                _allow("connections" in rights)
                packet = self.manager.samples.recent
                if (
                    not packet
                    or packet["revision"] != rev
                    or time.monotonic() - self.manager.samples.at > 1
                ):
                    packet = self.manager.samples.snapshot(a, rights)
                result = _external_packet(packet, a, rights)
                if result is None:
                    raise tornado.web.HTTPError(503)
                return result
            return dashboard.read(a, path, rights)
        names = dashboard.names_for(a, "names" in rights)
        reverse = {v: k for k, v in names.items()}
        parts = path.split("/")
        if method == "GET" and len(parts) == 2:
            return dashboard.read(a, "proxies", rights)["proxies"][parts[1]]
        if not a.live or a.fault or a.trial or a.quitting:
            raise tornado.web.HTTPError(503)
        if a.plan and a.plan["expires"] > time.monotonic():
            raise engine.Conflict("已有预览")
        if method == "PATCH":
            _allow(("mode" if path == "configs" else "rule") in writes)
            self._mutate(path, data, rev)
        elif method == "DELETE":
            _allow(
                ("disconnectAll" if len(parts) == 1 else "disconnect") in writes
            )
            dashboard.disconnect(a, parts[1] if len(parts) == 2 else "all")
        elif method == "PUT":
            _allow("select" in writes)
            require(set(data) == {"name"} and isinstance(data["name"], str))
            group = reverse.get(
                parts[1], parts[1] if parts[1] == "GLOBAL" else None
            )
            member = reverse.get(data["name"])
            if data["name"] in (
                "DIRECT",
                "REJECT",
                "REJECT-DROP",
                "PASS",
                "COMPATIBLE",
            ):
                member = data["name"]
            require(group and member)
            a.select(group, {"member": member, "baseRevision": rev})
        elif method == "GET":
            _allow("delay" in writes)
            key = reverse.get(parts[1])
            require(key and query.get("url") in a.state["checks"])
            targets = [key] if parts[0] == "proxies" else a.live[key]["members"]
            require(len(targets) <= 32)
            result = {}
            deadline = time.monotonic() + 22
            for n in targets:
                _allow(g.valid() and generation == g.generation)
                if time.monotonic() > deadline:
                    break
                if n in names:
                    try:
                        result[names[n]] = a.action(
                            "probes",
                            {
                                "node": n,
                                "target": query["url"],
                                "baseRevision": rev,
                            },
                            "remote",
                        )["delay"]
                    except (Rejected, OSError):
                        continue
            require(result)
            return (
                result if parts[0] == "group" else {"delay": result[parts[1]]}
            )
        else:
            raise tornado.web.HTTPError(404)
        a._event("外部控制已执行", "recovered")
        return None


class Api(tornado.web.RequestHandler):
    """Checks credentials before dispatch. Never proxies a raw URI."""

    def prepare(self):
        self.control = self.settings["controller"]
        self.generation = self.control.check(self)
        self.path = self.path_args[0]
        req = self.request
        self.upgrade = req.headers.get("Upgrade", "").lower() == "websocket"
        if self.upgrade:
            _allow(req.method == "GET" and self.path in STREAMS)
            allowed = {"token", "level"} if self.path == "logs" else {"token"}
            _allow(set(req.query_arguments) <= allowed)
            _allow(len(req.query_arguments.get("token", [])) == 1)
            key = self.get_query_argument("token", strip=False)
        else:
            methods = _method(self.path)
            if not methods:
                raise tornado.web.HTTPError(404)
            if req.method == "OPTIONS":
                _allow(
                    req.headers.get("Access-Control-Request-Method") in methods
                )
                asked = {
                    v.strip().lower()
                    for v in req.headers.get(
                        "Access-Control-Request-Headers", ""
                    ).split(",")
                    if v.strip()
                }
                _allow(asked <= {"authorization", "content-type"})
                self.set_header(
                    "Access-Control-Allow-Methods", ", ".join(sorted(methods))
                )
                self.set_header(
                    "Access-Control-Allow-Headers",
                    "Authorization, Content-Type",
                )
                if (
                    req.headers.get("Access-Control-Request-Private-Network")
                    == "true"
                ):
                    _allow(self.control.grant.config["private"])
                    self.set_header(
                        "Access-Control-Allow-Private-Network", "true"
                    )
                self.set_status(204)
                self.finish()
                return
            _allow(req.method in methods)
            _allow(
                not req.query
                or (
                    self.path.endswith("/delay")
                    and set(req.query_arguments) <= {"url", "timeout"}
                    and all(len(x) == 1 for x in req.query_arguments.values())
                )
            )
            header = req.headers.get("Authorization", "")
            key = header[7:] if header.startswith("Bearer ") else ""
        if not self.control.grant.accepts(key):
            raise tornado.web.HTTPError(401)

    def write_error(self, status_code, **kwargs):
        if (
            getattr(self, "allowed_origin", None)
            and self.allowed_origin in self.control.grant.config["origins"]
        ):
            self.set_header("Access-Control-Allow-Origin", self.allowed_origin)
            self.set_header("Vary", "Origin")
        self.set_header("Cache-Control", "no-store")
        self.finish(
            {
                "message": {
                    401: "Unauthorized",
                    403: "Forbidden",
                    409: "Refresh required",
                    429: "Busy",
                }.get(status_code, "Request failed")
            }
        )

    async def dispatch(self, path):
        c = self.control
        verb = self.request.method
        read = verb == "GET" and not path.endswith("/delay")
        if c.inflight >= 6:
            raise tornado.web.HTTPError(429)
        now = time.monotonic()
        if not read:
            while c.changes and c.changes[0] < now - 10:
                c.changes.popleft()
            if len(c.changes) >= 32:
                raise tornado.web.HTTPError(429)
            c.changes.append(now)
        c.inflight += 1
        try:
            require(verb in ("PUT", "PATCH") or not self.request.body)
            data = decode(self.request.body or b"{}", 4096)
            require(isinstance(data, dict))
            kwargs = {
                k: self.get_query_argument(k)
                for k in self.request.query_arguments
            }
            result = await c.manager.call(
                c.perform,
                verb,
                path,
                data,
                kwargs,
                self.generation,
                c.manager.app.state["revision"],
                refresh=not read,
            )
            _allow(self.generation == c.grant.generation and c.grant.valid())
            if result is None:
                self.set_status(204)
                self.finish()
            else:
                raw = encode(result)
                if len(raw) > 8 * MIB:
                    raise tornado.web.HTTPError(413)
                self.set_header("Content-Type", "application/json")
                self.finish(raw)
        except engine.Conflict:
            raise tornado.web.HTTPError(409) from None
        except (KeyError, TypeError, ValueError, StopIteration):
            raise tornado.web.HTTPError(400) from None
        except OSError:
            raise tornado.web.HTTPError(503) from None
        finally:
            c.inflight -= 1

    get = put = patch = delete = dispatch


class Stream(tornado.websocket.WebSocketHandler, Api):
    """Authenticated read-only streams never attach to the local lifetime."""

    pending = 0

    async def get(self, path):
        if not self.upgrade:
            return await self.dispatch(path)
        if len(self.control.sockets) >= 16:
            raise tornado.web.HTTPError(429)
        await super().get(path)

    def check_origin(self, origin):
        return origin in self.control.grant.config["origins"]

    def open(self, path):
        self.kind = path
        c = self.control
        if (
            len(c.sockets) >= 16
            or not c.grant.valid()
            or c.grant.generation != self.generation
        ):
            self.close()
            return
        c.sockets.add(self)

    def sent(self, future):
        """Bounds slow receivers without blocking the shared manager."""
        self.pending -= 1
        if future.cancelled() or future.exception():
            self.close()

    def on_message(self, message):
        self.close()

    def on_close(self):
        if hasattr(self, "control"):
            self.control.sockets.discard(self)
