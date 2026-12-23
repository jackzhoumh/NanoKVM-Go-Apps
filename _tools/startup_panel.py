"""Exercise a local service snapshot with the SDK and a synthetic framebuffer."""

import importlib
import json
import sys
import tempfile
import time
from contextlib import ExitStack

import appbase


def measure(module: str) -> float:
    """Time a non-mutating tap through the next synthetic framebuffer flush."""
    screen = importlib.import_module(module + ".screen")
    with tempfile.TemporaryFile() as raw, ExitStack() as resources:
        raw.truncate(284 * 240 * 2)
        resources.callback(
            setattr, appbase, "_probe_screeninfo", appbase._probe_screeninfo
        )
        appbase._probe_screeninfo = lambda fd: (284, 240, 16, 568)
        fb = resources.enter_context(
            appbase.FrameBuffer(f"/proc/self/fd/{raw.fileno()}", 0)
        )
        ctx = appbase.AppContext(fb, None, {})
        if module == "modules":
            from unittest import mock

            resources.enter_context(
                mock.patch.object(screen, "_fetch", return_value={})
            )
            resources.enter_context(
                mock.patch.object(screen.lifecycle, "hold", side_effect=OSError)
            )
            ui = screen.Screen(ctx)
            resources.callback(ui.close)
            ui.results.get(timeout=3)
            ui._receive("status", json.load(sys.stdin))
            draw = ui._draw
            draw()
            rect = ui.buttons[0][0]
        else:
            ui = screen.Panel(ctx)
            resources.callback(ui.close)
            resources.callback(setattr, ui, "_poll", ui._poll)
            ui._poll = lambda *args, **kwargs: None
            ui.status = json.load(sys.stdin)

            def draw():
                ui.draw(0.1)

            draw()
            buttons = ui.targets if module == "voice" else ui.buttons
            rect = next(
                box
                for box, op in buttons
                if op in ("settings", "open:settings", "menu")
            )
        fb.flush()
        raw.seek(0)
        before = raw.read()
        began = time.monotonic()
        ui.tap(rect.cx, rect.cy)
        draw()
        fb.flush()
        elapsed = time.monotonic() - began
        raw.seek(0)
        if raw.read() == before:
            raise RuntimeError("no visual response")
        return round(elapsed * 1000, 3)


if __name__ == "__main__":
    print(measure(sys.argv[1]))
