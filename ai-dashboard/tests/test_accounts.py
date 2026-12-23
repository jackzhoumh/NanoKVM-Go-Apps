"""Regression tests for supplier accounts, atomic switching and recovery."""

import copy
import secrets
import unittest
from types import SimpleNamespace
from unittest import mock

import test_dashboard
from dashboard import rules, screen, store
from test_dashboard import change, populate


class AccountTest(unittest.TestCase):
    def setUp(self):
        fixture = test_dashboard.BoardTest()
        fixture.setUp()
        self.addCleanup(fixture.doCleanups)
        self.b = fixture.board
        self.key = populate(self.b)["issued"]

    def reload(self):
        b = self.b
        self.b = store.Board(b.data, b.history.path.parent, b.key)
        return self.b

    def add(self, name, scope, **extra):
        change(
            self.b,
            "account",
            name=name,
            target="responses",
            model="o3",
            scope=scope,
            call=secrets.token_hex(24),
            **extra,
        )

    def start(self, group="pair"):
        return self.b.begin(self.key, "responses", group, False, {})[0]

    def test_new_alias_inherits_cooldown(self):
        b = self.b
        b.finish(self.start(), dict(status=429, retryAfter=180))
        self.add("newcomer", "0")
        change(b, "group", name="shared", members=["newcomer"])
        for _ in range(2):
            with self.assertRaises(rules.Invalid):
                self.start("shared")
            self.reload()

    def test_recreated_group_has_no_old_activity(self):
        b = self.b
        ref = self.start()
        old = b.config["groups"]["pair"]["id"]
        change(b, "revoke", ref=next(iter(b.config["grants"])))
        change(b, "deleteGroup", name="pair")
        change(b, "group", name="pair", members=["beta"])
        state = b.snapshot()
        view = SimpleNamespace(status=state, selected="pair")
        lines = screen.Panel._route_lines(view, state["groups"]["pair"])
        self.assertNotIn("在途 alpha", lines)
        self.assertEqual(state["active"][0]["groupRef"], old)
        b.finish(ref, dict(outcome="unknown"))
        self.assertEqual(b.snapshot()["unsettled"][0]["groupRef"], old)

    def test_account_budget_appears_on_panel(self):
        b = self.b
        a = b.config["accounts"]["alpha"]
        change(
            b,
            "account",
            name="alpha",
            ref=a["id"],
            target="responses",
            model="o3",
            scope="0",
            budget=10,
            warn=80,
        )
        b.finish(
            self.start(),
            dict(status=200, estimatedUsd=9, priceVersion=b.prices[0]),
        )
        state = b.snapshot()
        view = SimpleNamespace(status=state, selected="alpha")
        lines = screen.Panel._account_lines(view, state["accounts"]["alpha"])
        self.assertIn("预算提醒", " ".join(lines))
        self.assertIn("90", " ".join(lines))

    def refs(self):
        cfg = self.b.config
        return dict(
            fromRef=cfg["accounts"]["alpha"]["id"],
            toRef=cfg["accounts"]["beta"]["id"],
            mode="lock",
        )

    def test_switch_batch_preflight_and_rollback(self):
        b = self.b
        group_ids = [g["id"] for g in b.config["groups"].values()]
        values = dict(**self.refs(), groupRefs=group_ids)
        before = copy.deepcopy(b.config)
        original = self.start()
        with self.assertRaisesRegex(rules.Invalid, "新增成员"):
            change(b, "switchAccount", **values)
        self.assertEqual(before, b.config)
        values["addRefs"] = [b.config["groups"]["shared"]["id"]]
        with mock.patch.object(b, "_commit", side_effect=OSError):
            with self.assertRaises(OSError):
                change(b, "switchAccount", **values)
        self.assertEqual(before, b.config)
        result = change(b, "switchAccount", **values)
        self.assertEqual(len(result["routes"]), 2)
        self.assertEqual(b.config["revision"], before["revision"] + 1)
        self.assertEqual(
            b.state["active"][original]["account"], values["fromRef"]
        )
        b.finish(original, dict(status=200, attempts=1))
        b = self.reload()
        for name, group in b.config["groups"].items():
            self.assertFalse(group["auto"])
            self.assertEqual(group["selected"], "beta")
            ref = self.start(name)
            self.assertEqual(b.state["active"][ref]["account"], values["toRef"])
            b.finish(ref, dict(status=503, attempts=0))
        change(
            b,
            "switchAccount",
            groupRefs=group_ids,
            fromRef=values["toRef"],
            toRef=values["fromRef"],
            mode="prefer",
        )
        for g in self.reload().config["groups"].values():
            self.assertTrue(g["auto"])
            self.assertEqual(g["members"][0], "alpha")

    def test_credential_reuse_and_bound_model(self):
        b = self.b
        cfg = b.config
        a = cfg["accounts"]["alpha"]
        original = a["id"]
        old_credential = a["call"]
        change(
            b,
            "addModel",
            ref=original,
            model="o3-mini",
            target="chat",
            default=True,
        )
        a = b.config["accounts"]["alpha"]
        self.assertEqual(a["call"], old_credential)
        self.assertEqual(a["id"], original)
        self.assertEqual(a["model"], "o3-mini")
        self.assertNotIn("call", str(a["models"]))
        ref, job = b.begin(self.key, "chat", "pair", False, {})
        self.assertEqual((job["model"], job["target"]), ("o3", "responses"))
        b.finish(ref, dict(status=200))
        with self.assertRaises(rules.Invalid):
            change(
                b, "removeModel", ref=original, modelRef=a["models"][0]["ref"]
            )
        with self.assertRaises(rules.Invalid):
            change(b, "group", name="pair", members=["alpha"])
        change(
            b,
            "group",
            name="pair",
            members=["alpha"],
            bindings={original: a["defaultModelRef"]},
        )
        new_key = secrets.token_hex(30)
        change(
            b,
            "account",
            name="alpha",
            ref=original,
            scope=a["scope"],
            target="chat",
            model="o3-mini",
            call=new_key,
        )
        b = self.reload()
        for name, model in (("pair", "o3-mini"), ("shared", "o3")):
            ref, job = b.begin(self.key, "responses", name, False, {})
            self.assertEqual(job["model"], model)
            self.assertEqual(job["proof"], new_key)
            b.finish(ref, dict(status=200))
        change(
            b,
            "updateModel",
            ref=original,
            modelRef=a["defaultModelRef"],
            enabled=False,
        )
        self.assertEqual(
            [m["id"] for m in b.models(self.key)["data"]], ["shared"]
        )
        with self.assertRaises(rules.Invalid):
            change(b, "addModel", ref=original, model="x", target="gemini")

    def test_alias_collision_and_billing_only(self):
        b = self.b
        a = b.config["accounts"]["alpha"]
        change(
            b,
            "account",
            name="alpha",
            target="messages",
            scope="x",
            billing=secrets.token_hex(20),
        )
        accounts = self.reload().config["accounts"]
        self.assertEqual(accounts["alpha"]["id"], a["id"])
        matches = [v for v in accounts.values() if v["alias"] == "alpha"]
        self.assertEqual(len(matches), 2)
        self.assertTrue(any(not v["models"] for v in matches))
        with self.assertRaises(rules.Invalid):
            self.add("alpha", "another")

    def test_transitive_billing_and_independent_cooldown(self):
        b = self.b
        project = secrets.token_hex(10)
        self.add("bridge", "0", project=project)
        self.add("last", "elsewhere", project=project)
        old, newer = self.start(), self.start()
        b.finish(old, dict(status=402))
        b.finish(newer, dict(status=429, retryAfter=120))
        change(b, "deleteAccount", name="bridge")
        self.add("late", "elsewhere")
        b = self.reload()
        x = b.snapshot()["accounts"]
        for name in ("alpha", "gamma", "last", "late"):
            self.assertTrue(x[name]["health"]["billing"])
        self.assertFalse(x["beta"]["health"])
        cmd = dict(
            name="alpha",
            ref=x["alpha"]["ref"],
            verified=True,
            billingRevision=x["alpha"]["health"]["billingRevision"],
        )
        with self.assertRaises(rules.Conflict):
            change(b, "verifyBilling", **(cmd | {"billingRevision": "old"}))
        preview = b.preview(cmd | {"op": "verifyBilling"})
        self.assertTrue(any("late" in s for s in preview))
        change(b, "verifyBilling", **cmd)
        for n, a in self.reload().snapshot()["accounts"].items():
            self.assertFalse(a["health"].get("billing"))
            if n != "beta":
                self.assertGreater(a["health"]["until"], b.clock())

    def test_legacy_migration_keeps_ids_and_key(self):
        from shared import storage

        b = self.b
        old = copy.deepcopy(b.config)
        old["version"] = 3
        for a in old["accounts"].values():
            for k in ("alias", "models", "defaultModelRef"):
                del a[k]
        for g in old["groups"].values():
            del g["bindings"]
        storage.write(b.path, old)
        loaded = self.reload()
        self.assertEqual(loaded.config["version"], 4)
        self.assertEqual(
            loaded.config["groups"]["pair"]["id"], old["groups"]["pair"]["id"]
        )
        self.assertEqual(
            loaded.config["accounts"]["alpha"]["call"],
            old["accounts"]["alpha"]["call"],
        )
        self.assertEqual(self.reload().config, loaded.config)

    def test_large_batches_invalid_member_and_revision(self):
        from dashboard import accounts

        b = self.b
        for count in (1, 8, 32, 64):
            for i in range(len(b.config["groups"]), count):
                change(b, "group", name=f"new{i}", members=["alpha", "beta"])
            refs = [g["id"] for g in b.config["groups"].values()][:count]
            extra = b.config["groups"]["shared"]["id"]
            values = self.refs() | dict(
                groupRefs=refs,
                addRefs=[extra] if extra in refs and count == 8 else [],
            )
            before = b.config["revision"]
            rows = accounts.switches(b, values | {"revision": before})["items"]
            self.assertGreaterEqual(len(rows), count)
            with self.assertRaises(rules.Invalid):
                change(
                    b,
                    "switchAccount",
                    **(values | {"groupRefs": [*refs, "missing"]}),
                )
            self.assertEqual(before, b.config["revision"])
            change(b, "switchAccount", **values)
            self.assertEqual(len(b.audit[0]["groupRefs"]), count)
            with self.assertRaises(rules.Conflict):
                accounts.switches(b, values | {"revision": before})
            change(
                b,
                "switchAccount",
                mode="prefer",
                groupRefs=refs,
                fromRef=values["toRef"],
                toRef=values["fromRef"],
            )

    def test_missing_prices_and_model_do_not_change_any_route(self):
        from dashboard import accounts

        b = self.b
        change(
            b,
            "group",
            name="shared",
            members=["alpha", "beta"],
            inputPriceMicros=1,
        )
        values = self.refs() | dict(
            groupRefs=[g["id"] for g in b.config["groups"].values()]
        )
        before = copy.deepcopy(b.config)
        summary = accounts.switches(
            b, values | {"revision": before["revision"]}
        )
        self.assertFalse(summary["items"][1]["eligible"])
        with self.assertRaises(rules.Invalid):
            change(b, "switchAccount", **values)
        self.assertEqual(before, b.config)
        change(
            b,
            "account",
            name="different",
            target="responses",
            model="none",
            scope="new",
            call=secrets.token_hex(24),
        )
        values.update(toRef=b.config["accounts"]["different"]["id"])
        with self.assertRaises(rules.Invalid):
            change(b, "switchAccount", **values, addRefs=values["groupRefs"])

    def test_revoked_call_key_does_not_reappear_under_another_name(self):
        b = self.b
        ref, job = b.begin(self.key, "responses", "pair", False, {})
        b.finish(ref, dict(status=401))
        change(
            b,
            "account",
            name="duplicate",
            scope="alt",
            target="responses",
            model="o3",
            call=job["proof"],
        )
        change(b, "group", name="shared", members=["duplicate"])
        self.reload()
        with self.assertRaises(rules.Invalid):
            self.start("shared")
        self.assertNotIn("credentialKey", str(self.b.snapshot()))
        self.assertNotIn("scopeKeys", str(self.b.snapshot()))

    def test_budget_threshold_and_unknown(self):
        from dashboard import monitoring

        base = dict(budget=10, warn=80)
        for value, status in (
            (None, "unknown"),
            (7.9, "ok"),
            (8, "warning"),
            (9, "warning"),
            (10, "exceeded"),
            (12, "exceeded"),
        ):
            result = monitoring.budget(
                base, dict(estimatedUsd=value, priced=1, requests=2)
            )
            self.assertEqual(result["status"], status)
            self.assertEqual(result["unpriced"], 1)
        self.assertEqual(monitoring.budget({"budget": 0}, {})["status"], "off")

    def test_cannot_reuse_stale_confirmation_or_access_unrelated_stats(self):
        b = self.b
        values = self.refs()
        r = b.config["groups"]["shared"]["id"]
        before = change(
            b,
            "grant",
            role="stats",
            name="sample",
            groups=["shared"],
            accountTotals=True,
            officialReadings=True,
        )
        ref = self.start()
        b.finish(ref, dict(status=429))
        ref = self.start()
        b.finish(ref, dict(status=200))
        args = dict(
            op="switchAccount",
            revision=b.config["revision"],
            **values,
            groupRefs=[r],
            addRefs=[r],
        )
        token = b.reserve_panel(args)
        with self.assertRaises(rules.Invalid):
            b.command(
                args
                | {"mode": "prefer", "operationId": token, "confirmed": True}
            )
        change(b, "switchAccount", **values, groupRefs=[r], addRefs=[r])
        stats = b.statistics(before["issued"])["accounts"]["beta"]
        self.assertNotIn("reading", stats)
        self.assertFalse(stats["usage"])
        self.assertNotIn("scopeHolds", str(b.snapshot()))

    def test_default_change_preserves_one_billing_task(self):
        from dashboard import relay

        b = self.b
        self.add("multiple", "separate", billing=secrets.token_hex(28))
        ref = b.config["accounts"]["multiple"]["id"]
        change(b, "addModel", ref=ref, model="o3-mini", target="responses")
        jobs = relay.lookup_jobs(b, "multiple", True)[-1]
        self.assertEqual(
            [j["kind"] for j in jobs], ["model", "model", "usage", "cost"]
        )
        self.assertEqual(len({relay._key(j) for j in jobs}), 4)

    def test_all_sixteen_to_sixty_four_accounts_and_models(self):
        b = self.b
        cfg = copy.deepcopy(b.config)
        for i in range(3, 64):
            b._account(
                cfg,
                dict(
                    name=str(i),
                    scope="batch",
                    model="o3",
                    target="responses",
                    call=secrets.token_hex(24),
                ),
            )
            if i + 1 in (4, 16, 32, 64):
                b._commit(copy.deepcopy(cfg))
                cfg = copy.deepcopy(b.config)
                self.assertEqual(len(self.reload().config["accounts"]), i + 1)
                b = self.b
        from dashboard import accounts

        alpha = cfg["accounts"]["alpha"]["id"]
        for i in range(63):
            accounts.edit_model(
                cfg, dict(op="addModel", ref=alpha, model="model-" + str(i))
            )
        b._commit(cfg)
        with self.assertRaises(rules.Invalid):
            change(b, "addModel", ref=alpha, model="extra")
        self.assertEqual(
            len(self.reload().config["accounts"]["alpha"]["models"]), 64
        )

    def test_upstream_failure_only_cools_the_bound_model(self):
        b = self.b
        alpha = self.refs()["fromRef"]
        change(b, "addModel", ref=alpha, model="o3-mini")
        extra = b.config["accounts"]["alpha"]["models"][-1]["ref"]
        change(
            b,
            "group",
            name="shared",
            members=["alpha"],
            bindings={alpha: extra},
        )
        original = self.start()
        b.finish(original, dict(status=503, reason="upstream"))
        self.reload()
        other = self.start("shared")
        self.assertEqual(self.b.state["active"][other]["account"], alpha)
        fallback = self.start()
        self.assertEqual(
            self.b.state["active"][fallback]["account"], self.refs()["toRef"]
        )

    def test_expired_rate_limit_no_longer_joins_unrelated_accounts(self):
        b = self.b
        project = secrets.token_hex(12)
        self.add("bridge", "0", project=project)
        self.add("other", "new", project=project)
        b.finish(self.start(), dict(status=429, retryAfter=10))
        change(b, "deleteAccount", name="bridge")
        now = b.clock()
        b.clock = lambda: now + 20
        b.finish(self.start(), dict(status=429, retryAfter=30))
        x = b.snapshot()["accounts"]
        self.assertGreater(x["alpha"]["health"]["until"], b.clock())
        self.assertFalse(x["other"]["health"])

    def test_group_only_reader_does_not_receive_an_unbound_default(self):
        b = self.b
        alpha = self.refs()["fromRef"]
        change(b, "addModel", ref=alpha, model="o3-mini", default=True)
        grant = change(b, "grant", role="stats", name="group", groups=["pair"])
        item = b.statistics(grant["issued"])["accounts"]["alpha"]
        self.assertEqual(item["model"], "o3")
        self.assertNotIn("o3-mini", str(item))

    def test_single_and_batch_switch_health_rechecked_at_confirmation(self):
        b = self.b
        group = b.config["groups"]["pair"]
        cmd = dict(
            op="switchAccount",
            **self.refs(),
            revision=b.config["revision"],
            groupRefs=[group["id"]],
        )
        oid = b.reserve_panel(cmd)
        b.preview(cmd)
        b.finish(self.start(), dict(status=429))
        b.finish(self.start(), dict(status=402))
        with self.assertRaises(rules.Invalid):
            b.command(cmd | dict(operationId=oid, confirmed=True))
        self.assertEqual(b.config["groups"]["pair"], group)
        self.assertEqual(b.audit[0]["result"], "denied")
