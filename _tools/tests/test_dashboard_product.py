"""Verify independent workloads and replay historical checks. No release or live SSH occurs here."""

from __future__ import annotations

import copy
import secrets
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from _tools import dashboard_evidence as evidence
from _tools import ai_dashboard_product as product
from _tools import build_ai_dashboard as build
from _tools import privacy_rules
from _tools.ai_gateway import contracts, entry_probe


class ShortWindowTest(unittest.IsolatedAsyncioTestCase):
    def test_entry_failure_only_reports_known_categories(self):
        from _tools.ai_gateway import device_load

        self.assertEqual(
            device_load.entry_failure(RuntimeError("service did not become ready")),
            "not_ready",
        )
        self.assertEqual(
            device_load.entry_failure(RuntimeError("authentication failure")),
            "anonymous_access",
        )
        for error in (RuntimeError("private text"), ValueError({}), OSError()):
            self.assertIsNone(device_load.entry_failure(error))

    async def test_preemption_cannot_skip_a_short_batch(self):
        from _tools.ai_gateway import device_load

        load = device_load.Mixed(1)
        load.peak = 0

        async def batch():
            load.peak = 4
            load.batches[3] += 1
            return 4

        with (
            mock.patch.object(device_load, "report") as report,
            mock.patch.object(device_load, "time") as clock,
        ):
            clock.monotonic.side_effect = [0, 0.031]
            await load.window("overlap4", 60, batch)
        self.assertEqual(report.call_count, 2)
        row = report.call_args.kwargs
        self.assertEqual(row["completed"], 4)
        self.assertEqual(row["concurrency"], 4)
        self.assertEqual(row["batches"], [0, 0, 0, 1])


class PanelReadinessTest(unittest.TestCase):
    def test_only_initial_connection_refusal_can_wait(self):
        dispatch = mock.Mock(
            side_effect=[
                ConnectionRefusedError(),
                {"waitingForFirstUse": True},
                ConnectionRefusedError(),
                TimeoutError(),
            ]
        )
        read = entry_probe._panel_state
        self.assertIsNone(read(dispatch, "panel", False))
        self.assertTrue(read(dispatch, "panel", False)["waitingForFirstUse"])
        with self.assertRaises(ConnectionRefusedError):
            read(dispatch, "panel", True)
        with self.assertRaises(TimeoutError):
            read(dispatch, "panel", False)


