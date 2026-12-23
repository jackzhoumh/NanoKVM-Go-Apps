"""Controlled-time tests of login, presence, device decisions and revocation."""

import asyncio
import base64
from pathlib import Path
import secrets
import tempfile
import time
import unittest
from unittest import mock

from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec, utils
import lab
from modules import engine, network, pairing

try:
    from modules import server, sessions
    from tornado.web import HTTPError
except ImportError:
    server = None


@unittest.skipIf(server is None, "系统未提供 Tornado")
class LoginTest(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        fixture = lab.Lab(Path(tmp.name))
        self.app = engine.Engine(
            fixture.vault, fixture.control, fixture.operations
        )
        self.m = server.Manager(
            self.app,
            dict(address=network.LOCAL, network=network.LOCAL + "/32"),
            "test",
        )
        self.addCleanup(self.m.pool.shutdown)
        self.a = self.m.access
        self.n = 0

    def login(self):
        return self.a.pair(self.a.issue())[0]

    def page(self, sid, index, op="join", **kw):
        self.n += 1
        return self.a.realtime(
            sid,
            dict(
                ref=self.a.sessions[sid].ref,
                page="window-number-" + str(index),
                menu="总览",
                op=op,
                seq=self.n,
            )
            | kw,
        )

    async def register(self, name="合成浏览器"):
        k = ec.generate_private_key(ec.SECP256R1())
        raw = k.public_key().public_bytes(
            serialization.Encoding.X962,
            serialization.PublicFormat.UncompressedPoint,
        )
        ident = secrets.token_hex(16)
        sid, _ = await self.a.authenticate(
            "pair",
            dict(
                browser=ident,
                name=name,
                code=self.a.issue(),
                key=base64.b64encode(raw).decode(),
            ),
        )
        return sid, ident, k

    def signed(self, key, ident):
        challenge = self.a.challenge(ident)["challenge"]
        signed = key.sign(challenge.encode(), ec.ECDSA(hashes.SHA256()))
        r, s = utils.decode_dss_signature(signed)
        return dict(
            browser=ident,
            signature=base64.b64encode(
                r.to_bytes(32, "big") + s.to_bytes(32, "big")
            ).decode(),
        )

    async def test_browser_persists_but_login_does_not(self):
        sid, ident, key = await self.register()
        self.a.end(sid, "logout")
        self.a = self.m.access = sessions.Access(self.m)
        data = self.signed(key, ident)
        sid, _ = await self.a.authenticate("login", data)
        with self.assertRaises(HTTPError):
            await self.a.authenticate("login", data)
        other = ec.generate_private_key(ec.SECP256R1())
        with self.assertRaises(HTTPError):
            await self.a.authenticate("login", self.signed(other, ident))
        view = await self.a.manage(sid, "pairings", {})
        self.assertEqual(view["total"], 1)
        self.assertNotIn("key", view["items"][0])
        data = self.signed(key, ident)
        await self.a.manage(
            sid,
            "pairings/revoke",
            dict(target=ident, confirm=True, version=view["version"]),
        )
        self.assertNotIn(sid, self.a.sessions)
        with self.assertRaises(HTTPError):
            await self.a.authenticate("login", data)
        with self.assertRaises(HTTPError):
            await self.a.authenticate("login", self.signed(key, ident))

    async def test_no_silent_eviction(self):
        _, old, _ = await self.register()
        for _ in range(7):
            await self.register()
        before = set(self.a.sessions)
        with self.assertRaises(HTTPError) as err:
            await self.register()
        self.assertEqual(err.exception.status_code, 429)
        self.assertEqual(set(self.a.sessions), before)
        self.a.end(next(iter(before)), "logout")
        await self.register()
        self.assertEqual(self.a.db.page(8)["total"], 9)
        self.assertEqual(self.a.db.get(old)["id"], old)

    async def test_revoke_requires_local_decision(self):
        sid, _, _ = await self.register()
        victim, ident, _ = await self.register()
        self.page(victim, 1)

        async def revoke():
            await self.a.manage(
                sid,
                "pairings/revoke",
                dict(target=ident, version=self.a.db.version, confirm=True),
            )
            return dict(id=self.a.pending_reviews()[0]["id"], approve=True)

        cmd = await revoke()
        with self.assertRaises((ValueError, KeyError)):
            await self.a.manage(sid, "pairings/decision", cmd)
        await self.a.manage(
            "screen", "pairings/decision", cmd | dict(approve=False)
        )
        self.assertIn(victim, self.a.sessions)
        cmd = await revoke()
        self.a.reviews[cmd["id"]]["end"] = time.monotonic() - 1
        with self.assertRaises(ValueError):
            await self.a.manage("screen", "pairings/decision", cmd)
        self.assertIn(victim, self.a.sessions)
        cmd = await revoke()
        await self.a.manage("screen", "pairings/decision", cmd)
        self.assertNotIn(victim, self.a.sessions)
        self.assertEqual(self.a.count(), 0)
        with self.assertRaises(ValueError):
            await self.a.manage("screen", "pairings/decision", cmd)

    async def test_storage_damage_and_quota(self):
        sid, ident, key = await self.register()
        with mock.patch.object(self.app.budget, "write", side_effect=OSError()):
            with self.assertRaises(OSError):
                await self.register()
            self.assertEqual(self.a.db.page(0)["total"], 1)
        path = self.a.db.root / (ident + ".enc")
        path.write_bytes(b"invalid")
        self.assertTrue(self.a.db.page(0)["items"][0]["damaged"])
        with self.assertRaises(HTTPError):
            await self.a.authenticate("login", self.signed(key, ident))
        await self.a.manage(
            "screen",
            "pairings/revoke",
            dict(target="all", version=self.a.db.version, confirm=True),
        )
        self.assertFalse(path.exists())
        self.assertFalse(self.a.sessions)

    async def test_timeout_setting_is_not_retroactive(self):
        sid = self.login()
        s = self.a.sessions[sid]
        self.assertEqual(s.idle, 3600)
        for invalid in (0, True, 49, 2.5):
            with self.assertRaises(ValueError):
                await self.a.manage(
                    sid, "pairings/hours", dict(before=1, hours=invalid)
                )
        await self.a.manage(sid, "pairings/hours", dict(before=1, hours=48))
        other = self.login()
        self.assertEqual(self.a.sessions[other].idle, 48 * 3600)
        self.assertEqual(s.idle, 3600)
        self.assertEqual(pairing.Registry(self.app.vault).hours(), 48)
        self.assertEqual(s.expiry(s.start + 3599.999), "")
        self.assertEqual(s.expiry(s.start + 3600), "idle")
        s.activity = s.start + 48 * 3600 - 1
        self.assertEqual(s.expiry(s.start + 48 * 3600), "absolute")

    async def test_expiry_invalidates_approvals_and_queued_work(self):
        sid = self.login()
        s = self.a.sessions[sid]
        s.activity -= 3599
        old = s.activity
        self.a.validate(sid)
        self.page(sid, 1)
        self.assertEqual(s.activity, old)
        self.a.validate(sid, touch=True)
        self.assertGreater(s.activity, old)
        self.app.plan = dict(owner=sid, summary={"kind": "settings"})
        self.app.upload = dict(owner=sid)
        self.m.external.grant.pending = dict(sid=sid)
        lock = self.m.lock
        async with lock:
            self.m.submit(
                sid,
                "plans",
                dict(requestId=secrets.token_hex(12), baseRevision=0),
                "test",
            )
            await asyncio.sleep(0)
            s.activity -= 3601
            self.a.tick()
        self.assertNotIn(sid, self.a.sessions)
        self.assertFalse(self.m.life.pages)
        self.assertIsNone(self.m.external.grant.pending)
        async with asyncio.timeout(3):
            while self.m.jobs:
                await asyncio.sleep(0.01)
        self.assertIsNone(self.app.plan)
        self.assertIsNone(self.app.upload)
        self.assertEqual(self.app.state["revision"], 0)

    async def test_page_visibility_and_exact_thirty_second_boundary(self):
        sid = self.login()
        s = self.a.sessions[sid]
        for n in range(4):
            self.assertTrue(self.page(sid, n)["live"])
        self.assertEqual(self.page(sid, 4)["reason"], "pages")
        self.page(sid, 4, "replace", target="window-number-0")
        self.assertEqual(self.page(sid, 0, "beat")["reason"], "taken")
        self.assertEqual(len(s.live()), 4)
        for n in range(4):
            self.page(sid, n, "hide")
        self.assertFalse(s.release)
        self.page(sid, 4, "hide")
        first = s.grant
        self.assertTrue(s.release)
        self.assertFalse(self.m.life.pages)
        self.assertTrue(self.page(sid, 4)["live"])
        self.assertFalse(s.release)
        self.assertEqual(first, s.grant)
        self.page(sid, 4, "hide")
        with mock.patch.object(
            time, "monotonic", return_value=s.release - 0.001
        ):
            self.a.tick()
            self.assertEqual(self.a.count(), 1)
        with mock.patch.object(time, "monotonic", return_value=s.release):
            self.a.tick()
            self.assertEqual(self.a.count(), 0)
        self.assertIn(sid, self.a.sessions)

    async def test_concurrent_takeover_is_atomic(self):
        ids = [self.login() for _ in range(5)]
        for sid in ids:
            self.page(sid, 1)
        self.assertEqual(self.a.count(), 3)
        victim = self.a.sessions[ids[0]]
        old = victim.grant
        for sid in ids[3:]:
            self.page(sid, 1, "takeover", target=victim.ref, grant=old)
        reqs = self.a.pending_reviews()
        self.assertEqual(len(reqs), 2)
        results = await asyncio.gather(
            *(
                self.a.manage(
                    "screen",
                    "pairings/decision",
                    dict(id=r["id"], approve=True),
                )
                for r in reqs
            ),
            return_exceptions=True,
        )
        self.assertEqual(
            sum(isinstance(result, ValueError) for result in results), 1
        )
        self.assertTrue(victim.displaced)
        self.assertEqual(self.a.count(), 3)
        self.assertEqual(len(self.a.sessions), 5)
        self.assertFalse(self.page(ids[0], 1, "beat")["live"])
