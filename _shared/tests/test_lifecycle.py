"""Synthetic, hardware-independent service and calendar boundary checks."""

import asyncio
import datetime as dt
import os
import tempfile
from pathlib import Path
import unittest
from unittest import mock

from _shared import lifecycle, quota, schedule


class PresenceTest(unittest.TestCase):
    def test_boot_wait_once_and_reconnect(self):
        now = 20
        with mock.patch.dict(os.environ, NANOKVM_BOOT="1"):
            life = lifecycle.Lifetime(lambda: now)
        now += 500
        self.assertIsNone(life.remaining(False))
        life.attach(1, "setup")
        life.detach(1)
        self.assertTrue(life.first_use)
        life.attach(2, "web")
        life.attach(3, "web")
        life.detach(2)
        self.assertIsNone(life.remaining(False))
        life.detach(3)
        self.assertEqual(life.remaining(False), 30)
        now += 29
        life.attach(4, "panel")
        self.assertIsNone(life.remaining(False))
        life.detach(4)
        self.assertEqual(life.remaining(False), 0)
        self.assertIsNone(life.remaining(True))
        self.assertFalse(life.first_use)

    def test_manual_orphan(self):
        with mock.patch.dict(os.environ, NANOKVM_BOOT=""):
            life = lifecycle.Lifetime(lambda: 0)
        self.assertEqual(life.remaining(False), 30)


class ListenerTest(unittest.IsolatedAsyncioTestCase):
    async def test_server_can_stop_with_open_panel_and_setup(self):
        life = lifecycle.Lifetime()
        page = mock.Mock()
        life.attach(page, "web")
        detached = asyncio.Event()

        async def worker(reader, writer):
            try:
                kind = (await reader.readline()).decode().strip()
                await lifecycle.register(life, reader, writer, kind)
            finally:
                writer.close()
                if not life.panels and not life.jobs:
                    detached.set()

        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "test.sock"
            async with await asyncio.start_unix_server(
                worker, path
            ) as listener:
                peers = []
                for kind in ("panel", "setup"):
                    reader, writer = await asyncio.open_unix_connection(path)
                    peers.append((reader, writer))
                    self.addCleanup(writer.close)
                    writer.write(kind.encode() + b"\n")
                    self.assertEqual(await reader.readline(), b"OK\n")
                self.assertEqual((len(life.panels), len(life.jobs)), (1, 1))
                await asyncio.wait_for(life.close_listener(listener), 2)
                for reader, writer in peers:
                    self.assertEqual(
                        await asyncio.wait_for(reader.read(), 2), b""
                    )
                    writer.close()
                    await writer.wait_closed()
                await asyncio.wait_for(detached.wait(), 2)
                self.assertTrue(life.closing)
                self.assertFalse(listener.is_serving())
                self.assertFalse(life.panels or life.jobs)
                page.close.assert_not_called()


