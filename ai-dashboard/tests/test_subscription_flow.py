"""Loopback-only subscription flows using synthetic, test-scoped adapters."""

import asyncio
import json
import secrets
import tempfile
from dataclasses import replace
from pathlib import Path
from unittest import mock

from dashboard import identity, rules, server, store, web
from tornado.testing import AsyncHTTPTestCase, gen_test

from _tools.ai_gateway import contracts

MODEL = "plan-sample"
RIGHTS = ("usage", "invoke", "switch")


class SyntheticAdapter:
    """Issue isolated grants and require the correct token at every call."""

    origin = "example.invalid"
    switch = True

    def __init__(self, target, clock):
        self.protocols = (contracts.kind(target),)
        self.clock = clock
        self.pending = {}
        self.issued = {}
        self.private = []
        self.reads = []
        self.calls = []
        self.revoked = []
        self.next_status = 200
        self.next_grant = None

    def grant(self, alias, permissions):
        self.next_grant = identity.Grant(
            subject=secrets.token_hex(16),
            workspace=secrets.token_hex(16),
            access=secrets.token_urlsafe(24),
            renewal=secrets.token_urlsafe(24),
            expires=int(self.clock()) + 3600,
            permissions=permissions,
            models=(MODEL,),
        )
        self.alias = alias

    async def start(self, nonce):
        handle = secrets.token_urlsafe(18)
        self.pending[handle] = (nonce, self.alias, self.next_grant)
        self.private.extend((nonce, handle))
        return "https://" + self.origin + "/verify/" + handle, handle

    async def receive(self, handle, nonce):
        expected, alias, grant = self.pending.pop(handle)
        if nonce != expected:
            raise ValueError
        self.private.extend(
            (grant.subject, grant.workspace, grant.access, grant.renewal)
        )
        self.issued[alias] = grant
        return grant

    def _check(self, proof, field):
        for alias, grant in self.issued.items():
            if proof == getattr(grant, field):
                return alias
        raise ValueError("Unexpected or superseded credential")

    async def renew(self, renewal):
        alias = self._check(renewal, "renewal")
        new = replace(
            self.issued[alias],
            access=secrets.token_urlsafe(24),
            renewal=secrets.token_urlsafe(24),
            expires=int(self.clock()) + 7200,
        )
        self.issued[alias] = new
        self.private.extend((new.access, new.renewal))
        return new

    async def revoke(self, renewal):
        alias = self._check(renewal, "renewal")
        del self.issued[alias]
        self.revoked.append(alias)
        return True

    async def read(self, proof, model):
        alias = self._check(proof, "access")
        self.reads.append((alias, model))
        return {
            "status": 200,
            "plan": "Sample",
            "windows": [
                {
                    "period": "5h",
                    "unit": "calls",
                    "remaining": 3 if alias == "first" else 7,
                    "limit": 20,
                    "reset": int(self.clock()) + 1800,
                    "unrelated": proof,
                },
                {"period": "week", "unit": "percent", "usedPercent": 25},
            ],
        }

    async def infer(self, proof, source, model, stream, body, emit):
        alias = self._check(proof, "access")
        self.calls.append((alias, source, model, stream))
        code, self.next_status = self.next_status, 200
        if code != 200:
            return {"status": code, "attempts": 1, "retryAfter": 90}
        for raw in contracts.answer(source, model, stream):
            if stream:
                raw = raw.split(b"data: ", 1)[1]
            await emit(json.loads(raw))
        return {
            "status": 200,
            "attempts": 1,
            "actualModel": model,
            "usage": {"input": 13, "output": 7, "total": 20},
            "unrelated": proof,
        }


