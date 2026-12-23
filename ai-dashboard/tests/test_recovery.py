"""Exercise failure boundaries with private synthetic registrations only."""

import asyncio
import copy
import json
import secrets
import sqlite3
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from dashboard import fees, relay, rules, server, store
from shared import storage
from test_dashboard import change, populate
from test_updates import feed


def export_config():
    """Generate an inert, non-customer billing export."""
    return dict(
        project="sample-project",
        queryProject="sample-query",
        table="sample-export.data.gcp_billing_export_v1_"
        + "_".join(secrets.token_hex(3).upper() for _ in range(3)),
        location="US",
        serviceId="-".join(secrets.token_hex(2).upper() for _ in range(3)),
        maxBytes=1024,
    )


class LedgerTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.data = Path(folder.name) / "data"
        self.archive = Path(folder.name) / "history"
        for path in (self.data, self.archive):
            path.mkdir(mode=0o700)
        self.key = secrets.token_bytes(32)
        self.now = int(time.time())
        self.reload()
        self.grant = populate(self.b)
        self.proof = self.grant["issued"]
        self.alpha = self.b.config["accounts"]["alpha"]["id"]
        self.result = dict(
            status=200,
            attempts=1,
            estimatedUsd=0.03,
            priceVersion=fees.VERSION,
            usage=dict(
                input=9, output=8, cacheRead=4, cacheWrite=1, reasoning=3
            ),
        )

    def reload(self):
        self.b = store.Board(
            self.data, self.archive, self.key, clock=lambda: self.now
        )

    def begin(self):
        return self.b.begin(self.proof, "responses", "pair", True, {})[0]

    def test_group_commit_has_isolated_authorization_and_budget(self):
        b = self.b
        cmd = self.proof, "responses", "pair", True, {}
        invalid = secrets.token_hex(16), *cmd[1:]
        group = b.config["groups"]["pair"]
        cost = b._candidate(
            group, b.config["accounts"]["alpha"], b.clock(), {}
        )[0]
        group["monthCents"] = (cost["holdMicros"] + 9999) // 10000
        with mock.patch.object(b, "_save", wraps=b._save) as save:
            denied, reserved, exhausted = b.begin_batch([invalid, cmd, cmd])
        self.assertIsInstance(denied, rules.Invalid)
        self.assertIsInstance(exhausted, rules.PriceRefusal)
        self.assertEqual(list(b.state["active"]), [reserved[0]])
        save.assert_called_once()
        b.finish(reserved[0], self.result)
        self.assert_settled()

    def test_group_commit_rolls_back_before_dispatch(self):
        b = self.b
        cmd = self.proof, "responses", "pair", True, {}
        previous = copy.deepcopy(b.state)
        with (
            mock.patch.object(b, "_save", side_effect=OSError),
            self.assertRaises(OSError),
        ):
            b.begin_batch([cmd] * 4)
        self.assertEqual(b.state, previous)
        self.reload()
        self.assertFalse(self.b.state["active"])

    def test_simultaneous_calls_commit_once_and_recover_individually(self):
        async def run():
            control = server.Control(self.b)
            self.addCleanup(control.worker.shutdown)
            return await asyncio.gather(
                *(
                    control.reserve(self.proof, "responses", "pair", True, {})
                    for _ in range(4)
                )
            )

        with mock.patch.object(self.b, "_save", wraps=self.b._save) as save:
            reservations = asyncio.run(run())
        save.assert_called_once()
        self.assertEqual(len({ref for ref, _ in reservations}), 4)
        self.reload()
        self.assertFalse(self.b.state["active"])
        self.assertEqual(self.b.query({})["summary"]["requests"], 4)
        self.reload()
        self.assertEqual(self.b.query({})["summary"]["requests"], 4)

    def assert_settled(self):
        b = self.b
        summary = b.query({})["summary"]
        totals = b.state["totals"][self.alpha]
        self.assertEqual(summary["requests"], 1)
        for key in (
            "requests",
            "successes",
            "attempts",
            "input",
            "output",
            "cacheRead",
            "cacheWrite",
            "reasoning",
        ):
            self.assertEqual(totals[key], summary[key], key)
        self.assertEqual(totals["successes"], 1)
        bill = b.snapshot()["groups"]["pair"]["spending"]
        self.assertEqual(
            (bill["usedMicros"], bill["unknownMicros"], bill["heldMicros"]),
            (30000, 0, 0),
        )
        self.assertNotIn("archiveIntent", b.state)

    def test_crash_before_and_after_sqlite_commit(self):
        ref = self.begin()
        with mock.patch.object(self.b.history, "add", side_effect=Interrupted):
            with self.assertRaises(Interrupted):
                self.b.finish(ref, self.result)
        self.assertIn("archiveIntent", self.b.state)
        self.assertFalse(self.b.history.path.exists())
        old = store.history.History.add

        def crash(history, row):
            old(history, row)
            raise Interrupted

        with mock.patch.object(store.history.History, "add", crash):
            with self.assertRaises(Interrupted):
                self.reload()
        self.reload()
        self.assert_settled()
        self.reload()
        self.assert_settled()

    def test_legacy_sqlite_success_recovered_once(self):
        ref = self.begin()
        entries = copy.deepcopy(self.b.state)
        entries["active"][ref].pop("historyEpoch")
        self.b.finish(ref, self.result)
        storage.write(self.data / "status.json", entries)
        self.reload()
        self.assert_settled()
        self.reload()
        self.assert_settled()

    def test_history_disabled_or_cleared_during_processing(self):
        for actions in ((False, True), ("clear",), (False,), (True,)):
            ref = self.begin()
            for enabled in actions:
                if enabled == "clear":
                    change(self.b, "clearHistory")
                else:
                    change(self.b, "runtime", historyEnabled=enabled)
            self.b.finish(ref, self.result)
            self.assertEqual(self.b.query({})["points"], [])
        self.assertEqual(self.b.state["totals"][self.alpha]["requests"], 4)

    def test_resume_interrupted_clear(self):
        self.b.finish(self.begin(), self.result)
        with mock.patch.object(self.b.history, "clear", side_effect=OSError):
            with self.assertRaises(OSError):
                change(self.b, "clearHistory")
        with self.assertRaises(rules.Invalid):
            self.begin()
        self.reload()
        self.assertFalse(self.b.config["clearingHistory"])
        self.assertEqual(self.b.query({})["points"], [])
        self.assertEqual(self.b.state["totals"][self.alpha]["successes"], 1)

    def test_failed_history_is_gap_without_lost_settlement(self):
        with mock.patch.object(
            self.b.history, "add", side_effect=sqlite3.OperationalError
        ):
            self.b.finish(self.begin(), self.result)
        self.reload()
        self.assertEqual(self.b.query({})["gaps"][0]["count"], 1)
        self.assertFalse(self.b.query({"start": self.now + 1})["gaps"])
        self.assertEqual(self.b.state["totals"][self.alpha]["successes"], 1)
        self.assertEqual(
            self.b.snapshot()["groups"]["pair"]["spending"]["usedMicros"], 30000
        )

    def test_status_write_failure_cannot_archive_success(self):
        ref = self.begin()
        with mock.patch.object(self.b, "_save", side_effect=OSError):
            with self.assertRaises(OSError):
                self.b.finish(ref, self.result)
        self.assertFalse(self.b.history.path.exists())
        self.reload()
        self.assertEqual(self.b.query({})["summary"]["successes"], 0)
        self.assertEqual(
            self.b.snapshot()["unsettled"][0]["unknownMicros"], 10000000
        )

    def test_deleted_group_reconciliation_uses_original_month(self):
        b = self.b
        ref = self.begin()
        self.now += 32 * 86400
        change(b, "revoke", ref=self.grant["ref"])
        change(b, "deleteGroup", name="pair")
        change(b, "group", name="pair", members=["beta"])
        b.finish(ref, dict(outcome="unknown", attempts=1))
        (debt,) = b.snapshot()["unsettled"]
        self.assertEqual(debt["name"], "")
        self.assertNotEqual(debt["groupRef"], b.config["groups"]["pair"]["id"])
        self.assertNotEqual(debt["period"], fees.month(self.now))
        args = dict(
            groupRef=debt["groupRef"],
            period=debt["period"],
            unknownMicros=debt["unknownMicros"],
            actualMicros=1200,
            verified=True,
        )
        with self.assertRaises(rules.Invalid):
            change(b, "reconcile", name="pair", **args)
        change(b, "reconcile", **args)
        with self.assertRaises(rules.Invalid):
            change(b, "reconcile", **args)
        self.assertFalse(b.snapshot()["unsettled"])
        self.assertEqual(
            b.snapshot()["groups"]["pair"]["spending"]["usedMicros"], 0
        )

    def test_late_response_preserves_new_windows_and_ownership(self):
        older = self.begin()
        newer = self.begin()
        for ref, left in ((newer, 1), (older, 8)):
            self.b.finish(
                ref,
                self.result
                | dict(
                    windows=[
                        dict(
                            unit="tokens",
                            remaining=left,
                            limit=10,
                            observed=self.now,
                            reset=self.now + 1,
                        )
                    ]
                ),
            )
        snap = self.b.snapshot()
        self.assertEqual(snap["groups"]["pair"]["recent"]["requestRef"], newer)
        w = snap["accounts"]["alpha"]["tightest"]
        self.assertEqual(w["remaining"], 1)
        self.assertTrue(w["warning"])
        self.now += 1
        a = self.b.snapshot()["accounts"]["alpha"]
        self.assertTrue(a["windows"][0]["waiting"])
        self.assertIsNone(a["tightest"])

    def test_clock_reversal_closes_time_dependent_access(self):
        self.b.finish(self.begin(), self.result)
        self.now -= 120
        self.reload()
        self.assertFalse(self.b.snapshot()["clockValid"])
        with self.assertRaises(rules.Invalid):
            self.begin()

    def test_partial_meter_is_not_billed_as_success(self):
        ref = self.begin()
        self.b.finish(
            ref, dict(status=502, reason="incomplete", observed={"input": 6})
        )
        last = self.b.state["totals"][self.alpha]["last"]
        self.assertEqual(last["observed"], {"input": 6})
        self.assertNotIn("input", last)
        self.assertTrue(self.b.snapshot()["unsettled"])
        self.assertEqual(self.b.query({})["summary"]["priced"], 0)

    def test_rename_preserves_reference_and_selected_account(self):
        b = self.b
        b.finish(self.begin(), self.result)
        before = b.config["accounts"]["alpha"]
        change(
            b,
            "account",
            name="alpha",
            ref=self.alpha,
            target=before["target"],
            scope=before["scope"],
            model=before["model"],
            newName="甲",
        )
        self.assertEqual(b.config["groups"]["pair"]["selected"], "甲")
        self.assertEqual(b.snapshot()["accounts"]["甲"]["usage"]["requests"], 1)
        self.assertEqual(
            b.query({"breakdown": "account"})["breakdown"][0]["key"], self.alpha
        )
        self.assertEqual(
            b.query({"breakdown": "model"})["breakdown"][0]["key"], "o3"
        )

    def test_readback_failure_and_credential_revision_recovery(self):
        b = self.b
        b.state["readings"][self.alpha] = {"cost": {"usd": 3}}
        b._save("status.json", b.state)
        account = b.config["accounts"]["alpha"]
        old = b._save

        def failure(filename, *args):
            if filename == "status.json":
                raise OSError
            old(filename, *args)

        with mock.patch.object(b, "_save", side_effect=failure):
            with self.assertRaises(OSError):
                change(
                    b,
                    "account",
                    name="alpha",
                    target=account["target"],
                    model=account["model"],
                    scope=account["scope"],
                    ref=self.alpha,
                    call=secrets.token_hex(20),
                )
        self.assertTrue(b.uncertain)
        with self.assertRaises(rules.Invalid):
            self.begin()
        self.reload()
        self.assertNotIn(self.alpha, self.b.state["readings"])

    def test_qualified_models_and_manual_lock(self):
        b = self.b

        def names():
            return [v["id"] for v in b.models(self.proof)["data"]]

        self.assertIn("pair", names())
        change(
            b,
            "group",
            name="pair",
            members=["alpha"],
            monthCents=0,
            inputPriceMicros=0,
            outputPriceMicros=0,
        )
        self.assertNotIn("pair", names())
        with self.assertRaises(rules.PriceRefusal):
            self.begin()

    def test_confined_billing_and_skipped_attempt_time(self):
        b = self.b
        proof = secrets.token_hex(18)
        spec = export_config()
        args = dict(
            name="Gemini",
            scope="sample",
            model="demo",
            target="gemini",
            call=secrets.token_hex(17),
            billing=proof,
            multiPeriod=True,
        )
        for field, value in (
            ("maxBytes", 0),
            ("maxBytes", True),
            ("table", "other.xxx.invalid"),
            ("project", "../x"),
        ):
            with self.assertRaises(rules.Invalid):
                change(
                    b, "account", **args, exportBilling=spec | {field: value}
                )
        change(b, "account", **args, exportBilling=spec)
        job = relay.lookup_jobs(b, "Gemini", True)
        self.assertEqual(
            [relay._key(x) for x in job[-1]],
            ["model", "export", "exportWeek", "exportMonth"],
        )
        self.assertNotEqual(job[-1][0]["proof"], proof)
        self.assertTrue(all(x["proof"] == proof for x in job[-1][1:]))
        fake = mock.Mock()
        fake.send = mock.AsyncMock(
            side_effect=[
                dict(status=200),
                dict(
                    status=200,
                    start=self.now,
                    end=self.now,
                    currency="USD",
                    cost=1.75,
                    credits=-0.5,
                    exported=self.now,
                    billedBytes=900,
                ),
                dict(status=429, retryAfter=90),
            ]
        )
        result = asyncio.run(relay.refresh(fake, job[-1]))
        self.assertEqual(relay.save_reading(b, job, result), "failed")
        reading = b.snapshot()["accounts"]["Gemini"]["reading"]
        self.assertEqual(reading["export"]["credits"], -0.5)
        self.assertTrue(reading["exportMonth"]["skipped"])
        self.assertNotIn("attempt", reading["exportMonth"])
        self.assertIsNone(relay.lookup_jobs(b, "Gemini", True))
        for x in (proof, spec["table"], spec["queryProject"]):
            self.assertNotIn(x, b.path.read_text() + json.dumps(b.snapshot()))

    def test_upload_revision_invalidates_old_approval(self):
        async def stage():
            ctl = server.Control(self.b)
            self.addCleanup(ctl.worker.shutdown)
            offer = await ctl.updates.upload("web-test", feed())
            change(self.b, "runtime", backgroundEnabled=False)
            with self.assertRaises(rules.Conflict):
                ctl.updates.consume(offer, "panel")
            self.assertIsNone(ctl.updates.state("web-test")["pending"])

        asyncio.run(stage())


