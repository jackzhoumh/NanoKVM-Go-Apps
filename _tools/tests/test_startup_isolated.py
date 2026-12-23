"""Keep synthetic startup evidence separate from formal device acceptance."""

import json
import unittest
from unittest import mock

from _tools import startup_isolated as tool


class IsolatedTest(unittest.TestCase):
    def test_only_checked_application_files_enter_the_pin(self):
        data = {"app.json": b"{}", "main.py": b"pass"}
        with mock.patch.object(tool.dashboard, "candidate", return_value=data):
            pin, raw = tool.payload("ai-dashboard")
        self.assertEqual(pin, tool.dashboard.fingerprint(data))
        head, body = raw.split(b"\n", 1)
        manifest = json.loads(head)
        self.assertEqual(
            {row[0] for row in manifest},
            {
                "app/main.py",
                "app/app.json",
                "lab/startup_lab.py",
                "lab/startup_panel.py",
            },
        )
        for _, _, length, digest in manifest:
            self.assertEqual(tool.dashboard.sha(body[:length]), digest)
            body = body[length:]
        self.assertFalse(body)
        with self.assertRaises(ValueError):
            tool.payload("other")

    def test_three_runtime_windows_do_not_substitute_for_startup(self):
        trial = {
            "app": "ai-dashboard",
            "count": 600,
            "seconds": 60,
            "cpuUs": 2,
            "p95Us": 3,
            "peakPssKiB": 70,
            "peakRssKiB": 90,
        }
        data = {
            "exit": 0,
            "group": "off",
            "application": "ai-dashboard",
            "resources": {
                "samples": 900,
                "minFreeKiB": 89000,
                "vin": 95,
                "encoded": 0,
                "lost": 0,
            },
            "trials": [trial] * 3,
        }
        self.assertTrue(tool.passed([data], runtime=True))
        self.assertFalse(tool.passed([data]))
        for bad in ({"seconds": 59}, {"count": 599}, {"peakPssKiB": 0}):
            self.assertFalse(
                tool.passed(
                    [dict(data, trials=[trial, trial, trial | bad])],
                    runtime=True,
                )
            )

    def test_timeout_and_resource_failure_are_not_successes(self):
        trial = {
            "mode": "first",
            "app": "ai-dashboard",
            "ms": {"core": 1000, "web": 2000, "checks": 2900, "business": 3100},
            "checks": {
                "phase": "done",
                "late": [],
                "items": {"web": "verified", "relay": "verified"},
            },
            "tapMs": 10,
        }
        trial2 = dict(trial, mode="restart")
        stats = {
            "samples": 20,
            "minFreeKiB": 100000,
            "vin": 90,
            "lost": 0,
            "encoded": 0,
        }
        row = {
            "application": "ai-dashboard",
            "exit": 0,
            "group": "off",
            "resources": stats,
            "trials": [
                trial,
                trial2,
                dict(trial2, mode="boot", waiting=True, tapMs=None),
                dict(trial2, mode="hot", sameService=True),
            ],
        }
        self.assertTrue(tool.passed([row]))
        for invalid in (
            {"incomplete": True},
            {"exit": 1},
            {"group": "on"},
            {"application": "voice-record"},
            {"resources": dict(stats, lost=1)},
            {"resources": dict(stats, minFreeKiB=65535)},
            {"trials": [trial2, trial]},
            {"trials": [trial, trial2]},
            {
                "trials": [
                    *row["trials"][:3],
                    dict(row["trials"][3], sameService=False),
                ]
            },
            {
                "trials": [
                    trial,
                    trial2,
                    dict(row["trials"][2], waiting=False),
                    row["trials"][3],
                ]
            },
            {
                "trials": [
                    trial,
                    dict(trial2, ms=dict(trial2["ms"], web=4001)),
                    *row["trials"][2:],
                ]
            },
            {
                "trials": [
                    trial,
                    dict(trial2, checks={"phase": "timeout"}),
                    *row["trials"][2:],
                ]
            },
        ):
            self.assertFalse(tool.passed([row | invalid]))
