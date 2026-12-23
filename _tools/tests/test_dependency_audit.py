"""Offline dependency and candidate gates, without invoking device services."""

import gzip
import hashlib
import json
import subprocess
import tempfile
import tomllib
import unittest
from pathlib import Path
from unittest import mock

from _tools import dependency_audit as audit
from _tools import monitor_rsa as native


class InventoryTest(unittest.TestCase):
    def test_only_explained_compatibility_pins_pass(self):
        table = dict(audit.TARGETS["bundled"]["@tanstack/table-core"])
        table["name"] = "@tanstack/table-core"
        self.assertEqual(
            audit._assessment("assets", table)["status"], "retained"
        )
        for change in (
            {"reason": ""},
            {"compatible": "8.21.2"},
            {"version": "8.21.2"},
            {"target": None},
        ):
            self.assertEqual(
                audit._assessment("assets", table | change)["status"], "pending"
            )

    def test_compatibility_gate_rejects_drift_without_network(self):
        args = ["audit", "--require-compatible", "--json"]
        with (
            mock.patch("sys.argv", args),
            mock.patch("builtins.print"),
            mock.patch("socket.socket", side_effect=AssertionError),
        ):
            self.assertEqual(audit.main(), 0)
            with mock.patch.dict(audit.TARGETS["voiceWheels"], av="19.1.1"):
                self.assertEqual(audit.main(), 1)
            with mock.patch.dict(
                audit.TARGETS["monitorResolution"], clear=True
            ):
                self.assertEqual(audit.main(), 2)

    def test_resolved_rust_graph_and_armhf_limits(self):
        report = audit.inventory()
        self.assertEqual(len(report["components"]), 42)
        self.assertFalse(report["incompatible"])
        self.assertEqual(report["deviceStatus"], "unverified")
        self.assertEqual(
            {
                r["name"]
                for r in report["voiceWheelPins"]
                if not r["armhfWheel"]
            },
            {"audioop-lts", "tornado", "cffi", "google-crc32c", "pylibsrtp"},
        )
        rust = report["monitorRust"]
        self.assertTrue(all(r["registryLicense"] for r in rust))
        wasm = next(r for r in rust if r["name"] == "uuid-rng-internal")
        self.assertEqual(wasm["architectures"], [])
        self.assertFalse(wasm["direct"])
        for row in rust:
            if row["version"] != row["latest"]:
                self.assertTrue(row["constraint"])
        evidence = audit.TARGETS["monitorResolution"]
        with mock.patch.dict(
            evidence["uuid-rng-internal 1.30.0"], targets=["armv7"]
        ):
            with self.assertRaises(ValueError):
                audit._rust()

    def test_both_mihomo_archives_checked_without_execution(self):
        folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        version = audit.TARGETS["mihomo"]
        release = dict(
            draft=False, prerelease=False, tag_name=version, assets=[]
        )
        for arch, width, machine in (("armv7", 1, 40), ("arm64", 2, 183)):
            raw = bytearray(64)
            raw[:6] = b"\x7fELF" + bytes((width, 1))
            raw[18] = machine
            blob = gzip.compress(bytes(raw))
            leaf = f"mihomo-linux-{arch}-{version}.gz"
            (folder / leaf).write_bytes(blob)
            release["assets"].append(
                dict(
                    name=leaf,
                    state="uploaded",
                    size=len(blob),
                    digest="sha256:" + hashlib.sha256(blob).hexdigest(),
                    browser_download_url=(
                        "https://github.com/MetaCubeX/mihomo/releases/download/"
                        + version
                        + "/"
                        + leaf
                    ),
                )
            )
        (folder / "release.json").write_text(json.dumps(release))
        with mock.patch.object(subprocess, "run", side_effect=AssertionError):
            self.assertEqual(
                set(audit.mihomo_candidate(folder)), {"armhf", "arm64"}
            )
            (folder / leaf).write_bytes(blob[:-1] + bytes([blob[-1] ^ 1]))
            with self.assertRaises(ValueError):
                audit.mihomo_candidate(folder)

    def test_host_evidence_rejects_module_or_target_drift(self):
        evidence = "relay: go1.27.5\n\tdep\tmod\tv1.0.0\th1:demo\n"
        for name in (
            "CGO_ENABLED=0",
            "GOARCH=arm",
            "GOARM=7",
            "GOOS=linux",
            "-trimpath=true",
        ):
            evidence += "\tbuild\t" + name + "\n"
        rows = [dict(name="mod", version="v1.0.0", checksum="h1:demo")]
        with mock.patch(
            "subprocess.check_output", return_value=evidence
        ) as read:
            audit.verify_go(rows)
            self.assertEqual(
                read.call_args.kwargs["env"]["GOTOOLCHAIN"], "local"
            )
            for wrong in ("h1:demo", "GOARM=7", "v1.0.0"):
                read.return_value = evidence.replace(wrong, "changed")
                with self.assertRaises(ValueError):
                    audit.verify_go(rows)

    def test_full_runtime_metadata_without_network(self):
        with mock.patch("socket.socket", side_effect=AssertionError):
            result = audit.inventory()
        self.assertEqual(len(result["systemPackages"]), 6)
        self.assertIn(
            "python3-audioop-lts", result["systemPackages"]["voice-record"]
        )
        self.assertIn("python3-uvloop", result["systemPackages"]["clash-go"])
        self.assertIn("openssh-client", result["systemPackages"]["monitor-go"])
        self.assertIn("libasound2t64", result["systemPackages"]["pet-go"])
        self.assertIn("libsqlite3-0", result["systemPackages"]["dice-go"])
        self.assertIn(
            "ca-certificates", result["systemPackages"]["ai-dashboard"]
        )
        self.assertEqual(sum(r["direct"] for r in result["dashboardGo"]), 2)
        rows = result["monitorRust"]
        self.assertEqual(
            len(rows),
            len(
                tomllib.loads((native.NATIVE / "Cargo.lock").read_text())[
                    "package"
                ]
            )
            - 1,
        )
        self.assertEqual(sum(r["direct"] for r in rows), 6)
        self.assertEqual(
            sum(r["direct"] for r in rows if r["name"] == "base64"), 1
        )
        self.assertTrue(any(r["name"] == "rsa" for r in rows))
        self.assertNotIn(str(audit.ROOT), json.dumps(result))

    def test_device_review_unknown_packages_and_versions(self):
        packages = {
            "audio": {"installed": "1.2.0", "candidate": "1.10.0"},
            "local": {"installed": "2:1.0", "candidate": "1:2.0"},
            "lib": {"installed": "12", "candidate": "12"},
            "tool": {"candidate": "3.0"},
        }
        source = {"arch": "armhf", "packages": packages}
        result = audit.compare_system(source, {"demo": [*packages, "missing"]})
        self.assertEqual(
            {k: v["state"] for k, v in result["packages"].items()},
            {
                "audio": "upgrade",
                "local": "keep",
                "tool": "missing",
                "lib": "same",
                "missing": "unknown",
            },
        )
        with self.assertRaises(ValueError):
            audit.compare_system(
                source | {"arch": "amd64"}, {"demo": ["audio"]}
            )
        packages["audio"]["candidate"] = "--unsafe"
        with mock.patch.object(subprocess, "run", side_effect=AssertionError):
            with self.assertRaises(ValueError):
                audit.compare_system(source, {"demo": ["audio"]})
