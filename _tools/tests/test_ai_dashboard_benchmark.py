"""Offline regressions for the isolated NanoKVM measurement pipeline."""

from __future__ import annotations

import hashlib
import json
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

from _tools import ai_dashboard_benchmark as bench
from _tools import ai_dashboard_device as device
from _tools import privacy_rules

DOCS = Path(__file__).resolve().parents[2] / "docs" / "ai-dashboard"
NAMESPACES = ["ipc", "mnt", "net", "pid", "uts"]


def _sample(ms, ticks):
    return [
        ms,
        2 * ticks,
        ticks,
        100000,
        1024,
        0,
        0,
        ticks,
        4,
        3,
        ticks,
        40,
        20,
        0,
        64,
        55,
        56,
        600000,
        45000,
        1,
        0,
        0.0,
        None,
        None,
        None,
        None,
    ]


class GuardTest(unittest.TestCase):
    def test_video_preflight_requires_both_counters(self):
        for source_delta, encoder_delta in ((1, 1), (0, 1), (1, 0), (1, -1)):
            with (
                self.subTest(source=source_delta, output=encoder_delta),
                mock.patch.object(device.time, "sleep"),
                mock.patch.object(
                    device, "_video", return_value=[640, 480, 30]
                ),
                mock.patch.object(
                    device, "_codec", return_value=["h264", 640, 480]
                ),
                mock.patch.object(
                    device, "_mem", return_value={"MemAvailable": 70000}
                ),
                mock.patch.object(
                    device,
                    "_capture",
                    side_effect=[
                        (n * source_delta, 0, 30, 0) for n in range(6)
                    ],
                ),
                mock.patch.object(
                    device,
                    "_encoder",
                    side_effect=[
                        ("STARTED", 8 + n * encoder_delta, 30) for n in range(6)
                    ],
                ),
            ):
                if source_delta == encoder_delta == 1:
                    self.assertEqual(
                        device.encoding_window(),
                        {"vinFrames": 5, "encodedFrames": 5},
                    )
                else:
                    with self.assertRaises(RuntimeError):
                        device.encoding_window()

    def test_inactive_encoder_with_stale_fps(self):
        for state, expected in (
            ("STOPPED", 0.0),
            ("RESET", 0.0),
            ("RUNNING", 30.0),
        ):
            raw = f"ID ChnStat\n0 {state} 0 0 101 0 0 0 0 0 0 30.0"
            with mock.patch.object(device, "_text", return_value=raw):
                self.assertEqual(device._encoder(), [state, 101, expected])

    def test_namespaces(self):
        device._check_isolation(1, ["lo"], NAMESPACES, False)
        for args in (
            (2, ["lo"], NAMESPACES, False),
            (1, ["lo", "eth"], NAMESPACES, False),
            (1, ["lo"], NAMESPACES[:-1], False),
            (1, ["lo"], NAMESPACES, True),
        ):
            with self.subTest(args=args), self.assertRaises(RuntimeError):
                device._check_isolation(*args)

    def test_protection(self):
        device._guard_memory(65536)
        with self.assertRaisesRegex(RuntimeError, "memory"):
            device._guard_memory(65535)
        with self.assertRaisesRegex(RuntimeError, "video"):
            device._check_video([1920, 1080, 30], [0, 0, 0])
        with self.assertRaisesRegex(RuntimeError, "process exited"):
            device._process(Path(__file__))

    def test_mismatched_archives_never_extract(self):
        with tempfile.TemporaryDirectory() as folder:
            for code, spec in bench.RELEASES.items():
                (Path(folder) / spec[1]).write_bytes(b"wrong")
                with self.assertRaisesRegex(ValueError, "archive digest"):
                    bench.executable(Path(folder), code)

    def test_reject_changed_device_binary(self):
        import io

        with tempfile.TemporaryDirectory() as folder:
            with (
                mock.patch.object(device, "JAIL", Path(folder)),
                mock.patch.object(
                    device, "_mem", return_value={"MemAvailable": 100000}
                ),
                mock.patch.object(device.sys, "stdin") as stream,
            ):
                stream.buffer = io.BytesIO(b"bad")
                with self.assertRaisesRegex(ValueError, "binary digest"):
                    device._receive(3, hashlib.sha256(b"abc").hexdigest())
                self.assertFalse(
                    (Path(folder) / "gateway").stat().st_mode & 0o111
                )

    def test_dead_control_channel(self):
        finished = mock.Mock()
        finished.wait.return_value = False
        with (
            mock.patch.object(
                device, "_mem", return_value={"MemAvailable": 100000}
            ),
            mock.patch.object(device, "_check_source"),
            mock.patch.object(
                device.select, "select", return_value=([1], [], [])
            ),
            mock.patch.object(device, "_emit") as notify,
            mock.patch.object(device.os, "_exit") as leave,
        ):
            device._watch({}, [0, 0, 0], finished)
            notify.assert_called_once_with(aborted="control disconnected")
            leave.assert_called_once_with(75)

    def test_original_process_loss_names_only_the_fixed_role(self):
        finished = mock.Mock()
        finished.wait.return_value = False
        root = Path("fixture")
        for state, start, reason in (
            ("S", None, "unreadable"),
            ("S", "2", "replaced"),
            ("Z", "1", "zombie"),
        ):
            raw = "" if start is None else "(task) " + state + " 0" * 18 + " " + start
            with (
                mock.patch.object(
                    device, "_mem", return_value={"MemAvailable": 100000}
                ),
                mock.patch.object(device, "_check_source"),
                mock.patch.object(
                    device.select, "select", return_value=([], [], [])
                ),
                mock.patch.object(device, "_text", return_value=raw),
                mock.patch.object(device, "_emit") as notify,
                mock.patch.object(device.os, "_exit") as leave,
            ):
                device._watch({root: "1"}, [], finished, {root: "kvm_ui"})
                notify.assert_called_once_with(
                    aborted="original service lost",
                    role="kvm_ui",
                    condition=reason,
                )
                leave.assert_called_once_with(75)

    def test_shutdown_even_if_sampling_fails(self):
        proc = mock.Mock()
        with (
            mock.patch.object(device, "_launch", return_value=(proc, 5)),
            mock.patch.object(device, "_emit"),
            mock.patch.object(device, "_Window") as sample,
        ):
            sample.return_value.sample.side_effect = RuntimeError("stopped")
            with self.assertRaisesRegex(RuntimeError, "stopped"):
                device._run_cases("startup", "09", None, {}, None)
            proc.terminate.assert_called_once()
            proc.wait.assert_called_once_with(5)

    def test_stop_escalates_only_own_child(self):
        proc = mock.Mock()
        proc.wait.side_effect = [device.subprocess.TimeoutExpired("x", 5), 0]
        device._stop(proc)
        proc.kill.assert_called_once()
        self.assertEqual(proc.wait.call_count, 2)


