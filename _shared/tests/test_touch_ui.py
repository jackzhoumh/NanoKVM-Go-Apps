"""Unit tests for shared touchscreen layout, paging, navigation and quit UI."""

from __future__ import annotations

import asyncio
import socket
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

from _shared import lifecycle, port_editor, schedule, touch_ui


def _ctx(width: int, height: int, rotate: int):
    fb = SimpleNamespace(
        rotate=rotate, phys_w=284, width=width, height=height
    )
    return SimpleNamespace(fb=fb, width=width, height=height)


class TouchUiTest(unittest.TestCase):
    def test_four_rotations_row_bounds_and_min_sizes(self):
        cases = (
            (284, 240, 0),
            (240, 284, 90),
            (284, 240, 180),
            (240, 284, 270),
        )
        for w, h, rot in cases:
            vp = touch_ui.Viewport.from_context(_ctx(w, h, rot))
            for cols in (1, 2, 3):
                rects = touch_ui.row_rects(vp, 20, cols)
                self.assertEqual(len(rects), cols)
                hits = touch_ui.HitMap()
                for idx, rect in enumerate(rects):
                    hits.add(rect, f"btn:{idx}")
                self.assertEqual(hits.audit(vp), [])
            keys = touch_ui.row_rects(vp, 40, 4, kind="key")
            self.assertEqual(len(keys), 4)
            khits = touch_ui.HitMap()
            for idx, rect in enumerate(keys):
                khits.add(rect, f"k:{idx}", kind="key")
            self.assertEqual(khits.audit(vp), [])
            with self.assertRaises(ValueError):
                touch_ui.row_rects(vp, 20, 4, kind="normal")
            with self.assertRaises(ValueError):
                touch_ui.row_rects(vp, 20, 5, kind="key")
            with self.assertRaises(ValueError):
                touch_ui.row_rects(vp, 20, 2, height=35)
            with self.assertRaises(ValueError):
                touch_ui.row_rects(vp, 20, 2, gap=3)

    def test_settings_home_and_port_editor_zero_violations(self):
        for w, h, rot in (
            (284, 240, 0),
            (240, 284, 90),
            (284, 240, 180),
            (240, 284, 270),
        ):
            vp = touch_ui.Viewport.from_context(_ctx(w, h, rot))
            hits = touch_ui.HitMap()
            for y, items, _ in touch_ui.settings_home_rows():
                rects = touch_ui.row_rects(vp, y, len(items))
                for rect, (label, act) in zip(rects, items, strict=True):
                    hits.add(rect, act, label=label)
            self.assertEqual(hits.audit(vp), [])

            for suggested in (None, 19388):
                ed = port_editor.Editor(
                    {
                        "webAccess": {
                            "preferredPort": 19372,
                            "defaultPort": 19372,
                            "activePort": 19372,
                            "ready": True,
                            "revision": 1,
                        }
                    }
                )
                ed.suggested = suggested
                phits = touch_ui.HitMap()
                _, rows = ed.layout({"webAccess": ed.saved})
                for y, kind, pairs in rows:
                    rects = touch_ui.row_rects(vp, y, len(pairs), kind=kind)
                    for rect, (label, act) in zip(rects, pairs, strict=True):
                        phits.add(rect, act, label=label, kind=kind)
                self.assertEqual(phits.audit(vp), [])

    def test_char_keyboard_and_schedule_layout_zero_violations(self):
        for w, h, rot in (
            (284, 240, 0),
            (240, 284, 90),
            (284, 240, 180),
            (240, 284, 270),
        ):
            vp = touch_ui.Viewport.from_context(_ctx(w, h, rot))
            for numeric in (False, True):
                kb = touch_ui.CharKeyboard("测试", numeric=numeric)
                for _ in range(kb.total_pages):
                    hits = touch_ui.HitMap()
                    for y, keys in kb.key_rows():
                        for rect, (lbl, act) in zip(
                            touch_ui.row_rects(vp, y, len(keys), kind="key"),
                            keys,
                            strict=True,
                        ):
                            hits.add(rect, act, label=lbl, kind="key")
                    for y, acts, _ in kb.action_rows():
                        for rect, (lbl, act) in zip(
                            touch_ui.row_rects(vp, y, len(acts)),
                            acts,
                            strict=True,
                        ):
                            hits.add(rect, act, label=lbl)
                    self.assertEqual(hits.audit(vp), [])
                    kb.act("kb:next")

            cal = schedule.Schedule()
            ed = schedule.Editor()
            state = cal.state(True)
            for view in ("list", "duration", "history"):
                ed.view = view
                _, _, rows = ed.layout(state)
                hits = touch_ui.HitMap()
                for y, acts, _ in rows:
                    for rect, (lbl, act) in zip(
                        touch_ui.row_rects(vp, y, len(acts)),
                        acts,
                        strict=True,
                    ):
                        hits.add(rect, act, label=lbl)
                self.assertEqual(hits.audit(vp), [])

    def test_cyclic_pager_nav_stack_and_review_gate(self):
        self.assertEqual(touch_ui.Pager.total_pages(0, 6), 1)
        self.assertEqual(touch_ui.Pager.nav_row(1), [("返回", "nav:back")])
        self.assertEqual(
            touch_ui.Pager.nav_row(3),
            [("上页", "nav:prev"), ("返回", "nav:back"), ("下页", "nav:next")],
        )
        page = 0
        forward = []
        for _ in range(6):
            page = touch_ui.Pager.step(page, 14, 6, 1)
            forward.append(page)
        self.assertEqual(forward, [1, 2, 0, 1, 2, 0])
        backward = []
        for _ in range(6):
            page = touch_ui.Pager.step(page, 14, 6, -1)
            backward.append(page)
        self.assertEqual(backward, [2, 1, 0, 2, 1, 0])
        for start in (0, 1, 2):
            p1 = touch_ui.Pager.step(start, 14, 6, 1)
            self.assertEqual(touch_ui.Pager.step(p1, 14, 6, -1), start)
            p2 = touch_ui.Pager.step(start, 14, 6, -1)
            self.assertEqual(touch_ui.Pager.step(p2, 14, 6, 1), start)

        nav = touch_ui.NavStack("home")
        nav.push("settings")
        nav.push("features", page=1, selected="item-3")
        nav.flip(1, 3)
        self.assertEqual(len(nav.entries), 3)
        self.assertEqual(nav.current.page, 2)
        nav.push("detail", selected="item-3")
        back = nav.pop()
        self.assertEqual((back.screen, back.page, back.selected), ("features", 2, "item-3"))
        back2 = nav.pop()
        self.assertEqual(back2.screen, "settings")

        gate = touch_ui.ReviewGate()
        gate.visit(0, 3)
        self.assertFalse(gate.ready(3))
        gate.visit(2, 3)
        self.assertFalse(gate.ready(3))
        gate.visit(1, 3)
        self.assertTrue(gate.ready(3))


