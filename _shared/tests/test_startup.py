"""Shared launch clock, isolated probe, resource guard and cache contracts."""

import asyncio
import io
import json
import os
from pathlib import Path
import sys
import tempfile
import threading
import time
import unittest
from unittest import mock

from _shared import early, lifecycle, quota, selftest, startup


class PanelStartTest(unittest.TestCase):
    """Exercise only fixed commands. No real helper or mounted tree is used."""

    def setUp(self):
        self.enterContext(mock.patch.object(early, "_CHILD", None))
        self.spawn = self.enterContext(
            mock.patch.object(early.subprocess, "Popen")
        )
        self.enterContext(
            mock.patch.object(early.os, "geteuid", return_value=0)
        )
        self.enterContext(
            mock.patch.object(early.os.path, "lexists", return_value=False)
        )
        self.enterContext(
            mock.patch.object(early.os.path, "realpath", side_effect=str)
        )
        self.entry = "/kvmcomm/apps/dice-go/main.py"

    def test_never_start_from_preview_or_replaced_helper(self):
        early.begin("main.py", "dice-go")
        early.begin(self.entry, "pet-go")
        early.begin(self.entry, "clash-go")
        with mock.patch.object(early.os, "lstat") as stat:
            stat.return_value.st_mode = 0o40755
            stat.return_value.st_uid = 0
            early.begin(self.entry, "dice-go")
        self.spawn.assert_not_called()
        self.assertFalse(early.consume())

    def test_verified_start_once_and_fail_closed(self):
        def metadata(path):
            mode = 0o100644 if path.endswith((".py", ".json")) else 0o40755
            return mock.Mock(st_mode=mode, st_uid=0)

        with mock.patch.object(early.os, "lstat", side_effect=metadata):
            early.begin(self.entry, "dice-go")
            early.begin(self.entry, "dice-go")
        self.spawn.assert_called_once()
        command = self.spawn.call_args.args[0]
        self.assertEqual(command[-2:], ["/etc/dice-go/remove.py", "start"])
        self.assertIn("-I", command)
        self.assertEqual(self.spawn.call_args.kwargs["cwd"], "/")
        retry = mock.Mock()
        self.spawn.return_value.wait.return_value = 1
        with self.assertRaises(OSError):
            lifecycle.connect_panel(mock.Mock(), retry, lambda: False)
        retry.assert_not_called()
        self.assertFalse(early.consume())

    def test_early_start_not_replayed_during_socket_wait(self):
        peer = object()
        retry = mock.Mock()
        with (
            mock.patch.object(early, "consume", return_value=True),
            mock.patch.object(lifecycle.time, "sleep"),
        ):
            connect = mock.Mock(side_effect=[FileNotFoundError(), peer])
            actual = lifecycle.connect_panel(connect, retry, lambda: False)
        retry.assert_not_called()
        self.assertIs(actual, peer)

    def test_immediate_reopen_waits_for_clean_stop(self):
        for name in (*early._APPS, "clash-go"):
            with self.subTest(name=name):
                guard = mock.Mock(service=name, attached=False)
                start = mock.Mock()
                peer = object()
                connect = mock.Mock(side_effect=[OSError()] * 12 + [peer])
                with (
                    mock.patch.object(lifecycle.time, "sleep"),
                    mock.patch.object(
                        lifecycle,
                        "service_phase",
                        side_effect=["active", "deactivating", "inactive"],
                    ) as state,
                    mock.patch.object(
                        early, "consume", return_value=name != "clash-go"
                    ),
                ):
                    actual = lifecycle.connect_panel(
                        connect, start, lambda: False, guard=guard
                    )
                self.assertIs(actual, peer)
                self.assertEqual(state.call_args_list, [mock.call(name)] * 3)
                guard.bind.assert_called_once_with(peer)
                start.assert_called_once()

    def test_old_panel_cannot_start_and_failed_unit_is_not_retried(self):
        start = mock.Mock()
        with (
            mock.patch.object(lifecycle.time, "sleep"),
            mock.patch.object(
                lifecycle, "service_phase", return_value="failed"
            ),
        ):
            for attached in (True, False):
                guard = mock.Mock(service="monitor-go", attached=attached)
                with self.assertRaises(OSError):
                    lifecycle.connect_panel(
                        mock.Mock(side_effect=OSError()),
                        start,
                        lambda: False,
                        guard=guard,
                    )
        start.assert_not_called()


