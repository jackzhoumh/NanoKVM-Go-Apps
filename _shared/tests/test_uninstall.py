"""Uninstall identities, independent stop decisions and interrupted finalization."""

import hashlib
import json
import subprocess
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest import mock

from _shared import cleanup, deployment, lifecycle, storage, webport


class PanelTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.system = Path(temp.name)

    def install(self, name):
        app = self.system / "kvmcomm/apps" / name
        app.mkdir(parents=True, exist_ok=True)
        for leaf in ("main.py", "app.json"):
            (app / leaf).touch()
        clash = name == "clash-go"
        receipt = (
            self.system
            / "home"
            / name
            / "admin"
            / ("install.json" if clash else "owner.json")
        )
        helper = (
            self.system / "usr/local/libexec" / name / "ops"
            if clash
            else self.system / "etc" / name / "remove.py"
        )
        for marker in (receipt, helper):
            marker.parent.mkdir(parents=True, exist_ok=True)
            marker.touch()
        return app, receipt, helper

    def guard(self, app):
        guard = lifecycle.PanelGuard(app, system=self.system)
        self.addCleanup(guard.close)
        self.assertTrue(guard.current(force=True))
        return guard

    def test_all_generations_reject_replacement_without_waiting_for_outage(
        self,
    ):
        for name in webport.DEFAULTS:
            with self.subTest(app=name):
                app, receipt, helper = self.install(name)
                guard = self.guard(app)
                storage.write(receipt, b"updated")
                self.assertTrue(guard.current(force=True))
                app.rename(app.with_name("old-" + name))
                self.install(name)
                self.assertFalse(guard.current(force=True))
                guard = self.guard(app)
                storage.write(app / "main.py", b"")
                self.assertFalse(guard.current(force=True))
                guard = self.guard(app)
                (app / "app.json").unlink()
                self.assertFalse(guard.current(force=True))

    def test_admin_removal_waits_for_journal_and_rejects_symlinks(self):
        for name in webport.DEFAULTS:
            with self.subTest(app=name):
                app, receipt, helper = self.install(name)
                guard = self.guard(app)
                log = guard._journal
                log.parent.mkdir(parents=True, exist_ok=True)
                storage.write(log, b"pending")
                receipt.unlink()
                self.assertTrue(guard.current(force=True))
                receipt.touch()
                log.unlink()
                self.assertTrue(guard.current(force=True))
                helper.unlink()
                helper.symlink_to(receipt)
                self.assertFalse(guard.current(force=True))
                guard.close()
                self.assertFalse(guard._pins)

    def test_slow_single_start_and_cancel(self):
        start = mock.Mock()
        link = mock.Mock()
        attempt = mock.Mock(side_effect=[OSError()] * 38 + [link])
        with mock.patch.object(lifecycle.time, "sleep"):
            self.assertIs(
                lifecycle.connect_panel(attempt, start, lambda: False), link
            )
            start.assert_called_once()
            with self.assertRaises(ConnectionAbortedError):
                lifecycle.connect_panel(attempt, start, lambda: True)
            start.assert_called_once()


