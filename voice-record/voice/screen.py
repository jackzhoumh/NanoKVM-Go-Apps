"""Small RGB565 interface. The worker never accesses the framebuffer."""

from __future__ import annotations

import http.client
import json
import subprocess
import time
from concurrent import futures
from copy import deepcopy
from pathlib import Path

import appbase
from shared import lifecycle, port_editor, quota, startup, touch_ui

from . import firmware, routing

INK = appbase.rgb565(22, 52, 80)
SLATE = appbase.rgb565(76, 99, 121)
TEAL = appbase.rgb565(7, 125, 113)
BLUE = appbase.rgb565(54, 108, 184)
RED = appbase.rgb565(197, 43, 62)
LIGHT = appbase.rgb565(224, 235, 241)
WHITE = appbase.WHITE
STATES = {
    "disabled": "未开启",
    "initialize": "请登录网页首次授权",
    "offline": "连接中断",
    "connecting": "连接中",
    "unauthorized": "授权失效",
    "unsupported": "固件不兼容",
    "ready": "已连接",
    "checking": "检测中",
    "missing": "后台未启动",
}
PHASES = {
    "idle": "待机",
    "preparing": "预检中",
    "starting": "等待音频",
    "recording": "录音中",
    "saving": "保存中",
    "reconnecting": "重连中",
}
ISSUES = {
    "space": "可用空间不足",
    "write": "文件写入失败",
    "quota": "录音额度不足，请清理",
    "encode": "编码失败",
    "partial": "部分格式失败",
    "sourceLost": "音频中断超时",
    "overload": "设备繁忙",
    "refused": "操作失败",
    "disabled": "服务已关闭",
    "unauthorized": "授权失效",
    "initialize": "请登录网页",
}
MODES = {
    "stereo": "按来源分声道",
    "mix": "立体声混音",
    "dual": "按来源独立文件",
}
OPTIONS = {
    "mode": list(MODES),
    "minutes": [0, 10, 30, 60],
}
ASSETS = Path(__file__).resolve().parents[1] / "assets"

INSTALL_ERRORS = {
    "index": "请先刷新软件源索引",
    "noCandidate": "软件源无候选版本",
    "incompatible": "软件包版本不兼容",
    "protected": "系统禁止写入 pip",
    "wheel": "无可核验的兼容包",
    "broken": "已有组件加载异常",
    "timeout": "检查超时 请重试",
    "changes": "涉及升级或移除",
    "shadow": "可能覆盖已有组件",
    "changed": "方案已变化请重查",
    "unknown": "无法核验方案",
    "audit": "请检查系统包状态",
    "command": "请检查网络及包管理",
    "interrupted": "上次操作中断",
    "pipUnavailable": "系统缺少 pip",
    "aptAvailable": "请重新检查 APT",
    "space": "可用空间不足",
    "unavailable": "请核对权限和服务",
    "codec": "音频编解码失败",
    "rtc": "音轨自检失败",
    "tls": "网页服务自检失败",
}
STEPS = {
    "testing": "正在检测运行库",
    "refreshing": "正在刷新软件源",
    "installing": "正在安装运行库",
    "fetching": "正在核验 wheel",
    "resolving": "正在预演 APT",
}
MARKS = {
    "+": (0, 8, 8, 62, 8, 8, 0, 0),
    ">": (0, 4, 8, 16, 32, 16, 8, 4),
    "_": (0, 0, 0, 0, 0, 0, 0, 127),
    "~": (0, 0, 0, 38, 25, 0, 0, 0),
}
URL_LETTERS = {
    "c": (0, 0, 14, 1, 1, 1, 14, 0),
    "d": (16, 16, 30, 17, 17, 17, 30, 0),
    "e": (0, 0, 14, 17, 31, 1, 14, 0),
    "h": (1, 1, 13, 19, 17, 17, 17, 0),
    "o": (0, 0, 14, 17, 17, 17, 14, 0),
    "p": (0, 0, 15, 17, 17, 15, 1, 1),
    "r": (0, 0, 13, 19, 1, 1, 1, 0),
    "s": (0, 0, 30, 1, 14, 16, 15, 0),
    "t": (2, 2, 15, 2, 2, 2, 12, 0),
}


def _web_route(port=None) -> str:
    from shared import shortcut
    from . import install

    entry = shortcut.Shortcut(install.LAYOUT, port)
    if entry.available(Path("/") / install.RECEIPT, install.PACKAGE):
        return entry.route
    return ""


def _size(value: int) -> str:
    if value < 1024**2:
        return f"{value / 1024:.1f} KiB"
    return f"{value / 1024**2:.1f} MiB"


def visible(ctx: appbase.AppContext) -> appbase.Rect:
    """Derives the visible rectangle in already rotated logical coordinates."""
    return touch_ui.visible_area(
        ctx.width, ctx.height, ctx.fb.rotate, getattr(ctx.fb, "phys_w", 284)
    )


def _request(req: dict) -> dict:
    try:
        if req["op"] == "enable":
            if not firmware.native()["enabled"]:
                firmware.native(enable=True)
            req = {"op": "retry"}
        command = {"op": "status"} if req["op"] == "setup" else req
        response = firmware.dispatch(
            firmware.PANEL, command, timeout=14 if req["op"] == "webport" else 2
        )
        if req["op"] == "quit":
            return response
        if req["op"] in ("storage", "clearlogs") and not response.get("mcp"):
            extra = response
            response = firmware.dispatch(
                firmware.PANEL, {"op": "status"}, timeout=2
            )
            if req["op"] == "clearlogs":
                response["clearedBytes"] = extra["freedBytes"]
                extra = extra["storage"]
            response["storage"] = extra | response.get("storage", {})
        if response.get("setup"):
            from . import setup

            response["job"] = setup.panel_state(response["setup"], req)
        return response
    except (ValueError, KeyError, OSError, http.client.HTTPException):
        return {"mcp": "missing", "error": "refused", "id": ""}


def _remove(purge: bool) -> bool:
    """Calls the fixed local entry independently of the stopped recorder."""
    try:
        result = subprocess.run(
            [
                "/usr/bin/python3",
                "-I",
                "-B",
                "/etc/voice-record/remove.py",
                "remove",
                "--purge-confirmed" if purge else "--keep",
            ],
            env={"PATH": "/usr/sbin:/usr/bin:/sbin:/bin"},
            cwd="/",
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=600,
            check=False,
        )
        return result.returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