class SessionTest(unittest.IsolatedAsyncioTestCase):
    async def test_timings_are_private_and_do_not_set_faults(self):
        session = startup.Session(110)
        session.earlier(100)
        session.earlier(120)
        self.assertEqual(session.started, 100)
        session.marks.update(core=105, web=110, checks=120)
        self.assertNotIn("late", session.state())
        session.marks.update(core=105.001, web=110.001, checks=120.001)
        self.assertNotIn("late", session.state())
        self.assertNotIn("startupMs", startup.expose(session, "startup"))
        self.assertIn(
            "startupMs", startup.expose(session, "startup", local=True)
        )

        async def forced(current):
            self.assertTrue(current.forced)

        session.runner = forced
        session.launch(force=True)
        await session.finished.wait()
        self.assertEqual(session.phase, "done")
        self.assertNotIn("late", session.state())

    async def test_one_worker_on_both_interfaces(self):
        entered, resume = asyncio.Event(), asyncio.Event()
        session = startup.Session(time.monotonic())

        async def run(current):
            entered.set()
            await resume.wait()

        session.runner = run
        session.launch()
        await entered.wait()
        running = session.task
        original = session.started
        session.launch(force=True)
        self.assertIs(running, session.task)
        self.assertEqual(original, session.started)
        resume.set()
        await session.finished.wait()
        self.assertIn("checks", session.timings())
        await session.close()
        session.launch(force=True)
        self.assertIs(running, session.task)

    async def test_slow_operation_success_and_real_worker_timeout(self):
        async def expire(current):
            current.started -= 25

        session = startup.Session(time.monotonic())
        session.runner = expire
        session.launch()
        await session.finished.wait()
        self.assertEqual(session.phase, "done")
        self.assertGreater(session.timings()["checks"], 20000)
        self.assertNotIn("超时", startup.caption(session.state()))

        async def stalled(current):
            current.items["web"] = "checking"
            raise TimeoutError("worker")

        session = startup.Session()
        session.runner = stalled
        session.launch()
        await session.finished.wait()
        self.assertEqual(session.items["web"], "timeout")
        self.assertEqual(session.phase, "timeout")
        self.assertNotIn("checks", session.timings())


class GuardTest(unittest.TestCase):
    def test_cpu_memory_stall_and_progress(self):
        meter = startup.Pressure()
        counts = [
            (100, 20),
            (200, 47),
            (300, 67),
            (400, 99),
            (500, 165),
            (600, 190),
            (700, 240),
        ]
        with (
            mock.patch.object(startup, "_ticks", side_effect=counts),
            mock.patch.object(
                startup, "_video", side_effect=[2, 3, 4, 4, 4, 4, 5]
            ),
            mock.patch(
                "builtins.open",
                side_effect=lambda *a, **k: io.StringIO(
                    "MemAvailable: 76800 kB\n"
                ),
            ),
        ):
            self.assertEqual(meter.sample(0), 0.01)
            self.assertEqual(meter.sample(0.1), 0.01)
            self.assertEqual(meter.sample(0.25), 0.05)
            self.assertEqual(meter.sample(0.5), 0.01)
            with startup._lease(startup.STALL):
                self.assertEqual(meter.sample(0.75), 0)
            self.assertEqual(meter.sample(1), 0.05)
            self.assertEqual(meter.sample(1.6), 0)
            self.assertEqual(meter.sample(1.9), 0.05)
        with mock.patch(
            "builtins.open",
            side_effect=lambda *a, **k: io.StringIO("MemAvailable: 65535 kB\n"),
        ):
            self.assertFalse(meter.sample(2.2))

    def test_intentional_video_stop_releases_a_stalled_queue(self):
        meter = startup.Pressure()
        with (
            mock.patch.object(
                startup, "_ticks", side_effect=[(100, 0), (200, 40), (300, 90)]
            ),
            mock.patch.object(
                startup, "_video", side_effect=[3, 3, startup.ENCODER_STOPPED]
            ),
            mock.patch(
                "builtins.open",
                side_effect=lambda *a, **kw: io.StringIO(
                    "MemAvailable: 100000 kB\n"
                ),
            ),
        ):
            self.assertEqual(meter.sample(0), startup.BUSY)
            self.assertEqual(meter.sample(2), 0.0)
            self.assertEqual(meter.sample(3), startup.NORMAL)

    def test_lease_blocks_competitors_and_releases(self):
        with startup._lease(startup.WORK):
            self.assertIsNone(startup._lease(startup.WORK))
        with startup._lease(startup.WORK) as free:
            self.assertIsNotNone(free)

    def test_child_budget_and_timeout_release(self):
        stop = threading.Event()
        root = Path.cwd()
        began = time.monotonic()
        raw = startup.run_child(
            [
                sys.executable,
                "-B",
                "-c",
                "import time\nend=time.process_time()+.13\n"
                "while time.process_time()<end: pass\nprint('{}')",
            ],
            root,
            stop,
            lambda: began + 5,
            startup.Pressure(),
        )
        self.assertEqual(raw, {})
        self.assertGreater(time.monotonic() - began, 0.2)
        began = time.monotonic()
        with self.assertRaises(TimeoutError):
            startup.run_child(
                [sys.executable, "-B", "-c", "import time; time.sleep(30)"],
                root,
                stop,
                lambda: began + 0.35,
                startup.Pressure(),
            )
        with startup._lease(startup.WORK) as free:
            self.assertIsNotNone(free)

    def test_cancelled_work_is_never_launched(self):
        stop = threading.Event()
        stop.set()
        with mock.patch.object(startup.subprocess, "Popen") as call:
            with self.assertRaises(InterruptedError):
                startup.run_child(
                    [],
                    Path.cwd(),
                    stop,
                    lambda: time.monotonic() + 1,
                    startup.Pressure(),
                )
            call.assert_not_called()