class MeasurementTest(unittest.TestCase):

    def test_actual_denominator_and_discontinuity(self):
        first, last = _sample(1, 0), _sample(1001, 100)
        stats = bench._metrics([first, last], 100, 1000)
        self.assertEqual(stats["gatewayCpuPct"], 100)
        self.assertEqual(stats["systemBusyPct"], 50)
        self.assertEqual(stats["gatewayPssKiB"]["maximum"], 20)
        self.assertTrue(stats["valid"])
        self.assertFalse(bench._metrics([first], 100, 1000)["valid"])
        self.assertEqual(bench._metrics([first, last], 100, 500)["missing"], 1)
        with self.assertRaises(ValueError):
            bench._metrics([last, first], 100, 1000)
        with self.assertRaises(ValueError):
            bench._metrics([last, _sample(2001, 0)], 100, 1000)

    def test_replay_rejects_truncated_idle(self):
        run = dict(
            stage="idle",
            code="direct",
            round=1,
            ticks=100,
            completed=True,
            windows=[
                dict(
                    section=["idle", 0],
                    samples=[_sample(0, 0), _sample(1000, 100)],
                )
            ],
        )
        stats = bench._summarize_run(run)
        self.assertFalse(stats["windows"][0]["resources"]["valid"])

    def test_ceil_percentile_excludes_errors(self):
        self.assertEqual(bench._dist(range(1, 31))["p95"], 29)
        rows = [[200, "ok", 120, 500, 20], [200, "truncated", 30, 35, 7]]
        stats = bench._requests(rows)
        self.assertEqual(stats["firstMs"]["count"], 1)
        self.assertEqual(stats["firstMs"]["p50"], 120)
        self.assertEqual(stats["observedMs"]["count"], 2)

    def test_payload_size_and_model(self):
        for code in bench.CODES:
            for stream in (True, False):
                for size in (4096, 65536):
                    raw = device._payload(size, stream, code)
                    self.assertEqual(len(raw), size)
                    self.assertEqual(json.loads(raw)["stream"], stream)

    def test_idle_rotation(self):
        rows = [job for job in bench._matrix() if job[0] == "idle"]
        self.assertEqual(len(rows), 9)
        for index in range(3):
            self.assertCountEqual(
                [job[1] for job in rows[index::3]], bench.CODES
            )

    def test_synthetic_protocol(self):
        with device.http.server.ThreadingHTTPServer(
            (device.LOOP, 0), device._Mock
        ) as server:
            runner = threading.Thread(
                target=server.serve_forever, kwargs={"poll_interval": 0.02}
            )
            runner.start()
            try:
                with mock.patch.object(device, "SOURCE", server.server_port):
                    for case, expected in (
                        ("plain", "ok"),
                        ("stream", "ok"),
                        ("reject", "httpError"),
                        ("limit", "httpError"),
                        ("break", "truncated"),
                        ("cancel", "cancelled"),
                        ("timeout", "timeout"),
                    ):
                        with self.subTest(case=case):
                            job = server.traffic = device._Traffic(case)
                            row = device._request("direct", case, 4096)
                            self.assertEqual(row[1], expected)
                            self.assertTrue(job.end.wait(2))
                            self.assertEqual(job.posts, 1)
                            if case == "break":
                                self.assertEqual(row[0], 200)
                                self.assertFalse(row[-1])
            finally:
                server.shutdown()
                runner.join()


