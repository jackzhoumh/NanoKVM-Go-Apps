"""Failure injection and independent archive checks on temporary roots."""

import io
import os
import subprocess
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest import mock

from _shared import cleanup, deployment, storage
from _tools import (
    build_clash,
    build_dice,
    build_monitor,
    build_voice_record,
    shared_archive,
)


class JournalTest(unittest.TestCase):
    """Exercises intent-only, applied and verified recovery paths."""

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name)
        self.log = root / "pending.json"
        self.path = root / "unit"
        self.link = root / "enable"
        self.tx = deployment.Journal(
            self.log, "example", {self.path, self.link}
        )

    def test_every_phase(self):
        for interval in ("before", "written", "verified"):
            with self.subTest(interval=interval):
                self.tx.begin("install")

                def change(interval=interval):
                    if interval == "before":
                        raise OSError()
                    storage.write(self.path, b"unit")
                    if interval == "written":
                        raise OSError()

                try:
                    self.tx.file(self.path, b"unit", 0o600, change)
                except OSError:
                    self.assertNotEqual(interval, "verified")
                self.assertTrue(self.tx.recover())
                self.assertFalse(self.tx.recover())
                self.assertFalse(self.path.exists())

    def test_foreign_file_and_links(self):
        self.tx.begin("install")
        self.tx.change(
            self.link,
            {"kind": "link", "target": "unit"},
            lambda: self.link.symlink_to("unit"),
        )
        self.link.unlink()
        self.link.symlink_to("foreign")
        with self.assertRaises(ValueError):
            self.tx.recover()
        self.assertTrue(self.log.exists())
        self.assertEqual(os.readlink(self.link), "foreign")

    def test_independent_watch_and_stable_absence(self):
        units = cleanup.units(self.path, "/usr/bin/true")
        self.assertNotIn("PartOf=", units["unit-watch.path"])
        self.assertIn("RestartSec=", units["unit-check.service"])
        parent = self.path.parent.stat().st_ino
        with mock.patch.object(
            cleanup.time, "sleep", side_effect=lambda _: self.path.mkdir()
        ):
            self.assertFalse(cleanup.absent(self.path, parent))
        with self.assertRaises(ValueError):
            cleanup.absent(self.path, parent + 1)
        self.path.rmdir()
        self.path.symlink_to(self.log)
        self.assertFalse(cleanup.absent(self.path, parent))
        with self.assertRaises(ValueError):
            cleanup.expect_absent({self.path})

    def test_deferred_resources_survive_rollback_and_resume_commit(self):
        storage.write(self.path, b"original")
        self.link.symlink_to("unit")
        self.tx.begin("remove")
        self.tx.defer([self.link, self.path])
        self.tx.recover()
        self.assertTrue(self.link.is_symlink())
        self.tx.begin("remove")
        self.tx.defer([self.link, self.path])
        self.tx.before_finish = mock.Mock(side_effect=OSError)
        with self.assertRaises(OSError):
            self.tx.commit()
        self.assertTrue(self.tx.data["committed"])
        original = self.path.with_suffix(".old")
        self.path.rename(original)
        storage.write(self.path, b"foreign")
        retry = deployment.Journal(self.log, "example", self.tx.allowed)
        with self.assertRaises(ValueError):
            retry.recover()
        self.assertEqual(self.path.read_bytes(), b"foreign")
        os.replace(original, self.path)
        retry.recover()
        self.assertFalse(self.log.exists())
        self.assertFalse(self.path.exists())

    def test_only_the_journalled_delete_can_be_missing(self):
        storage.write(self.path, b"original")
        self.link.symlink_to("unit")
        self.tx.begin("remove")
        self.tx.defer([self.link, self.path])
        unlink = Path.unlink

        def crash(p, **kwargs):
            unlink(p, **kwargs)
            if p == self.link:
                raise InterruptedError()

        with (
            mock.patch.object(Path, "unlink", crash),
            self.assertRaises(InterruptedError),
        ):
            self.tx.commit()
        retry = deployment.Journal(self.log, "example", self.tx.allowed)
        self.assertTrue(retry.load())
        self.assertEqual(retry.data["deleting"], 0)
        old = self.path.with_suffix(".old")
        self.path.rename(old)
        with self.assertRaises(ValueError):
            retry.recover()
        old.rename(self.path)
        retry.recover()
        self.assertFalse(self.log.exists())
        self.assertFalse(self.path.exists())

    def test_unknown_tool_child_preserves_monitor_and_entry_on_resume(self):
        for nested in (False, True):
            with self.subTest(nested=nested):
                tools = self.path.parent / "helper"
                shared = tools / "shared"
                tools.mkdir(mode=0o700)
                shared.mkdir(mode=0o700)
                entry, library = tools / "remove.py", shared / "storage.py"
                for path in (self.path, entry, library):
                    storage.write(path, b"fixed")
                self.link.symlink_to("unit")
                self.tx.allowed.update({tools, shared, entry, library})
                self.tx.begin("remove")
                self.tx.defer([self.link, self.path])
                cleanup.retire_tools(self.tx, [entry, library], tools)
                with mock.patch.object(
                    self.tx, "_finish", side_effect=InterruptedError
                ):
                    with self.assertRaises(InterruptedError):
                        self.tx.commit()
                unknown = (shared if nested else tools) / "unknown"
                unknown.write_bytes(b"other")
                retry = deployment.Journal(self.log, "example", self.tx.allowed)
                retry.before_finish = mock.Mock()
                with self.assertRaises(ValueError):
                    retry.recover()
                retry.before_finish.assert_not_called()
                self.assertTrue(self.link.is_symlink() and self.path.exists())
                self.assertTrue(entry.is_file() and library.is_file())
                self.assertTrue(self.log.exists())
                self.assertEqual(unknown.read_bytes(), b"other")
                unknown.unlink()
                retry.recover()
                self.assertFalse(tools.exists())

    def test_legacy_cleanup_needs_a_complete_inventory(self):
        storage.write(self.path, b"original")
        self.tx.begin("remove")
        self.tx.data.update(
            committed=True,
            finish=[[str(self.path), deployment.ownership.observe(self.path)]],
        )
        self.tx.persist()
        self.path.unlink()
        with self.assertRaises(ValueError):
            self.tx.recover()
        self.assertTrue(self.log.exists())
        storage.write(self.path, b"original")
        self.tx.recover()
        self.assertFalse(self.log.exists())

    def test_upgrade_and_uninstall_rollback(self):
        storage.write(self.path, b"old")
        self.tx.begin("upgrade")
        self.tx.file(
            self.path,
            b"new",
            0o600,
            lambda: storage.write(self.path, b"new"),
            replace=True,
        )
        self.tx.recover()
        self.assertEqual(self.path.read_bytes(), b"old")
        self.tx.begin("remove")
        self.tx.remove(self.path)
        self.tx.recover()
        self.assertEqual(self.path.read_bytes(), b"old")

    def test_reject_oversize_backup_before_mutation(self):
        storage.write(self.path, bytes(3 << 20))
        self.tx.begin("upgrade")
        operation = mock.Mock()
        with self.assertRaises(ValueError):
            self.tx.file(self.path, b"new", 0o600, operation, replace=True)
        operation.assert_not_called()
        self.assertTrue(self.tx.recover())
        self.assertEqual(self.path.stat().st_size, 3 << 20)

    def test_atomic_stream_preserves_previous_file_on_error(self):
        storage.write(self.path, b"old")
        with self.assertRaises(OSError), storage.atomic(self.path) as out:
            out.write(b"partial")
            raise OSError("simulated write failure")
        self.assertEqual(self.path.read_bytes(), b"old")
        self.assertEqual(list(self.path.parent.iterdir()), [self.path])
        with self.assertRaises(FileExistsError):
            storage.write(self.path, b"new", exclusive=True)
        self.link.symlink_to(self.path)
        with self.assertRaises(ValueError):
            storage.write(self.link, b"new")
        self.assertEqual(self.path.read_bytes(), b"old")

    def test_reject_foreign_receipt(self):
        self.tx.begin("install")
        other = deployment.Journal(self.log, "other", {self.path})
        with self.assertRaises(ValueError):
            other.recover()

    def test_registration_must_match_before_skip_or_replace(self):
        storage.write(self.path, b"old")
        self.tx.begin("upgrade")
        before = self.path.stat().st_ino
        self.tx.install_files(
            {self.path: (b"old", 0o600)},
            {str(self.path): deployment.ownership.digest(b"old")},
            storage.write,
        )
        self.assertEqual(self.tx.data["steps"], [])
        self.assertEqual(before, self.path.stat().st_ino)
        with self.assertRaises(ValueError):
            self.tx.install_files(
                {self.path: (b"new", 0o600)},
                {str(self.path): "unknown"},
                storage.write,
            )
        self.assertEqual(self.path.read_bytes(), b"old")
        self.tx.recover()

    def test_drop_in_and_transient_unit_conflicts(self):
        parent = self.path.parent
        self.path.touch()
        deployment.check_units(("unit",), [parent], owned=parent)
        with self.assertRaises(ValueError):
            deployment.check_units(
                ("unit",), [parent], owned=parent, transient=("unit",)
            )
        self.path.with_name("unit.d").mkdir()
        with self.assertRaises(ValueError):
            deployment.check_units(("unit",), [parent], owned=parent)

    def test_lock_follows_app_not_directory(self):
        with deployment.exclusive("example"):
            with self.assertRaises(OSError), deployment.exclusive("example"):
                self.fail()
            with deployment.exclusive("different"):
                pass
        with deployment.exclusive("example"):
            pass

    def test_non_destructive_conflict(self):
        self.tx.begin("install")
        storage.write(self.path, b"existing")
        with self.assertRaises(FileExistsError):
            self.tx.file(self.path, b"new", 0o600, mock.Mock())
        self.tx.recover()
        self.assertEqual(self.path.read_bytes(), b"existing")


