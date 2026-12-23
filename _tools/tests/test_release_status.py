"""Negative checks on publication claims, including stale hardware evidence."""

import hashlib
import json
from pathlib import Path
import tempfile
import unittest

from _tools import check_release as check


class StatusTest(unittest.TestCase):
    def test_readiness_and_documentation_agree(self):
        self.assertEqual(set(check.audit(check.ROOT)), set(check.SPECIFIC))

    def test_incomplete_or_replayed_checks_do_not_clear_requirements(self):
        digest = "a" * 64
        row = {"archive": digest, "checks": {}}
        missing = check.missing("ai-dashboard", row, digest)
        self.assertIn("allFeatures", missing)
        self.assertNotIn("startupTiming", missing)
        self.assertIn("soak", missing)
        with self.assertRaises(ValueError):
            check.missing("ai-dashboard", row, "b" * 64)
        item = dict(archive=digest, result="passed", environment="Go+",
                    reportSha256="c" * 64, continuousSeconds=3600,
                    videoVerified=True, resourcesVerified=True, interrupted=False)
        row["checks"]["soak"] = item
        self.assertNotIn("soak", check.missing("ai-dashboard", row, digest))
        for wrong in (dict(archive="d" * 64), dict(continuousSeconds=3599),
                      dict(environment="local"), dict(interrupted=True),
                      dict(videoVerified=False), dict(resourcesVerified=False)):
            row["checks"]["soak"] = item | wrong
            self.assertIn("soak", check.missing("ai-dashboard", row, digest))
        for provider in check.SUBSCRIPTIONS:
            row["checks"][provider] = item
            self.assertIn(provider, check.missing("ai-dashboard", row, digest))


    def test_local_regression_must_run_without_skips(self):
        item = dict(
            archive="b" * 64, environment="local", reportSha256="a" * 64,
            result="passed", tests=1, failures=0, skipped=0, extracted=True,
        )
        self.assertTrue(check._measured(item, "fullRegression", "b" * 64))
        for diff in ({"tests": 0}, {"skipped": 1}, {"failures": 1},
                     {"extracted": False}, {"environment": "Go+"}):
            self.assertFalse(check._measured(
                item | diff, "fullRegression", "b" * 64
            ))

    def test_reports_must_be_real_files_and_match_the_selected_app(self):
        with tempfile.TemporaryDirectory() as path:
            root = Path(path)
            receipt = {"result": "passed"}
            digest = "a" * 64
            app = "clash-go"
            report = root / "example.json"
            raw = json.dumps({"apps": {app: {
                "checks": {"webAndPanel": receipt}, "archive": digest,
                "environment": "local",
            }}}).encode()
            report.write_bytes(raw)
            item = dict(receipt, archive=digest, environment="local",
                        report=report.name, reportSha256=hashlib.sha256(raw).hexdigest())
            entry = dict(archive=digest, checks={"webAndPanel": item})
            check._reports(root, app, entry)
            with self.assertRaises(ValueError):
                check._reports(root, app, entry | {"archive": "b" * 64})
            report.write_bytes(raw + b" ")
            with self.assertRaises(ValueError):
                check._reports(root, app, entry)
