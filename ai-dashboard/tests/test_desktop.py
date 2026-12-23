"""No account files, outside services or desktop programs are used."""

import asyncio
import ipaddress
import json
import secrets
import unittest
from unittest import mock

from dashboard import desktop, rules


class Stream:
    """Script the official request and notification envelopes."""

    def __init__(self):
        self.incoming = asyncio.Queue()
        self.calls = []
        self.closed = False
        self.identity = dict(type="chatgpt", email=secrets.token_hex(12))
        self.end = "completed"

    async def write_message(self, message):
        method = message["method"]
        self.calls.append(method)
        if method == "initialized":
            return
        result = {
            "initialize": {},
            "account/read": dict(account=self.identity),
            "account/rateLimits/read": {
                "rateLimits": {"primary": {
                    "windowDurationMins": 300, "usedPercent": 0,
                    "resetsAt": 2**32,
                }}
            },
            "thread/start": {"thread": {"id": "sample"}},
            "turn/start": {"turn": {"id": "current"}},
        }
        self.incoming.put_nowait(
            json.dumps({"id": message["id"], "result": result[method]})
        )
        if method == "turn/start":
            for name in ("current", "previous"):
                self.event("item/completed", {
                    "turnId": name, "item": {"type": "agentMessage", "text": name}
                })
            self.event("turn/completed", {
                "turn": {"id": "current", "status": self.end}
            })

    def event(self, method, fields):
        self.incoming.put_nowait(json.dumps({
            "method": method, "params": {"threadId": "sample", **fields}
        }))

    async def read_message(self):
        return await self.incoming.get()

    def close(self):
        self.closed = True


class DesktopTest(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.sessions = desktop.Sessions()
        self.addCleanup(self.sessions.close)
        self.peer = ".".join(map(str, (10, 2, 3, 4)))
        self.connect = self.enterContext(
            mock.patch("tornado.websocket.websocket_connect", new_callable=mock.AsyncMock)
        )
        self.verify = mock.AsyncMock()
        self.key = secrets.token_urlsafe(32)

    async def pair(self, alias, stream):
        self.connect.return_value = stream
        await self.sessions.pair(
            "test", self.peer, dict(alias=alias, port=4545, connectionProof=self.key),
            self.verify,
        )
        request = self.connect.call_args.args[0]
        self.assertTrue(request.validate_cert)
        self.assertFalse(request.follow_redirects)
        self.assertTrue(request.url.startswith("wss://"))
        self.assertNotIn(self.key, request.url)
        return self.sessions.status()[-1]["ref"]

    async def test_unknown_or_restricted_client_cannot_fall_back_to_codex(self):
        rows = desktop.capabilities()
        self.assertEqual([r["client"] for r in rows if r["connect"]], ["codex"])
        self.assertFalse(any(r["verified"] for r in rows))
        for key in [*desktop.RESTRICTED, "unknown", None, {}]:
            with self.assertRaises(rules.Invalid):
                await self.sessions.pair(
                    "test", self.peer, dict(client=key, alias="a", port=4444),
                    self.verify,
                )
        self.verify.assert_not_called()
        self.connect.assert_not_called()

    async def test_account_change_during_quota_read_revokes_session(self):
        stream = Stream()
        ref = await self.pair("x", stream)
        original = stream.write_message

        async def switched(message):
            await original(message)
            if message["method"] == "account/rateLimits/read":
                stream.identity["email"] = secrets.token_hex(12)

        stream.write_message = switched
        with self.assertRaises(rules.Invalid):
            await self.sessions.run("test", dict(op="usage", ref=ref))
        self.assertTrue(stream.closed)
        self.assertFalse(self.sessions.status())

    async def test_pair_read_and_switch(self):
        a, b = Stream(), Stream()
        first = await self.pair("first", a)
        second = await self.pair("second", b)
        self.assertFalse(self.sessions.status("other"))
        await self.sessions.run("test", dict(op="usage", ref=first))
        row = self.sessions.status()[0]
        self.assertEqual(row["windows"][0]["used"], 0)
        self.assertNotIn(self.key, json.dumps(row))
        self.assertNotIn(a.identity["email"], json.dumps(row))
        for owner, ref in [("other", first), ("test", second)]:
            with self.assertRaises(rules.Invalid):
                await self.sessions.run(owner, dict(op="turn", ref=ref, text="ok"))
        self.sessions.select(second)
        for _ in range(2):
            answer = await self.sessions.run("test", dict(
                op="turn", ref=second, text="ok"
            ))
            self.assertEqual(answer, {"text": "current"})
        self.assertEqual(b.calls.count("thread/start"), 1)
        self.assertEqual(b.calls.count("turn/start"), 2)
        self.assertNotIn("turn/start", a.calls)
        self.sessions.forget("test")
        self.assertTrue(a.closed and b.closed)
        self.assertFalse(self.sessions.status())

    async def test_no_retry_and_no_switch_on_failure(self):
        a, b = Stream(), Stream()
        ref = await self.pair("first", a)
        await self.pair("second", b)
        a.end = "failed"
        with self.assertRaises(rules.Invalid):
            await self.sessions.run("test", dict(op="turn", ref=ref, text="ok"))
        self.assertEqual(a.calls.count("turn/start"), 1)
        self.assertNotIn("turn/start", b.calls)
        self.assertIsNone(self.sessions.selected)

    async def test_account_changes_and_denied_authorization(self):
        for identity in (None, {"type": "apiKey"}):
            stream = Stream()
            stream.identity = identity
            with self.assertRaises(rules.Invalid):
                await self.pair("denied", stream)
            self.assertTrue(stream.closed)
        stream = Stream()
        ref = await self.pair("first", stream)
        stream.identity["email"] = secrets.token_hex(12)
        with self.assertRaises(rules.Invalid):
            await self.sessions.run("test", dict(op="turn", ref=ref, text="ok"))
        self.assertTrue(stream.closed)
        self.assertNotIn("turn/start", stream.calls)

    async def test_reject_invalid_targets_before_connect(self):
        for value in (
            "localhost", str(ipaddress.IPv6Address(1)), "example.invalid",
            str(ipaddress.IPv4Address(0)),
        ):
            with self.assertRaises(rules.Invalid):
                await self.sessions.pair(
                    "test", value, dict(alias="x", port=4343), self.verify
                )
        self.connect.assert_not_called()
        self.verify.assert_not_called()
        self.assertFalse(desktop.windows({"rateLimits": {"primary": {}}}))

    async def test_expiry_during_connection(self):
        self.verify.side_effect = lambda *_: self.sessions.close()
        stream = Stream()
        with self.assertRaises(rules.Invalid):
            await self.pair("first", stream)
        self.assertTrue(stream.closed)
        self.assertFalse(self.sessions.status())
