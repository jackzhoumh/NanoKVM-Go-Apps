"""Clock and evidence boundary tests with no hardware or network."""

import hashlib
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from _tools import phase_two as field
from _tools import phase_two_device as device


class BudgetTests(unittest.TestCase):
    def test_streamed_core_has_room_for_the_unpack_reserve(self):
        limit = 96 << 20
        self.assertEqual(device.core_mount_mib(61997182, limit), 68)
        self.assertEqual(device.core_mount_mib(56 << 20, limit), 64)
        for length in (0, 63, limit + 1):
            with self.assertRaises(ValueError):
                device.core_mount_mib(length, limit)

    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.now = self.enterContext(
            mock.patch.object(field, "_clock", return_value=1000.0)
        )
        self.boot = self.enterContext(
            mock.patch.object(field, "_boot", return_value="same")
        )
        self.budget = field.Budget(Path(directory.name))
        self.budget.begin()

    def test_shared_hard_stop_and_no_restart(self):
        self.now.return_value += 5999
        self.assertEqual(self.budget.status()["stage"], "recovery")
        self.assertEqual(self.budget.reserve(1), 1)
        with self.assertRaises(TimeoutError):
            self.budget.reserve(2)
        with self.assertRaises(FileExistsError):
            self.budget.begin()
        self.now.return_value += 1
        with self.assertRaises(TimeoutError):
            self.budget.reserve(1)
        self.assertEqual(self.budget.reserve(1200, cleanup=True), 1200)
        self.now.return_value += 1200
        with self.assertRaises(TimeoutError):
            self.budget.reserve(1, cleanup=True)
        self.assertTrue(self.budget.finish()["inBudget"])

    def test_resume_with_different_boot_refused(self):
        self.boot.return_value = "other"
        with self.assertRaises(ValueError):
            self.budget.status()

    def test_failures_keep_elapsed_and_close(self):
        with self.assertRaises(RuntimeError):
            with self.budget.step("monitor", 45):
                self.now.return_value += 37
                raise RuntimeError("private")
        self.assertNotIn("private", self.budget.log.read_text())
        self.assertEqual(self.budget.status()["elapsedSec"], 37)
        final = self.budget.finish()
        self.assertTrue(final["closed"])
        self.now.return_value += 8000
        self.assertEqual(final, self.budget.status())
        self.assertEqual(final, self.budget.finish())
        with self.assertRaises(TimeoutError):
            self.budget.reserve(1, cleanup=True)

    def test_overrun_is_recorded_as_failure(self):
        with self.assertRaises(TimeoutError):
            with self.budget.step("preflight", 30):
                self.now.return_value += 31
        self.assertIn("TimeoutError", self.budget.log.read_text())
        self.assertNotIn("complete", self.budget.log.read_text())

    def test_no_shortening_steady_sample(self):
        self.now.return_value += 5300
        with self.assertRaises(TimeoutError):
            with self.budget.step("sample", 780):
                self.fail()
        self.now.return_value += 2100
        self.assertFalse(self.budget.finish()["inBudget"])


