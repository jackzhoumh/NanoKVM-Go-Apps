"""Installation, APT and wheel policy tests. No host package changes."""

import asyncio
import hashlib
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest import mock

import appbase
from voice import bootstrap, firmware, install, packages, screen, setup

APP = Path(__file__).resolve().parents[1]


def snapshot(name="tornado"):
    """Creates a simulated service report for one missing module."""
    return {
        "abi": "armhf",
        "missing": [name],
        "failed": [],
        "problem": "missing",
        "installed": {
            key: {
                "version": packages.VERSIONS[
                    bootstrap.PROVIDERS[key][0].lower()
                ]
            }
            for key in bootstrap.REQUIRED
            if key != name
        },
    }


class Apt:
    """Records requests, including command order, without invoking APT."""

    def __init__(self):
        self.calls = []
        self.version = "6.4.2-3+deb13u2"
        self.package = "python3-tornado"
        self.extra = ""
        self.dependency = False
        self.broken = False

    def __call__(self, *args, **kwargs):
        self.calls.append((args, kwargs))
        if "--audit" in args:
            return "issue" if self.broken else ""
        if "--print-architecture" in args:
            return "armhf"
        if "policy" in args:
            return "Candidate: " + self.version
        if "show" in args:
            version = args[-1].split("=")[-1]
            return (
                f"Architecture: armhf\nVersion: {version}\nSize: 350948\n"
                "Installed-Size: 1744\nSHA256: " + "b" * 64 + "\n"
            )
        if "-s" in args:
            text = f"Inst {self.package} ({self.version} repository [armhf])\n"
            if self.dependency:
                text += "Inst libexample (3.1 repository [armhf])\n"
            return text + self.extra
        if "dpkg-query" in args[0]:
            return "installed " + self.version
        return ""

    def writes(self):
        """Lists only the simulated writes."""
        return [cmd for cmd, options in self.calls if options.get("write")]


class FlowTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.stage = self.root / install.ADMIN
        self.stage.mkdir(mode=0o700, parents=True)
        self.location = self.root / install.JOURNAL
        self.deploy = mock.Mock(root=self.root)
        self.apt = Apt()
        self.snap = snapshot()
        self.enterContext(mock.patch.object(packages, "run", self.apt))
        self.enterContext(
            mock.patch.object(Path, "glob", return_value=["package-index"])
        )
        self.enterContext(mock.patch.object(packages, "_space"))
        self.report = self.enterContext(
            mock.patch.object(
                setup, "_report", side_effect=lambda: self.snap.copy()
            )
        )

    def execute(self, op: str, approval: str = "-") -> dict:
        """Simulates an independent job on every invocation."""
        setup.Job(self.deploy).run(op, approval)
        return setup.common.read(self.location, install.PACKAGE)

    def test_review_cancel_no_write_and_reentry(self):
        first = self.execute("review")
        self.assertEqual(first["stage"], "review")
        self.assertEqual(first["plan"]["download"], 350948)
        self.assertEqual(first["plan"]["expanded"], 1744 * 1024)
        self.assertEqual(
            first["plan"]["packages"][0]["version"], self.apt.version
        )
        self.assertEqual(first["plan"]["source"], "apt")
        self.assertEqual(self.location.stat().st_mode & 0o777, 0o600)
        self.assertEqual(
            self.execute("cancel", first["approval"])["stage"], "cancelled"
        )
        self.assertEqual(
            self.execute("apply", first["approval"])["reason"], "changed"
        )
        self.assertEqual(self.apt.writes(), [])

    def test_only_approved_install_then_recheck(self):
        initial = self.execute("review")
        self.report.side_effect = [self.snap, {"problem": "", "missing": []}]
        finish = self.execute("apply", initial["approval"])
        self.assertEqual(finish["stage"], "ready")
        self.assertEqual(finish["lastInstall"]["digest"], initial["digest"])
        self.assertEqual(len(self.apt.writes()), 1)
        cmd = self.apt.writes()[0]
        self.assertIn("--no-install-recommends", cmd)
        self.assertIn("--no-remove", cmd)
        self.assertIn("python3-tornado=" + self.apt.version, cmd)
        self.assertNotIn("--allow-downgrades", cmd)

    def test_audioop_lts_is_a_required_apt_provider(self):
        self.snap = snapshot("audioop")
        self.apt.package = "python3-audioop-lts"
        self.apt.version = "0.2.1-3"
        first = self.execute("review")
        self.assertEqual(
            first["plan"]["pinned"], ["python3-audioop-lts=0.2.1-3"]
        )
        self.assertEqual(self.apt.writes(), [])
        self.assertEqual(
            self.execute("cancel", first["approval"])["stage"], "cancelled"
        )
        self.assertEqual(self.apt.writes(), [])

    def test_panel_review_all_rotations(self):
        self.apt.dependency = True
        review = self.execute("review")
        for angle in (0, 90, 180, 270):
            with tempfile.NamedTemporaryFile() as tmp:
                tmp.truncate(284 * 240 * 2)
                with appbase.FrameBuffer(device=tmp.name, rotate=angle) as fb:
                    panel = screen.Panel(appbase.AppContext(fb, mock.Mock()))
                    self.addCleanup(panel.close)
                    panel.scan = panel.refresh = 100
                    panel.status = {"id": "", "setup": self.snap, "job": review}

                    def draw(panel=panel, fb=fb):
                        panel.draw(0.1)
                        for box, _ in panel.targets:
                            self.assertGreaterEqual(box.x, 40)
                            self.assertLessEqual(box.x + box.w, fb.width - 40)
                            self.assertTrue(panel.area.contains(box.x, box.y))
                        return {op: box for box, op in panel.targets}

                    def hit(op, panel=panel, draw=draw):
                        button = draw()[op]
                        panel.tap(button.cx, button.cy)

                    hit("inventory")
                    hit("inventory")
                    self.assertNotIn("setup:apply", draw())
                    for _ in range(len(review["plan"]["packages"])):
                        hit("setup:next")
                    hit("setup:apply")
                    self.assertIsNone(panel.queued)
                    hit("setup:back")
                    self.assertIsNone(panel.queued)
                    hit("setup:apply")
                    hit("setup:commit")
                    self.assertEqual(
                        panel.queued["approval"], review["approval"]
                    )
                    self.assertEqual(panel.queued["action"], "apply")
                    self.assertEqual(self.apt.writes(), [])
                    panel.close()

    def test_pip_requires_independent_review_and_approval(self):
        self.apt.version = "(none)"
        missing = self.execute("review")
        plan = {
            "source": "pip",
            "snapshot": packages.fingerprint(self.snap),
            "appId": install.PACKAGE,
        }
        self.deploy.staging = mock.MagicMock()
        with mock.patch.object(packages, "wheels", return_value=plan) as wheels:
            preview = self.execute("wheels", missing["approval"])
            self.assertEqual(len(wheels.call_args.args), 2)
            self.assertNotEqual(preview["approval"], missing["approval"])
            self.report.side_effect = [
                self.snap,
                {"problem": "", "missing": []},
            ]
            result = self.execute("apply", preview["approval"])
            self.assertEqual(
                wheels.call_args.args[2], packages.fingerprint(plan)
            )
            self.assertEqual(result["stage"], "ready")

    def test_failed_write_and_retry_do_not_replay(self):
        approved = self.execute("review")["approval"]
        with mock.patch.object(
            packages, "install_apt", side_effect=packages.Blocked("command")
        ) as apply:
            self.assertEqual(
                self.execute("apply", approved)["stage"], "blocked"
            )
            self.assertEqual(self.execute("recheck")["stage"], "waiting")
            self.assertEqual(
                self.execute("apply", approved)["reason"], "changed"
            )
            apply.assert_called_once()

    def test_no_install_if_ready(self):
        self.snap = {"problem": "", "missing": []}
        self.assertEqual(self.execute("review")["stage"], "ready")
        self.assertFalse(self.apt.calls)

    def test_drift_abi_direct_and_transitive(self):
        for kind in ("abi", "version", "transitive"):
            self.apt.dependency = False
            self.snap = snapshot()
            first = self.execute("review")
            if kind == "abi":
                self.snap["abi"] = "other"
            if kind == "version":
                self.apt.version = "6.5.2"
            if kind == "transitive":
                self.apt.dependency = True
            self.assertEqual(
                self.execute("apply", first["approval"])["reason"], "changed"
            )
        self.assertFalse(self.apt.writes())

    def test_unverified_changes_or_damage_are_not_missing(self):
        for extra in (
            "Remv other [1.0]\n",
            "Inst old [1.0] (2.0 repository [armhf])\n",
        ):
            self.apt.extra = extra
            self.assertEqual(self.execute("review")["reason"], "changes")
        self.apt.extra = "Inst python3-av (14.0 repository [armhf])\n"
        self.assertEqual(self.execute("review")["reason"], "shadow")
        self.apt.broken = True
        self.assertEqual(self.execute("review")["reason"], "audit")
        self.assertFalse(self.apt.writes())

    def test_refresh_must_be_separate(self):
        with mock.patch.object(Path, "glob", return_value=[]):
            previous = self.execute("review")
        self.assertEqual(previous["reason"], "index")
        self.assertEqual(self.apt.writes(), [])
        result = self.execute("refresh", previous["approval"])
        self.assertEqual(result["stage"], "review")
        self.assertEqual(len(self.apt.writes()), 1)
        self.assertEqual(self.apt.writes()[0][-1], "update")

    def test_incompatible_crypto_and_unavailable_index(self):
        self.snap = snapshot("cryptography")
        self.apt.package = "python3-cryptography"
        self.apt.version = "43.0.0-3+deb13u1"
        self.assertEqual(self.execute("review")["reason"], "incompatible")
        self.apt.version = "(none)"
        self.assertEqual(self.execute("review")["reason"], "noCandidate")
        self.assertFalse(self.apt.writes())

    def test_interrupted_task_cannot_resume_on_its_own(self):
        job = setup.Job(self.deploy)
        job._save("installing")
        journal = setup.common.read(self.location, install.PACKAGE)
        self.assertNotIn("approval", journal)
        with (
            mock.patch.object(setup.common, "active", return_value=False),
            mock.patch.object(setup.common, "read", return_value=journal),
            mock.patch.object(os, "geteuid", return_value=0),
        ):
            status = setup.panel_state(self.snap, {"op": "status"})
            self.assertEqual(status["reason"], "interrupted")
        self.assertEqual(self.execute("apply")["reason"], "changed")
        self.assertFalse(self.apt.writes())

    def test_jobs_accept_only_fixed_actions(self):
        with (
            mock.patch.object(os, "geteuid", return_value=0),
            mock.patch.object(subprocess, "run") as call,
        ):
            for action, nonce in [("other", "-"), ("apply", "arbitrary")]:
                with self.assertRaises(packages.Blocked):
                    setup.launch(action, nonce)
            call.assert_not_called()
            setup.launch("review", "-")
            argv = call.call_args.args[0]
            self.assertEqual(argv[0], "/usr/bin/systemd-run")
            self.assertIn("--collect", argv)
            self.assertEqual(argv[-3:], ["setup", "review", "-"])


