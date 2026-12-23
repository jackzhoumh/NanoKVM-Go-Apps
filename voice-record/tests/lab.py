"""Loopback-only factory fixture. No real device, user or microphone access."""

import asyncio
import json
import math
import secrets
import socket
import tempfile
import time
from contextlib import ExitStack
from pathlib import Path
from unittest import mock

from aiortc import (
    AudioStreamTrack,
    RTCConfiguration,
    RTCPeerConnection,
    RTCSessionDescription,
)
from tornado import httpserver, netutil, websocket
from tornado import web as tornado_web
from voice import audio, engine, firmware, library, media, probe, server, web


class Tone(AudioStreamTrack):
    """Real RTP Opus media from a synthetic input."""

    def __init__(self):
        super().__init__()
        import array

        self.when = time.monotonic()
        self.pts = 0
        self.data = array.array(
            "h",
            [
                round(8000 * math.sin(2 * math.pi * i / 120))
                for i in range(audio.SAMPLES)
            ],
        ).tobytes()

        self.right = array.array(
            "h",
            [
                round(8000 * math.sin(2 * math.pi * i / 60))
                for i in range(audio.SAMPLES)
            ],
        ).tobytes()

    async def recv(self):
        await asyncio.sleep(max(0, self.when - time.monotonic()))
        frame = audio._frame(
            audio.interleave(self.data, self.right), self.pts, "stereo"
        )
        self.pts += audio.SAMPLES
        self.when += audio.TICK
        return frame


class Original(tornado_web.RequestHandler):
    def initialize(self, lab):
        self.lab = lab

    def get(self):
        if self.request.path == "/":
            self.set_cookie(
                web.SESSION_FIELD,
                self.lab.proof,
                httponly=True,
                secure=True,
                samesite="Strict",
            )
            self.write("模拟原厂登录成功")
        elif self.request.headers.get(web.AUTH) == "Bearer " + self.lab.proof:
            self.write({"code": 0, "data": {"username": secrets.token_hex(4)}})
        else:
            self.set_status(401)

    def post(self):
        info = json.loads(self.request.body)
        if self.request.path == "/api/mcp":
            if not self.lab.enabled:
                self.set_status(403)
                return
            if (
                self.request.headers.get(web.AUTH)
                != "Bearer " + self.lab.credential
            ):
                self.set_status(401)
                return
            method = info["method"]
            data = {}
            if method == "initialize":
                self.lab.client_version = info["params"]["clientInfo"][
                    "version"
                ]
                self.set_header("Mcp-Session-Id", secrets.token_hex(10))
            elif method == "notifications/initialized":
                self.set_status(202)
                return
            else:
                name = info["params"]["name"]
                args = info["params"]["arguments"]
                self.lab.calls.append(name)
                if name == "media_session_create":
                    self.lab.requested = args
                    self.lab.ticket = secrets.token_urlsafe()
                    value = {
                        firmware.TICKET_FIELD: self.lab.ticket,
                        "capabilities": args,
                        "signalingPath": firmware.MEDIA
                        + "?media_session="
                        + self.lab.ticket,
                    }
                elif name == "media_session_help":
                    value = {"tracks": {"speakerReceive": {}}}
                else:
                    value = {}
                data = {
                    "content": [{"type": "text", "text": json.dumps(value)}]
                }
            self.set_header("Content-Type", "text/event-stream")
            self.write(
                "event: message\ndata: "
                + json.dumps(
                    {"id": info["id"], "result": data, "jsonrpc": "2.0"}
                )
                + "\n\n"
            )
        elif self.request.headers.get(web.AUTH) != "Bearer " + self.lab.proof:
            self.set_status(401)
        elif self.request.path == web.VERIFY:
            if info["action"] == "mcp_enable" and info["code"] == self.lab.otp:
                self.write({"code": 0, "data": {"challenge": self.lab.nonce}})
            else:
                self.write({"code": -2})
        elif self.lab.require_mfa and info.get("challenge") != self.lab.nonce:
            self.write({"code": -3})
        else:
            self.lab.enabled = info["mcpEnabled"]
            self.lab.initialized = True
            self.write({"code": 0, "data": {"mcpEnabled": True}})


