"""Test hardware evidence gates with no credentials or real board writes."""

import io
import itertools
import json
import sqlite3
import tempfile
import unittest
import zipfile
from fractions import Fraction
from pathlib import Path
from unittest import mock

from _tools import dice_device as client
from _tools import dice_load as load
from _tools import dice_report as reports
from _tools import dice_worker as worker
from _tools import phase_two_device as field


class EvidenceTest(unittest.TestCase):
    def test_namespace_watch_uses_process_directories(self):
        with tempfile.TemporaryDirectory() as temp:
            proc = Path(temp)
            video = mock.Mock(services={proc / "1/stat": "1"})
            video._identity.side_effect = lambda p: p.read_text()
            for n, task in enumerate(worker.lab.OEM_TASKS, 2):
                root = proc / str(n)
                root.mkdir()
                (root / "comm").write_text(task)
                (root / "stat").write_text(str(n))
            roots = worker._watch_roots(video, proc)
            self.assertEqual(len(roots), 4)
            self.assertTrue(all(p.name == key for p, key in roots.items()))
            (proc / "2/status").write_text("Uid: 61091")
            with self.assertRaises(RuntimeError):
                worker._watch_roots(video, proc)

    def test_runtime_and_lab_are_separate(self):
        name, raw = client.build_dice.build()
        with zipfile.ZipFile(io.BytesIO(raw)) as z:
            self.assertFalse(any("/tests/" in n for n in z.namelist()))
            self.assertFalse(any("device_lab" in n for n in z.namelist()))
        with (
            mock.patch.object(Path, "read_bytes", return_value=b"changed"),
            mock.patch.object(
                client.build_dice, "build", return_value=(name, raw)
            ),
        ):
            with self.assertRaises(ValueError):
                client.package()

    def test_equivalent_manifest_and_bad_file(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            tree = root / "kvmcomm/apps/dice-go"
            tree.mkdir(parents=True)
            sdk = tree.parent / "appbase.py"
            sdk.write_bytes(b"original")
            f = tree / "app.json"
            f.write_text('{ "version": "1.0.0" }')
            f.chmod(0o644)

            def check():
                return field.installed(
                    [["app/dice-go/app.json", 0o644, 1, "different"]],
                    client.digest(sdk.read_bytes()),
                    root,
                    applications=(("dice-go", "owner.json"),),
                    manifests={"dice-go": {"version": "1.0.0"}},
                )

            self.assertTrue(check()["sdkMatch"])
            self.assertTrue(check()["dice-go"]["manifestEquivalent"])
            f.write_text('{"version":"1.0.1"}')
            self.assertFalse(check()["dice-go"]["manifestEquivalent"])
            f.unlink()
            f.symlink_to(sdk)
            self.assertEqual(check()["dice-go"]["unsafe"], 1)

    def test_private_comparison_is_not_published(self):
        with tempfile.TemporaryDirectory() as temp:
            f = Path(temp) / "series"
            archive = dict.fromkeys(
                (
                    "sha256",
                    "zipBytes",
                    "expandedBytes",
                    "entries",
                    "tree",
                    "sdk",
                ),
                1,
            )
            rows = [
                {"stage": "preflight", "archive": archive},
                {"observation": {}, "comparison": {"test": "private"}},
                {"complete": True},
            ]
            f.write_text("\n".join(map(json.dumps, rows)))
            result, _ = reports.read_run(f, None)
            self.assertTrue(result["comparison"]["equal"])
            self.assertNotIn("private", json.dumps(result))

    def test_incomplete_never_counts_as_completed(self):
        self.assertEqual(
            reports.summarize({"stage": "soak", "complete": False}),
            {"incomplete": True},
        )
        with self.assertRaises(ValueError):
            reports.isolated([])
        with self.assertRaises(ValueError):
            reports.requests([[0, "ok", 1, 0]], "roll")

    def test_nearest_rank_and_invalid_duration(self):
        stat = reports.times(list(range(1, 21)))
        self.assertEqual((stat["p50"], stat["p95"]), (10.5, 19))
        for n in (-1, float("inf"), float("nan")):
            with self.assertRaises(ValueError):
                reports.times([n])

    def test_removal_distinguishes_files_service_and_history(self):
        root = "/home/dice-go"
        status = {
            "runtime": dict(diceProcesses=0, diceSockets=0, defaultListeners=0),
            "installed": {"present": False},
            "resources": dict(testMounts=0, appMounts=0, testWorkers=0),
            "units": {
                "dice-go.service": {
                    "LoadState": "not-found",
                    "ActiveState": "inactive",
                }
            },
            "paths": {
                root: {},
                root + "/history": {},
                root + "/history/rolls.sqlite": {},
            },
        }
        run = {
            "stage": "retention",
            "complete": True,
            "comparison": {"equal": False},
            "observation": status,
            "retention": {
                "files": ["history/rolls.sqlite"],
                "mark": True,
                "hasReference": True,
                "otherObjects": 0,
                "matchesFirst": True,
            },
        }
        result = reports.summarize(run)
        self.assertTrue(result["softwareRemoved"])
        self.assertTrue(result["retentionVerified"])
        self.assertFalse(result["systemComparison"])
        for key in ("matchesFirst", "mark", "hasReference"):
            with mock.patch.dict(run["retention"], {key: False}):
                self.assertFalse(reports.removal(run)["retentionVerified"])
        for key in status["runtime"]:
            with mock.patch.dict(status["runtime"], {key: 1}):
                self.assertFalse(reports.removal(run)["softwareRemoved"])
        status["paths"]["/etc/dice-go"] = {}
        self.assertFalse(reports.removal(run)["softwareRemoved"])
        status["paths"].pop("/etc/dice-go")
        status["units"]["dice-go.service"]["ActiveState"] = "failed"
        self.assertFalse(reports.removal(run)["softwareRemoved"])

    def test_stream_stall_drop_and_missing_window(self):
        samples = [
            dict(
                sec=s,
                elapsed=s + 0.01,
                vin=s * 90,
                dropped=0,
                encoded=s * 88,
                fps=88,
                availableKiB=80000,
                totalTicks=s * 200,
                idleTicks=s * 50,
            )
            for s in range(0, 601, 5)
        ]
        self.assertEqual(reports.window(samples, 600)["cpuPercent"], 75)
        for case in ("vin", "encoded", "elapsed"):
            bad = samples[:-1] + [samples[-1] | {case: 0}]
            with self.assertRaises(ValueError):
                reports.window(bad, 600)
        with self.assertRaises(ValueError):
            reports.window(samples[1:], 600)

    def test_requested_stop_requires_all_slots_and_full_video(self):
        run = {
            "stage": "soak",
            "complete": False,
            "requestedStop": {"stopped": True, "lastSlot": 1800},
            "warmup": 0,
            "samples": [
                dict(
                    sec=t,
                    elapsed=t + 0.05,
                    availableKiB=80000,
                    totalTicks=t * 200,
                    idleTicks=t * 25,
                    vin=t * 90,
                    encoded=t * 88,
                    fps=88,
                    dropped=0,
                    service={},
                    webClients=1,
                    databaseBytes=t * 800,
                )
                for t in range(0, 1801, 5)
            ],
            "roll": [[i, "ok", 50, 0] for i in range(1800)],
            "probability": [[i, "ok", 2000, 0] for i in range(15, 1800, 60)],
        }
        summary = reports.summarize(run)
        self.assertEqual(summary["historyVerification"], "separateAudit")
        self.assertEqual(len(summary["segments"]), 3)
        for key in ("samples", "roll", "probability"):
            with self.assertRaises(ValueError):
                reports.summarize(run | {key: run[key][:-1]})
        with self.assertRaises(ValueError):
            reports.summarize(run | {"aborted": "lost video"})

    def test_read_only_history_audit(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "history.sqlite"
            db = sqlite3.connect(path)
            db.execute(
                "CREATE TABLE rolls(seq INTEGER PRIMARY KEY, rid, payload)"
            )
            db.execute(
                "INSERT INTO rolls VALUES(1,?,?)",
                ("first", json.dumps({"renderMode": "web2d"})),
            )
            db.execute(
                "INSERT INTO rolls VALUES(2,?,?)",
                (
                    "second",
                    json.dumps(
                        {
                            "renderMode": "device2d",
                            "roundId": "second",
                            "configSnapshot": load.RULE,
                            "usedPrecisePhysics": False,
                            "total": 9,
                            "groups": [
                                {
                                    "dice": [
                                        {"value": n, "kept": n > 1}
                                        for n in range(1, 5)
                                    ]
                                }
                            ],
                        }
                    ),
                ),
            )
            db.commit()
            db.close()
            raw = path.read_bytes()
            with mock.patch.object(load, "Path", return_value=path):
                row = load.audit_history()
            self.assertEqual(
                row,
                {
                    "unique": 2,
                    "records": 2,
                    "integrity": True,
                    "deviceSuffix": 1,
                    "mismatches": 0,
                },
            )
            self.assertEqual(path.read_bytes(), raw)

    def test_status_counts_exclude_skipped_and_failed_latencies(self):
        rows = [[s, "ok", 2, 0] for s in range(15, 1800, 60)]
        rows[0][1:3] = ["timeout", 6000]
        rows[1][1:3] = ["busy", 20]
        rows[2][1:3] = ["skipped", None]
        result = reports.requests(rows, "probability")
        self.assertEqual(result["planned"], 30)
        self.assertEqual(result["sent"], 29)
        self.assertEqual(result["elapsedMs"]["count"], 27)
        self.assertEqual(result["elapsedMs"]["max"], 2)


class LoadTest(unittest.TestCase):
    def setUp(self):
        self.enterContext(
            mock.patch.object(
                load,
                "state",
                return_value={
                    "config": {"rule": load.RULE},
                    "revision": "1",
                    "generation": "g",
                },
            )
        )
        self.history = self.enterContext(
            mock.patch.object(load, "_history", return_value={"old"})
        )
        self.campaign = load.Campaign()

    def test_no_backfill_when_a_write_spans_slots(self):
        current = [100.0]
        starts = []

        def wait(dt):
            current[0] += dt
            return False

        def perform(op, request):
            starts.append(current[0])
            current[0] += 2.25 if len(starts) == 1 else 0.05
            return "ok"

        self.campaign.start = current[0]
        with (
            mock.patch.object(load, "DURATION", 5),
            mock.patch.object(load.time, "monotonic", lambda: current[0]),
            mock.patch.object(self.campaign.stop, "wait", wait),
            mock.patch.object(self.campaign, "_invoke", perform),
        ):
            self.campaign._drive("roll", 1, 0)
        self.assertEqual(starts, [100.0, 103.0, 104.0])
        self.assertEqual(len(self.campaign.events["roll"]), 5)
        self.assertEqual(len(self.campaign.sent), 3)

    def test_unknown_result_is_not_retried(self):
        with mock.patch.object(load, "call", side_effect=TimeoutError) as rpc:
            self.assertEqual(
                self.campaign._invoke("roll", {"op": "roll"}), "timeout"
            )
            rpc.assert_called_once()

    def test_budget_error_is_not_an_ipc_timeout(self):
        reason = {"error": "概率计算超出预算，请简化规则"}
        self.assertEqual(load._valid(reason, {"op": "probability"}), "budget")
        self.assertEqual(load._valid(reason, {"op": "roll"}), "rejected")

    def test_history_detects_late_foreign_and_lost_entries(self):
        self.campaign.sent = {"a", "b"}
        self.campaign.accepted = {"a"}
        self.campaign.events["roll"] = [[0, "ok"], [1, "timeout"]]
        self.history.return_value = {"b", "c"}
        row = self.campaign.verify()
        self.assertEqual(
            [row[key] for key in ("late", "missing", "foreign", "lost")],
            [2, 1, 1, 1],
        )

    def test_probability_mean_and_client_score(self):
        total = sum(
            sum(sorted(row)[1:])
            for row in itertools.product(range(1, 7), repeat=4)
        )
        self.assertEqual(Fraction(total, 6**4), Fraction(15869, 1296))
        request = {"op": "roll", "requestId": "a"}
        record = {
            "roundId": "a",
            "total": 9,
            "usedPrecisePhysics": False,
            "configSnapshot": load.RULE,
            "groups": [
                {"dice": [{"value": x, "kept": x > 1} for x in (1, 2, 3, 4)]}
            ],
        }
        self.assertEqual(load._valid(record, request), "ok")
        self.assertEqual(
            load._valid(record | {"total": 8}, request), "mismatch"
        )
        self.assertEqual(load._valid({"error": "骰桌繁忙"}, request), "busy")