class CompatibilityTest(unittest.TestCase):
    def test_compatible_firmware_and_new_wheels(self):
        report = snapshot("av")
        report["installed"]["aiortc"]["version"] = "1.15.0"
        report["installed"]["OpenSSL"] = {"version": "26.3.0"}
        report["installed"]["cryptography"] = {"version": "49.0.0"}
        old = packages._wheel_versions(report)
        self.assertEqual(old["av"], "17.1.0")
        self.assertEqual(old["cryptography"], "49.0.0")
        self.assertTrue(
            packages._compatible(
                report, [{"name": "python3-av:armhf", "version": "17.1.0-1"}]
            )
        )
        self.assertFalse(
            packages._compatible(report, [{"name": "av", "version": "18.1.1"}])
        )
        modern = snapshot("av")
        self.assertEqual(packages._wheel_versions(modern)["av"], "19.1.0")
        modern["installed"]["OpenSSL"] = {"version": "26.5.1"}
        for v in ("14.0.0", "18.1.1", "19.1.0"):
            self.assertTrue(
                packages._compatible(modern, [{"name": "av", "version": v}])
            )
        for dependency, version in (
            ("av", "20.0.0"),
            ("pyopenssl", "26.3.0"),
            ("cffi", "1.17.1"),
            ("aioice", "0.10.2"),
            ("pyee", "12.0.0"),
            ("pylibsrtp", "0.9.0"),
            ("google-crc32c", "1.0.0"),
            ("cryptography", "52.0.0"),
        ):
            with self.subTest(dependency=dependency):
                self.assertFalse(
                    packages._compatible(
                        modern, [{"name": dependency, "version": version}]
                    )
                )

    def test_existing_ice_does_not_get_replaced(self):
        snap = snapshot("aiortc")
        snap["installed"]["aioice"] = {"version": "0.10.2"}
        snap["installed"]["av"] = {"version": "17.1.0"}
        self.assertEqual(packages._wheel_versions(snap)["aiortc"], "1.15.0")
        snap["installed"]["aioice"]["version"] = "0.15.1"
        self.assertEqual(packages._wheel_versions(snap)["aiortc"], "1.18.0")
        snap["python"] = "3.15.0"
        self.assertFalse(
            packages._compatible(snap, [{"name": "cffi", "version": "2.0.0"}])
        )


class WheelsTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.snap = snapshot()
        self.enterContext(
            mock.patch.object(
                packages,
                "apt_plan",
                side_effect=packages.Blocked("noCandidate"),
            )
        )

    def test_externally_managed_rejects_even_preview(self):
        (self.root / "EXTERNALLY-MANAGED").touch()
        with (
            mock.patch.object(
                packages.sysconfig, "get_path", return_value=str(self.root)
            ),
            mock.patch.object(packages, "run") as call,
            self.assertRaisesRegex(packages.Blocked, "protected"),
        ):
            packages.wheels(self.snap, self.root)
        call.assert_not_called()

    def test_wheel_filter_and_locked_install(self):
        name = "tornado-6.6.2-cp311-abi3-linux_armv7l.whl"
        archive = io.BytesIO()
        with zipfile.ZipFile(archive, "w") as wheel:
            wheel.writestr("tornado/__init__.py", b"")
            wheel.writestr("tornado/web.py", b"# synthetic")
        raw = archive.getvalue()
        digest = hashlib.sha256(raw).hexdigest()
        item = {
            "metadata": {"name": "tornado", "version": "6.6.2"},
            "download_info": {
                "url": "https://files.pythonhosted.org/packages/" + name,
                "archive_info": {"hashes": {"sha256": digest}},
            },
        }
        writes = []

        def invoke(*args, **kwargs):
            self.assertNotIn("--break-system-packages", args)
            if "--dry-run" in args:
                self.assertIn("--only-binary=:all:", args)
                return json.dumps({"install": [item]})
            if "download" in args:
                self.assertIn("--require-hashes", args)
                (kwargs["temporary"] / name).write_bytes(raw)
            if kwargs.get("write"):
                writes.append(args)
            return ""

        self.enterContext(mock.patch.object(packages, "_pip_allowed"))
        self.enterContext(mock.patch.object(packages, "_space"))
        self.enterContext(mock.patch.object(packages, "run", invoke))
        self.enterContext(
            mock.patch.object(
                packages.importlib.metadata,
                "version",
                side_effect=packages.importlib.metadata.PackageNotFoundError,
            )
        )
        preview = packages.wheels(self.snap, self.root)
        self.assertEqual(preview["expanded"], 11)
        self.assertFalse(writes)
        with self.assertRaisesRegex(packages.Blocked, "changed"):
            packages.wheels(self.snap, self.root, "bad")
        packages.wheels(self.snap, self.root, packages.fingerprint(preview))
        self.assertEqual(len(writes), 1)
        for flag in (
            "--require-hashes",
            "--no-index",
            "--no-deps",
            "--only-binary=:all:",
        ):
            self.assertIn(flag, writes[0])
        item["download_info"]["archive_info"]["hashes"]["sha256"] = "0" * 64
        with self.assertRaisesRegex(packages.Blocked, "wheel"):
            packages.wheels(self.snap, self.root)
        item["download_info"]["url"] = "https://example.invalid/" + name
        with self.assertRaisesRegex(packages.Blocked, "wheel"):
            packages.wheels(self.snap, self.root)
        self.assertEqual(list(self.root.iterdir()), [])

    def test_no_fallback_when_apt_works(self):
        with (
            mock.patch.object(packages, "apt_plan", return_value={}),
            self.assertRaisesRegex(packages.Blocked, "aptAvailable"),
        ):
            packages.wheels(self.snap, self.root)


