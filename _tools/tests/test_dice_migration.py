"""Rehearse Dice retention with synthetic rows only."""

import os
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from _tools import dice_migration as migration


class MigrationTest(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.expected = migration.rehearsal(self.root)
        self.base = self.root / "fixture"
        self.db = self.base / migration.HISTORY

    def test_rehearsal_and_no_overwrite(self):
        self.assertEqual(self.expected["records"], 100)
        self.assertEqual(len(self.expected["files"]), 3)
        copy = self.root / "backup"
        with self.assertRaises(FileExistsError):
            migration.copy_checked(self.base, copy)
        self.assertEqual(self.expected, migration.inspect(copy))
        self.assertEqual(self.expected, migration.inspect(self.base))

    def test_refuse_hot_journal_unknown_and_links(self):
        before = self.db.read_bytes()
        for name in ("rolls.sqlite-journal", "rolls.sqlite-wal", "other"):
            file = self.db.with_name(name)
            file.touch(mode=0o600)
            with self.assertRaises(ValueError):
                migration.inspect(self.base)
            file.unlink()
        outside = self.root / "other"
        outside.hardlink_to(self.db)
        with self.assertRaises(ValueError):
            migration.inspect(self.base)
        outside.unlink()
        self.assertEqual(before, self.db.read_bytes())
        config = self.base / "data/settings.json"
        config.unlink()
        config.symlink_to(self.db)
        with self.assertRaises(ValueError):
            migration.inspect(self.base)

    def test_wrong_marker_or_space_fails_before_copy(self):
        with mock.patch.object(
            migration.shutil, "disk_usage", return_value=mock.Mock(free=0)
        ):
            with self.assertRaises(ValueError):
                migration.copy_checked(self.base, self.root / "low")
        self.assertFalse((self.root / "low").exists())
        os.setxattr(self.base, migration.MARK, b"foreign")
        with self.assertRaises(ValueError):
            migration.inspect(self.base)

    def test_bad_history_never_accepted(self):
        with sqlite3.connect(self.db) as db:
            db.execute("UPDATE rolls SET payload='{}' WHERE seq=1")
        db.close()
        with self.assertRaises((ValueError, KeyError)):
            migration.inspect(self.base)
