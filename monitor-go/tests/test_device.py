"""Isolated SDK, deployment, shortcut and dependency checks."""

import importlib
import os
import subprocess
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest import mock

import appbase
import preview
from monitor import info, install, probe, setup, ssh_identity, store

from _tools import build_monitor


class DeviceTest(unittest.TestCase):
    def test_private_ssh_identity_is_limited_to_the_main_service(self):
        directive = "BindReadOnlyPaths=-/run/monitor-go/ssh-identity:/etc/passwd"
        self.assertIn(directive, install.SERVICE)
        self.assertIn("DynamicUser=yes", install.SERVICE)
        self.assertNotIn(directive, install.ASSISTANT)
        self.assertNotIn(directive, install.HARDEN)
        self.assertIn("monitor/ssh_identity.py", build_monitor.FILES)
        with tempfile.TemporaryDirectory() as tmp:
            dest = Path(tmp) / "ssh-identity"
            with mock.patch.object(ssh_identity.pwd, "getpwuid"):
                self.assertFalse(ssh_identity.prepare(tmp))
            self.assertFalse(dest.exists())
            with mock.patch.object(
                ssh_identity.pwd, "getpwuid", side_effect=KeyError
            ):
                if os.getuid() == 0 or os.getgid() == 0:
                    self.assertFalse(ssh_identity.prepare(tmp))
                    return
                Path(tmp).chmod(0o750)
                self.assertFalse(ssh_identity.prepare(tmp))
                Path(tmp).chmod(0o700)
                self.assertTrue(ssh_identity.prepare(tmp))
                self.assertEqual(
                    dest.read_text().split(":")[2:4],
                    [str(os.getuid()), str(os.getgid())],
                )
                self.assertEqual(dest.stat().st_mode & 0o777, 0o600)
                self.assertTrue(dest.read_text().endswith("/nologin\n"))
                dest.unlink()
                dest.symlink_to("foreign")
                with self.assertRaises(FileExistsError):
                    ssh_identity.prepare(tmp)
                self.assertTrue(dest.is_symlink())
                self.assertFalse((Path(tmp) / "foreign").exists())

    def test_uninstall_text_has_complete_glyphs(self):
        with preview.simulator() as ui:
            self.assertFalse(
                set("卸载应用退出后在原厂移除应用处理中") - ui.glyphs.keys()
            )

    def test_verify_survives_short_firmware_timeout(self):
        for service in (install.NAME, install.AUTHORITY):
            unit = install._runtime_files()[install.UNITS / service]
            self.assertIn(b"ExecCondition=+", unit)
            self.assertIn(b"TimeoutStartSec=45\n", unit)

    def test_missing_identity_is_not_an_ssh_package_failure(self):
        failure = subprocess.CalledProcessError(
            255, ["ssh"], output="No user exists for uid " + str(os.getuid())
        )
        with (
            mock.patch.object(probe.subprocess, "check_output", side_effect=failure),
            mock.patch.object(probe.pwd, "getpwuid", side_effect=KeyError),
        ):
            info = probe._tool(Path("/usr/bin/ssh"), "-V")
            self.assertEqual(info, {"problem": "unresolvedIdentity"})
            self.assertEqual(probe._tool(Path("adb"), "version"), {"problem": "broken"})
        with mock.patch.object(probe, "_tool", return_value=info), mock.patch.object(
            probe, "TOOLS", {"ssh": ("openssh-client", "-V")}
        ), mock.patch.object(probe.dependencies, "inventory", return_value={}):
            snap = probe._snapshot()
        self.assertEqual(snap["problem"], "missing")
        self.assertNotIn("ssh", snap["missing"])
        job = setup.Job(mock.Mock(root=Path("/")))
        self.assertFalse(job._finish(snap, False))

    def test_dynamic_service_identity_without_name_service(self):
        runtime = mock.Mock(st_uid=61234, st_mode=0o40700)
        with (
            mock.patch.object(Path, "lstat", return_value=runtime),
            mock.patch.object(
                Path, "resolve", return_value=Path(info.PANEL).parent
            ),
            mock.patch.object(
                Path, "stat", return_value=mock.Mock(st_uid=61234)
            ) as process,
            mock.patch.object(
                install.subprocess, "check_output", return_value=b"52\n"
            ) as main,
        ):
            self.assertEqual(info._identity(), (52, 61234))
            main.return_value = b"0"
            with self.assertRaises(PermissionError):
                info._identity()
            main.return_value = b"52"
            process.return_value.st_uid = 61235
            with self.assertRaises(PermissionError):
                info._identity()
            process.return_value.st_uid = 61234
            for uid, mode in (
                (0, 0o40700),
                (61234, 0o40755),
                (61234, 0o120700),
            ):
                runtime.st_uid, runtime.st_mode = uid, mode
                with self.assertRaises(PermissionError):
                    info._identity()

    def test_mandatory_web_resources(self):
        for leaf in ("report.html", "report.js", "index.html", "uplot.css"):
            reduced = tuple(
                p for p in build_monitor.FILES if p != "assets/web/" + leaf
            )
            with (
                self.subTest(leaf=leaf),
                mock.patch.object(build_monitor, "FILES", reduced),
            ):
                with self.assertRaisesRegex(ValueError, "Monitor"):
                    build_monitor.build()

    def test_launcher(self):
        with mock.patch.object(appbase, "FrameBuffer") as fb:
            entry = importlib.import_module("main")
            fb.assert_not_called()
        self.assertEqual(entry.main.__app_info__.app_id, install.PACKAGE)
        self.assertEqual(entry.main.__app_info__.name, "Monitor")

    def test_web_port_rotations(self):
        from preview import simulator

        for angle in (0, 90, 180, 270):
            with self.subTest(angle=angle), simulator(angle) as ui:
                ui.status = {
                    "devices": [{"id": "local"}],
                    "webAccess": {
                        "preferredPort": 19374,
                        "defaultPort": 19374,
                        "revision": 1,
                        "ready": True,
                    },
                }
                ui.goto("web")
                for key in ("open", "9", "0", "1", "2", "存"):
                    ui.draw(0)
                    target = next(
                        b for b, act in ui.buttons if act == "port:" + key
                    )
                    ui.tap(target.cx, target.cy)
                self.assertEqual(
                    ui.queued,
                    {
                        "op": "webport",
                        "port": 9012,
                        "portRevision": 1,
                    },
                )
                ui.queued = None


class DeployTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.raw = build_monitor.build()[1]

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.addCleanup(os.umask, os.umask(0o022))
        for name in (
            "home",
            "var/lib",
            "etc/systemd/system/multi-user.target.wants",
            "kvmapp/server/web",
            "kvmcomm/apps",
        ):
            (self.root / name).mkdir(parents=True)
        self.web = self.root / "kvmapp/server/web"
        self.index = self.web / "index.html"
        self.index.write_bytes(b"stock")
        import io

        with zipfile.ZipFile(io.BytesIO(self.raw)) as z:
            z.extractall(self.root / "kvmcomm/apps")
        self.deploy = install.Deployment(self.root, mock.Mock())

    def test_upgrade_migrates_only_excluded_ports(self):
        from shared import ownership, storage, webport

        d = self.deploy
        d.install()
        record = ownership.record(d.receipt, install.PACKAGE)
        helper = install.PRIVATE / "shared/port_policy.py"
        record["files"].pop("/" + str(helper))
        (d.root / helper).unlink()
        storage.write(d.receipt, record)
        storage.write(
            d.layout.admin / webport.FILE,
            {
                "appId": install.PACKAGE,
                "preferredPort": 8080,
                "revision": 4,
            },
        )
        d.install()
        expected = {
            "preferredPort": webport.DEFAULTS[d.layout.name],
            "revision": 5,
            "previousPort": 8080,
        }
        self.assertEqual(webport.preference(d.layout), expected)
        d.install()
        self.assertEqual(webport.preference(d.layout), expected)
        d.remove()
        d.install()
        self.assertEqual(webport.preference(d.layout), expected)
        d.remove(purge=True)

    def test_port_upgrade_retention_and_purge(self):
        from shared import ownership, storage, webport

        d = self.deploy
        d.install()
        old = ownership.record(d.receipt, install.PACKAGE)
        extra = {install.UNITS / k for k in webport.units(d.layout.name)}
        extra.add(install.PRIVATE / "shared/webport.py")
        extra.add(install.PRIVATE / "shared/port_policy.py")
        for path in extra:
            old["files"].pop("/" + str(path))
            (d.root / path).unlink()
        storage.write(d.receipt, old)
        d.install()
        d.verify()
        self.assertTrue(all((d.root / p).is_file() for p in extra))
        result = webport.request(
            d.layout,
            d.receipt,
            d._journal(),
            {"op": "save", "port": 9543, "revision": 0},
            0,
        )
        self.assertEqual(result["preferredPort"], 9543)
        d.remove()
        d.install()
        self.assertEqual(webport.preference(d.layout), result)
        d.remove(purge=True)
        self.assertFalse((d.layout.admin / webport.FILE).exists())
        self.assertTrue(all(not (d.root / p).exists() for p in extra))

    def test_calendar_survives_keep_and_is_purged_by_choice(self):
        import asyncio
        import datetime as dt

        from shared import quota, schedule

        d = self.deploy
        d.install()
        at = dt.datetime(2100, 1, 1, 12)
        cal = schedule.Schedule(budget=quota.Budget(d.layout.data))
        asyncio.run(
            cal.edit(
                dict(
                    scheduleRevision=cal.revision,
                    repeat="weekly",
                    start=at.strftime(schedule.FORMAT),
                    end=(at + dt.timedelta(hours=1)).strftime(schedule.FORMAT),
                )
            )
        )
        before = schedule.read_file(d.layout.data)
        d.remove()
        self.assertEqual(schedule.read_file(d.layout.data), before)
        d.install()
        self.assertEqual(schedule.read_file(d.layout.data), before)
        d.remove(purge=True)
        self.assertFalse((d.layout.data / schedule.FILE).exists())

    def test_add_calendar_helper_on_upgrade(self):
        import json

        from shared import storage

        d = self.deploy
        d.install()
        file = install.PRIVATE / "shared/schedule.py"
        old = json.loads(d.receipt.read_bytes())
        old["files"].pop("/" + str(file))
        storage.write(d.receipt, old)
        (self.root / file).unlink()
        d.install()
        self.assertTrue((self.root / file).is_file())
        d.verify()
        d.remove()

    def test_round_trip(self):
        d = self.deploy
        d.install()
        d.verify()
        script = d.shortcut.folder / "redirect.js"
        self.assertIn(b"19374", script.read_bytes())
        old = script.stat().st_ino
        d.install()
        self.assertEqual(old, script.stat().st_ino)
        script.unlink()
        d.check()
        self.assertTrue(d.shortcut.available(d.receipt, install.PACKAGE))
        key = (self.root / install.KEY).read_bytes()
        b = store.Board(d.layout.data, d.output.data, key=key)
        b.update(
            {
                "op": "settings",
                "revision": 0,
                "backgroundEnabled": True,
                "autoStartEnabled": True,
            }
        )
        b.archive.start()
        b.archive.stop()
        b.budget.flush()
        record = next(d.output.data.glob("*.idx"))
        d.remove()
        self.assertTrue(record.exists())
        self.assertTrue(b.path.exists())
        self.assertFalse(script.exists())
        self.assertEqual((self.root / install.KEY).read_bytes(), key)
        d.install()
        d.start(boot=True)
        d.system.assert_called_with("--no-block", "start", install.NAME)
        d.remove(purge=True)
        self.assertFalse(b.path.exists())
        self.assertFalse((self.root / install.KEY).exists())
        self.assertTrue(record.exists())
        self.assertEqual(self.index.read_bytes(), b"stock")

    def test_independent_start_preferences(self):
        d = self.deploy
        d.install()
        board = store.Board(d.layout.data, d.output.data)
        for auto in (False, True):
            for background in (False, True):
                board.update(
                    dict(
                        op="settings",
                        revision=board.config["revision"],
                        autoStartEnabled=auto,
                        backgroundEnabled=background,
                    )
                )
                d.system.reset_mock()
                d.start(boot=True)
                self.assertEqual(d.system.called, auto)
                d.start(boot=False)
                d.system.assert_called_with("--no-block", "start", install.NAME)

    def test_missing_or_unknown(self):
        d = self.deploy
        d.install()
        d.system.reset_mock()
        d.start(boot=True)
        d.system.assert_not_called()
        file = d.output.data / "unknown"
        file.write_bytes(b"other")
        with self.assertRaises((ValueError, OSError)):
            d.remove()
        self.assertTrue(file.exists())
        d.verify()

    def test_shortcut_collision(self):
        d = self.deploy
        d.shortcut.folder.mkdir()
        d.install()
        self.assertFalse(d.shortcut.available(d.receipt, install.PACKAGE))
        d.remove()
        self.assertTrue(d.shortcut.folder.exists())

    def test_boot_and_upgrade_rollback(self):
        d = self.deploy
        d.install()
        before = d.receipt.read_bytes()
        d.files[install.UNITS / install.NAME] += b"\n"
        d.system.side_effect = lambda *args: (
            (_ for _ in ()).throw(OSError()) if args[0] == "is-active" else None
        )
        with self.assertRaises(OSError):
            d.install()
        self.assertEqual(before, d.receipt.read_bytes())
        install.Deployment(self.root, mock.Mock()).verify()

    def test_direct_removal(self):
        d = self.deploy
        d.install()
        d.app.rename(d.app.with_name("removed"))
        with mock.patch("shared.cleanup.time.sleep"):
            d.check()
        self.assertFalse(d.shortcut.folder.exists())
        self.assertFalse(d.receipt.exists())
        self.assertFalse(d.link.exists())
