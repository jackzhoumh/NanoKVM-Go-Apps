"""Disposable roots for state mounts, verified migration and interruption."""

import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from _shared import deployment, home, relocate


class PersistentHomeTest(unittest.TestCase):
    """Uses the real filesystem without registering a unit or a mount."""

    def setUp(self):
        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.root = Path(work.name)
        (self.root / "home").mkdir(mode=0o755)
        (self.root / "var/lib").mkdir(parents=True, mode=0o755)
        self.layout = home.Layout("voice-record", self.root)
        self.source = self.root / "legacy"
        self.dest = self.root / "new"
        self.source.mkdir(mode=0o700)
        self.payload = os.urandom((600 << 10) + 1)
        self.file = self.source / "sample"
        self.file.write_bytes(self.payload)
        self.file.chmod(0o600)
        self.tx = self._journal()

    def _journal(self):
        return deployment.Journal(
            self.root / "deploy.json",
            "test",
            self.layout.resources() | {self.source, self.dest},
        )

    def test_isolation_and_mount_verification(self):
        layout = self.layout
        self.tx.begin("install")
        layout.prepare(self.tx)
        layout.attach(self.tx)
        with mock.patch.object(
            relocate, "mounts", wraps=relocate.mounts
        ) as table:
            self.assertFalse(layout.check())
            table.assert_called_once_with()
        self.assertEqual(os.readlink(layout.entry), "private/voice-record")
        self.assertEqual(layout.unit, r"var-lib-private-voice\x2drecord.mount")
        self.assertIn("Options=bind,", layout.definition())
        for path in (layout.base, layout.admin, layout.data, layout.mount):
            self.assertEqual(path.stat().st_mode & 0o777, 0o700)
        with self.assertRaises(ValueError):
            layout.check(mounted=True)
        with mock.patch.object(relocate, "mounts", return_value={layout.mount}):
            with self.assertRaises(ValueError):
                layout.check()
            with mock.patch.object(Path, "samefile", return_value=True):
                self.assertTrue(layout.check(mounted=True))
                with self.assertRaises(ValueError):
                    layout.detach(self.tx)
        with (
            mock.patch.dict(os.environ, STATE_DIRECTORY=str(layout.entry)),
            self.assertRaises(ValueError),
        ):
            layout.service_path()
        layout.detach(self.tx)
        self.tx.commit()
        self.assertTrue(layout.data.exists())
        self.assertFalse(os.path.lexists(layout.entry))

    def test_foreign_home_and_unsafe_parents(self):
        self.tx.begin("install")
        self.layout.base.symlink_to(self.source)
        with self.assertRaises(ValueError):
            self.layout.prepare(self.tx)
        self.layout.base.unlink()
        self.layout.base.parent.chmod(0o777)
        with self.assertRaises(ValueError):
            self.layout.prepare(self.tx)
        self.assertEqual(self.file.read_bytes(), self.payload)

    def test_conflicting_state_or_nested_link(self):
        self.tx.begin("move")
        link = self.source / "unsafe"
        link.symlink_to(self.file)
        with self.assertRaises(ValueError):
            relocate.move(self.tx, self.source, self.dest)
        link.unlink()
        os.link(self.file, link)
        with self.assertRaises(ValueError):
            relocate.move(self.tx, self.source, self.dest)
        link.unlink()
        with (
            mock.patch.object(relocate, "mounts", return_value={self.file}),
            self.assertRaises(ValueError),
        ):
            relocate.move(self.tx, self.source, self.dest)
        self.dest.mkdir()
        with self.assertRaises(ValueError):
            relocate.move(self.tx, self.source, self.dest)
        self.assertTrue(self.file.exists())

    def test_rename_and_interruption(self):
        original = self.file.stat().st_ino
        self.tx.begin("move")
        relocate.move(self.tx, self.source, self.dest)
        self.assertEqual((self.dest / "sample").stat().st_ino, original)
        self.assertLess(self.tx.path.stat().st_size, 1024)
        self.assertTrue(self._journal().recover())
        self.assertFalse(self._journal().recover())
        self.assertEqual(self.file.read_bytes(), self.payload)

    def test_cross_volume_copy_commit_and_rollback(self):
        for commit in (False, True):
            with (
                self.subTest(commit=commit),
                mock.patch.object(relocate, "_crosses", return_value=True),
            ):
                self.tx.begin("move")
                inode = self.file.stat().st_ino
                relocate.move(self.tx, self.source, self.dest)
                copy = self.dest / "sample"
                self.assertNotEqual(inode, copy.stat().st_ino)
                self.assertEqual(copy.read_bytes(), self.payload)
                if commit:
                    self.tx.commit()
                    self.assertTrue(copy.exists())
                else:
                    self.assertTrue(self._journal().recover())
                    self.assertEqual(self.file.read_bytes(), self.payload)
                    self.assertFalse(self.dest.exists())
                self.assertFalse(relocate._backup(self.source).exists())

    def test_copy_failure_preserves_source(self):
        self.tx.begin("move")
        with (
            mock.patch.object(relocate, "_crosses", return_value=True),
            mock.patch.object(relocate, "_hash", side_effect=OSError()),
            self.assertRaises(OSError),
        ):
            relocate.move(self.tx, self.source, self.dest)
        self.assertTrue(self._journal().recover())
        self.assertEqual(self.file.read_bytes(), self.payload)
        self.assertFalse(self.dest.exists())

    def test_low_space(self):
        self.tx.begin("move")
        with (
            mock.patch.object(relocate, "_crosses", return_value=True),
            mock.patch.object(
                os, "statvfs", return_value=mock.Mock(f_bavail=0, f_frsize=4096)
            ),
            self.assertRaises(OSError),
        ):
            relocate.move(self.tx, self.source, self.dest)
        self.assertTrue(self.file.is_file())
        self.assertFalse(self.dest.exists())

    def test_purge_rolls_back_until_commit(self):
        self.tx.begin("remove")
        relocate.move(self.tx, self.source, None)
        self._journal().recover()
        self.assertEqual(self.file.read_bytes(), self.payload)
        self.tx.begin("remove")
        relocate.move(self.tx, self.source, None)
        with (
            mock.patch.object(relocate, "_discard", side_effect=OSError()),
            self.assertRaises(OSError),
        ):
            self.tx.commit()
        self._journal().recover()
        self.assertFalse(self.source.exists())
        self.assertFalse(relocate._backup(self.source).exists())

    def test_changed_quarantine_is_never_purged(self):
        self.tx.begin("remove")
        relocate.move(self.tx, self.source, None)
        parked = relocate._backup(self.source)
        (parked / "unexpected").mkdir(mode=0o700)
        with self.assertRaises(ValueError):
            self.tx.commit()
        self.assertTrue(self._journal().recover())
        self.assertTrue((self.source / "unexpected").is_dir())
        self.assertEqual(self.file.read_bytes(), self.payload)

    def test_partial_cleanup_resumes_only_matching_tree(self):
        for i in range(70):
            (self.source / f"file-{i:02}").touch(mode=0o600)
        self.tx.begin("remove")
        relocate.move(self.tx, self.source, None)
        parked = relocate._backup(self.source)
        unlink = Path.unlink

        def interrupt(path, *args, **kwargs):
            if path == parked / "file-66":
                raise OSError("interrupted")
            return unlink(path, *args, **kwargs)

        with (
            mock.patch.object(Path, "unlink", interrupt),
            self.assertRaises(OSError),
        ):
            self.tx.commit()
        self.assertFalse((parked / "file-65").exists())
        extra = parked / "unregistered"
        extra.touch(mode=0o600)
        with self.assertRaises(ValueError):
            self._journal().recover()
        self.assertTrue(extra.exists())
        self.assertTrue(self.tx.path.exists())
        extra.unlink()
        original = parked / "sample"
        original.write_bytes(b"changed")
        with self.assertRaises(ValueError):
            self._journal().recover()
        original.write_bytes(self.payload)
        self.assertTrue(self._journal().recover())
        self.assertFalse(self._journal().recover())
        self.assertFalse(parked.exists())

    def test_interrupted_copy_does_not_discard_unknown_file(self):
        self.tx.begin("move")
        with (
            mock.patch.object(relocate, "_crosses", return_value=True),
            mock.patch.object(relocate, "_hash", side_effect=OSError()),
            self.assertRaises(OSError),
        ):
            relocate.move(self.tx, self.source, self.dest)
        other = self.dest / "unexpected"
        other.touch(mode=0o600)
        with self.assertRaises(ValueError):
            self._journal().recover()
        self.assertTrue(other.exists())
        self.assertEqual(self.file.read_bytes(), self.payload)
        self.assertTrue(self.tx.path.exists())

    def test_legacy_commit_requires_complete_evidence(self):
        self.tx.begin("remove")
        relocate.move(self.tx, self.source, None)
        self.tx.data["steps"][0].pop("tree")
        self.tx.data["committed"] = True
        self.tx.persist()
        parked = relocate._backup(self.source)
        unknown = parked / "extra"
        unknown.touch(mode=0o600)
        with self.assertRaises(ValueError):
            self._journal().recover()
        self.assertTrue(unknown.exists())
        unknown.unlink()
        self.assertTrue(self._journal().recover())
        self.assertFalse(parked.exists())

    def test_partial_rollback_of_copy(self):
        self.tx.begin("move")
        (self.source / "first").touch(mode=0o600)
        with mock.patch.object(relocate, "_crosses", return_value=True):
            relocate.move(self.tx, self.source, self.dest)
        unlink = Path.unlink

        def interrupt(path, *args, **kwargs):
            if path == self.dest / "sample":
                raise OSError("interrupted")
            return unlink(path, *args, **kwargs)

        with (
            mock.patch.object(Path, "unlink", interrupt),
            self.assertRaises(OSError),
        ):
            self._journal().recover()
        self.assertEqual(self.file.read_bytes(), self.payload)
        self.assertFalse((self.dest / "first").exists())
        self.assertTrue(self._journal().recover())
        self.assertFalse(self.dest.exists())

    def test_mutation_after_cleanup_checkpoint_preserves_evidence(self):
        self.tx.begin("remove")
        relocate.move(self.tx, self.source, None)
        parked = relocate._backup(self.source) / "sample"
        persist = self.tx.persist

        def changed(**kwargs):
            persist(**kwargs)
            if "batch" in self.tx.data["steps"][0]:
                parked.write_bytes(b"other")

        with (
            mock.patch.object(self.tx, "persist", side_effect=changed),
            self.assertRaises(ValueError),
        ):
            self.tx.commit()
        self.assertTrue(self.tx.path.exists())
        self.assertEqual(parked.read_bytes(), b"other")
