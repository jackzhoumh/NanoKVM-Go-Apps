"""Synthetic admission, restoration and aggregate accounting tests."""

import io
import json
import tempfile
import unittest
import zipfile
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from _tools import clash_acceptance as checks
from _tools import pair_device as pair


class DeviceChecks(unittest.TestCase):
    def test_isolated_run_requires_every_export_and_observed_overlap(self):
        forms = dict.fromkeys(("jsonl", "csv", "sqlite"), "ok")
        monitor = dict(
            devices=11, samples=10, exports=forms, monitorOnly=True, paired=True
        )
        probes = [
            dict(limit=k, peerPeak=k, requests=24, roundMs=[1, 2, 3])
            for k in (1, 2)
        ]
        result = {
            "exit": 0,
            "changed": [],
            "isolation": {"loopback": True},
            "applications": {
                "clash-go": dict(resourceSamples=3, result=probes),
                "monitor-go": dict(resourceSamples=3, result=monitor),
            },
        }
        self.assertTrue(pair.complete(result))
        forms["csv"] = "unsupported"
        self.assertFalse(pair.complete(result))
        forms["csv"] = "ok"
        probes[1]["peerPeak"] = 1
        self.assertFalse(pair.complete(result))
        probes[1]["peerPeak"] = 2
        result["changed"] = ["listeners"]
        self.assertFalse(pair.complete(result))

    def test_preflight_no_private_identifiers(self):
        with (
            mock.patch.object(Path, "read_bytes", return_value=b"NanoKVM-Go"),
            mock.patch.object(
                checks,
                "_memory",
                return_value={"MemTotal": 349436, "MemAvailable": 100000},
            ),
            mock.patch.object(checks, "_sys", return_value="inactive"),
        ):
            info = checks.preflight()
        self.assertEqual(info["resourceTier"], "Go+")
        self.assertEqual(
            set(info["services"]),
            {checks.SERVICE, checks.MONITOR, checks.MONITOR_INFO},
        )
        self.assertNotIn("address", info)
        self.assertNotIn("serial", info)

    def test_comparison_unknown_never_passes(self):
        row = {"ownedPaths": ["absent"], "routes": "same"}
        self.assertTrue(checks.difference(row, row)["equal"])
        for after in ({}, {"routes": "same"}, {"ownedPaths": ["absent"]}):
            self.assertFalse(checks.difference(row, after)["equal"])
        self.assertFalse(checks.difference({}, {})["equal"])
        for bad in (
            {"routes": None},
            {"ownedPaths": []},
            {"routes": "different"},
        ):
            self.assertFalse(checks.difference(row, row | bad)["equal"])

    def test_policy_checkpoint_preserves_chain_policy_and_rule_arguments(self):
        self.assertEqual(
            checks._policy_line(":INPUT ACCEPT [11:857]"), ":INPUT ACCEPT"
        )
        self.assertNotEqual(
            checks._policy_line(":INPUT DROP [11:857]"), ":INPUT ACCEPT"
        )
        rule = "-A INPUT -m comment --comment [11:857]"
        self.assertEqual(checks._policy_line(rule), rule)

    def test_monitor_sample_and_replaced_pid(self):
        first = [(100, "start", 10, 256, 2), (101, "helper", 10, 50, 3)]
        last = [(100, "start", 20, 360, 2), (101, "helper", 15, 51, 4)]

        def run(rows):
            with (
                mock.patch.object(checks, "_group", side_effect=[first, rows]),
                mock.patch.object(
                    checks, "_memory", return_value={"MemAvailable": 90000}
                ),
                mock.patch.object(checks.time, "sleep"),
                mock.patch.object(
                    checks.time, "monotonic", side_effect=[0, 0, 1]
                ),
            ):
                return checks.sample(0, 1, app="monitor-go")

        result = run(last)
        self.assertEqual(result["monitorPeakPssKiB"], 411)
        self.assertEqual(result["fdsDelta"], 1)
        self.assertFalse(result["fullDuration"])
        with self.assertRaises(RuntimeError):
            run(last[:1])

    def test_payload_requires_matching_archives(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)

            def builder(app, script):
                path = base / app
                (path / "tests").mkdir(parents=True)
                (path / "tests" / script).write_bytes(b"test")
                blob = io.BytesIO()
                with zipfile.ZipFile(blob, "w") as z:
                    z.writestr(app + "/main.py", b"app")
                name = app + ".zip"
                (base / name).write_bytes(blob.getvalue())
                return SimpleNamespace(
                    APP=path, build=lambda: (name, blob.getvalue())
                )

            with (
                mock.patch.object(
                    pair, "build_clash", builder("clash-go", "probe_lab.py")
                ),
                mock.patch.object(
                    pair,
                    "build_monitor",
                    builder("monitor-go", "device_lab.py"),
                ),
            ):
                raw, pin, hashes = pair.payload(base)
                self.assertEqual(len(pin), 64)
                self.assertEqual(len(hashes), 2)
                self.assertEqual(len(json.loads(raw.split(b"\n", 1)[0])), 4)
                (base / "monitor-go.zip").write_bytes(b"changed")
                with self.assertRaises(ValueError):
                    pair.payload(base)

    def test_only_temporary_ssh_control_socket(self):
        args = SimpleNamespace(target="invalid", socket=Path("unused"))
        with mock.patch.object(
            pair.ai_dashboard_benchmark, "_ssh", side_effect=lambda a, c: c
        ):
            cmd, data = pair._command(args, "trial", "digest")
        self.assertEqual(cmd[0], "unshare")
        self.assertTrue(
            {"--mount", "--pid", "--net", "--ipc", "--uts"} <= set(cmd)
        )
        self.assertIn(b"no-new-privs", data)
        self.assertIn(b"--bounding-set=-all", data)
        self.assertIn(b"remount,bind,ro", data)
        self.assertNotIn(b"sshpass", data)
