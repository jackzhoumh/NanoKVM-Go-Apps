"""Disk-block, rate-limit and safe log-cleanup checks in private test trees."""

import errno
import json
import os
import secrets
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

from _shared import quota, storage


class BudgetTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name) / "voice-record"
        self.data = self.root / "data"
        self.admin = self.root / "admin"
        self.product = self.root / "recordings"
        for path in (self.data, self.admin, self.product):
            path.mkdir(mode=0o700, parents=True)
        self.meter = quota.Budget(
            self.data, self.product, lambda: quota.overhead(self.root)
        )
        self.meter.refresh(force=True)

    def test_actual_blocks_and_independent_categories(self):
        sparse = self.product / "recording.partial"
        with sparse.open("wb") as f:
            f.truncate(11 << 30)
            f.write(b"sample")
        os.link(sparse, self.product / "alias")
        storage.write(self.admin / "owner.json", {})
        self.assertLess(sparse.stat().st_blocks * 512, sparse.stat().st_size)
        out = self.meter.refresh(force=True)
        self.assertEqual(
            out["productBytes"],
            (self.product.stat().st_blocks + sparse.stat().st_blocks) * 512,
        )
        self.assertEqual(
            out["programBytes"],
            sum(
                p.stat().st_blocks * 512
                for p in (
                    self.root,
                    self.data,
                    self.admin,
                    self.admin / "owner.json",
                )
            ),
        )
        self.assertFalse(out["warning"])
        self.assertEqual(out["programLimit"], 256 << 20)
        self.assertEqual(out["productLimit"], 10 << 30)

    def test_thresholds_and_independent_apps(self):
        size = self.data.stat().st_blocks * 512
        other = quota.Budget(self.data)
        for n, warn, full in (
            (128 << 20, False, False),
            ((128 << 20) + 512, True, False),
            (256 << 20, True, True),
            (257 << 20, True, True),
            (0, False, False),
        ):
            self.meter.extra = lambda v=n: max(0, v - size)
            out = self.meter.refresh(force=True)
            self.assertIs(out["warning"], warn)
            self.assertIs(out["programFull"], full)
            self.assertFalse(other.snapshot()["warning"])
            if full:
                with self.assertRaises(OSError) as caught, self.meter.write(1):
                    self.fail()
                self.assertEqual(caught.exception.errno, errno.EDQUOT)
        self.meter.outputs.used = quota.PRODUCT - 512
        self.meter.outputs.require(512)
        with self.assertRaises(OSError):
            self.meter.outputs.require(513)

    def test_scan_only_on_demand_and_coalesced(self):
        with (
            mock.patch.object(quota.time, "monotonic") as now,
            mock.patch.object(self.meter.outputs, "scan") as scan,
        ):
            now.return_value = 120
            self.meter.refresh(force=True)
            now.return_value = 129.99
            self.assertEqual(self.meter.recent(), self.meter.refresh())
            with self.meter._poll:
                self.assertIsNone(self.meter.recent())
            for _ in range(5):
                self.meter.refresh()
            self.assertEqual(scan.call_count, 1)
            now.return_value = 130
            self.assertIsNone(self.meter.recent())
            self.meter.refresh()
            self.assertEqual(scan.call_count, 2)
            now.return_value = 250
            self.meter.snapshot()
            self.assertEqual(scan.call_count, 2)
            self.meter.refresh()
            self.assertEqual(scan.call_count, 3)

    def test_inflight_growth_during_scan(self):
        entered = threading.Event()
        written = threading.Event()
        original = quota._measure

        def delayed(path):
            rows = original(path)
            entered.set()
            written.wait(5)
            return rows

        with mock.patch.object(quota, "_measure", delayed):
            thread = threading.Thread(target=self.meter.outputs.scan)
            thread.start()
            self.assertTrue(entered.wait(5))
            audio = self.product / "segment.partial"
            audio.write_bytes(secrets.token_bytes(4096))
            self.meter.outputs.update(audio, self.product)
            written.set()
            thread.join(5)
        self.assertEqual(
            self.meter.outputs.used, sum(original(self.product).values())
        )

    def test_trace_clear_during_waiting_batch(self):
        self.meter.event("record")
        ready = threading.Event()
        resume = threading.Event()
        write = self.meter.write

        def waiting(size):
            ready.set()
            resume.wait(4)
            return write(size)

        with mock.patch.object(self.meter, "write", waiting):
            task = threading.Thread(target=self.meter.flush)
            task.start()
            self.assertTrue(ready.wait(4))
            self.meter.clear()
            resume.set()
            task.join(4)
        self.assertFalse(task.is_alive())
        self.assertFalse(quota.log_files(self.data))

    def test_log_clear_does_not_reset_remaining_warning(self):
        self.meter.extra = lambda: quota.WARNING + 512
        self.meter.event("error")
        self.meter.flush()
        out = self.meter.clear()
        self.assertTrue(out["storage"]["warning"])
        self.assertEqual(out["storage"]["logBytes"], 0)

    def test_unknown_refuses_growth_keeps_prior_files(self):
        with mock.patch.object(self.meter, "extra", side_effect=OSError()):
            self.assertTrue(self.meter.refresh(force=True)["unknown"])
            with self.assertRaises(OSError), self.meter.write(1):
                self.fail()
        with (
            quota.product_writer(self.product),
            self.assertRaises(BlockingIOError),
            quota.product_writer(self.product),
        ):
            self.fail()

    def test_logs_rotated_and_only_known_categories_persist(self):
        content = secrets.token_hex(12)
        keep = self.product / "events-00000000.json"
        keep.write_text(content)
        private = self.data / "settings.json"
        private.write_text(content)
        with mock.patch.object(quota, "LOG_SIZE", 100):
            for _ in range(15):
                self.meter.event(content)
                self.meter.event("start")
                self.meter.event("start")
                self.meter.flush()
        files = quota.log_files(self.data)
        self.assertEqual(len(files), quota.LOG_COUNT)
        for path in files:
            self.assertEqual(path.stat().st_mode & 0o777, 0o600)
            self.assertNotIn(content, path.read_text())
            for row in path.read_text().splitlines():
                self.assertEqual(json.loads(row)["count"], 2)
        before = self.meter.snapshot()
        self.meter.event("error")
        result = self.meter.clear()
        self.assertEqual(result["cleared"], quota.LOG_COUNT)
        self.assertEqual(result["freedBytes"], before["logBytes"])
        self.meter.flush()
        self.assertFalse(quota.log_files(self.data))
        self.assertEqual(self.meter.clear()["freedBytes"], 0)
        self.assertEqual(keep.read_text(), content)
        self.assertEqual(private.read_text(), content)

    def test_log_upgrade_and_exact_boundary(self):
        self.assertEqual((quota.LOG_SIZE, quota.LOG_COUNT), (2 << 20, 8))
        logs = self.data / "logs"
        logs.mkdir(mode=0o700)
        paths = [logs / name for name in quota.LOG_NAMES]
        for path in paths[:4]:
            path.touch(mode=0o600)
            os.truncate(path, 1 << 20)
        old = [p.stat().st_ino for p in paths[:4]]
        with mock.patch.object(quota.time, "time", return_value=10**9):

            def flush():
                self.meter.event("error")
                self.meter.flush()

            flush()
            self.assertEqual(old, [p.stat().st_ino for p in paths[:4]])
            self.assertEqual(len(list(logs.iterdir())), 4)
            added = paths[0].stat().st_size - (1 << 20)
            for path in paths[4:]:
                path.touch(mode=0o600)
            os.truncate(paths[0], quota.LOG_SIZE - added)
            flush()
            self.assertEqual(paths[0].stat().st_size, quota.LOG_SIZE)
            before = [p.stat().st_ino for p in paths]
            os.truncate(paths[0], quota.LOG_SIZE - added + 1)
            flush()
            self.assertEqual(paths[0].stat().st_size, added)
            self.assertEqual(before[:-1], [p.stat().st_ino for p in paths[1:]])
        self.assertEqual(self.meter.clear()["cleared"], 8)

    def test_mount_reads_and_disk_admission(self):
        # Count the service process, excluding the separate admin RPC.
        meter = quota.Budget(self.data)
        meter.event("error")
        meter.flush()
        with mock.patch.object(
            quota.relocate, "mounts", wraps=quota.relocate.mounts
        ) as reads:
            meter.event("error")
            meter.flush()
            self.assertLessEqual(reads.call_count, 3)
            reads.reset_mock()
            meter.clear()
            self.assertLessEqual(reads.call_count, 2)
        with (
            mock.patch.object(
                os, "statvfs", return_value=mock.Mock(f_frsize=4096, f_bavail=0)
            ),
            self.assertRaises(OSError) as caught,
            meter.write(1),
        ):
            self.fail()
        self.assertEqual(caught.exception.errno, errno.ENOSPC)

    def test_untrusted_log_blocks_the_whole_clear(self):
        self.meter.event("error")
        self.meter.flush()
        path = quota.log_files(self.data)[0]
        last = path.with_name(quota.LOG_NAMES[-1])
        last.touch(mode=0o700)
        with self.assertRaises(OSError):
            self.meter.clear()
        self.assertTrue(path.exists())
        last.chmod(0o600)
        unknown = path.with_name("events.8.jsonl")
        unknown.touch(mode=0o600)
        with self.assertRaises(OSError):
            self.meter.clear()
        self.assertTrue(last.exists())
        self.assertTrue(unknown.exists())

    def test_foreign_and_linked_logs_preserved(self):
        self.meter.event("saved")
        self.meter.flush()
        target = quota.log_files(self.data)[0]
        conflict = target.parent / "unowned"
        conflict.touch()
        with self.assertRaises(OSError):
            self.meter.clear()
        conflict.unlink()
        alias = target.with_name(quota.LOG_NAMES[1])
        alias.symlink_to(target)
        with self.assertRaises(OSError):
            self.meter.clear()
        alias.unlink()
        os.link(target, alias)
        with self.assertRaises(OSError):
            self.meter.clear()
        self.assertTrue(target.is_file())

    def test_admin_and_application_use_same_quota(self):
        with mock.patch.object(quota, "PROGRAM", quota.RECOVERY):
            with self.assertRaises(OSError):
                storage.write(self.admin / "dependencies.json", {})
            with self.assertRaises(OSError), self.meter.write(512):
                self.fail()
            self.meter.event("limit")
            self.meter.flush()
            self.assertFalse((self.data / "logs").exists())
