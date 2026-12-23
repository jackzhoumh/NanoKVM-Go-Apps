"""Regressions for routing, accounting, audit and synthetic authorization."""

import asyncio
import copy
import json
import os
import secrets
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from dashboard import fees, history, identity, relay, rules, server, store
from shared import storage
from test_dashboard import change, populate


class PolicyTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        root = Path(folder.name)
        for sub in ("data", "history"):
            (root / sub).mkdir(mode=0o700)
        self.board = store.Board(
            root / "data", root / "history", secrets.token_bytes(32)
        )
        self.proof = populate(self.board)["issued"]

    def request(self, group="pair"):
        return self.board.begin(self.proof, "responses", group, True, {})

    def grant(self, **options):
        return change(
            self.board,
            "grant",
            role="stats",
            name="probe",
            groups=["pair"],
            **options,
        )["issued"]

    def test_billing_scopes_and_manual_review(self):
        board = self.board
        old, _ = self.request()
        first, one = self.request()
        board.finish(first, dict(status=402))
        board.finish(old, dict(status=200))
        self.assertEqual(
            board.snapshot()["accounts"]["alpha"]["health"]["reason"],
            "billingUnknown",
        )
        second, two = self.request()
        self.assertNotEqual(one["proof"], two["proof"])
        self.assertEqual(
            board.snapshot()["switches"][0]["reason"], "billingUnknown"
        )
        with self.assertRaises(rules.Invalid):
            self.request("shared")
        board.finish(second, dict(status=429, reason="exhausted"))
        with self.assertRaises(rules.Invalid):
            self.request()
        change(
            board,
            "verifyBilling",
            billingRevision=board.snapshot()["accounts"]["alpha"]["health"][
                "billingRevision"
            ],
            name="alpha",
            ref=board.config["accounts"]["alpha"]["id"],
            verified=True,
        )
        third, actual = self.request()
        self.assertEqual(actual["proof"], one["proof"])
        board.finish(third, dict(status=403))
        with self.assertRaises(rules.Invalid):
            self.request()

    def test_shared_account_scopes(self):
        b = self.board
        for group in ("pair", "shared"):
            ref, _ = self.request(group)
            b.finish(ref, dict(status=200, usage=dict(input=13, output=7)))
        a = b.config["accounts"]["alpha"]
        b.state["readings"][a["id"]] = {
            "success": b.clock(),
            "cost": {"usd": 22},
        }
        for shared, official in (
            (False, False),
            (True, False),
            (False, True),
            (True, True),
        ):
            grant = self.grant(accountTotals=shared, officialReadings=official)
            snapshot = b.statistics(grant)
            account = snapshot["accounts"]["alpha"]
            self.assertEqual(account["usage"]["requests"], 2 if shared else 1)
            self.assertEqual(
                b.statistics(grant, {})["summary"]["requests"],
                2 if shared else 1,
            )
            self.assertEqual("reading" in account, official)
            self.assertNotIn("last", account["usage"])
            self.assertNotIn("gamma", json.dumps(snapshot))
            if not shared:
                denied = b.statistics(
                    grant, {"groupRef": b.config["groups"]["shared"]["id"]}
                )
                self.assertEqual(denied["summary"]["requests"], 0)
        self.assertEqual(
            b.query({"project": a["scope"]})["summary"]["requests"], 2
        )
        with self.assertRaises(rules.Invalid):
            change(
                b,
                "grant",
                name="bad",
                role="invoke",
                groups=["pair"],
                officialReadings=True,
            )

    def test_precharge_unknown_reconciliation_and_month(self):
        b = self.board
        change(b, "group", name="pair", members=["alpha"], monthCents=1000)
        first, _ = self.request()
        with self.assertRaisesRegex(rules.PriceRefusal, "budget"):
            self.request()
        b.finish(first, dict(outcome="cancelled", attempts=0))
        second, _ = self.request()
        b.finish(second, dict(outcome="unknown", attempts=1))
        change(b, "clearHistory")
        stamp = b.clock()
        b.clock = lambda: stamp + 31
        current = b.snapshot()["groups"]["pair"]["spending"]
        self.assertEqual(current["unknownMicros"], 10000000)
        with self.assertRaises(rules.PriceRefusal):
            self.request()
        change(
            b,
            "reconcile",
            name="pair",
            period=current["period"],
            verified=True,
            unknownMicros=current["unknownMicros"],
            actualMicros=500000,
        )
        self.assertEqual(
            b.snapshot()["groups"]["pair"]["spending"]["remainingMicros"],
            9500000,
        )
        stamp = b.clock()
        b.clock = lambda: stamp + 32 * 86400
        self.proof = change(
            b, "grant", name="next", groups=["pair"], role="invoke"
        )["issued"]
        new, _ = self.request()
        b.finish(
            new, dict(status=200, estimatedUsd=0.03, priceVersion=fees.VERSION)
        )
        self.assertEqual(
            b.snapshot()["groups"]["pair"]["spending"]["usedMicros"], 30000
        )

    def test_old_group_and_unassigned_history(self):
        b = self.board
        cfg = copy.deepcopy(b.config)
        cfg.pop("identities")
        for key in (
            "priceSlots",
            "pricePaused",
            "priceAutoUpdate",
            "priceUpdateHours",
        ):
            cfg.pop(key)
        cfg.update(
            version=1, checkUpdates=True, autoUpdate=True, updateHours=24
        )
        for g in cfg["groups"].values():
            for k in ("id", *fees.FIELDS):
                g.pop(k, None)
        storage.write(b.path, cfg)
        path = b.history.path
        with sqlite3.connect(path) as db:
            db.execute(history.CREATE.split(",groupRef")[0] + ")")
            db.execute(
                "INSERT INTO calls(stamp,account,requestRef) VALUES (?,?,?)",
                (1, cfg["accounts"]["alpha"]["id"], "legacy"),
            )
        os.chmod(path, 0o600)
        self.board = b = store.Board(b.data, path.parent, b.key)
        self.assertEqual(b.config["version"], 4)
        self.assertFalse(b.config["priceAutoUpdate"])
        with self.assertRaises(rules.PriceRefusal):
            self.request()
        proof = self.grant()
        self.assertFalse(b.statistics(proof, {})["summary"])
        change(b, "group", name="pair", members=["alpha"])
        ref, _ = self.request()
        b.finish(ref, dict(status=200))
        self.assertEqual(b.statistics(proof, {})["summary"]["requests"], 1)
        self.assertEqual(b.query({})["summary"]["requests"], 2)

    def test_refused_audit_and_interrupted_intents(self):
        b = self.board
        with self.assertRaises(rules.Invalid):
            change(b, "deleteAccount", name="alpha")
        entry = b.audit[0]
        self.assertEqual(entry["result"], "denied")
        self.assertEqual(
            entry["objectRef"], b.config["accounts"]["alpha"]["id"]
        )
        ref = b.requested("panel", {"op": "refresh"})
        recovered = store.Board(b.data, b.history.path.parent, b.key)
        self.assertEqual(recovered.audit[0]["operationId"], ref)
        self.assertEqual(recovered.audit[0]["result"], "unknown")
        self.assertNotIn(self.proof, json.dumps(recovered.audit))
        before = b.config["revision"]
        with mock.patch.object(b, "_save", side_effect=OSError):
            with self.assertRaises(OSError):
                change(b, "runtime", externalEnabled=False)
        self.assertEqual(b.config["revision"], before)

    def test_prices_and_midflight_edit(self):
        b = self.board
        change(b, "group", name="pair", members=["alpha"], inputPriceMicros=1)
        with self.assertRaisesRegex(rules.PriceRefusal, "price"):
            self.request()
        change(b, "group", name="pair", members=["alpha"])
        ref, job = self.request()
        change(b, "group", name="pair", members=["beta"])
        b.finish(ref, dict(status=200))
        self.assertEqual(
            b.snapshot()["groups"]["pair"]["recent"]["account"],
            b.config["accounts"]["alpha"]["id"],
        )
        self.assertNotEqual(self.request()[1]["proof"], job["proof"])

    def test_rejected_price_and_failed_settlement_hold(self):
        b = self.board
        for body in (
            {"n": 2},
            {"service_tier": "unverified"},
            {"generationConfig": {"candidateCount": 2}},
        ):
            with self.assertRaisesRegex(rules.PriceRefusal, "unknownPrice"):
                b.begin(self.proof, "responses", "pair", False, body)
        self.assertFalse(b.state["active"])
        ref, _ = self.request()
        with mock.patch.object(b, "_save", side_effect=OSError):
            with self.assertRaises(OSError):
                b.finish(
                    ref,
                    dict(status=200, estimatedUsd=1, priceVersion=fees.VERSION),
                )
        self.assertIn(ref, b.state["active"])
        self.assertEqual(
            b.snapshot()["groups"]["pair"]["spending"]["heldMicros"], 10000000
        )
        recovered = store.Board(b.data, b.history.path.parent, b.key)
        self.assertEqual(
            recovered.snapshot()["groups"]["pair"]["spending"]["unknownMicros"],
            10000000,
        )
        self.assertEqual(recovered.query({})["summary"]["requests"], 1)

    def test_expanded_grant_does_not_follow_alias_reuse(self):
        b = self.board
        grant = self.grant(officialReadings=True, accountTotals=True)
        alpha = b.config["accounts"]["alpha"]
        before = b.statistics(grant)["accounts"]["alpha"]
        self.assertIn("reading", before)
        change(b, "group", name="pair", members=["beta"])
        change(b, "group", name="shared", members=["gamma"])
        change(b, "deleteAccount", name="alpha")
        change(
            b,
            "account",
            name="alpha",
            scope="new",
            model="o3",
            target="responses",
            call=secrets.token_hex(12),
        )
        change(b, "group", name="pair", members=["alpha"])
        after = b.statistics(grant)["accounts"]["alpha"]
        self.assertNotEqual(after["ref"], alpha["id"])
        self.assertNotIn("reading", after)

    def test_multiple_periods_keep_success(self):
        b = self.board
        change(
            b,
            "account",
            name="team",
            scope="test",
            target="xai",
            model="grok-3",
            project=secrets.token_hex(3),
            billing=secrets.token_hex(16),
            multiPeriod=True,
        )
        job = relay.lookup_jobs(b, "team", True)
        self.assertEqual(
            [relay._key(j) for j in job[-1]],
            ["usage", "usageWeek", "usageMonth", "balance", "invoices"],
        )
        host = mock.Mock()
        host.send = mock.AsyncMock(
            side_effect=[
                dict(
                    status=200,
                    start=int(b.clock()) // 86400 * 86400,
                    end=int(b.clock()),
                    rows=[
                        {
                            "group": ["tokens", 10],
                            "dataPoints": [{"values": [1]}],
                        }
                    ],
                ),
                dict(status=403),
                dict(status=200, start=0, end=1, rows=[]),
                dict(status=200, balanceCents=305),
                dict(status=200, paidCents=135, paidCount=1, start=0, end=1),
            ]
        )
        result = asyncio.run(relay.refresh(host, job[-1]))
        self.assertEqual(relay.save_reading(b, job, result), "failed")
        reading = b.snapshot()["accounts"]["team"]["reading"]
        self.assertEqual(reading["balance"]["prepaidUsd"], 3.05)
        self.assertEqual(reading["invoices"]["paidUsd"], 1.35)
        self.assertTrue(reading["usageWeek"]["stale"])
        self.assertFalse(reading["usage"]["stale"])
        # A still-recent successful read is no longer the current day.
        stamp = int(b.clock())
        b.state["readings"][b.config["accounts"]["team"]["id"]]["usage"][
            "start"
        ] = stamp - 86400
        self.assertTrue(
            b.snapshot()["accounts"]["team"]["reading"]["usage"]["stale"]
        )


