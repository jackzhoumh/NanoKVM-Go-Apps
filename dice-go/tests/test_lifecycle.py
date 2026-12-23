"""Deterministic idle limits and real panel socket shutdown checks."""

import asyncio
import os
import secrets
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

from shared import lifecycle

from dice import info, server, store


class LifetimeTest(unittest.TestCase):
    def setUp(self):
        self.now = 100
        self.life = lifecycle.Lifetime(lambda: self.now)
        self.life.attach("touch", "panel")

    def test_exit_without_page_or_with_setup(self):
        life = self.life
        life.detach("touch")
        self.assertEqual(life.remaining(False), 0)
        self.assertIsNone(life.remaining(True))
        life.launching_job()
        self.assertGreater(life.remaining(False), 0)
        life.attach("apt", "setup")
        self.now += 300
        self.assertIsNone(life.remaining(False))
        life.detach("apt")
        self.assertEqual(life.remaining(False), 0)

    def test_last_page_and_cancellation(self):
        life = self.life
        for tab in ("a", "b"):
            life.attach(tab, "web")
        life.detach("touch")
        life.detach("a")
        self.assertEqual(life.state(False)["webClients"], 1)
        self.assertIsNone(life.remaining(False))
        life.detach("b")
        self.assertEqual(life.remaining(False), 30)
        self.now += 29
        self.assertEqual(life.remaining(False), 1)
        life.attach("c", "web")
        self.now += 2
        self.assertIsNone(life.remaining(False))
        life.detach("c")
        self.now += 30
        self.assertEqual(life.remaining(False), 0)
        life.attach("reopened", "panel")
        self.assertIsNone(life.remaining(False))
        life.detach("reopened")
        self.assertEqual(life.remaining(False), 0)

    def test_login_is_bounded_and_not_a_subscription(self):
        life = self.life
        self.assertEqual(life.login("a", False), 60)
        life.detach("touch")
        self.now += 59
        self.assertEqual(life.login("b", False), 1)
        self.assertEqual(life.state(False)["webClients"], 0)
        self.now += 1
        self.assertEqual(life.remaining(False), 0)
        self.assertFalse(life.login("c", False))
        life.detach("a")
        life.detach("b")
        self.assertEqual(life.remaining(False), 0)

    def test_login_becomes_visible_page(self):
        life = self.life
        life.login("a", False)
        life.detach("touch")
        life.attach("authenticated", "web")
        life.detach("a")
        self.now += 70
        self.assertIsNone(life.remaining(False))
        life.detach("authenticated")
        self.assertEqual(life.remaining(False), 30)

    def test_orphaned_launch_expires(self):
        life = lifecycle.Lifetime(lambda: self.now)
        self.now += 30
        self.assertEqual(life.remaining(False), 0)

    def test_failed_setup_does_not_hold_service(self):
        self.life.launching_job()
        self.life.launching_job(False)
        self.life.detach("touch")
        self.assertEqual(self.life.remaining(False), 0)


