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
            stream.write_message = mock.AsyncMock()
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
                packet = stream.write_message.await_args.args[0]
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
        access.sessions[sid][1] -= 901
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
