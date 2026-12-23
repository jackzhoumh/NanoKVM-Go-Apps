"""Regenerate Monitor menu cards from the real framebuffer and hit rectangles."""

from __future__ import annotations

import base64
import datetime as dt
import io
import re
import tempfile
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from unittest import mock

import appbase
from monitor import rules, screen
from PIL import Image
from shared import port_editor, web_access


@contextmanager
def simulator(angle: int = 0) -> Iterator[screen.Panel]:
    """Yields an isolated SDK panel with polling and all device I/O disabled."""
    with tempfile.NamedTemporaryFile() as fb:
        fb.truncate(284 * 240 * 2)
        with mock.patch.object(
            appbase, "_probe_screeninfo", return_value=(284, 240, 16, 568)
        ):
            display = appbase.FrameBuffer(fb.name, angle)
        try:
            with mock.patch.object(
                screen.Panel, "_poll", lambda self, dt: None
            ):
                panel = screen.Panel(appbase.AppContext(display, None, {}))
                try:
                    yield panel
                finally:
                    panel.close()
        finally:
            display.close()


def _card(panel, group, title, note, links):
    """Collects labels and real Rects in the cropped 270 × 240 coordinate space."""
    labels = []
    draw_text = panel._text

    def label(y, text, *args, **kwargs):
        # Search the operation name, never a clock value in a simulated view.
        labels.append(re.sub(r"\d{2}:\d{2}(?::\d{2})?", "示例时间", str(text)))
        draw_text(y, text, *args, **kwargs)

    with mock.patch.object(panel, "_text", label):
        panel.draw(0)
    panel.fb.flush()
    pixels = Path(panel.fb.device).read_bytes()
    img = Image.frombytes("RGB", (284, 240), pixels, "raw", "BGR;16")
    buf = io.BytesIO()
    img.crop((14, 0, 284, 240)).save(buf, "PNG")
    targets = []
    for rect, action in panel.buttons:
        if action not in links:
            continue
        x, y = rect.x - panel.area.x, rect.y - panel.area.y
        assert 0 <= x <= 270 - rect.w and 0 <= y <= 240 - rect.h
        targets.append([x, y, rect.w, rect.h, "monitor-" + links[action]])
    assert set(links) <= {a for _, a in panel.buttons}, (title, links)
    from _tools import gallery

    return {
        "group": group,
        "title": title,
        "note": note,
        "labels": labels,
        "targets": targets,
        "img": gallery.image(buf.getvalue()),
        "app": "monitor",
    }


def read_menu(path: Path) -> tuple[str, dict, str]:
    """Decodes shared screenshots, retaining original pixels."""
    from _tools import gallery

    return gallery.read(path)


def update_menu(path: Path, images: dict) -> None:
    """Updates only this application's SDK records."""
    from _tools import gallery

    gallery.replace_sdk(path, "monitor", images)