class BootstrapTest(unittest.IsolatedAsyncioTestCase):
    async def test_slow_minimum_probe_is_not_a_broken_installation(self):
        with mock.patch.object(
            bootstrap.subprocess,
            "run",
            side_effect=subprocess.TimeoutExpired("probe", 15),
        ) as run:
            report = bootstrap.check(minimum=True)
        self.assertEqual(report["problem"], "timeout")
        self.assertEqual(report["missing"], [])
        self.assertEqual(report["failed"], [])
        self.assertLessEqual(run.call_args.kwargs["timeout"], 20)

    async def test_meter_requires_lts_metadata_and_working_native_max(self):
        import audioop

        installed = bootstrap.dependencies.inventory(bootstrap.PROVIDERS)
        with self.assertRaises(ImportError):
            bootstrap._check_meter(audioop, {})
        with mock.patch.object(audioop, "max", return_value=0):
            report = bootstrap.inspect_runtime()
            self.assertIn("audioop", report["failed"])
            self.assertEqual(report["problem"], "broken")
        installed["audioop"]["problem"] = "shadow"
        with mock.patch.object(
            bootstrap.dependencies, "inventory", return_value=installed
        ):
            self.assertEqual(bootstrap.inspect_runtime()["problem"], "shadow")

    async def test_bootstrap_recheck(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        path = str(Path(temp.name) / "test.sock")
        with (
            mock.patch.object(firmware, "PANEL", path),
            mock.patch.object(bootstrap, "check", return_value={"problem": ""}),
            mock.patch.object(
                bootstrap.struct, "unpack", return_value=(1, 0, 0)
            ),
        ):
            task = asyncio.create_task(bootstrap.wait_for_packages(snapshot()))
            try:
                for _ in range(100):
                    if Path(path).exists():
                        break
                    await asyncio.sleep(0.01)
                response = await asyncio.to_thread(
                    firmware.dispatch, path, {"op": "status"}
                )
                self.assertEqual(response["setup"]["missing"], ["tornado"])
                self.assertTrue(response["serviceInstance"])
                refused = await asyncio.to_thread(
                    firmware.dispatch, path, {"op": "quit", "confirm": True}
                )
                self.assertFalse(refused["accepted"])
                self.assertFalse(task.done())
                await asyncio.to_thread(
                    firmware.dispatch, path, {"op": "recheck"}
                )
                self.assertTrue(await asyncio.wait_for(task, 2))
            finally:
                task.cancel()
                await asyncio.gather(task, return_exceptions=True)
        self.assertFalse(Path(path).exists())

    async def test_standard_library_only_entry(self):
        code = (
            "import sys;sys.path.insert(0,'../_sdk');"
            "import main,voice.screen,voice.bootstrap;"
            "print(voice.bootstrap.inspect_runtime()['missing'])"
        )
        result = await asyncio.to_thread(
            subprocess.run,
            [sys.executable, "-E", "-S", "-B", "-c", code],
            cwd=APP,
            capture_output=True,
            text=True,
            check=True,
        )
        for module in bootstrap.REQUIRED:
            self.assertIn(module, result.stdout)

    async def test_complete_service_probe_offline(self):
        actual = await asyncio.to_thread(bootstrap.check)
        self.assertEqual(actual["problem"], "")
        self.assertEqual(actual["missing"], [])

    async def test_ready_launch_and_broken_extension(self):
        with (
            mock.patch.object(bootstrap, "check", return_value={"problem": ""}),
            mock.patch.object(bootstrap.os, "execv") as run,
            mock.patch.object(bootstrap.os, "umask"),
            mock.patch.object(bootstrap.sys, "argv", ["bootstrap"]),
        ):
            bootstrap.main()
            self.assertEqual(run.call_args.args[-1][-1], "voice.server")
        modules = snapshot()["installed"]
        with (
            mock.patch.object(
                bootstrap.dependencies, "inventory", return_value=modules
            ),
            mock.patch.object(
                bootstrap.importlib,
                "import_module",
                side_effect=ImportError("bad ABI"),
            ),
        ):
            report = bootstrap.inspect_runtime()
            self.assertEqual(report["problem"], "broken")
            self.assertFalse(report["missing"])
