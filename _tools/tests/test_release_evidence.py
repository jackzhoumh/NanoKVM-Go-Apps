"""Cross-check the published evidence without treating short runs as release."""

import json
from pathlib import Path
import re
import unittest

from _tools import guidance
from _tools import startup_installed, startup_isolated, startup_lab, startup_timing
from _tools import uninstall_audit

DOCS = Path(__file__).resolve().parents[2] / "docs"


class ReleaseEvidenceTest(unittest.TestCase):
    def setUp(self):
        self.record = json.loads((DOCS / "release-evidence-previous.json").read_bytes())
        self.report = (DOCS / "release-readiness-previous.md").read_text()

    def test_all_business_sections_in_order(self):
        current = (DOCS / "release-readiness.md").read_text()
        self.assertEqual(set(self.record["apps"]), set(guidance.APPS))
        total = 0
        for app in guidance.APPS:
            requirements = (DOCS / app / "AGENTS.md").read_text()
            core = requirements.split("## 03 ")[1].split("## 04 ")[0]
            titles = re.findall(r"^### (.+)$", core, re.M)
            section = self.report.split("## " + app + "\n")[1].split("\n## ")[0]
            rows = re.findall(r"^\| ([^|]+?) \| [^|]+ \| [^|]+ \|$", section, re.M)
            self.assertEqual(rows[2:], titles, app)
            updated = current.split("## " + app + "\n")[1].split("\n## ")[0]
            matrix = updated.split("| 业务小节 |", 1)[1].split("\n\n", 1)[0]
            self.assertEqual(
                re.findall(r"^\| ([^|]+?) \|", matrix, re.M)[1:], titles, app
            )
            total += len(titles)
        self.assertEqual(total, 40)

    def test_candidates_and_oem_evidence_never_cross_generations(self):
        for app, entry in self.record["apps"].items():
            digest = entry.get("archive", entry.get("runtime"))
            self.assertRegex(digest, r"^[a-f0-9]{64}$")
            self.assertIn(digest[:16], self.report)
            for stage in ("isolated", "oem"):
                if stage not in entry:
                    continue
                evidence = entry[stage]
                if app != "ai-dashboard":
                    self.assertEqual(
                        evidence["current"], digest == evidence["archive"]
                    )
            if "oem" in entry:
                installed = entry["oem"]
                self.assertTrue(installed["complete"])
                self.assertTrue(installed["sdk"])
                self.assertEqual(
                    installed["matches"] + installed["reorderedManifest"],
                    installed["expected"],
                )
            for trials in entry["local"].values():
                self.assertEqual(len(trials), 3)
                self.assertTrue(all(t["count"] == 60 for t in trials))
        dashboard = self.record["apps"]["ai-dashboard"]
        self.assertTrue(dashboard["oem"]["temporary"])
        self.assertFalse(dashboard["campaign"])
        manifest = json.loads((DOCS / "ai-dashboard/runtime-desktop.json").read_bytes())
        self.assertEqual(dashboard["runtime"], manifest["manifest"])
        self.assertNotIn("archive", dashboard)
        self.assertEqual(len(dashboard["functional"]), 2)
        for run in dashboard["functional"]:
            self.assertTrue(run["recovered"])
            self.assertEqual(run["cases"], 116)
            self.assertEqual(run["windowCount"], 18)
            self.assertEqual(run["failures"], 0)

    def test_cleanup_and_scope(self):
        self.assertEqual(self.record["scope"], "functional")
        for name in ("auditFirst", "auditSecond"):
            audit = self.record[name]
            self.assertEqual(set(audit["apps"]), set(guidance.APPS))
            self.assertTrue(uninstall_audit.passed(audit))
            for app in audit["apps"].values():
                self.assertEqual(app["stableProcesses"], 0)
                self.assertTrue(app["retentionVerified"])

    def test_startup_measurements_use_candidate_and_measured_video_state(self):
        data = json.loads((DOCS / "startup-stream-check.json").read_bytes())
        self.assertFalse(data["release"])
        self.assertEqual(set(data["groups"]), set(guidance.APPS))
        for app, measurements in data["groups"].items():
            candidate = self.record["apps"][app]
            kind = "runtime" if app == "ai-dashboard" else "archive"
            self.assertEqual(measurements["kind"], kind)
            self.assertEqual(measurements["digest"], candidate[kind])
            self.assertIn("off", measurements)
            for group in ("on", "off"):
                if group not in measurements:
                    continue
                run = measurements[group]
                self.assertEqual(run["application"], app)
                self.assertEqual(startup_isolated.measured_group(run), group)
                self.assertEqual(run["exit"], 0)
                self.assertGreaterEqual(run["resources"]["minFreeKiB"], 65536)
                self.assertGreater(run["resources"]["samples"], 0)
                self.assertEqual(
                    [row["mode"] for row in run["trials"]],
                    ["first", "restart", "boot", "hot"]
                    if app == "ai-dashboard" else ["first", "restart"],
                )
                for row in run["trials"]:
                    self.assertEqual(row["app"], app)
                    result = startup_lab.assessment(row, group=group)
                    self.assertEqual(row["assessment"], result)
                    self.assertEqual(result["timingApplicable"], group == "off")
                    if group == "on":
                        self.assertFalse(result["late"])
                self.assertEqual(
                    startup_isolated.passed([run]),
                    all(row["assessment"]["passed"] for row in run["trials"]),
                )
        old = json.loads((DOCS / "runtime-performance.json").read_bytes())
        self.assertEqual(data["historical"], startup_timing.summarize(
            [startup_timing.complete(row) for row in old["installed"]]
        ))

    def test_current_oem_and_functional_claims_are_independent(self):
        for app, row in self.record["apps"].items():
            self.assertIs(type(row["releaseReady"]), bool)
            self.assertIsInstance(row["openRequirements"], list)
            if row["openRequirements"]:
                self.assertFalse(row["releaseReady"])
            if "installer" in row:
                pre = row["installer"]["inspection"]
                self.assertTrue(pre["dir"] and pre["id"])
                self.assertEqual((pre["http"], pre["code"]), (200, 0))
                reply = row["installer"]["result"]
                self.assertEqual(
                    (reply["http"], reply["parse"], reply["code"], reply["results"]),
                    (200, 0, 0, 1),
                )
                self.assertTrue(row["oem"]["complete"])
            if app in startup_installed.APPS:
                panel = row["installedPanel"]
                self.assertEqual(panel["archive"], row["archive"])
                self.assertTrue(startup_installed.complete(app, panel))
                self.assertFalse(panel["authenticatedWeb"])
                self.assertEqual(panel["scope"], "installedPanel")