def cards():
    result = {}
    with simulator() as ui:
        ui.status = {
            "running": True,
            "recording": "",
            "backgroundEnabled": True,
            "autoStartEnabled": False,
            "storeDataEnabled": False,
            "windows": [],
            "deviceTime": dt.datetime(2100, 1, 1, 8).isoformat(),
            "devices": [
                dict(
                    rules.DEFAULT,
                    id="local",
                    quality="ok",
                    source="local",
                    metrics={"cpuPct": 27, "ramPct": 54, "diskPct": 32},
                ),
                dict(
                    rules.DEFAULT,
                    id="mobile",
                    name="Android",
                    quality="ok",
                    source="adb",
                    metrics={"cpuPct": 43, "ramPct": 51, "diskPct": 69},
                ),
            ],
            "storage": {
                "programBytes": 45056,
                "productBytes": 1920000,
                "logBytes": 8192,
                "freeBytes": 1024**3,
            },
            "urls": ["HTTPS 19374"],
            "shortcut": "/monitor/",
            "setup": {"missing": ["psutil"]},
            "startup": {
                "phase": "done",
                "items": {
                    "web": "verified",
                    "hardware": "verified",
                    "psutil": "missing",
                    "ssh": "deferred",
                },
            },
            "job": {},
        }
        ui.details = {
            "series": [
                [i, 18 + (i * 31 % 19) + (26 if i > 33 else 0), 55 + i % 5]
                for i in range(48)
            ],
            "latest": {
                "metrics": {
                    "CPU": "Cortex-A53",
                    "RAM": "512 MB",
                    "WLAN": "5 GHz",
                    "USB": "OK",
                }
            },
        }

        def add(view, title, links, key=None, page=0):
            ui.goto(view)
            ui.page = ui.nav.current.page = page
            result["monitor-" + (key or view)] = _card(
                ui, "监控", title, "模拟数据，仅演示触屏操作。", links
            )

        common = {
            "curve": "curve",
            "detail": "detail",
            "settings": "menu",
            "stop": "stop",
            "record": "record",
        }
        add("home", "本机资源", common | {"switch": "phone"})
        ui.index = 1
        add("home", "移动设备", common | {"switch": "home"}, "phone")
        add(
            "settings",
            "Monitor · 设置",
            {
                "set:runtime": "auto",
                "set:web": "web",
                "set:storage": "storage",
                "set:startup": "setup",
                "set:features": "features",
                "set:maintenance": "maintenance",
                "set:quit": "quit",
                "nav:back": "home",
            },
            "menu",
        )
        add(
            "features",
            "功能设置",
            {
                "timing": "timing",
                "invite": "pair",
                "timers": "timers",
                "nav:back": "menu",
            },
        )
        add(
            "maintenance",
            "应用维护",
            {"remove": "remove", "nav:back": "menu"},
        )
        ui.confirm = (
            "确认完全退出",
            "quit",
            ["跳过 30 秒等待与后台常驻", "立即封存记录并停服"],
            None,
        )
        add("confirm", "完全退出确认", {"nav:back": "menu", "confirm": "stopped"}, "quit")
        add(
            "timers",
            "录制计划",
            {
                "exit": "features",
                "duration": "duration",
                "add": "edit-time",
                "history": "timer-history",
            },
        )
        ui.editor.view = "history"
        start = dt.datetime(2100, 1, 1, 8)
        ui.status.update(
            unreadFailures=1,
            scheduleHistory=[
                dict(
                    state="missed",
                    mode="scheduled",
                    reason="offline",
                    count=1,
                    start=start.isoformat(),
                    end=(start + dt.timedelta(minutes=20)).isoformat(),
                )
            ],
        )
        add(
            "timers",
            "定时失败",
            {"list": "timers", "reviewAck": "timer-ack"},
            "timer-history",
        )
        ui.editor.view = "ack"
        add(
            "timers",
            "确认已读",
            {"history": "timer-history", "ack": "timers"},
            "timer-ack",
        )
        ui.status.update(
            unreadFailures=0,
            temporaryBackground=True,
            timerMode="countdown",
            timerEnd=(start + dt.timedelta(minutes=20)).isoformat(),
            remaining=600,
        )
        ui.editor.view = "current"
        add("timers", "临时后台", {"list": "timers"}, "timer-active")
        ui.status.update(temporaryBackground=False, remaining=0)
        ui.editor.view = "duration"
        add(
            "timers",
            "按时长录制",
            {"list": "timers", "begin": "timer-active"},
            "duration",
        )
        ui.editor.view = "edit"
        ui.editor.start = dt.datetime(2100, 1, 1, 8, 0)
        ui.editor.end = ui.editor.start + dt.timedelta(minutes=30)
        add(
            "timers",
            "设置预约",
            {"list": "timers", "save": "timers"},
            "edit-time",
        )
        ui.status["autoStartEnabled"] = True
        add(
            "runtime",
            "运行设置 · 自启开",
            {
                "ask:autoStartEnabled": "background",
                "ask:backgroundEnabled": "background",
                "nav:back": "menu",
            },
            "auto",
        )
        ui.status.update(autoStartEnabled=False, backgroundEnabled=False)
        add(
            "runtime",
            "运行设置 · 后台关",
            {
                "ask:autoStartEnabled": "auto",
                "ask:backgroundEnabled": "auto",
                "nav:back": "menu",
            },
            "background",
        )
        add("curve", "资源曲线", {"nav:back": "home"})
        add("timing", "采样时间", {"nav:back": "features"})
        add("detail", "详细配置", {"nav:back": "home"})
        access = web_access.Access("monitor-go")
        access.ready = True
        access.active = access.default
        ui.status["webAccess"] = access.state()
        add("web", "网页与指纹", {"nav:back": "menu", "port:open": "webport"})
        ui.port_editor = port_editor.Editor(ui.status)
        add("webport", "网页端口", {"port:返": "web"})
        add(
            "setup",
            "启动检查与依赖",
            {
                "nav:back": "menu",
                "review": "review",
                "startupRecheck": "setup",
                "startupDetail": "setup",
            },
        )
        ui.status["job"] = dict(
            stage="review",
            plan=dict(
                download=256 << 10,
                expanded=1 << 20,
                packages=[
                    dict(
                        name="python3-psutil",
                        direct=True,
                        origin="示例源",
                        version="示例版本",
                        download=256 << 10,
                        expanded=1 << 20,
                    )
                ],
            ),
        )
        ui.review_gate.reset()
        add(
            "setup",
            "补装预演",
            {
                "nav:prev": "package",
                "nav:next": "package",
                "cancel": "setup",
            },
            "review",
        )
        ui.review_gate.visit(0, 2)
        ui.review_gate.visit(1, 2)
        add(
            "setup",
            "软件包信息",
            {
                "nav:prev": "review",
                "nav:next": "review",
                "cancel": "setup",
            },
            "package",
            1,
        )
        ui.status["job"] = dict(
            stage="blocked", approval=True, reason="索引需要更新"
        )
        add(
            "setup",
            "更新索引入口",
            {
                "nav:back": "menu",
                "startupRecheck": "setup",
                "startupDetail": "setup",
            },
            "blocked",
        )
        ui.status["job"] = {}
        ui.code = "--------"
        ui.code_until = float("inf")
        add("pair", "浏览器配对", {"nav:back": "features"})
        add("storage", "存储日志", {"nav:back": "menu", "clearLogs": "logs"})
        add(
            "remove",
            "卸载应用",
            {"nav:back": "maintenance", "keep": "keep", "purge": "purge"},
        )
        ui.status.update(recording="demo", storeDataEnabled=True)
        add(
            "home",
            "记录进行中",
            {"settings": "menu", "finish": "finish", "stop": "stop"},
            "record",
        )
        for key, title, back, dest in (
            ("finish", "关闭存储并封存记录", "record", "home"),
            ("stop", "停止监控和记录", "home", "stopped"),
            ("logs", "永久清空日志", "storage", "storage"),
            ("keep", "保留配置并卸载", "remove", "done"),
            ("purge", "删除配置并卸载", "remove", "erase"),
            ("erase", "再次确认删除配置", "remove", "done"),
        ):
            ui.confirm = (title, key, [title], None)
            add("confirm", title, {"nav:back": back, "confirm": dest}, key)
        ui.status.update(recording="", running=False, storeDataEnabled=False)
        add("home", "已停止", {"start": "home", "settings": "menu"}, "stopped")
        ui.busy = True
        ui.sent = {"op": "remove"}
        add("remove", "卸载中，成功后自动退出", {}, "done")
    return result


if __name__ == "__main__":
    docs = Path(__file__).resolve().parents[2] / "docs" / "screenshots"
    images = cards()
    update_menu(docs / "touchscreen-menus.html", images)
    print(len(images), "screens")
