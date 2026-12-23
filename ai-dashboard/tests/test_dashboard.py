"""Behavioral tests with temporary state. No device or external API calls."""

import base64
import importlib
import json
import os
import secrets
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import appbase
from cryptography.hazmat.primitives.hashes import SHA1
from cryptography.hazmat.primitives.twofactor.totp import TOTP
from dashboard import components, install, relay, rules, screen, store


def change(board, op, **fields):
    if op == "group":
        for k, v in dict(
            inputPriceMicros=10000000,
            outputPriceMicros=40000000,
            monthCents=100000,
        ).items():
            fields.setdefault(k, v)
    return board.command(
        dict(op=op, revision=board.config["revision"], confirmed=True, **fields)
    )


def populate(board):
    for i, name in enumerate(("alpha", "beta", "gamma")):
        change(
            board,
            "account",
            name=name,
            target="responses",
            model="o3",
            scope=str(i % 2),
            call=secrets.token_hex(20),
        )
    change(board, "group", name="pair", members=["alpha", "beta"], auto=True)
    change(board, "group", name="shared", members=["alpha", "gamma"], auto=True)
    change(board, "runtime", externalEnabled=True, historyEnabled=True)
    return change(
        board, "grant", name="test", groups=["pair", "shared"], role="invoke"
    )


class BoardTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)
        self.data = self.folder / "data"
        self.archive = self.folder / "history"
        self.data.mkdir(mode=0o700)
        self.archive.mkdir(mode=0o700)
        self.addCleanup(os.umask, os.umask(0o077))
        self.key = secrets.token_bytes(32)
        self.board = store.Board(self.data, self.archive, self.key)

    def test_service_directory_aliases(self):
        """Use the canonical mounts for both state and history writes."""
        from dashboard import info, network

        data = self.folder / "service-data"
        archive = self.folder / "service-history"
        data.symlink_to(self.data, target_is_directory=True)
        archive.symlink_to(self.archive, target_is_directory=True)
        board = store.Board(data, archive, self.key)
        network.tls(board.data, [info.LOOPBACK], board.budget)
        grant = populate(board)
        ref, _ = board.begin(grant["issued"], "responses", "pair", True, {})
        board.finish(ref, {"status": 429, "attempts": 1})
        self.assertEqual(board.data, self.data)
        self.assertEqual(board.history.path.parent, self.archive)
        self.assertEqual(board.path.parent, self.data)
        self.assertTrue((self.data / "web.pem").is_file())
        reopened = store.Board(data, archive, self.key)
        self.assertTrue(reopened.config["historyEnabled"])
        self.assertEqual(reopened.query({})["summary"]["requests"], 1)
        self.assertFalse(reopened.uncertain)

    def test_totals_only_projection_does_not_read_private_usage(self):
        populate(self.board)
        readings = mock.Mock()
        readings.get.side_effect = AssertionError("out of scope")
        self.board.state["readings"] = readings
        result = self.board.snapshot(["pair"], {})
        for account in result["accounts"].values():
            self.assertNotIn("reading", account)
        readings.get.assert_not_called()

    def test_independent_defaults(self):
        self.assertFalse(self.board.config["autoStartEnabled"])
        self.assertTrue(self.board.background)
        self.assertFalse(self.board.config["externalEnabled"])
        self.assertTrue(self.board.config["priceAutoUpdate"])
        self.assertEqual(self.board.config["priceUpdateHours"], 24)
        self.assertEqual(set(components.binaries()), {"relay"})

    def test_scopes_and_single_attempt(self):
        board = self.board
        grant = populate(board)
        value = grant["issued"]
        with self.assertRaises(rules.Invalid):
            board.authorize(value, "stats")
        with self.assertRaises(rules.Invalid):
            board.begin(value, "responses", "other", True, {})
        ref, job = board.begin(value, "responses", "pair", True, {})
        self.assertNotIn(job["proof"], json.dumps(board.snapshot()))
        self.assertNotIn(value, board.path.read_text())
        self.assertNotIn(job["proof"], board.path.read_text())
        board.finish(ref, {"status": 429, "attempts": 1})
        with self.assertRaises(rules.Invalid):
            board.begin(value, "responses", "shared", True, {})
        second, other = board.begin(value, "responses", "pair", True, {})
        self.assertNotEqual(job["proof"], other["proof"])
        board.finish(
            second,
            {
                "status": 200,
                "attempts": 1,
                "usage": {"input": 13, "output": 7, "total": 20},
            },
        )
        summary = board.query({})["summary"]
        self.assertEqual((summary["requests"], summary["attempts"]), (2, 2))
        self.assertEqual((summary["input"], summary["missing"]), (13, 1))
        change(board, "revoke", ref=grant["ref"])
        with self.assertRaises(rules.Invalid):
            board.authorize(value, "invoke")

    def test_otp_and_revision(self):
        board = self.board
        now = board.clock()
        board.clock = lambda: now
        seed = change(board, "enroll")["enrollment"]
        otp = TOTP(base64.b32decode(seed), 6, SHA1(), 30)
        change(board, "bind", otp=otp.generate(now).decode())
        cmd = dict(
            op="runtime", revision=board.config["revision"], historyEnabled=True
        )
        proof = board.command(cmd, "web")["challenge"]
        with self.assertRaises(rules.Invalid):
            board.command(
                cmd | dict(challenge=proof, historyEnabled=False), "web"
            )
        proof = board.command(cmd, "web")["challenge"]
        with self.assertRaises(rules.Invalid):
            board.command(
                cmd | dict(challenge=proof, otp=otp.generate(now).decode()),
                "web",
            )
        board.clock = lambda: now + 32
        proof = board.command(cmd, "web")["challenge"]
        board.command(
            cmd | dict(challenge=proof, otp=otp.generate(now + 32).decode()),
            "web",
        )
        with self.assertRaises(rules.Conflict):
            board.command(cmd, "web")
        self.assertTrue(board.config["historyEnabled"])
        self.assertNotIn(seed, board.path.read_text())
        self.assertNotIn(seed, json.dumps(board.snapshot()))

    def test_unbind_invalidates_only_management_and_unfinished_approvals(self):
        b = self.board
        now = int(b.clock())
        b.clock = lambda: now
        invoke = populate(b)["issued"]
        stats = change(b, "grant", name="stats", role="stats", groups=["pair"])[
            "issued"
        ]
        seed = change(b, "enroll")["enrollment"]
        otp = TOTP(base64.b32decode(seed), 6, SHA1(), 30)
        change(b, "bind", otp=otp.generate(now).decode())
        admin = change(b, "grant", name="manager", role="admin")["issued"]
        cmd = dict(
            op="runtime", revision=b.config["revision"], backgroundEnabled=False
        )
        b.command(cmd, "web")
        b.reserve_panel(cmd)
        for op in ("enroll", "bind", "unbind"):
            with self.assertRaises(rules.Invalid):
                b.command(dict(cmd, op=op), "web")
        now += 31
        with self.assertRaises(rules.Invalid):
            change(b, "enroll")
        with self.assertRaises(rules.Invalid):
            change(b, "unbind")
        self.assertTrue(b.authorize(admin, "admin"))
        change(b, "unbind", otp=otp.generate(now).decode())
        self.assertFalse(b.seed or b.pending or b.panel_offers)
        for obj in (
            b,
            store.Board(self.data, self.archive, self.key, clock=b.clock),
        ):
            self.assertFalse(obj.snapshot()["otpBound"])
            with self.assertRaises(rules.Invalid):
                obj.authorize(admin, "admin")
            with self.assertRaises(rules.Invalid):
                obj.command(cmd | {"revision": obj.config["revision"]}, "web")
            self.assertTrue(obj.authorize(invoke, "invoke"))
            self.assertTrue(obj.authorize(stats, "stats"))

    def test_change_authenticator_keeps_old_until_new_is_verified(self):
        b = self.board
        now = int(b.clock())
        b.clock = lambda: now
        seed = change(b, "enroll")["enrollment"]
        prior = TOTP(base64.b32decode(seed), 6, SHA1(), 30)
        change(b, "bind", otp=prior.generate(now).decode())
        now += 31
        replacement = change(b, "enroll", otp=prior.generate(now).decode())[
            "enrollment"
        ]
        self.assertEqual(b.open_field(b.config["otp"], "otp"), seed)
        new = TOTP(base64.b32decode(replacement), 6, SHA1(), 30)
        now += 31
        change(b, "bind", otp=new.generate(now).decode())
        self.assertEqual(b.open_field(b.config["otp"], "otp"), replacement)
        self.assertIsNone(b.seed)

    def test_interrupted_without_replay(self):
        value = populate(self.board)["issued"]
        self.board.begin(value, "responses", "pair", False, {})
        second = store.Board(self.data, self.archive, self.key)
        self.assertFalse(second.state["active"])
        self.assertEqual(second.query({})["summary"]["requests"], 1)
        change(second, "clearLogs")
        self.assertEqual(second.query({})["summary"]["requests"], 1)
        change(second, "clearHistory")
        self.assertFalse(second.query({})["points"])

    def test_stale_reports_and_scope(self):
        populate(self.board)
        job = relay.lookup_jobs(self.board, "alpha", True)
        relay.save_reading(
            self.board, job, {"model": {"success": 1, "available": True}}
        )
        relay.save_reading(self.board, job, {"model": {"error": "403"}})
        a = self.board.snapshot()["accounts"]["alpha"]
        self.assertTrue(a["reading"]["stale"])
        self.assertTrue(a["reading"]["model"]["available"])
        change(
            self.board,
            "account",
            name="alpha",
            ref=a["ref"],
            scope=a["scope"],
            target=a["target"],
            model=a["model"],
            enabled=False,
        )
        self.assertEqual(relay.save_reading(self.board, job, {}), "changed")
        self.assertIsNone(relay.lookup_jobs(self.board, "alpha", True))
        self.assertNotIn("gamma", self.board.snapshot(["pair"])["accounts"])

    def test_reports(self):
        self.assertEqual(
            relay.summarize(
                "messages",
                "cost",
                [{"cost": {"currency": "USD", "amount": "123.00"}}],
            ),
            {"usd": 1.23},
        )
        self.assertEqual(
            relay.summarize(
                "responses",
                "usage",
                [{"results": [{"input_tokens": 6, "output_tokens": 4}]}],
            ),
            {"tokens": 10},
        )
        self.assertEqual(
            relay.summarize(
                "xai",
                "usage",
                [{"group": ["tokens", "100"], "dataPoints": [{"values": [5]}]}],
            ),
            {"tokens": 5, "listedUsd": 5e-8},
        )
        self.assertFalse(relay.summarize("chat", "cost", []))

    def test_launcher_and_rotations(self):
        with mock.patch.object(appbase, "FrameBuffer") as fb:
            main = importlib.import_module("main")
            fb.assert_not_called()
        self.assertEqual(main.main.__app_info__.app_id, install.PACKAGE)
        self.assertEqual(main.main.__app_info__.name, "AI Dashboard")
        populate(self.board)
        for angle in (0, 90, 180, 270):
            with tempfile.NamedTemporaryFile() as f:
                f.truncate(284 * 240 * 2)
                with mock.patch.object(
                    appbase,
                    "_probe_screeninfo",
                    return_value=(284, 240, 16, 568),
                ):
                    fb = appbase.FrameBuffer(f.name, angle)
                ui = screen.Panel(appbase.AppContext(fb, None, {}))
                ui.status = self.board.snapshot() | dict(
                    storage=self.board.budget.snapshot(),
                    priceUpdate=components.Manager(self.board).state(),
                    setup={},
                    urls=[],
                    refreshing=[],
                    job={},
                )
                try:
                    with mock.patch.object(ui, "_poll"):
                        ui.draw(0)
                        ui.tap(0, 160)
                        self.assertEqual(ui.view, "home")
                        for name in (
                            "accounts",
                            "usage",
                            "groups",
                            "grants",
                            "settings",
                            "setup",
                            "web",
                            "updates",
                            "storage",
                            "home",
                        ):
                            ui.goto(name)
                            ui.draw(0)
                            self.assertTrue(ui.buttons)
                            for rect, _ in ui.buttons:
                                self.assertTrue(
                                    ui.area.contains(rect.cx, rect.cy)
                                )
                        rect = ui.buttons[0][0]
                        ui.tap(rect.cx, rect.cy)
                        self.assertEqual(ui.view, "accounts")

                        def tap(action):
                            ui.draw(0)
                            key = next(
                                rect
                                for rect, target in ui.buttons
                                if target == action
                            )
                            ui.tap(key.cx, key.cy)

                        tap("new")
                        tap("field:4")
                        self.assertEqual(ui.view, "keyboard")
                        for key in ("a", "b", "c"):
                            tap("key:" + key)
                        labels = []
                        with mock.patch.object(
                            ui,
                            "_text",
                            side_effect=lambda y, v, *a: labels.append(str(v)),
                        ):
                            ui.dirty = True
                            ui.draw(0)
                        self.assertIn("***", labels)
                        self.assertNotIn(ui.kb.value, labels)
                        tap("kb:cancel")
                        self.assertIsNone(ui.kb)
                        self.assertNotIn("call", ui.draft)
                        tap("nav:back")
                        self.assertFalse(ui.draft)
                finally:
                    ui.close()
                    fb.close()

    def test_duplicate_material_and_late_response(self):
        board = self.board
        same = secrets.token_hex(16)
        for name in ("one", "two"):
            change(
                board,
                "account",
                name=name,
                scope=name,
                call=same,
                model="o3",
                target="responses",
            )
        change(board, "group", name="daily", auto=True, members=["one", "two"])
        change(board, "runtime", externalEnabled=True)
        grant = change(
            board, "grant", name="guest", role="invoke", groups=["daily"]
        )

        def start():
            return board.begin(grant["issued"], "responses", "daily", True, {})

        old, _ = start()
        new, _ = start()
        board.finish(new, {"status": 429})
        board.finish(old, {"status": 200})
        with self.assertRaises(rules.Invalid):
            start()
        self.assertEqual(board.snapshot()["active"], [])

    def test_month_filter_and_masked_summary(self):
        value = populate(self.board)["issued"]
        ref, _ = self.board.begin(value, "responses", "pair", False, {})
        self.board.finish(
            ref,
            dict(
                status=200,
                elapsed=20,
                firstMs=10,
                usage=dict(input=13, output=7, total=20),
            ),
        )
        data = self.board.query({"bucket": "month"})
        self.assertEqual(len(data["points"]), 1)
        self.assertEqual(data["summary"]["output"], 7)
        self.assertEqual(data["summary"]["tokensPerSecond"], 700)
        self.assertIsNone(data["summary"]["estimatedUsd"])
        self.assertEqual(self.board.query({"start": 2**40})["points"], [])
