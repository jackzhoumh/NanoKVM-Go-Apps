"""Isolated SDK, deployment, shortcut and dependency checks."""

import importlib
import os
import secrets
import shutil
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest import mock

import appbase
from dice import info, install, probe, rules, screen, setup, store
from shared import apt, cleanup, quota, storage

from _tools import build_dice


class DeviceTest(unittest.TestCase):
    def test_only_check_owner_queues_ordered_reload(self):
        with (
            mock.patch.object(install.subprocess, "check_output") as query,
            mock.patch.object(install.subprocess, "run") as queued,
        ):
            query.return_value = str(os.getpid()).encode()
            self.assertTrue(install._running_check())
            self.assertIn(install.CHECK, query.call_args.args[0])
            query.return_value = b"0"
            self.assertFalse(install._running_check())
            install._queue_reload()
            args = queued.call_args.args[0]
            self.assertIn("--unit=" + install.RELOAD, args)
            self.assertIn("--property=After=" + install.CHECK, args)
            self.assertIn("--no-block", args)
            self.assertIn("--collect", args)
            self.assertEqual(args[-2:], ["/usr/bin/systemctl", "daemon-reload"])

    def test_helper_pins_dynamic_process_without_nss(self):
        folder = mock.Mock(st_uid=61234, st_mode=0o40700)
        with (
            mock.patch.object(Path, "lstat", return_value=folder),
            mock.patch.object(
                Path, "resolve", return_value=Path(info.PANEL).parent
            ) as resolved,
            mock.patch.object(
                Path, "stat", return_value=mock.Mock(st_uid=61234)
            ) as process,
            mock.patch.object(
                install.subprocess, "check_output", return_value=b"52\n"
            ) as main,
        ):
            self.assertEqual(info._identity(), (52, 61234))
            self.assertIn(install.NAME, main.call_args.args[0])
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
                folder.st_uid, folder.st_mode = uid, mode
                with self.assertRaises(PermissionError):
                    info._identity()
            folder.st_mode = 0o40700
            resolved.return_value = Path("/run")
            with self.assertRaises(PermissionError):
                info._identity()

    def test_launcher(self):
        with mock.patch.object(appbase, "FrameBuffer") as fb:
            entry = importlib.import_module("main")
            fb.assert_not_called()
        self.assertEqual(entry.main.__app_info__.app_id, install.PACKAGE)
        self.assertEqual(entry.main.__app_info__.name, "Dice")

    def test_rotations(self):
        for angle in (0, 90, 180, 270):
            with self.subTest(angle=angle), tempfile.NamedTemporaryFile() as f:
                f.truncate(284 * 240 * 2)
                with mock.patch.object(
                    appbase,
                    "_probe_screeninfo",
                    return_value=(284, 240, 16, 568),
                ):
                    display = appbase.FrameBuffer(f.name, angle)
                ui = screen.Panel(appbase.AppContext(display, None, {}))
                ui.status = {
                    "config": {"rule": rules.DEFAULT, "presets": []},
                    "revision": "0",
                    "generation": "A",
                    "latest": None,
                    "storage": {},
                    "job": {},
                }

                def click(action, ui=ui):
                    box = next(box for box, op in ui.buttons if action == op)
                    ui.tap(box.cx, box.cy)
                    ui.draw(0.1)

                try:
                    with mock.patch.object(ui, "_poll"):
                        ui.draw(0.1)
                        ui.tap(0, 160)
                        self.assertIsNone(ui.queued)
                        click("edit")
                        click("pluscount")
                        self.assertEqual(ui.edit["groups"][0]["count"], 3)
                        click("save")
                        self.assertEqual(ui.queued["op"], "config")
                        ui.busy = False
                        ui.queued = None
                        ui.status.update(
                            backgroundEnabled=False,
                            backgroundRevision="0",
                            webClients=1,
                        )
                        ui.goto("settings")
                        ui.draw(0.1)
                        click("set:runtime")
                        click("ask:backgroundEnabled")
                        self.assertIsNone(ui.queued)
                        click("confirm")
                        self.assertTrue(ui.queued["enabled"])
                        self.assertEqual(ui.queued["backgroundRevision"], "0")
                        self.assertNotIn("config", ui.queued)
                        ui.queued = None
                        ui.busy = False
                        ui.status["webAccess"] = {
                            "preferredPort": 19377,
                            "defaultPort": 19377,
                            "ready": True,
                            "revision": 1,
                        }
                        ui.goto("web")
                        ui.draw(0)
                        for key in ("open", "9", "0", "1", "2", "存"):
                            click("port:" + key)
                        self.assertEqual(
                            ui.queued,
                            {
                                "op": "webport",
                                "port": 9012,
                                "portRevision": 1,
                            },
                        )
                        ui.queued = None
                        ui.busy = False
                        for view in (
                            "home",
                            "settings",
                            "runtime",
                            "web",
                            "storage",
                            "setup",
                            "features",
                            "maintenance",
                            "presets",
                            "analysis",
                            "history",
                            "uninstall",
                        ):
                            ui.goto(view)
                            ui.draw(0.1)
                            for box, _ in ui.buttons:
                                self.assertGreaterEqual(box.x, ui.area.x + 40)
                                self.assertLessEqual(
                                    box.x + box.w, ui.area.x + ui.area.w - 40
                                )
                                self.assertGreaterEqual(box.y, ui.area.y)
                                self.assertLessEqual(
                                    box.y + box.h, ui.area.y + ui.area.h
                                )
                        click("purge")
                        click("confirm")
                        self.assertIsNone(ui.queued)
                        click("confirm")
                        self.assertTrue(ui.queued["purge"])
                        display.flush()
                finally:
                    ui.close()
                    display.close()

    def test_probe_and_policy(self):
        with mock.patch.object(
            probe.dependencies, "inventory", return_value={}
        ):
            report = probe._snapshot()
        self.assertEqual(report["problem"], "missing")
        with tempfile.TemporaryDirectory() as temp:
            deploy = mock.Mock(root=Path(temp))
            job = setup.Job(deploy)
            with mock.patch.object(apt, "plan", return_value={}) as plan:
                job._resolve(report, False)
                self.assertEqual(
                    set(plan.call_args.args[1]), set(probe.PROVIDERS)
                )
                self.assertIn("--no-upgrade", plan.call_args.args[3])
            with self.assertRaises(apt.Blocked):
                job._resolve(dict(report, missing=["unknown"]), True)


class DeployTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.raw = build_dice.build()[1]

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

    def test_round_trip(self):
        d = self.deploy
        d.install()
        d.verify()
        script = d.shortcut.folder / "redirect.js"
        self.assertIn(b"19377", script.read_bytes())
        old = script.stat().st_ino
        d.install()
        self.assertEqual(old, script.stat().st_ino)
        script.unlink()
        d.check()
        self.assertTrue(d.shortcut.available(d.receipt, install.PACKAGE))
        b = store.Board(d.layout.data, d.output.data)
        b.command(
            {
                "op": "config",
                "revision": "0",
                "requestId": secrets.token_hex(16),
                "config": {"rule": rules.parse("2d20kh1"), "presets": []},
            }
        )
        item = b.command(
            {
                "op": "roll",
                "revision": b.revision,
                "generation": b.generation,
                "requestId": secrets.token_hex(16),
            }
        )
        b.budget.flush()
        d.remove()
        self.assertTrue(b.settings.exists())
        self.assertTrue(b.file.exists())
        self.assertFalse(script.exists())
        self.assertFalse((d.layout.data / "logs").exists())
        d.install()
        self.assertEqual(store.Board(d.layout.data, d.output.data).latest, item)
        d.remove(purge=True)
        self.assertFalse(b.settings.exists())
        self.assertTrue(b.file.exists())
        self.assertEqual(self.index.read_bytes(), b"stock")

    def test_direct_removal_conflict(self):
        d = self.deploy
        d.install()
        shutil.rmtree(d.app)
        foreign = d.shortcut.folder / "other"
        foreign.touch()
        with mock.patch("shared.cleanup.time.sleep"):
            with self.assertRaises(cleanup.Conflict):
                d.check()
            self.assertTrue(foreign.exists())
            foreign.unlink()
            d.check()
        self.assertFalse(d.layout.base.exists())
        self.assertFalse(d.shortcut.folder.exists())

    def test_check_reload_failure_retains_recovery_tools(self):
        d = self.deploy
        d.install()
        shutil.rmtree(d.app)
        d = install.Deployment(self.root, mock.Mock(), check_job=True)
        with (
            mock.patch("shared.cleanup.time.sleep"),
            mock.patch.object(install, "_queue_reload") as schedule,
        ):
            schedule.side_effect = OSError()
            with self.assertRaises(OSError):
                d.check()
            self.assertTrue(d._journal().path.is_file())
            self.assertTrue((self.root / install.REMOVE).is_file())
            self.assertTrue(
                (self.root / install.UNITS / install.CHECK).is_file()
            )
            schedule.side_effect = None
            d.system.reset_mock()
            d.check()
            self.assertEqual(schedule.call_count, 2)
            self.assertNotIn(
                mock.call("daemon-reload"), d.system.call_args_list
            )
        self.assertFalse(d._journal().path.exists())
        self.assertFalse((self.root / install.REMOVE).exists())
        self.assertFalse(d.layout.base.exists())

    def test_interrupted_removal_resumes_without_claiming_unknown_file(self):
        d = self.deploy
        d.install()
        board = store.Board(d.layout.data, d.output.data)
        board.command(
            {
                "op": "roll",
                "requestId": secrets.token_hex(16),
                "generation": board.generation,
                "revision": board.revision,
            }
        )
        original = board.file.read_bytes()
        with (
            mock.patch.object(
                install.deployment.Journal, "_finish", side_effect=OSError()
            ),
            self.assertRaises(OSError),
        ):
            d.remove()
        journal = d._journal()
        self.assertTrue(journal.load())
        self.assertTrue(journal.data["committed"])
        self.assertTrue((self.root / install.REMOVE).is_file())
        foreign = d.shortcut.folder / "other"
        foreign.touch()
        with self.assertRaises(ValueError):
            d.remove()
        self.assertTrue(foreign.exists())
        self.assertTrue(journal.path.exists())
        foreign.unlink()
        d.remove()
        d.remove()
        self.assertEqual(board.file.read_bytes(), original)
        self.assertEqual(self.index.read_bytes(), b"stock")
        self.assertFalse(journal.path.exists())
        self.assertFalse(d.shortcut.folder.exists())
        for path in (*d.files, *install.LINKS, install.WANTS):
            self.assertFalse(os.path.lexists(d.root / path))
        d.install()
        d.verify()
        self.assertEqual(
            store.Board(d.layout.data, d.output.data).latest, board.latest
        )

    def test_foreign_shortcut(self):
        d = self.deploy
        d.shortcut.folder.mkdir()
        (d.shortcut.folder / "index.html").write_bytes(b"foreign")
        d.install()
        self.assertFalse(d.shortcut.available(d.receipt, install.PACKAGE))
        d.remove()
        self.assertEqual(
            (d.shortcut.folder / "index.html").read_bytes(), b"foreign"
        )

    def test_failed_activation(self):
        d = self.deploy

        def fail(*args):
            if args == ("start", install.WATCH):
                raise OSError()

        d.system = fail
        with self.assertRaises(OSError):
            d.install()
        self.assertFalse(d.shortcut.folder.exists())
        self.assertFalse(d.layout.base.exists())
        self.assertFalse(d.receipt.exists())

    def test_boot_and_manual_start(self):
        d = self.deploy
        d.install()
        d.install()
        d.check()
        d.start(boot=True)
        self.assertEqual(os.readlink(d.link), "../dice-go-boot.service")
        self.assertFalse(os.path.lexists(self.root / install.LEGACY))
        self.assertTrue(
            all(
                install.NAME not in call.args
                and install.AUTHORITY not in call.args
                for call in d.system.call_args_list
            )
        )
        start = mock.call("--no-block", "start", install.NAME)
        d.start(boot=False)
        self.assertEqual(d.system.call_args_list[-1], start)
        board = store.Board(d.layout.data, d.output.data)
        for background, auto in (
            (True, False),
            (True, True),
            (False, True),
            (False, False),
        ):
            for field, enabled in (
                ("backgroundEnabled", background),
                ("autoStartEnabled", auto),
            ):
                board.command(
                    {
                        "op": "background",
                        "field": field,
                        "requestId": secrets.token_hex(16),
                        "backgroundRevision": board.background_revision,
                        "enabled": enabled,
                    }
                )
            self.assertEqual(board.background, background)
            d.system.reset_mock()
            d.check()
            self.assertNotIn(start, d.system.call_args_list)
            d.start(boot=True)
            self.assertEqual(start in d.system.call_args_list, auto)
        d.remove()
        self.assertFalse(os.path.lexists(d.link))
        self.assertFalse((self.root / install.UNITS / install.BOOT).exists())
        d.install()
        self.assertFalse(store.Board(d.layout.data, d.output.data).background)

    def _legacy(self):
        d = self.deploy
        d.install()
        old = self.root / install.LEGACY
        unit = install.UNITS / install.BOOT
        record = d._inspect()
        record.update(install._paths(legacy=True))
        record["files"].pop("/" + str(unit))
        (self.root / unit).unlink()
        d.link.unlink()
        old.symlink_to("../" + install.NAME)
        storage.write(d.receipt, record)
        storage.write(
            d.layout.data / "settings.json",
            {
                "revision": secrets.token_hex(16),
                "config": {"rule": rules.parse("d20"), "presets": []},
            },
        )
        return old

    def test_migrate_owned_link_and_rollback(self):
        old = self._legacy()
        d = self.deploy
        old_record = d.receipt.read_bytes()

        def fail(*args):
            if args == ("is-active", install.WATCH):
                raise OSError()

        d.system.side_effect = fail
        with self.assertRaises(OSError):
            d.install()
        self.assertEqual(old_record, d.receipt.read_bytes())
        self.assertEqual(os.readlink(old), "../dice-go.service")
        self.assertFalse(os.path.lexists(d.link))
        d.system.side_effect = None
        d.install()
        self.assertFalse(os.path.lexists(old))
        self.assertEqual(os.readlink(d.link), install.LINK)
        board = store.Board(d.layout.data, d.output.data)
        self.assertFalse(board.background)
        self.assertEqual(board.config["rule"], rules.parse("d20"))
        d.verify()

    def test_foreign_legacy_target(self):
        old = self._legacy()
        old.unlink()
        old.symlink_to("foreign")
        with self.assertRaises(ValueError):
            self.deploy.install()
        self.assertEqual(os.readlink(old), "foreign")

    def test_background_retained_invalid_or_purged(self):
        d = self.deploy
        d.install()
        board = store.Board(d.layout.data, d.output.data)
        board.command(
            {
                "op": "background",
                "enabled": True,
                "requestId": secrets.token_hex(16),
                "backgroundRevision": "0",
            }
        )
        d.remove()
        d.install()
        self.assertTrue(store.Board(d.layout.data, d.output.data).background)
        d.system.reset_mock()
        storage.write(board.settings, {"backgroundEnabled": True})
        with self.assertRaises(ValueError):
            d.start(boot=True)
        d.system.assert_not_called()
        d.remove(purge=True)
        d.install()
        self.assertFalse(store.Board(d.layout.data, d.output.data).background)

    def test_quota_separate(self):
        d = self.deploy
        d.install()
        before = quota.overhead(d.layout.base)
        storage.write(d.output.data / "rolls.sqlite", b"x" * 10000)
        self.assertEqual(quota.overhead(d.layout.base), before)
        self.assertEqual(
            d.output.unit, r"var-lib-private-dice\x2dgo\x2dhistory.mount"
        )
        d.remove()
