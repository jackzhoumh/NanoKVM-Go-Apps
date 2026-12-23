"""Independent field deadlines and evidence requirements for restarts."""

import json
from pathlib import Path
import unittest

from _tools import startup_lab, startup_timing as timing


class TimingTest(unittest.TestCase):
    def setUp(self):
        self.sample = {
            "app": "dice-go",
            "resources": {"minFreeKiB": 76000},
            "video": {"active": False, "vin": 41, "encoded": 0, "lost": 0},
            "http": 401,
            "kind": "restart",
            "entry": "panel",
            "responded": True,
            "panelExit": 0,
            "tapMs": 29,
            "ms": {"core": 1500, "web": 2100, "checks": 2900, "business": 5000},
            "businessReady": True,
            "startup": {
                "phase": "done",
                "items": {"web": "verified", "dice": "cached"},
            },
            "authenticated": {
                "upperMs": 3000,
                "status": 200,
                "pinned": True,
                "business": True,
            },
        }

    def test_streaming_observations_never_satisfy_an_off_budget(self):
        slow = dict(
            self.sample,
            ms={key: 9000 for key in self.sample["ms"]},
            authenticated=dict(self.sample["authenticated"], upperMs=9500),
        )
        off = timing.complete(slow)
        self.assertTrue(off["functionalPassed"])
        self.assertEqual(off["timingStatus"], "failed")
        self.assertEqual(len(off["late"]), 5)
        slow["video"] = dict(slow["video"], active=True, encoded=33)
        on = timing.complete(slow)
        self.assertEqual(on["timingStatus"], "notApplicable")
        self.assertEqual(on["observedUpperMs"], 9500)
        self.assertTrue(on["functionalPassed"])
        self.assertFalse(timing.summarize([on])["startupPassed"])
        self.assertFalse(timing.summarize([on, off])["startupPassed"])
        self.assertTrue(
            timing.summarize([on, timing.complete(self.sample)])["startupPassed"]
        )
        for failure in (
            {"http": 200},
            {"businessReady": False},
            {"authenticated": dict(slow["authenticated"], pinned=False)},
            {"authenticated": dict(slow["authenticated"], status=401)},
            {"authenticated": dict(slow["authenticated"], upperMs=None)},
            {"tapMs": 501},
            {"ms": dict(slow["ms"], core=float("inf"))},
            {"resources": dict(minFreeKiB=65535)},
        ):
            self.assertFalse(timing.complete(slow | failure)["passed"])

    def test_unknown_stream_is_never_off(self):
        for change in (
            {"active": None}, {"active": True}, {"active": 0}, {"changed": True},
            {"vin": 0}, {"encoded": 1}, {"jpegStream": True}, {"lost": 1},
            {"encoded": False}, {"vin": -1}, {"fault": "interrupted"},
        ):
            row = dict(self.sample, video=self.sample["video"] | change)
            self.assertEqual(timing.complete(row)["timingStatus"], "invalid")
        for group in ("on", "unknown"):
            self.assertFalse(timing.complete(dict(self.sample, group=group))["passed"])

    def test_old_receipts_are_recomputed_without_promoting_streaming_samples(self):
        source = Path(__file__).resolve().parents[2] / "docs/runtime-performance.json"
        rows = json.loads(source.read_bytes())["installed"]
        observations = [timing.complete(row) for row in rows]
        summary = timing.summarize(observations)
        self.assertEqual(summary["byGroup"]["off"], {
            "samples": 20, "functionalPassed": 16, "timingPassed": 3,
        })
        self.assertEqual(summary["byGroup"]["on"], {
            "samples": 20, "functionalPassed": 16, "timingPassed": None,
        })
        self.assertEqual(summary["functionalFailures"], 8)
        for result in observations:
            if result["videoGroup"] == "on":
                self.assertEqual(result["late"], [])
                self.assertFalse(result["timingApplicable"])

    def test_streaming_fault_does_not_change_off_time(self):
        on = dict(self.sample, video=dict(active=True, vin=50, encoded=33, lost=0))
        failed = timing.complete(dict(on, businessReady=False))
        summary = timing.summarize([failed, timing.complete(self.sample)])
        self.assertTrue(summary["startupPassed"])
        self.assertEqual(summary["functionalFailures"], 1)

    def test_strict_restart_limit_for_both_entries(self):
        for mode in ("restart", "hot"):
            row = dict(self.sample, kind=mode)
            result = timing.complete(row)
            self.assertTrue(result["passed"])
            self.assertEqual(result["completeUpperMs"], 5000)
            for key in row["ms"]:
                for bad in (
                    True,
                    0,
                    None,
                    float("nan"),
                    timing.limits(mode)[key] + 0.1,
                ):
                    info = dict(row, ms=row["ms"] | {key: bad})
                    self.assertIn(key, timing.complete(info)["issues"])
            for auth in (
                {},
                {"status": 401},
                {"upperMs": timing.limits(mode)["web"] + 1},
                {"business": False},
            ):
                actual = row["authenticated"] | auth if auth else {}
                result = timing.complete(dict(row, authenticated=actual))
                self.assertFalse(result["passed"])
                self.assertIsNone(result["completeUpperMs"])

    def test_independent_business_and_first_boot(self):
        boot = self.sample | {"kind": "boot", "entry": "boot", "waiting": True}
        self.assertTrue(timing.complete(boot)["passed"])
        self.assertFalse(
            timing.complete(dict(boot, businessReady=False))["passed"]
        )
        cold = dict(
            boot,
            kind="first",
            ms={"core": 5000, "web": 11000, "checks": 12500, "business": 22500},
            installIntervalsMs=[[6000, 8500]],
        )
        self.assertTrue(timing.complete(cold)["passed"])
        for spans in ([], [[1, 3], [2, 4500]], [[40, 0]], [[1, 23000]]):
            self.assertFalse(
                timing.complete(dict(cold, installIntervalsMs=spans))["passed"]
            )
        self.assertFalse(
            timing.complete(dict(boot, installIntervalsMs=[[1, 2]]))["passed"]
        )

    def test_deferred_capability_cannot_replace_a_configured_monitor(self):
        items = {key: "deferred" for key in timing.OPTIONAL["monitor-go"]}
        items.update(hardware="verified", web="verified")
        self.assertFalse(timing.checked("monitor-go", items))
        self.assertTrue(timing.checked("monitor-go", items, []))
        selected = startup_lab.selected_checks(
            "monitor",
            {
                "devices": [
                    {"mode": "auto", "platform": "linux"},
                    {"mode": "auto", "platform": "android"},
                    {"mode": "prometheus", "platform": "linux"},
                ]
            },
        )
        self.assertCountEqual(selected, ["ssh", "adb", "prometheus_client"])
        self.assertFalse(timing.checked("monitor-go", items, selected))
        items.update(ssh="verified", adb="cached", prometheus_client="cached")
        self.assertTrue(timing.checked("monitor-go", items, selected))
        items["ssh"] = "cached"
        self.assertFalse(timing.checked("monitor-go", items, selected))

    def test_exact_boundaries(self):
        for mode in timing.STARTS:
            caps = timing.limits(mode)
            self.assertEqual(
                timing.in_budget(mode, caps), mode in ("restart", "first")
            )
            on_time = caps | {"core": caps["core"] - 0.001}
            self.assertTrue(timing.in_budget(mode, on_time))
            for key in caps:
                self.assertFalse(
                    timing.in_budget(mode, on_time | {key: caps[key] + 0.001})
                )

    def test_deferred_is_not_evidence_for_selected_output(self):
        items = {fmt + "-48000": "deferred" for fmt in timing.FORMATS}
        items.update(transport="verified")
        self.assertFalse(timing.checked("voice-record", items, ["m4a-48000"]))
        items["m4a-48000"] = "cached"
        self.assertTrue(timing.checked("voice-record", items, ["m4a-48000"]))
        self.assertFalse(timing.checked("voice-record", items, ["wav-48000"]))

    def test_timeouts_are_not_completions(self):
        for value in (
            {"phase": "timeout", "items": {"web": "cached"}},
            {"phase": "failed", "items": {"web": "failed"}},
            {"phase": "done", "items": {}},
            {"phase": "done", "items": {"web": "checking"}},
        ):
            self.assertFalse(
                timing.complete(dict(self.sample, startup=value))["passed"]
            )
        self.assertFalse(
            timing.complete(dict(self.sample, responded=False))["passed"]
        )
        self.assertFalse(
            timing.complete(dict(self.sample, abort="memory"))["passed"]
        )

    def test_complete_inventory_and_live_checks(self):
        self.assertFalse(timing.checked("pet-go", {"web": "verified"}))
        self.assertFalse(
            timing.checked("dice-go", {"web": "missing", "dice": "cached"})
        )
        items = dict.fromkeys(timing.OPTIONAL["monitor-go"], "missing")
        items.update(web="cached", hardware="verified")
        self.assertTrue(timing.checked("monitor-go", items))
        self.assertFalse(
            timing.checked("monitor-go", dict(items, ssh="cached"))
        )
        recordings = {name + "-48000": "verified" for name in timing.FORMATS}
        self.assertFalse(timing.checked("voice-record", recordings))
        recordings["transport"] = "cached"
        self.assertTrue(timing.checked("voice-record", recordings))
        del recordings["wv-48000"]
        self.assertFalse(timing.checked("voice-record", recordings))

    def test_no_reclassification_on_cache_miss(self):
        slow = {"core": 5000, "web": 10000, "checks": 10000, "business": 20000}
        self.assertTrue(timing.in_budget("first", slow))
        self.assertFalse(timing.in_budget("boot", slow))
        with self.assertRaises(ValueError):
            timing.limits("unrecognized")
        result = timing.complete(dict(self.sample, ms=slow))
        self.assertEqual(
            result["issues"], ["core", "web", "checks", "business"]
        )
        self.assertFalse(
            startup_lab.passed(
                {
                    "mode": "restart",
                    "ms": slow,
                    "checks": dict(self.sample["startup"], late=[]),
                    "tapMs": 20,
                }
            )
        )

    def test_nearest_rank(self):
        self.assertEqual(timing.percentile([10, 30, 40, 20, 50], 95), 50)
        with self.assertRaises(ValueError):
            timing.percentile([], 95)
