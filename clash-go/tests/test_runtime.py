"""Device-free engine, encryption, failure injection and real loopback tests."""

import http.client
import http.server
import os
import secrets
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

import lab
from modules import (
    codec,
    core,
    dashboard,
    engine,
    network,
    release,
    store,
    transfer,
)
from test_policy import source


class StorageTest(unittest.TestCase):
    """Distinguishes stored, portable and active authority."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = Path(self.tmp.name)
        self.key = secrets.token_bytes(32)
        self.vault = store.Store(self.path, self.key)

    def test_over_quota_keeps_readable_revision(self):
        self.vault.save({**store.empty(), "revision": 1})
        self.vault.budget.extra = lambda: 256 << 20
        with self.assertRaises(OSError):
            self.vault.save({**store.empty(), "revision": 2})
        self.assertEqual(self.vault.load()["revision"], 1)
        self.assertFalse((self.vault.directory / "2.enc").exists())

    def test_rollback_files(self):
        for i in range(1, 4):
            self.vault.save({**store.empty(), "revision": i})
        self.assertEqual(len(list(self.vault.directory.iterdir())), 2)
        self.assertEqual(self.vault.load()["revision"], 3)
        self.vault.pointer.unlink()
        with self.assertRaises(codec.Rejected):
            self.vault.load()

    def test_device_integrity(self):
        state = {**store.empty(), "revision": 1, "sources": [source()]}
        self.vault.save(state)
        path = self.vault.directory / "1.enc"
        raw = path.read_bytes()
        self.assertNotIn(b"proxies", raw)
        for data in (raw[:-3], raw[:-1] + bytes([raw[-1] ^ 1])):
            path.write_bytes(data)
            with self.assertRaises(codec.Rejected):
                self.vault.load()

    def test_backup(self):
        a = source()
        state = {
            **store.empty(),
            "sources": [a],
            "bootProfile": {"a": 1},
            "checks": ["https://example.org"],
        }
        key = secrets.token_bytes(32)
        for include in ([], [a["sourceId"]]):
            blob = store.backup(state, include, key)
            self.assertNotIn(a["body"].encode(), blob)
            with self.assertRaises(codec.Rejected):
                store.restore(blob, self.key, 0)
            restored = store.restore(blob, key, 4)
            self.assertEqual(restored["checks"], [])
            self.assertIsNone(restored["bootProfile"])
            self.assertEqual(
                restored["sources"][0]["body"], a["body"] if include else ""
            )
            self.assertFalse(restored["sources"][0]["enabled"])

    def test_wrong_core_is_rejected_before_writing(self):
        with self.assertRaises(ValueError):
            release.expand(b"wrong", self.path / "candidate", "arm64")
        self.assertFalse((self.path / "candidate").exists())


class ManagerTest(unittest.TestCase):
    """Short-lived revisions and rollback failures across both UIs."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.lab = lab.Lab(Path(tmp.name))
        self.app = engine.Engine(
            self.lab.vault, self.lab.control, self.lab.operations
        )
        self.args = {
            "name": "演示",
            "baseRevision": 0,
            "body": source()["body"],
        }
        self.owner = secrets.token_hex(6)

    def activate(self):
        plan = self.app.action("sources/import", self.args, self.owner)
        self.app.apply(plan["planId"], plan, self.owner)
        return self.app.groups()["items"][0]["id"]

    def test_revision(self):
        preview = self.app.action("sources/import", self.args, self.owner)
        self.assertNotIn("body", preview["sources"][0])
        self.assertEqual(self.app.state["revision"], 0)
        with self.assertRaises(engine.Conflict):
            self.app.apply(preview["planId"], preview, "unrelated")
        self.app.apply(preview["planId"], preview, self.owner)
        with self.assertRaises(engine.Conflict):
            self.app.action("sources/import", self.args, self.owner)
        self.assertEqual(self.app.vault.load()["revision"], 1)

    def test_missing_fallback(self):
        args = {**self.args, "override": "rules: []"}
        plan = self.app.action("sources/import", args, self.owner)
        self.assertTrue(plan["needsFallback"])
        with self.assertRaises(codec.Rejected):
            self.app.apply(plan["planId"], plan, self.owner)
        args["fallback"] = plan["groups"][0]
        self.app.apply(plan["planId"], args, self.owner)
        self.assertTrue(
            self.app.policy["config"]["rules"][-1].startswith("MATCH,")
        )

    def test_selection_save_failure(self):
        group = self.activate()
        self.app.live = {group: {"now": "DIRECT"}}
        self.app.ctrl = mock.Mock()
        self.app.ctrl.current.return_value = "DIRECT"
        with (
            mock.patch.object(self.app.vault, "save", side_effect=OSError()),
            self.assertRaises(OSError),
        ):
            self.app.select(group, {"baseRevision": 1, "member": "REJECT"})
        self.assertEqual(
            self.app.ctrl.select.call_args_list,
            [mock.call(group, "REJECT"), mock.call(group, "DIRECT")],
        )
        self.assertFalse(self.app.state["selections"])

    def test_selection_timeout(self):
        group = self.activate()
        self.app.live = {group: {"now": "DIRECT"}}
        self.app.ctrl = mock.Mock()
        self.app.ctrl.current.return_value = "DIRECT"
        self.app.ctrl.select.side_effect = TimeoutError()
        with self.assertRaises(TimeoutError):
            self.app.select(group, {"baseRevision": 1, "member": "REJECT"})
        self.assertIsNotNone(self.app.fault)
        self.assertIsNone(self.app.live[group]["now"])

    def test_reject_invalid_candidate(self):
        self.activate()
        with self.assertRaises(codec.Rejected):
            self.app.action(
                "sources/import",
                {**self.args, "baseRevision": 1, "body": "bad: x\nbad: y"},
                self.owner,
            )
        self.assertEqual(self.app.vault.load()["revision"], 1)

    def test_runtime_independent_of_network_grant(self):
        status = self.app.status()
        self.assertTrue(
            status["autoStartEnabled"] and status["backgroundEnabled"]
        )
        cmd = dict(
            baseRevision=0,
            runRevision=0,
            field="backgroundEnabled",
            enabled=False,
        )
        result = self.app.action("runtime", cmd, self.owner)
        self.assertFalse(result["backgroundEnabled"])
        self.assertTrue(result["autoStartEnabled"])
        self.assertEqual(result["activeRevision"], 0)
        self.assertIsNone(self.app.state["bootProfile"])
        with self.assertRaises(engine.Conflict):
            self.app.action("runtime", cmd, self.owner)
        self.assertFalse(
            store.runtime(self.app.vault.budget.data, self.app.vault.key)[
                "backgroundEnabled"
            ]
        )

    def test_unapproved_boot_and_wifi(self):
        for route, args in (
            ("plans", {"kind": "boot", "enabled": True}),
            ("wifi/trial", {"password": secrets.token_hex(6)}),
        ):
            with self.assertRaises(codec.Rejected):
                self.app.action(route, {"baseRevision": 0, **args}, self.owner)

    def test_boot_binding(self):
        self.activate()
        self.app.state["bootProfile"] = {
            "scopes": {"local": {"ports": {"mixed": 7890}}},
            "revision": 0,
            "baseline": "lab",
        }
        self.app.start_approved()
        self.assertFalse(self.app.scopes)

    def test_reopen_refuses_changed_baseline_or_scope(self):
        import hashlib
        from shared import storage

        scopes = {"local": {"ports": {"mixed": lab.free_port()}}}
        self.app.state["scopes"] = scopes
        grant = dict(
            revision=0,
            baseline="lab",
            scopes=hashlib.sha256(storage.encode(scopes)).hexdigest(),
        )
        for change in ({"revision": 3}, {"baseline": "other"}, {"scopes": ""}):
            with (
                mock.patch.object(
                    self.app,
                    "ops",
                    side_effect=[
                        grant | change,
                        {"baseline": "lab"},
                        {},
                    ],
                ),
                mock.patch.object(self.app, "_apply_network") as apply,
            ):
                self.app.reopen()
                apply.assert_not_called()
                self.assertTrue(self.app.resume_notice)
                self.assertFalse(self.app.scopes)

    @unittest.skipUnless(os.getenv("CLASH_TEST_CORE"), "需要真实测试内核")
    def test_reopen_real_local_proxy_without_boot_profile(self):
        import hashlib
        from shared import storage

        self.lab.binary = os.environ["CLASH_TEST_CORE"]
        self.addCleanup(self.lab.close)
        self.activate()
        self.assertIsNone(self.app.state["bootProfile"])
        scopes = {"local": {"ports": {"mixed": lab.free_port()}}}
        with mock.patch.object(network, "interfaces", return_value=[]):
            plan = self.app.preview(
                dict(kind="network", baseRevision=1, scopes=scopes), "screen"
            )
            self.app.apply(plan["planId"], plan, "screen")
            active = self.app.scopes
            self.assertTrue(active)
            receipt = {}

            def operations(action, **data):
                if action == "prepare-quit":
                    receipt.update(
                        revision=data["revision"],
                        baseline="lab",
                        scopes=hashlib.sha256(
                            storage.encode(data["scopes"])
                        ).hexdigest(),
                    )
                    return {"staged": True}
                if action == "take-reopen":
                    return receipt
                return self.lab.operations(action, **data)

            self.app.ops = operations
            self.app.action(
                "stop", dict(confirm=True, baseRevision=2), "screen"
            )
            self.lab.close()
            new = engine.Engine(self.lab.vault, self.lab.control, operations)
            self.assertFalse(new.scopes)
            new.reopen()
            self.assertEqual(new.scopes, active)
            self.assertTrue(new.live)
            self.assertIsNone(new.state["bootProfile"])

    def test_wifi_checks_are_bound_and_rollback_on_failure(self):
        args = {
            "baseRevision": 0,
            "enabled": True,
            "probeIndex": 0,
            "confirmProbe": True,
        }
        self.app.ops = mock.Mock()
        with self.assertRaises(codec.Rejected):
            self.app.action("wifi/power", args, self.owner)
        self.app.state["checks"] = ["https://probe.example/"]
        with self.assertRaises(codec.Rejected):
            self.app.action(
                "wifi/power", args | {"confirmProbe": False}, self.owner
            )
        self.app.ops.assert_not_called()
        self.app.ops.side_effect = [
            {"trialId": "trial", "remaining": 60, "route": {"device": "test"}},
            {"confirmed": False},
        ]
        with (
            mock.patch.object(transfer, "backend", return_value="curl"),
            mock.patch.object(
                transfer, "wifi_check", side_effect=OSError()
            ) as check,
        ):
            with self.assertRaises(OSError):
                self.app.action("wifi/power", args, self.owner)
            check.assert_called_once_with(
                "https://probe.example/", {"device": "test"}
            )
        self.app.ops.assert_called_with("cancel", trialId="trial")
        self.assertIsNone(self.app.trial)

    def test_direct_reset_and_log_rotation(self):
        sample = dashboard.Samples()
        self.app.scopes = {"usb": {"path": "direct"}}
        self.app.ops = mock.Mock(
            side_effect=[
                {"usb": {"upload": 10, "download": 5}},
                {"usb": {"upload": 30, "download": 19}},
                {"usb": {"upload": 1, "download": 0}},
            ]
        )
        with mock.patch.object(
            dashboard.time, "monotonic", side_effect=[0, 0.1, 2, 4]
        ):
            first = sample.direct(self.app)
            self.assertIsNone(first["usb"]["uploadPerSecond"])
            self.assertEqual(sample.direct(self.app), first)
            self.assertEqual(
                sample.direct(self.app)["usb"]["downloadPerSecond"], 7
            )
            self.assertIsNone(sample.direct(self.app)["usb"]["uploadPerSecond"])
        self.app.logs = engine.EventLog(maxlen=2)
        self.app.logs.append("one")
        self.app.logs.append("two")
        sample.packet(self.app)
        self.app.logs.append("three")
        self.assertEqual(
            [r["payload"] for r in sample.packet(self.app)["logs"]], ["three"]
        )

    def test_wifi_route_and_dns_are_verified(self):
        host = "https://approved.example/"
        addr = str(network.ipaddress.IPv4Address(0x08080808))
        source = str(network.ipaddress.IPv4Address(0xC0000205))
        route = {"device": "test0", "source": source}
        for backend, method in (("curl", "_command"), ("PycURL", "_binding")):
            with (
                mock.patch.object(
                    transfer.subprocess,
                    "check_output",
                    return_value=addr.encode(),
                ),
                mock.patch.object(
                    network, "_ip", return_value=[{"dev": "test0"}]
                ) as lookup,
                mock.patch.object(transfer, "backend", return_value=backend),
                mock.patch.object(
                    transfer,
                    method,
                    return_value=(b"HTTP/1.1 204 No Content", b""),
                ) as send,
            ):
                transfer.wifi_check(host, route)
                self.assertEqual(send.call_args.kwargs["source"], source)
                lookup.return_value = [{"dev": "other"}]
                with self.assertRaises(codec.Rejected):
                    transfer.wifi_check(host, route)
                send.assert_called_once()

    def test_health_failure_is_recorded_once_until_verified(self):
        self.app.scopes = {"usb": {"path": "direct"}}
        self.app.ops = mock.Mock(
            side_effect=[
                OSError("private"),
                OSError(),
                ValueError(),
                {},
                OSError(),
            ]
        )
        with mock.patch.object(self.app.budget, "event") as event:
            for count in (1, 1, 2, 3, 4):
                self.app.next_check = 0
                self.app.check()
                self.app.check()  # Skipped checks do not establish recovery.
                self.assertEqual(len(self.app.logs), count)
            self.assertEqual(
                event.call_args_list,
                [
                    mock.call(code)
                    for code in ("error", "error", "recovered", "error")
                ],
            )
        self.assertNotIn("private", str(self.app.logs))

    def test_one_pressure_check_per_tick_guards_updates(self):
        self.app.state["updates"] = {"reminderSeconds": 3600}
        self.app.next_reminder = 0
        with (
            mock.patch.object(
                core, "pressure", side_effect=[True, False]
            ) as check,
            mock.patch.object(self.app, "update") as update,
        ):
            self.app.maintain(30)
            update.assert_not_called()
            self.app.maintain(60)
            update.assert_called_once_with("check", {})
            self.assertEqual(check.call_count, 2)

    def test_scheduled_failures_separate_sources_across_flush_and_clear(self):
        self.app.state["sources"] = [
            dict(source(), sourceId=key, url="https://example.org", interval=60)
            for key in ("first", "second")
        ]
        with (
            mock.patch.object(self.app, "_refresh", side_effect=OSError()),
            mock.patch.object(self.app.budget, "event") as event,
        ):
            for target in ("first", "second", "first"):
                self.app.next_refresh[target] = (0, 0)
                self.app.scheduled()
                self.app.budget.flush()
                self.app.action(
                    "logs/clear", {"confirm": True, "baseRevision": 0}, "screen"
                )
            self.assertEqual(event.call_args_list, [mock.call("error")] * 2)
            self.assertFalse(self.app.logs)

    def test_trial_deadline(self):
        self.app.trial = {"deadline": time.monotonic() - 1, "trialId": "trial"}
        self.app.ops = mock.Mock()
        self.app.check()
        self.app.ops.assert_called_once_with("cancel", trialId="trial")
        self.assertIsNone(self.app.trial)


