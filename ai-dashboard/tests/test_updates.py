"""Exercise prices with ephemeral JSON, loopback TLS and the real Go relay."""

import asyncio
import base64
import hashlib
import json
import os
import secrets
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from cryptography.hazmat.primitives.hashes import SHA1
from cryptography.hazmat.primitives.twofactor.totp import TOTP
from dashboard import (
    components,
    fees,
    info,
    network,
    relay,
    rules,
    server,
    store,
)
from shared import deployment, storage
from test_dashboard import change, populate


def feed(price=2):
    """Use a synthetic exact-match model and no provider credentials."""
    model = dict(
        id="o3",
        match={"equals": "o3"},
        context_window=5000,
        prices=dict(input_mtok=price, output_mtok=4),
    )
    return json.dumps(
        [
            dict(
                id="openai",
                name="Example",
                api_pattern="https://example.invalid",
                models=[model],
            )
        ]
    ).encode()


class PriceTest(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        # Exercise real abstract sockets without sharing a lock with an
        # unrelated development process or a second test runner.
        self.enterContext(
            mock.patch.object(
                rules, "PACKAGE", "price-test-" + secrets.token_hex(12)
            )
        )
        for name in ("data", "history"):
            (self.root / name).mkdir(mode=0o700)
        self.board = store.Board(
            self.root / "data", self.root / "history", secrets.token_bytes(32)
        )
        self.control = server.Control(self.board)
        self.control.life.first_use = False
        self.control.host = relay.Host(self.root)
        self.manager = self.control.updates
        self.addCleanup(self.control.worker.shutdown)
        self.addCleanup(self.manager.discard)
        self.addAsyncCleanup(self.control.host.close)

    def native(self):
        folder = os.environ.get("DASHBOARD_NATIVE")
        if not folder:
            self.skipTest("需要本机转发宿主")
        self.enterContext(
            mock.patch.object(
                components,
                "binaries",
                return_value={"relay": Path(folder) / "host"},
            )
        )

    async def operation(self, op, success=True, **args):
        cmd = dict(
            op=op,
            revision=self.board.config["revision"],
            confirmed=True,
            **args,
        )
        reply = await self.control.call(cmd, True)
        self.assertTrue(reply["started"])
        await self.control.update_task
        entry = next(
            a
            for a in self.board.audit
            if a["operationId"] == reply["operationId"]
        )
        self.assertEqual(
            entry["result"], "ok" if success else "failed", self.manager.problem
        )

    async def upload(self, raw):
        details = await self.manager.upload("web-a", raw)
        return {k: details[k] for k in ("uploadId", "sha256")}

    async def test_deployment_lease_prevents_fetch_and_swap(self):
        with (
            deployment.exclusive(rules.PACKAGE),
            mock.patch.object(components, "download") as fetch,
        ):
            await self.operation("updatePrices", False)
            fetch.assert_not_called()
            self.assertFalse(self.manager.slots)
            self.assertIsNone(self.control.host.proc)

    async def test_unsupported_content(self):
        model = json.loads(feed())[0]["models"][0]
        for data in (
            b"not-json",
            b"PK" + bytes(33),
            b"{}",
            b"[]",
            b'[{"id":"x","id":"b"}]',
            b"\x7fELF",
            feed(-1),
            feed(float("nan")),
            feed(10**6),
            b" " * (rules.PRICE_LIMIT + 1),
            json.dumps([dict(id="openai", models=[model, model])]).encode(),
            json.dumps(json.loads(feed()) * 2).encode(),
            json.dumps({"units": {}, "providers": json.loads(feed())}).encode(),
        ):
            with self.assertRaises(rules.Invalid):
                await self.manager.upload("web-a", data)
        self.assertFalse(self.manager.root.exists())

    async def test_import_bound_to_actor_bytes_time_and_panel(self):
        offer = await self.upload(feed())
        self.assertIsNone(self.manager.state("web-b")["pending"])
        self.assertTrue(self.manager.state("panel")["pending"])
        for actor, args in (
            ("web-b", offer),
            ("web-a", offer | {"sha256": "0" * 64}),
        ):
            with self.assertRaises(rules.Invalid):
                self.manager.consume(args, actor)
        self.assertEqual(self.manager.consume(offer, "web-a"), feed())
        with self.assertRaises(rules.Invalid):
            self.manager.consume(offer, "web-a")
        expired = await self.upload(feed())
        self.manager.pending["expires"] = 0
        with self.assertRaises(rules.Invalid):
            self.manager.consume(expired, "panel")

    async def test_legacy_commands_and_unapproved_writes(self):
        for op, fields in (
            ("check", {}),
            ("upgrade", {}),
            ("rollback", {}),
            ("import", {}),
            ("runtime", {"autoUpdate": True}),
            ("runtime", {"priceUpdateHours": 0}),
            ("runtime", {"priceUpdateHours": 721}),
            ("updatePrices", {"url": "https://example.invalid"}),
            ("importPrices", {"file": "relay"}),
        ):
            with self.assertRaises(rules.Invalid):
                change(self.board, op, **fields)
        with self.assertRaises(rules.Invalid):
            await self.control.call(dict(op="updatePrices", revision=0))
        self.assertFalse(self.control.update_task)

    async def test_upgrade_and_retention(self):
        cfg = rules.defaults()
        for k in (
            "priceAutoUpdate",
            "priceUpdateHours",
            "priceSlots",
            "pricePaused",
        ):
            del cfg[k]
        cfg.update(
            version=2, checkUpdates=True, autoUpdate=True, updateHours=48
        )
        storage.write(self.board.path, cfg)
        b = store.Board(self.board.data, self.root / "history", self.board.key)
        self.assertEqual(b.config["version"], 4)
        self.assertEqual(b.config["priceUpdateHours"], 48)
        self.assertFalse(b.config["priceAutoUpdate"])
        self.assertNotIn("autoUpdate", json.loads(b.path.read_bytes()))
        change(b, "runtime", priceAutoUpdate=True)
        retained = rules.preferences(rules.retain(b.path.read_bytes()))
        self.assertFalse(retained["priceAutoUpdate"])
        self.assertFalse(retained["priceSlots"])

    async def test_online_import_rollback_and_persistence(self):
        self.native()
        with mock.patch.object(components, "download", return_value=feed()):
            await self.operation("updatePrices")
            child = self.control.host.proc
            revision = self.board.config["revision"]
            self.assertTrue(self.board.config["priceAutoUpdate"])
            self.assertEqual(
                self.board.prices[0], hashlib.sha256(feed()).hexdigest()
            )
            self.assertEqual(
                self.board.prices[1]["openai"]["o3"], [5000, 2000000, 4000000]
            )
            await self.operation("updatePrices")
            self.assertIs(child, self.control.host.proc)
            self.assertEqual(self.board.config["revision"], revision)
        offer = await self.upload(feed(5))
        await self.operation("importPrices", **offer)
        self.assertFalse(self.board.config["priceAutoUpdate"])
        self.assertTrue(self.board.config["pricePaused"])
        self.assertIsNone(self.manager.state()["next"])
        self.assertEqual(self.board.prices[0], offer["sha256"])
        self.assertEqual(self.manager.state()["source"], "offline")
        self.assertEqual(len(list(self.manager.root.iterdir())), 2)
        for path in self.manager.root.iterdir():
            self.assertEqual(path.stat().st_mode & 0o777, 0o600)
        await self.control.host.close()
        restored = store.Board(
            self.board.data, self.root / "history", self.board.key
        )
        manager = components.Manager(restored)
        await manager.start(self.control)
        self.assertEqual(restored.prices, self.board.prices)
        self.assertFalse(restored.config["priceAutoUpdate"])
        change(self.board, "runtime", priceAutoUpdate=True)
        await self.operation(
            "rollbackPrices", sha256=self.manager.state()["previous"]
        )
        self.assertEqual(
            self.board.prices[0], hashlib.sha256(feed()).hexdigest()
        )
        self.assertFalse(self.board.config["priceAutoUpdate"])
        await self.operation(
            "rollbackPrices", sha256=fees.BUNDLED_SHA256, bundled=True
        )
        self.assertEqual(self.board.prices, fees.load())

    async def test_remote_approval_and_historical_quotes(self):
        self.native()
        b = self.board
        proof = populate(b)["issued"]
        ref, _ = b.begin(proof, "responses", "pair", False, {})
        b.finish(
            ref,
            dict(
                status=200,
                attempts=1,
                estimatedUsd=0.01,
                priceVersion=fees.VERSION,
            ),
        )
        previous = b.query({"priceVersion": fees.VERSION})
        self.assertEqual(previous["summary"]["requests"], 1)
        now = b.clock()
        b.clock = lambda: now
        seed = change(b, "enroll")["enrollment"]
        otp = TOTP(base64.b32decode(seed), 6, SHA1(), 30)
        change(b, "bind", otp=otp.generate(now).decode())
        now += 31
        offer = await self.upload(feed())
        cmd = dict(op="importPrices", revision=b.config["revision"], **offer)
        preview = await self.control.call(cmd, actor="web-a")
        submitted = cmd | dict(
            challenge=preview["challenge"], otp=otp.generate(now).decode()
        )
        with self.assertRaises(rules.Invalid):
            await self.control.call(
                submitted | {"sha256": "0" * 64}, actor="web-a"
            )
        preview = await self.control.call(cmd, actor="web-a")
        submitted["challenge"] = preview["challenge"]
        await self.control.call(submitted, actor="web-a")
        await self.control.update_task
        self.assertEqual(b.prices[0], offer["sha256"])
        with self.assertRaises(rules.Conflict):
            await self.control.call(submitted, actor="web-a")
        self.assertEqual(b.query({"priceVersion": fees.VERSION}), previous)
        ref, _ = b.begin(proof, "responses", "pair", False, {})
        self.assertEqual(
            b.state["active"][ref]["quoteVersion"], offer["sha256"]
        )
        b.finish(
            ref,
            dict(
                status=200,
                attempts=1,
                estimatedUsd=0.02,
                priceVersion=offer["sha256"],
            ),
        )
        self.assertEqual(b.query({"priceVersion": fees.VERSION}), previous)
        self.assertEqual(
            b.query({"priceVersion": offer["sha256"]})["summary"]["requests"], 1
        )
        self.assertNotIn(offer["uploadId"], json.dumps(b.audit))

    async def test_changed_candidate_does_not_replace_the_live_snapshot(self):
        self.native()
        await self.operation("importPrices", **await self.upload(feed()))
        child = self.control.host.proc
        version = self.board.prices[0]
        ready = self.control.host.start

        async def altered(binary, path, *, commit):
            path.write_bytes(feed(6))
            await ready(binary, path, commit=commit)

        with mock.patch.object(self.control.host, "start", side_effect=altered):
            await self.operation(
                "importPrices", False, **await self.upload(feed(5))
            )
        self.assertIs(child, self.control.host.proc)
        self.assertEqual(self.board.prices[0], version)
        self.assertIn("摘要", self.manager.problem)

    async def test_failure_persistence_and_recovery(self):
        self.native()
        await self.operation("importPrices", **await self.upload(feed()))
        current = self.control.host.proc
        original = self.board.prices
        for error in (OSError, TimeoutError):
            with mock.patch.object(components, "download", side_effect=error):
                await self.operation("updatePrices", False)
            self.assertAlmostEqual(
                self.manager.next_check - time.time(), 3600, delta=5
            )
            self.assertEqual(
                components.Manager(self.board).next_check,
                self.manager.next_check,
            )
        with mock.patch.object(self.board, "_commit", side_effect=OSError):
            await self.operation(
                "importPrices", False, **await self.upload(feed(4))
            )
        self.assertIs(current, self.control.host.proc)
        self.assertEqual(self.board.prices, original)
        invalid = json.loads(feed(3))
        invalid[0]["api_pattern"] = "["
        await self.operation(
            "importPrices",
            False,
            **await self.upload(json.dumps(invalid).encode()),
        )
        self.assertEqual(self.board.prices, original)
        await self.operation("importPrices", **await self.upload(feed(5)))
        await self.control.host.close()
        (self.manager.root / self.manager.slots[0]["file"]).write_bytes(
            b"broken"
        )
        await self.manager.start(self.control)
        self.assertEqual(self.board.prices, original)
        self.assertTrue(self.manager.problem)
        self.assertFalse(self.board.config["priceAutoUpdate"])

    async def test_wait_for_requests_and_reject_mismatched_revision(self):
        self.native()
        self.control.calls.add("inflight")
        offer = await self.upload(feed())
        await self.control.call(
            dict(op="importPrices", confirmed=True, revision=0, **offer), True
        )
        task = self.control.update_task
        await asyncio.sleep(0.2)
        self.assertFalse(task.done())
        self.assertEqual(self.board.prices, fees.load())
        change(self.board, "runtime", priceUpdateHours=36)
        self.control.calls.clear()
        await task
        self.assertFalse(self.manager.slots)
        self.assertTrue(self.board.config["priceAutoUpdate"])
        self.assertEqual(self.board.config["priceUpdateHours"], 36)

    async def test_unknown_objects_and_links(self):
        self.manager.root.mkdir(mode=0o700)
        path = self.manager.root / "a.json"
        path.symlink_to(self.root / "missing")
        with self.assertRaises(ValueError):
            rules.check_prices(self.board.data)
        path.unlink()
        alien = self.manager.root / "unknown"
        alien.write_bytes(b"preserve")
        await self.operation("importPrices", False, **await self.upload(feed()))
        self.assertEqual(alien.read_bytes(), b"preserve")

    async def test_fixed_online_source(self):
        import http.server
        import threading

        self.native()
        raw = feed()
        paths = []

        class Handler(http.server.BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_GET(self):
                paths.append(self.path)
                self.send_response(self.server.status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

        tls, _ = network.tls(self.root, [info.LOOPBACK])
        factory = components.HTTPSConnection
        with http.server.ThreadingHTTPServer(
            (info.LOOPBACK, 0), Handler
        ) as httpd:
            httpd.socket = tls.wrap_socket(httpd.socket, server_side=True)
            thread = threading.Thread(target=httpd.serve_forever, daemon=True)
            thread.start()

            def loopback(host, timeout):
                self.assertEqual(host, "genai-prices.pydantic.dev")
                return factory(
                    info.LOOPBACK, httpd.server_port, timeout=timeout
                )

            try:
                with (
                    mock.patch.dict(
                        os.environ,
                        {"SSL_CERT_FILE": str(self.root / "web.pem")},
                    ),
                    mock.patch.object(
                        components,
                        "HTTPSConnection",
                        side_effect=loopback,
                    ),
                ):
                    httpd.status = 200
                    await self.operation("updatePrices")
                    httpd.status = 302
                    await self.operation("updatePrices", False)
                    self.assertEqual(paths, ["/v1/prices"] * 2)
            finally:
                await asyncio.to_thread(httpd.shutdown)
                thread.join(2)

    async def test_due_schedule_and_first_use(self):
        c = self.control
        c.report = {"problem": ""}
        c.host.proc = mock.Mock(returncode=None)
        self.addCleanup(setattr, c.host, "proc", None)

        class End(Exception):
            pass

        async def tick():
            with mock.patch.object(server.asyncio, "sleep", side_effect=End):
                with self.assertRaises(End):
                    await c.schedule()

        with mock.patch.object(c, "update") as update:
            c.life.first_use = True
            await tick()
            update.assert_not_called()
            c.life.first_use = False
            await tick()
            update.assert_called_once_with(
                dict(op="updatePrices", revision=0), "scheduler"
            )
            update.reset_mock()
            self.manager.next_check = time.time() + 100
            await tick()
            self.manager.next_check = 0
            self.board.config["priceAutoUpdate"] = False
            await tick()
            c.life.closing = True
            await c.schedule()
            update.assert_not_called()
        c.host.proc = None

    def test_apt_upgrade_read_only(self):
        from dashboard import setup

        seen = []

        def command(*args):
            seen.append(args)
            if "policy" in args:
                return "Installed: 1.0\nCandidate: 2.0"
            if "-s" in args:
                return "Inst python3-tornado [1.0] (2.0 sample)\nConf python3-tornado (2.0 sample)"
            return ""

        with mock.patch.object(setup.packages, "run", command):
            details = setup.upgrade_review()
        self.assertTrue(
            any("python3-tornado" in row and "2.0" in row for row in details)
        )
        for cmd in seen:
            if "install" in cmd:
                self.assertIn("-s", cmd)
                self.assertIn("--only-upgrade", cmd)
