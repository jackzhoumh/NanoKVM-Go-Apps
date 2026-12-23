"""Only freshly installed, known-good panels can yield diagnostic evidence."""

from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest import mock

from _tools import startup_installed as tool


class InstalledTest(unittest.TestCase):
    def test_occupied_scope_cannot_be_activated(self):
        empty = dict(
            remainingResources={}, stableProcesses=0, unverified=[],
            retained={"present": False},
        )
        for app in tool.APPS:
            tool.check_baseline({"apps": {app: empty}}, app)
            for change in (
                {"unverified": ["process"]}, {"stableProcesses": 1},
                {"remainingResources": {"unit": 1}},
                {"retained": {"present": True}},
            ):
                with self.assertRaises(ValueError):
                    tool.check_baseline({"apps": {app: empty | change}}, app)
        with self.assertRaises(ValueError):
            tool.check_baseline({}, "ai-dashboard")

    def test_no_handoff_with_a_different_package_or_a_running_stream(self):
        with tempfile.TemporaryDirectory() as folder:
            args = SimpleNamespace(app="pet-go", baseline=Path(folder) / "before")
            args.baseline.write_text("{}")
            with (
                mock.patch.object(tool, "check_baseline"),
                mock.patch.object(tool.acceptance, "inspect") as check,
                mock.patch.object(tool.acceptance, "preflight") as guard,
                mock.patch.object(tool.ai_dashboard_benchmark, "_ssh") as ssh,
            ):
                check.return_value = dict(complete=False)
                with self.assertRaises(ValueError):
                    tool.collect(args)
                guard.assert_not_called()
                check.return_value = dict(complete=True)
                guard.side_effect = RuntimeError
                with self.assertRaises(RuntimeError):
                    tool.collect(args)
                guard.assert_called_once_with(args, startup_off=True)
                ssh.assert_not_called()

    def test_only_a_live_panel_reports_functionality(self):
        good = dict(
            service=dict(active=True, stage="done", panelOpen=True,
                         webPublished=True, restarts=0),
            ms=dict(tap=11, core=20000, observed=32000), samples=118,
            minFreeKiB=65536, items={"care":"verified", "web":"verified"},
            video=dict(active=False, vin=546, lost=0, encoded=0),
        )
        self.assertTrue(tool.complete("pet-go", good))
        for bad in (
            dict(video=good["video"] | {"active": True, "encoded": 10}),
            dict(service=good["service"] | {"panelOpen": False}),
            dict(service=good["service"] | {"restarts": 1}),
            dict(service=good["service"] | {"webPublished": False}),
            dict(ms=good["ms"] | {"tap": 501}),
            dict(minFreeKiB=65535), dict(items={"web":"verified"}),
        ):
            self.assertFalse(tool.complete("pet-go", good | bad))
