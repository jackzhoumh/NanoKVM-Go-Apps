"""Checks the local service boundary using isolated fixtures."""

import http.server
import json
import socketserver
import tempfile
import unittest
from pathlib import Path
from threading import Thread
from unittest import mock

from voice import firmware, server, web


class StateHandler(http.server.BaseHTTPRequestHandler):
    """Models just the two physical switch operations."""

    def log_message(self, *args):
        pass

    def _send(self):
        data = json.dumps(
            {
                "services": {
                    "mcp": {"enabled": self.server.enabled, "supported": True}
                }
            }
        ).encode()
        self.send_response(200)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        self.server.actions.append((self.command, self.path, None))
        self._send()

    def do_PUT(self):
        data = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        self.server.actions.append((self.command, self.path, data))
        self.server.enabled = data["enabled"]
        self._send()


class BoundaryTest(unittest.TestCase):
    def test_touch_enables_only_mcp_and_reads_back(self):
        with tempfile.TemporaryDirectory() as folder:
            path = str(Path(folder) / "state.sock")
            with socketserver.UnixStreamServer(path, StateHandler) as owner:
                owner.enabled = False
                owner.actions = []
                thread = Thread(target=owner.serve_forever, args=(0.04,))
                thread.start()
                try:
                    with mock.patch.object(firmware, "STATE", path):
                        self.assertFalse(firmware.native()["enabled"])
                        firmware.native(enable=True)
                        self.assertTrue(firmware.native()["enabled"])
                finally:
                    owner.shutdown()
                    thread.join()
                query = ("GET", "/v1/services", None)
                change = (
                    "PUT",
                    "/v1/services/mcp",
                    {"enabled": True, "source": "screen"},
                )
                self.assertEqual(owner.actions, [query, change, query])

    def test_web_login_rejects_disabled_authentication(self):
        login = web.Login.__new__(web.Login)
        with mock.patch.object(
            login, "_call", return_value=(200, {"code": 0})
        ) as call:
            self.assertFalse(login.check("opaque"))
            call.assert_called_once_with(web.PROFILE_ROUTE, "")

    def test_listeners_exclude_loopback_tunnels_and_public_addresses(self):
        links = []
        for iface, number in [
            ("lo", 0x7F000001),
            ("tun0", 0x0A000001),
            ("usb0", 0x0A000002),
            ("wlan0", 0x0A000003),
            ("eth0", 0x08080808),
            ("en0", 0),
        ]:
            links.append(
                {
                    "ifname": iface,
                    "addr_info": [
                        {"local": str(server.ipaddress.IPv4Address(number))}
                    ],
                }
            )
        with mock.patch.object(
            server.subprocess,
            "run",
            return_value=mock.Mock(stdout=json.dumps(links)),
        ):
            self.assertEqual(
                server.addresses(),
                [
                    links[2]["addr_info"][0]["local"],
                    links[3]["addr_info"][0]["local"],
                ],
            )

    def test_rejects_a_broken_tls_pin(self):
        with self.assertRaises(firmware.ssl.SSLError):
            firmware.trust("invalid")
