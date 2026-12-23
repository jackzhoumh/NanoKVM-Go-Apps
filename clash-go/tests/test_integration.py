"""Real libcurl, encrypted transport, optional official assets and engine fixtures."""

import contextlib
import hashlib
import http.server
import json
import os
import secrets
import subprocess
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

import lab
from modules import core, geodata, media, network, store, transfer, usage
from test_policy import source


class _Target(http.server.BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def _answer(self, status, raw):
        self.send_response(status)
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def do_GET(self):
        self._answer(
            200,
            self.server.objects.get(
                self.path, b'{"title":"YouTube","GL":"ZZ"}'
            ),
        )

    def do_HEAD(self):
        self.send_response(200)
        self.send_header("Content-Length", str(4 << 20))
        self.send_header(
            "Subscription-Userinfo", "upload=1; download=2; total=9"
        )
        self.end_headers()

    def do_PUT(self):
        if (
            self.path in self.server.objects
            or self.headers.get("If-None-Match") != "*"
        ):
            self._answer(412, b"")
            return
        self.server.objects[self.path] = self.rfile.read(
            int(self.headers["Content-Length"])
        )
        self._answer(201, b"")

    def do_PROPFIND(self):
        self.rfile.read(int(self.headers["Content-Length"]))
        if self.headers.get("Depth") != "1":
            self._answer(403, b"")
            return
        rows = ['<D:multistatus xmlns:D="DAV:">']
        for name, body in self.server.objects.items():
            rows.append(
                f"<D:response><D:href>{name}</D:href><D:propstat><D:prop>"
                f"<D:getcontentlength>{len(body)}</D:getcontentlength></D:prop>"
                "<D:status>HTTP/1.1 200 OK</D:status></D:propstat></D:response>"
            )
        rows.append("</D:multistatus>")
        self._answer(207, "".join(rows).encode())


class TransportTest(unittest.TestCase):
    def test_only_paced_local_version_check_uses_supervisor_clock(self):
        with (
            mock.patch.dict("sys.modules", {"pycurl": None}),
            mock.patch.object(
                subprocess, "check_output", return_value=b"protocols: https"
            ) as command,
        ):
            self.assertEqual(transfer.backend(), "curl")
            self.assertEqual(command.call_args.kwargs["timeout"], 3)
            self.assertEqual(transfer.backend(paced=True), "curl")
            self.assertIsNone(command.call_args.kwargs["timeout"])
            self.assertEqual(
                command.call_args.args[0], ["/usr/bin/curl", "--disable", "--version"]
            )

    """Uses the actual TLS stack with a private test CA, both libcurl paths."""

    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name)
        self.server = http.server.ThreadingHTTPServer(
            (network.LOCAL, 0), _Target
        )
        self.server.objects = {}
        tls = lab.certificate(self.path)
        self.server.socket = tls.wrap_socket(
            self.server.socket, server_side=True
        )
        self.addCleanup(self.server.server_close)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.addCleanup(self.server.shutdown)
        self.url = f"https://{network.LOCAL}:{self.server.server_port}/fixture"

    @contextlib.contextmanager
    def local(self, backend):
        ca = str(self.path / "tls")
        start = subprocess.Popen

        def launch(args, **kwargs):
            if args[0] == "/usr/bin/curl":
                args = [*args[:2], "--cacert", ca, *args[2:]]
            return start(args, **kwargs)

        def resolve(host, port):
            self.assertEqual(host, network.LOCAL)
            return f"{host}:{port}:{host}"

        with contextlib.ExitStack() as stack:
            stack.enter_context(
                mock.patch.object(transfer, "backend", return_value=backend)
            )
            stack.enter_context(
                mock.patch.object(transfer, "_pin", side_effect=resolve)
            )
            if backend == "curl":
                stack.enter_context(
                    mock.patch.object(subprocess, "Popen", side_effect=launch)
                )
            else:
                try:
                    import pycurl
                except ImportError:
                    self.skipTest("缺少可选 PycURL")
                old = pycurl.Curl

                def handle():
                    result = old()
                    result.setopt(pycurl.CAINFO, ca)
                    return result

                stack.enter_context(
                    mock.patch.object(pycurl, "Curl", side_effect=handle)
                )
            yield

    def _exercise(self, backend):
        with self.local(backend):
            api = {"url": self.url, "headers": {}, "format": "auto"}
            self.assertEqual(usage.query(api, None)["total"], 9)
            self.assertEqual(api["format"], "head")
            api["format"] = "jms"
            self.server.objects["/fixture"] = (
                b'{"monthly_bw_limit_b":9000,"bw_counter_b":500,'
                b'"bw_reset_day_of_month":22}'
            )
            self.assertEqual(usage.query(api, None)["used"], 500)
            self.server.objects.pop("/fixture")
            cfg = {"collection": self.url}
            raw = secrets.token_bytes(8192)
            name = transfer.remote(cfg, raw)
            self.assertEqual(
                transfer.dav_versions(cfg),
                [{"version": name, "bytes": len(raw)}],
            )
            self.assertEqual(transfer.remote({**cfg, "version": name}), raw)

    def test_curl(self):
        self._exercise("curl")

    def test_pycurl(self):
        self._exercise("PycURL")

    @unittest.skipUnless(os.getenv("CLASH_TEST_CORE"), "需要真实测试内核")
    def test_private_probe(self):
        fixture = lab.Lab(self.path, os.environ["CLASH_TEST_CORE"])
        self.addCleanup(fixture.close)
        cfg = core.compile_state({**store.empty(), "sources": [source()]})[
            "config"
        ]
        group = cfg["proxy-groups"][0]["name"]
        scopes = {"local": {"ports": {"mixed": lab.free_port()}}}
        channel = media.attach(
            cfg, {"members": ["DIRECT", "REJECT"], "port": lab.free_port()}
        )
        fixture.operations("apply", scopes=scopes, config=cfg, channel=channel)
        ctrl = fixture.control
        ctrl.verify(cfg, network.build(scopes, []), {})
        ctrl.select(group, "REJECT")
        for backend in ("curl", "PycURL"):
            with self.local(backend):
                ctrl.select(media.SELECTOR, "DIRECT")
                code, _, data = transfer.request(
                    self.url, proxy=channel, single=True
                )
                self.assertEqual(
                    media.classify("youtube", code, data, ["ZZ"])["state"],
                    "available",
                )
                self.assertEqual(ctrl.current(group), "REJECT")
                ctrl.select(media.SELECTOR, "REJECT")
                error = ValueError
                if backend == "PycURL":
                    import pycurl

                    error = pycurl.error
                with self.assertRaises(error):
                    transfer.request(self.url, proxy=channel, single=True)
                self.assertEqual(ctrl.current(group), "REJECT")
        for streamed in (False, True):
            self.assertIsNotNone(ctrl.connections(streamed)["count"])


