"""Offline verification of the functional test and pet comparison evidence."""

import json
import statistics
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from _tools import dashboard_evidence as evidence
from _tools import ai_dashboard_product
from _tools import build_ai_dashboard
from _tools import functional_device
from _tools import pair_device

ROOT = Path(__file__).resolve().parents[2]
DOCS = ROOT / "docs"


class FunctionalEvidence(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.record = json.loads((DOCS / "functional-device.json").read_bytes())

    def test_exact_previews_never_replace_full_suite(self):
        ok = {"result": "exact", "wallMs": 2000}
        sample = {
            "minFreeKiB": 125000,
            "resourceSamples": 50,
            "result": {"outcomes": 1296, "bins": 16, "trials": [ok] * 10},
        }
        report = {
            "scope": "previewTiming",
            "app": "dice-go",
            "exit": 0,
            "tier": "Go+",
            "environment": "isolated",
            "runtime": "pin",
            "archive": "zip",
            "payload": functional_device.digest(b"preview"),
            "isolation": {
                "loopback": True,
                "private": ["ipc", "mnt", "net", "pid", "uts"],
            },
            "changed": [],
            "sample": sample,
        }
        self.enterContext(
            mock.patch.object(
                functional_device,
                "_preview_payload",
                return_value=(b"preview", "pin", "zip"),
            )
        )
        self.assertTrue(functional_device.previews_passed(report))
        self.assertFalse(functional_device.complete(report))
        for field in ("archive", "runtime", "payload", "tier", "scope"):
            self.assertFalse(
                functional_device.previews_passed(report | {field: "other"})
            )
        for bad in (
            [ok] * 9,
            [ok | {"result": "timeout"}] + [ok] * 9,
            [ok | {"wallMs": 4001}] + [ok] * 9,
            [ok | {"result": "mismatch"}] + [ok] * 9,
        ):
            broken = sample | {"result": sample["result"] | {"trials": bad}}
            self.assertFalse(
                functional_device.previews_passed(report | {"sample": broken})
            )

    def test_isolated_stream_and_limits(self):
        with mock.patch.object(
            pair_device.ai_dashboard_benchmark,
            "_ssh",
            side_effect=lambda _, c: c,
        ):
            for cmd in (
                pair_device._command(
                    SimpleNamespace(), "functional", "pin", extra=["pet-go"]
                )[0],
                ai_dashboard_product._command(
                    SimpleNamespace(), "functional", "pin"
                )[0],
            ):
                self.assertEqual(cmd[0], "unshare")
                for flag in ("--mount", "--ipc", "--net", "--pid", "--uts"):
                    self.assertIn(flag, cmd)

    def test_functional_report_never_qualifies_for_packaging(self):
        record = self.record["aiFunctional"]
        self.assertEqual(len(record["cases"]), 116)
        self.assertEqual(set(record["cases"].values()), {1})
        self.assertTrue(record["entryVerified"] and record["recovered"])
        with self.assertRaises(ValueError):
            evidence.verify_legacy(
                build_ai_dashboard.runtime(),
                [record | {"run": "sample", "environment": "device"}],
            )

    def test_application_scope_and_retention(self):
        data = self.record
        self.assertEqual(len(data["packages"]), 5)
        self.assertTrue(data["retainedMatch"])
        self.assertFalse(data["realAudio"] or data["physicalTouch"])
        for app, row in data["installed"].items():
            self.assertTrue(row["sdkMatch"])
            files = row["files"]
            self.assertTrue(files["manifestEquivalent"] and files["receipt"])
            self.assertEqual(files["expected"], files["matched"] + 1)
            self.assertEqual(row["panel"]["rotations"], [0, 90, 180, 270])
            self.assertTrue(row["removal"]["softwareRemoved"])
            self.assertEqual(row["removal"]["remainingResources"], {})
            if row["changes"]:
                self.assertEqual(
                    row["changes"], [app + "/assets/THIRD_PARTY_NOTICES"]
                )
        self.assertEqual(len(data["cleanup"]["apps"]), 6)
        for row in data["cleanup"]["apps"].values():
            self.assertTrue(row["retentionVerified"])
            self.assertFalse(row["stopWarnings"] or row["remainingResources"])

    def test_incomplete_cases_do_not_pass(self):
        for name, report in self.record["isolated"].items():
            self.assertEqual(
                report["archive"], self.record["packages"][name]["sha256"]
            )
            self.assertEqual(report["sample"]["result"]["failures"], [])
            for change in (
                {"exit": 1},
                {"aborted": True},
                {"archive": "stale"},
                {"sample": {}},
                {"changed": ["workers"]},
                {"isolation": {}},
            ):
                self.assertFalse(functional_device.complete(report | change))
            # The first campaign did not collect executed method identities.
            self.assertFalse(functional_device.complete(report))

    def test_live_report_pins_and_executed_methods(self):
        for app, raw in self.record["isolated"].items():
            report = dict(raw)
            methods = functional_device.expected_methods(app)
            values = dict(
                raw["sample"]["result"],
                methods=methods,
                successful=True,
                tests=len(methods),
            )
            report["sample"] = dict(raw["sample"], result=values)
            report.update(
                archive="zip",
                runtime="tree",
                payload=functional_device.digest(b"lab"),
            )
            with mock.patch.object(
                functional_device,
                "payload",
                return_value=(b"lab", "tree", "zip"),
            ):
                self.assertTrue(functional_device.complete(report))
                for field in ("archive", "runtime", "tier", "payload"):
                    self.assertFalse(
                        functional_device.complete(report | {field: "other"})
                    )
                for change in (
                    {"methods": methods[:-1]},
                    {"methods": methods[:-1] + [methods[0]]},
                    {"successful": False},
                    {"skipped": 1},
                    {"checks": [{}]},
                ):
                    updated = dict(report["sample"], result=values | change)
                    self.assertFalse(
                        functional_device.complete(report | {"sample": updated})
                    )

    def test_pet_trials_replay(self):
        data = json.loads((DOCS / "pet-go/core-comparison.json").read_bytes())
        self.assertEqual(data["changed"], [])
        values = data["sample"]["result"]
        self.assertEqual(set(values), {"epet", "libvpet", "pymagotchi"})
        for row in values.values():
            self.assertEqual(len(row["raw"]), 30)
            for i, key in enumerate(("wallUs", "cpuUs", "rssKiB", "bytes")):
                column = sorted(sample[i] for sample in row["raw"])
                self.assertGreater(column[0], 0)
                self.assertEqual(
                    row["start"][key],
                    [statistics.median(column), column[28], column[29]],
                )
        self.assertTrue(values["epet"]["result"]["rejectCorrupt"])
        self.assertEqual(values["epet"]["result"]["afterWrap"], 1000)
        self.assertTrue(values["libvpet"]["result"]["corruptReset"])
        self.assertEqual(values["pymagotchi"]["result"]["slow"], [100, 99])
