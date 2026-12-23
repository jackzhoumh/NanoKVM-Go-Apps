"""Limits of the short, synthetic Go+ acceptance evidence."""

import argparse
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from _tools import acceptance, build_ai_dashboard, phase_two, uninstall_audit


class AcceptanceTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        root = acceptance.ROOT
        cls.run_data = json.loads(
            (root / "docs/functional-device-stage2.json").read_bytes()
        )

    def test_no_device_call_without_supported_tier(self):
        with mock.patch.object(
            acceptance.pair_device, "snapshot", return_value={"tier": "Go"}
        ), mock.patch.object(acceptance, "_read") as read:
            with self.assertRaises(RuntimeError):
                acceptance.preflight(None)
            read.assert_not_called()

    def test_video_progress_is_mandatory(self):
        snapshot = dict(tier="Go+", workers=0, video=[1, 1, 1])
        with mock.patch.object(
            acceptance.pair_device, "snapshot", return_value=snapshot
        ), mock.patch.object(acceptance, "_read") as read:
            for bad in (0, -1, None, True):
                read.return_value = dict(vinFrames=8, encodedFrames=bad)
                with self.assertRaises(RuntimeError):
                    acceptance.preflight(None)

    def test_preserve_failed_pair_and_omit_following_runs(self):
        with tempfile.TemporaryDirectory() as folder:
            args = argparse.Namespace(
                target="test",
                socket="connection",
                output=Path(folder),
                app="all",
                archive="test",
            )
            with mock.patch.object(
                acceptance, "preflight", side_effect=RuntimeError
            ), mock.patch.object(acceptance, "_run") as runner:
                with self.assertRaises(RuntimeError):
                    acceptance.functional(args)
                self.assertEqual(
                    [call.args[1] for call in runner.call_args_list],
                    ["start", "finish"],
                )

    def test_dashboard_invocation_only_runs_the_short_suite(self):
        with tempfile.TemporaryDirectory() as folder:
            args = argparse.Namespace(
                target="test",
                socket="connection",
                output=Path(folder),
                app="ai-dashboard",
            )
            with mock.patch.object(
                acceptance, "preflight", return_value={}
            ), mock.patch.object(acceptance, "_run") as runner:
                acceptance.functional(args)
                command = runner.call_args.args[2]
                self.assertIn("--functional-only", command)
                self.assertIn("Go+", command)
                with self.assertRaises(FileExistsError):
                    acceptance.functional(args)
                runner.assert_called_once()

    def test_package_to_field_evidence(self):
        data = self.run_data
        self.assertEqual(set(data["packages"]), set(acceptance.BUILDERS))
        self.assertEqual(
            set(data["installed"]), set(acceptance.BUILDERS) - {"dice-go"}
        )
        for app, field in data["installed"].items():
            package = data["packages"][app]
            self.assertEqual(field["archive"], package["sha256"])
            tree = field["tree"][app]
            self.assertTrue(field["tree"]["sdkMatch"])
            self.assertEqual(tree["matched"] + 1, package["entries"])
            self.assertTrue(tree["manifestEquivalent"] and tree["receipt"])
            self.assertFalse(
                tree["unsafe"] or tree["missing"] or tree["modeChanges"]
            )
            self.assertEqual(field["panel"]["rotations"], [0, 90, 180, 270])
            self.assertTrue(uninstall_audit.passed(field["uninstall"]))
            if app != "clash-go":
                self.assertEqual(field["web"]["unauth"], 401)
                for width in ("390", "1366"):
                    self.assertEqual(field["web"][width][:2], [200, True])
        for entry in data["recovery"].values():
            self.assertEqual(set(entry["apps"]), set(acceptance.APPS))
            self.assertTrue(uninstall_audit.passed(entry))
        self.assertFalse(data["dicePreservation"]["installed"])
        self.assertTrue(data["dicePreservation"]["compared"]["checked"])
        corrected = data["installed"]["pet-go"]
        self.assertEqual(corrected["tree"]["pet-go"]["reorderedManifest"], 1)
        old = data["priorAttempts"]["petMediaPolicy"]
        self.assertNotEqual(old["package"]["sha256"], corrected["archive"])
        self.assertEqual(old["changedMembers"], ["pet-go/pet/web.py"])
        self.assertEqual(old["blockedDirective"], "media-src")
        self.assertEqual(
            data["host"]["motion"]["fractions"], [0, 0.25, 0.5, 0.75]
        )
        species = data["host"]["motion"]["species"]
        self.assertEqual(len(species), 12)
        for kinds in species.values():
            self.assertEqual(set(kinds), {"sdk", "webgl"})
            for result in kinds.values():
                self.assertEqual(
                    result, {"animated": 48, "distinct": 48, "poses": 48}
                )

    def test_business_trials_are_complete_and_distinct(self):
        data = self.run_data
        self.assertEqual(
            set(data["isolated"]), set(acceptance.functional_device.CASES)
        )
        for app, row in data["isolated"].items():
            self.assertEqual(row["archive"], data["packages"][app]["sha256"])
            for key in ("vinFrames", "encodedFrames"):
                self.assertGreater(row["videoPreflight"][key], 0)
            self.assertEqual(row["changed"], [])
            sample = row["sample"]["result"]
            self.assertTrue(sample["successful"])
            self.assertEqual(len(set(sample["methods"])), sample["tests"])
            self.assertFalse(
                sample["skipped"] or sample["failures"] or sample["checks"]
            )
        self.assertEqual([row["width"] for row in data["pair"]], [1, 2])
        for row in data["pair"]:
            self.assertTrue(phase_two.probe_complete(row))
            self.assertEqual(row["stage"], "smoke")
            for name in ("clash-go", "monitor-go"):
                self.assertEqual(
                    row["archives"][name + "-1.0.0.zip"],
                    data["packages"][name]["sha256"],
                )
        self.assertTrue(data["monitorReport"]["complete"])
        self.assertTrue(data["priorAttempts"]["pet"]["failures"])
        self.assertFalse(
            uninstall_audit.passed(
                data["priorAttempts"]["monitor"]["uninstall"]
            )
        )

    def test_short_evidence_never_opens_release(self):
        report = self.run_data["dashboard"]
        self.assertNotIn("run", report)
        self.assertEqual(report["scope"], "functional")
        self.assertEqual(
            report["cases"],
            dict.fromkeys(build_ai_dashboard.required_cases(), 1),
        )
        self.assertEqual(
            [r["completed"] for r in report["windows"]["overlap4"]], [4, 4, 4]
        )
        with self.assertRaises(ValueError):
            build_ai_dashboard.verify_device({}, report | {"run": "simulation"})
