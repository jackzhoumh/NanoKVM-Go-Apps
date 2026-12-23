"""Guard host performance evidence against warm or incomplete substitutions."""

from pathlib import Path
import tempfile
import unittest
from unittest import mock

from _tools import runtime_profile, startup_lab


class EvidenceTest(unittest.TestCase):
    def test_missing_io_counter_cannot_report_zero(self):
        with (
            mock.patch.object(Path, "is_file", return_value=True),
            mock.patch.object(
                Path,
                "read_text",
                side_effect=["Pss: 123 kB", FileNotFoundError()],
            ),
        ):
            self.assertEqual(runtime_profile._usage(), (123, None))

    def test_memory_on_kernels_without_task_children(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for pid, parent in ((1, 0), (2, 1), (3, 2), (4, 1), (5, 3)):
                task = root / str(pid)
                task.mkdir()
                (task / "stat").write_text(f"{pid} (a ) b) S {parent} 0")
                (task / "smaps_rollup").write_text(f"Pss: {pid} kB\n")
            # Ignore unrelated processes, count each descendant exactly once.
            self.assertEqual(startup_lab._pss(2, 3, root=root), 10)
            (root / "5/stat").write_text("5 (done) Z 3 0")
            self.assertEqual(startup_lab._pss(2, root=root), 5)
            (root / "3/smaps_rollup").unlink()
            self.assertEqual(startup_lab._pss(2, root=root), 2)

    def test_six_apps_require_all_three_milestones(self):
        self.assertEqual(len(startup_lab.MODULES), 6)
        good = {
            "mode": "first",
            "tapMs": 200,
            "ms": {
                "core": 5000,
                "web": 10000,
                "checks": 10000,
                "business": 20000,
            },
            "checks": {
                "phase": "done",
                "late": [],
                "items": {"tls": "verified"},
            },
        }
        self.assertTrue(startup_lab.passed(good))
        for key, limit in good["ms"].items():
            for invalid in (True, 0, None, float("nan"), limit + 0.001):
                self.assertFalse(
                    startup_lab.passed(
                        good | {"ms": good["ms"] | {key: invalid}}
                    )
                )
        for fault in (
            {"tapMs": 501},
            {"checks": {}},
            {"checks": good["checks"] | {"phase": "failed"}},
            {"checks": good["checks"] | {"items": {"av": "failed"}}},
        ):
            self.assertFalse(startup_lab.passed(good | fault))

    def test_time_targets_do_not_leak_into_runtime(self):
        from _shared import startup

        session = startup.Session(started=0)
        session.phase = "done"
        session.items = {"web": "verified", "ssh": "deferred"}
        state = session.state()
        self.assertNotIn("late", state)
        self.assertEqual(startup.caption(state), "复用 0/1")
        self.assertIn("选用时检查", startup.detail(state, 1))

    def test_no_audio_readiness_while_checking_or_out_of_space(self):
        row = {
            "mcp": "ready",
            "spaceReady": True,
            "ratePending": False,
            "plan": {"unavailable": []},
        }
        self.assertTrue(startup_lab._usable("voice", row))
        for bad in (
            {"spaceReady": False},
            {"ratePending": True},
            {"mcp": "checking"},
            {"plan": {"unavailable": ["wav"]}},
        ):
            self.assertFalse(startup_lab._usable("voice", row | bad))

    def test_monitor_waits_for_live_local_values(self):
        row = {"id": "local", "timeMs": 5, "metrics": {"cpu": 0}}
        self.assertTrue(startup_lab._usable("monitor", {"devices": [row]}))
        for bad in (
            {"metrics": {"cpu": None}},
            {"timeMs": None},
            {"id": "remote"},
        ):
            self.assertFalse(
                startup_lab._usable("monitor", {"devices": [row | bad]})
            )
