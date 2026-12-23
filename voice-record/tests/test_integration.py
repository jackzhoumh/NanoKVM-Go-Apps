"""End-to-end TLS, local MCP, real WebRTC and recorder integration."""

import asyncio
import io
import json
import os
import secrets
import struct
import unittest
import zipfile
from pathlib import Path
from unittest import mock

from tornado.httpclient import AsyncHTTPClient, HTTPRequest
from tornado.websocket import websocket_connect

from lab import Lab, wait_for
from test_recording import decode, energy, tone
from voice import (
    audio,
    engine,
    firmware,
    install,
    library,
    media,
    probe,
    server,
    web,
)


class IntegrationTest(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.lab = await self.enterAsyncContext(Lab())
        self.control = self.lab.control
        self.http = AsyncHTTPClient(force_instance=True)
        self.addCleanup(self.http.close)
        self.headers = {
            "Cookie": f"{web.SESSION_FIELD}={self.lab.proof}",
            "Origin": self.lab.url,
            "X-Voice": "1",
        }

    async def request(self, path, payload=None, headers=None):
        req = HTTPRequest(
            self.lab.url + path,
            headers=self.headers if headers is None else headers,
            method="POST" if payload is not None else "GET",
            body=None if payload is None else json.dumps(payload),
            ssl_options=self.lab.ctx.login.tls,
        )
        return await self.http.fetch(req, raise_error=False)

    async def socket(self):
        request = HTTPRequest(
            "wss://" + self.lab.host + "/live",
            headers=self.headers,
            ssl_options=self.lab.ctx.login.tls,
        )
        conn = await websocket_connect(request)
        self.addCleanup(conn.close)
        return conn

    async def test_broadcast_isolates_viewer_fields_and_invalidates(self):
        with mock.patch.object(
            self.control, "status", wraps=self.control.status
        ) as make:
            first = self.control.broadcast()
            first["inputs"]["speaker"]["mine"] = True
            second = self.control.broadcast()
            self.assertNotIn("mine", second["inputs"]["speaker"])
            self.assertEqual(make.call_count, 1)
            self.control.notify()
            self.control.broadcast()
            self.assertEqual(make.call_count, 2)

    async def test_selected_format_only_then_demand(self):
        control = self.control
        control.by_rate = {audio.RATE: {}}
        control.format_rates.clear()
        chosen = control.options["format"]
        other = "wav" if chosen != "wav" else "flac"
        keys = []
        caps = {
            1: dict(layout="mono", frameSize=0),
            2: dict(layout="stereo", frameSize=0),
        }

        async def run(specs):
            keys.extend(specs)
            return {k: {"problem": "", "caps": caps} for k in specs}

        with mock.patch.object(
            server.selftest.Checks, "batch", side_effect=run
        ):
            await server._check(control, control.startup)
        limit = engine.routing.layout_limit(control.options, chosen)
        self.assertEqual(
            set(keys), {f"{chosen}-{audio.RATE}-{limit}", "transport"}
        )
        self.assertIn(other, control.format_rates)
        self.assertEqual(
            control.startup.items[f"{other}-{audio.RATE}"], "deferred"
        )
        with mock.patch.object(probe, "profile", return_value=caps) as check:
            await control.command(
                {
                    "op": "settings",
                    "settings": control.options | {"format": other},
                }
            )
            await control.rate_job
        check.assert_called_once_with(other, audio.RATE)
        self.assertFalse(control.status()["ratePending"])

    async def test_wider_mics_require_a_new_layout_test(self):
        ctl = self.control
        fmt = ctl.options["format"]
        ctl.layout_limits[fmt, audio.RATE] = 4
        settings = ctl.options | {
            "mode": "stereo",
            "mics": [
                {"id": f"mic{i}", "channels": 0, "swap": False}
                for i in range(1, 4)
            ],
        }
        self.assertEqual(engine.routing.layout_limit(settings, fmt), 8)
        self.assertEqual(engine.routing.layout_limit(settings, "mp3"), 2)
        self.assertEqual(
            engine.routing.layout_limit(settings | {"mode": "dual"}, fmt), 2
        )
        previous = ctl.by_rate[audio.RATE][fmt]
        with mock.patch.object(probe, "profile", return_value=previous) as test:
            await ctl.command({"op": "settings", "settings": settings})
            self.assertTrue(ctl.status()["ratePending"])
            await ctl.rate_job
            test.assert_called_once_with(fmt, audio.RATE)
        self.assertFalse(ctl.status()["ratePending"])

    async def test_startup_metrics_local_only(self):
        self.assertNotIn("startupMs", self.control.status())
        self.control.startup_ms.update(profiles=25, recovery=40)
        reader = asyncio.StreamReader()
        reader.feed_data(b'{"op":"startup"}\n')
        reader.feed_eof()
        writer = mock.Mock()
        writer.drain = mock.AsyncMock()
        writer.get_extra_info.return_value.getsockopt.return_value = (
            struct.pack("3i", 1, 0, 0)
        )
        await server.panel(self.control, reader, writer)
        wire = json.loads(writer.write.call_args.args[0])
        self.assertEqual(wire, {"startupMs": {"profiles": 25, "recovery": 40}})

    async def test_session_checks_current_cookie_without_recording_status(self):
        with mock.patch.object(self.control, "status") as status:
            self.assertEqual(
                (await self.request("/api/session", headers={})).code, 401
            )
            response = await self.request("/api/session")
            self.assertEqual(response.code, 200)
            self.assertEqual(json.loads(response.body), {})
            status.assert_not_called()
        current = json.loads((await self.request("/api/status")).body)
        self.assertFalse(
            {
                "levels",
                "micArmed",
                "micLive",
                "quotaLow",
                "free",
                "requiredBytes",
            }
            & current.keys()
        )
        self.assertIn("levels", current["inputs"]["speaker"])
        self.assertIn("productLow", current["storage"])

    async def test_storage_and_confirmed_log_cleanup(self):
        budget = self.control.store.budget
        budget.event("settings")
        await asyncio.to_thread(budget.flush)
        self.assertEqual(
            (await self.request("/api/storage", headers={})).code, 401
        )
        info = json.loads((await self.request("/api/storage")).body)
        self.assertEqual(info["logFiles"], 1)
        self.assertGreater(info["logBytes"], 0)
        self.assertEqual((await self.request("/api/clearlogs", {})).code, 409)
        wrong = self.headers | {"X-Voice": ""}
        self.assertEqual(
            (
                await self.request("/api/clearlogs", {"confirm": True}, wrong)
            ).code,
            403,
        )
        result = json.loads(
            (await self.request("/api/clearlogs", {"confirm": True})).body
        )
        self.assertEqual(result["cleared"], 1)
        self.assertEqual(result["storage"]["logFiles"], 0)
        self.assertEqual(result["freedBytes"], info["logBytes"])

    async def test_web_permissions_and_initialization(self):
        self.assertEqual(self.lab.client_version, "1.0.0")
        self.assertEqual(
            (await self.request("/api/status", headers={})).code, 401
        )
        self.assertEqual(
            (
                await self.request(
                    "/api/start", {}, self.headers | {"Origin": "null"}
                )
            ).code,
            403,
        )
        self.assertEqual(
            (
                await self.request(
                    "/api/start", {}, self.headers | {"X-Voice": ""}
                )
            ).code,
            403,
        )
        self.lab.enabled = False
        self.lab.initialized = False
        self.lab.require_mfa = True
        self.control.refresh.set()
        await wait_for(lambda: self.control.state == "disabled")
        self.assertEqual((await self.request("/api/start", {})).code, 409)
        reply = await self.request("/api/enable", {})
        self.assertEqual(json.loads(reply.body)["result"], "challenge")
        self.assertFalse(self.lab.enabled)
        reply = await self.request("/api/enable", {"code": self.lab.otp})
        self.assertEqual(json.loads(reply.body)["result"], "connecting")
        await wait_for(lambda: self.control.state == "ready")
        self.assertIsNone(self.control.live)
        reply = await self.request("/api/status")
        self.assertNotIn(self.lab.proof.encode(), reply.body)
        self.assertNotIn(self.lab.credential.encode(), reply.body)
        self.lab.initialized = False
        self.control.refresh.set()
        await wait_for(lambda: self.control.state == "initialize")
        self.lab.initialized = True
        self.lab.credential = secrets.token_urlsafe()
        self.control.refresh.set()
        await wait_for(lambda: self.control.state == "ready")

    async def test_countdown_holds_until_encoded_and_reports_once(self):
        c = self.control
        c.life.attach(self, "panel")
        await c.command(
            dict(
                op="runtime",
                field="backgroundEnabled",
                enabled=False,
                runRevision=0,
            )
        )
        await c.command(
            {
                "op": "settings",
                "settings": {"format": "wav", "mode": "dual", "minutes": 10},
            }
        )
        response = await self.request("/api/start", {"duration": 3})
        self.assertEqual(response.code, 200)
        c.life.detach(self)
        self.assertTrue(c.keep_running)
        live = c.live
        await asyncio.wait_for(c.job, 9)
        self.assertFalse(c.keep_running)
        self.assertEqual(c.life.remaining(c.keep_running), 0)
        self.assertTrue(c.store.files(live.ident))
        self.assertGreater(live.cursor, 0)
        self.assertLessEqual(live.cursor, 150)
        records = json.loads(
            (await self.request("/api/schedule", {"history": True})).body
        )
        self.assertEqual(records["scheduleHistory"][0]["state"], "completed")
        self.assertFalse(records["temporaryBackground"])
        self.assertFalse(records["backgroundEnabled"])

    async def test_background_capture_mic_disconnect_rejoin_and_archive(self):
        cfg = {"format": "wav", "mode": "dual", "minutes": 10}
        await self.control.command({"op": "settings", "settings": cfg})
        result = await asyncio.gather(
            *[self.request("/api/start", {}) for _ in range(2)]
        )
        self.assertEqual(sorted(r.code for r in result), [200, 409])
        live = self.control.live
        ident = live.ident
        await wait_for(lambda: live.cursor > 6)
        self.assertIn("a=recvonly", self.lab.offer)
        self.assertIn("stereo=1", self.lab.offer)
        self.assertNotIn("m=video", self.lab.offer)
        self.assertTrue(self.lab.requested["speakerReceive"])
        self.assertFalse(self.lab.requested["micSend"])
        self.assertFalse(self.lab.requested["videoReceive"])
        self.assertEqual(
            (await self.request("/api/stop", {"id": "stale"})).code, 409
        )
        proof = secrets.token_hex(32)
        for _ in range(2):
            conn = await self.socket()
            await conn.write_message({"op": "hello", "proof": proof})
            await conn.write_message({"op": "arm", "slot": "mic1", "actual": 1})
            await wait_for(lambda: "mic1" in self.control.links)
            right = tone(900)
            for i in range(17):
                await conn.write_message(
                    bytes.fromhex(ident) + struct.pack("<IBB", i, 1, 1) + right,
                    binary=True,
                )
                await asyncio.sleep(0.02)
            self.assertTrue(self.control.status()["inputs"]["mic1"]["online"])
            conn.close()
            async with asyncio.timeout(3):
                while await conn.read_message() is not None:
                    pass
            await wait_for(lambda: not self.control.links)
            at = live.cursor
            await wait_for(lambda start=at: live.cursor > start + 22)
            self.assertFalse(self.control.status()["inputs"]["mic1"]["online"])
        self.assertEqual(self.control.live.ident, ident)
        await self.control.command({"op": "stop", "id": ident})
        await wait_for(lambda: not self.control.live)
        self.assertTrue(self.lab.enabled)
        self.assertIn("media_session_close", self.lab.calls)
        detail = self.control.store.read(ident)
        self.assertEqual(detail["state"], "saved")
        speaker = self.control.store.files(ident)[0]
        left, right = decode(speaker, 2)
        self.assertGreater(energy(left, 400), 3 * energy(left, 800))
        self.assertGreater(energy(right, 800), 3 * energy(right, 400))
        self.assertGreaterEqual(len(detail["gaps"]), 3)
        url = "/download/" + ident
        self.assertEqual((await self.request(url, headers={})).code, 401)
        blob = await self.request(url)
        self.assertEqual(blob.code, 200)
        with zipfile.ZipFile(io.BytesIO(blob.body)) as bundle:
            self.assertIsNone(bundle.testzip())
            self.assertEqual(len(bundle.namelist()), 2)
            for leaf in bundle.namelist():
                single = await self.request(url + "/" + leaf)
                self.assertEqual(single.body, bundle.read(leaf))
        self.assertEqual(
            (
                await self.request(
                    "/api/rename",
                    {
                        "id": ident,
                        "name": None,
                    },
                )
            ).code,
            409,
        )
        self.assertEqual(
            (await self.request("/api/delete", {"id": ident})).code, 409
        )
        await self.request("/api/delete", {"id": ident, "confirm": True})
        self.assertEqual((await self.request(url)).code, 404)

    async def test_external_shutdown_and_retry(self):
        await self.control.command({"op": "start"})
        await wait_for(lambda: self.control.status()["ticks"] > 3)
        ident = self.control.live.ident
        self.lab.enabled = False
        self.control.refresh.set()
        await wait_for(lambda: self.control.live is None)
        self.assertFalse(self.lab.enabled)
        self.assertEqual(self.control.error, "disabled")
        self.assertTrue(self.control.store.files(ident))
        self.assertNotIn("mcp_enable", self.lab.calls)

    async def test_removing_during_capture_finalizes_before_purge(self):
        root = self.lab.root / "system"
        loop = asyncio.get_running_loop()
        self.addCleanup(os.umask, os.umask(0o077))
        for folder in ("home", "var/lib", install.WANTS.parent):
            (root / folder).mkdir(parents=True)

        def unit(*args):
            if args[:2] == ("stop", install.NAME):
                asyncio.run_coroutine_threadsafe(
                    control.shutdown(), loop
                ).result(20)

        deploy = install.Deployment(root, unit)
        (deploy.app / "voice").mkdir(parents=True)
        for name in ("app.json", "main.py"):
            (deploy.app / name).write_bytes(
                (Path(install.__file__).parents[1] / name).read_bytes()
            )
        await asyncio.to_thread(deploy.install)
        catalog = library.Library(deploy.layout.data, deploy.output.data)
        control = engine.Engine(catalog, self.control.by_rate[audio.RATE])
        control.state = self.control.state
        await control.command(
            {
                "op": "settings",
                "settings": {"format": "wav", "mode": "stereo", "minutes": 10},
            }
        )
        await control.command({"op": "start"})
        live = control.live
        try:
            await wait_for(lambda: live.cursor > 8)
            await asyncio.to_thread(deploy.remove, purge=True)
        finally:
            if control.live:
                await control.shutdown()
        self.assertEqual(catalog.read(live.ident)["state"], "saved")
        count = len(live.plan["outputs"][0]["channels"])
        decoded = decode(catalog.files(live.ident)[0], count)
        self.assertEqual(count, 3)
        self.assertGreater(len(decoded[0]), 0)
        self.assertEqual(
            list(deploy.layout.base.iterdir()), [deploy.output.data]
        )
        self.assertFalse(deploy.link.is_symlink())

    async def test_multi_page_slots_and_exclusive_recovery(self):
        mics = [
            {"id": name, "channels": 0, "swap": False}
            for name in ("mic2", "mic1", "mic3")
        ]
        opts = self.control.options | {"mics": mics, "format": "wav"}
        await self.control.command({"op": "settings", "settings": opts})
        original = secrets.token_hex(32)
        other = secrets.token_hex(32)

        async def client(proof):
            conn = await self.socket()
            await conn.write_message({"op": "hello", "proof": proof})
            return conn

        async def arm(conn, slot, count):
            await conn.write_message(
                {"op": "arm", "slot": slot, "actual": count}
            )
            await wait_for(
                lambda: (
                    self.control.links.get(slot, {}).get("owner") is not None
                )
            )

        async def drain(conn):
            conn.close()
            async with asyncio.timeout(3):
                while await conn.read_message() is not None:
                    pass

        first = await client(original)
        second = await client(other)
        await arm(first, "mic1", 2)
        await arm(first, "mic2", 1)
        self.assertEqual(self.control.status()["plan"]["channelCount"], 6)
        await self.control.command({"op": "start"})
        live = self.control.live
        await wait_for(lambda: live.cursor > 2)
        locked = live.plan
        self.assertEqual(
            locked["outputs"][0]["channels"],
            ["speaker.L", "speaker.R", "mic2", "mic1.L", "mic1.R", "mic3"],
        )
        await arm(second, "mic3", 2)
        await drain(first)
        await wait_for(lambda: "mic1" not in self.control.links)
        await second.write_message({"op": "arm", "slot": "mic1", "actual": 2})
        async with asyncio.timeout(3):
            while True:
                msg = json.loads(await second.read_message())
                if msg.get("notice") == "occupied":
                    break
        self.assertNotIn("mic1", self.control.links)
        back = await client(original)
        await arm(back, "mic1", 1)
        for index in range(20):
            stamp = bytes.fromhex(live.ident)
            await back.write_message(
                stamp + struct.pack("<IBB", index, 1, 1) + tone(1000),
                binary=True,
            )
            await second.write_message(
                stamp
                + struct.pack("<IBB", index, 3, 2)
                + audio.interleave(tone(1200), tone(1400)),
                binary=True,
            )
            await asyncio.sleep(0.02)
        status = self.control.status()
        self.assertEqual(status["plan"], locked)
        self.assertEqual(status["inputs"]["mic1"]["conversion"], "duplicate")
        self.assertEqual(status["inputs"]["mic3"]["conversion"], "downmix")
        self.assertNotIn(original, json.dumps(status))
        await self.control.shutdown()
        await drain(second)
        await drain(back)
        entry = self.control.store.read(live.ident)
        self.assertEqual(entry["state"], "saved")
        self.assertNotIn(original, json.dumps(entry))
        self.assertEqual(entry["plan"], locked)
        self.assertEqual(
            {v["conversion"] for v in entry["inputs"]},
            {"", "duplicate", "downmix"},
        )
        channels = decode(self.control.store.files(live.ident)[0], 6)
        self.assertEqual(channels[3], channels[4])
        self.assertGreater(max(channels[3]), 5000)

    async def test_one_channel_mic_cannot_request_an_empty_second_plane(self):
        owner = object()
        self.control.claim(owner, "inMemory", "mic1", {"actual": 1})
        cfg = self.control.options | {
            "mics": [{"id": "mic1", "channels": 2, "swap": False}]
        }
        with self.assertRaisesRegex(ValueError, "mono"):
            await self.control.command({"op": "settings", "settings": cfg})
        self.assertEqual(self.control.status()["plan"]["channelCount"], 3)
        self.control.release(owner)
        self.control.claim(owner, "inMemory", "mic1", {"actual": 2})
        self.assertEqual(self.control.status()["plan"]["channelCount"], 4)
        await self.control.command({"op": "settings", "settings": cfg})
        self.control.release(owner)
        self.assertEqual(self.control.status()["plan"]["channelCount"], 3)

    async def test_insufficient_capacity_stops_before_media(self):
        with mock.patch.object(probe, "ready", return_value=False):
            await self.control.command({"op": "start"})
            await wait_for(lambda: self.control.live is None)
        self.assertEqual(self.control.error, "overload")
        self.assertNotIn("media_session_create", self.lab.calls)

    async def test_lost_signal_resubscribes_and_marks_gap(self):
        await self.control.command({"op": "start"})
        live = self.control.live
        await wait_for(lambda: live.cursor > 8)
        initial = self.lab.ticket
        self.lab.channel.close()
        await wait_for(lambda: live.phase == "reconnecting")
        await wait_for(lambda: live.phase == "recording")
        self.assertNotEqual(initial, self.lab.ticket)
        self.assertIs(self.control.live, live)
        await self.control.shutdown()
        gaps = self.control.store.read(live.ident)["gaps"]
        self.assertTrue(any(g["channel"] == "speaker" for g in gaps))
        self.assertEqual(self.lab.calls.count("media_session_create"), 2)

    async def test_real_panel_socket_reopens_same_recording(self):
        path = str(self.lab.root / "panel.sock")
        listener = await asyncio.start_unix_server(
            lambda r, w: server.panel(self.control, r, w), path
        )

        async def send(req):
            return await asyncio.to_thread(firmware.dispatch, path, req)

        async with listener:
            active = await send({"op": "start"})
            await wait_for(lambda: self.control.status()["ticks"] > 4)
            reopened = await send({"op": "status"})
            self.assertEqual(active["id"], reopened["id"])
            self.assertGreater(reopened["ticks"], active["ticks"])
            await send({"op": "stop", "id": active["id"]})
            await wait_for(lambda: self.control.live is None)
            self.assertTrue(self.control.store.files(active["id"]))

    async def test_stale_preferences_do_not_replace_user_choice(self):
        old = self.control.options.copy()
        new = old | {"minutes": 60}
        await self.control.command({"op": "settings", "settings": new})
        result = await self.request(
            "/api/settings",
            {
                "previous": old,
                "settings": old | {"mode": "dual"},
            },
        )
        self.assertEqual(result.code, 409)
        self.assertEqual(self.control.store.options(), new)

    async def test_refuse_privileged_or_non_audio_requests(self):
        self.assertEqual(
            self.lab.authority.request("enable")["state"], "unsupported"
        )
        self.assertEqual(
            self.lab.authority.request("tools/call")["state"], "unsupported"
        )
        await media.ask("probe")
        with mock.patch.object(
            self.lab.authority,
            "_tool",
            return_value={
                "capabilities": {"micSend": True},
                "signalingPath": "/other",
            },
        ):
            self.lab.authority.probed = asyncio.get_running_loop().time()
            self.assertEqual((await media.ask("open"))["state"], "unsupported")
