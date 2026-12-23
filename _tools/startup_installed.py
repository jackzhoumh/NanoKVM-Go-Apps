"""Observe a fresh Apps installation through a memory-backed SDK panel.

Run only after an authorized temporary installation on the verified Go+.
This opens the local panel and checks the actual service. It never pairs a
browser, imports a login, touches the real screen or claims an HTTP timing pass.
"""

from __future__ import annotations

import argparse
import inspect
import json
from pathlib import Path
import subprocess

from _tools import acceptance, ai_dashboard_benchmark, ai_dashboard_device
from _tools import startup_lab, startup_snapshot, startup_timing

# No network gateway, audio session or pre-existing subscription is activated.
APPS = ("dice-go", "pet-go", "monitor-go")


def check_baseline(baseline: dict, app: str) -> None:
    """Require an empty, audited initial application scope."""
    if app not in APPS:
        raise ValueError("不支持此应用")
    row = baseline["apps"][app]
    if (
        row["retained"]["present"] is not False
        or row["remainingResources"] != {}
        or row["stableProcesses"] != 0
        or row["unverified"] != []
    ):
        raise ValueError("仅支持本轮临装前无历史和活动资源的应用")


def _panel(app, lab, snapshot, video):
    import importlib
    import os
    from pathlib import Path
    import sys
    import tempfile
    import time

    root = Path("/kvmcomm/apps") / app
    if (
        root.resolve() != root
        or snapshot._service(app)["ActiveState"] != "inactive"
        or os.path.lexists("/run/" + app + "/panel.sock")
    ):
        raise RuntimeError("service already started")
    source = video._video()
    initial = previous = video.startup_counters(False)
    minimum = video._mem()["MemAvailable"]
    video._guard_memory(minimum)
    started = advanced = time.monotonic()
    sys.path[:0] = [str(root), str(root.parent)]
    from shared import early

    early.begin(str(root / "main.py"), app)
    import appbase

    name = lab.MODULES[app]
    screen = importlib.import_module(name + ".screen")
    samples = 0
    elapsed = 0
    marks = {}
    # The SDK opens a nameless temporary framebuffer, never /dev/fb*.
    with tempfile.TemporaryFile(dir="/dev/shm") as raw:
        raw.truncate(284 * 240 * 2)
        appbase._probe_screeninfo = lambda fd: (284, 240, 16, 568)
        with appbase.FrameBuffer(f"/proc/self/fd/{raw.fileno()}", 0) as fb:
            ui = screen.Panel(appbase.AppContext(fb, None, {}))
            try:
                while time.monotonic() - started < 180:
                    now = time.monotonic()
                    minimum = min(minimum, video._mem()["MemAvailable"])
                    video._guard_memory(minimum)
                    video._check_source(source)
                    current = video.startup_counters(False, previous)
                    samples += 1
                    if current[0] > previous[0]:
                        advanced = now
                    if now - advanced > 3:
                        raise RuntimeError("no input")
                    previous = current
                    dt = now - started - elapsed
                    elapsed += dt
                    if ui.draw(min(dt, 0.25)) is False:
                        raise RuntimeError("panel exited")
                    fb.flush()
                    state = ui.status
                    checks = state.get("startup", {})
                    if checks.get("phase") in ("failed", "timeout"):
                        raise RuntimeError("live check failed")
                    if "core" not in marks and lab._usable(name, state):
                        box = next(
                            rect for rect, action in ui.buttons
                            if action == "settings"
                        )
                        raw.seek(0)
                        before = raw.read()
                        tap = time.monotonic()
                        ui.tap(box.cx, box.cy)
                        ui.draw(0.05)
                        fb.flush()
                        marks["tap"] = round((time.monotonic() - tap) * 1000, 3)
                        raw.seek(0)
                        if ui.view != "settings" or raw.read() == before:
                            raise RuntimeError("no response")
                        marks["core"] = round((time.monotonic() - started) * 1000, 3)
                    if (
                        "core" in marks and checks.get("phase") == "done"
                        and state.get("webAccess", {}).get("activePort")
                        and lab.business_ready(name, state)
                    ):
                        if current[0] == initial[0]:
                            continue
                        marks["observed"] = round((time.monotonic() - started) * 1000, 3)
                        result = snapshot.observe(app)
                        final = video.startup_counters(False, previous)
                        return dict(
                            service=result, ms=marks,
                            video=dict(active=False, vin=final[0] - initial[0],
                                       encoded=final[1] - initial[1],
                                       lost=final[2] - initial[2],
                                       jpeg=final[3] - initial[3]),
                            minFreeKiB=minimum, samples=samples,
                            items=checks["items"], selected=lab.selected_checks(name, state),
                        )
                    time.sleep(0.15)
                raise TimeoutError("no business state")
            finally:
                ui.close()


def complete(app: str, result: dict) -> bool:
    """Check functionality and input. No authenticated-web deadline here."""
    service = result.get("service", {})
    return (
        app in APPS
        and startup_timing.video_group(result.get("video")) == "off"
        and result.get("minFreeKiB", 0) >= 65536
        and result.get("samples", 0) > 0
        and 0 < result.get("ms", {}).get("tap", 0) <= 500
        and 0 < result["ms"].get("core", 0) <= result["ms"].get("observed", 0)
        and service.get("active") is True
        and service.get("panelOpen") is True
        and service.get("webPublished") is True
        and service.get("stage") == "done"
        and service.get("restarts") == 0
        and startup_timing.checked(app, result.get("items"), result.get("selected"))
    )


def collect(args: argparse.Namespace) -> dict:
    """Check the approved archive, execute the panel and return counts only."""
    check_baseline(json.loads(args.baseline.read_bytes()), args.app)
    installed = acceptance.inspect(args)
    if not installed["complete"]:
        raise ValueError("原厂安装未通过逐文件回读")
    acceptance.preflight(args, startup_off=True)
    code = "import json,types\n"
    for name, module in (("lab", startup_lab), ("snapshot", startup_snapshot),
                         ("video", ai_dashboard_device)):
        code += f"{name}=types.ModuleType('{name}')\n"
        code += f"{name}.__file__='/lab/{name}.py'\n"
        code += f"exec({Path(module.__file__).read_bytes()!r},{name}.__dict__)\n"
    code += inspect.getsource(_panel)
    code += f"print(json.dumps(_panel({args.app!r},lab,snapshot,video)))\n"
    remote = ai_dashboard_benchmark._ssh(args, ["python3", "-I", "-B", "-"])
    proc = subprocess.run(
        remote, input=code.encode(), capture_output=True, timeout=225
    )
    if proc.returncode:
        # Do not copy a traceback containing private application state.
        raise RuntimeError("实装诊断未完成，保留设备现场核验")
    observation = json.loads(proc.stdout)
    return dict(
        observation, app=args.app, archive=installed["archive"],
        scope="installedPanel", authenticatedWeb=False,
        functionalPassed=complete(args.app, observation),
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("app", choices=APPS)
    parser.add_argument("--target", required=True)
    parser.add_argument("--socket", type=Path, required=True)
    parser.add_argument("--baseline", type=Path, required=True)
    receipt = collect(parser.parse_args())
    print(json.dumps(receipt, allow_nan=False))
    if not receipt["functionalPassed"]:
        raise SystemExit(1)