class Panel:
    """Tracks the current view, nav history and a single nonblocking IPC call."""

    @property
    def editor(self):
        """Load the calendar editor only when its view is requested."""
        from shared import schedule

        if not hasattr(self, "_editor"):
            self._editor = schedule.Editor()
        return self._editor

    def __init__(self, ctx: appbase.AppContext) -> None:
        self.ctx = ctx
        self.vp = touch_ui.Viewport.from_context(ctx)
        self.area = self.vp.area
        self.hitmap = touch_ui.HitMap()
        self.targets: list[tuple[appbase.Rect, str]] = []
        self.nav = touch_ui.NavStack("home")
        self.review_gate = touch_ui.ReviewGate()
        self.check_index = -1
        self.guard = lifecycle.PanelGuard(Path(__file__).absolute().parents[1])
        self.fb = ctx.fb
        self.glyphs = json.loads((ASSETS / "glyphs.json").read_bytes())
        self.status: dict = {"mcp": "checking", "id": ""}
        self.pool = futures.ThreadPoolExecutor(max_workers=1)
        self.pending = None
        self.connection = None
        self.closed = False
        self.quitted = False
        self.web_task = None
        self.port_saving = False
        self.removing = None
        self.queued: dict | None = None
        self.refresh = 0.0
        self.scan = 0.0
        self.page = "home"
        self.warning = ""
        self.until = 0.0
        self.current = 0
        self.sheet = 0
        self.confirm = ""
        self.confirm_payload: dict | None = None
        self.inventory = False
        self.port_editor: port_editor.Editor | None = None
        self._home_key = None
        self._last_second = None
        self._peaks: dict = {}

    def _clear_hits(self) -> None:
        self.hitmap.clear()
        self.targets = []

    def _enter(self, name: str, *, page: int = 0) -> None:
        self._clear_hits()
        self.nav.push(name, page=page)
        self.page = name
        self.review_gate.reset()
        self._home_key = None

    def _go_back(self) -> None:
        self._clear_hits()
        if self.page in ("remove-keep", "remove-purge", "remove-again"):
            self.page = "remove"
            self.review_gate.reset()
            self._home_key = None
            return
        if self.page == "confirm":
            self.confirm_payload = None
        entry = self.nav.pop("home")
        self.page = entry.screen
        self.review_gate.reset()
        self._home_key = None

    def close(self) -> None:
        """Releases the panel's worker only, never the background recorder."""
        if self.closed:
            return
        self.closed = True
        if (
            not self.quitted
            and self.queued
            and self.queued["op"] in ("runtime", "webport")
        ):
            self.pool.submit(self._request, self.queued)
        self.pool.submit(self._release)
        self.pool.submit(self.guard.close)
        self.pool.shutdown(wait=False)

    def _release(self) -> None:
        if self.connection:
            self.connection.close()
            self.connection = None

    def _uninstall_task(self, purge: bool) -> bool:
        self._release()
        return self.guard.current(force=True) and _remove(purge)

    def _request(self, req: dict) -> dict:
        if self.quitted or not self.guard.current(force=True):
            return {"quit": True} if self.quitted else {"error": "refused"}
        if self.connection is not None:
            state = lifecycle.hold_poll(self.connection)
            if state == "quit":
                self.quitted = True
                self._release()
                return {"quit": True}
            if state == "closed":
                self._release()
        if self.connection is None:
            if self.quitted:
                return {"quit": True}

            def start():
                subprocess.run(
                    [
                        "/usr/bin/python3",
                        "-I",
                        "-B",
                        "/etc/voice-record/remove.py",
                        "start",
                    ],
                    check=True,
                    timeout=45,
                    cwd="/",
                    env={},
                    stdin=subprocess.DEVNULL,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                )

            try:
                self.connection = lifecycle.connect_panel(
                    lambda: lifecycle.hold(firmware.PANEL),
                    start,
                    lambda: (
                        self.closed or self.quitted or not self.guard.current()
                    ),
                    guard=self.guard,
                )
            except (OSError, subprocess.SubprocessError):
                return {"error": "refused"}
        if self.quitted or not self.guard.current(force=True):
            self._release()
            return {"quit": True} if self.quitted else {"error": "refused"}
        reply = _request(req)
        if req.get("op") == "quit" and reply.get("accepted"):
            self.quitted = True
            self._release()
            return {"quit": True}
        return reply

    def _poll(self, elapsed: float) -> None:
        if self.pending and self.pending.done():
            status = self.pending.result()
            if status.get("quit"):
                self.quitted = True
                self.page = "exit"
                self.queued = None
                self.pending = None
                self._clear_hits()
                return
            if self.port_saving:
                self.port_saving = False
                if self.port_editor:
                    self.port_editor.result(status)
                if "webAccess" in status:
                    self.status["webAccess"] = status["webAccess"]
                self.pending = None
                self.refresh = 0
                return
            if status.get("mcp") not in STATES or (
                status.get("mcp") == "missing" and not status.get("setup")
            ):
                status = {"mcp": "missing", "id": "", "error": "refused"}
                self.queued = None
                self.confirm = ""
                if self.page not in (
                    "settings",
                    "set_maintenance",
                    "remove",
                    "remove-keep",
                    "remove-purge",
                    "remove-again",
                    "set_quit",
                    "confirm",
                ):
                    self.nav.reset("home")
                    self.page = "home"
                    self._clear_hits()
                self.refresh = 0.5
            if self.status.get("job") != status.get("job"):
                self.sheet = 0
                self.confirm = ""
                self.inventory = False
                self.review_gate.reset()
                if status.get("job"):
                    self.nav.reset("home")
                    self.page = "home"
            if self.page in ("channels", "preview") and not status.get("plan"):
                self._go_back()
            if status.get("setup") and "storage" not in status:
                status["storage"] = self.status.get("storage", {})
            if status.get("scheduleNotice") and status.get(
                "scheduleNotice"
            ) != self.status.get("scheduleNotice"):
                self.warning = status["scheduleNotice"][:13]
                self.until = time.monotonic() + 3
            self.status = status
            if "clearedBytes" in status:
                self.warning = "已释放 " + _size(status["clearedBytes"])
                self.until = time.monotonic() + 4
            if self.status.get("error") == "refused":
                self.warning = "操作失败"
                self.until = time.monotonic() + 2
            self.pending = None
        if self.quitted:
            return
        self.scan -= elapsed
        self.refresh -= elapsed
        if self.pending is None and (
            self.queued or self.refresh <= 0 or self.scan <= 0
        ):
            req = self.queued or {"op": "status"}
            if self.page == "timers" and self.editor.view == "history":
                if req["op"] == "status":
                    req["timerHistory"] = True
            if not self.queued and self.status.get("mcp") and self.scan <= 0:
                req = {"op": "storage"}
                self.scan = quota.INTERVAL
            self.queued = None
            self.port_saving = req["op"] == "webport"
            self.pending = self.pool.submit(self._request, req)
            self.refresh = 0.22 if self.status.get("id") else 0.5

    def _text(
        self, cx: int, y: int, value: str, color: int = INK, scale: int = 1
    ) -> None:
        letters = URL_LETTERS if value.startswith("https://") else {}
        width = sum(
            16 if ch in self.glyphs else 6 if ch in letters else 8 * scale
            for ch in value
        )
        x = cx - width // 2
        for ch in value:
            if ch in self.glyphs or ch in MARKS or ch in letters:
                bitmap = self.glyphs.get(ch) or letters.get(ch) or MARKS[ch]
                w = len(bitmap)
                for row, bits in enumerate(bitmap):
                    while bits:
                        column = (bits & -bits).bit_length() - 1
                        self.fb.put_pixel(
                            x + column, y - w // 2 + row, color
                        )
                        bits &= bits - 1
                x += 6 if ch in letters else w
            else:
                self.fb.draw_text(x, y - 4 * scale, ch, color, scale)
                x += 8 * scale

    def _draw_row(
        self,
        y_offset: int,
        items: list[tuple[str, str]],
        *,
        kind: str = "normal",
        style: str = "normal",
        enabled: bool = True,
    ) -> None:
        if not items:
            return
        rects = touch_ui.row_rects(self.vp, y_offset, len(items), kind=kind)
        for idx, (rect, (label, op)) in enumerate(
            zip(rects, items, strict=True)
        ):
            if not enabled:
                bg, fg = LIGHT, SLATE
            elif style == "danger":
                bg, fg = RED, WHITE
            elif style == "nav":
                bg, fg = (TEAL if len(items) == 1 or idx == 1 else BLUE), WHITE
            elif style == "action":
                bg, fg = (RED if "确认" in label or "删" in label else TEAL if idx == len(items) - 1 else INK), WHITE
            else:
                bg, fg = (TEAL if idx % 2 else BLUE), WHITE
            self.fb.fill_rect(rect.x, rect.y, rect.w, rect.h, bg)
            self._text(rect.cx, rect.cy, label, fg)
            if enabled:
                self.hitmap.add(rect, op, label=label, kind=kind)
                self.targets.append((rect, op))

    def _draw_nav(self, total: int, *, back_op: str = "nav:back") -> None:
        self._draw_row(
            touch_ui.NAV_Y,
            touch_ui.Pager.nav_row(total, back_action=back_op),
            style="nav",
        )

    def _header(self, title: str, color: int = INK) -> None:
        if time.monotonic() < self.until and self.warning:
            title, color = self.warning, RED
        self._text(self.vp.cx, self.vp.y(10), title, color)

    # ------------------------------------------------------------------
    # Home & dynamic meters (preserved incremental redraws)
    # ------------------------------------------------------------------
    def _static_home(self) -> tuple:
        s = self.status
        inputs = s.get("inputs", {})
        usage = s.get("storage", {})
        sources = tuple(
            (
                k,
                v.get("actual"),
                v.get("conversion"),
                v.get("online"),
                v.get("armed"),
            )
            for k, v in inputs.items()
        )
        return (
            s["mcp"],
            self.guard.progress,
            s.get("id"),
            s.get("phase"),
            s.get("remaining"),
            s.get("unreadFailures"),
            s.get("temporaryBackground"),
            s.get("settings"),
            s.get("plan"),
            s.get("formats"),
            s.get("ratePending"),
            s.get("failedFormats"),
            s.get("spaceReady"),
            usage.get("productLow"),
            s.get("error"),
            usage.get("unknown"),
            usage.get("programFull"),
            usage.get("warning"),
            sources,
            round(usage.get("writableBytes", 0) / (1 << 30), 1),
            self.warning if time.monotonic() < self.until else "",
        )

    def _dynamic(self) -> None:
        s, a = self.status, self.area
        y = self.vp.top
        sec = s.get("ticks", 0) // 50
        if sec != self._last_second:
            clock = f"{sec // 3600:02}:{sec // 60 % 60:02}:{sec % 60:02}"
            self.fb.fill_rect(a.x, y + 24, a.w, 22, WHITE)
            self._text(a.cx, y + 35, clock, INK, 2)
            self._last_second = sec
        for i, src in enumerate(s.get("plan", {}).get("sources", [])):
            data = s.get("inputs", {}).get(src["id"], {})
            peaks = tuple(data.get("levels") or [0])
            if peaks == self._peaks.get(i):
                continue
            self._peaks[i] = peaks
            line = y + 58 + i * 17
            length = a.w - 130
            self.fb.fill_rect(a.x + 120, line - 4, length, 9, WHITE)
            for j, level in enumerate(peaks):
                yy = line - 4 + j * 5
                self.fb.fill_rect(a.x + 120, yy, length, 4, LIGHT)
                if level:
                    self.fb.fill_rect(
                        a.x + 120,
                        yy,
                        length * level // 100,
                        4,
                        TEAL if i == 0 else BLUE,
                    )

    def _home(self) -> None:
        s, a = self.status, self.area
        y = self.vp.top
        active = bool(s.get("id"))
        state = s["mcp"]
        self._text(
            a.x + 93,
            y + 10,
            "MCP " + STATES[state],
            TEAL if state == "ready" else SLATE,
        )
        self._text(
            a.x + a.w - 39,
            y + 10,
            PHASES[s.get("phase", "idle")],
            RED if active else INK,
        )
        self._dynamic()
        inputs = s.get("inputs", {})
        sources = s.get("plan", {}).get("sources", [])
        for i, src in enumerate(sources):
            name = src["id"]
            data = inputs.get(name, {})
            col = TEAL if i == 0 else BLUE
            line = y + 58 + i * 17
            label = "播放" if not i else "麦" + name[-1]
            info = (
                "在线"
                if data.get("online")
                else ("待命" if data.get("armed") else "空闲")
            )
            if data.get("conversion"):
                info = "复制" if data["conversion"] == "duplicate" else "合并"
            self._text(a.x + 22, line, label)
            self._text(
                a.x + 58, line, info, col if data.get("online") else SLATE
            )
            self._text(
                a.x + 97,
                line,
                f"{data.get('actual') or '-'} / {src['width']}",
                SLATE,
            )
        opts = s.get("settings", {})
        fmt = opts.get("format", "").upper()
        if opts.get("secondary"):
            fmt += "+" + opts["secondary"].upper()
        issue = ISSUES.get(s.get("error"))
        usage = s.get("storage", {})
        if not active and not s.get("spaceReady", True):
            issue = ISSUES["quota" if usage.get("productLow") else "space"]
        if usage.get("unknown"):
            issue = "存储用量未知"
        elif usage.get("programFull"):
            issue = "程序存储已满"
        elif usage.get("warning") and not issue:
            issue = "程序超 128 MiB"
        if s.get("failedFormats"):
            issue = "编码失败 " + ",".join(s["failedFormats"]).upper()
        if time.monotonic() < self.until:
            issue = self.warning
        count = len(s.get("plan", {}).get("outputs", []))
        available = usage.get("writableBytes", 0) / (1 << 30)
        label = f"{fmt} {count}份 可录 {available:.1f} GiB"
        if self.guard.progress and not active:
            label = self.guard.progress
        if active and s.get("remaining"):
            mode = "倒计时" if s.get("timerMode") == "countdown" else "预约"
            label = f"{mode} {s['remaining']} 秒 临时后台"
        elif not active and s.get("unreadFailures"):
            label = "定时失败 请查记录"
        color = (
            appbase.rgb565(160, 96, 0)
            if issue == "程序超 128 MiB"
            else RED
        )
        self._text(a.cx, y + 134, issue or label, color if issue else SLATE)
        if active:
            self._draw_row(
                152,
                [("停止并保存", "stop")],
                style="danger",
                enabled=s["phase"] != "saving",
            )
        elif state == "disabled":
            self._draw_row(152, [("一键开启 MCP", "enable")], style="action")
        elif state == "initialize":
            self._draw_row(152, [("网页首次授权", "open:web")], style="action")
        elif state == "ready":
            valid = opts.get("format") in s["formats"] and not s.get(
                "plan", {}
            ).get("unavailable")
            self._draw_row(
                152,
                [
                    (
                        "开始录音"
                        if valid
                        else (
                            "采样率检测中"
                            if s.get("ratePending")
                            else "请更换格式"
                        ),
                        "start" if valid else "open:options",
                    )
                ],
                style="danger" if valid else "normal",
                enabled=not valid or s.get("spaceReady", True),
            )
        else:
            self._draw_row(152, [("重新检测", "retry")])
        # Bottom-right is fixed to "设置"
        self._draw_row(
            touch_ui.NAV_Y,
            [
                ("计划", "open:timers"),
                ("声道", "open:channels"),
                ("设置", "open:settings"),
            ],
            style="nav",
        )

    # ------------------------------------------------------------------
    # Unified Settings Home + 6 Groups + Complete Quit
    # ------------------------------------------------------------------
    def _draw_settings(self) -> None:
        self._header("录音 · 设置")
        for y, items, style in touch_ui.settings_home_rows():
            self._draw_row(y, items, style=style)

    def _draw_set_runtime(self) -> None:
        self._header("运行设置")
        auto_on = bool(self.status.get("autoStartEnabled", False))
        bg_on = bool(self.status.get("backgroundEnabled", True))
        web_n = self.status.get("webClients", 0)
        self._text(self.vp.cx, self.vp.y(32), f"在线网页 {web_n} 个", SLATE)
        self._text(
            self.vp.cx, self.vp.y(50), "关后台无触屏 30 秒停服", SLATE
        )
        self._draw_row(
            64,
            [("开机自启 " + ("开" if auto_on else "关"), "ask:autoStartEnabled")],
        )
        self._draw_row(
            108,
            [("后台运行 " + ("开" if bg_on else "关"), "ask:backgroundEnabled")],
        )
        self._draw_nav(1)

    def _draw_web(self) -> None:
        route = ""
        checking = self.web_task and not self.web_task.done()
        if self.web_task and not checking:
            route = self.web_task.result()
        rows = []
        for url in self.status.get("urls", []):
            rows.append((url, BLUE))
            if route:
                rows.append((url.rsplit(":", 1)[0] + route, TEAL))
        if rows and not route:
            rows.append(("检测中" if checking else "入口不可用 请用端口直连", SLATE))
        if self.status.get("webError"):
            busy = self.status["webError"] == "port"
            rows.append(("端口占用" if busy else "网络异常", RED))
        if not rows:
            rows.append(("等待可用网络", SLATE))
        digest = self.status.get("fingerprint", "")
        if digest:
            rows.append(("指纹 " + digest[:16], SLATE))
            rows.append((digest[16:32], SLATE))
        visible_rows, page, total = touch_ui.Pager.slice_items(
            rows, self.nav.current.page, 4
        )
        self.nav.current.page = page
        self._header(touch_ui.Pager.header("网页访问", page, total))
        for idx, (val, col) in enumerate(visible_rows):
            self._text(self.vp.cx, self.vp.y(32 + idx * 24), val, col)
        if self.status.get("webAccess"):
            self._draw_row(
                touch_ui.ACTION_Y,
                [(port_editor.caption(self.status), "port:open")],
                style="action",
            )
        else:
            self._text(self.vp.cx, self.vp.y(168), "使用原厂账号登录", TEAL)
        self._draw_nav(total)

    def _draw_webport(self) -> None:
        if not self.port_editor:
            self.port_editor = port_editor.Editor(self.status)
        lines, rows = self.port_editor.layout(self.status)
        for idx, (y, content) in enumerate(lines):
            self._text(
                self.vp.cx, self.vp.y(y + 8), content, TEAL if idx == 0 else INK
            )
        for y, kind, pairs in rows:
            self._draw_row(
                y,
                pairs,
                kind=kind,
                style="nav" if kind == "normal" and y >= 160 else "normal",
            )

    def _draw_storage(self) -> None:
        usage = self.status.get("storage", {})
        self._header("存储日志")
        cx = self.vp.cx
        for i, (key, caption, scale, unit) in enumerate(
            (("program", "程序", 1 << 20, "MiB"), ("product", "产物", 1 << 30, "GiB"))
        ):
            value = usage.get(key + "Bytes")
            limit = usage.get(key + "Limit", 0) // scale
            amount = "未知" if value is None else f"{value / scale:.2f}/{limit} {unit}"
            y = self.vp.y(32 + i * 36)
            full = usage.get(key + "Full")
            warn = key == "program" and usage.get("warning")
            color = RED if full else appbase.rgb565(160, 96, 0) if warn else TEAL
            self._text(cx, y, caption + " " + amount, color)
            self.fb.fill_rect(cx - 80, y + 12, 160, 5, LIGHT)
            width = min(160, int(1.6 * (usage.get(key + "Percent") or 0)))
            if width:
                self.fb.fill_rect(cx - 80, y + 12, width, 5, color)
        logs = usage.get("logBytes")
        amount = "未知" if logs is None else _size(logs)
        self._text(
            cx,
            self.vp.y(106),
            f"日志 {amount} {usage.get('logFiles') or 0} 份",
        )
        self._text(
            cx,
            self.vp.y(126),
            f"系统可用 {(usage.get('freeBytes') or 0) / (1 << 30):.2f} GiB",
            SLATE,
        )
        self._draw_row(
            touch_ui.ACTION_Y, [("清空日志", "ask:clearlogs")], style="danger"
        )
        self._draw_nav(1)

    def _draw_set_startup(self) -> None:
        report = self.status.get("startup", {})
        items = report.get("items", {})
        lines = [startup.caption(report)] if report else ["暂无启动检查缓存"]
        lines.extend(startup.detail(report, i) for i in range(len(items)))
        chunk, page, total = touch_ui.Pager.slice_items(
            lines, self.nav.current.page, 5
        )
        self.nav.current.page = page
        self._header(touch_ui.Pager.header("启动检查", page, total))
        for idx, line in enumerate(chunk):
            self._text(self.vp.cx, self.vp.y(32 + idx * 22), line, INK)
        self._draw_row(
            touch_ui.ACTION_Y, [("强制复检", "startupRecheck")], style="action"
        )
        self._draw_nav(total)

    def _draw_set_features(self) -> None:
        self._header("功能设置")
        self._draw_row(
            64,
            [("录音参数", "open:options"), ("声道路由", "open:channels")],
        )
        self._draw_row(
            108,
            [("输出预览", "open:preview"), ("录制计划", "open:timers")],
        )
        self._draw_nav(1)

    def _draw_set_maintenance(self) -> None:
        self._header("应用维护")
        self._text(self.vp.cx, self.vp.y(38), "卸载保留全部历史录音", SLATE)
        self._draw_row(108, [("卸载应用", "open:remove")], style="danger")
        self._draw_nav(1)

    def _draw_confirm(self) -> None:
        spec = self.confirm_payload or {
            "title": "确认操作",
            "lines": [],
            "confirm_label": "确认",
            "op": "nav:back",
            "danger": False,
        }
        chunk, page, total = touch_ui.Pager.slice_items(
            spec["lines"], self.nav.current.page, 5
        )
        self.nav.current.page = page
        self._header(touch_ui.Pager.header(spec["title"], page, total))
        for idx, line in enumerate(chunk):
            self._text(self.vp.cx, self.vp.y(32 + idx * 22), line, INK)
        self._draw_row(
            touch_ui.ACTION_Y,
            [(spec["confirm_label"], spec["op"])],
            style="danger" if spec.get("danger") else "action",
        )
        self._draw_nav(total)

    def _draw_uninstall(self) -> None:
        cx = self.vp.cx
        self._header("卸载应用")
        if self.page == "remove-failed":
            self._text(cx, self.vp.y(64), "清理未完成", RED)
            self._text(cx, self.vp.y(96), "请核对补装与资源归属", SLATE)
            self._draw_row(touch_ui.ACTION_Y, [("重试", "open:remove")], style="action")
            self._draw_nav(1)
            return
        self._text(cx, self.vp.y(32), "停止录音并保留全部录音", TEAL)
        self._text(cx, self.vp.y(52), "清除日志证书与服务", INK)
        self._text(cx, self.vp.y(72), "退出后在原厂移除应用", SLATE)
        if self.page == "removing":
            self._text(cx, self.vp.y(124), "正在清理 请勿断电", RED)
            return
        if self.page == "remove":
            self._draw_row(108, [("保留配置卸载", "remove-keep")])
            self._draw_row(152, [("删除配置卸载", "remove-purge")], style="danger")
            self._draw_nav(1)
            return
        label = {
            "remove-keep": "保留录音设置",
            "remove-purge": "删除录音设置",
            "remove-again": "再次确认删除设置",
        }[self.page]
        self._text(cx, self.vp.y(112), label, RED)
        self._draw_row(
            touch_ui.ACTION_Y,
            [("确认", "remove-ok")],
            style="danger" if "purge" in self.page or "again" in self.page else "action",
        )
        self._draw_nav(1)

    def _draw_options(self) -> None:
        s = self.status
        cfg = s.get("settings")
        title = "录音参数" if not s.get("id") else "录音参数已锁定"
        if s.get("ratePending"):
            title = "采样率检测中"
        elif s.get("plan", {}).get("unavailable"):
            title = "请更换采样率或格式"
        self._header(title, RED if s.get("plan", {}).get("unavailable") else INK)
        if cfg:
            enabled = not s.get("id")
            suffix = cfg.get("secondary", "").upper() or "关闭"
            first = cfg["format"].upper()
            minutes = cfg["minutes"]
            hz = cfg["sampleRateHz"]
            rate = f"{hz / 1000:g} kHz" if hz else "跟随采集"
            self._draw_row(
                20,
                [("主 " + first, "format"), ("副 " + suffix, "secondary")],
                enabled=enabled,
            )
            self._draw_row(64, [(MODES[cfg["mode"]], "mode")], enabled=enabled)
            self._draw_row(
                108, [("采样率 " + rate, "sampleRateHz")], enabled=enabled
            )
            self._draw_row(
                152,
                [
                    (
                        f"每段 {minutes} 分钟" if minutes else "不主动分段",
                        "minutes",
                    )
                ],
                enabled=enabled,
            )
        else:
            self._text(self.vp.cx, self.vp.y(92), "等待服务状态", SLATE)
        self._draw_nav(1)

    def _draw_timers(self) -> None:
        title, lines, rows = self.editor.layout(self.status)
        if self.editor.view == "list" and self.status.get("deviceTime"):
            title += " " + self.status["deviceTime"][11:16]
        self._header(title)
        for idx, line in enumerate(lines):
            self._text(self.vp.cx, self.vp.y(28 + idx * 18), line, SLATE)
        for y, acts, style in rows:
            self._draw_row(y, acts, style=style)

    def _draw_channels(self) -> None:
        cfg = self.status.get("settings")
        if not cfg:
            self._header("声道路由")
            self._text(self.vp.cx, self.vp.y(92), "等待服务状态", SLATE)
            self._draw_nav(1)
            return
        enabled = not self.status.get("id")
        mics = cfg["mics"]
        total = len(mics)
        self.nav.current.page = touch_ui.Pager.clamp(
            self.nav.current.page, total, 1
        )
        self.current = self.nav.current.page
        m = mics[self.current]
        src = self.status["inputs"][m["id"]]
        actual = str(src["actual"]) if src["actual"] else "未知"
        self._header(
            touch_ui.Pager.header(
                f"麦{m['id'][-1]} 输入{actual}", self.current, total
            )
        )
        self._draw_row(
            20,
            [
                (f"预留 {total}", "count"),
                ("播放交换" if cfg["speakerSwap"] else "播放正常", "speakerSwap"),
            ],
            enabled=enabled,
        )
        self._draw_row(
            64,
            [
                (("自动", "单声道", "双声道")[m["channels"]], "width"),
                ("麦交换" if m["swap"] else "麦正常", "reverse"),
            ],
            enabled=enabled,
        )
        rects = touch_ui.row_rects(self.vp, 108, 2)
        for idx, (rect, label, op, active) in enumerate(
            (
                (rects[0], "前移", "move", enabled),
                (rects[1], "输出预览", "open:preview", True),
            )
        ):
            bg, fg = ((TEAL if idx % 2 else BLUE), WHITE) if active else (LIGHT, SLATE)
            self.fb.fill_rect(rect.x, rect.y, rect.w, rect.h, bg)
            self._text(rect.cx, rect.cy, label, fg)
            if active:
                self.hitmap.add(rect, op, label=label)
                self.targets.append((rect, op))
        self._draw_nav(total)

    def _draw_preview(self) -> None:
        s = self.status
        plan = s.get("plan") or {}
        files = plan.get("outputs", [])
        total = max(1, len(files))
        self.nav.current.page = touch_ui.Pager.clamp(
            self.nav.current.page, len(files), 1
        )
        self.current = self.nav.current.page
        self._header(touch_ui.Pager.header("输出预览", self.current, total))
        cx = self.vp.cx
        if files:
            item = files[self.current]
            self._text(cx, self.vp.y(32), item["leaf"], TEAL)
            labels = [
                k.replace("speaker", "S").replace("mic", "M")
                for k in item["channels"]
            ]
            self._text(cx, self.vp.y(54), " ".join(labels[:4]))
            if len(labels) > 4:
                self._text(cx, self.vp.y(72), " ".join(labels[4:8]))
            tag = "重采样" if plan.get("resampling") else "同频"
            self._text(
                cx,
                self.vp.y(96),
                f"{tag} {plan['captureRateHz']}>{plan['sampleRateHz']}",
                TEAL,
            )
            self._text(
                cx, self.vp.y(118), "每小时约 " + _size(plan["bytesPerHour"])
            )
            self._text(
                cx, self.vp.y(140), f"约可录 {s.get('secondsLeft', 0) // 60} 分钟"
            )
        else:
            self._text(
                cx,
                self.vp.y(84),
                "检测中" if s.get("ratePending") else "请更换格式",
                RED,
            )
        self._draw_nav(total)

    def _edit(self, op: str) -> None:
        cfg = deepcopy(self.status["settings"])
        mics = cfg["mics"]
        self.current %= len(mics)
        m = mics[self.current]
        capabilities = self.status.get("formatRates", {})
        if op == "sampleRateHz":
            formats = (cfg["format"], cfg["secondary"])
            values = [0] + [
                rate
                for rate in routing.rates(cfg)
                if all(
                    rate in capabilities.get(f, routing.RATES)
                    for f in formats
                    if f
                )
            ]
            i = values.index(cfg[op]) if cfg[op] in values else -1
            cfg[op] = values[(i + 1) % len(values)]
        elif op in ("format", "secondary", "mode", "minutes"):
            values = OPTIONS.get(op, self.status["formats"])
            if op == "format":
                values = [n for n in values if n != cfg["secondary"]]
            if op == "secondary":
                values = [""] + [n for n in values if n != cfg["format"]]
            if not values:
                return
            i = values.index(cfg[op]) if cfg[op] in values else -1
            for step in range(1, len(values) + 1):
                value = values[(i + step) % len(values)]
                if (
                    op not in ("format", "secondary")
                    or not value
                    or (cfg["sampleRateHz"] or routing.CAPTURE_RATE)
                    in capabilities.get(value, routing.rates({"format": value}))
                ):
                    cfg[op] = value
                    break
                self.warning = "部分格式需换采样率"
                self.until = time.monotonic() + 3
        elif op == "speakerSwap":
            cfg[op] = not cfg[op]
        elif op == "count":
            if len(mics) == 3:
                mics[:] = [mics[0]]
            else:
                free = next(
                    k for k in routing.SLOTS if all(a["id"] != k for a in mics)
                )
                mics.append({"id": free, "channels": 0, "swap": False})
        elif op == "move":
            mics.insert((self.current - 1) % len(mics), mics.pop(self.current))
            self.current = (self.current - 1) % len(mics)
            self.nav.current.page = self.current
        elif op == "reverse":
            m["swap"] = not m["swap"]
        elif op == "width":
            stereo = self.status["inputs"][m["id"]]["actual"] == 2
            m["channels"] = (m["channels"] + 1) % (3 if stereo else 2)
        for source in mics:
            if (
                source["channels"] == 2
                and self.status["inputs"].get(source["id"], {}).get("actual")
                != 2
            ):
                source["channels"] = 0
        self.queued = {
            "op": "settings",
            "settings": cfg,
            "previous": self.status["settings"],
        }

    def _setup(self) -> None:
        cx = self.vp.cx
        job = self.status["job"]
        stage = job["stage"]
        report = self.status["setup"]

        def show_lines(title, *body):
            self._header(title, TEAL)
            for i, line in enumerate(body):
                self._text(cx, self.vp.y(32 + i * 20), line[:26], INK)

        if self.inventory:
            entries = []
            from . import bootstrap

            for name in bootstrap.REQUIRED:
                details = report.get("installed", {}).get(name, {})
                label = "audioop-lts" if name == "audioop" else name
                entries.append(label + " " + details.get("version", "缺失"))
            show_lines("本机版本", *entries, report.get("abi", ""))
            self._draw_row(touch_ui.NAV_Y, [("返回", "inventory")], style="nav")
        elif self.confirm:
            choices = {
                "refresh": ("刷新索引", "更新系统软件源索引", "不安装软件包"),
                "wheels": ("联网预演", "核验兼容 wheel", "仅下载不安装"),
                "apply": ("安装运行库", "写入系统共享目录", "卸载后仍保留"),
            }
            title, first, second = choices[self.confirm]
            show_lines(title, first, second, "操作期间请勿断电")
            self._draw_row(
                touch_ui.ACTION_Y,
                [("确认", "setup:commit")],
                style="action",
            )
            self._draw_row(touch_ui.NAV_Y, [("返回", "setup:back")], style="nav")
        elif stage in STEPS:
            show_lines("准备运行库", STEPS[stage], "可以退出触屏", "请勿断电")
        elif stage == "review":
            plan = job["plan"]
            rows = plan["packages"]
            total = len(rows) + 1
            self.sheet = touch_ui.Pager.clamp(self.sheet, total, 1)
            self.review_gate.visit(self.sheet, total)
            title = touch_ui.Pager.header(
                plan["source"].upper(), self.sheet, total
            )
            if self.sheet:
                row = rows[self.sheet - 1]
                kind = "直接" if row["direct"] else "传递"
                show_lines(
                    title,
                    row["name"],
                    row["version"],
                    f"{kind} {row['arch']} 新增",
                    "下载 " + _size(row["download"]),
                    "展开 " + _size(row["expanded"]),
                )
            else:
                count = sum(r["direct"] for r in rows)
                show_lines(
                    title,
                    f"直接 {count} 传递 {len(rows) - count}",
                    "下载 " + _size(plan["download"]),
                    "展开 " + _size(plan["expanded"]),
                    "逐页核对后独立确认",
                )
            ready = self.review_gate.ready(total)
            action_items = (
                [("确认安装", "setup:apply")]
                if ready
                else [("本机版本", "inventory")]
            )
            self._draw_row(touch_ui.ACTION_Y, action_items, style="action")
            # Bottom nav row is strictly cyclic navigation, never Confirm/Install!
            self._draw_row(
                touch_ui.NAV_Y,
                touch_ui.Pager.nav_row(
                    total,
                    prev_action="setup:prev",
                    back_action="setup:cancel",
                    next_action="setup:next",
                ),
                style="nav",
            )
        else:
            reason = job.get("reason", report["problem"])
            names = report.get("missing") or report.get("failed") or []
            missing = " ".join(
                "audioop-lts" if n == "audioop" else n for n in names
            )
            label = INSTALL_ERRORS.get(reason, "缺少运行库")
            show_lines("准备运行库", label, missing[:26], missing[26:52])
            if stage == "blocked" and job.get("approval"):
                if reason in ("noCandidate", "incompatible"):
                    self._draw_row(
                        108,
                        [("刷新索引", "setup:refresh"), ("查 pip", "setup:wheels")],
                    )
                elif reason in ("index", "command", "wheel", "protected"):
                    self._draw_row(108, [("刷新索引", "setup:refresh")])
            else:
                self._draw_row(
                    108, [("本机版本", "inventory"), ("存储日志", "open:storage")]
                )
            if report["problem"] == "missing":
                self._draw_row(
                    touch_ui.ACTION_Y,
                    [("复检", "setup:recheck"), ("查看方案", "setup:review")],
                )
            else:
                self._draw_row(touch_ui.ACTION_Y, [("重新检测", "setup:recheck")])
            self._draw_row(
                touch_ui.NAV_Y,
                [("完全退出", "set:quit"), ("卸载", "open:remove")],
                style="danger",
            )

    def _setup_action(self, action: str) -> None:
        if action == "inventory":
            self.inventory = not self.inventory
        elif action in ("setup:prev", "setup:next"):
            total = len(self.status["job"]["plan"]["packages"]) + 1
            delta = 1 if action == "setup:next" else -1
            self.sheet = touch_ui.Pager.step(self.sheet, total, 1, delta)
        elif action == "setup:back":
            self.confirm = ""
        elif action in ("setup:refresh", "setup:wheels", "setup:apply"):
            self.confirm = action.split(":", 1)[1]
        else:
            verb = action.split(":", 1)[1] if ":" in action else action
            if verb == "commit":
                verb = self.confirm
                self.confirm = ""
            self.queued = {
                "op": "setup",
                "action": verb,
                "approval": self.status["job"].get("approval", "-"),
            }

    def draw(self, dt: float) -> bool | None:
        """Draws the view and registers its visible hitboxes."""
        self.guard.beat()
        self.vp = touch_ui.Viewport.from_context(self.ctx)
        self.area = self.vp.area
        if self.page == "exit" or self.quitted or not self.guard.current():
            self.queued = None
            return False
        if self.removing is not None and self.removing.done():
            self.page = "exit" if self.removing.result() else "remove-failed"
            self.removing = None
            if self.page == "exit":
                self.queued = None
                return False
        if self.page.startswith("remov"):
            self._home_key = None
            self.fb.clear(WHITE)
            self._clear_hits()
            self._draw_uninstall()
            return None
        self._poll(dt)
        if self.page == "exit" or self.quitted:
            self.queued = None
            return False
        is_home = self.page == "home" and not self.status.get("job")
        key = self._static_home() if is_home else None
        if key is not None and key == self._home_key and self.targets:
            self._dynamic()
            return None
        self._home_key = key
        self._last_second = None
        self._peaks.clear()
        self.fb.clear(WHITE)
        self._clear_hits()
        if self.page in ("storage", "confirm"):
            if self.page == "storage":
                self._draw_storage()
            else:
                self._draw_confirm()
            return None
        if self.status.get("job"):
            self._setup()
            return None
        dispatch = {
            "home": self._home,
            "settings": self._draw_settings,
            "set_runtime": self._draw_set_runtime,
            "web": self._draw_web,
            "webport": self._draw_webport,
            "set_startup": self._draw_set_startup,
            "set_features": self._draw_set_features,
            "set_maintenance": self._draw_set_maintenance,
            "options": self._draw_options,
            "timers": self._draw_timers,
            "channels": self._draw_channels,
            "preview": self._draw_preview,
        }
        dispatch.get(self.page, self._home)()
        return None

    def _page_total(self) -> int:
        if self.page == "channels":
            return max(1, len(self.status.get("settings", {}).get("mics", [])))
        if self.page == "preview":
            return max(1, len(self.status.get("plan", {}).get("outputs", [])))
        if self.page == "set_startup":
            items = self.status.get("startup", {}).get("items", {})
            return touch_ui.Pager.total_pages(len(items) + 1, 5)
        if self.page == "web":
            urls = self.status.get("urls", [])
            extra = 2 if self.status.get("fingerprint") else 0
            return touch_ui.Pager.total_pages(max(1, len(urls) * 2 + extra), 4)
        if self.page == "confirm" and self.confirm_payload:
            return touch_ui.Pager.total_pages(
                len(self.confirm_payload["lines"]), 5
            )
        return 1

    def tap(self, x: int, y: int) -> None:
        """Maps taps to page transitions and serialized requests."""
        if (
            not self.vp.in_safe_zone(x, y)
            or self.queued
            or self.port_saving
            or self.quitted
        ):
            return
        for box, op in list(self.targets):
            if not box.contains(x, y):
                continue
            self._clear_hits()
            self._handle_op(op)
            return

    def _handle_op(self, op: str) -> None:
        if op == "nav:back":
            self._go_back()
            return
        if op in ("nav:prev", "nav:next"):
            total = self._page_total()
            self.nav.flip(1 if op == "nav:next" else -1, total)
            self._home_key = None
            return
        if op.startswith("port:"):
            if op == "port:open":
                self.port_editor = port_editor.Editor(self.status)
                self._enter("webport")
            elif op == "port:返":
                self._go_back()
            else:
                self.queued = self.port_editor.act(op[5:])
            return
        if op == "set:runtime":
            self._enter("set_runtime")
            return
        if op == "set:web":
            self.web_task = self.pool.submit(
                _web_route,
                self.status.get("webAccess", {}).get("activePort"),
            )
            self._enter("web")
            return
        if op == "set:storage":
            self._enter("storage")
            return
        if op == "set:startup":
            self._enter("set_startup")
            return
        if op == "set:features":
            self._enter("set_features")
            return
        if op == "set:maintenance":
            self._enter("set_maintenance")
            return
        if op == "set:quit":
            active_task = (
                "定时/倒计时录制中"
                if self.status.get("temporaryBackground")
                else ("录音中" if self.status.get("id") else "空闲")
            )
            impacts = [
                "排空音频完成编码封尾与索引",
                "倒计时或已触发预约记为用户取消",
            ]
            self.confirm_payload = {
                "title": "确认完全退出",
                "lines": touch_ui.quit_confirm_lines(
                    active_task, self.status.get("webClients", 0), impacts
                ),
                "confirm_label": "完全退出",
                "op": "do:quit",
                "danger": True,
            }
            self._enter("confirm")
            return
        if op == "do:quit":
            self.queued = {
                "op": "quit",
                "confirm": True,
                "serviceInstance": self.status.get("serviceInstance"),
            }
            return
        if op.startswith("ask:"):
            target = op[4:]
            if target in ("autoStartEnabled", "backgroundEnabled"):
                cur = bool(
                    self.status.get(target, target == "backgroundEnabled")
                )
                extra = (
                    "倒计时与已触发预约仍临时保活"
                    if target == "backgroundEnabled"
                    else ""
                )
                title, lines = touch_ui.runtime_confirm_lines(target, cur, extra)
                self.confirm_payload = {
                    "title": title,
                    "lines": lines,
                    "confirm_label": "确认修改",
                    "op": "do:runtime:" + target,
                    "danger": False,
                }
                self._enter("confirm")
            elif target == "clearlogs":
                usage = self.status.get("storage", {})
                logs = usage.get("logBytes")
                amt = "未知" if logs is None else _size(logs)
                self.confirm_payload = {
                    "title": "确认清空日志",
                    "lines": [
                        f"日志 {amt} {usage.get('logFiles') or 0} 份",
                        "清空后无法恢复",
                        "保留全部录音与配置",
                    ],
                    "confirm_label": "确认清空",
                    "op": "do:clearlogs",
                    "danger": True,
                }
                self._enter("confirm")
            return
        if op.startswith("do:runtime:"):
            field = op[11:]
            self._go_back()
            self.queued = {
                "op": "runtime",
                "field": field,
                "enabled": not self.status.get(
                    field, field == "backgroundEnabled"
                ),
                "runRevision": self.status.get("runRevision", 0),
            }
            return
        if op == "do:clearlogs":
            self._go_back()
            self.queued = {"op": "clearlogs", "confirm": True}
            return
        if op.startswith("open:"):
            dest = op[5:]
            if dest == "web":
                self.web_task = self.pool.submit(
                    _web_route,
                    self.status.get("webAccess", {}).get("activePort"),
                )
            self._enter(dest)
            return
        if self.page == "timers":
            if op == "exit":
                self._go_back()
            elif op == "begin":
                self.queued = {"op": "start", "duration": self.editor.seconds}
                self.editor.view = "list"
                self.nav.reset("home")
                self.page = "home"
            else:
                self.queued = self.editor.act(op, self.status)
            return
        if op == "remove-ok":
            if self.page == "remove-purge":
                self.page = "remove-again"
            elif self.page in ("remove-keep", "remove-again"):
                self.removing = self.pool.submit(
                    self._uninstall_task, self.page == "remove-again"
                )
                self.page = "removing"
            return
        if op in ("remove-keep", "remove-purge"):
            self.page = op
            return
        if op == "startupRecheck":
            self.queued = {"op": op}
            return
        if self.status.get("job") and (
            op == "inventory" or op.startswith("setup:")
        ):
            self._setup_action(op)
            return
        if op in (
            "format",
            "secondary",
            "mode",
            "minutes",
            "sampleRateHz",
            "count",
            "width",
            "reverse",
            "move",
            "speakerSwap",
        ):
            self._edit(op)
            return
        self.queued = {"op": op, "id": self.status.get("id", "")}
