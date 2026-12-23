"""Consistency checks for the recorded Go+ uninstall campaign."""

import json
import unittest
from pathlib import Path

DOCS = Path(__file__).resolve().parents[2] / "docs"


class UninstallFieldTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data = json.loads((DOCS / "uninstall-field.json").read_bytes())

    def test_single_bounded_campaign_with_synthetic_touch(self):
        window = self.data["clock"]
        self.assertTrue(window["closed"] and window["inBudget"])
        self.assertLessEqual(window["seconds"], window["limitSeconds"])
        self.assertEqual(window["limitSeconds"], 7200)
        self.assertTrue(self.data["scope"]["physicalDevice"])
        self.assertFalse(self.data["scope"]["physicalTouch"])
        self.assertFalse(self.data["scope"]["realAudio"])
        video = self.data["video"]
        self.assertEqual(video["beforePlayer"]["encodedFrames"], 0)
        self.assertEqual(video["afterPlayer"]["encodedFrames"], 0)
        for sample in video["windows"].values():
            self.assertGreater(sample["encodedFrames"], 0)
            self.assertGreater(sample["vinFrames"], 0)
            self.assertEqual(sample["inputDrops"], 0)

    def test_separate_initial_failure_and_retest(self):
        shared = (DOCS / "_shared.md").read_text()
        apps = set()
        self.assertEqual(len(self.data["runs"]), 7)
        for run in self.data["runs"]:
            app = run["app"]
            manifest = run["installed"]
            self.assertTrue(manifest["receipt"])
            self.assertTrue(manifest["manifestEquivalent"])
            self.assertEqual(manifest["matched"] + 1, manifest["expected"])
            for field in ("unsafe", "modeChanges", "missing"):
                self.assertEqual(manifest[field], 0)
            digest = run["archiveSha256"]
            self.assertIn(digest, shared)
            self.assertIn(digest, (DOCS / app / (app + ".md")).read_text())
            self.assertTrue(run["sdkExit"]["returnFalse"])
            if run["removal"] == "oemDirect":
                self.assertTrue(run["systemd"]["reloadAfterCheck"])
                self.assertTrue(run["sdkExit"]["observedAbsent"])
            if run["revision"] == "portFix":
                apps.add(app)
                self.assertEqual(run["newFailures"], {})
                self.assertEqual(run["remainingResources"], {})
                self.assertEqual(run["systemd"]["requestFailures"], 0)
                self.assertTrue(run["retainedMatchesBaseline"])
            if app == "voice-record":
                self.assertTrue(run["systemd"]["overlap"])
                if run["revision"] == "initial":
                    self.assertEqual(
                        run["remainingResources"]["failedUnits"], 1
                    )
                    self.assertEqual(run["systemd"]["requestFailures"], 1)
        self.assertEqual(
            apps, {"clash-go", "monitor-go", "voice-record", "dice-go"}
        )
        failure = self.data["firstVoiceFailure"]
        self.assertTrue(failure["manualIntervention"])
        self.assertTrue(failure["invocationVerified"])
        self.assertEqual(failure["failedAfterScopedReset"], 0)

    def test_preservation_and_system_evidence_are_independent(self):
        history = self.data["diceRetention"]
        self.assertGreater(history["beforeRows"], 0)
        self.assertEqual(history["beforeRows"], history["afterRows"])
        for field in ("settingsSame", "historySame", "portSame"):
            self.assertTrue(history[field])
        final = self.data["final"]
        self.assertTrue(final["sdkMatch"] and final["servicesActive"])
        self.assertFalse(any(final["remaining"].values()))
        self.assertFalse(any(final["unverified"].values()))
        self.assertFalse(final["raw"]["equal"])
        self.assertEqual(
            set(final["raw"]["changed"]), {"iptables", "ip6tables"}
        )
        self.assertEqual(final["raw"]["changed"], final["idleDifferences"])
        self.assertTrue(final["whilePlayingNormalized"]["equal"])