def sample(files: dict, device: str) -> dict:
    """Construct only in-memory inputs to the pure receipt validator."""
    cases = {
        f"{a}-{b}-{kind}": 30
        for a in contracts.FORMATS
        for b in contracts.FORMATS
        for kind in ("plain", "stream")
    }
    cases.update(
        dict.fromkeys(
            [
                "refresh4",
                "refresh12",
                "refresh33",
                "refresh64",
                "direct4096",
                "direct65536",
                "relay4096",
                "relay65536",
                "reject",
                "cut",
                "denied",
                "unknown",
                "timeout",
                "cancel",
                "xai-plain",
                "xai-stream",
            ],
            30,
        )
    )

    cases.update(
        {
            name + "-" + cap: 30
            for name in cases
            if name.endswith(("-plain", "-stream"))
            for cap in ("tools", "image")
        }
    )

    def period(k, s):
        width = int(k[-1]) if k.startswith(("load", "overlap")) else 1
        return dict(
            duration=s,
            samples=2 * s,
            minProcesses={"baseline": 1, "disabled": 2, "idle": 2}.get(k, 3),
            minFreeKiB=70000,
            video=True,
            peakRssKiB=30,
            peakPssKiB=21,
            cpuSeconds=0.2,
            maxGap=0.5,
            trend=[[n * 60, 30, 21, 70000] for n in range(s // 60)],
            errors=0,
            concurrency=width,
            batches=[s // width if n == width else 0 for n in range(1, 5)],
            completed=s,
            observations=s,
            closest=[
                dict(
                    start=-4,
                    writerStart=-3,
                    reserved=-2,
                    dispatch=-1,
                    upstream=0,
                    read=1,
                    flushed=3,
                    client=2,
                    last=5,
                )
                for _ in range(4)
            ],
        )

    return dict(
        device=device,
        run=secrets.token_hex(12),
        schema=3,
        scope="campaign",
        videoPreflight={"vinFrames": 100, "encodedFrames": 90},
        entryVerified=True,
        environment="device",
        arch="armv7l",
        codec="h264",
        manifest=build.fingerprint(files),
        recovered=True,
        videoActive=True,
        failures=[],
        cases=cases,
        timings={
            k: ([1] * 30 if k.startswith("refresh") else [[2, 1]] * 30)
            for k in cases
        },
        windows={
            k: [period(k, s) for _ in range(1 if k == "soak" else 3)]
            for k, s in evidence.LEGACY_WINDOWS.items()
        },
    )


class StreamEvidenceTest(unittest.TestCase):
    """Replay the recorded late stream and distinguish diagnostic windows."""

    def test_desktop_protocol_and_package_are_separate(self):
        import json

        from _tools.ai_gateway import host_report

        folder = build.ROOT / "docs/ai-dashboard"
        manifest = json.loads((folder / "runtime-desktop.json").read_bytes())
        report = json.loads((folder / "protocol-v8.json").read_bytes())
        self.assertEqual(report["manifest"], manifest["manifest"])
        self.assertIn("dashboard/desktop.py", {m["path"] for m in manifest["members"]})
        summary = host_report.summarize(report)
        for arch in host_report.ARCHES:
            self.assertEqual(summary[arch]["matrix"]["checked"], 4290)
            self.assertEqual(summary[arch]["http"]["count"], 3180)
            self.assertEqual(summary[arch]["functional"]["count"], 116)
        with self.assertRaises(ValueError):
            evidence.verify_legacy(build.runtime(), [report])

    def test_pool_campaign_replays_only_its_own_windows(self):
        import hashlib
        import json

        folder = build.ROOT / "docs/ai-dashboard"
        for number, periods in (("04", 5), ("05", 21), ("06", 22)):
            stem = folder / ("go-plus-attempt-" + number)
            raw = stem.with_suffix(".jsonl").read_bytes()
            info = json.loads(stem.with_suffix(".json").read_bytes())
            self.assertEqual(
                info["journalSha256"], hashlib.sha256(raw).hexdigest()
            )
            events = list(map(json.loads, raw.splitlines()))
            pin = next(e["verified"] for e in events if "verified" in e)
            self.assertEqual(pin, info["manifest"])
            windows = [r for r in events if "window" in r]
            self.assertEqual(len(windows), periods)
            self.assertEqual(info["windowsCompleted"], periods)
            self.assertEqual(
                info["samples"], sum(r["metrics"]["samples"] for r in windows)
            )
            with self.assertRaises(ValueError):
                evidence.verify_legacy(build.runtime(), [info])
            if number != "06":
                self.assertTrue(any("aborted" in r for r in events))
                self.assertFalse(any("finished" in r for r in events))
                self.assertFalse(any(r["window"] == "soak" for r in windows))
                continue
            self.assertEqual(events[-1], {"manifest": pin, "finished": True})
            self.assertFalse(
                any("aborted" in r or "failed" in r for r in events)
            )
            matrix = next(r for r in events if "cases" in r)
            evidence.verify_case_timings(matrix["timings"], 30)
            self.assertEqual(
                matrix["cases"], dict.fromkeys(evidence.required_cases(), 30)
            )
            self.assertTrue(info["recovered"])
            self.assertFalse(info["publicRelease"])
            self.assertEqual(
                [r["window"] for r in windows],
                [
                    k
                    for k in evidence.LEGACY_WINDOWS
                    for _ in range(1 if k == "soak" else 3)
                ],
            )
            for stage in info["stages"]:
                rows = [
                    r["metrics"]
                    for r in windows
                    if r["window"] == stage["name"]
                ]
                self.assertEqual(len(rows), stage["periods"])
                self.assertEqual(
                    stage["completed"], sum(r["completed"] for r in rows)
                )
                self.assertEqual(stage["errors"], 0)
                for row in rows:
                    self.assertGreaterEqual(
                        row["duration"], evidence.LEGACY_WINDOWS[stage["name"]]
                    )
                    self.assertEqual(row["errors"], 0)
                    self.assertTrue(row["video"])
                    self.assertGreaterEqual(row["minFreeKiB"], 65536)
                    self.assertLessEqual(row["maxGap"], 3)
                    for sample in row["closest"]:
                        self.assertLess(sample["client"], sample["last"])
            soak = windows[-1]["metrics"]
            self.assertEqual(soak["observations"], soak["completed"])
            self.assertEqual(soak["completed"], 4187)
            self.assertEqual(soak["samples"], 12288)

    def test_late_stream_remains_a_failure(self):
        import hashlib
        import json

        folder = build.ROOT / "docs/ai-dashboard"
        raw = (folder / "go-plus-attempt-03.jsonl").read_bytes()
        events = list(map(json.loads, raw.splitlines()))
        checks = next(row for row in events if "cases" in row)
        self.assertEqual(
            checks["cases"], dict.fromkeys(evidence.required_cases(), 30)
        )
        evidence.verify_case_timings(checks["timings"], 30)
        self.assertFalse(any(r.get("finished") for r in events))
        self.assertEqual(
            [r["window"] for r in events if "window" in r],
            [
                name
                for name in ("baseline", "disabled", "idle", "load1", "load2")
                for _ in range(3)
            ]
            + ["load4"] * 2,
        )
        failed = next(r for r in events if "failed" in r)
        self.assertEqual(failed["phase"], "load4")
        timing = failed["failed"]["stages"]
        self.assertGreater(timing["read"], timing["last"])
        self.assertAlmostEqual(
            timing["client"] - timing["last"],
            failed["failed"]["lateMs"],
            delta=0.001,
        )
        doc = json.loads(
            (folder / "go-plus-stream-diagnostic.json").read_bytes()
        )
        self.assertEqual(hashlib.sha256(raw).hexdigest(), doc["campaignDigest"])
        self.assertEqual(
            doc["manifest"],
            next(r["verified"] for r in events if "verified" in r),
        )
        self.assertFalse(doc["release"])
        short = []
        for test in doc["experiments"]:
            self.assertTrue(test["recoveryMatch"])
            if test["variant"] == "current":
                self.assertFalse(test["complete"])
                self.assertGreater(test["failure"]["lateMs"], 0)
                continue
            self.assertTrue(test["complete"])
            rows = [w for w in test["windows"] if w["window"] == "load4"]
            self.assertEqual(len(rows), 3)
            for number, w in enumerate(rows, 1):
                if w["duration"] < evidence.LEGACY_WINDOWS["load4"]:
                    short.append((test["index"], number, w["duration"]))
                self.assertEqual(w["completed"], sum(w["batches"]) * 4)
                self.assertEqual(w["observations"], w["completed"])
                margin = min(s["last"] - s["client"] for s in w["closest"])
                self.assertGreater(margin, 0)
                self.assertAlmostEqual(margin, w["minMarginMs"], places=4)
        self.assertEqual(short, [(2, 2, 59.924)])
        files = {"main.py": b"fixture"}
        invalid = sample(files, "Go+")
        invalid["windows"]["load4"][1]["duration"] = short[0][2]
        with self.assertRaises(ValueError):
            evidence.verify_legacy(files, [invalid])
        with self.assertRaises(ValueError):
            evidence.verify_legacy(build.runtime(), [doc])


class DeviceGate(unittest.TestCase):
    def test_one_hour_independent_evidence(self):
        files = {"main.py": b"test"}
        row = sample(files, "Go+")
        window = row["windows"]["soak"][0]
        window.update(duration=3600, completed=3600, observations=3600,
                      batches=[3600, 0, 0, 0])
        row.update(scope="soak", windows={"soak": [window]}, cases={},
                   timings={}, archive=build.sha(b"test"))
        with mock.patch.object(build, "checked_archive", return_value=b"test"):
            evidence.verify_section(files, row, "soak")
            for change in (dict(archive="stale"), dict(device="Go"),
                           dict(windows={"soak": [window, window]}),
                           dict(scope="protocol"), dict(recovered=False)):
                with self.assertRaises(ValueError):
                    evidence.verify_section(files, row | change, "soak")
            window["duration"] = 3599.9
            with self.assertRaises(ValueError):
                evidence.verify_section(files, row, "soak")

    def test_builder_has_no_report_input(self):
        with mock.patch.object(build, "candidate", return_value={}), \
             mock.patch.object(build, "_archive", return_value=b"data"):
            self.assertEqual(build.build(), (build.NAME, b"data"))

    def test_inventory_reproduces_manifest_without_authorizing_archive(self):
        files = build.runtime()
        inv = build.inventory(files)
        self.assertEqual(inv["manifest"], build.fingerprint(files))
        self.assertEqual(inv["fileCount"], len(files))
        self.assertEqual(inv["expandedBytes"], sum(map(len, files.values())))
        self.assertEqual([v["path"] for v in inv["members"]], sorted(files))
        for item in inv["members"]:
            leaf = item["path"]
            self.assertEqual(int(item["mode"], 8), build.mode(leaf))
            self.assertEqual(item["sha256"], build.sha(files[leaf]))
            self.assertEqual(item["size"], len(files[leaf]))
        with self.assertRaises(ValueError):
            evidence.verify_legacy(files, [inv])

    def test_short_long_identity_and_missing_evidence(self):
        self.assertEqual(evidence.LEGACY_WINDOWS["soak"], 7_200)
        self.assertEqual(evidence.WINDOWS["soak"], 3_600)
        files = {"main.py": b"sample"}
        pair = [sample(files, n) for n in ("Go", "Go+")]
        evidence.verify_legacy(files, [pair[1]])
        for report in pair:
            evidence.verify_device(files, report)
        for rows in ([], pair, [pair[0]], [pair[1], pair[1]]):
            with self.assertRaises(ValueError):
                evidence.verify_legacy(files, rows)
        with self.assertRaises(ValueError):
            evidence.verify_legacy({"main.py": b"changed"}, [pair[1]])
        for bad in (
            {"environment": "qemu"},
            {"entryVerified": False},
            {"schema": 1},
            {"schema": 2},
            {"manifest": "mismatch"},
            {"recovered": False},
            {"run": ""},
            {"scope": "functional"},
            {"videoPreflight": {"vinFrames": 100, "encodedFrames": 0}},
            {"device": "Go"},
            {"cases": {}},
            {"timings": {}},
            {"videoActive": False},
            {"codec": "h265"},
            {"failures": ["interrupted"]},
        ):
            with self.subTest(fields=tuple(bad)), self.assertRaises(ValueError):
                evidence.verify_legacy(files, [pair[1] | bad])
        for key, value in (
            ("closest", []),
            ("observations", 1),
            ("duration", 7_199),
            ("duration", 7_210),
            ("minProcesses", 2),
            ("minProcesses", None),
            ("errors", 1),
            ("samples", 2),
            ("minFreeKiB", 65535),
            ("trend", []),
            ("maxGap", 8),
        ):
            broken = copy.deepcopy([pair[1]])
            broken[0]["windows"]["soak"][0][key] = value
            with self.assertRaises(ValueError):
                evidence.verify_legacy(files, broken)

    def test_short_windows_are_not_legacy_endurance(self):
        files = {"main.py": b"fixture"}
        short = sample(files, "Go+")
        short.update(scope="functional", cases=dict.fromkeys(short["cases"], 1))
        short["timings"] = {k: v[:1] for k, v in short["timings"].items()}
        for key in ("baseline", "soak"):
            del short["windows"][key]
        for windows in short["windows"].values():
            for row in windows:
                row.update(duration=0.1, samples=2, trend=row["trend"][:1])
        evidence.verify_functional(files, short)
        with self.assertRaises(ValueError):
            evidence.verify_legacy(files, [short])
        for key, value in (
            ("errors", 1),
            ("video", False),
            ("minFreeKiB", 1),
            ("closest", []),
            ("concurrency", 2),
            ("observations", 0),
        ):
            invalid = copy.deepcopy(short)
            invalid["windows"]["overlap4"][0][key] = value
            with self.assertRaises(ValueError):
                evidence.verify_functional(files, invalid)
        bad = copy.deepcopy(short)
        bad["timings"]["xai-stream"] = [[2, 3]]
        with self.assertRaises(ValueError):
            evidence.verify_functional(files, bad)
        short["windows"]["idle"].pop()
        with self.assertRaises(ValueError):
            evidence.verify_functional(files, short)

    def test_application_and_lab_boundaries(self):
        files = build.runtime()
        self.assertNotIn("assets/source.json", files)
        self.assertEqual(
            [k for k in files if k.startswith("assets/bin/")],
            ["assets/bin/relay-armv7"],
        )
        self.assertEqual(
            list((build.APP / "native").rglob("go.mod")),
            [build.APP / "native/go.mod"],
        )
        for value in files.values():
            self.assertNotIn(b"theupdateframework/", value)
        self.assertTrue(set(build.NATIVE) <= set(files))
        for leaf in build.NATIVE:
            key = "ai-dashboard/" + leaf
            self.assertEqual(build.LOCK[leaf], privacy_rules._REVIEWED[key][0])
            self.assertEqual(build.mode(leaf), 0o755)
        items, blocks = product.inputs(files)
        names = {k for k, _, _, _ in items}
        self.assertNotIn("app/appbase.py", names)
        self.assertNotIn("app/tests", names)
        self.assertIn("lab/ai_gateway/device_load.py", names)
        self.assertEqual(len(names), len(blocks))
        with mock.patch.object(
            product.legacy, "_ssh", side_effect=lambda _, cmd: cmd
        ):
            cmd, script = product._command(
                SimpleNamespace(), "soak", "digest"
            )
        self.assertEqual(cmd[0], "unshare")
        for flag in ("--pid", "--net", "--mount", "--ipc", "--uts"):
            self.assertIn(flag, cmd)
        self.assertNotIn(b"apt-get install", script)
        self.assertIn(b"--no-new-privs", script)
        self.assertIn(b"--bounding-set=-all", script)

    def test_real_overlap_independent_of_short_stream_peak(self):
        files = {"main.py": b"sample"}
        pair = [sample(files, "Go+")]
        windows = pair[0]["windows"]
        windows["load4"][0].update(concurrency=3, batches=[0, 6, 9, 0])
        evidence.verify_legacy(files, pair)
        windows["overlap4"][2].update(concurrency=3, batches=[0, 6, 9, 0])
        with self.assertRaises(ValueError):
            evidence.verify_legacy(files, pair)
        windows["overlap4"][2]["concurrency"] = 4
        with self.assertRaises(ValueError):
            evidence.verify_legacy(files, pair)
        del windows["load4"]
        with self.assertRaises(ValueError):
            evidence.verify_legacy(files, pair)

    def test_go_sources_remain_pinned(self):
        root = build.APP / "native"
        for name, required in (
            ("go.mod", ("relaykit v0.3.9", "packages/go v0.4.1")),
        ):
            content = (root / name).read_text()
            self.assertNotIn("replace ", content)
            for dependency in required:
                self.assertIn(dependency, content)
        self.assertNotIn("vendor", {p.name for p in root.rglob("*")})

    def test_product_samples_are_not_board_approval(self):
        import json

        from _tools.ai_gateway import host_report

        record = json.loads(host_report.DEST.read_bytes())
        summary = host_report.summarize(record)
        for arch in ("amd64", "armv7"):
            self.assertEqual(summary[arch]["matrix"]["checked"], 3240)
            self.assertEqual(
                summary[arch]["matrix"]["rejectedBeforeSend"], 1230
            )
            self.assertEqual(summary[arch]["http"]["count"], 1140)
            self.assertEqual(summary[arch]["standard"]["count"], 1140)
            for width in ("1", "2", "4"):
                self.assertGreater(
                    summary[arch]["resources"][width]["completed"], 0
                )
        with self.assertRaises(ValueError):
            evidence.verify_legacy(build.runtime(), list(record["runs"].values()))
        record["runs"]["armv7"]["core"]["groups"][0]["rows"][0]["attempts"] = 2
        with self.assertRaises(ValueError):
            host_report.summarize(record)

    def test_extended_protocol_and_missing_samples(self):
        import json

        from _tools.ai_gateway import host_report

        path = host_report.DEST.with_name("protocol-v2.json")
        record = json.loads(path.read_bytes())
        result = host_report.summarize(record)
        for arch in ("amd64", "armv7"):
            self.assertEqual(
                result[arch]["matrix"],
                dict(checked=4290, rejectedBeforeSend=510),
            )
            self.assertEqual(result[arch]["http"]["count"], 3180)
            self.assertNotIn("resources", result[arch])
        rows = record["runs"]["amd64"]["core"]["groups"]
        feature = next(
            g
            for g in rows
            if g.get("case") == "tools-stream" and g["source"] != g["target"]
        )
        feature["rows"][0].update(status=422, attempts=0)
        with self.assertRaises(ValueError):
            host_report.summarize(record)
        with self.assertRaises(ValueError):
            evidence.verify_legacy(build.runtime(), list(record["runs"].values()))

    def test_protocol_only_replay_is_not_a_campaign(self):
        import json

        from _tools.ai_gateway import host_report

        path = host_report.DEST.with_name("protocol-v3.json")
        record = json.loads(path.read_bytes())
        self.assertEqual(record["schema"], 3)
        self.assertEqual(record["scope"], "protocol")
        summary = host_report.summarize(record)
        for arch in ("amd64", "armv7"):
            self.assertEqual(summary[arch]["matrix"]["checked"], 4290)
            self.assertEqual(summary[arch]["http"]["count"], 3180)
            self.assertEqual(summary[arch]["functional"]["count"], 116)
        with self.assertRaises(ValueError):
            evidence.verify_legacy(build.runtime(), [record])
        invalid = copy.deepcopy(record)
        del invalid["shortChecks"]["armv7"]["refresh64"]
        with self.assertRaises(ValueError):
            host_report.summarize(invalid)
        for key in ("manifest", "schema"):
            with self.assertRaises(ValueError):
                host_report.summarize(record | {key: "changed"})
        with self.assertRaises(ValueError):
            host_report.summarize(record | {"manifest": "0" * 64})
        with mock.patch.object(build, "runtime", side_effect=AssertionError):
            self.assertEqual(host_report.summarize(record), summary)
        record["runs"]["armv7"]["core"]["sha256"] = "0" * 64
        with self.assertRaises(ValueError):
            host_report.summarize(record)

    def test_archived_and_current_protocol_evidence_is_separate(self):
        import json

        from _tools.ai_gateway import host_report

        old, new = [
            json.loads(host_report.DEST.with_name(name).read_bytes())
            for name in ("protocol-v4.json", "protocol-v5.json")
        ]
        self.assertNotEqual(old["manifest"], new["manifest"])
        self.assertIn(old["manifest"], host_report.RECORDED_HOSTS)
        for report in (old, new):
            result = host_report.summarize(report)
            for arch in host_report.ARCHES:
                self.assertEqual(result[arch]["functional"]["count"], 116)
            with self.assertRaises(ValueError):
                evidence.verify_legacy(build.runtime(), [report])
        old["runs"]["armv7"]["core"]["sha256"] = "0" * 64
        with self.assertRaises(ValueError):
            host_report.summarize(old)

    def test_idle_pool_change_is_bound_to_the_tested_host(self):
        import json

        from _tools.ai_gateway import host_report

        def load(name):
            return json.loads(host_report.DEST.with_name(name).read_bytes())

        old = load("protocol-v6.json")
        new = load("protocol-v7.json")
        self.assertNotEqual(old["manifest"], new["manifest"])
        for report in (old, new):
            summary = host_report.summarize(report)
            for arch in host_report.ARCHES:
                self.assertEqual(summary[arch]["matrix"]["checked"], 4290)
                self.assertEqual(summary[arch]["http"]["count"], 3180)
                self.assertEqual(summary[arch]["functional"]["count"], 116)
            with self.assertRaises(ValueError):
                evidence.verify_legacy(build.runtime(), [report])
        for source, other in ((old, new), (new, old)):
            with self.assertRaises(ValueError):
                host_report.summarize(source | {"manifest": other["manifest"]})

    def test_incomplete_extended_receipts(self):
        files = {"main.py": b"fixture"}
        for missing in (
            "refresh33",
            "refresh64",
            "chat-gemini-stream-tools",
            "xai-plain-image",
        ):
            info = sample(files, "Go")
            for field in ("cases", "timings"):
                del info[field][missing]
            with self.assertRaises(ValueError):
                evidence.verify_device(files, info)
        info = sample(files, "Go")
        row = info["windows"]["load4"][0]["closest"][0]
        row["client"] = row["last"]
        with self.assertRaises(ValueError):
            evidence.verify_device(files, info)


class DeviceTransportTest(unittest.TestCase):
    """Keep real transfer failures distinct from idle TLS shutdown."""

    def test_transport_phase_is_redacted_and_still_fails(self):
        from collections import Counter

        from _tools.ai_gateway import device_load

        server = object.__new__(device_load.LocalServer)
        server.lab = SimpleNamespace(errors=Counter())

        def handle_one_request(self):
            try:
                raise ConnectionResetError(secrets.token_hex(12))
            except ConnectionResetError:
                server.handle_error(None, None)

        for used, line, phase in (
            (False, None, "first"),
            (True, None, "next"),
            (True, b"POST", "request"),
        ):
            handle_one_request(
                SimpleNamespace(_handled=used, raw_requestline=line)
            )
            self.assertEqual(
                server.lab.last_handler,
                {"category": "ConnectionResetError", "phase": phase},
            )
        self.assertEqual(server.lab.errors["handler"], 3)

    def test_failure_counts_are_fixed_and_keep_archive_gaps(self):
        from _tools.ai_gateway import device_load

        lab = SimpleNamespace(errors={"handler": 1, "arbitrary": 2})
        failure = device_load.WorkloadError("workload incomplete", lab, 3)
        self.assertEqual(failure.counts["archiveGaps"], 3)
        self.assertEqual(failure.counts["handler"], 1)
        self.assertEqual(failure.counts["other"], 2)
        self.assertNotIn("arbitrary", failure.counts)

    def test_idle_read_after_success(self):
        import threading

        from _tools.ai_gateway import device_load, traffic

        handler = object.__new__(device_load.ModelHandler)
        lab = SimpleNamespace(lock=threading.Lock())
        handler.server = SimpleNamespace(lab=lab)

        def completed():
            handler.raw_requestline = b"POST / HTTP/1.1"
            handler.close_connection = False

        def interrupted():
            completed()
            raise BrokenPipeError()

        with mock.patch.object(
            traffic.Handler, "handle_one_request", side_effect=BrokenPipeError
        ):
            with self.assertRaises(BrokenPipeError):
                handler.handle_one_request()
        with mock.patch.object(
            traffic.Handler, "handle_one_request", side_effect=completed
        ):
            handler.handle_one_request()
        with mock.patch.object(
            traffic.Handler, "handle_one_request", side_effect=interrupted
        ):
            with self.assertRaises(BrokenPipeError):
                handler.handle_one_request()
        with mock.patch.object(
            traffic.Handler, "handle_one_request", side_effect=BrokenPipeError
        ):
            handler.handle_one_request()
        self.assertTrue(handler.close_connection)
        self.assertEqual(lab.idle_closes, 1)

    def test_private_proc_without_thread_children(self):
        from _tools import ai_dashboard_device as device

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for pid, parent in ((1, 0), (2, 1), (3, 2), (4, 2), (5, 3)):
                path = root / str(pid)
                path.mkdir()
                (path / "stat").write_text(f"{pid} (a) b) S {parent} 0")
            with mock.patch.object(device, "LOCAL", root):
                nodes = list(device._descendants(2))
            self.assertCountEqual([p.name for p in nodes], ["2", "3", "4", "5"])

    def test_only_device_soak_uses_one_hour(self):
        import asyncio

        from _tools.ai_gateway import device_load

        async def invoke(section):
            load = device_load.Mixed(1, section)
            ctl = SimpleNamespace(
                board=SimpleNamespace(
                    config={
                        "revision": 0,
                        "accounts": {
                            "bench-chat": {
                                "id": "chat",
                                "defaultModelRef": "example",
                            }
                        },
                    },
                    call_keys={"chat": "key"},
                    state={"health": {}, "gaps": 0},
                    command=None,
                ),
                work=mock.AsyncMock(),
                calls=set(),
                attach=mock.Mock(),
                detach=mock.Mock(),
                call=mock.AsyncMock(
                    side_effect=lambda cmd, device: (
                        {"batchId": len(cmd["names"])}
                        if cmd["op"] == "refresh"
                        else {
                            "waiting": 0,
                            "running": 0,
                            "total": cmd["batchId"],
                            "ok": cmd["batchId"],
                        }
                    )
                ),
            )
            lab = SimpleNamespace(
                fleet=SimpleNamespace(keys=list(range(8))), errors={}
            )
            windows = []

            async def observe(kind, duration, work):
                windows.append((kind, duration))
                if kind.startswith(("load", "overlap")):
                    load.peak = int(kind[-1])

            load.window = observe
            with (
                mock.patch.object(device_load, "report"),
                mock.patch.object(
                    device_load.asyncio, "to_thread", new=mock.AsyncMock()
                ),
            ):
                await load(lab, ctl, {})
            return windows

        expected = [(f"load{n}", 60) for n in (1, 2, 4) for _ in range(3)]
        expected.extend([("overlap4", 60)] * 3)
        self.assertEqual(asyncio.run(invoke("soak")), [("soak", 3600)])
        self.assertEqual(asyncio.run(invoke("functional")), expected)
        self.assertEqual(asyncio.run(invoke("load2")), [("load2", 60)])
        self.assertEqual(asyncio.run(invoke("protocol")), [])

    def test_client_time_and_vendor_witness_must_agree(self):
        from _tools.ai_gateway import product_lab, traffic

        call = traffic.Attempt("messages", 0, "load", 0, incremental=True)
        call.upstream.append((1, True))
        call.closed.set()
        call.sent = 2.0
        result = {"start": 1.0, "first": 1.9, "done": True, "issues": []}
        with mock.patch.object(product_lab.time, "monotonic", return_value=2.1):
            self.assertEqual(
                product_lab.verdict(result, call, True, "load"), [1100, 900]
            )
        for first in (None, 2.0, 2.018552):
            with self.assertRaisesRegex(ValueError, "late first content"):
                product_lab.verdict(
                    result | {"first": first}, call, True, "load"
                )
        for change in ({"issues": ["usage"]}, {"error": "EOFError"}):
            with self.assertRaises(ValueError):
                product_lab.verdict(result | change, call, True, "overlap")
        call.upstream.append((1, True))
        with self.assertRaisesRegex(ValueError, "incorrect upstream"):
            product_lab.verdict(result, call, True, "load")

    def test_separate_client_in_private_lab_only(self):
        items, _ = product.inputs({"main.py": b"sample"})
        paths = {row[0] for row in items}
        self.assertIn("lab/ai_gateway/device_client.py", paths)
        self.assertNotIn("app/ai_gateway/device_client.py", paths)
        self.assertFalse(
            any("device_client.py" in row for row in build.SOURCES)
        )

    def test_dispatch_diagnostics_emit_only_fixed_categories(self):
        from _tools.ai_gateway import product_lab, traffic

        call = traffic.Attempt("private", 0, "private", 0)
        call.problems.update(("history", "private"))
        row = {"start": 1.0, "first": None}
        with self.assertRaises(product_lab.DispatchError) as error:
            product_lab.verdict(row, call, True, "private")
        evidence = error.exception.details
        self.assertEqual(evidence["attempts"], 0)
        self.assertFalse(evidence["closed"])
        self.assertEqual(evidence["problems"], ["history"])
        self.assertNotIn("private", repr(evidence))

    def test_independent_faults_preserve_other_routes_and_billing(self):
        from _tools.ai_gateway import device_load

        board = SimpleNamespace(
            config={
                "accounts": {
                    "bench-chat": {"id": "chat", "defaultModelRef": "model"}
                }
            },
            call_keys={"chat": "key"},
            state={
                "active": {},
                "health": {"chat": True, "peer": True},
                "modelCooldowns": {"model": 30, "peer": 60},
                "deniedCredentials": {"peer": 401},
                "charges": {"unknown": 1},
                "scopeHolds": ["pending"],
            },
        )
        keys = device_load._fault_keys(board)
        with self.assertRaises(ValueError):
            device_load._finish_fault(board, keys, "403")
        board.state["deniedCredentials"]["key"] = 403
        board.state["active"]["request"] = True
        with self.assertRaises(ValueError):
            device_load._finish_fault(board, keys, "403")
        board.state["active"].clear()
        device_load._finish_fault(board, keys, "403")
        for field, ref in keys:
            self.assertNotIn(ref, board.state[field])
            self.assertIn("peer", board.state[field])
        self.assertEqual(board.state["charges"], {"unknown": 1})
        self.assertEqual(board.state["scopeHolds"], ["pending"])
