"""Read-only system data for the private AI Dashboard service."""

from __future__ import annotations

import ipaddress
import json
import os
import socket
import stat
import struct
import sys
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    import ssl


PANEL = "/run/ai-dashboard/panel.sock"
HELPER = "/run/ai-dashboard-info/control.sock"
CERT = Path("/etc/kvm/server.crt")
LOOPBACK = str(ipaddress.IPv4Address(0x7F000001))
MAX = 2**20


def _port() -> int:
    """Uses just the port hint from the local HTTP redirect."""
    import http.client
    from urllib.parse import urlsplit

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
    import ssl

    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    # The factory cert need not contain a loopback SAN. Use the locally
    # installed trust anchor exclusively and never follow external redirects.
    ctx.check_hostname = False
    ctx.verify_flags |= ssl.VERIFY_X509_PARTIAL_CHAIN
    ctx.load_verify_locations(cadata=public_cert)
    return ctx


def dispatch(path: str, command: dict, timeout: float = 5) -> dict:
    """Exchanges a bounded JSON request and response over a private socket."""
    with socket.socket(socket.AF_UNIX) as conn:
        conn.settimeout(timeout)
        conn.connect(path)
        conn.sendall(json.dumps(command).encode() + b"\n")
        with conn.makefile("rb") as file:
            return json.loads(file.readline(MAX))


def hold(kind: str) -> socket.socket:
    """Opens a private lifetime connection. Caller closes it on exit."""
    from shared import lifecycle

    return lifecycle.hold(PANEL, kind)


def _identity() -> tuple[int, int]:
    from shared import lifecycle

    return lifecycle.service_identity("ai-dashboard")


def serve() -> None:
    """Restricts the local socket to the assigned service UID."""
    import socketserver

    service_pid, service_uid = _identity()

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
                        "bytes": quota.overhead(
                            Path(HELPER).parent / "ai-dashboard-usage"
                        )
                    }
                elif op == "endpoint":
                    info = CERT.lstat()
                    if (
                        info.st_uid
                        or info.st_mode & 0o022
                        or not stat.S_ISREG(info.st_mode)
                        or info.st_size > 32000
                    ):
                        return
                    public = CERT.read_text()
                    if "PRIVATE" in public or "BEGIN CERTIFICATE" not in public:
                        return
                    result = {"port": _port(), "cert": public}
                else:
                    return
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
