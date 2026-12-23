"""Local firmware adapter. Only the isolated helper owns MCP authorization."""

from __future__ import annotations

import http.client
import ipaddress
import json
import os
import socket
import socketserver
import ssl
import stat
import struct
import sys
import threading
import time
from datetime import date
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

STATE = "/run/kvm/nanokvm-state.sock"
HELPER = "/run/voice-record-mcp/control.sock"
PANEL = "/run/voice-record/panel.sock"
LOOPBACK = str(ipaddress.IPv4Address(0x7F000001))
CONFIG = Path("/etc/kvm/ai.json")
CERT = Path("/etc/kvm/server.crt")
MEDIA = "/api/media/audio/webrtc"
MAX = 65536
AUTH_HEADER = "Authorization"
TICKET_FIELD = "token"


class Local(http.client.HTTPConnection):
    """HTTP over the same local state socket used by the physical launcher."""

    def connect(self) -> None:
        """Connects to the fixed OEM socket or raises OSError."""
        self.sock = socket.socket(socket.AF_UNIX)
        self.sock.settimeout(self.timeout)
        self.sock.connect(STATE)


def native(enable: bool = False) -> dict:
    """Reads MCP state. The write variant is reserved for physical touch."""
    conn = Local("localhost", timeout=3)
    try:
        if enable:
            body = json.dumps({"enabled": True, "source": "screen"})
            conn.request(
                "PUT",
                "/v1/services/mcp",
                body,
                {"Content-Type": "application/json"},
            )
        else:
            conn.request("GET", "/v1/services")
        response = conn.getresponse()
        if response.status != 200:
            raise OSError("state unavailable")
        data = json.loads(response.read(MAX))
        return data["services"]["mcp"]
    finally:
        conn.close()