class Interrupted(BaseException):
    """Simulate abrupt process termination outside regular I/O recovery."""


class RouteLifecycleTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        for leaf in ("data", "history"):
            (root / leaf).mkdir(mode=0o700)
        self.b = store.Board(
            root / "data", root / "history", secrets.token_bytes(32)
        )
        self.proof = populate(self.b)["issued"]

    def test_rename_does_not_thaw_denied_credential(self):
        b = self.b
        ref, _ = b.begin(self.proof, "responses", "pair", False, {})
        original = b.config["accounts"]["alpha"]
        change(
            b,
            "account",
            name="alpha",
            newName="renamed",
            ref=original["id"],
            target=original["target"],
            model=original["model"],
            scope=original["scope"],
        )
        b.finish(ref, dict(status=403))
        with self.assertRaises(rules.Invalid):
            b.begin(self.proof, "responses", "pair", False, {})
        self.assertNotIn(
            "pair", [m["id"] for m in b.models(self.proof)["data"]]
        )

    def test_group_and_expanded_history_remain_isolated_after_edit(self):
        b = self.b
        stats = change(
            b,
            "grant",
            role="stats",
            groups=["pair"],
            accountTotals=True,
            name="scope",
        )["issued"]
        for name in ("pair", "shared"):
            change(b, "group", name=name, members=["gamma"])
            ref, _ = b.begin(self.proof, "responses", name, False, {})
            b.finish(ref, dict(status=200))
        scoped = b.statistics(stats)
        self.assertEqual(scoped["accounts"]["gamma"]["usage"]["requests"], 1)
        self.assertEqual(b.statistics(stats, {})["summary"]["requests"], 1)
        hidden = b.config["groups"]["shared"]["id"]
        self.assertEqual(
            b.statistics(stats, {"groupRef": hidden})["summary"]["requests"], 0
        )

    def test_retention_intervals_survive_restart_and_clear(self):
        b = self.b
        change(b, "runtime", historyEnabled=False)
        with mock.patch.object(b, "clock", return_value=b.clock() + 3600):
            change(b, "runtime", historyEnabled=True)
        other = store.Board(b.data, b.history.path.parent, b.key)
        (pause,) = other.query({})["gaps"]
        self.assertTrue(pause["paused"])
        self.assertGreaterEqual(pause["end"] - pause["start"], 3600)
        self.assertNotIn("count", pause)
        change(other, "clearHistory")
        self.assertFalse(other.query({})["gaps"])

    def test_reject_inference_credential_as_export_proof(self):
        value = secrets.token_hex(32)
        with self.assertRaises(rules.Invalid):
            change(
                self.b,
                "account",
                name="billing",
                scope="project",
                model="model",
                target="gemini",
                exportBilling=export_config(),
                call=value,
                billing=value,
            )
        self.assertNotIn(value, self.b.path.read_text())

    def test_grant_rotation_preserves_scope_without_reissuing_permissions(self):
        b = self.b
        old = change(
            b,
            "grant",
            role="stats",
            groups=["pair"],
            name="analyst",
            accountTotals=True,
        )
        ref = old["ref"]
        before = b.config["grants"][ref].copy()
        result = change(
            b, "rotateGrant", ref=ref, groups=["shared"], role="admin"
        )
        after = b.config["grants"][ref]
        self.assertEqual(after, before | {"digest": after["digest"]})
        self.assertNotEqual(after["digest"], before["digest"])
        self.assertNotIn(
            result["issued"], json.dumps(b.snapshot()) + b.path.read_text()
        )
        with self.assertRaises(rules.Invalid):
            b.statistics(old["issued"])
        self.assertEqual(
            list(b.statistics(result["issued"])["groups"]), ["pair"]
        )
        change(b, "revoke", ref=ref)
        with self.assertRaises(rules.Invalid):
            change(b, "rotateGrant", ref=ref)

    def test_device_quit_challenge_and_remote_authority_are_rechecked(self):
        import base64

        from cryptography.hazmat.primitives.hashes import SHA1
        from cryptography.hazmat.primitives.twofactor.totp import TOTP

        b = self.b
        now = int(b.clock())
        b.clock = lambda: now
        seed = change(b, "enroll")["enrollment"]
        otp = TOTP(base64.b32decode(seed), 6, SHA1(), 30)
        change(b, "bind", otp=otp.generate(now).decode())
        admin = change(b, "grant", name="control", role="admin")
        now += 31

        async def exercise():
            ctl = server.Control(b)
            self.addCleanup(ctl.worker.shutdown)
            auth = dict(proof=admin["issued"], actor=admin["ref"])
            cmd = dict(
                op="runtime",
                revision=b.config["revision"],
                historyEnabled=False,
            )
            offer = await ctl.call(cmd, **auth)
            self.assertIn("impact", offer)
            change(b, "revoke", ref=admin["ref"])
            with self.assertRaises(rules.Invalid):
                await ctl.call(
                    cmd
                    | dict(
                        challenge=offer["challenge"],
                        otp=otp.generate(now).decode(),
                    ),
                    **auth,
                )
            self.assertTrue(b.config["historyEnabled"])
            stop = dict(
                op="stop",
                revision=b.config["revision"],
                confirmed=True,
                serviceInstance=ctl.life.instance_id,
            )
            with self.assertRaises(rules.Invalid):
                await ctl.call(stop, True)
            self.assertFalse(ctl.life.closing)
            result = await ctl.call(
                stop | dict(otp=otp.generate(now).decode()), True
            )
            self.assertTrue(result["accepted"])
            self.assertEqual(b.audit[0]["result"], "requested")
            self.assertEqual(ctl.quit_operation, result["operationId"])

        asyncio.run(exercise())