@unittest.skipUnless(os.getenv("CLASH_TEST_CORE"), "需要独立测试内核")
class RealCoreTest(unittest.TestCase):
    """Runs the requested binary on disposable loopback only."""

    def test_proxy_and_selection(self):
        class Origin(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                self.send_response(204)
                self.end_headers()

            def log_message(self, *args):
                pass

        origin = http.server.HTTPServer((network.LOCAL, 0), Origin)
        self.addCleanup(origin.server_close)
        thread = threading.Thread(target=origin.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(origin.shutdown)
        with tempfile.TemporaryDirectory() as tmp:
            fixture = lab.Lab(Path(tmp), os.environ["CLASH_TEST_CORE"])
            try:
                ctrl = fixture.control
                data = store.empty()
                data["sources"] = [source()]
                config = core.compile_state(data)["config"]
                port = lab.free_port()
                scopes = {"local": {"ports": {"mixed": port}}}
                fixture.operations("apply", scopes=scopes, config=config)
                layout = network.build(scopes, [])
                ctrl.verify(config, layout, {})
                name = config["proxy-groups"][0]["name"]
                ctrl.select(name, "REJECT")
                self.assertEqual(ctrl.current(name), "REJECT")
                ctrl.select(name, "DIRECT")
                conn = http.client.HTTPConnection(
                    network.LOCAL, port, timeout=3
                )
                try:
                    dest = f"http://{network.LOCAL}:{origin.server_port}/"
                    conn.request("GET", dest)
                    self.assertEqual(conn.getresponse().status, 204)
                finally:
                    conn.close()
                self.assertIn("rows", ctrl.connections())
            finally:
                fixture.close()


class ProbeTest(unittest.TestCase):
    """Exercises serialized URL-test decisions without contacting any service."""

    def test_budget_and_consecutive_successes(self):
        url = "https://service.example/check"
        item = source(
            text=codec.encode(
                {
                    "proxies": [
                        {
                            "name": name,
                            "type": "http",
                            "server": "node.example",
                            "port": 8000 + i,
                        }
                        for i, name in enumerate(("alpha", "beta"))
                    ],
                    "proxy-groups": [
                        {
                            "name": "test",
                            "type": "url-test",
                            "proxies": ["alpha", "beta"],
                            "url": url,
                            "interval": 300,
                        }
                    ],
                    "rules": ["MATCH,test"],
                }
            ).decode()
        )
        data = {**store.empty(), "sources": [item], "checks": [url]}
        with tempfile.TemporaryDirectory() as directory:
            vault = store.Store(Path(directory), secrets.token_bytes(32))
            vault.save({**data, "revision": 1})
            ctrl = mock.Mock()
            app = engine.Engine(vault, ctrl)
            group = app.groups()["items"][0]
            first, second = group["members"]
            key = group["id"]
            self.assertEqual(app.policy["schedules"][key]["budget"], 2)
            self.assertNotIn(
                "interval", app.policy["config"]["proxy-groups"][0]
            )
            app.live = {key: {"members": group["members"], "now": first}}
            ctrl.current.return_value = first
            ctrl.delay.side_effect = [100, 50, 100, 50]
            app.probe_step()
            self.assertEqual(ctrl.delay.call_count, 1)
            app.probe_step()
            ctrl.select.assert_not_called()
            app.hold.clear()
            app.probe_step()
            app.probe_step()
            ctrl.select.assert_called_once_with(key, second)
            self.assertEqual(vault.load()["selections"][key], second)

    def test_implicit_selector_check_is_disabled(self):
        item = source()
        item["override"] = (
            "proxy-groups: [{name: 公用, type: select, proxies: [DIRECT], interval: 1}]"
        )
        cfg = core.compile_state({**store.empty(), "sources": [item]})["config"]
        self.assertNotIn("interval", cfg["proxy-groups"][0])


class RetainedTest(unittest.TestCase):
    """Checks lifecycle authority separation for retained private data."""

    def test_reinstall_clears_grants(self):
        with tempfile.TemporaryDirectory() as directory:
            vault = store.Store(Path(directory), secrets.token_bytes(32))
            item = source()
            item["interval"] = 900
            vault.save(
                {
                    **store.empty(),
                    "revision": 1,
                    "sources": [item],
                    "bootProfile": {"revision": 1},
                    "scopes": {"local": {"ports": {"mixed": 7890}}},
                    "checks": ["https://service.example"],
                }
            )
            vault.revoke()
            data = vault.load()
            self.assertIsNone(data["bootProfile"])
            self.assertEqual(data["scopes"], {})
            self.assertEqual(data["checks"], [])
            self.assertEqual(data["sources"][0]["interval"], 0)
            self.assertFalse(data["sources"][0]["enabled"])
            self.assertEqual(data["sources"][0]["body"], item["body"])
            self.assertFalse((vault.directory / "1.enc").exists())