class CacheTest(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.data = self.root / "data"
        self.data.mkdir(mode=0o700)
        self.code = self.root / "module"
        self.code.mkdir()
        self.spec = {}
        for key in ("one", "two"):
            (self.code / key).write_bytes(b"first")
            self.spec[key] = ((key,), ())
        self.budget = quota.Budget(self.data)
        self.cache = self.data / startup.CACHE
        self.calls = []

        def run(args, *other):
            keys = args[args.index("module") + 1 :]
            self.calls.append(keys)
            return {key: {"problem": ""} for key in keys}

        self.child = self.enterContext(
            mock.patch.object(startup, "run_child", side_effect=run)
        )

    async def batch(self, force=False):
        session = startup.Session(time.monotonic())
        session.forced = force
        session.started -= 90
        batch = selftest.Checks(session, self.budget, "module", self.root)
        batch.load()
        await batch.batch(self.spec)
        batch.commit()
        return session

    async def test_deferred_result_retained_but_not_reused_after_change(self):
        await self.batch()
        session = startup.Session()
        session.items["two"] = "deferred"
        checks = selftest.Checks(session, self.budget, "module", self.root)
        checks.load()
        await checks.batch({"one": self.spec["one"]})
        checks.commit()
        self.assertEqual(session.items, {"one": "cached", "two": "deferred"})
        self.assertIn("two", selftest._read(self.cache))
        (self.code / "two").write_bytes(b"changed")
        self.assertEqual((await self.batch()).items["two"], "verified")

    async def test_hit_same_size_replacement_and_force(self):
        await self.batch()
        self.assertEqual(self.cache.stat().st_mode & 0o777, 0o600)
        old = self.cache.stat().st_ino
        self.assertNotIn(str(self.root), self.cache.read_text())
        self.assertEqual(set((await self.batch()).items.values()), {"cached"})
        self.assertEqual(old, self.cache.stat().st_ino)
        path = self.code / "two"
        stamp = path.stat().st_mtime_ns
        path.write_bytes(b"other")
        os.utime(path, ns=(stamp, stamp))
        retest = await self.batch()
        self.assertEqual(retest.items, {"one": "cached", "two": "verified"})
        self.assertEqual(retest.reasons["two"], "changed")
        self.assertEqual(self.calls, [["one", "two"], ["two"]])
        await self.batch(force=True)
        self.assertEqual(self.calls[-1], ["one", "two"])

    async def test_corrupt_failed_and_interrupted_do_not_pass(self):
        await self.batch()
        bad = json.loads(self.cache.read_bytes())
        bad["items"]["one"]["value"]["problem"] = "changed"
        self.cache.write_text(json.dumps(bad))
        self.assertEqual(set((await self.batch()).items.values()), {"verified"})
        self.child.side_effect = ValueError()
        self.assertEqual(
            set((await self.batch(True)).items.values()), {"failed"}
        )
        self.assertFalse(selftest._read(self.cache))
        self.child.side_effect = TimeoutError()
        with self.assertRaises(TimeoutError):
            await self.batch()
        self.assertFalse(selftest._read(self.cache))

    async def test_no_link_following_or_writes_over_budget(self):
        dst = self.root / "target"
        dst.write_bytes(b"untouched")
        self.cache.symlink_to(dst)
        self.assertTrue((await self.batch()).write_failed)
        self.assertEqual(dst.read_bytes(), b"untouched")
        self.cache.unlink()
        with mock.patch.object(self.budget, "write", side_effect=OSError):
            session = await self.batch()
            self.assertTrue(session.write_failed)
            self.assertFalse(self.cache.exists())

    async def test_mid_check_change_invalidates_only_that_item(self):
        original = self.child.side_effect

        def change(*args):
            (self.code / "two").write_bytes(b"changed")
            return original(*args)

        self.child.side_effect = change
        result = await self.batch()
        self.assertEqual(result.items["two"], "failed")
        self.assertEqual(set(selftest._read(self.cache)), {"one"})


class PriorityTest(unittest.IsolatedAsyncioTestCase):
    async def test_selected_output_priority_is_bounded_and_cancellable(self):
        session = startup.Session(time.monotonic())
        with session.priority():
            self.assertTrue(session.meter.urgent)
            self.assertIsNone(startup._lease(startup.PRIORITY))
        self.assertFalse(session.meter.urgent)
        with startup._lease(startup.PRIORITY) as available:
            self.assertIsNotNone(available)
        session.forced = True
        with session.priority():
            self.assertFalse(session.meter.urgent)

    async def test_closing_interrupts_live_inventory_wait(self):
        session = startup.Session(time.monotonic())
        waiting = asyncio.Event()

        async def check(current):
            waiting.set()
            await current.wait_for(asyncio.Event())

        session.runner = check
        session.launch()
        await waiting.wait()
        await asyncio.wait_for(session.close(), 1)
        self.assertTrue(session.task.done())
        self.assertNotIn("checks", session.marks)
