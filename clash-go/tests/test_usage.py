"""Subscription query, confidentiality and scheduling regressions."""

import secrets
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import lab
from modules import codec, core, engine, network, store, transfer, usage
from test_policy import source

_JMS = "https://meter.example/members/getbwcounter.php"
_HEADER = {"subscription-userinfo": "upload=4; download=6; total=100"}


def counters(used=125, day=23):
    return (
        200,
        {},
        codec.encode(
            {
                "monthly_bw_limit_b": 500 * 10**9,
                "bw_counter_b": used * 10**9,
                "bw_reset_day_of_month": day,
            }
        ),
    )


class FormatTest(unittest.TestCase):
    """Validates request choices with synthetic inputs and no DNS lookup."""

    def query(self, replies, **fields):
        item = {}
        usage.configure(item, {"url": "https://meter.example", **fields})
        api = item["usageApi"]
        with mock.patch.object(transfer, "request", side_effect=replies) as get:
            result = usage.query(api, None)
        return result, api, get

    def test_auto_and_access_denied(self):
        result, api, get = self.query([(200, _HEADER, b"")])
        self.assertEqual(result["upload"], 4)
        self.assertEqual(api["format"], "head")
        self.assertEqual(get.call_args.kwargs["method"], "HEAD")
        for status in (401, 403, 429, 500, 302):
            with self.assertRaises(codec.Rejected):
                self.query([(status, {}, b"")])
        for status in (200, 405, 501):
            result, api, get = self.query([(status, {}, b""), counters()])
            self.assertEqual(get.call_count, 2)
            self.assertEqual(api["format"], "jms")
            self.assertEqual(result["resetDay"], 23)
            self.assertNotIn("expire", result)

    def test_nested_and_custom_mapping(self):
        samples = [
            {"used": "3", "total": "4"},
            {"data": {"upload": 0, "download": 3, "total": 4}},
            {
                "data": {
                    "u": 1,
                    "d": 2,
                    "transfer_enable": 4,
                    "expired_at": None,
                }
            },
        ]
        for data in samples:
            result, api, _ = self.query(
                [(405, {}, b""), (200, {}, codec.encode(data))]
            )
            self.assertEqual(result["used"], 3)
            self.assertEqual(api["format"], "json")
        result, _, get = self.query(
            [(200, {}, b'{"a/b":[0.125,2],"t~":45000}')],
            format="json",
            inputUnit="GiB",
            timeUnit="ms",
            mapping={"used": "/a~1b/0", "total": "/a~1b/1", "expire": "/t~0"},
        )
        self.assertEqual(get.call_count, 1)
        self.assertEqual(
            result, {"used": 1 << 27, "total": 2 << 30, "expire": 45}
        )

    def test_bad_data(self):
        for bad in (
            counters(-1),
            counters(day=0),
            counters(day=32),
            (200, {}, b" " * (usage.LIMIT + 1)),
            (200, {}, b'{"bw_counter_b":1,"bw_counter_b":2}'),
            (200, {}, b"<html>"),
            (200, {}, b"[]"),
        ):
            with self.assertRaises(codec.Rejected):
                self.query([bad], url=_JMS)
        for fields in (
            {"used": "/x", "total": "/x"},
            {"total": "/total", "upload": "/u"},
            {"used": "/x~2", "total": "/t"},
            {"total": "/t", "used": "/d", "upload": "/x"},
        ):
            with self.assertRaises(codec.Rejected):
                self.query(
                    [],
                    format="json",
                    mapping=fields,
                    inputUnit="B",
                    timeUnit="s",
                )

    def test_display_units_and_overage(self):
        for unit, scale in usage.SCALES.items():
            shown = usage.display({"used": scale, "total": scale}, unit, False)
            self.assertEqual(shown["used"], "1 " + unit)
            self.assertEqual(shown["percent"], 100)
        self.assertEqual(usage.display({}, "auto", False)["used"], "未知")
        for value, decimal, expected in (
            (0, True, "0 B"),
            (999, True, "999 B"),
            (1000, True, "1 KB"),
            (1024, False, "1 KiB"),
            (1 << 40, False, "1 TiB"),
        ):
            shown = usage.display({"used": value, "total": 0}, "auto", decimal)
            self.assertEqual(shown["used"], expected)
            self.assertIsNone(shown["percent"])
        shown = usage.display({"total": 10, "used": 12}, "B", True)
        self.assertTrue(shown["over"])
        self.assertEqual((shown["balance"], shown["percent"]), ("2 B", 120))


