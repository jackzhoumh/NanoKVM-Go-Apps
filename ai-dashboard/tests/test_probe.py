"""Offline capability probes and the separate read-only package review."""

import json
import resource
import secrets
import sqlite3
import ssl
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from dashboard import probe, setup
from shared import quota, selftest, startup


class RequiredProbeTest(unittest.IsolatedAsyncioTestCase):
    async def test_cache_never_substitutes_for_live_gateway(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            data, archive = root / "data", root / "history"
            data.mkdir(mode=0o700)
            archive.mkdir(mode=0o700)
            control = SimpleNamespace(
                board=SimpleNamespace(budget=quota.Budget(data, archive)),
                diagnostic=mock.Mock(),
            )

            async def run(status):
                check = startup.Session()

                async def ready():
                    await check.web_checked.wait()
                    check.items["relay"] = status
                    check.web_imported.set()

                import asyncio

                await asyncio.gather(
                    probe.required(control, root, check), ready()
                )
                return check.items

            async def direct(session, fn):
                return fn()

            with (
                mock.patch.object(
                    probe.dependencies,
                    "inventory",
                    side_effect=lambda _: {key: {} for key in probe.PROVIDERS},
                ),
                mock.patch.object(startup, "paced", direct),
                mock.patch.object(probe, "_crypto_check"),
                mock.patch.object(
                    probe,
                    "_system",
                    return_value=dict.fromkeys(
                        probe.SYSTEM_PACKAGES, "verified"
                    ),
                ) as system,
                mock.patch.object(selftest, "identity", return_value="a" * 64),
                mock.patch.object(startup, "run_child") as child,
            ):
                self.assertEqual((await run("verified"))["web"], "verified")
                self.assertEqual((await run("verified"))["web"], "cached")
                self.assertEqual((await run("failed"))["web"], "failed")
                system.assert_called_once()
                child.assert_not_called()


class ProbeTest(unittest.TestCase):
    """Verify actual operations and sanitize errors at the process boundary."""

    def test_paced_relay_keeps_stricter_limits_and_checks_exit(self):
        with (
            mock.patch.object(probe.subprocess, "Popen") as launch,
            mock.patch.object(resource, "prlimit") as limit,
        ):
            child = launch.return_value.__enter__.return_value
            child.wait.return_value = 0
            limit.return_value = (3, resource.RLIM_INFINITY)
            self.assertEqual(probe._snapshot("relay"), {"problem": ""})
            self.assertEqual(launch.call_args.args[0][1:], ["--check"])
            limit.assert_called_with(child.pid, resource.RLIMIT_CPU, (3, 8))
            child.wait.assert_called_once_with()
            child.wait.return_value = 1
            with self.assertRaises(ValueError):
                probe._snapshot("relay")

    def test_paced_relay_limit_error_cleans_up_child(self):
        with (
            mock.patch.object(probe.subprocess, "Popen") as launch,
            mock.patch.object(resource, "prlimit", side_effect=OSError),
        ):
            child = launch.return_value.__enter__.return_value
            child.poll.return_value = None
            with self.assertRaises(OSError):
                probe._snapshot("relay")
            child.kill.assert_called_once_with()

    def test_address_query_is_fixed_and_offline_is_allowed(self):
        command = mock.Mock()
        command.resolve.return_value = Path("/usr/bin/ip")
        with (
            mock.patch.object(probe, "IP", command),
            mock.patch.object(probe.subprocess, "run") as run,
        ):
            run.side_effect = [
                mock.Mock(stdout=b"[]"),
                mock.Mock(stdout=b"ip utility, iproute2-1.2.3, detail"),
            ]
            self.assertEqual(probe._ip(), "1.2.3")
            self.assertEqual(
                run.call_args_list[0].args[0],
                [str(command), "-j", "-4", "addr", "show", "up"],
            )
            for call in run.call_args_list:
                self.assertTrue(call.kwargs["check"])
                self.assertEqual(call.kwargs["timeout"], 3)
            run.side_effect = [mock.Mock(stdout=b'[{"addr_info": []}]')]
            with self.assertRaises(ValueError):
                probe._ip()
            command.resolve.return_value = Path("untrusted")
            with self.assertRaises(ValueError):
                probe._ip()

    def test_trust_anchors(self):
        ctx = mock.Mock(verify_mode=ssl.CERT_REQUIRED, check_hostname=True)
        with (
            mock.patch.object(ssl, "create_default_context", return_value=ctx),
            mock.patch.object(ssl, "get_default_verify_paths") as paths,
        ):
            paths.return_value = mock.Mock(cafile=None, capath=None)
            ctx.cert_store_stats.return_value = {"x509_ca": 0}
            with self.assertRaises(FileNotFoundError):
                probe._authorities()
            paths.return_value.cafile = "invalid"
            with self.assertRaises(ValueError):
                probe._authorities()
            ctx.cert_store_stats.return_value = {"x509_ca": 1}
            probe._authorities()
            ctx.check_hostname = False
            with self.assertRaises(ValueError):
                probe._authorities()

    def test_real_file_round_trip_and_cleanup(self):
        statements = []
        opened = []
        connect = sqlite3.connect

        def capture(path, **kwargs):
            opened.append(path)
            db = connect(path, **kwargs)
            db.set_trace_callback(statements.append)
            return db

        with mock.patch.object(sqlite3, "connect", side_effect=capture):
            self.assertEqual(probe._sqlite(), sqlite3.sqlite_version)
        self.assertEqual(len(opened), 2)
        self.assertFalse(opened[0].parent.exists())
        self.assertTrue(opened[1].endswith("?mode=ro"))
        self.assertIn("COMMIT", statements)
        self.assertIn("ROLLBACK", statements)
        self.assertIn("PRAGMA quick_check", statements)

    def test_system_errors_do_not_extend_install_permissions(self):
        marker = secrets.token_hex(16)
        with (
            mock.patch.object(probe.dependencies, "inventory", return_value={}),
            mock.patch.object(probe, "_ip", side_effect=FileNotFoundError),
            mock.patch.object(probe, "_authorities", side_effect=ValueError),
            mock.patch.object(
                probe, "_sqlite", side_effect=sqlite3.OperationalError(marker)
            ),
        ):
            report = probe._snapshot()
        self.assertNotIn(marker, json.dumps(report))
        self.assertEqual(report["missing"], ["cryptography", "tornado"])
        self.assertEqual(report["problem"], "missing")
        self.assertEqual(
            report["system"],
            {"ip": "missing", "ca": "broken", "sqlite": "broken"},
        )
        job = setup.Job(mock.Mock(root=Path(".")))
        with mock.patch.object(setup.packages, "plan") as plan:
            for key in report["system"]:
                with self.assertRaises(setup.packages.Blocked):
                    job._resolve(report | {"missing": [key]}, False)
            plan.assert_not_called()
            job._resolve(report, False)
            self.assertEqual(plan.call_args.args[1], report["missing"])
            self.assertEqual(plan.call_args.args[2], probe.PROVIDERS)

    def test_cache_identity_tracks_system_inputs(self):
        self.assertIn(probe.IP, probe.STATIC_INPUTS)
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            dependency = root / "bundle"
            inputs = (*probe.STATIC_INPUTS, dependency)
            old = selftest.identity(root, "dashboard", inputs, ())
            dependency.write_bytes(b"sample")
            new = selftest.identity(root, "dashboard", inputs, ())
            self.assertNotEqual(old, new)

    def test_read_only_review_includes_system_packages(self):
        calls = []

        def run(*args):
            calls.append(args)
            if "policy" in args:
                return "Installed: 1.0\nCandidate: 1.0"
            return ""

        with mock.patch.object(setup.packages, "run", side_effect=run):
            setup.upgrade_review()
        commands = [args for args in calls if "install" in args]
        self.assertEqual(len(commands), 1)
        self.assertIn("-s", commands[0])
        self.assertIn("--only-upgrade", commands[0])
        for name in probe.SYSTEM_PACKAGES.values():
            self.assertIn(name, commands[0])