class CalendarTest(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.zero = dt.datetime(2000, 1, 2, 12)
        self.clock = self.zero.timestamp()
        self.calendar = schedule.Schedule(lambda: self.clock)

    def edit(self, start=2, end=4, repeat="once", **kwargs):
        def at(t):
            return (self.zero + dt.timedelta(seconds=t)).strftime(
                schedule.FORMAT
            )

        return self.calendar.edit(
            dict(
                start=at(start),
                end=at(end),
                repeat=repeat,
                scheduleRevision=self.calendar.revision,
            )
            | kwargs
        )

    async def test_overlap_overnight_stale_and_cancel(self):
        info = await self.edit(43100, 43300, "weekly")
        wid = info["windows"][0]["id"]
        with self.assertRaises(ValueError):
            await self.edit(43210, 43340, "daily")
        with self.assertRaises(ValueError):
            await self.edit(43110 + 7 * 86400, 43120 + 7 * 86400)
        await self.edit(43300, 43360)
        with self.assertRaises(ValueError):
            await self.edit(
                id=wid, cancel=True, scheduleRevision=info["scheduleRevision"]
            )
        await self.edit(id=wid, cancel=True)
        self.assertEqual(len(self.calendar.windows), 1)
        self.assertEqual(schedule.Schedule().state()["windows"], [])
        for args in (
            (4, 3, "once"),
            (1, 86401, "daily"),
            (-2, 4, "once"),
            (1, 2, "never"),
        ):
            with self.assertRaises(ValueError):
                await self.edit(*args)

    async def test_once_repeating_missed_and_busy(self):
        for kind in ("once", "daily", "weekly"):
            self.calendar = schedule.Schedule(lambda: self.clock)
            self.clock = self.zero.timestamp()
            await self.edit(repeat=kind)
            self.clock += 2
            begin = mock.AsyncMock()
            fired = asyncio.Event()
            task = asyncio.create_task(self.calendar.run(begin, fired.set))
            try:
                await asyncio.wait_for(fired.wait(), 1)
                begin.assert_awaited_once_with(self.zero.timestamp() + 4)
                self.assertEqual(
                    len(self.calendar.windows), int(kind != "once")
                )
                await self.calendar.finish(self.calendar.timer, "completed")
                if kind != "once":
                    fired.clear()
                    self.clock += 86400 * schedule.PERIODS[kind]
                    begin.side_effect = ValueError()
                    self.calendar.changed.set()
                    await asyncio.wait_for(fired.wait(), 1)
                    self.assertEqual(
                        self.calendar.doc["results"][0]["state"], "failed"
                    )
                    fired.clear()
                    self.clock += 86400 * schedule.PERIODS[kind] + 60
                    self.calendar.changed.set()
                    await asyncio.wait_for(fired.wait(), 1)
                    self.assertIn("过期", self.calendar.notice)
                    self.assertEqual(begin.await_count, 2)
            finally:
                task.cancel()
                await asyncio.gather(task, return_exceptions=True)

    async def test_editor_roundtrip(self):
        ed = schedule.Editor()
        for key in ("add", "repeat", "nextField", "plus", "to", "plus"):
            ed.act(key, self.calendar.state())
        state = await self.calendar.edit(ed.act("save", self.calendar.state()))
        ed.act("delete", state)
        self.assertFalse(
            (await self.calendar.edit(ed.act("cancel", state)))["windows"]
        )


class DurableScheduleTest(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.budget = quota.Budget(self.root)
        self.wall = dt.datetime(2000, 1, 2, 12).timestamp()
        self.mono = 5
        self.life = lifecycle.Lifetime(lambda: self.mono)
        self.life.attach(self, "panel")
        self.cal = self.open()

    def open(self):
        return schedule.Schedule(
            lambda: self.wall,
            monotonic=lambda: self.mono,
            budget=self.budget,
            life=self.life,
        )

    async def book(self, start=10, end=100, repeat="once"):
        await self.cal.edit(
            dict(
                start=schedule._stamp(self.wall + start),
                end=schedule._stamp(self.wall + end),
                repeat=repeat,
                scheduleRevision=self.cal.revision,
            )
        )

    async def test_reopen_inside_window_does_not_backfill_and_requires_ack(
        self,
    ):
        await self.book()
        self.assertEqual(
            (self.root / schedule.FILE).stat().st_mode & 0o777, 0o600
        )
        self.assertFalse(self.cal.holding)
        self.wall += 11
        self.cal = self.open()
        self.assertFalse(self.cal.windows)
        status = self.cal.state(True)
        self.assertEqual(status["unreadFailures"], 1)
        self.assertEqual(status["scheduleHistory"][0]["reason"], "offline")
        self.assertNotIn("scheduleHistory", self.cal.state())
        self.assertEqual(self.open().state()["unreadFailures"], 1)
        await self.book(20, 22)
        with self.assertRaises(ValueError):
            await self.cal.edit(
                dict(
                    scheduleRevision=status["scheduleRevision"],
                    acknowledge=True,
                )
            )
        await self.cal.edit(
            dict(scheduleRevision=self.cal.revision, acknowledge=True)
        )
        state = self.open().state(True)
        self.assertEqual(state["unreadFailures"], 0)
        self.assertEqual(len(state["scheduleHistory"]), 1)
        self.assertEqual(len(state["windows"]), 1)

    async def test_multiple_missed_daily_and_time_rollback(self):
        await self.book(repeat="daily")
        first = self.wall + 10
        self.wall += 86400 * 10 + 25
        self.cal = self.open()
        state = self.cal.state(True)
        self.assertEqual(state["unreadFailures"], 11)
        self.assertEqual(state["scheduleHistory"][0]["count"], 11)
        self.assertEqual(
            state["windows"][0]["start"], schedule._stamp(first + 86400 * 11)
        )
        self.wall -= 86400 * 3
        self.assertEqual(self.open().state(True)["windows"], state["windows"])

    async def test_recovery_does_not_repeat_interrupted_task(self):
        await self.book(repeat="weekly")
        self.wall += 10
        fired = asyncio.Event()

        async def begin(end):
            # The reservation has to be durable before invoking the device.
            self.assertEqual(
                self.open().state(True)["scheduleHistory"][0]["state"],
                "interrupted",
            )
            fired.set()

        task = asyncio.create_task(self.cal.run(begin, lambda: None))
        try:
            await asyncio.wait_for(fired.wait(), 2)
        finally:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)
        current = self.open().state(True)
        self.assertEqual(len(current["scheduleHistory"]), 1)
        self.assertEqual(current["unreadFailures"], 1)
        self.assertFalse(current["temporaryBackground"])
        self.assertEqual(
            current["windows"][0]["start"],
            schedule._stamp(self.wall + 7 * 86400),
        )

    async def test_monotonic_countdown_and_exit(self):
        timer = await self.cal.countdown(60)
        self.life.detach(self)
        self.assertIsNone(self.life.remaining(self.cal.holding))
        self.mono += 10
        self.wall += 3600
        self.assertEqual(self.cal.state()["remaining"], 50)
        await self.cal.recording(timer)
        self.wall -= 7200
        self.mono += 49.1
        self.assertEqual(self.cal.state()["remaining"], 1)
        self.mono += 0.9
        self.assertTrue(timer.expired())
        self.assertTrue(self.cal.holding)
        await self.cal.finish(timer, "completed")
        self.assertEqual(self.life.remaining(self.cal.holding), 0)
        self.assertEqual(
            self.open().state(True)["scheduleHistory"][0]["state"], "completed"
        )

    async def test_reconnect_can_trigger_and_waiting_alone_cannot_hold(self):
        await self.book()
        self.life.attach("w", "web")
        self.life.detach(self)
        self.life.detach("w")
        self.assertEqual(self.life.remaining(self.cal.holding), 30)
        self.wall += 10
        timer = await self.cal._claim(next(iter(self.cal.windows)))
        self.mono += 31
        self.assertIsNone(self.life.remaining(self.cal.holding))
        await self.cal.finish(timer, "cancelled")
        self.assertEqual(self.life.remaining(self.cal.holding), 0)

    async def test_busy_slot_does_not_release_countdown(self):
        await self.book()
        timer = await self.cal.countdown(60)
        self.wall += 11
        self.assertIsNone(await self.cal._claim(next(iter(self.cal.windows))))
        self.assertIs(self.cal.timer, timer)
        self.assertEqual(
            self.cal.state(True)["scheduleHistory"][0]["reason"], "busy"
        )
        self.assertEqual(self.open().state()["unreadFailures"], 2)

    async def test_history_bounded_and_overflow_acknowledgement(self):
        with mock.patch.object(schedule, "HISTORY_LIMIT", 2):
            for i in range(4):
                timer = await self.cal.countdown(10)
                await self.cal.finish(timer, "failed", "empty")
                self.mono += 20
            current = self.open().state(True)
            self.assertEqual(len(current["scheduleHistory"]), 2)
            self.assertEqual(current["unreadFailures"], 4)
            self.assertEqual(current["olderUnread"], 2)
            await self.cal.edit(
                {"scheduleRevision": self.cal.revision, "acknowledge": True}
            )
            self.assertEqual(self.open().state()["unreadFailures"], 0)

    async def test_corrupt_or_replaced_data_cannot_start(self):
        await self.book()
        file = self.root / schedule.FILE
        file.write_bytes(b"{}")
        self.wall += 12
        with self.assertRaises(ValueError):
            await self.cal._claim(next(iter(self.cal.windows)))
        self.assertFalse(self.cal.holding)
        self.assertTrue(self.open().blocked)
        self.assertEqual(file.read_bytes(), b"{}")
        file.unlink()
        file.symlink_to("unknown")
        self.assertTrue(self.open().blocked)

    async def test_legacy_deadline_reported_exactly_once(self):
        legacy = int((self.wall + 120) * 1000)
        for _ in range(2):
            cal = schedule.Schedule(
                lambda: self.wall, budget=self.budget, legacy_until=legacy
            )
            status = cal.state(True)
            self.assertEqual(status["unreadFailures"], 1)
            self.assertEqual(status["scheduleHistory"][0]["reason"], "legacy")
            self.assertFalse(cal.holding)