class BindingTest(unittest.TestCase):
    """Exercises real encrypted commits with an emulated transport and clock."""

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.lab = lab.Lab(Path(folder.name))
        self.first = source()
        self.first.update(
            enabled=False,
            url="https://sub.example",
            headers={"Authorization": secrets.token_hex(8)},
        )
        self.second = dict(source(), enabled=False)
        self.lab.vault.save(
            {
                **store.empty(),
                "revision": 1,
                "sources": [self.first, self.second],
            }
        )
        self.sid = self.first["sourceId"]
        self.other = self.second["sourceId"]
        self.app = engine.Engine(self.lab.vault)
        self.get = self.enterContext(
            mock.patch.object(transfer, "request", return_value=counters())
        )
        self.enterContext(
            mock.patch.object(core, "pressure", return_value=False)
        )
        self.enterContext(
            mock.patch.object(network, "interfaces", return_value=[])
        )
        self.clock = self.enterContext(
            mock.patch.object(usage.time, "monotonic", return_value=10)
        )

    def action(self, route, **args):
        return self.app.action(
            route,
            {
                "baseRevision": self.app.state["revision"],
                **args,
            },
            "web",
        )

    def save(self, kind="usage", **args):
        plan = self.action("plans", kind=kind, **args)
        return self.app.apply(plan["planId"], plan, "web")

    def bind(self, **fields):
        return self.save(
            sourceId=self.sid,
            usageApi={"url": _JMS, **fields},
            confirmFetch=True,
        )["sources"][0]

    def test_preview_permission_privacy_and_encryption(self):
        secret = secrets.token_hex(12)
        api = {"url": _JMS + "?id=" + secret, "headers": {"X-Key": secret}}
        args = {"kind": "usage", "sourceId": self.sid, "usageApi": api}
        with self.assertRaises(codec.Rejected):
            self.action("plans", **args)
        self.get.assert_not_called()
        plan = self.action("plans", **args, confirmFetch=True)
        self.assertNotIn(secret, str(plan))
        self.assertFalse(self.app.status()["sources"][0]["usageApi"])
        self.assertEqual(self.get.call_args.kwargs["fields"], {"X-Key": secret})
        with self.assertRaises(engine.Conflict):
            self.app.apply(plan["planId"], plan, "someone")
        self.clock.return_value = 30
        result = self.app.apply(plan["planId"], plan, "web")
        self.assertEqual(self.get.call_count, 1)
        self.assertEqual(self.app.readings[self.sid].due, 630)
        self.assertEqual(result["sources"][0]["usageDisplay"]["used"], "125 GB")
        self.assertNotIn(secret, str(result) + str(self.app.logs))
        vault = self.lab.vault
        self.assertNotIn(
            secret.encode(), (vault.directory / "2.enc").read_bytes()
        )
        self.assertNotIn("usage", vault.load()["sources"][0])
        self.bind()
        self.assertEqual(self.get.call_args.kwargs["fields"], {})

    def test_independent_timer_manual_restart_and_units(self):
        for minutes in (0, False, 1.5, 10081):
            with self.assertRaises(codec.Rejected):
                self.bind(minutes=minutes)
        self.get.assert_not_called()
        with (
            mock.patch.object(core, "compile_state") as compile_state,
            mock.patch.object(self.app, "_apply_network") as network,
        ):
            self.bind(minutes=1)
            self.clock.return_value = 69
            self.app.maintain(1)
            self.assertEqual(self.get.call_count, 1)
            self.clock.return_value = 70
            self.app.maintain(2)
            self.assertEqual(self.get.call_count, 2)
            self.clock.return_value = 85
            self.action("sources/usage", sourceId=self.sid)
            row = self.app.readings[self.sid]
            self.assertEqual(row.due, 145)
            self.assertEqual(self.lab.vault.load()["revision"], 2)
            self.clock.return_value = 91
            info = self.save(usageDisplayUnit="GiB")
            self.assertEqual(
                info["sources"][0]["usageDisplay"]["used"], "116.42 GiB"
            )
            info = self.save(sourceId=self.sid, usageDisplayUnit="MB")
            self.assertEqual(
                info["sources"][0]["usageDisplay"]["used"], "125000 MB"
            )
            self.assertEqual(row.due, 145)
            self.save(sourceId=self.sid, usageApi={"minutes": 10080})
            self.assertEqual(row.due, 91 + 604800)
            self.save(sourceId=self.sid, usageApi={"auto": False})
            self.assertIsNone(row.due)
            self.assertEqual(self.get.call_count, 3)
            compile_state.assert_not_called()
            network.assert_not_called()
        self.app = engine.Engine(self.lab.vault)
        self.assertFalse(self.app.poll_usage())
        self.assertFalse(self.app.status()["sources"][0]["usage"])
        self.action("sources/usage", sourceId=self.sid)
        self.assertFalse(self.app.poll_usage())
        self.save(sourceId=self.sid, usageApi={"auto": True})
        self.assertTrue(self.app.poll_usage())
        self.app = engine.Engine(self.lab.vault)
        self.assertTrue(self.app.poll_usage())
        self.assertFalse(self.app.poll_usage())
        self.assertEqual(self.app.readings[self.sid].due, 91 + 604800)

    def test_duplicates_reorder_copy_delete(self):
        credentials = {"Authorization": secrets.token_hex(8)}
        self.bind(headers=credentials)
        duplicate = {k.lower(): v for k, v in credentials.items()}
        with self.assertRaises(codec.Rejected):
            self.save(
                sourceId=self.other,
                confirmFetch=True,
                usageApi={
                    "url": _JMS,
                    "headers": {**duplicate, "User-Agent": "new"},
                },
            )
        self.assertEqual(self.get.call_count, 1)
        self.save(
            sourceId=self.other,
            confirmFetch=True,
            usageApi={
                "url": _JMS,
                "headers": {"Authorization": secrets.token_hex(8)},
            },
        )
        self.save("order", ids=[self.other, self.sid])
        self.save("copy", sourceId=self.sid)
        self.assertNotIn("usageApi", self.app.state["sources"][-1])
        self.assertEqual(
            self.app.state["sources"][1]["usageApi"]["headers"],
            credentials,
        )
        self.save("delete", sourceId=self.sid)
        self.assertNotIn(self.sid, self.app.readings)
        self.save(sourceId=self.other, usageApi=None)
        self.assertNotIn(self.other, self.app.readings)
        self.assertNotIn("usageApi", self.lab.vault.load()["sources"][0])

    def test_backoff_and_proxy_fail_closed(self):
        self.first["viaProbe"] = "only"
        self.app.state["sources"][0]["viaProbe"] = "only"
        with self.assertRaises(codec.Rejected):
            self.bind()
        self.get.assert_not_called()
        self.app.state["media"] = {"members": ["only"]}
        self.app.channel = {"group": "CLASH-PROBE"}
        self.app.ctrl = mock.Mock()
        self.app.ctrl.current.return_value = "only"
        self.bind(minutes=1)
        self.assertEqual(self.get.call_args.kwargs["proxy"], self.app.channel)
        self.app.channel = None
        self.clock.return_value = 70
        self.assertTrue(self.app.poll_usage())
        self.assertEqual(self.get.call_count, 1)
        row = self.app.readings[self.sid]
        self.assertEqual(row.due, 190)
        self.assertTrue(row.error)
        self.assertEqual(row.sample["values"]["used"], 125 * 10**9)
        self.app.channel = {"group": "CLASH-PROBE"}
        self.get.return_value = counters(0)
        self.clock.return_value = 190
        self.assertTrue(self.app.poll_usage())
        self.assertEqual(row.sample["values"]["used"], 0)
        self.assertIsNone(row.error)
        self.assertEqual(row.due, 250)

    def test_header_only_changes_are_volatile(self):
        self.app.state["sources"][0]["enabled"] = True
        self.bind()
        self.get.return_value = (304, _HEADER, b"")
        with mock.patch.object(core, "compile_state") as compile_state:
            result = self.save("refresh", ids=[self.sid])
            self.assertEqual(result["activeRevision"], 2)
            header = result["sources"][0]
            self.assertEqual(header["usageOrigin"], "subscription")
            self.assertEqual(header["usageDisplay"]["used"], "10 B")
            self.assertNotIn("resetDay", header["usage"])
            self.get.return_value = (200, {}, self.first["body"].encode())
            self.save("refresh", ids=[self.sid])
            self.assertEqual(
                self.app.status()["sources"][0]["usageAt"], header["usageAt"]
            )
            self.get.return_value = (
                200,
                {**_HEADER, "etag": "next"},
                self.first["body"].encode(),
            )
            self.app.next_refresh[self.sid] = (0, 0)
            self.app.state["sources"][0]["interval"] = 900
            self.app.scheduled()
            self.get.return_value = (
                304,
                {"subscription-userinfo": "total=1"},
                b"",
            )
            short = self.save("refresh", ids=[self.sid])["sources"][0]
            self.assertEqual(short["usage"], header["usage"])
            self.assertEqual(
                self.get.call_args.kwargs["fields"]["If-None-Match"], "next"
            )
            self.get.return_value = counters(2)
            item = self.action("sources/usage", sourceId=self.sid)
            self.assertNotIn("upload", item["usage"])
            self.assertEqual(item["usageOrigin"], "jms")
            self.assertEqual(self.app.state["revision"], 2)
            compile_state.assert_not_called()

    def test_failed_replacement_and_expired_review_do_not_publish(self):
        self.bind()
        original = self.app.status()["sources"][0]
        self.get.return_value = counters(1)
        args = {
            "sourceId": self.sid,
            "usageApi": {"url": _JMS + "?new"},
            "confirmFetch": True,
        }
        with (
            mock.patch.object(self.lab.vault, "save", side_effect=OSError()),
            self.assertRaises(OSError),
        ):
            self.save(**args)
        plan = self.action("plans", kind="usage", **args)
        self.clock.return_value += 121
        with self.assertRaises(engine.Conflict):
            self.app.apply(plan["planId"], plan, "web")
        self.assertEqual(self.app.status()["sources"][0], original)
        self.assertEqual(
            self.app.state["revision"], self.lab.vault.load()["revision"]
        )

    def test_late_confirmation_preserves_more_recent_query(self):
        self.bind(minutes=1)
        plan = self.action(
            "plans",
            kind="usage",
            sourceId=self.sid,
            usageApi={"format": "auto"},
            confirmFetch=True,
        )
        self.get.return_value = counters(8)
        self.clock.return_value += 60
        self.app.maintain(60)
        result = self.app.apply(plan["planId"], plan, "web")
        self.assertEqual(result["sources"][0]["usageDisplay"]["used"], "8 GB")
        self.assertEqual(result["activeRevision"], 2)
        self.assertEqual(self.get.call_count, 3)

    def test_pressure_trial_and_disabled_content(self):
        self.bind(minutes=1)
        self.clock.return_value += 90
        with mock.patch.object(core, "pressure", return_value=True):
            self.app.maintain(1)
        self.app.trial = {"deadline": self.clock.return_value + 300}
        self.app.maintain(2)
        self.app.trial = None
        self.assertEqual(self.get.call_count, 1)
        self.app.maintain(3)
        self.assertEqual(self.get.call_count, 2)
        self.assertFalse(self.app.state["sources"][0]["enabled"])
        self.save("import", sourceId=self.sid, body=self.first["body"])
        self.assertTrue(self.app.state["sources"][0]["usageApi"]["review"])
        self.assertFalse(self.app.poll_usage())

    def test_backup_restore_and_retention(self):
        self.bind()
        state = self.lab.vault.load()
        key = secrets.token_bytes(32)
        for include in ([], [self.sid]):
            blob = store.backup(state, include, key)
            restored = store.restore(blob, key, 0)["sources"][0]
            self.assertEqual("usageApi" in restored, bool(include))
            if include:
                self.assertFalse(restored["usageApi"]["auto"])
                self.assertTrue(restored["usageApi"]["review"])
        draft, _ = store.retained(
            self.lab.vault.budget.data, self.lab.vault.key
        )
        self.assertTrue(draft["sources"][0]["usageApi"]["review"])
        self.lab.vault.revoke()
        self.app = engine.Engine(self.lab.vault)
        self.assertFalse(self.app.poll_usage())
        with self.assertRaises(codec.Rejected):
            self.action("sources/usage", sourceId=self.sid)