class PackageTest(unittest.TestCase):
    """Runs isolated entries from actual ZIPs, with only the SDK supplied."""

    def test_setup_from_external_helper(self):
        """The external package stays independent until setup verifies code."""
        script = """
import importlib.util
import sys
from pathlib import Path

external, app = map(Path, sys.argv[1:3])
sys.path.insert(0, str(external))
from shared import deployment, setup

assert importlib.util.find_spec("shared.lifecycle") is None
deployment.setup_runtime(app)
plugin = importlib.import_module(sys.argv[3] + ".setup")
from shared import lifecycle
assert Path(lifecycle.__file__).parent == app / "shared"
assert Path(setup.__file__).parent == external / "shared"
assert plugin.common is setup
"""
        for name, module in (
            ("voice-record", "voice"),
            ("dice-go", "dice"),
            ("monitor-go", "monitor"),
            ("pet-go", "pet"),
            ("ai-dashboard", "dashboard"),
        ):
            with self.subTest(app=name), tempfile.TemporaryDirectory() as tmp:
                app = Path(tmp) / name
                source = shared_archive.ROOT.parent / name
                external = Path(tmp) / "external"
                for root in (external, app):
                    root.mkdir(mode=0o700)
                    (root / "shared").mkdir(mode=0o700)
                (app / module).mkdir()
                for path in (source / module).glob("*.py"):
                    (app / module / path.name).write_bytes(path.read_bytes())
                for leaf, raw in deployment.helpers().items():
                    (external / "shared" / leaf).write_bytes(raw)
                for key in shared_archive.FILES:
                    if key.startswith("shared/"):
                        path = shared_archive.source(source, key)
                        (app / key).write_bytes(path.read_bytes())
                # The installer protects this file regardless of the developer's
                # umask. Exercise the real ownership check in the child.
                (app / "shared/__init__.py").chmod(0o600)
                if module in ("voice", "monitor"):
                    raw = (shared_archive.ROOT / "schedule.py").read_bytes()
                    for root in (external, app):
                        (root / "shared/schedule.py").write_bytes(raw)
                subprocess.run(
                    [
                        sys.executable, "-ISB", "-c", script,
                        external, app, module,
                    ],
                    check=True,
                    timeout=10,
                )

    def test_setup_refuses_untrusted_package(self):
        with tempfile.TemporaryDirectory() as tmp:
            app = Path(tmp)
            (app / "shared").symlink_to(shared_archive.ROOT)
            with self.assertRaises(ValueError):
                deployment.setup_runtime(app)
            self.assertNotIn(str(app), sys.path)

    def test_direct_script_imports(self):
        for builder in (
            build_clash,
            build_dice,
            build_voice_record,
            build_monitor,
        ):
            path = Path(builder.__file__)
            check = subprocess.check_output(
                [
                    sys.executable,
                    "-B",
                    "-c",
                    (
                        "import runpy,sys; sys.path.insert(0,sys.argv[1]);"
                        "print(runpy.run_path(sys.argv[2])['build']()[0])"
                    ),
                    str(path.parent),
                    str(path),
                ],
                text=True,
                timeout=30,
            )
            self.assertTrue(check.strip().startswith(builder.APP.name + "-"))

    def test_standalone_packages(self):
        for builder, module in (
            (build_clash, "modules.system"),
            (build_voice_record, "voice.install"),
            (build_dice, "dice.install"),
            (build_monitor, "monitor.install"),
        ):
            name, raw, *_ = builder.build()
            self.assertEqual(raw, builder.build()[1])
            self.assertTrue(name.startswith(builder.APP.name + "-"))
            with tempfile.TemporaryDirectory() as tmp:
                with zipfile.ZipFile(io.BytesIO(raw)) as z:
                    self.assertEqual(
                        set(z.namelist()),
                        {builder.APP.name + "/" + key for key in builder.FILES},
                    )
                    for key in shared_archive.FILES:
                        self.assertEqual(
                            z.read(builder.APP.name + "/" + key),
                            shared_archive.source(
                                builder.APP, key
                            ).read_bytes(),
                        )
                    z.extractall(tmp)
                cwd = Path(tmp) / builder.APP.name
                response = subprocess.check_output(
                    [
                        sys.executable,
                        "-S",
                        "-B",
                        "-c",
                        "import main,shared.deployment," + module + ";"
                        "import " + module.split(".")[0] + ".screen;"
                        "print(len(shared.deployment.helpers()))",
                    ],
                    env={"PYTHONPATH": str(builder.ROOT / "_sdk")},
                    cwd=cwd,
                    timeout=10,
                )
                self.assertEqual(int(response), len(deployment.HELPERS))
                self.assertFalse((cwd / "__pycache__").exists())