class QuitLifecycleTest(unittest.IsolatedAsyncioTestCase):
    def test_fragmented_quit_on_hold_is_terminal(self):
        client, server = socket.socketpair()
        with client, server:
            server.sendall(lifecycle.QUIT_FRAME[:1])
            self.assertEqual(lifecycle.hold_poll(client), "quit")

    def test_repeated_quit_does_not_change_fresh_instance(self):
        previous = lifecycle.Lifetime()
        for _ in range(5):
            current = lifecycle.Lifetime()
            self.assertFalse(current.begin_quit(previous.instance_id)[0])
            self.assertFalse(current.closing)
            self.assertIsNone(current.quit_phase)
            self.assertTrue(current.begin_quit(current.instance_id)[0])
            current.mark_quit("draining")
            current.mark_quit("completed")
            previous = current

    async def test_active_quit_sends_quit_frame_to_panels(self):
        life = lifecycle.Lifetime()
        for invalid in (None, "", False):
            self.assertFalse(life.begin_quit(invalid)[0])
            self.assertFalse(life.closing)
        ok, phase = life.begin_quit("wrong")
        self.assertFalse(ok)
        self.assertEqual(phase, "instance_mismatch")

        async def worker(reader, writer):
            try:
                kind = (await reader.readline()).decode().strip()
                await lifecycle.register(life, reader, writer, kind)
            finally:
                writer.close()

        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "quit.sock"
            async with await asyncio.start_unix_server(
                worker, path
            ) as listener:
                def connect_sync():
                    s = socket.socket(socket.AF_UNIX)
                    s.settimeout(2)
                    s.connect(str(path))
                    s.sendall(b"panel\n")
                    reply = s.recv(16)
                    return s, reply

                client, reply = await asyncio.to_thread(connect_sync)
                self.addCleanup(client.close)
                self.assertEqual(reply, b"OK\n")
                await asyncio.sleep(0.05)
                self.assertEqual(lifecycle.hold_poll(client), "open")

                ok, phase = life.begin_quit(life.instance_id)
                self.assertTrue(ok)
                self.assertEqual(phase, "accepted")
                life.mark_quit("draining")
                await asyncio.wait_for(life.close_listener(listener), 2)
                self.assertEqual(lifecycle.hold_poll(client), "quit")
                self.assertEqual(life.state(True)["quitPhase"], "draining")


if __name__ == "__main__":
    unittest.main()
