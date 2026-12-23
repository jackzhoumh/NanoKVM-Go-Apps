"""Clash startup navigation and RGB565 equivalence on the public SDK."""

import unittest
from unittest import mock

import appbase
from modules import glyphs, screen


class GlyphTest(unittest.TestCase):
    def test_grayscale_palette_matches_original_blend_and_is_bounded(self):
        text = glyphs.Text()
        self.addCleanup(text.close)
        fg = screen.LIGHT
        for number in range(11):
            bg = (number, 64, 201)
            values = text._palette(fg, bg)
            self.assertEqual(len(values), 256)
            for alpha, actual in enumerate(values):
                self.assertEqual(
                    actual,
                    glyphs._blend(bytes([alpha]), 0, 1, fg, bg),
                )
            self.assertLessEqual(len(text.palettes), 8)
        text.close()
        self.assertFalse(text.palettes)

    def test_clipped_grayscale_and_color_runs(self):
        text = glyphs.Text()
        self.addCleanup(text.close)
        rect = appbase.Rect(15, 20, 10, 3)
        foreground = screen.MINT
        background = screen.ROW
        for channels in (1, 4):
            with self.subTest(channels=channels):
                row = bytes([0, 60, 60, 60, 220, 0, 80, 99, 255, 200, 90, 80])
                if channels == 4:
                    row = b"".join(bytes([0, alpha, 0, alpha]) for alpha in row)
                pixels = row * 5
                glyph = (12, 5, 4, -4, 8, channels, pixels)
                actual = {}

                def put(x, y, color):
                    self.assertTrue(rect.contains(x, y))
                    actual[x, y] = color

                def fill(x, y, width, height, color):
                    self.assertEqual(height, 1)
                    for col in range(x, x + width):
                        put(col, y, color)

                fb = mock.Mock(put_pixel=put, fill_rect=fill)
                with mock.patch.object(text, "_get", return_value=glyph):
                    text.draw(fb, rect, "A", foreground, background)
                expected = {}
                for j in range(5):
                    for i in range(12):
                        x, y = rect.cx - 6 + i, rect.cy - 2 + j
                        val = glyphs._blend(
                            pixels,
                            (j * 12 + i) * channels,
                            channels,
                            foreground,
                            background,
                        )
                        if rect.contains(x, y) and val != appbase.rgb565(
                            *background
                        ):
                            expected[x, y] = val
                self.assertTrue(expected)
                self.assertEqual(actual, expected)


class RefreshTest(unittest.TestCase):
    def test_menu_during_read_only_refresh_does_not_enable_actions(self):
        from shared import touch_ui

        ui = screen.Screen.__new__(screen.Screen)
        ui.ctx = mock.Mock(
            width=284, height=240, fb=mock.Mock(phys_w=284, rotate=0)
        )
        ui.vp = touch_ui.Viewport.from_context(ui.ctx)
        ui.hitmap = touch_ui.HitMap()
        ui.buttons = []
        ui.nav = touch_ui.NavStack("home")
        ui.review_gate = touch_ui.ReviewGate()
        ui.text = mock.Mock()
        ui.usage = {}
        ui.state = dict(
            coreState="stopped",
            appliedScopes={},
            activeRevision=7,
            trialId=None,
            bootProfile=False,
        )
        ui.busy = True
        ui.waiting_at = None
        ui.tasks = mock.Mock()
        for request in ("status", "storage", "start"):
            with self.subTest(request=request):
                ui.active_request = request
                ui._home()
                ui._draw()
                allowed = [box for box, fn in ui.buttons if fn == ui._network]
                if request == "start":
                    self.assertFalse(allowed)
                    continue
                self.assertTrue(allowed)
                first = allowed[0]
                ui.tap(first.cx, first.cy)
                ui._draw()
                self.assertEqual(ui.page, "网络接入")
                self.assertFalse(any(box.y < 180 for box, _ in ui.buttons))
                ui.tasks.put_nowait.assert_not_called()
