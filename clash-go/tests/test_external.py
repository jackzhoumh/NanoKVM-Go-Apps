"""Isolated controller tests. No real clients, subscriptions or identities."""

import asyncio
import os
from pathlib import Path
import secrets
import ssl
import tempfile
import time
import unittest
from unittest import mock
from urllib.parse import quote, urlencode

import lab
from modules import codec, core, dashboard, engine, network
from test_policy import source

try:
    from tornado.httpclient import AsyncHTTPClient, HTTPRequest
    from tornado.websocket import websocket_connect
    from modules import permissions, server
except ImportError:
    server = None


@unittest.skipIf(server is None, "需要 Tornado")
class ExternalTest(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        self.fixture = lab.Lab(root, os.environ.get("CLASH_TEST_CORE"))
        self.addCleanup(self.fixture.close)
        self.fixture.vault.save(
            self.fixture.vault.load() | {"revision": 1, "sources": [source()]}
        )
        app = engine.Engine(
            self.fixture.vault, self.fixture.control, self.fixture.operations
        )
        self.app = app
        self.mgr = server.Manager(
            app,
            {"address": network.LOCAL, "network": network.LOCAL + "/32"},
            "test",
        )
        self.addCleanup(self.mgr.pool.shutdown)
        self.ctrl = self.mgr.external
        self.addCleanup(self.ctrl.stop)
        self.sid, _ = self.mgr.access.pair(self.mgr.access.issue())
        self.tls = lab.certificate(root)
        self.pem = (root / "tls").read_bytes()
        await self.ctrl.start(self.tls, self.pem)
        self.ssl = ssl.create_default_context(cafile=str(root / "tls"))
        self.client = AsyncHTTPClient(force_instance=True)
        self.addCleanup(self.client.close)
        self.cfg = permissions.defaults() | {
            "clients": [network.LOCAL],
            "private": True,
            "port": next(
                p
                for p in (lab.free_port() for _ in range(100))
                if not permissions.webport.Selection({}, set()).reason(p)
            ),
        }
        self.origin = permissions.ORIGIN

    async def local(self, verb, **data):
        return await self.ctrl.local(
            verb, dict(data, generation=self.ctrl.grant.generation), self.sid
        )

    async def activate(self, **updates):
        view = await self.local("draft", config=self.cfg | updates)
        self.assertTrue(view["waiting"])
        review = await self.local("review")
        command = {
            "reviewId": review["reviewId"],
            "generation": review["generation"],
        }
        with self.assertRaises(codec.Rejected):
            await self.ctrl.local("approve", command, self.sid)
        await self.ctrl.local("approve", command, "screen")
        self.key = (await self.local("claim"))["key"]
        with self.assertRaises(codec.Rejected):
            await self.local("claim")
        self.url = self.ctrl.status()["address"]

    async def fetch(self, path="/version", method="GET", body=None, **fields):
        headers = {"Origin": self.origin, "Content-Type": "application/json"}
        headers["Authorization"] = "Bearer " + self.key
        headers.update(fields)
        return await self.client.fetch(
            self.url + path,
            method=method,
            headers=headers,
            ssl_options=self.ssl,
            body=codec.encode(body) if body is not None else None,
            raise_error=False,
            request_timeout=12,
        )

    async def test_scope(self):
        self.assertFalse(self.ctrl.listener)
        for other in (
            "*",
            "null",
            "https://bad.example/a",
            "http://foo.example",
        ):
            with self.assertRaises(ValueError):
                await self.local(
                    "draft", config=self.cfg | {"origins": [other]}
                )
        with self.assertRaises(ValueError):
            await self.local(
                "draft", config=self.cfg | {"clients": [network.LOCAL + "/8"]}
            )
        with self.assertRaises(ValueError):
            await self.local("draft", config=self.cfg | {"port": 19372})
        await self.activate()
        self.assertFalse(self.ctrl.grant.path.exists())
        self.assertEqual((await self.fetch()).code, 200)
        self.assertEqual(
            (await self.fetch(Origin="https://untrusted.example")).code, 403
        )
        self.assertEqual((await self.fetch(Authorization="")).code, 401)
        self.assertEqual(
            (
                await self.fetch(
                    "/version?" + urlencode([("token", secrets.token_hex(6))])
                )
            ).code,
            403,
        )
        for path in (
            "/",
            "/panel/",
            "/api/v1/status",
            "/restart",
            "/dns/query",
            "/upgrade",
        ):
            self.assertEqual((await self.fetch(path)).code, 404)
        pre = await self.fetch(
            "/configs",
            "OPTIONS",
            **{
                "Authorization": "",
                "Access-Control-Request-Method": "PATCH",
                "Access-Control-Request-Headers": "authorization,content-type",
                "Access-Control-Request-Private-Network": "true",
            }
        )
        self.assertEqual(pre.code, 204)
        self.assertEqual(
            pre.headers["Access-Control-Allow-Origin"], self.origin
        )
        self.assertEqual(
            pre.headers["Access-Control-Allow-Private-Network"], "true"
        )
        self.assertNotIn("Access-Control-Allow-Credentials", pre.headers)
        self.assertFalse(self.mgr.life.pages)
        await self.local("rotate")
        self.assertEqual((await self.fetch()).code, 401)
        await self.local("revoke")
        self.assertIsNone(self.ctrl.listener)

    async def test_timed_grant_and_reinstall(self):
        await self.activate(duration="day")
        g = self.ctrl.grant
        self.assertNotIn(self.key.encode(), g.path.read_bytes())
        restored = permissions.Grant(self.mgr)
        restored.restore()
        self.assertTrue(restored.accepts(self.key))
        with mock.patch.object(time, "time", return_value=g.record["end"] + 1):
            self.ctrl.watch()
        self.assertFalse(g.path.exists())
        self.assertFalse(g.valid())
        await self.activate(duration="forever")
        self.app.vault.revoke()
        self.assertFalse(g.path.exists())

    async def test_websocket_revocation(self):
        await self.activate()
        readers = []
        for name in ("traffic", "connections", "memory", "logs"):
            query = urlencode([("token", self.key)])
            target = (
                self.url.replace("https:", "wss:") + "/" + name + "?" + query
            )
            ws = await websocket_connect(
                HTTPRequest(
                    target,
                    headers={"Origin": self.origin},
                    ssl_options=self.ssl,
                )
            )
            self.addCleanup(ws.close)
            readers.append(ws)
        self.assertNotIn("logs", self.ctrl.watch())
        self.assertFalse(self.mgr.life.pages)
        await self.ctrl.push(
            {
                "traffic": {"up": 9, "down": 7},
                "logs": [{"type": "info"}],
                "connections": None,
                "memory": None,
            }
        )
        self.assertEqual(
            codec.decode(
                (await asyncio.wait_for(readers[0].read_message(), 2)).encode()
            )["up"],
            9,
        )
        await self.local("revoke")
        self.assertIsNone(await asyncio.wait_for(readers[3].read_message(), 2))
        self.assertFalse(self.ctrl.sockets)

    async def test_actions_and_redaction(self):
        await self.activate()
        a = self.app
        group = next(iter(a.policy["labels"]))
        a.live = {group: {"members": ["DIRECT", "REJECT"], "now": "DIRECT"}}
        a.ctrl = mock.Mock()
        a.ctrl.current.return_value = "DIRECT"
        a.ctrl.delay.return_value = 32
        conn = "abcd1234-" + "aaab-" * 3 + "0123456789ab"
        a.ctrl.connections.return_value = {
            "rows": [
                {
                    "id": conn,
                    "host": "target.example",
                    "sourceIP": network.LOCAL,
                    "rulePayload": "example",
                    "upload": 4,
                    "download": 6,
                    "rule": "Match",
                    "chains": [group],
                }
            ],
            "count": 1,
            "limited": False,
            "upload": 4,
            "download": 6,
        }
        self.assertNotIn(
            b"target.example", (await self.fetch("/connections")).body
        )
        self.assertNotIn(b"work.example", (await self.fetch("/rules")).body)
        for path, method, body in (
            ("/connections", "DELETE", None),
            ("/connections/" + conn, "DELETE", None),
            ("/proxies/test", "PUT", {"name": "REJECT"}),
            ("/rules/disable", "PATCH", {}),
            ("/configs", "PATCH", {"mode": "direct"}),
            ("/proxies/test/delay", "GET", None),
        ):
            self.assertEqual((await self.fetch(path, method, body)).code, 403)
        self.assertFalse(a.ctrl.disconnect.called)
        rights = [k for k in permissions.DEFAULT_READ if k != "names"] + [
            "host"
        ]
        await self.activate(write=list(permissions.WRITE), read=rights)
        data = codec.decode((await self.fetch("/connections")).body)
        self.assertEqual(
            data["connections"][0]["metadata"]["host"], "target.example"
        )
        self.assertFalse(data["connections"][0]["metadata"]["sourceIP"])
        self.assertEqual(
            (await self.fetch("/connections/" + conn, "DELETE")).code, 204
        )
        self.assertEqual((await self.fetch("/connections", "DELETE")).code, 204)
        self.assertEqual(a.ctrl.disconnect.call_count, 2)
        self.assertEqual(
            (
                await self.fetch(
                    "/configs", "PATCH", {"mode": "rule", "tun": {}}
                )
            ).code,
            400,
        )
        name = dashboard.names_for(a, False)[group]
        base = "/proxies/" + quote(name, safe="")
        target = "https://example.org/ok"
        delay = base + "/delay?" + urlencode({"url": target})
        self.assertEqual((await self.fetch(delay)).code, 400)
        a.state["checks"] = [target]
        self.assertEqual((await self.fetch(delay)).code, 200)
        self.assertEqual(
            (await self.fetch(base, "PUT", {"name": "REJECT"})).code, 204
        )
        self.assertEqual(a.live[group]["now"], "REJECT")

    @unittest.skipUnless(os.getenv("CLASH_TEST_CORE"), "需要本地测试内核")
    async def test_mihomo(self):
        await self.activate(write=list(permissions.WRITE))
        a = self.app
        with mock.patch.object(network, "interfaces", return_value=[]):
            args = {
                "kind": "network",
                "baseRevision": 1,
                "scopes": {"local": {"ports": {"mixed": lab.free_port()}}},
            }
            plan = await self.mgr.call(a.preview, args, "test")
            await self.mgr.call(a.apply, plan["planId"], args, "test")
            group = next(iter(a.policy["labels"]))
            name = dashboard.names_for(a)[group]
            self.assertEqual(
                (
                    await self.fetch(
                        "/proxies/" + quote(name, safe=""),
                        "PUT",
                        {"name": "REJECT"},
                    )
                ).code,
                204,
            )
            self.assertEqual(a.ctrl.current(group), "REJECT")
            rows = codec.decode((await self.fetch("/rules")).body)["rules"]
            first = next(key for key, r in rows.items() if r["index"] == 0)
            self.assertEqual(
                (
                    await self.fetch("/rules/disable", "PATCH", {first: True})
                ).code,
                204,
            )
            self.assertEqual(len(a.ctrl.rules()), 1)
            self.assertEqual(
                (
                    await self.fetch("/rules/disable", "PATCH", {first: False})
                ).code,
                409,
            )
            rows = codec.decode((await self.fetch("/rules")).body)["rules"]
            off = next(key for key, r in rows.items() if r["extra"]["disabled"])
            self.assertEqual(
                (
                    await self.fetch("/rules/disable", "PATCH", {off: False})
                ).code,
                204,
            )
            self.assertEqual(len(a.ctrl.rules()), 2)
            self.assertEqual(
                (
                    await self.fetch("/configs", "PATCH", {"mode": "direct"})
                ).code,
                204,
            )
            self.assertEqual(a.state["mode"], "direct")
            self.assertEqual(
                (await self.fetch("/connections", "DELETE")).code, 204
            )

    async def test_reduce_expand_and_remove_origin(self):
        extra = "https://alternate.example"
        await self.activate(origins=[self.origin, extra], write=["mode"])
        old = self.key
        g = self.ctrl.grant
        await self.local("draft", config=dict(g.config, write=[]))
        self.assertTrue(g.accepts(old))
        self.assertFalse(g.pending)
        await self.local("draft", config=dict(g.config, write=["mode"]))
        self.assertFalse(g.config["write"])
        pending = await self.local("review")
        self.assertEqual(pending["draft"]["write"], ["mode"])
        await self.ctrl.local("reject", pending, "screen")
        await self.local("draft", config=dict(g.config, origins=[self.origin]))
        self.assertFalse(g.accepts(old))
        self.key = (await self.local("claim"))["key"]
        self.assertEqual((await self.fetch(Origin=extra)).code, 403)
        self.assertEqual((await self.fetch()).code, 200)
        self.mgr.fingerprint = "changed"
        self.ctrl.watch()
        self.assertIsNone(self.ctrl.listener)

    async def test_pending_session_and_revision(self):
        g = self.ctrl.grant
        await self.local("draft", config=self.cfg)
        p = await self.local("review")
        self.app.state["revision"] += 1
        with self.assertRaises(codec.Rejected):
            await self.ctrl.local("approve", p, "screen")
        self.assertFalse(g.record)
        await self.local("draft", config=self.cfg)
        g.pending["until"] = time.monotonic() - 1
        self.assertFalse(self.ctrl.status()["waiting"])

    async def test_provider_details_opt_in(self):
        a = self.app
        src = source(text="""proxies:
- {name: 测试节点, type: socks5, server: source.example, port: 8118}
rules: [ "MATCH,DIRECT" ]
""")
        src["usage"] = {"upload": 3, "download": 50, "total": 70}
        src["usageAt"] = 1
        a.state["sources"] = [src]
        a.policy = core.compile_state(a.state)
        await self.activate()
        path = "/providers/proxies"
        self.assertNotIn(b"subscriptionInfo", (await self.fetch(path)).body)
        await self.activate(read=permissions.DEFAULT_READ + ["package"])
        result = await self.fetch(path)
        record = next(iter(codec.decode(result.body)["providers"].values()))
        self.assertEqual(
            record["subscriptionInfo"],
            {"Upload": 3, "Download": 50, "Total": 70},
        )
        self.assertNotIn(b"source.example", result.body)
        src["usage"] = {"used": 53, "total": 70}
        self.assertNotIn(b"subscriptionInfo", (await self.fetch(path)).body)

    async def test_approval_guard_and_persistent_revoke(self):
        await self.activate(duration="month")
        g = self.ctrl.grant
        self.assertTrue(g.path.exists())
        with mock.patch.object(
            permissions.time, "time", return_value=g.wall - 10
        ):
            self.ctrl.watch()
        self.assertFalse(g.path.exists())
        self.assertFalse(self.ctrl.listener)
        self.assertFalse(g.valid())

    async def test_separate_private_controller_blocks(self):
        await self.activate(private=False)
        self.assertEqual((await self.fetch()).code, 403)
        self.assertNotIn("Set-Cookie", (await self.fetch()).headers)
