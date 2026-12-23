"""HTTP authorization and conflict tests, bound to local ephemeral ports."""

import base64
import csv
import io
import json
import os
import secrets
import sqlite3
import tempfile
from pathlib import Path
from unittest import mock

from cryptography.hazmat.primitives.hashes import SHA1
from cryptography.hazmat.primitives.twofactor.totp import TOTP
from dashboard import history, history_export, rules, server, store, web
from test_dashboard import change, populate
from tornado.testing import AsyncHTTPTestCase


class AccessTest(AsyncHTTPTestCase):
    def get_app(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.addCleanup(os.umask, os.umask(0o077))
        root = Path(tmp.name)
        for name in ("data", "history"):
            (root / name).mkdir(mode=0o700)
        self.board = store.Board(
            root / "data", root / "history", secrets.token_bytes(32)
        )
        self.ctl = server.Control(self.board)
        self.addCleanup(self.ctl.worker.shutdown)
        self.context = web.Context(self.ctl)
        self.context.hosts = {"device.invalid"}
        self.headers = {"Host": "device.invalid"}
        self.invoke = populate(self.board)["issued"]
        self.stats = change(
            self.board, "grant", role="stats", groups=["pair"], name="scope"
        )["issued"]
        return web.application(self.context)

    def test_browser_and_api_grants_are_independent(self):
        for value, uri, expected in (
            (self.invoke, "/v1/models", 200),
            (self.invoke, "/stats/v1/state", 401),
            (self.invoke, "/manage/v1/state", 401),
            (self.invoke, "/api/v1/state", 401),
            (self.stats, "/v1/models", 401),
            (self.stats, "/stats/v1/state", 200),
        ):
            response = self.fetch(
                uri, headers=self.headers | {web.AUTH: "Bearer " + value}
            )
            self.assertEqual(response.code, expected)
            self.assertNotIn(value.encode(), response.body)
            self.assertNotIn(b"gamma", response.body)
        self.ctl.life.first_use = True
        self.assertEqual(
            self.fetch(
                "/v1/models",
                headers=self.headers | {web.AUTH: "Bearer " + self.invoke},
            ).code,
            403,
        )

    def test_oem_and_same_origin(self):
        self.context.allowed = mock.AsyncMock(return_value=True)
        response = self.fetch("/api/v1/state", headers=self.headers)
        self.assertEqual(response.code, 200)
        self.assertNotIn(self.invoke.encode(), response.body)
        response = self.fetch(
            "/api/v1/command", method="POST", body="{}", headers=self.headers
        )
        self.assertEqual(response.code, 403)
        response = self.fetch(
            "/api/v1/command",
            method="POST",
            body=json.dumps(dict(op="enroll", confirmed=True, device=True)),
            headers=self.headers
            | {"Origin": "https://device.invalid", "X-Dashboard": "1"},
        )
        self.assertEqual(response.code, 400)
        self.assertNotIn(b"enrollment", response.body)
        response = self.fetch(
            "/api/v1/command",
            method="POST",
            body=json.dumps(dict(op="runtime", revision=-1, confirmed=True)),
            headers=self.headers
            | {"Origin": "https://device.invalid", "X-Dashboard": "1"},
        )
        self.assertEqual(response.code, 409)

    def test_only_single_authenticated_price_body_can_be_staged(self):
        from test_updates import feed

        headers = self.headers | {
            "Origin": "https://device.invalid",
            "X-Dashboard": "1",
            "Content-Type": "application/json",
        }
        self.context.allowed = mock.AsyncMock(return_value=True)
        for url, data, code in (
            ("upload?file=relay", b"ignored", 404),
            ("prices?file=anything", feed(), 400),
            ("prices", b"not-json", 400),
            ("prices", feed(), 200),
        ):
            reply = self.fetch(
                "/api/v1/" + url, method="POST", headers=headers, body=data
            )
            self.assertEqual(reply.code, code)
        offer = json.loads(reply.body)
        self.assertEqual(self.ctl.updates.state()["pending"], offer)
        self.assertFalse(self.ctl.updates.slots)
        self.assertFalse(self.ctl.update_task)
        self.ctl.updates.discard()

    def test_revoke_and_reject_wrong_role_without_dispatch(self):
        self.ctl.host.send = mock.AsyncMock()
        result = self.fetch(
            "/v1/responses",
            method="POST",
            body="{}",
            headers=self.headers | {web.AUTH: "Bearer " + self.stats},
        )
        self.assertEqual(result.code, 401)
        result = self.fetch(
            "/v1/responses",
            method="POST",
            body=json.dumps({"model": "outside"}),
            headers=self.headers | {web.AUTH: "Bearer " + self.invoke},
        )
        self.assertEqual(result.code, 403)
        self.ctl.host.send.assert_not_called()
        self.assertFalse(self.board.state["active"])

    def test_absent_local_gateway_releases_reservation(self):
        reply = self.fetch(
            "/v1/responses",
            method="POST",
            body=json.dumps({"model": "pair", "input": "sample"}),
            headers=self.headers | {web.AUTH: "Bearer " + self.invoke},
        )
        self.assertEqual(reply.code, 503)
        self.assertFalse(self.board.state["active"])
        self.assertFalse(self.board.state["health"])
        self.assertFalse(self.board.snapshot()["unsettled"])
        self.assertEqual(self.board.query({})["summary"]["attempts"], 0)

    def _rows(self):
        b = self.board
        account = b.config["accounts"]["alpha"]["id"]
        group = b.config["groups"]["pair"]["id"]
        db = sqlite3.connect(b.history.path)
        try:
            db.execute(history.CREATE)
            db.executemany(
                "INSERT INTO calls (stamp,account,groupRef,requestRef,model,"
                "input,output,outcome,attempts) VALUES (?,?,?,?,?,2,1,'ok',1)",
                [
                    (3600 * i, account, group, secrets.token_hex(12), "=sample")
                    for i in range(1, 514)
                ],
            )
            db.commit()
        finally:
            db.close()
        return account

    def test_page_keeps_filter_scope_and_append_boundary(self):
        self._rows()
        b = self.board
        filters = {"account": b.config["accounts"]["alpha"]["id"]}
        page = b.query(filters)
        self.assertEqual(len(page["points"]), 512)
        self.assertEqual(page["summary"]["requests"], 513)
        b.history.add(
            dict(
                stamp=514 * 3600,
                requestRef=secrets.token_hex(12),
                **filters,
            )
        )
        query = filters | {"cursor": page["nextCursor"]}
        following = b.query(query)
        self.assertEqual(following["summary"], page["summary"])
        self.assertEqual([p["bucket"] for p in following["points"]], [3600])
        self.assertNotIn("nextCursor", following)
        with self.assertRaises(rules.Conflict):
            b.query(query | {"model": "other"})
        with self.assertRaises(rules.Conflict):
            b.statistics(self.stats, query)
        change(b, "clearHistory")
        with self.assertRaises(rules.Conflict):
            b.query(query)

    def _export(self, **options):
        b = self.board
        cmd = dict(
            op="historyExport",
            kind="summary",
            filters={},
            revision=b.config["revision"],
            historyEpoch=b.config["historyEpoch"],
        )
        return self.fetch(
            "/api/v1/history/export",
            method="POST",
            headers=self.headers
            | {
                "Origin": "https://device.invalid",
                "X-Dashboard": "1",
                "Content-Type": "application/json",
            },
            body=json.dumps(cmd | options),
        )

    def test_export_complete_and_authorized(self):
        account = self._rows()
        self.assertEqual(self._export().code, 401)
        self.context.allowed = mock.AsyncMock(return_value=True)
        self.assertEqual(self._export(kind="details").code, 400)
        response = self._export(filters={"breakdown": "model"})
        self.assertEqual(response.code, 200)
        self.assertIn("attachment", response.headers["Content-Disposition"])

        def decode(reply):
            return list(
                csv.DictReader(io.StringIO(reply.body.decode("utf-8-sig")))
            )

        rows = decode(response)
        self.assertEqual(rows[0]["requests"], "513")
        self.assertEqual(sum(r["kind"] == "hour" for r in rows), 513)
        self.assertIn("'=sample", [r["dimension"] for r in rows])
        self.assertNotIn(account.encode(), response.body)
        b = self.board
        now = int(b.clock())
        b.clock = lambda: now
        seed = change(b, "enroll")["enrollment"]
        otp = TOTP(base64.b32decode(seed), 6, SHA1(), 30)
        change(b, "bind", otp=otp.generate(now).decode())
        now += 31
        token = otp.generate(now).decode()
        approved = json.loads(self._export(kind="details").body)
        params = dict(
            kind="details", challenge=approved["challenge"], otp=token
        )
        self.assertEqual(
            self._export(filters={"end": 4000}, **params).code, 400
        )
        self.assertEqual(self._export(**params).code, 400)
        params["challenge"] = json.loads(self._export(kind="details").body)[
            "challenge"
        ]
        response = self._export(**params)
        self.assertEqual(response.code, 200)
        rows = decode(response)
        self.assertEqual(len(rows), 513)
        self.assertEqual(len({r["requestRef"] for r in rows}), 513)
        self.assertEqual(len({r["account"] for r in rows}), 1)
        self.assertNotIn(account.encode(), response.body)
        self.assertNotIn(seed.encode(), response.body)
        self.assertEqual(self._export(**params).code, 400)
        self.assertFalse(self.ctl.exporting)

    def test_clear_stops_export_between_chunks(self):
        self._rows()
        b = self.board
        stream = history_export.Export(
            b,
            "web-local",
            dict(
                op="historyExport",
                kind="summary",
                filters={},
                revision=b.config["revision"],
                historyEpoch=b.config["historyEpoch"],
            ),
        )
        self.assertIsNone(stream.begin())
        self.assertTrue(stream.chunk())
        self.assertFalse(stream.done)
        change(b, "clearHistory")
        with self.assertRaises(rules.Conflict):
            stream.chunk()
        self.assertFalse(b.history.path.exists())