@unittest.skipUnless(
    os.getenv("CLASH_TEST_DATA") and os.getenv("CLASH_TEST_CORE"),
    "需要独立测试资源目录和内核",
)
class EngineResourceTest(unittest.TestCase):
    """Uses verified local copies. Never fetches from inside a test."""

    def test_mrs_and_geodata(self):
        home = Path(os.environ["CLASH_TEST_DATA"])
        for fmt, file in (
            ("geoip", "geoip-lite.dat"),
            ("mmdb", "country-lite.mmdb"),
        ):
            with tempfile.TemporaryDirectory() as directory:
                root = Path(directory)
                vault = store.Store(root, secrets.token_bytes(32))
                data = store.empty()
                url = "https://lab.example/github.mrs"
                for kind, leaf in (
                    (fmt, file),
                    ("geosite", "geosite-lite.dat"),
                    ("mrs", "example.mrs"),
                ):
                    blob = (home / leaf).read_bytes()
                    geodata.stage(
                        data,
                        {
                            "format": kind,
                            "binary": blob,
                            "url": url if kind == "mrs" else "",
                            "expected": hashlib.sha256(blob).hexdigest(),
                        },
                        vault,
                    )
                for ref in data["geo"].values():
                    (root / ref["leaf"]).write_bytes(
                        geodata.content(vault, ref)
                    )
                item = source()
                item["body"] = json.dumps(
                    {
                        "proxy-groups": [
                            {
                                "name": "pool",
                                "type": "select",
                                "proxies": ["DIRECT", "REJECT"],
                            }
                        ],
                        "rule-providers": {
                            "list": {
                                "type": "http",
                                "format": "mrs",
                                "behavior": "domain",
                                "url": url,
                            }
                        },
                        "rules": [
                            "RULE-SET,list,pool",
                            "GEOIP,CN,pool",
                            "GEOSITE,GITHUB,pool",
                            "MATCH,pool",
                        ],
                    }
                )
                cfg = core.compile_state({**data, "sources": [item]})["config"]
                self.assertNotIn(url, json.dumps(cfg))
                (root / "config.yaml").write_text(json.dumps(cfg))
                result = subprocess.run(
                    [
                        os.environ["CLASH_TEST_CORE"],
                        "-t",
                        "-d",
                        directory,
                        "-f",
                        str(root / "config.yaml"),
                    ],
                    env={},
                    timeout=12,
                    capture_output=True,
                    check=False,
                )
                self.assertEqual(result.returncode, 0, result.stdout[-250:])
