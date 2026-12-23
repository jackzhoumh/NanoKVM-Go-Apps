"""Reproduce Pet's offline design review without a device or pet engine.

Run from the repository root. Browser checks are read-only unless --figures
is supplied. The SDK probe writes only measurements to standard output.
"""

from __future__ import annotations

import argparse
import json
import os
import platform
import resource
import sys
import time
from pathlib import Path
from unittest import mock

DOCS = Path(__file__).resolve().parents[1] / "docs" / "screenshots" / "pet-go"
PREVIEW = (DOCS / "touchscreen-menus.html").as_uri()
WARMUP = 8
SAMPLES = 90


def _rows(size, run, layer=None):
    return [
        "".join(
            (
                "ab"[(x // run + y) % 2]
                if layer is None or x // run % 2 == layer
                else " "
            )
            for x in range(size)
        )
        for y in range(size)
    ]


def _probe(fb):
    palette = {"a": 0xFD34, "b": 0x196A}
    small = (_rows(32, 4), 2)
    standard = (_rows(64, 8), 1)
    cases = {
        "single": [standard],
        "layers": [(_rows(64, 8, n), 1) for n in (0, 1)],
        "dense": [(_rows(64, 1), 1)],
        "three": [standard] * 3,
        "scaled": [small],
    }
    results = {}
    for name, parts in cases.items():
        elapsed = []
        for index in range(WARMUP + SAMPLES):
            if index == WARMUP:
                started = time.process_time_ns()
            start = time.perf_counter_ns()
            fb.clear(0)
            for j, (rows, scale) in enumerate(parts):
                x = 20 + (j * 68 if name == "three" else 0)
                fb.draw_sprite(x, 60, rows, palette, scale)
            fb.flush()
            stop = time.perf_counter_ns()
            if index >= WARMUP:
                elapsed.append(round((stop - start) / 1e6, 4))
        results[name] = {
            "wallMs": elapsed,
            "cpuMs": round((time.process_time_ns() - started) / 1e6, 3),
            "peakRssKiB": resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,
        }
        if name == "single":
            before = bytes(fb._mm)
        if name == "layers" and before != bytes(fb._mm):
            raise ValueError("layer output differs")
    return results


def _sdk():
    import appbase

    fd = os.memfd_create("synthetic-fb", os.MFD_CLOEXEC)
    try:
        os.ftruncate(fd, 284 * 240 * 2)
        results = {}
        for angle in (0, 90, 180, 270):
            with (
                mock.patch.object(
                    appbase,
                    "_probe_screeninfo",
                    return_value=(284, 240, 16, 568),
                ),
                appbase.FrameBuffer(f"/proc/self/fd/{fd}", angle) as fb,
            ):
                results[str(angle)] = _probe(fb)
        return {
            "app": "pet-go",
            "scope": "sdkSyntheticOnly",
            "python": platform.python_version(),
            "arch": platform.machine(),
            "warmup": WARMUP,
            "samples": SAMPLES,
            "touch": results,
        }
    finally:
        os.close(fd)


def _review(tab, figures):
    if figures:
        if __package__:
            from _tools import gallery
        else:
            import gallery
        shots = gallery.WebShots("pet-go")

    def click(side, op):
        tab.locator(f'#{side} [data-do="{op}"]').first.click()

    def capture(target, name):
        if figures:
            tab.mouse.move(0, 0)
            raw = tab.locator(target).screenshot()
            if name.startswith("touch-"):
                gallery.capture("pet-go", name, raw, touch=True)
                return
            shots.add(
                name,
                raw,
                pair="web-desktop" if name == "web-mobile" else name,
                narrow=name == "web-mobile",
                group="规划示意",
            )
            if name in ("paired", "web-rules"):
                prior = tab.viewport_size
                tab.set_viewport_size({"width": 375, "height": 900})
                shots.add(
                    name + "-mobile",
                    tab.locator(target).screenshot(),
                    pair=name,
                    narrow=True,
                    group="规划示意",
                )
                tab.set_viewport_size(prior)

    def fits():
        if not tab.evaluate(
            """() => [document.documentElement, ...document.querySelectorAll(
              '#web, #touch, .touchGrid, .screenBody, .nav'
            )].every(el => el.scrollWidth <= el.clientWidth + 1 &&
              (el === document.documentElement ||
               el.scrollHeight <= el.clientHeight + 1))"""
        ):
            raise ValueError("preview overflow")

    tab.goto(PREVIEW + "#pet")
    tab.set_default_timeout(3000)
    tab.evaluate("document.fonts.ready")
    capture("#touch", "touch-home")
    capture("#web", "web-desktop")
    capture(".layout", "paired")
    click("touch", "feed")
    assert tab.locator("#web .meter span").first.inner_text() == "78"
    click("web", "pick1")
    assert "小雨" in tab.locator("#touch").inner_text()
    click("touch", "pick0")
    assert "栗子" in tab.locator("#web").inner_text()
    assert tab.locator("#touch output").inner_text() == "饱腹 78"
    click("pet", "reset")
    click("touch", "menu")
    capture("#touch", "touch-menu")
    click("touch", "settings")
    click("touch", "runtime")
    click("web", "settings")
    click("web", "runtime")
    for name in ("boot", "background"):
        web = tab.locator(f'#web [data-do="{name}"]')
        assert web.get_attribute("aria-checked") == "false"
        click("touch", name)
        assert web.get_attribute("aria-checked") == "true"
        click("web", name)
        assert "关" in tab.locator(f'#touch [data-do="{name}"]').inner_text()
    click("pet", "reset")
    click("web", "settings")
    click("web", "rules")
    click("web", "global")
    assert tab.locator('#touch [data-do="feed"]').is_disabled()
    click("web", "allow")
    assert tab.locator('#touch [data-do="feed"]').is_enabled()
    capture("#web", "web-rules")
    click("touch", "pick1")
    assert tab.locator('#touch [data-do="feed"]').is_disabled()
    click("pet", "reset")
    click("touch", "menu")
    click("touch", "chat")
    click("touch", "sound")
    click("touch", "note-配对网页")
    assert "本次" in tab.locator("#touch").inner_text()
    click("touch", "back")
    click("touch", "home")
    tab.locator("#rotate").click()
    capture("#touch", "touch-portrait")
    for _ in range(2):
        for menu in ("care", "play", "growth", "items", "chat", "settings"):
            click("touch", "menu")
            click("touch", menu)
            fits()
            click("touch", "home")
        tab.locator("#rotate").click()
    tab.locator("summary").click()
    assert tab.locator("#species button").count() == 12
    for item in tab.locator("#species button").all():
        item.click()
        example = tab.locator("#mapping").inner_text()
        assert example.startswith(item.inner_text())
    tab.locator("summary").click()
    click("pet", "reset")
    for width in (375, 320, 768, 860, 1024):
        tab.set_viewport_size({"width": width, "height": 850})
        if width == 375:
            capture("#web", "web-mobile")
        for menu in ("care", "play", "growth", "items", "chat", "settings"):
            click("web", menu)
            fits()
        click("web", "rules")
        fits()
        click("web", "home")
    tab.locator('#web [data-do="feed"]').focus()
    tab.keyboard.press("Enter")
    assert tab.locator("#touch output").inner_text() == "饱腹 78"

    if figures:
        shots.save()


def _browser(executable, figures):
    from playwright.sync_api import sync_playwright

    errors = []
    with sync_playwright() as tools:
        browser = tools.chromium.launch(executable_path=executable)
        tab = browser.new_page(
            offline=True, viewport={"width": 1360, "height": 900}
        )
        tab.on("pageerror", lambda _: errors.append("script"))
        tab.on("websocket", lambda _: errors.append("socket"))
        tab.on(
            "request",
            lambda request: (
                errors.append("network") if request.url != PREVIEW else None
            ),
        )
        _review(tab, figures)
        if errors:
            raise ValueError("unexpected preview activity", errors)
        print("Pet 离线设计预览通过，Chromium", browser.version)
        browser.close()


def main() -> int:
    """Runs a local check, returning zero or raising on verification failure."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--browser", help="Path to a Chromium executable")
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument(
        "--sdk", action="store_true", help="Print SDK sample JSON"
    )
    modes.add_argument("--figures", action="store_true", help="Update mockups")
    args = parser.parse_args()
    if args.sdk:
        json.dump(_sdk(), sys.stdout, separators=(",", ":"))
        print()
    else:
        _browser(args.browser, args.figures)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