class FieldEvidenceTests(unittest.TestCase):
    def test_mixed_checks_listener_ownership_before_contact(self):
        with mock.patch.object(device, "_owns_listener", return_value=False):
            with self.assertRaisesRegex(RuntimeError, "owner"):
                device.mixed(None)

    def test_mixed_binds_only_to_loopback(self):
        with (
            mock.patch.object(device, "_owns_listener", return_value=True),
            mock.patch.object(device.http.client, "HTTPConnection") as client,
        ):
            client.return_value.getresponse.return_value.status = 403
            with self.assertRaisesRegex(RuntimeError, "response"):
                device.mixed(None)
            self.assertEqual(
                client.call_args.args,
                (device.socket.inet_ntoa(bytes([127, 0, 0, 1])), 17981),
            )
            client.return_value.close.assert_called_once()

    def test_manifest_rejects_links_and_untrusted_modes(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            folder = root / "kvmcomm/apps/clash-go"
            folder.mkdir(parents=True)
            target = folder / "main.py"
            target.write_bytes(b"ok")
            target.chmod(0o644)
            digest = hashlib.sha256(b"ok").hexdigest()
            rows = [["app/clash-go/main.py", 0o644, 2, digest]]

            def read():
                return device.installed(rows, digest, root)["clash-go"]

            self.assertEqual(read()["matched"], 1)
            target.chmod(0o666)
            self.assertEqual(read()["unsafe"], 1)
            target.unlink()
            self.assertEqual(read()["missing"], 1)
            target.symlink_to(root / "missing")
            self.assertEqual(read()["unsafe"], 1)
            self.assertEqual(read()["matched"], 0)

    def test_manifest_formatting_changes_are_reported_separately(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            directory = root / "kvmcomm/apps/clash-go"
            directory.mkdir(parents=True)
            file = directory / "app.json"
            line = b'{"name":"Example"}'
            digest = hashlib.sha256(line).hexdigest()
            rows = [["app/clash-go/app.json", 0o644, len(line), digest]]

            def read(contents):
                file.write_bytes(contents)
                file.chmod(0o644)
                return device.installed(
                    rows,
                    digest,
                    root,
                    manifests={"clash-go": {"name": "Example"}},
                )["clash-go"]

            changed = read(b'{ "name": "Example" }')
            self.assertTrue(changed["manifestEquivalent"])
            self.assertEqual(changed["reorderedManifest"], 1)
            self.assertEqual(read(line)["reorderedManifest"], 0)
            self.assertEqual(changed["matched"], 0)
            for bad in (b"{}", b'{"name":1,"name":"Example"}', b"null"):
                self.assertFalse(read(bad)["manifestEquivalent"])

    def test_field_gate_needs_complete_timing_and_peer_evidence(self):
        result = dict(
            limit=2,
            peerPeak=2,
            requests=576,
            mixed=72,
            rounds=72,
            roundMs=[100] * 72,
        )
        sample = dict(
            warmSeconds=120,
            durationSeconds=600,
            minAvailableKiB=80000,
            monitorPeakPssKiB=1000,
            encodedFrames=1500,
            vinFrames=2000,
        )
        report = dict(
            stage="field",
            videoPreflight={"encodedFrames": 428, "vinFrames": 450},
            exit=0,
            width=2,
            expected="pin",
            binarySha256="pin",
            changed=[],
            result=result,
            sample=sample,
            isolation={"loopback": True},
            ready=True,
        )
        self.assertTrue(field.probe_complete(report))
        self.assertFalse(field.probe_complete(report | {"synthetic": True}))
        synthetic = dict(
            devices=11,
            monitorOnly=True,
            paired=True,
            recordMs=720000,
            samples=2100,
            exports=dict.fromkeys(("jsonl", "csv", "sqlite"), "ok"),
        )
        joined = report | {"synthetic": True, "syntheticMonitor": synthetic}
        self.assertTrue(field.probe_complete(joined))
        synthetic["recordMs"] -= 1
        self.assertFalse(field.probe_complete(joined))
        for bad in (
            {"videoPreflight": {}},
            {"videoPreflight": {"encodedFrames": 0, "vinFrames": 450}},
            {"stage": "unknown"},
            {"sample": sample | {"durationSeconds": 599.9}},
            {"sample": sample | {"minAvailableKiB": 65535}},
            {"result": result | {"peerPeak": 1}},
            {"binarySha256": "other"},
            {"changed": ["listeners"]},
            {"aborted": "disconnected"},
        ):
            self.assertFalse(field.probe_complete(report | bad))

    def test_stall_reset_and_service_change(self):
        lab = mock.Mock()
        lab._units.return_value = {"video": ["loaded", "active", 10]}
        lab._text.return_value = "(video) S " + "1 " * 19
        lab._mem.return_value = {"MemAvailable": 80000}
        lab._video.return_value = [800, 600, 30]
        lab._encoder.return_value = ["running", 200, 30]
        lab._codec.return_value = ["h264", 800, 600]
        lab._capture.return_value = (100, 0, 30.0, 100)
        with mock.patch.object(device.time, "monotonic", return_value=1) as now:
            guard = device.Video(lab)
            now.return_value = 5
            with self.assertRaisesRegex(RuntimeError, "stalled"):
                guard.check()
            lab._capture.return_value = (99, 0, 30.0, 100)
            with self.assertRaisesRegex(RuntimeError, "reset"):
                guard.check()
            lab._text.return_value = "(video) Z " + "1 " * 19
            with self.assertRaisesRegex(RuntimeError, "changed"):
                guard.check()
            lab._encoder.return_value = ["running", 200, 0]
            with self.assertRaisesRegex(RuntimeError, "unavailable"):
                device.Video(lab)

    def test_streamed_command_is_guarded_and_pin_bound(self):
        with mock.patch.object(
            field.ai_dashboard_benchmark, "_ssh", side_effect=lambda a, c: c
        ):
            cmd, stream = field.pair_device._command(
                SimpleNamespace(), "field", "pin", extra=["1", "installed"]
            )
        self.assertEqual(cmd[0], "unshare")
        self.assertEqual(cmd[-4:], ["field", "pin", "1", "installed"])
        self.assertIn(b"expandedSha256", stream)
        self.assertIn(b"--no-new-privs", stream)
        self.assertIn(b"lab._watch", stream)
        self.assertIn(b"lab._guard_memory", stream)

    def test_reporter_is_separate_from_admin_and_uses_private_network(self):
        with mock.patch.object(
            field.ai_dashboard_benchmark, "_ssh", side_effect=lambda a, c: c
        ):
            cmd, stream = field.pair_device._command(
                SimpleNamespace(), "report", "pin", extra=["32000", "synthetic"]
            )
        self.assertEqual(cmd[0], "unshare")
        self.assertIn("--net", cmd)
        self.assertIn(b'("monitor-go", "field_report")', stream)
        self.assertIn(b"lab._guard_memory", stream)
        self.assertIn(b"remount,bind,ro", stream)