class IdentityTest(unittest.IsolatedAsyncioTestCase):
    async def test_one_refresh_and_upstream_revocation(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        root = Path(folder.name)
        for sub in ("data", "history"):
            (root / sub).mkdir(mode=0o700)
        board = store.Board(
            root / "data", root / "history", secrets.token_bytes(32)
        )
        ctl = server.Control(board)
        self.addCleanup(ctl.worker.shutdown)

        async def invoke(op, **values):
            return await ctl.call(
                dict(
                    op=op,
                    name="trial",
                    confirmed=True,
                    revision=board.config["revision"],
                    **values,
                ),
                True,
            )

        with self.assertRaises(rules.Invalid):
            await invoke("linkStart", provider="OpenAI")
        adapter = mock.Mock(origin="example.invalid")

        def grant():
            return identity.Grant(
                "unit",
                secrets.token_hex(32),
                secrets.token_hex(32),
                int(board.clock()) + 180,
            )

        first = grant()
        adapter.start = mock.AsyncMock(
            return_value=("https://example.invalid/verify", "temporary")
        )
        adapter.receive = mock.AsyncMock(return_value=first)
        adapter.renew = mock.AsyncMock(return_value=grant())
        adapter.revoke = mock.AsyncMock(return_value=True)
        self.enterContext(mock.patch.dict(identity.ADAPTERS, OpenAI=adapter))
        await invoke("linkStart", provider="OpenAI")
        await asyncio.gather(*ctl.identities.tasks.values())
        ref = ctl.identities.view()["trial"]["ref"]
        self.assertNotIn(first.access, board.path.read_text())
        self.assertNotIn(
            first.renewal, json.dumps(await ctl.call({"op": "state"}, True))
        )
        now = board.clock()
        board.clock = lambda: now + 61
        await asyncio.gather(ctl.identities.due(), ctl.identities.due())
        await asyncio.gather(*ctl.identities.tasks.values())
        adapter.renew.assert_awaited_once_with(first.renewal)
        await invoke("linkRevoke", ref=ref)
        await asyncio.gather(*ctl.identities.tasks.values())
        self.assertEqual(ctl.identities.view()["trial"]["status"], "revoked")
        self.assertNotIn("access", board.config["identities"]["trial"])
