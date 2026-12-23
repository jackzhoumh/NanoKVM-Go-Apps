"""HTTP authorization and conflict tests, bound to local ephemeral ports."""

import json
import os
import secrets
import tempfile
from pathlib import Path
from unittest import mock

from dashboard import server, store, web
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