class Signaling(websocket.WebSocketHandler):
    def initialize(self, lab):
        self.lab = lab
        self.peer = None

    async def open(self):
        if self.get_argument("media_session") != self.lab.ticket:
            self.close(4001)
            return
        self.peer = RTCPeerConnection(RTCConfiguration(iceServers=[]))
        self.lab.channel = self
        self.peer.addTrack(Tone())

    async def on_message(self, raw):
        envelope = json.loads(raw)
        offer = json.loads(envelope["data"])
        self.lab.offer = offer["sdp"]
        await self.peer.setRemoteDescription(RTCSessionDescription(**offer))
        await self.peer.setLocalDescription(await self.peer.createAnswer())
        answer = self.peer.localDescription
        await self.write_message(
            {
                "event": "answer",
                "data": json.dumps(
                    {
                        "sdp": answer.sdp,
                        "type": answer.type,
                    }
                ),
            }
        )

    def on_close(self):
        if self.peer:
            asyncio.create_task(self.peer.close())


class Lab:
    """Loopback TLS listeners with an optional fixed port for URL tests."""

    def __init__(self, *, app_port: int = 0):
        self.app_port = app_port
        self.enabled = self.initialized = True
        self.calls = []
        self.credential = secrets.token_urlsafe()
        self.proof = secrets.token_urlsafe()
        self.nonce = secrets.token_urlsafe()
        self.otp = secrets.token_hex(3)
        self.require_mfa = False
        self.stack = ExitStack()
        self.services = []

    def _listen(self, app, port=0):
        socks = netutil.bind_sockets(
            port, address=firmware.LOOPBACK, family=socket.AF_INET
        )
        host = httpserver.HTTPServer(app, ssl_options=self.secure)
        self.services.append(host)
        host.add_sockets(socks)
        return socks[0].getsockname()[1]

    async def __aenter__(self):
        root = Path(self.stack.enter_context(tempfile.TemporaryDirectory()))
        self.root = root
        self.secure, _ = server.tls(root, [firmware.LOOPBACK])
        from cryptography import x509
        from cryptography.hazmat.primitives import serialization

        public = root / "public.crt"
        public.write_bytes(
            x509.load_pem_x509_certificate(
                (root / "web.pem").read_bytes()
            ).public_bytes(serialization.Encoding.PEM)
        )
        deps = {"lab": self}
        self.oem_port = self._listen(
            tornado_web.Application(
                [
                    (firmware.MEDIA, Signaling, deps),
                    (r"/.*", Original, deps),
                ],
                log_function=lambda handler: None,
            )
        )
        self.authority = firmware.Authority()
        self.lock = asyncio.Lock()

        async def ask(op):
            if op == "events":
                return {}
            async with self.lock:
                return await asyncio.to_thread(self.authority.request, op)

        patches = [
            mock.patch(
                "aioice.ice.get_host_addresses",
                return_value=[firmware.LOOPBACK],
            ),
            mock.patch.object(firmware, "_port", return_value=self.oem_port),
            mock.patch.object(firmware, "CERT", public),
            mock.patch.object(
                firmware,
                "native",
                side_effect=lambda: {
                    "supported": True,
                    "enabled": self.enabled,
                },
            ),
            mock.patch.object(
                firmware,
                "_secret",
                side_effect=lambda: self.credential if self.initialized else "",
            ),
            mock.patch.object(media, "ask", side_effect=ask),
        ]
        for patch in patches:
            self.stack.enter_context(patch)
        self.control = engine.Engine(
            library.Library(root), await asyncio.to_thread(probe.profiles)
        )
        self.ctx = web.Context(self.control)
        self.ctx.login = web.Login(public.read_text(), self.oem_port)
        self.port = self._listen(web.application(self.ctx), self.app_port)
        self.host = f"{firmware.LOOPBACK}:{self.port}"
        self.url = "https://" + self.host
        self.ctx.hosts.add(self.host)
        self.task = asyncio.create_task(self.control.monitor())
        await wait_for(lambda: self.control.state != "checking")
        return self

    async def __aexit__(self, *args):
        self.task.cancel()
        await asyncio.gather(self.task, return_exceptions=True)
        for client in list(self.ctx.clients):
            client.close()
        await self.control.shutdown()
        for host in self.services:
            host.stop()
            await host.close_all_connections()
        self.stack.close()


async def wait_for(condition, timeout=10):
    """Waits for a bounded state transition in the simulated application."""
    async with asyncio.timeout(timeout):
        while not condition():
            await asyncio.sleep(0.04)