class StopTest(unittest.TestCase):
    unit = "monitor-go.service"
    helper = "monitor-go-info.service"

    def row(self, **kwargs):
        values = dict(
            ActiveState="inactive",
            SubState="dead",
            MainPID="0",
            ControlPID="0",
            Result="success",
            LoadState="loaded",
            ControlGroup="",
            ExecMainCode="1",
            ExecMainStatus="0",
        )
        return "\n".join(k + "=" + v for k, v in (values | kwargs).items())

    def test_abnormal_success_status_and_assistant_failure(self):
        for result in (
            "timeout",
            "exit-code",
            "signal",
            "oom-kill",
            "watchdog",
        ):
            with self.subTest(result=result):
                show = mock.Mock(
                    side_effect=[
                        self.row(),
                        self.row(),
                        "",
                        self.row(),
                        self.row(
                            ActiveState="failed",
                            SubState="failed",
                            Result=result,
                        ),
                    ]
                )
                warnings = cleanup.stop_services(
                    self.unit, self.helper, execute=show
                )
                self.assertEqual(warnings, (self.helper + "/" + result,))
                clear = mock.Mock(
                    side_effect=[
                        self.row(
                            ActiveState="failed",
                            SubState="failed",
                            Result=result,
                        ),
                        "",
                        self.row(),
                    ]
                )
                cleanup.settle_failures(warnings, execute=clear)
                self.assertEqual(
                    clear.call_args_list[1].args[1:],
                    ("reset-failed", self.helper),
                )

    def test_unverifiable_or_nonempty_blocks(self):
        for row in (
            "",
            self.row(MainPID="2"),
            self.row(ControlPID="3"),
            self.row(Result="unknown"),
            self.row(LoadState="not-found"),
            self.row(ActiveState="deactivating", SubState="stop-sigterm"),
            self.row(ControlGroup="/other.slice/other.service"),
        ):
            with self.assertRaises(ValueError):
                cleanup.stop_services(
                    self.unit,
                    execute=mock.Mock(side_effect=[self.row(), "", row]),
                )
        with (
            mock.patch.object(
                cleanup, "_groups", return_value=[Path("/absent")]
            ),
            self.assertRaises(ValueError),
        ):
            cleanup.stop_services(
                self.unit,
                execute=mock.Mock(side_effect=[self.row(), "", self.row()]),
            )

    def test_stop_command_failure_rechecks_and_preserves_warning(self):
        show = mock.Mock(
            side_effect=[
                self.row(),
                subprocess.TimeoutExpired("stop", 1),
                self.row(),
            ]
        )
        self.assertEqual(
            cleanup.stop_services(self.unit, execute=show),
            (self.unit + "/stop-command",),
        )
        with (
            mock.patch.object(
                cleanup, "_verify_sockets", side_effect=ValueError
            ),
            self.assertRaises(ValueError),
        ):
            cleanup.stop_services(
                self.unit,
                execute=mock.Mock(
                    side_effect=[self.row(), "", self.row(Result="timeout")]
                ),
            )

    def test_product_checks_never_repair(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            take = root / "recordings" / "take"
            take.mkdir(parents=True, mode=0o700)
            take.parent.chmod(0o700)
            meta = {
                "state": "active",
                "files": [{"name": "demo.wav", "bytes": 3}],
            }
            storage.write(take / "demo.wav", b"abc")
            storage.write(take / "index.json", meta)
            with self.assertRaises(cleanup.Conflict):
                cleanup.verify_products("voice-record", take.parent)
            storage.write(take / "index.json", meta | {"state": "saved"})
            cleanup.verify_products("voice-record", take.parent)
            storage.write(take / "demo.wav", b"ab")
            with self.assertRaises(cleanup.Conflict):
                cleanup.verify_products("voice-record", take.parent)
            folder = root / "history"
            folder.mkdir(mode=0o700)
            data = folder / "frame.jsonl.gz"
            raw = b"example"
            index = [
                0,
                1,
                0,
                len(raw),
                hashlib.sha256(raw).hexdigest(),
                "gz",
                1,
            ]
            storage.write(data, raw)
            storage.write(
                folder / "frame.idx", (json.dumps(index) + "\n").encode()
            )
            cleanup.verify_products("monitor-go", folder)
            storage.write(data, raw + b"tail")
            with self.assertRaises(cleanup.Conflict):
                cleanup.verify_products("monitor-go", folder)
            self.assertEqual(data.read_bytes(), raw + b"tail")
            for name, leaf in (
                ("pet-go", "home.sqlite"),
                ("dice-go", "rolls.sqlite"),
                ("ai-dashboard", "history.sqlite"),
            ):
                db = root / name
                db.mkdir(mode=0o700)
                storage.write(db / leaf, b"not a database")
                import sqlite3

                with self.assertRaises(sqlite3.DatabaseError):
                    cleanup.verify_products(name, db)
                self.assertEqual((db / leaf).read_bytes(), b"not a database")

    def test_network_uncertainty_stops_abnormal_clash(self):
        for raw in ("clash-go-" + "a" * 16, ""):
            with (
                mock.patch.object(
                    cleanup,
                    "_system",
                    side_effect=[raw, '[{"priority":17273}]'],
                ),
                self.assertRaises(ValueError),
            ):
                cleanup.verify_network()


class TailTest(unittest.TestCase):
    def test_rescue_survives_missing_imports_and_reload_failure(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            path = base / "monitor-go-deployment.json"
            helper = base / "remove.py"
            storage.write(helper, b"app")
            tx = deployment.Journal(path, "example", {helper})
            tx.begin("remove")
            tx.defer([helper])
            tx.after_finish = mock.Mock(side_effect=InterruptedError)
            with self.assertRaises(InterruptedError):
                tx.commit()
            self.assertFalse(helper.exists())
            self.assertTrue(tx.rescue.exists())
            with zipfile.ZipFile(tx.rescue) as archive:
                self.assertIn("shared/cleanup.py", archive.namelist())
                self.assertIsNone(archive.testzip())
            with (
                mock.patch.object(deployment.sys, "flags", isolated=True),
                mock.patch.object(deployment.sys, "argv", [str(tx.rescue)]),
                mock.patch.object(deployment.subprocess, "run") as reload,
            ):
                names = (str(helper), str(tx.rescue))
                with self.assertRaises(ValueError):
                    deployment.resume_tail(str(path), "example", names[1:])
                reload.assert_not_called()
                deployment.resume_tail(str(path), "example", names)
                reload.assert_called_once()
            self.assertFalse(list(base.iterdir()))

    def test_foreign_rescue_or_replaced_inodes_stop_cleanup(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            path = base / "pet-go-deployment.json"
            helper = base / "remove.py"
            storage.write(helper, b"app")
            tx = deployment.Journal(path, "example", {helper})
            tx.begin("remove")
            tx.defer([helper])
            storage.write(tx.rescue, b"foreign")
            with self.assertRaises(FileExistsError):
                tx.commit()
            self.assertEqual(helper.read_bytes(), b"app")
            self.assertEqual(tx.rescue.read_bytes(), b"foreign")
            storage.write(helper, b"app")
            with self.assertRaises(ValueError):
                tx.commit()