class SubscriptionFlowTest(AsyncHTTPTestCase):
    """Drive production management, routing, HTTP and statistics handlers."""

    def get_app(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        for folder in ("data", "history"):
            (self.root / folder).mkdir(mode=0o700)
        self.board = store.Board(
            self.root / "data", self.root / "history", secrets.token_bytes(32)
        )
        self.control = server.Control(self.board)
        self.addCleanup(self.control.worker.shutdown)
        self.control.host.send = mock.AsyncMock(side_effect=AssertionError)
        self.adapters = {
            provider: SyntheticAdapter(target, self.board.clock)
            for provider, target in identity.TARGETS.items()
        }
        self.enterContext(
            mock.patch.dict(identity.ADAPTERS, self.adapters, clear=True)
        )
        ctx = web.Context(self.control)
        ctx.hosts = {"device.invalid"}
        return web.application(ctx)

    async def panel(self, op, **params):
        return await self.control.call(
            {
                "op": op,
                "revision": self.board.config["revision"],
                "confirmed": True,
                **params,
            },
            device=True,
        )

    async def link(self, op, name, expected="ok", **params):
        reply = await self.panel(op, name=name, **params)
        await asyncio.gather(*self.control.identities.tasks.values())
        state = await self.panel(
            "operationStatus", operationId=reply["operationId"]
        )
        self.assertEqual(state["result"], expected)
        return state["objectRef"]

    async def register(self, provider, alias, permissions=RIGHTS):
        adapter = self.adapters[provider]
        adapter.grant(alias, permissions)
        ref = await self.link("linkStart", alias, provider=provider)
        await self.panel(
            "account",
            name=alias,
            scope=alias,
            target=identity.TARGETS[provider],
            model=MODEL,
            identityRef=ref,
        )
        return ref

    async def refresh(self, *names):
        task = await self.panel("refresh", names=list(names))
        await asyncio.gather(*self.control.batch_tasks)
        progress = await self.panel("refreshStatus", batchId=task["batchId"])
        return progress["items"]

    async def request(self, proof, path, expected=200, body=None):
        response = await self.http_client.fetch(
            self.get_url(path),
            method="POST" if body is not None else "GET",
            headers={"Host": "device.invalid", web.AUTH: "Bearer " + proof},
            body=body,
            raise_error=False,
            follow_redirects=False,
        )
        self.assertEqual(response.code, expected)
        self.assertFalse(proof.encode() in response.body)
        self.assertFalse(self.control.host.send.called)
        return response.body

    async def infer(self, proof, protocol, code=200, stream=False):
        # Always exercise the LAN denial, even with a fully capable test
        # adapter. Replay the legacy accounting scenarios only in-process.
        payload = contracts.payload(protocol, "pair", stream, "test")
        before = len(self.board.state["active"])
        await self.request(
            proof,
            contracts.route(protocol, "pair", stream),
            401 if code == 401 else 403,
            payload,
        )
        self.assertEqual(len(self.board.state["active"]), before)
        if code == 401:
            return
        try:
            ref, job = self.board.begin(
                proof, protocol, "pair", stream, json.loads(payload),
                model_api=False,
            )
        except rules.Invalid:
            self.assertEqual(code, 403)
            return
        parsed = contracts.Parsed(protocol, stream)

        async def receive(event):
            parsed.consume(json.dumps(event).encode())

        result = await identity.invoke(job, receive)
        self.board.finish(ref, result)
        self.assertEqual(result["status"], code)
        if code == 200:
            self.assertFalse(parsed.issues())

    async def credentials(self, role="invoke", **params):
        reply = await self.panel(
            "grant", role=role, name=role, groups=["pair"], **params
        )
        return reply["issued"]

    async def pair(self, provider):
        first = await self.register(provider, "first")
        second = await self.register(provider, "second")
        self.assertNotEqual(first, second)
        await self.panel(
            "group", name="pair", members=["first", "second"], auto=True
        )
        await self.panel("runtime", externalEnabled=True, historyEnabled=True)
        return first, second, await self.credentials()

    async def exercise(self, provider):
        adapter = self.adapters[provider]
        fmt = adapter.protocols[0]
        first, second, proof = await self.pair(provider)
        with self.assertRaises(rules.Invalid):
            await self.panel("linkRenew", name="first", ref=second)
        with self.assertRaises(rules.Invalid):
            await self.panel("linkRevoke", name="second", ref=first)
        self.assertEqual(
            await self.refresh("first", "second"),
            {"first": "ok", "second": "ok"},
        )
        self.assertCountEqual(
            adapter.reads, [("first", MODEL), ("second", MODEL)]
        )
        plain = await self.credentials("stats")
        stats = await self.credentials("stats", officialReadings=True)
        restricted = json.loads(await self.request(plain, "/stats/v1/state"))
        self.assertNotIn("windows", restricted["accounts"]["first"])
        official = json.loads(await self.request(stats, "/stats/v1/state"))
        for alias, remaining in (("first", 3), ("second", 7)):
            item = official["accounts"][alias]
            self.assertEqual(item["reading"]["subscription"]["plan"], "Sample")
            rows = {w["period"]: w for w in item["windows"]}
            self.assertEqual(rows["5h"]["remaining"], remaining)
            self.assertEqual(rows["week"]["source"], "subscription")
            self.assertNotIn("unrelated", rows["5h"])
        listed = json.loads(await self.request(proof, "/v1/models"))
        self.assertEqual(listed["data"], [])
        await self.infer(stats, fmt, 401)
        await self.infer(proof, "chat", 403)
        self.assertFalse(adapter.calls)
        await self.infer(proof, fmt)
        adapter.next_status = 429
        await self.infer(proof, fmt, 429)
        self.assertEqual(adapter.calls, [("first", fmt, MODEL, False)] * 2)
        await self.infer(proof, fmt, stream=True)
        self.assertEqual(adapter.calls[-1], ("second", fmt, MODEL, True))
        state = await self.panel("state")
        swap = state["switches"][0]
        self.assertEqual(swap["reason"], "limit")
        self.assertEqual(swap["outcome"], "ok")
        self.assertEqual(swap["actual"], state["accounts"]["second"]["ref"])
        self.assertEqual(swap["previous"], state["accounts"]["first"]["ref"])
        self.assertFalse(state["unsettled"])
        old = adapter.issued["second"]
        await self.link("linkRenew", "second", ref=second)
        self.assertTrue(adapter.issued["second"].access != old.access)
        self.assertEqual(await self.refresh("second"), {"second": "ok"})
        await self.infer(proof, fmt)
        self.assertEqual(adapter.calls[-1], ("second", fmt, MODEL, False))
        summary = json.loads(await self.request(plain, "/stats/v1/history"))
        self.assertEqual(summary["summary"]["requests"], 4)
        self.assertEqual(summary["summary"]["successes"], 3)
        self.assertEqual(summary["summary"]["input"], 39)
        self.assertEqual(summary["summary"]["priced"], 0)
        for alias, ref in (("second", second), ("first", first)):
            await self.link("linkRevoke", alias, ref=ref)
        self.assertEqual(adapter.revoked, ["second", "first"])
        await self.infer(proof, fmt, 403)
        self.assertEqual(len(adapter.calls), 4)
        self.assertFalse(
            json.loads(await self.request(proof, "/v1/models"))["data"]
        )
        self.assertEqual(await self.refresh("second"), {"second": "skipped"})
        state = await self.panel("state")
        self.assertEqual(state["identities"]["second"]["status"], "revoked")
        self.assertFalse(state["accounts"]["second"]["callable"])
        visible = json.dumps([state, official]).encode()
        stored = b"".join(
            p.read_bytes() for p in self.root.rglob("*") if p.is_file()
        )
        for value in adapter.private:
            self.assertFalse(
                value.encode() in visible or value.encode() in stored
            )
        self.assertFalse(self.control.host.send.called)

    @gen_test
    async def test_openai(self):
        await self.exercise("OpenAI")

    @gen_test
    async def test_claude(self):
        await self.exercise("Claude")

    @gen_test
    async def test_antigravity(self):
        await self.exercise("Antigravity")

    @gen_test
    async def test_grok(self):
        await self.exercise("Grok")

    @gen_test
    async def test_identity_and_permission_boundaries(self):
        ref = await self.register("OpenAI", "first", ("usage",))
        adapter = self.adapters["OpenAI"]
        original = adapter.issued["first"]
        # The same subject can have another workspace, but may never silently
        # replace an existing binding or duplicate that workspace's grant.
        adapter.grant("other", RIGHTS)
        adapter.next_grant = replace(
            adapter.next_grant, subject=original.subject
        )
        await self.link("linkStart", "first", expected="failed", ref=ref)
        await self.link("linkStart", "other", provider="OpenAI")
        await self.link(
            "linkStart", "duplicate", expected="failed", provider="OpenAI"
        )
        self.assertNotIn("duplicate", self.board.config["identities"])
        self.assertEqual(await self.refresh("first"), {"first": "ok"})
        self.assertEqual(adapter.reads, [("first", MODEL)])
        for extra in (
            {"target": "gemini"},
            {"model": "outside"},
            {"call": secrets.token_urlsafe(24)},
        ):
            fields = {"target": "responses", "model": MODEL} | extra
            with self.assertRaises(rules.Invalid):
                await self.panel(
                    "account",
                    name="bad",
                    scope="bad",
                    identityRef=ref,
                    **fields,
                )
        with self.assertRaises(rules.Invalid):
            await self.panel("group", name="pair", members=["first"])
        await self.register("Grok", "invoke", ("invoke",))
        self.assertEqual(await self.refresh("invoke"), {"invoke": "skipped"})
        self.assertFalse(self.adapters["Grok"].reads)
        with self.assertRaises(rules.Invalid):
            await self.panel(
                "group", name="pair", members=["invoke"], auto=True
            )
        self.assertFalse(self.control.host.send.called)

    @gen_test
    async def test_permission_error_cannot_select_backup(self):
        _, _, proof = await self.pair("Claude")
        adapter = self.adapters["Claude"]
        adapter.next_status = 403
        await self.infer(proof, "messages", 403)
        await self.infer(proof, "messages", 403)
        self.assertEqual(adapter.calls, [("first", "messages", MODEL, False)])

    @gen_test
    async def test_unconfirmed_revocation_blocks_future_calls(self):
        first, _, proof = await self.pair("Grok")
        adapter = self.adapters["Grok"]
        adapter.revoke = mock.AsyncMock(return_value=False)
        await self.link("linkRevoke", "first", expected="unknown", ref=first)
        state = await self.panel("state")
        self.assertEqual(state["identities"]["first"]["status"], "unknown")
        await self.infer(proof, "responses", 403)
        self.assertFalse(adapter.calls)
        self.assertEqual(await self.refresh("first"), {"first": "skipped"})
        self.assertFalse(adapter.reads)
        with self.assertRaises(rules.Invalid):
            await self.panel("linkRenew", name="first", ref=first)
        self.assertFalse(self.control.host.send.called)

    @gen_test
    async def test_exhausted_registration_is_not_a_second_target(self):
        first, _, proof = await self.pair("OpenAI")
        await self.panel(
            "account",
            name="duplicate",
            scope="different",
            target="responses",
            model=MODEL,
            identityRef=first,
        )
        await self.panel(
            "group",
            name="pair",
            auto=True,
            members=["first", "duplicate", "second"],
        )
        adapter = self.adapters["OpenAI"]
        answer = await adapter.read(adapter.issued["first"].access, MODEL)
        answer["windows"][0]["remaining"] = 0
        adapter.read = mock.AsyncMock(return_value=answer)
        await self.refresh("first")
        await self.infer(proof, "responses")
        self.assertEqual(adapter.calls, [("second", "responses", MODEL, False)])
        snap = await self.panel("state")
        self.assertTrue(snap["accounts"]["duplicate"]["tightest"]["exhausted"])

    @gen_test
    async def test_empty_success_is_unknown(self):
        _, _, proof = await self.pair("OpenAI")
        fake = mock.AsyncMock(
            return_value=dict(
                status=200, attempts=1, usage=dict(input=13, output=7)
            )
        )
        self.adapters["OpenAI"].infer = fake
        await self.infer(proof, "responses", 502)
        self.assertEqual(fake.await_count, 1)
        result = await self.panel("history")
        self.assertEqual(result["summary"]["successes"], 0)
        self.assertEqual(result["summary"]["attempts"], 1)
        self.assertFalse(self.board.state["active"])

    @gen_test
    async def test_terminal_not_released_on_incomplete_or_miscounted_stream(
        self,
    ):
        for provider, target in identity.TARGETS.items():
            source = contracts.kind(target)
            events = [
                json.loads(v.split(b"data: ", 1)[1])
                for v in contracts.answer(source, MODEL, True)
            ]
            for case in ("cut", "duplicate", "wrong-count", "missing"):

                async def infer(*args, frames=events, mode=case):
                    deliver = args[-1]
                    for frame in frames[:-1] if mode == "cut" else frames:
                        await deliver(frame)
                    if mode == "duplicate":
                        await deliver(frames[-1])
                    usage = dict(
                        input=13, output=8 if mode == "wrong-count" else 7
                    )
                    if mode == "missing":
                        usage.pop("input")
                    return dict(status=200, attempts=1, usage=usage)

                agent = mock.Mock()
                agent.infer = infer
                emit = mock.AsyncMock()
                result = await identity.invoke(
                    dict(
                        adapter=agent,
                        proof=secrets.token_hex(16),
                        source=source,
                        model=MODEL,
                        stream=True,
                        body={},
                    ),
                    emit,
                )
                with self.subTest(provider=provider, scenario=case):
                    self.assertEqual(result["outcome"], "unknown")
                    self.assertEqual(result["status"], 502)
                    self.assertNotIn(
                        mock.call(events[-1]), emit.await_args_list
                    )

    @gen_test
    async def test_local_unlink_never_revokes_another_workspace(self):
        ref = await self.register("OpenAI", "first")
        with self.assertRaises(rules.Invalid):
            await self.panel("linkForget", name="first", ref=ref)
        await self.panel("deleteAccount", name="first")
        with self.assertRaises(rules.Invalid):
            await self.panel(
                "linkForget", name="first", ref=secrets.token_hex(8)
            )
        result = await self.panel("linkForget", name="first", ref=ref)
        self.assertEqual(result["revocation"], "localOnly")
        self.assertFalse(self.adapters["OpenAI"].revoked)
        self.assertNotIn("first", self.board.config["identities"])

    @gen_test
    async def test_renewal_cannot_expand_use_or_reset_quota(self):
        first, _, proof = await self.pair("OpenAI")
        adapter = self.adapters["OpenAI"]
        answer = await adapter.read(adapter.issued["first"].access, MODEL)
        answer["windows"][0]["remaining"] = 0
        adapter.read = mock.AsyncMock(return_value=answer)
        await self.refresh("first")
        await self.link("linkRenew", "first", ref=first)
        await self.infer(proof, "responses")
        self.assertEqual(adapter.calls[0][0], "second")
        larger = replace(adapter.issued["first"], models=(MODEL, "new-model"))
        adapter.renew = mock.AsyncMock(return_value=larger)
        await self.link("linkRenew", "first", ref=first, expected="failed")
        self.assertNotIn(
            "new-model", self.board.config["identities"]["first"]["models"]
        )

    @gen_test
    async def test_source_failure_invalidates_window(self):
        await self.pair("OpenAI")
        await self.refresh("first")
        self.adapters["OpenAI"].read = mock.AsyncMock(
            return_value={"status": 503}
        )
        await self.refresh("first")
        snap = self.board.snapshot()["accounts"]["first"]
        self.assertTrue(snap["windows"])
        self.assertTrue(all(w["stale"] for w in snap["windows"]))
        self.assertIsNone(snap["tightest"])
        self.assertIsNone(snap["nextReset"])

    @gen_test
    async def test_panel_receipt_survives_restart(self):
        c = self.control
        b = self.board
        cmd = dict(op="runtime", revision=0, backgroundEnabled=False)
        preview = await c.call(dict(op="preview", command=cmd), True)
        oid = preview["operationId"]
        wire = dict(cmd, operationId=oid, confirmed=True)
        await c.call(wire, True)
        with self.assertRaises(rules.Invalid):
            await c.call(wire, True)
        restored = store.Board(b.data, b.history.path.parent, b.key)
        self.assertFalse(restored.background)
        self.assertEqual(restored.config["revision"], 1)
        self.assertEqual(restored.unread()[0]["operationId"], oid)
        self.assertEqual(restored.unread()[0]["result"], "ok")
        restored.acknowledge(oid)
        self.assertFalse(restored.unread())

    @gen_test
    async def test_four_suppliers_multiple_models_and_explicit_switch(self):
        for provider, protocol in identity.TARGETS.items():
            adapter = self.adapters[provider]
            names = [provider + "1", provider + "2"]
            bindings = {}
            for alias in names:
                adapter.grant(alias, RIGHTS)
                adapter.next_grant = replace(
                    adapter.next_grant, models=(MODEL, "extra")
                )
                identity_ref = await self.link(
                    "linkStart", alias, provider=provider
                )
                row = await self.panel(
                    "account",
                    name=alias,
                    scope=alias,
                    target=protocol,
                    model=MODEL,
                    identityRef=identity_ref,
                )
                await self.panel(
                    "addModel",
                    ref=row["accountRef"],
                    target=protocol,
                    model="extra",
                )
                detail = await self.panel(
                    "accountModels", ref=row["accountRef"]
                )
                bindings[row["accountRef"]] = detail["models"][1]["ref"]
                self.assertEqual(await self.refresh(alias), {alias: "ok"})
                self.assertIn((alias, "extra"), adapter.reads)
            await self.panel(
                "group", name=provider, members=names, bindings=bindings
            )
            group = self.board.config["groups"][provider]
            source, target = bindings
            args = dict(fromRef=source, toRef=target, mode="prefer")
            plan = await self.panel("switchPreview", **args)
            self.assertEqual(plan["items"][0]["model"], "extra")
            self.assertTrue(plan["items"][0]["eligible"])
            await self.panel("switchAccount", groupRefs=[group["id"]], **args)
            await self.panel("runtime", externalEnabled=True)
            grant = await self.panel(
                "grant", role="invoke", groups=[provider], name=provider
            )
            ref, job = self.board.begin(
                grant["issued"], adapter.protocols[0], provider, False, {},
                model_api=False,
            )
            self.assertEqual(job["model"], "extra")
            self.assertEqual(job["proof"], adapter.issued[names[1]].access)
            self.board.finish(ref, dict(status=200))

    @gen_test
    async def test_exhaustion_survives_failure_reset_and_reboot(self):
        await self.pair("OpenAI")
        a = self.adapters["OpenAI"]
        answer = await a.read(a.issued["first"].access, MODEL)
        now = int(self.board.clock())
        first = answer["windows"][0]
        first.update(observed=now, reset=now + 1, remaining=0)
        a.read = mock.AsyncMock(return_value=answer)
        await self.refresh("first")
        a.read = mock.AsyncMock(return_value={"status": 503})
        await self.refresh("first")
        b = self.board
        b.clock = lambda: now + 3

        def problem(board):
            g = board.config["groups"]["pair"]
            return board._candidate(
                g, board.config["accounts"]["first"], board.clock(), {}
            )[1]

        self.assertEqual(problem(b), "exhausted")
        restored = store.Board(
            b.data, b.history.path.parent, b.key, clock=b.clock
        )
        self.assertEqual(problem(restored), "exhausted")
        first.update(remaining=8, reset=now + 400, observed=now - 1)
        a.read = mock.AsyncMock(return_value=answer)
        await self.refresh("first")
        self.assertEqual(problem(b), "exhausted")
        first.update(observed=now + 3)
        await self.refresh("first")
        self.assertIsNone(problem(b))
