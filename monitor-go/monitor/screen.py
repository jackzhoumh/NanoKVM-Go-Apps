"""SDK-only Monitor client with unified layout, cyclic paging and active quit."""

from __future__ import annotations

import json
import subprocess
import time
from concurrent import futures
from pathlib import Path

import appbase
from shared import lifecycle, port_editor, startup, touch_ui

from . import info

DARK = appbase.rgb565(19, 35, 64)
TEAL = appbase.rgb565(38, 76, 123)
DIM = appbase.rgb565(30, 56, 94)
WHITE = appbase.WHITE
GOLD = appbase.rgb565(116, 224, 219)
MUTED = appbase.rgb565(151, 194, 189)
RED = appbase.rgb565(165, 55, 53)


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
    return touch_ui.Viewport.from_context(ctx).area


def _remove(purge: bool) -> bool:
    """Calls the fixed local entry independently of the stopped service."""
    try:
        result = subprocess.run(
            [
                "/usr/bin/python3",
                "-I",
                "-B",
                "/etc/monitor-go/remove.py",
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


def _start() -> None:
    """Requests only the verified Monitor service, never waits in the UI loop."""
    subprocess.run(
        [
            "/usr/bin/python3",
            "-I",
            "-B",
            "/etc/monitor-go/remove.py",
            "start",
        ],
        check=True,
        env={"PATH": "/usr/sbin:/usr/bin:/sbin:/bin"},
        cwd="/",
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        timeout=45,
    )


def request(cmd: dict) -> dict:
    """Runs a bounded local operation off the framebuffer thread."""
    try:
        op = cmd["op"]
        if op == "remove":
            return {"removed": _remove(cmd["purge"])}
        if op == "setup":
            from . import setup

            return {"job": setup.panel_state({}, cmd)}
        response = info.dispatch(
            info.PANEL, cmd, timeout=14 if op == "webport" else 6
        )
        if op == "state" and "setup" in response:
            if cmd.get("setupView") or response["setup"].get("problem"):
                from . import setup

                response["job"] = setup.panel_state(response["setup"], cmd)
            else:
                response["job"] = {"stage": "waiting"}
            if cmd.get("access"):
                response["shortcut"] = (
                    _web_route(response.get("webAccess", {}).get("activePort"))
                    if response.get("urls")
                    else ""
                )
        if op == "state" and cmd.get("detail"):
            response["details"] = info.dispatch(
                info.PANEL, {"op": "detail", "id": cmd["detail"]}
            )
        return response
    except (OSError, ValueError, KeyError):
        return {"error": "后台未连接"}


class Panel:
    """A single queued touch action, immutable snapshots and unified screens."""

    @property
    def editor(self):
        """Load the calendar editor only when its view is requested."""
        from shared import schedule

        if not hasattr(self, "_editor"):
            self._editor = schedule.Editor()
        return self._editor

    def __init__(self, ctx: appbase.AppContext):
        self.ctx = ctx
        self.check_index = -1
        self.guard = lifecycle.PanelGuard(Path(__file__).absolute().parents[1])
        self.fb = ctx.fb
        self.vp = touch_ui.Viewport.from_context(ctx)
        self.area = self.vp.area
        self.cx = self.vp.cx
        self.top = self.vp.top
        self.width = self.vp.usable_w
        self.hitmap = touch_ui.HitMap()
        self.nav = touch_ui.NavStack("home")
        self.review_gate = touch_ui.ReviewGate()
        self.glyphs = json.loads(
            (
                Path(__file__).resolve().parents[1] / "assets/glyphs.json"
            ).read_bytes()
        )
        self.narrow = self.glyphs.pop("narrow")
        self.pool = futures.ThreadPoolExecutor(1)
        self.connection = None
        self.failed = False
        self.closed = False
        self.quitted = False
        self.pending = self.queued = None
        self.buttons: list[tuple[appbase.Rect, str]] = []
        self.status: dict = {}
        self.view = "home"
        self.page = self.index = 0
        self.pages = 1
        self.elapsed = self.scan = self.until = 0.0
        self.message = ""
        self.details: dict = {}
        self.code = ""
        self.code_until = 0.0
        self.confirm = None
        self.port_editor: port_editor.Editor | None = None
        self.busy = self.finished = False
        self.dirty = True

    def close(self) -> None:
        """Drops ownership after the current IPC request, even on SDK exit."""
        if self.closed:
            return
        self.closed = True
        if not self.quitted and self.queued:
            self.pending = self.pool.submit(self._request, self.queued)
            self.queued = None
        if self.pending:
            self.pool.submit(self._release)
        else:
            self._release()
        self.pool.submit(self.guard.close)
        self.pool.shutdown(wait=False)

    def _release(self) -> None:
        if self.connection is not None:
            self.connection.close()
            self.connection = None

    def _connect(self) -> None:
        if self.connection is not None:
            state = lifecycle.hold_poll(self.connection)
            if state == "quit":
                self.quitted = True
                self.finished = True
                self._release()
                return
            if state == "closed":
                self._release()
        if self.connection is not None or self.quitted:
            return
        self.connection = lifecycle.connect_panel(
            lambda: info.hold("panel"),
            _start,
            lambda: self.closed or self.quitted or not self.guard.current(),
            guard=self.guard,
        )

    def _request(self, cmd: dict) -> dict:
        if self.quitted:
            return {"quit": True}
        if not self.guard.current(force=True):
            return {"error": "安装已变化"}
        if cmd["op"] == "remove":
            self._release()
        else:
            try:
                self._connect()
            except (OSError, subprocess.SubprocessError):
                return {"error": "后台未连接", "startFailed": True}
            if self.quitted:
                return {"quit": True}
        if not self.guard.current(force=True):
            self._release()
            return {"error": "安装已变化"}
        res = request(cmd)
        if cmd["op"] == "quit" and res.get("accepted"):
            self.quitted = True
            self.finished = True
            self._release()
        return res

    def _clear_hits(self) -> None:
        self.hitmap.clear()
        self.buttons.clear()

    def _sync_from_nav(self) -> None:
        entry = self.nav.current
        self.view = entry.screen
        self.page = entry.page
        if "index" in entry.state:
            self.index = entry.state["index"]

    def _push(self, view: str, *, page: int = 0) -> None:
        self._clear_hits()
        self.nav.current.page = self.page
        self.nav.current.state["index"] = self.index
        self.nav.push(view, page=page)
        self.view = view
        self.page = page
        self.review_gate.reset()
        self.elapsed = 0
        self.dirty = True

    def _pop(self) -> None:
        self._clear_hits()
        self.nav.pop("home")
        self._sync_from_nav()
        self.review_gate.reset()
        self.elapsed = 0
        self.dirty = True

    def goto(self, view: str) -> None:
        """Replaces current view and clears stale hitboxes immediately."""
        self._clear_hits()
        self.nav.replace(view, page=0)
        self.view = view
        self.page = 0
        self.review_gate.reset()
        self.elapsed = 0
        self.dirty = True

    def _queue(self, op: str, **args) -> None:
        if self.busy:
            return
        self.queued = {"op": op, **args}
        self.busy = True
        self.dirty = True

    def _notify(self, text: str, seconds: float = 3.0) -> None:
        self.message = text
        self.until = seconds
        self.dirty = True

    def _text(self, y: int, s: str, color=WHITE, scale: int = 1, cx=None):
        s = str(s)
        x = (cx if cx is not None else self.cx) - sum(
            16 if c in self.glyphs else 8 * scale for c in s
        ) // 2
        y += self.top
        for c in s:
            if c in self.glyphs or c in self.narrow:
                for row, bits in enumerate(
                    self.glyphs.get(c) or self.narrow[c]
                ):
                    while bits:
                        self.fb.put_pixel(
                            x + (bits & -bits).bit_length() - 1,
                            y - 8 + row,
                            color,
                        )
                        bits &= bits - 1
                x += 8 if c in self.narrow else 16
            else:
                self.fb.draw_text(
                    x, y - 4 * scale, c if c.isascii() else "?", color, scale
                )
                x += 8 * scale

    def _header(self, title: str, color=GOLD) -> None:
        self._text(10, title, color)

    def _draw_row(
        self,
        y_offset: int,
        items: list[tuple[str, str]],
        *,
        kind: str = "normal",
        style: str = "normal",
    ) -> None:
        rects = touch_ui.row_rects(self.vp, y_offset, len(items), kind=kind)
        for box, (text, act) in zip(rects, items):
            if style == "danger" or act in (
                "set:quit",
                "purge",
                "clearLogs",
                "remove",
            ):
                bg, fg = RED, WHITE
            elif act == "confirm" and self.confirm and self.confirm[1] in (
                "quit",
                "purge",
                "erase",
                "clearLogs",
                "stop",
            ):
                bg, fg = RED, WHITE
            elif style == "nav":
                bg, fg = DIM, WHITE
            else:
                bg, fg = TEAL, WHITE
            self.fb.fill_rect(box.x, box.y, box.w, box.h, bg)
            self._text(box.cy - self.top, text, fg, cx=box.cx)
            self.hitmap.add(box, act, label=text, kind=kind)
            self.buttons.append((box, act))

    def _draw_nav(
        self, total: int = 1, *, back_op: str = "nav:back"
    ) -> None:
        self._draw_row(
            touch_ui.NAV_Y,
            touch_ui.Pager.nav_row(total, back_action=back_op),
            style="nav",
        )

    def _poll(self, dt: float) -> None:
        self.elapsed -= dt
        self.scan -= dt
        if self.connection is not None and not self.pending:
            if lifecycle.hold_poll(self.connection) == "quit":
                self.quitted = True
                self.finished = True
                self._release()
                return
        if self.finished or self.quitted:
            return
        if self.pending:
            if not self.pending.done():
                return
            try:
                result = self.pending.result()
            except Exception:  # noqa: BLE001 - sanitize failures
                result = {"error": "操作未完成"}
            op = self.sent["op"]
            self.pending = None
            self.dirty = True
            if result.get("quit"):
                self.quitted = True
                self.finished = True
                return
            if op == "webport":
                if self.port_editor:
                    self.port_editor.result(result)
                if "webAccess" in result:
                    self.status["webAccess"] = result["webAccess"]
                self.elapsed = 0
            elif result.get("error"):
                if result.get("startFailed"):
                    self.failed = True
                self._notify(result["error"])
                self.elapsed = 1
            elif op == "quit":
                if result.get("accepted"):
                    self.quitted = True
                    self.finished = True
                    return
                self._notify(result.get("error") or "退出失败")
            elif op == "state":
                if result.get("scheduleNotice") and result.get(
                    "scheduleNotice"
                ) != self.status.get("scheduleNotice"):
                    self._notify(result["scheduleNotice"])
                self.status = result
                self.details = result.get("details", {})
                self.failed = False
            elif op == "schedule":
                self.status.update(result)
                self.elapsed = 0
            elif op == "remove":
                self.finished = bool(result.get("removed"))
                if self.finished:
                    self.queued = None
                    return
                self._notify("卸载未完成", 4.0)
            elif op == "clearLogs":
                if "storage" in result:
                    self.status["storage"] = result["storage"]
                self._notify("日志已清空")
            elif op != "storage":
                self.elapsed = 0
                if op == "invite":
                    self.code = result["code"]
                    self.code_until = time.monotonic() + 120
                    self._push("pair")
                elif op == "settings":
                    self._notify("设置已保存")
            else:
                self.status["storage"] = result
            if self.queued is None:
                self.busy = False
        if self.queued:
            self.sent, self.queued = self.queued, None
        elif self.failed:
            return
        elif self.status and self.scan <= 0:
            self.sent = {"op": "storage"}
            self.scan = 10
        elif self.elapsed <= 0:
            self.sent = {
                "op": "state",
                "access": self.view == "web",
                "setupView": self.view == "setup",
                "timerHistory": self.view == "timers"
                and self.editor.view == "history",
            }
            if self.view in ("detail", "curve") and self.current():
                self.sent["detail"] = self.current()["id"]
            self.elapsed = 0.8
        else:
            return
        self.pending = self.pool.submit(self._request, self.sent)

    def current(self) -> dict:
        rows = self.status.get("devices", [])
        if rows:
            self.index %= len(rows)
            return rows[self.index]
        return {}

    def _home(self, d: dict) -> None:
        s = self.status
        devs = s["devices"]
        self._header(f"{d['name'][:10]} {self.index + 1}/{len(devs)}")
        value = d["metrics"]
        bar_w = max(60, self.vp.usable_w - 86)
        bar_x = self.vp.left + 36
        for n, (title, k) in enumerate(
            (("CPU", "cpuPct"), ("RAM", "ramPct"), ("DSK", "diskPct"))
        ):
            y = 34 + n * 28
            num = value.get(k)
            self._text(y, title, MUTED, cx=self.vp.left + 16)
            self.fb.fill_rect(bar_x, self.top + y - 4, bar_w, 8, TEAL)
            if isinstance(num, (int, float)):
                fill = min(bar_w, max(0, int(bar_w * num / 100.0)))
                self.fb.fill_rect(bar_x, self.top + y - 4, fill, 8, GOLD)
            self._text(
                y,
                "--" if num is None else f"{num:.0f}%",
                WHITE,
                cx=self.vp.left + self.vp.usable_w - 22,
            )
        state = d["quality"] if s["running"] else "STOP"
        mode_text = (
            "存储异常"
            if s.get("recordError")
            else (
                ("倒计时" if s.get("timerMode") == "countdown" else "定时")
                + f" {s['remaining']}秒"
                if s.get("remaining") and s["recording"]
                else (
                    "正在存储"
                    if s["recording"]
                    else "纯监控"
                    if s["running"]
                    else "已停止"
                )
            )
        )
        self._text(124, f"{mode_text} / {state}", GOLD)
        self._draw_row(
            touch_ui.ACTION_Y,
            [("切换", "switch"), ("曲线", "curve"), ("详情", "detail")],
        )
        self._draw_row(
            touch_ui.NAV_Y,
            [
                (
                    "停止" if s["running"] else "监控",
                    "stop" if s["running"] else "start",
                ),
                (
                    "关存储" if s.get("storeDataEnabled") else "开存储",
                    "finish" if s.get("storeDataEnabled") else "record",
                ),
                ("设置", "settings"),
            ],
        )

    def _settings_home(self) -> None:
        self._header("Monitor 设置")
        for y, items, style in touch_ui.settings_home_rows():
            self._draw_row(y, items, style=style)

    def _runtime(self) -> None:
        s = self.status
        auto = bool(s.get("autoStartEnabled", False))
        bg = bool(s.get("backgroundEnabled", False))
        self._header("运行设置")
        self._text(32, f"在线网页 {s.get('webClients', 0)} 个", MUTED)
        self._text(50, "定时录制期间临时保活", MUTED)
        self._draw_row(
            64, [("开机自启 " + ("开" if auto else "关"), "ask:autoStartEnabled")]
        )
        self._draw_row(
            108,
            [("后台运行 " + ("开" if bg else "关"), "ask:backgroundEnabled")],
        )
        self._draw_nav(1)

    def _web(self) -> None:
        s = self.status
        lines = []
        if s.get("shortcut"):
            lines.append(s["shortcut"])
        lines += s.get("urls", []) or [
            (
                "网页端口不可用"
                if s.get("webError") == "port"
                else "请先检查网页依赖"
            )
        ]
        fp = s.get("fingerprint", "")
        if fp:
            lines.append("原厂登录 SHA-256")
            lines.extend(fp[i : i + 18] for i in range(0, len(fp), 18))
        visible_lines, page, total = touch_ui.Pager.slice_items(
            lines, self.page, 4
        )
        self.page = self.nav.current.page = page
        self.pages = total
        self._header(touch_ui.Pager.header("网页访问", page, total))
        for i, line in enumerate(visible_lines):
            self._text(36 + i * 24, line)
        if s.get("webAccess"):
            self._draw_row(
                touch_ui.ACTION_Y, [(port_editor.caption(s), "port:open")]
            )
        self._draw_nav(total)

    def _webport(self) -> None:
        if not self.port_editor:
            self.port_editor = port_editor.Editor(self.status)
        lines, rows = self.port_editor.layout(self.status)
        for idx, (y, content) in enumerate(lines):
            self._text(y + 8, content, GOLD if idx == 0 else WHITE)
        for y, kind, pairs in rows:
            self._draw_row(
                y,
                pairs,
                kind=kind,
                style="nav" if kind == "normal" and y >= 160 else "normal",
            )

    def _storage(self) -> None:
        usage = self.status.get("storage", {})
        self._header("存储日志")
        for i, (title, k) in enumerate(
            (
                ("程序", "programBytes"),
                ("记录", "productBytes"),
                ("日志", "logBytes"),
                ("可用", "freeBytes"),
            )
        ):
            num = usage.get(k)
            self._text(
                38 + i * 26,
                title + " " + (_size(num) if num is not None else "未知"),
            )
        self._draw_row(
            touch_ui.ACTION_Y, [("清空日志", "clearLogs")], style="danger"
        )
        self._draw_nav(1)

    def _setup(self) -> None:
        snap = self.status.get("setup", {})
        job = self.status.get("job", {})
        stage = job.get("stage")
        if stage == "review":
            plan = job["plan"]
            pages = [
                [
                    "仅新增 不装推荐包",
                    "下载 " + _size(plan["download"]),
                    "展开 " + _size(plan["expanded"]),
                    "逐页核对后可确认安装",
                ]
            ]
            for p in plan["packages"]:
                lines = ["直接依赖" if p["direct"] else "传递依赖"]
                for value in (
                    p["name"],
                    "APT " + p["origin"],
                    "未装 > " + p["version"],
                ):
                    lines.extend(
                        value[j : j + 20] for j in range(0, len(value), 20)
                    )
                lines.append(
                    _size(p["download"]) + " / " + _size(p["expanded"])
                )
                pages.extend(lines[j : j + 4] for j in range(0, len(lines), 4))
            total = max(1, len(pages))
            self.page = self.nav.current.page = touch_ui.Pager.clamp(
                self.page, total, 1
            )
            self.pages = total
            self.review_gate.visit(self.page, total)
            self._header(touch_ui.Pager.header("依赖预演", self.page, total))
            for i, line in enumerate(pages[self.page]):
                self._text(36 + i * 24, line)
            ready = self.review_gate.ready(total)
            self._text(
                134,
                "已核对全页 可确认" if ready else "请翻页核对全部项",
                GOLD if ready else MUTED,
            )
            action_items = (
                [("确认安装", "apply")]
                if ready
                else [("刷新源", "refresh")]
            )
            self._draw_row(touch_ui.ACTION_Y, action_items)
            self._draw_nav(total, back_op="cancel")
            return
        self._header("启动检查")
        self._text(34, str(len(snap.get("missing", []))) + " 个缺项")
        self._text(
            58,
            job.get("reason")
            or ("缺少依赖" if snap.get("missing") else snap.get("problem"))
            or ("检查通过" if snap else "检查中"),
        )
        identity = self.status.get("sshIdentityBlocked")
        self._text(
            82,
            (
                "SSH 用户不可用"
                if identity and self.check_index < 0
                else startup.detail(
                    self.status.get("startup", {}), self.check_index
                )
            ),
            MUTED,
        )
        self._draw_row(
            108,
            [("强制复检", "startupRecheck"), ("检查结果", "startupDetail")],
        )
        if stage == "blocked" and job.get("approval"):
            self._draw_row(
                touch_ui.ACTION_Y,
                [("依赖预演", "review"), ("刷新源", "refresh")],
            )
        else:
            self._draw_row(touch_ui.ACTION_Y, [("依赖预演", "review")])
        self._draw_nav(1)

    def _features(self, d: dict) -> None:
        self._header("功能设置")
        self._text(36, "设备 " + d["name"][:14], MUTED)
        self._text(64, f"周期 {d['intervalMs']} ms", MUTED)
        self._draw_row(108, [("采样周期", "timing"), ("设备配对", "invite")])
        self._draw_row(
            touch_ui.ACTION_Y, [("录制计划", "timers"), ("刷新硬件", "hardware")]
        )
        self._draw_nav(1)

    def _maintenance(self) -> None:
        self._header("应用维护")
        self._text(38, "卸载保留监控记录", MUTED)
        self._text(66, "删除配置需二次确认", MUTED)
        if self.status.get("devices"):
            self._draw_row(108, [("刷新硬件", "hardware")])
        self._draw_row(
            touch_ui.ACTION_Y, [("卸载应用", "remove")], style="danger"
        )
        self._draw_nav(1)

    def _timers(self) -> None:
        s = self.status
        title, lines, rows = self.editor.layout(s)
        if self.editor.view == "list" and s.get("deviceTime"):
            title = title + " " + s["deviceTime"][11:16]
        self._header(title)
        first_row_y = rows[0][0] if rows else touch_ui.NAV_Y
        step = 18 if first_row_y <= 64 else 24
        start_y = 28 if first_row_y <= 64 else 36
        for i, text in enumerate(lines):
            self._text(start_y + i * step, text[:22], WHITE if i == 0 else MUTED)
        for y, pairs, style in rows:
            self._draw_row(y, pairs, style=style)

    def _timing(self, d: dict) -> None:
        self._header("当前设备采样周期")
        self._text(68, str(d["intervalMs"]) + " ms", WHITE, 2)
        self._text(106, "自定义周期请用网页", MUTED)
        self._draw_row(
            touch_ui.ACTION_Y, [("上一档", "slower"), ("下一档", "faster")]
        )
        self._draw_nav(1)

    def _curve(self) -> None:
        self._header("CPU / RAM")
        rows = self.details.get("series", [])[-38:]
        span = min(152, self.vp.usable_w - 8)
        step = max(2, span // max(1, len(rows))) if rows else 4
        start_x = self.cx - (len(rows) * step) // 2
        for i, row in enumerate(rows):
            x = start_x + i * step
            for j in (1, 2):
                val = row[j]
                if val is not None:
                    self.fb.fill_rect(
                        x + (j - 1),
                        self.top + 150 - int(min(100, max(0, val))),
                        2,
                        4,
                        GOLD if j == 1 else WHITE,
                    )
        if not rows:
            self._text(98, "暂无曲线数据", MUTED)
        self._draw_nav(1)

    def _detail(self, d: dict) -> None:
        lines = [
            "来源 " + (d.get("source") or "--"),
            "状态 " + d.get("quality", "waiting"),
            f"漏采 {d.get('missedSamples', 0)} 次",
            f"未取得 {d.get('failedSamples', 0)} 次",
        ]
        if d.get("primaryError"):
            lines.append("主通道 " + d["primaryError"])
        for label, field in (
            ("最近成功", "lastSuccessMs"),
            ("恢复", "recoveredAtMs"),
        ):
            if d.get(field):
                age = int(time.time() - d[field] / 1000)
                lines.append(
                    label + (f" {age} 秒前" if age >= 0 else " 待校时")
                )

        def expand(value):
            if isinstance(value, dict):
                for k, x in value.items():
                    if isinstance(x, (list, dict)):
                        lines.append(str(k)[:20])
                        expand(x)
                    else:
                        msg = str(k) + " " + str(x)
                        lines.extend(
                            msg[j : j + 20] for j in range(0, len(msg), 20)
                        )
            elif isinstance(value, list):
                for x in value:
                    expand(x)
            else:
                lines.append(str(value)[:20])

        if d.get("quality") != "stale":
            expand(self.details.get("latest", {}).get("metrics", {}))
        expand(self.details.get("latest", {}).get("missing", {}))
        expand(self.details.get("inventory", {}).get("hardware", {}))
        visible_lines, page, total = touch_ui.Pager.slice_items(
            lines or ["等待采样"], self.page, 6
        )
        self.page = self.nav.current.page = page
        self.pages = total
        self._header(touch_ui.Pager.header("设备详情", page, total))
        for i, line in enumerate(visible_lines):
            self._text(36 + i * 24, line)
        self._draw_nav(total)

    def _confirm(self) -> None:
        title, op, lines, _payload = self.confirm
        visible_lines, page, total = touch_ui.Pager.slice_items(
            lines, self.page, 5
        )
        self.page = self.nav.current.page = page
        self.pages = total
        self._header(touch_ui.Pager.header(title, page, total))
        for i, line in enumerate(visible_lines):
            self._text(34 + i * 22, line[:22])
        ok_label = "确认退出" if op == "quit" else "确定"
        style = (
            "danger"
            if op in ("quit", "purge", "erase", "clearLogs", "stop")
            else "normal"
        )
        self._draw_row(
            touch_ui.ACTION_Y, [(ok_label, "confirm")], style=style
        )
        self._draw_nav(total)

    def _paint(self) -> None:
        d, v = self.current(), self.view
        if (
            self.busy
            and (self.queued or getattr(self, "sent", {})).get("op")
            in ("remove", "quit")
        ):
            op = (self.queued or getattr(self, "sent", {})).get("op")
            self._header("完全退出" if op == "quit" else "卸载应用")
            self._text(
                104,
                "正在停止采集并封存"
                if op == "quit"
                else "退出后在原厂移除应用",
            )
            return
        if not d and v not in ("settings", "maintenance", "remove", "confirm"):
            self._header("Monitor")
            self._text(84, self.guard.progress or "正在连接后台", MUTED)
            self._draw_row(
                touch_ui.ACTION_Y, [("重试", "retry"), ("设置", "settings")]
            )
            return
        if v == "home":
            self._home(d)
        elif v == "settings":
            self._settings_home()
        elif v == "runtime":
            self._runtime()
        elif v == "web":
            self._web()
        elif v == "webport":
            self._webport()
        elif v == "storage":
            self._storage()
        elif v == "setup":
            self._setup()
        elif v == "features":
            self._features(d)
        elif v == "maintenance":
            self._maintenance()
        elif v == "timers":
            self._timers()
        elif v == "timing":
            self._timing(d)
        elif v == "curve":
            self._curve()
        elif v == "detail":
            self._detail(d)
        elif v == "pair":
            self._header("采集网页 /report")
            self._text(
                74,
                self.code if time.monotonic() < self.code_until else "已过期",
                WHITE,
                2,
            )
            self._text(118, "限两分钟内使用一次", MUTED)
            self._draw_nav(1)
        elif v == "remove":
            self._header("卸载应用")
            self._text(38, "卸载后监控记录保留")
            self._text(66, "退出后在原厂移除应用", MUTED)
            self._draw_row(108, [("保留配置卸载", "keep")])
            self._draw_row(
                touch_ui.ACTION_Y, [("删除配置卸载", "purge")], style="danger"
            )
            self._draw_nav(1)
        elif v == "confirm":
            self._confirm()

    def draw(self, dt: float) -> bool | None:
        if self.guard.beat():
            self.dirty = True
        if not self.guard.current():
            self.queued = None
            return False
        self._poll(dt)
        if self.finished or self.quitted:
            self.queued = None
            return False
        if self.until > 0:
            self.until -= dt
            if self.until <= 0:
                self.message = ""
                self.dirty = True
        if not self.dirty:
            return None
        self._clear_hits()
        self.fb.clear(DARK)
        self._paint()
        usage = self.status.get("storage", {})
        note = self.message or (
            "处理中"
            if self.busy
            else (
                "定时失败 请查看记录"
                if self.status.get("unreadFailures") and self.view == "home"
                else (
                    "临时后台至保存完成"
                    if self.status.get("temporaryBackground")
                    and self.view == "home"
                    else (
                        "旧自动记录需重开存储"
                        if self.status.get("storageReview")
                        and self.view == "home"
                        else (
                            "存储异常"
                            if self.status.get("recordError")
                            else (
                                "存储预警"
                                if usage.get("warning")
                                or usage.get("unknown")
                                or usage.get("productFull")
                                else ""
                            )
                        )
                    )
                )
            )
        )
        if note:
            self.fb.fill_rect(
                self.vp.safe_left, self.vp.y(0), self.vp.usable_w, 20, DARK
            )
            self._text(10, note[:16], GOLD)
        self.dirty = False
        return None

    def tap(self, x: int, y: int) -> None:
        if self.busy:
            return
        act = self.hitmap.hit(x, y, self.vp)
        if act is not None:
            self._act(act)
            self.dirty = True

    def _act(self, act: str) -> None:
        if act.startswith("port:"):
            if act == "port:open":
                self.port_editor = port_editor.Editor(self.status)
                self._push("webport")
            elif act == "port:返":
                self._pop()
            else:
                cmd = self.port_editor.act(act[5:]) if self.port_editor else None
                if cmd:
                    self._queue(**cmd)
            return
        d, s = self.current(), self.status
        if self.view == "timers":
            if act == "exit":
                self._pop()
            elif act == "begin":
                self._queue(
                    "record",
                    revision=s["revision"],
                    duration=self.editor.seconds,
                )
                self.editor.view = "list"
                self.nav.reset("home")
                self._sync_from_nav()
            else:
                self._clear_hits()
                cmd = self.editor.act(act, s)
                if cmd:
                    self._queue(**cmd)
            return
        if act == "nav:back":
            if self.view == "confirm":
                self.confirm = None
            self._pop()
            return
        if act in ("nav:prev", "nav:next"):
            self._clear_hits()
            delta = 1 if act == "nav:next" else -1
            self.page = self.nav.flip(delta, self.pages)
            return
        if act == "retry":
            self.failed = False
            self.elapsed = 0
            return
        if act == "settings":
            self._push("settings")
            return
        if act.startswith("set:"):
            target = act[4:]
            if target == "quit":
                if not d:
                    self._notify("后台未连接")
                    return
                active = (
                    "定时录制进行中"
                    if s.get("remaining") and s.get("recording")
                    else (
                        "正在存储记录"
                        if s.get("recording")
                        else "正在监控采集"
                        if s.get("running")
                        else "空闲"
                    )
                )
                impacts = ["停止采集及设备连接", "封存当前监控记录"]
                if s.get("remaining") and s.get("recording"):
                    impacts.append("定时录制标为用户取消")
                lines = touch_ui.quit_confirm_lines(
                    active, s.get("webClients", 0), impacts
                )
                self.confirm = (
                    "确认完全退出",
                    "quit",
                    lines,
                    {"serviceInstance": s.get("serviceInstance")},
                )
                self._push("confirm")
            elif target == "startup":
                self._push("setup")
            elif target in (
                "runtime",
                "web",
                "storage",
                "features",
                "maintenance",
            ):
                if not d and target != "maintenance":
                    self._notify("后台未连接")
                    return
                self._push(target)
            return
        if act.startswith("ask:"):
            field = act[4:]
            cur = bool(s.get(field, False))
            extra = (
                "定时录制仍临时保活至结束"
                if field == "backgroundEnabled" and cur
                else ""
            )
            title, lines = touch_ui.runtime_confirm_lines(field, cur, extra)
            self.confirm = (
                title,
                "settings",
                lines,
                {"field": field, "enabled": not cur},
            )
            self._push("confirm")
            return
        commands = {
            "stop": ("停止监控", ["停止全部设备采集", "封存正在写入的记录"]),
            "finish": ("关闭存储", ["关闭存储并封存记录", "继续保持监控采集"]),
            "record": (
                "开启存储",
                (
                    ["开启存储并启动监控", "以后监控自动记录"]
                    if not s.get("running")
                    else ["开启存储并记住选择", "立即创建新记录"]
                ),
            ),
            "purge": ("删除配置并卸载", ["保留监控历史记录", "下一步二次确认"]),
            "keep": ("保留配置并卸载", ["保留监控记录和配置", "退出后原厂移除"]),
            "apply": ("安装预演依赖", ["写入系统共享目录", "卸载后仍保留"]),
            "refresh": ("刷新源索引", ["更新软件源缓存", "不安装软件包"]),
            "clearLogs": ("永久清空日志", ["仅清空本应用日志", "保留记录与配置"]),
        }
        if act in commands:
            title, lines = commands[act]
            self.confirm = (
                title,
                act,
                lines,
                {"approval": s.get("job", {}).get("approval", "-")},
            )
            self._push("confirm")
            return
        if act == "confirm" and self.confirm:
            _, op, _, payload = self.confirm
            if op == "purge":
                self.confirm = (
                    "再次确认删除配置",
                    "erase",
                    ["即将清除全部设备配置", "仅保留监控历史记录"],
                    {},
                )
                self._clear_hits()
                return
            if op in ("keep", "erase"):
                self._queue("remove", purge=op == "erase")
            elif op == "quit":
                self._queue(
                    "quit",
                    confirm=True,
                    serviceInstance=payload.get("serviceInstance"),
                )
                return
            elif op == "settings":
                self._queue(
                    "settings",
                    revision=s["revision"],
                    **{payload["field"]: payload["enabled"]},
                )
            elif op in ("apply", "refresh"):
                self._queue(
                    "setup", action=op, approval=payload.get("approval", "-")
                )
            else:
                self._queue(op, confirm=True, revision=s.get("revision"))
            self._pop()
            return
        if act == "switch":
            self.index = (self.index + 1) % len(s["devices"])
            self.details = {}
        elif act in ("slower", "faster"):
            times = ([200, 500] if d["id"] == "local" else []) + [
                1000,
                2000,
                5000,
                10000,
                30000,
                60000,
                300000,
                3600000,
            ]
            current = d["intervalMs"]
            target = (
                next((x for x in times if x > current), times[0])
                if act == "slower"
                else next(
                    (x for x in reversed(times) if x < current), times[-1]
                )
            )
            self._queue(
                "device",
                revision=s["revision"],
                id=d["id"],
                device=d | {"intervalMs": target},
            )
        elif act == "invite":
            if d["id"] == "local":
                self._notify("请先切换被控设备")
            else:
                self._queue("invite", id=d["id"])
        elif act == "startupDetail":
            self.check_index += 1
        elif act == "startupRecheck":
            self.check_index = -1
            self._queue(act)
        elif act in ("review", "cancel"):
            self._queue(
                "setup", action=act, approval=s["job"].get("approval", "-")
            )
        elif act == "start":
            self._queue(act)
        elif act == "hardware":
            self._queue("refresh", id=d["id"])
        elif act in ("curve", "detail", "timing", "timers", "remove"):
            if act == "timers":
                self.editor.view = "list"
            self._push(act)
