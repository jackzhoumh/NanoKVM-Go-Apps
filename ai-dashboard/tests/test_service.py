"""Exercise the shipped process and the real bounded refresh scheduler."""

import asyncio
import os
import secrets
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from dashboard import relay, rules, server, store
from test_dashboard import change, populate

from _tools import build_ai_dashboard as build
from _tools.ai_gateway import entry_probe


class ServiceTest(unittest.TestCase):
    def test_retained_recovery_waits_for_real_storage_response(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            data, history = root / "data", root / "history"
            data.mkdir(mode=0o700)
            history.mkdir(mode=0o700)
            key = secrets.token_bytes(32)
            original = store.Board(data, history, key)
            populate(original)
            original.path.write_bytes(rules.retain(original.path.read_bytes()))
            (data / "status.json").unlink()
            with mock.patch.object(
                server.info,
                "dispatch",
                side_effect=[
                    FileNotFoundError(),
                    ConnectionRefusedError(),
                    {"bytes": 4096},
                    {"bytes": 4096},
                ],
            ) as dispatch:
                board = server.open_board(data, history, key, {})
            self.assertTrue(board.budget.known)
            self.assertEqual(len(board.state["bindings"]), 3)
            self.assertTrue((data / "status.json").is_file())
            self.assertEqual(dispatch.call_count, 4)
            self.assertFalse(board.config["externalEnabled"])
            self.assertFalse(board.config["grants"])

    def test_missing_storage_does_not_block_empty_core_or_grant_writes(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            data, history = root / "data", root / "history"
            data.mkdir(mode=0o700)
            history.mkdir(mode=0o700)
            with mock.patch.object(
                server.info, "dispatch", side_effect=FileNotFoundError()
            ) as dispatch:
                b = server.open_board(
                    data, history, secrets.token_bytes(32), {}
                )
                self.assertFalse(b.budget.known)
                dispatch.assert_called_once()
                with self.assertRaises(OSError):
                    change(b, "runtime", autoStartEnabled=True)
                self.assertFalse(b.config["autoStartEnabled"])
                self.assertFalse(b.path.exists())

    def test_shipped_entrypoint(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for name in ("data", "history"):
                (root / name).mkdir(mode=0o700)
            for leaf, data in build.runtime().items():
                path = root / "app" / leaf
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(data)
                path.chmod(build.mode(leaf))
            entry_probe.verify(
                root, root / "app", bool(os.environ.get("DASHBOARD_NATIVE"))
            )


class RefreshTest(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        root = Path(folder.name)
        for part in ("data", "history"):
            (root / part).mkdir(mode=0o700)
        self.board = store.Board(
            root / "data", root / "history", secrets.token_bytes(32)
        )
        self.control = server.Control(self.board)
        self.addCleanup(self.control.worker.shutdown)
        self.control.life.first_use = False

    async def test_batches(self):
        busy = peak = 0

        async def upstream(host, jobs):
            nonlocal busy, peak
            busy += 1
            peak = max(busy, peak)
            await asyncio.sleep(0.001)
            busy -= 1
            return {
                "model": {"available": True},
                "usage": {"tokens": 1},
                "cost": {"usd": 0},
            }

        c = self.control
        self.enterContext(
            mock.patch.object(relay, "refresh", side_effect=upstream)
        )
        for count in (1, 12, 32, 33, 64):
            for i in range(len(self.board.config["accounts"]), count):
                change(
                    self.board,
                    "account",
                    name=str(i),
                    scope=str(i),
                    model="o3",
                    target="chat",
                    call=secrets.token_hex(128),
                    billing=secrets.token_hex(128),
                    project=secrets.token_hex(10),
                )
            reply = await c.call({"op": "refresh"}, True)
            if count == 64:
                self.assertGreater(self.board.path.stat().st_size, 65536)
                again = await c.call({"op": "refresh", "name": "63"}, True)
                self.assertEqual(again["started"], 0)
            await asyncio.gather(*c.batch_tasks)
            progress = await c.call(
                {"op": "refreshStatus", "batchId": reply["batchId"]}, True
            )
            self.assertEqual(
                (progress["ok"], progress["unfinished"]), (count, 0)
            )
            self.assertEqual(len(self.board.state["readings"]), count)
        self.assertLessEqual(peak, 3)
        self.assertEqual(self.board.audit[0]["result"], "ok")
        self.assertEqual(
            len(
                store.Board(
                    self.board.data,
                    self.board.history.path.parent,
                    self.board.key,
                ).config["accounts"]
            ),
            64,
        )

    async def test_interrupt_and_unavailable(self):
        b = self.board
        c = self.control
        change(
            b,
            "account",
            name="case",
            target="chat",
            model="o3",
            scope="probe",
            call=secrets.token_hex(16),
        )
        c.life.first_use = True
        with self.assertRaises(rules.Invalid):
            await c.call({"op": "refresh"}, True)
        self.assertEqual(b.audit[0]["result"], "denied")
        c.life.first_use = False
        started = asyncio.Event()

        async def wait(host, jobs):
            started.set()
            await asyncio.Event().wait()

        self.enterContext(mock.patch.object(relay, "refresh", side_effect=wait))
        batch = await c.call({"op": "refresh"}, True)
        await started.wait()
        c.scans["case"]["task"].cancel()
        await asyncio.gather(*c.batch_tasks)
        status = await c.call(
            dict(op="refreshStatus", batchId=batch["batchId"]), True
        )
        self.assertEqual((status["interrupted"], status["unfinished"]), (1, 1))
        self.assertEqual(b.audit[0]["result"], "interrupted")
        self.assertFalse(c.scans)

    async def test_mixed_and_rotated(self):
        b = self.board
        c = self.control
        for n in ("one", "two", "off", "old"):
            change(
                b,
                "account",
                name=n,
                scope=n,
                target="chat",
                model="o3",
                call=secrets.token_hex(20),
                enabled=n != "off",
            )
        reached = asyncio.Event()
        ready = asyncio.Event()

        async def read(host, jobs):
            reached.set()
            await ready.wait()
            return {"model": {"available": True}}

        self.enterContext(mock.patch.object(relay, "refresh", side_effect=read))
        reply = await c.call(dict(op="refresh"), True)
        await reached.wait()
        old = b.config["accounts"]["old"]
        await c.work(change_account, b, old["id"])
        ready.set()
        await asyncio.gather(*c.batch_tasks)
        out = await c.call(
            dict(op="refreshStatus", batchId=reply["batchId"]), True
        )
        self.assertEqual((out["ok"], out["changed"], out["skipped"]), (2, 1, 1))
        self.assertNotIn(old["id"], b.state["readings"])
        self.assertEqual(b.audit[0]["result"], "partial")


def change_account(board, ref):
    """Rotate the synthetic key without editing other account fields."""
    return change(
        board,
        "account",
        name="old",
        ref=ref,
        target="chat",
        scope="old",
        model="o3",
        call=secrets.token_hex(20),
    )