class EvidenceTest(unittest.TestCase):

    def test_snapshot_and_release_pins(self):
        data = json.loads((DOCS / "performance-device.json").read_bytes())
        stats = bench.summarize(data)
        self.assertEqual(stats["snapshotMiB"]["MemTotal"], 341.25)
        report = (DOCS / "ai-dashboard-library-evaluation.md").read_text()
        for item in data["artifacts"].values():
            self.assertIn(item["archiveSha256"], report)
            self.assertIn(item["elfSha256"], report)
        data["artifacts"]["09"]["elfBytes"] += 1
        with self.assertRaisesRegex(ValueError, "release identity"):
            bench.summarize(data)

    def test_normalize_and_pack(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "run.jsonl"
            output = path.with_suffix(".json")
            lines = [
                {"run": dict(stage="idle", code="direct", round=1, ticks=100)},
                {"sample": _sample(0, 1200)},
                {"sample": _sample(1000, 1300)},
                {"aborted": "video signal changed"},
            ]
            path.write_text("".join(json.dumps(item) + "\n" for item in lines))
            bench._pack(path.parent, output)
            report = json.loads(output.read_bytes())
            self.assertFalse(privacy_rules.text_issues(output.read_text()))
            run = report["runs"][0]
            self.assertEqual(run["windows"][0]["samples"][0][1], 0)
            self.assertEqual(run["windows"][0]["samples"][1][1], 200)
            self.assertFalse(run["completed"])
            self.assertEqual(run["aborted"], "video signal changed")
            with self.assertRaises(FileExistsError):
                bench._pack(path.parent, output)

    def test_production_and_cleanup_counts_are_different(self):
        job = device._Traffic("stream")
        job.begin(10, True)
        with job.generation():
            self.assertEqual(job.generating, 1)
        job.begin(10, True)
        with job.generation():
            self.assertEqual(job.active, 2)
            self.assertEqual(job.generating, 1)
        job.finish()
        job.finish()
        self.assertEqual((job.peak, job.peak_generation), (2, 1))
        self.assertTrue(job.end.is_set())

    def test_driver_fields_and_signal_loss(self):
        lines = [
            "Pipe ChnId InFrmCnt OutFrmCnt OutFrmDrop OutFps",
            "0 0 - 123 0 90.00",
        ]
        self.assertEqual(
            device._counter(
                lines, ["Pipe", "ChnId"], ["0", "0"], ["OutFrmCnt", "OutFps"]
            ),
            ["123", "90.00"],
        )
        with self.assertRaises(RuntimeError):
            device._counter(lines, ["Pipe"], ["1"], ["OutFps"])
        with mock.patch.object(device, "_text", return_value="stable"):
            with self.assertRaises(RuntimeError):
                device._check_source([0, 0, 0])

    def test_earlier_samples_have_no_invented_input_counts(self):
        data = json.loads((DOCS / "performance-device.json").read_bytes())
        other = data["supplement"]["runs"]
        self.assertTrue(all(r["video"] == [0, 0, 0] for r in other))
        self.assertEqual(sum(not r["completed"] for r in other), 3)
        for run in other:
            for window in run["windows"]:
                self.assertTrue(
                    all(row[-4:] == [None] * 4 for row in window["samples"])
                )


class ReportTest(unittest.TestCase):
    """Recompute the published hardware tables without SSH or credentials."""

    @classmethod
    def setUpClass(cls):
        cls.raw = json.loads((DOCS / "performance-device.json").read_bytes())
        cls.stats = bench.summarize(cls.raw)
        cls.report = (DOCS / "ai-dashboard-library-evaluation.md").read_text()

    def test_idle_table_and_chart(self):
        idle = [r for r in self.stats["runs"] if r["stage"] == "idle"]
        self.assertEqual(len(idle), 9)
        self.assertEqual(
            bench.idle_chart(self.raw),
            (DOCS / "performance-device.svg").read_text(),
        )
        frames = 0
        for run in idle:
            (window,) = run["windows"]
            metrics = window["resources"]
            self.assertEqual(metrics["count"], 601)
            self.assertTrue(metrics["valid"])
            self.assertEqual(run["video"], [2560, 1440, 89])
            self.assertEqual(window["framesDelta"], 0)
            self.assertEqual(window["inputDropsDelta"], 0)
            frames += window["inputFramesDelta"]
            key = "无网关" if run["code"] == "direct" else run["code"]
            cpu = "—" if key == "无网关" else f'{metrics["gatewayCpuPct"]:.3f}'
            memory = metrics["availableKiB"]
            peak = (
                f'{metrics["gatewayRssKiB"]["maximum"]:,} / '
                f'{metrics["gatewayPssKiB"]["maximum"]:,}'
            )
            if key == "无网关":
                peak = "—"
            row = (
                f'| {run["round"]} {key} | {metrics["systemBusyPct"]:.3f} | '
                f'{metrics["oemCpuPct"]:.3f} | {cpu} | '
                f'{metrics["harnessCpuPct"]:.3f} | '
                f'{memory["minimum"]:,} / {memory["p50"]:,} | {peak} | '
                f'{metrics["zramReadSectors"]:,} / '
                f'{metrics["zramWriteSectors"]:,} |'
            )
            self.assertIn(row, self.report)
        self.assertIn(f"{frames:,} 帧", self.report)

    def test_dependencies_and_release_startup(self):
        probe = self.raw["probes"][0]
        self.assertEqual(probe["simulation"]["counts"], [["2", "59", "0"]])
        changes = probe["simulation"]["changes"]
        self.assertEqual(len(changes), 61)
        self.assertEqual(
            {name for _, name, old, _ in changes if old},
            {"curl", "libcurl4t64"},
        )
        (libs,) = [
            r["libraries"]
            for r in self.stats["runs"]
            if r["stage"] == "libraries"
        ]
        self.assertEqual(len(libs), 23)
        self.assertEqual(sum(r["status"] == "ok" for r in libs), 6)
        for lib in libs:
            if lib["status"] != "ok":
                continue
            small, large = lib["cases"]
            self.assertEqual(
                [small["wallUs"]["count"], large["wallUs"]["count"]], [30, 30]
            )
            self.assertIn(
                f'| {small["wallUs"]["p50"]:,} / {small["wallUs"]["p95"]:,} | '
                f'{large["wallUs"]["p50"]:,} / {large["wallUs"]["p95"]:,} | '
                f'{large["cpuUs"]["p50"]:,} | {large["mibPerSecond"]:.3f} | '
                f'{lib["peakKiB"]:,} |',
                self.report,
            )
        for row in self.stats["runs"]:
            if row["stage"] == "startup":
                self.assertEqual(row["readyMs"]["count"], 10)
                self.assertEqual(row["exitMs"]["count"], 10)
                for key in ("readyMs", "exitMs"):
                    ms = row[key]
                    self.assertIn(
                        f'{ms["p50"]:.3f} / {ms["p95"]:.3f}', self.report
                    )

    def test_primary_requests_exclude_diagnostics(self):
        rows = {
            r["code"]: r["windows"]
            for r in self.stats["runs"]
            if r["stage"] == "requests" and r["completed"]
        }
        self.assertCountEqual(rows, bench.CODES)
        for windows in rows.values():
            self.assertEqual(len(windows), 10)
            self.assertEqual(sum(w["count"] for w in windows), 300)
            for i, window in enumerate(windows):
                expected = (
                    "ok",
                    "ok",
                    "ok",
                    "ok",
                    "ok",
                    "httpError",
                    "httpError",
                    "timeout",
                    "truncated",
                    "cancelled",
                )
                self.assertEqual(window["outcomes"], {expected[i]: 30})
                if i:
                    self.assertEqual(window["upstreamCount"], 30)
        for index, key in (
            (0, "totalMs"),
            (1, "totalMs"),
            (2, "firstMs"),
            (2, "totalMs"),
            (3, "totalMs"),
            (4, "firstMs"),
            (4, "totalMs"),
        ):
            columns = []
            for code in bench.CODES:
                metric = rows[code][index][key]
                columns.append(f'{metric["p50"]:.3f} / {metric["p95"]:.3f}')
            self.assertIn("| " + " | ".join(columns) + " |", self.report)
        for index, key in (
            (5, "observedMs"),
            (6, "observedMs"),
            (7, "observedMs"),
            (8, "observedMs"),
            (9, "cancelMs"),
            (9, "drainMs"),
        ):
            columns = [f'{rows[c][index][key]["p50"]:.3f}' for c in bench.CODES]
            self.assertIn("| " + " | ".join(columns) + " |", self.report)

    def test_stream_table_and_exclusions(self):
        coverage = self.stats["coverage"]
        self.assertFalse(coverage["missing"])
        self.assertFalse(coverage["repeated"])
        self.assertEqual(coverage["interrupted"], 1)
        self.assertNotIn("contentPeak", self.stats["calibration"]["windows"][0])
        measures = self.stats["streams"]
        self.assertEqual(len(measures), 9)
        self.assertEqual(sum(m["count"] for m in measures), 18298)
        for m in measures:
            name = "直连" if m["code"] == "direct" else m["code"]
            peak = 1 if name == "19" else m["width"]
            self.assertEqual(m["contentPeak"], peak)
            self.assertLessEqual(m["meanGeneration"], peak)
            self.assertEqual(m["upCount"], m["count"])
            self.assertEqual(m["outcomes"], {"ok": m["count"]})
            row = (
                f'| {name} | {m["width"]} | {peak} / '
                f'{m["meanGeneration"]:.3f} | {m["count"]:,} | '
                f'{m["completedPerSecond"]:.3f} | '
                f'{m["firstMs"]["p50"]:.3f} / {m["firstMs"]["p95"]:.3f} | '
                f'{m["totalMs"]["p50"]:.3f} / {m["totalMs"]["p95"]:.3f} |'
            )
            self.assertIn(row, self.report)
            usage = (
                "— | —"
                if name == "直连"
                else (
                    f'{m["medianCpuPct"]:.3f} | {m["peakRssKiB"]:,} / '
                    f'{m["peakPssKiB"]:,}'
                )
            )
            self.assertIn(
                f'| {name} | {m["width"]} | {usage} | '
                f'{m["minimumAvailableKiB"]:,} |',
                self.report,
            )

    def test_fixed_workload_and_cleanup(self):
        first, last = self.raw["probes"]
        for key in ("packages", "simulation"):
            self.assertEqual(first[key], last[key])
        for key in (
            "services",
            "video",
            "appPaths",
            "testMounts",
            "workers",
            "testListeners",
        ):
            self.assertEqual(first["system"][key], last["system"][key])
        self.assertFalse(any(self.raw["cleanup"].values()))
        count = 0
        for run in self.stats["runs"]:
            if not run["completed"]:
                continue
            self.assertEqual(run["video"], [2560, 1440, 89])
            self.assertEqual(run["encoderState"], "RESET")
            for window in run["windows"]:
                if "resources" in window:
                    info = window["resources"]
                    self.assertTrue(info["valid"])
                    self.assertEqual(window["inputDropsDelta"], 0)
                    self.assertEqual(window["framesDelta"], 0)
                    self.assertGreaterEqual(
                        info["availableKiB"]["minimum"], device.MIN_FREE
                    )
                    if run["stage"] == "streams":
                        self.assertGreaterEqual(window["durationMs"], 60000)
                        count += info["count"]
        self.assertEqual(count, 3293)
