"""Private deployment receipts for two small, public HTTPS landing pages."""

import errno
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from _shared import cleanup, deployment, home, ownership, shortcut, storage


class ShortcutTest(unittest.TestCase):
    """Exercises the installed files without writing to the host web root."""

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.entry = self._entry("clash-go")
        self.web = self.entry.web
        for folder in (self.web.parent.parent, self.web.parent, self.web):
            folder.mkdir(mode=0o755)
        self.index = self.web / "index.html"
        self.index.write_bytes(b"stock")
        self.index.chmod(0o644)
        self.script = self.entry.folder / "redirect.js"

    def _entry(self, name):
        return shortcut.Shortcut(home.Layout(name, self.root))

    def _tx(self, entry):
        return deployment.Journal(
            self.root / "pending.json",
            entry.folder.name,
            entry.resources() | {self.root / entry.folder.name},
        )

    def _install(self, entry, saved=None):
        tx = self._tx(entry)
        tx.begin("install")
        record = {
            "appId": tx.app_id,
            "webShortcut": entry.install(tx, saved),
        }
        tx.file(self.root / tx.app_id, storage.encode(record), replace=True)
        tx.commit()
        return record

    def _remove(self, entry, record):
        tx = self._tx(entry)
        tx.begin("remove")
        entry.retire(tx, record)
        tx.commit()

    def test_independent_install_and_remove_preserve_stock(self):
        before = self.index.stat()
        voice = self._entry("voice-record")
        records = []
        dice = self._entry("dice-go")
        monitor = self._entry("monitor-go")
        pet = self._entry("pet-go")
        ai = self._entry("ai-dashboard")
        for entry in (self.entry, voice, dice, monitor, pet, ai):
            record = self._install(entry)
            records.append(record)
            self.assertTrue(
                entry.available(
                    self.root / entry.folder.name, entry.folder.name
                )
            )
            self.assertEqual(entry.folder.stat().st_mode & 0o777, 0o755)
            self.assertEqual(set(entry.folder.iterdir()), set(entry.files))
            for path, expected in entry.files.items():
                self.assertEqual(path.stat().st_mode & 0o777, 0o644)
                self.assertEqual(path.read_bytes(), expected)
            installed = {p: p.stat().st_ino for p in entry.resources()}
            self.assertEqual(
                self._install(entry, record["webShortcut"]), record
            )
            for path, inode in installed.items():
                self.assertEqual(path.stat().st_ino, inode)
        self._remove(self.entry, records[0])
        self.assertFalse(self.entry.folder.exists())
        self.assertTrue(voice.available(self.root / "record", "record"))
        self._remove(voice, records[1])
        self.assertTrue(dice.available(self.root / "dice", "dice"))
        self._remove(dice, records[2])
        self.assertTrue(monitor.available(self.root / "monitor", "monitor"))
        self._remove(monitor, records[3])
        self.assertTrue(pet.available(self.root / "pet", "pet"))
        self.assertIn(b"19376", (pet.folder / "redirect.js").read_bytes())
        self._remove(pet, records[4])
        self.assertTrue(ai.available(self.root / "ai", "ai"))
        self._remove(ai, records[5])
        self.assertEqual(list(self.web.iterdir()), [self.index])
        self.assertEqual(self.index.stat(), before)
        self.assertEqual(self.index.read_bytes(), b"stock")

    def test_existing_directory_not_adopted_even_if_identical(self):
        self.entry.folder.mkdir()
        for path, raw in self.entry.files.items():
            path.write_bytes(raw)
        record = self._install(self.entry)
        self.assertIsNone(record["webShortcut"])
        self.assertFalse(self.entry.available(self.root / "clash", "clash"))
        self._remove(self.entry, record)
        self.assertTrue(self.script.exists())

    def test_unsafe_parent_link_and_read_only_site(self):
        self.entry.folder.symlink_to(self.web)
        self.assertIsNone(self._install(self.entry)["webShortcut"])
        self.assertTrue(self.entry.folder.is_symlink())
        self.entry.folder.unlink()
        self.web.chmod(0o555)
        self.assertIsNone(self._install(self.entry)["webShortcut"])
        self.web.chmod(0o755)
        other = self.root / "other"
        self.web.rename(other)
        self.web.symlink_to(other)
        self.assertIsNone(self._install(self.entry)["webShortcut"])
        self.assertEqual(list(other.iterdir()), [other / "index.html"])

    def test_unmarked_replacement_cannot_be_repaired_or_removed(self):
        record = self._install(self.entry)
        tx = self._tx(self.entry)
        receipt = self.root / tx.app_id
        # Simulate a new directory with a recycled inode and no ownership mark.
        for path in self.entry.files:
            path.unlink()
        os.removexattr(self.entry.folder, "user.nanokvm.appId")
        self.entry.refresh(tx, receipt, record, boot=True)
        self.assertEqual(list(self.entry.folder.iterdir()), [])
        with self.assertRaises(ValueError):
            self._remove(self.entry, record)
        self.assertTrue(self.entry.folder.exists())

    def test_recovery_checks_directory_before_undoing_new_files(self):
        tx = self._tx(self.entry)
        tx.begin("install")
        self.assertIsNotNone(self.entry.install(tx, None))
        os.removexattr(self.entry.folder, "user.nanokvm.appId")
        with self.assertRaises(ValueError):
            self._tx(self.entry).recover()
        self.assertTrue(tx.path.exists())
        self.assertEqual(
            set(self.entry.folder.iterdir()), set(self.entry.files)
        )

    def test_unsupported_attributes_retry_on_install_only(self):
        with mock.patch.object(os, "setxattr", side_effect=OSError):
            record = self._install(self.entry)
        self.assertIsNone(record["webShortcut"])
        tx = self._tx(self.entry)
        receipt = self.root / tx.app_id
        self.entry.refresh(tx, receipt, record, boot=True)
        self.assertFalse(self.entry.folder.exists())
        self.entry.refresh(tx, receipt, record)
        self.assertTrue(self.entry.available(receipt, tx.app_id))

    def test_partial_failure_keeps_prior_deployment_steps(self):
        tx = self._tx(self.entry)
        tx.begin("install")
        prior = self.root / "clash"
        tx.file(prior, b"prior")
        write = storage.write

        def fail(path, *args, **kwargs):
            if path == self.entry.folder / "index.html":
                raise OSError(errno.EROFS, "read only")
            write(path, *args, **kwargs)

        with mock.patch.object(storage, "write", fail):
            self.assertIsNone(self.entry.install(tx, None))
        self.assertFalse(self.entry.folder.exists())
        self.assertEqual(prior.read_bytes(), b"prior")
        self.assertTrue(tx.recover())
        self.assertFalse(prior.exists())

    def test_repair_only_verified_registrations(self):
        record = self._install(self.entry)
        tx = self._tx(self.entry)
        receipt = self.root / tx.app_id
        self.script.unlink()
        self.assertFalse(self.entry.available(receipt, tx.app_id))
        self.entry.refresh(tx, receipt, record, boot=True)
        self.assertTrue(self.entry.available(receipt, tx.app_id))
        self.entry.folder.rename(self.root / "retired")
        self.entry.refresh(tx, receipt, record, boot=True)
        self.assertTrue(self.entry.available(receipt, tx.app_id))
        saved = ownership.record(receipt, tx.app_id)
        self.assertNotEqual(record, saved)
        self.script.write_bytes(b"foreign")
        self.entry.refresh(tx, receipt, saved, boot=True)
        self.assertFalse(self.entry.available(receipt, tx.app_id))
        self.assertEqual(self.script.read_bytes(), b"foreign")
        self.assertEqual(ownership.record(receipt, tx.app_id), saved)
        with self.assertRaises(cleanup.Conflict):
            self._remove(self.entry, saved)
        self.assertTrue(tx.recover())
        self.assertEqual(self.script.read_bytes(), b"foreign")

    def test_unknown_file_and_mount_block_cleanup(self):
        record = self._install(self.entry)
        extra = self.entry.folder / "other"
        extra.write_bytes(b"foreign")
        with self.assertRaises(cleanup.Conflict):
            self._remove(self.entry, record)
        self._tx(self.entry).recover()
        self.assertTrue(extra.exists())
        extra.unlink()
        with (
            mock.patch.object(
                shortcut.relocate, "mounts", return_value={self.entry.folder}
            ),
            self.assertRaises(cleanup.Conflict),
        ):
            self._remove(self.entry, record)
        self.assertTrue(self.script.exists())

    def test_lost_exclusive_create_does_not_remove_winner(self):
        original = Path.mkdir

        def collide(path, *args, **kwargs):
            original(path, mode=0o755)
            path.chmod(0o755)
            return original(path, *args, **kwargs)

        with mock.patch.object(Path, "mkdir", collide):
            record = self._install(self.entry)
        self.assertIsNone(record["webShortcut"])
        self.assertEqual(list(self.entry.folder.iterdir()), [])

    def test_interrupted_cleanup_cannot_claim_replacement(self):
        record = self._install(self.entry)
        tx = self._tx(self.entry)
        tx.begin("remove")
        self.entry.retire(tx, record)
        tx.before_finish = mock.Mock(side_effect=OSError)
        with self.assertRaises(OSError):
            tx.commit()
        old = self.root / "old"
        self.script.rename(old)
        storage.write(self.script, old.read_bytes(), 0o644)
        with self.assertRaises(ValueError):
            self._tx(self.entry).recover()
        self.assertTrue(tx.path.exists())
        self.assertTrue(self.script.exists())
        os.replace(old, self.script)
        self.assertTrue(self._tx(self.entry).recover())
        self.assertFalse(self.entry.folder.exists())

    def test_unknown_sibling_before_commit_reverts_without_removal(self):
        record = self._install(self.entry)
        tx = self._tx(self.entry)
        tx.begin("remove")
        self.entry.retire(tx, record)
        extra = self.entry.folder / "stock"
        extra.touch()
        with self.assertRaises(ValueError):
            tx.commit()
        self.assertNotIn("committed", tx.data)
        self.assertTrue(self._tx(self.entry).recover())
        self.assertTrue(extra.exists() and self.script.exists())
        self.assertFalse(tx.path.exists())

    def test_unknown_sibling_after_commit_stops_before_page_removal(self):
        record = self._install(self.entry)
        tx = self._tx(self.entry)
        tx.begin("remove")
        self.entry.retire(tx, record)
        extra = self.entry.folder / "stock"
        tx.before_finish = extra.touch
        with self.assertRaises(ValueError):
            tx.commit()
        self.assertTrue(tx.path.exists())
        self.assertTrue(self.script.exists())
        self.assertTrue(extra.exists())
        extra.unlink()
        self.assertTrue(self._tx(self.entry).recover())
        self.assertFalse(self.entry.folder.exists())
