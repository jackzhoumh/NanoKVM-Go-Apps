"""Real HTTPS requests to a disposable loopback Tornado server."""

import asyncio
import secrets
import ssl
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

import lab
from modules import codec, engine, network
from shared import webport

try:
    import tornado.httpclient

    from modules import server
except ImportError:
    server = None


@unittest.skipIf(server is None, "系统未提供 Tornado")
class SessionTest(unittest.IsolatedAsyncioTestCase):
    """Verifies origin, cookie security, revision binding and idempotency."""

    async def asyncSetUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        directory = Path(temp.name)
        fixture = lab.Lab(directory)
        app = engine.Engine(fixture.vault, fixture.control, fixture.operations)
        port = lab.free_port()
        self.origin = "https://" + network.LOCAL + ":" + str(port)
        self.mgr = server.Manager(
            app,
            {"address": network.LOCAL, "network": network.LOCAL + "/32"},
            "test",
        )
        self.addCleanup(self.mgr.pool.shutdown)
        self.mgr.origin = self.origin
        listener = server.tornado.httpserver.HTTPServer(
            server.application(self.mgr), ssl_options=lab.certificate(directory)
        )
        listener.listen(port, address=network.LOCAL)
        self.addCleanup(listener.stop)
        self.addAsyncCleanup(listener.close_all_connections)
        self.tls = ssl.create_default_context(cafile=str(directory / "tls"))
        self.client = tornado.httpclient.AsyncHTTPClient(force_instance=True)
        self.addCleanup(self.client.close)
        self.fields = {
            "Origin": self.origin,
            "Content-Type": "application/json",
        }

    async def fetch(self, path, data=None, extra=None):
        return await self.client.fetch(
            self.origin + "/api/v1/" + path,
            headers={**self.fields, **(extra or {})},
            ssl_options=self.tls,
            method="POST" if data is not None else "GET",
            body=codec.encode(data) if data is not None else None,
            request_timeout=4,
            raise_error=False,
        )

    async def login(self):
        code = self.mgr.access.issue()
        result = await self.fetch("pair", {"code": code})
        self.assertEqual(result.code, 200)
        flags = result.headers["Set-Cookie"]
        for key in ("Secure", "HttpOnly", "SameSite=Strict"):
            self.assertIn(key, flags)
        self.fields["Cookie"] = flags.split(";")[0]
        self.fields["X-Clash-Proof"] = codec.decode(result.body)["proof"]
        self.assertEqual((await self.fetch("pair", {"code": code})).code, 403)

    async def test_invalid_stop_does_not_drain_or_disconnect(self):
        await self.login()
        life = self.mgr.life
        req = dict(
            confirm=True,
            serviceInstance=life.instance_id,
            requestId="test-stop-order",
            baseRevision=0,
        )
        for change, expected in (
            ({"confirm": False}, 400),
            ({"serviceInstance": ""}, 409),
            ({"requestId": "bad"}, 400),
            ({"baseRevision": 1}, 409),
        ):
            response = await self.fetch("stop", req | change)
            self.assertEqual(response.code, expected)
            self.assertFalse(life.closing)
            self.assertFalse(self.mgr.stop.is_set())
        life.attach(1, "setup")
        self.assertEqual((await self.fetch("stop", req)).code, 409)
        life.detach(1)
        self.assertEqual((await self.fetch("status")).code, 200)
        with mock.patch.object(
            self.mgr.app, "ops", return_value={"staged": False}
        ):
            self.assertEqual((await self.fetch("stop", req)).code, 202)
        self.assertEqual(life.quit_phase, "draining")
        self.assertTrue(self.mgr.stop.is_set())

    async def test_three_cold_starts_release_https_and_invalidate_session(self):
        """Run real serve loops, substituting only device probes and ops."""
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        fixture = lab.Lab(root)
        self.addCleanup(fixture.close)
        lab.certificate(root)
        cert = root / "tls.crt"
        (root / "tls").rename(cert)
        (root / "material").rename(root / "tls.key")
        self.tls = ssl.create_default_context(cafile=str(cert))
        host = network.LOCAL
        (root / "policy.json").write_bytes(
            codec.encode({"address": host, "network": host + "/32"})
        )
        port = webport.Selection({}, set()).next_free(54801)
        self.assertIsNotNone(port)
        self.enterContext(
            mock.patch.object(server.core, "LOCAL", str(root / "control.sock"))
        )
        self.enterContext(
            mock.patch.object(network, "valid_management", return_value=True)
        )
        self.enterContext(
            mock.patch.object(asyncio.get_running_loop(), "add_signal_handler")
        )

        def ops(action, **data):
            if action == "webport":
                if data["request"]["op"] == "load":
                    return {
                        "preferredPort": port,
                        "reserved": [],
                        "revision": 0,
                    }
                return {"shortcut": False}
            if action == "prepare-quit":
                return {"staged": False}
            return fixture.operations(action, **data)

        manager = server.Manager
        opened = asyncio.Event()

        def create(*args):
            self.mgr = manager(*args)
            self.mgr.startup.runner = mock.AsyncMock()
            opened.set()
            return self.mgr

        self.enterContext(mock.patch.object(server, "Manager", create))
        seen = set()
        for _ in range(3):
            opened.clear()
            app = engine.Engine(fixture.vault, fixture.control, ops)
            task = asyncio.create_task(server.serve(app, root))
            try:
                async with asyncio.timeout(15):
                    await opened.wait()
                    while not self.mgr.origin:
                        if task.done():
                            await task
                        await asyncio.sleep(0.02)
                self.assertEqual(app.web.active, port)
                self.origin = self.fields["Origin"] = self.mgr.origin
                self.assertEqual((await self.fetch("status")).code, 403)
                await self.login()
                state = codec.decode((await self.fetch("status")).body)
                instance = state["serviceInstance"]
                self.assertNotIn(instance, seen)
                seen.add(instance)
                req = {
                    "serviceInstance": instance,
                    "confirm": True,
                    "requestId": secrets.token_hex(12),
                    "baseRevision": state["activeRevision"],
                }
                self.assertEqual((await self.fetch("stop", req)).code, 202)
                await asyncio.wait_for(task, 8)
                self.assertFalse(self.mgr.access.sessions)
                self.assertIsNone(app.web.active)
            finally:
                if not task.done():
                    task.cancel()
                    await asyncio.gather(task, return_exceptions=True)

    async def test_web_retry_after_temporary_publication_error(self):
        mgr = self.mgr
        mgr.origin = ""
        mgr.app.web.active = None
        secure = mock.Mock()
        cert = mock.Mock()
        with (
            mock.patch.object(mgr.app.web, "listen", side_effect=OSError()),
            mock.patch.object(mgr.external, "start") as external,
        ):
            self.assertFalse(await server._listen(mgr, secure, cert))
            self.assertTrue(mgr.snapshot["webError"])
            self.assertFalse(mgr.snapshot["address"])
            external.assert_not_called()
        mgr.app.web.active = lab.free_port()
        with (
            mock.patch.object(mgr.app.web, "listen", return_value={"test": 1}),
            mock.patch.object(mgr.external, "start") as external,
        ):
            self.assertTrue(await server._listen(mgr, secure, cert))
            self.assertFalse(mgr.snapshot["webError"])
            self.assertTrue(mgr.origin.endswith(":" + str(mgr.app.web.active)))
            external.assert_awaited_once()

    async def test_storage_poll_does_not_rebuild_business_status(self):
        await self.login()
        with mock.patch.object(self.mgr.app, "status") as build:
            self.assertEqual((await self.fetch("storage")).code, 200)
        build.assert_not_called()

    async def test_diagnostics_only_reads_the_lightweight_summary(self):
        self.assertEqual((await self.fetch("diagnostics")).code, 403)
        await self.login()
        app = self.mgr.app
        app.live = {"group": {}}
        app.scopes = {"usb": {"path": "direct"}}
        with (
            mock.patch.object(app, "status") as status,
            mock.patch.object(app.ctrl, "connections") as connections,
            mock.patch.object(
                app, "ops", return_value={"usb": {"download": 7, "upload": 1}}
            ) as ops,
            mock.patch.object(server.packages, "probe") as full,
            mock.patch.object(
                server.packages.dependencies, "inventory", return_value={}
            ) as inventory,
        ):
            for route in (
                "connections",
                "diagnostics/connections",
                "diagnostics/resources",
                "diagnostics/report",
            ):
                self.assertEqual((await self.fetch(route)).code, 404)
            info = codec.decode((await self.fetch("diagnostics")).body)
            self.assertEqual(set(info), {"directTraffic", "export", "backends"})
            self.assertEqual(info["directTraffic"]["usb"]["upload"], 1)
            self.assertEqual(set(info["export"]), {"entries", "bytes", "risk"})
            self.assertEqual(
                set(info["backends"]), set(server.packages.OPTIONAL)
            )
            self.assertEqual(
                set(inventory.call_args.args[0]), set(info["backends"])
            )
            self.assertTrue(
                all(type(v) is bool for v in info["backends"].values())
            )
            self.assertEqual((await self.fetch("diagnostics/direct")).code, 200)
            ops.assert_called_once_with("direct-stats")
            status.assert_not_called()
            full.assert_not_called()
            connections.assert_not_called()

    async def test_monitor_sampling_keeps_business_snapshot(self):
        app = self.mgr.app
        app.live = {"group": {}}
        sid, _ = self.mgr.access.pair(self.mgr.access.issue())
        streams = [
            mock.Mock(sid=sid, monitor=True, summary=False) for _ in range(2)
        ]
        for stream in streams:
            stream.publish = mock.AsyncMock()
            self.mgr.streams.add(stream)
        with (
            mock.patch.object(
                asyncio, "sleep", side_effect=[None, asyncio.CancelledError]
            ),
            mock.patch.object(app, "status", wraps=app.status) as status,
            mock.patch.object(app, "maintain") as tick,
            mock.patch.object(app, "ops", return_value={"memoryKiB": 9}) as ops,
            mock.patch.object(
                app.ctrl, "connections", return_value={"count": None}
            ) as read,
        ):
            with self.assertRaises(asyncio.CancelledError):
                await self.mgr.maintain()
            tick.assert_called_once_with(1)
            status.assert_called_once()  # The maintenance update only.
            ops.assert_called_once_with("stats")
            read.assert_called_once()
            for stream in streams:
                packet = stream.publish.await_args.args[0]
                self.assertEqual(packet["memory"]["inuse"], 9 * 1024)
            ops.return_value = {}
            self.assertIsNone(self.mgr.samples.packet(app)["memory"])
            app.live = {}
            self.assertIsNone(self.mgr.samples.packet(app)["memory"])
            self.assertEqual(ops.call_count, 2)

    async def test_storage_and_log_cleanup(self):
        self.assertEqual((await self.fetch("storage")).code, 403)
        await self.login()
        self.mgr.app.logs.append("test")
        await asyncio.to_thread(self.mgr.app.budget.flush)
        usage = codec.decode((await self.fetch("storage")).body)
        self.assertEqual(usage["logFiles"], 1)
        for confirm in (False, True):
            data = {
                "requestId": secrets.token_hex(12),
                "baseRevision": 0,
                "confirm": confirm,
            }
            self.assertEqual(
                (
                    await self.fetch(
                        "logs/clear", data, {"X-Clash-Proof": "bad"}
                    )
                ).code,
                403,
            )
            res = await self.fetch("logs/clear", data)
            key = codec.decode(res.body)["jobId"]
            for _ in range(60):
                value = codec.decode((await self.fetch("jobs/" + key)).body)
                if value["stage"] != "running":
                    break
                await asyncio.sleep(0.02)
            self.assertEqual(
                value["stage"], "complete" if confirm else "failed"
            )
            self.assertEqual(bool(self.mgr.app.logs), not confirm)
        self.assertEqual(value["result"]["freedBytes"], usage["logBytes"])
        self.assertEqual(value["result"]["storage"]["logFiles"], 0)

    async def test_access(self):
        self.assertEqual((await self.fetch("status")).code, 403)
        await self.login()
        self.assertEqual((await self.fetch("status")).code, 200)
        self.assertEqual(
            (
                await self.fetch(
                    "status", extra={"Origin": "https://untrusted.example"}
                )
            ).code,
            403,
        )
        self.assertEqual((await self.fetch("configs")).code, 404)
        self.assertEqual(
            (await self.fetch("logout", {}, {"X-Clash-Proof": "invalid"})).code,
            403,
        )
        self.assertEqual((await self.fetch("logout", {})).code, 200)
        self.assertEqual((await self.fetch("status")).code, 403)

    async def test_usage_session_and_pending_requests(self):
        args = {
            "baseRevision": 0,
            "requestId": secrets.token_hex(12),
            "sourceId": secrets.token_hex(6),
        }
        route = "sources/usage"
        self.assertEqual((await self.fetch(route, args)).code, 403)
        await self.login()
        self.assertEqual(
            (await self.fetch(route, args, {"X-Clash-Proof": "bad"})).code, 403
        )
        async with self.mgr.lock:
            first = await self.fetch(route, args)
            self.assertEqual(first.code, 202)
            self.assertEqual((await self.fetch(route, args)).body, first.body)
            args["requestId"] = secrets.token_hex(12)
            self.assertEqual((await self.fetch(route, args)).code, 429)
        key = codec.decode(first.body)["jobId"]
        for _ in range(50):
            job = codec.decode((await self.fetch("jobs/" + key)).body)
            if job["stage"] != "running":
                break
            await asyncio.sleep(0.02)
        self.assertEqual(job["stage"], "failed")
        self.assertFalse(self.mgr.usage_jobs)

    async def test_attempts_and_expiry(self):
        code = self.mgr.access.issue()
        for _ in range(5):
            self.assertEqual(
                (await self.fetch("pair", {"code": "x"})).code, 403
            )
        self.assertEqual((await self.fetch("pair", {"code": code})).code, 403)
        access = self.mgr.access
        code = access.issue()
        with (
            mock.patch.object(
                time, "monotonic", return_value=time.monotonic() + 121
            ),
            self.assertRaises(tornado.web.HTTPError),
        ):
            access.pair(code)
        sid, _ = access.pair(access.issue())
        access.sessions[sid].activity -= 3601
        with self.assertRaises(tornado.web.HTTPError):
            access.validate(sid)

    async def test_job_replay(self):
        await self.login()
        data = {
            "kind": "settings",
            "mode": "direct",
            "requestId": secrets.token_hex(12),
            "baseRevision": 0,
        }
        done = await self.fetch("plans", data)
        self.assertEqual(done.code, 202)
        self.assertEqual((await self.fetch("plans", data)).body, done.body)
        self.assertEqual(
            (await self.fetch("plans", {**data, "mode": "rule"})).code, 409
        )
        key = codec.decode(done.body)["jobId"]
        for _ in range(50):
            result = codec.decode((await self.fetch("jobs/" + key)).body)
            if result["stage"] != "running":
                break
            await asyncio.sleep(0.02)
        self.assertEqual(result["stage"], "complete")
        self.assertEqual(result["result"]["mode"], "direct")
        self.assertEqual(self.mgr.app.state["mode"], "rule")
        await self.login()
        self.assertEqual((await self.fetch("jobs/" + key)).code, 404)

    async def test_payload_and_revision(self):
        self.assertEqual(
            (await self.fetch("pair", {"code": "x" * 500})).code, 413
        )
        await self.login()
        result = await self.fetch(
            "plans", {"baseRevision": 1, "requestId": secrets.token_hex(12)}
        )
        self.assertEqual(result.code, 409)

    async def test_upload_limits_and_identity(self):
        from modules import release

        await self.login()
        raw = secrets.token_bytes(2048)
        import hashlib

        doc = dict(
            release.baseline("armhf"),
            bytes=len(raw),
            sha256=hashlib.sha256(raw).hexdigest(),
        )

        def helper(action, **params):
            if action == "upgrade-status":
                return {"pending": False, "active": None}
            if action == "upgrade-offline":
                return {"assets": [doc]}
            if action == "upgrade":
                self.assertEqual(params["binary"], raw)
                return {"version": doc["version"]}
            self.assertEqual(action, "upgrade-finish")
            return {}

        with mock.patch.object(self.mgr.app, "ops", side_effect=helper) as ops:

            async def upload(data):
                return await self.client.fetch(
                    self.origin + "/api/v1/cores/file",
                    method="PUT",
                    headers={
                        **self.fields,
                        "Content-Type": "application/octet-stream",
                        "X-Clash-Request": secrets.token_hex(12),
                        "X-Clash-Revision": "0",
                    },
                    body=data,
                    ssl_options=self.tls,
                    raise_error=False,
                )

            self.assertEqual((await upload(raw[:10])).code, 413)
            accepted = await upload(raw)
            self.assertEqual(accepted.code, 202)
            key = codec.decode(accepted.body)["jobId"]
            for _ in range(50):
                task = codec.decode((await self.fetch("jobs/" + key)).body)
                if task["stage"] != "running":
                    break
                await asyncio.sleep(0.02)
            self.assertEqual(task["stage"], "complete")
            ops.assert_any_call(
                "upgrade", binary=raw, size=len(raw), version=doc["version"]
            )
            ops.assert_called_with("upgrade-finish", commit=True)