class ServiceTest(unittest.IsolatedAsyncioTestCase):
    """Use real command sockets and SQLite, without starting a host unit."""

    async def asyncSetUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.addCleanup(os.umask, os.umask(0o077))
        data = Path(self.temp.name) / "data"
        history = data.parent / "history"
        data.mkdir()
        history.mkdir()
        self.enterContext(
            mock.patch.object(
                server.home.Layout,
                "service_path",
                lambda obj: history if obj.output else data,
            )
        )
        self.enterContext(
            mock.patch.object(info, "PANEL", str(data.parent / "panel.sock"))
        )
        self.enterContext(
            mock.patch.object(asyncio.get_running_loop(), "add_signal_handler")
        )
        original = info.dispatch

        def dispatch(path, cmd, timeout=5):
            if path == info.HELPER:
                return {"bytes": 0}
            return original(path, cmd, timeout)

        self.enterContext(mock.patch.object(info, "dispatch", dispatch))
        ready = asyncio.Event()

        async def network(control):
            self.control = control
            ready.set()
            await asyncio.Event().wait()

        self.enterContext(mock.patch.object(server, "_network", network))
        self.task = asyncio.create_task(server.serve())
        self.addAsyncCleanup(self._cleanup)
        await asyncio.wait_for(ready.wait(), 2)
        self.touch = await asyncio.to_thread(info.hold, "panel")
        self.addCleanup(self.touch.close)

    async def _cleanup(self):
        self.task.cancel()
        await asyncio.gather(self.task, return_exceptions=True)

    async def _send(self, op, **fields):
        return await asyncio.to_thread(
            info.dispatch, info.PANEL, {"op": op, **fields}
        )

    async def test_normal_exit_and_active_job(self):
        self.assertTrue((await self._send("state"))["panelOpen"])
        job = await asyncio.to_thread(info.hold, "setup")
        self.addCleanup(job.close)
        self.touch.close()
        for _ in range(30):
            if not (await self._send("state"))["panelOpen"]:
                break
            await asyncio.sleep(0.01)
        self.assertFalse(self.control.life.panels)
        self.assertFalse(self.task.done())
        job.close()
        await asyncio.wait_for(self.task, 2)

    async def test_service_stop_releases_both_held_connections(self):
        job = await asyncio.to_thread(info.hold, "setup")
        self.addCleanup(job.close)
        self.control.life.closing = True
        self.control.life.changed.set()
        await asyncio.wait_for(asyncio.shield(self.task), 2)
        for sock in (self.touch, job):
            sock.settimeout(1)
            self.assertEqual(await asyncio.to_thread(sock.recv, 1), b"")

    async def test_finish_accepted_write(self):
        board = self.control.board
        started = threading.Event()
        release = threading.Event()
        original = board._throw

        def delay(*args):
            started.set()
            release.wait(3)
            return original(*args)

        with mock.patch.object(board, "_throw", delay):
            request = asyncio.create_task(
                self._send(
                    "roll",
                    revision=board.revision,
                    generation=board.generation,
                    requestId=secrets.token_hex(16),
                )
            )
            self.assertTrue(await asyncio.to_thread(started.wait, 2))
            self.touch.close()
            await asyncio.sleep(0.05)
            self.assertFalse(self.task.done())
            release.set()
            saved = await request
        await asyncio.wait_for(self.task, 2)
        reopened = store.Board(board.data, board.folder)
        self.assertEqual(saved, reopened.latest)
        self.assertIn("roundId", saved)

    async def test_complete_analysis_when_panel_drops(self):
        started = threading.Event()
        release = threading.Event()

        def calculate(*args):
            started.set()
            release.wait(3)
            return {"done": True}

        with mock.patch.object(server.engine, "preview", calculate):
            query = asyncio.create_task(self._send("probability"))
            self.assertTrue(await asyncio.to_thread(started.wait, 2))
            self.touch.close()
            await asyncio.sleep(0.05)
            self.assertFalse(self.task.done())
            release.set()
            self.assertTrue((await query)["done"])
        await asyncio.wait_for(self.task, 2)

    async def test_deadline_wakes_server_and_returns_normally(self):
        life = self.control.life
        life.attach("browser", "web")
        self.touch.close()
        for _ in range(50):
            if not life.panels:
                break
            await asyncio.sleep(0.01)
        with mock.patch.object(lifecycle, "RECONNECT", 0.1):
            life.detach("browser")
        self.assertGreater(life.remaining(False), 0)
        await asyncio.wait_for(self.task, 2)
        self.assertTrue(life.closing)

    async def test_background_toggle_and_reopen(self):
        board = self.control.board
        saved = await self._send(
            "background",
            enabled=True,
            requestId=secrets.token_hex(16),
            backgroundRevision="0",
        )
        self.assertTrue(saved["backgroundEnabled"])
        self.touch.close()
        await asyncio.sleep(0.05)
        self.assertFalse((await self._send("state"))["panelOpen"])
        with await asyncio.to_thread(info.hold, "panel"):
            await self._send(
                "background",
                enabled=False,
                requestId=secrets.token_hex(16),
                backgroundRevision=board.background_revision,
            )
            self.assertTrue((await self._send("state"))["panelOpen"])
        await asyncio.wait_for(self.task, 2)
        self.assertFalse(store.Board(board.data, board.folder).background)