def _secret() -> str:
    """Reads only the existing, root-owned firmware setting."""
    try:
        fd = os.open(CONFIG, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    except FileNotFoundError:
        return ""
    with os.fdopen(fd, "rb") as stream:
        info = os.fstat(fd)
        if (
            not stat.S_ISREG(info.st_mode)
            or info.st_uid
            or info.st_mode & 0o077
            or info.st_size > MAX
        ):
            raise PermissionError("invalid ownership")
        value = json.load(stream).get("mcpApiKey", "")
        if not isinstance(value, str) or not value.isprintable() and value:
            raise ValueError("invalid credential")
        return value


def _port() -> int:
    """Uses just the port hint from the local HTTP redirect."""
    conn = http.client.HTTPConnection(LOOPBACK, timeout=1)
    try:
        conn.request("HEAD", "/")
        response = conn.getresponse()
        url = urlsplit(response.getheader("Location", ""))
        if (
            response.status in (301, 302, 307, 308)
            and url.scheme == "https"
            and url.hostname == LOOPBACK
        ):
            return url.port or 443
    except (ValueError, OSError, http.client.HTTPException):
        pass
    finally:
        conn.close()
    return 443


def trust(public_cert: str) -> ssl.SSLContext:
    """Pins the local OEM public certificate for loopback HTTPS and WSS."""
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    # The factory cert need not contain a loopback SAN. Use the locally
    # installed trust anchor exclusively and never follow external redirects.
    ctx.check_hostname = False
    ctx.verify_flags |= ssl.VERIFY_X509_PARTIAL_CHAIN
    ctx.load_verify_locations(cadata=public_cert)
    return ctx


class RemoteError(Exception):
    """An allowlisted, non-sensitive firmware error code."""


class Authority:
    """A single MCP client with a fixed set of media-only operations."""

    def __init__(self) -> None:
        self.session = ""
        self.media = ""
        self.probed = 0.0
        self.context = None
        self.port = 443
        self.certificate = ""
        self.changed = threading.Event()
        self.request_id = 0

    def _refresh(self) -> None:
        public = CERT.read_text(encoding="ascii")
        if "PRIVATE" in public or len(public) > 32000:
            raise ValueError("invalid public certificate")
        if self.certificate != public:
            self.context = trust(public)
            self.certificate = public
            self.session = ""
        self.port = _port()

    def _rpc(self, method: str, params: dict) -> dict:
        credential = _secret()
        if not credential:
            raise RemoteError("initialize")
        self.request_id += 1
        payload = {"jsonrpc": "2.0", "method": method, "params": params}
        notify = method == "notifications/initialized"
        if not notify:
            payload["id"] = self.request_id
        headers = {
            "Content-Type": "application/json",
            "Accept": "application/json, text/event-stream",
            AUTH_HEADER: "Bearer " + credential,
        }
        if self.session:
            headers["Mcp-Session-Id"] = self.session
        conn = http.client.HTTPSConnection(
            LOOPBACK, self.port, context=self.context, timeout=4
        )
        try:
            conn.request("POST", "/api/mcp", json.dumps(payload), headers)
            response = conn.getresponse()
            if response.status not in (200, 202, 204):
                raise RemoteError(
                    {
                        401: "unauthorized",
                        403: "disabled",
                        404: "unsupported",
                    }.get(response.status, "offline")
                )
            if method == "initialize":
                self.session = response.getheader("Mcp-Session-Id", "")
                if not self.session:
                    raise RemoteError("unsupported")
            if notify:
                return {}
            if "text/event-stream" in response.getheader("Content-Type", ""):
                for _ in range(32):
                    line = response.readline(MAX)
                    if line.startswith(b"data:"):
                        body = line[5:].strip()
                        break
                else:
                    raise RemoteError("offline")
            else:
                body = response.read(MAX)
            message = json.loads(body)
            if message.get("id") != self.request_id or "error" in message:
                raise RemoteError("unsupported")
            return message["result"]
        finally:
            conn.close()

    def _tool(self, name: str, args: dict) -> dict:
        result = self._rpc("tools/call", {"name": name, "arguments": args})
        if result.get("isError"):
            raise RemoteError("unsupported")
        if "structuredContent" in result:
            return result["structuredContent"]
        return json.loads(result["content"][0]["text"])

    def _initialize(self) -> None:
        self._rpc(
            "initialize",
            {
                "protocolVersion": date(2025, 6, 18).isoformat(),
                "capabilities": {},
                "clientInfo": {"name": "voice-record", "version": "1.0.0"},
            },
        )
        self._rpc("notifications/initialized", {})

    def _probe(self) -> None:
        if not self.session:
            self._initialize()
        info = self._tool("media_session_help", {})
        if "speakerReceive" not in info.get("tracks", {}):
            raise RemoteError("unsupported")
        self.probed = time.monotonic()

    def _close(self) -> None:
        ticket, self.media = self.media, ""
        if ticket and self.session:
            self._tool("media_session_close", {TICKET_FIELD: ticket})

    def _request(self, op: str) -> dict:
        if op == "endpoint":
            self._refresh()
            return {"cert": self.certificate, "port": self.port}
        if op == "close":
            self._close()
            return {"state": "closed"}
        if op not in ("state", "probe", "open"):
            raise RemoteError("unsupported")
        current = native()
        if not current.get("supported"):
            raise RemoteError("unsupported")
        if not current["enabled"]:
            self.session = self.media = ""
            raise RemoteError("disabled")
        if (
            op == "probe"
            or not self.session
            or time.monotonic() - self.probed > 60
        ):
            self._refresh()
            self._probe()
        if op != "open":
            return {"state": "ready"}
        self._close()
        requested = {
            "speakerReceive": True,
            "micSend": False,
            "videoReceive": False,
        }
        result = self._tool(
            "media_session_create", requested | {"ttlSeconds": 600}
        )
        caps = result["capabilities"]
        url = urlsplit(result["signalingPath"])
        if (
            caps.get("speakerReceive") is not True
            or caps.get("micSend")
            or caps.get("videoReceive")
            or url.path != MEDIA
            or url.scheme
            or url.netloc
            or url.fragment
            or not result["token"]
            or parse_qs(url.query) != {"media_session": [result["token"]]}
        ):
            raise RemoteError("unsupported")
        self.media = result["token"]
        return {
            "state": "ready",
            "path": result["signalingPath"],
            "port": self.port,
            "cert": self.certificate,
        }

    def request(self, op: str) -> dict:
        """Returns a sanitized response to a single fixed-purpose operation."""
        try:
            return self._request(op)
        except RemoteError as error:
            self.session = ""
            return {"state": str(error)}
        except (KeyError, IndexError, TypeError, ValueError, AttributeError):
            self.session = ""
            return {"state": "unsupported"}
        except (OSError, http.client.HTTPException):
            self.session = ""
            return {"state": "offline"}


def dispatch(path: str, command: dict, timeout: float = 5) -> dict:
    """Exchanges a bounded JSON request and response over a private socket."""
    with socket.socket(socket.AF_UNIX) as conn:
        conn.settimeout(timeout)
        conn.connect(path)
        conn.sendall(json.dumps(command).encode() + b"\n")
        with conn.makefile("rb") as file:
            return json.loads(file.readline(MAX))


def _watch(changed: threading.Event) -> None:
    while True:
        http_conn = Local("localhost", timeout=65)
        try:
            http_conn.request("GET", "/v1/events")
            reply = http_conn.getresponse()
            if reply.status == 200:
                while line := reply.readline(MAX):
                    if b"mcp" in line:
                        changed.set()
        except (OSError, http.client.HTTPException):
            pass
        finally:
            http_conn.close()
        time.sleep(3)


def _identity() -> tuple[int, int]:
    from shared import lifecycle

    return lifecycle.service_identity("voice-record")


def serve() -> None:
    """Restricts the local socket to the assigned service UID."""
    service_pid, service_uid = _identity()
    auth = Authority()
    threading.Thread(target=_watch, args=(auth.changed,), daemon=True).start()

    class Handler(socketserver.StreamRequestHandler):
        def handle(self) -> None:
            self.connection.settimeout(3)
            peer = self.connection.getsockopt(
                socket.SOL_SOCKET, socket.SO_PEERCRED, 12
            )
            if struct.unpack("3i", peer)[:2] != (service_pid, service_uid):
                return
            try:
                op = json.loads(self.rfile.readline(128)).get("op")
                if op == "storage":
                    from shared import quota

                    result = {
                        "bytes": quota.overhead(Path(HELPER).parent / "usage")
                    }
                elif op == "events":
                    result = {"changed": auth.changed.is_set()}
                    auth.changed.clear()
                else:
                    result = auth.request(op)
                self.wfile.write(json.dumps(result).encode() + b"\n")
            except (OSError, ValueError, AttributeError, TypeError, KeyError):
                return

    # RuntimeDirectory is root-owned and exclusive to this unit.
    with socketserver.UnixStreamServer(HELPER, Handler) as server:
        os.chmod(HELPER, 0o600)
        os.chown(HELPER, service_uid, -1)
        server.serve_forever()


if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    serve()
