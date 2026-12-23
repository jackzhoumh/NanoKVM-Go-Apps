"""Offline screen exit contract for source trees and unpacked candidates."""

from __future__ import annotations

import argparse
import importlib
import itertools
import tempfile
from concurrent.futures import Future
from contextlib import ExitStack
from pathlib import Path
from unittest import mock

import appbase
from shared import lifecycle

MODULES = {
    "clash-go": "modules",
    "monitor-go": "monitor",
    "voice-record": "voice",
    "dice-go": "dice",
    "pet-go": "pet",
    "ai-dashboard": "dashboard",
}


def _success(ui, screen, app, purge):
    hold = mock.Mock()

    def completed(choice):
        hold.close.assert_called_once()
        assert choice is purge
        return True

    if app == "clash-go":
        # The worker has already acknowledged the synthetic initial hold.
        ui.results.get(timeout=3)
        ui.busy = False
        ui._request("uninstall", purge=purge)
        action, result = ui.results.get(timeout=3)
        assert action == "uninstall" and result == {}
        ui.results.put((action, result))
        return
    ui.connection = hold
    pending = Future()
    with mock.patch.object(screen, "_remove", side_effect=completed) as remove:
        if app == "voice-record":
            ui.page = "removing"
            ui.removing = pending
            pending.set_result(ui._uninstall_task(purge))
        else:
            ui.sent = {"op": "remove", "purge": purge}
            ui.pending = pending
            ui.busy = True
            pending.set_result(ui._request(ui.sent))
        remove.assert_called_once_with(purge)
        hold.close.assert_called_once()


def verify(app: str) -> None:
    """Exercise keep, purge, replacement and removal using only synthetic files."""
    screen = importlib.import_module(MODULES[app] + ".screen")
    if not Path(screen.__file__).resolve().is_relative_to(Path.cwd()):
        raise RuntimeError("screen loaded outside candidate")
    modes = ("keep", "purge", "missing", "replaced", "admin")
    for angle, mode in itertools.product((0, 90, 180, 270), modes):
        with ExitStack() as stack:
            root = Path(stack.enter_context(tempfile.TemporaryDirectory()))
            panel_root = root / "kvmcomm/apps" / app
            panel_root.mkdir(parents=True)
            receipt = (
                root
                / "home"
                / app
                / "admin"
                / ("install.json" if app == "clash-go" else "owner.json")
            )
            helper = (
                root / "usr/local/libexec" / app / "ops"
                if app == "clash-go"
                else root / "etc" / app / "remove.py"
            )
            for marker in (receipt, helper):
                marker.parent.mkdir(parents=True)
                marker.touch()
            for leaf in ("app.json", "main.py"):
                (panel_root / leaf).touch()
            raw = root / "display"
            raw.write_bytes(bytes(284 * 240 * 2))
            stack.enter_context(
                mock.patch.object(
                    appbase,
                    "_probe_screeninfo",
                    return_value=(284, 240, 16, 568),
                )
            )
            fb = stack.enter_context(appbase.FrameBuffer(str(raw), angle))
            ctx = appbase.AppContext(fb, None, {})
            guard = lifecycle.PanelGuard(panel_root, system=root)
            assert guard.current(force=True)
            stack.enter_context(
                mock.patch.object(lifecycle, "PanelGuard", return_value=guard)
            )
            if app == "clash-go":
                hold = mock.Mock()
                stack.enter_context(
                    mock.patch.object(lifecycle, "hold", return_value=hold)
                )

                def fetch(action, data):
                    if action == "uninstall":
                        hold.close.assert_called_once()
                    return {}

                stack.enter_context(
                    mock.patch.object(screen, "_fetch", side_effect=fetch)
                )
                ui = screen.Screen(ctx)
                draw = ui.tick
            else:
                ui = screen.Panel(ctx)
                draw = ui.draw
            stack.callback(ui.close)
            if mode in ("keep", "purge"):
                _success(ui, screen, app, mode == "purge")
            else:
                if mode == "admin":
                    receipt.unlink()
                    helper.unlink()
                elif mode == "missing":
                    (panel_root / "main.py").unlink()
                else:
                    panel_root.rename(root / "old")
                    panel_root.mkdir()
                    for leaf in ("app.json", "main.py"):
                        (panel_root / leaf).touch()
                guard._next = 0
            with mock.patch.object(
                ui, "_request", side_effect=AssertionError("post-removal poll")
            ):
                if draw(0) is not False:
                    raise AssertionError("successful removal did not exit SDK")
    print(app, "panel exit OK")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("app", choices=MODULES)
    verify(parser.parse_args().app)
