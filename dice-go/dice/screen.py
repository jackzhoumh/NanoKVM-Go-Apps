"""SDK-only Dice client with unified touchscreen layout and active quit."""

from __future__ import annotations

import json
import secrets
import subprocess
from concurrent import futures
from copy import deepcopy
from pathlib import Path

import appbase
from shared import lifecycle, port_editor, quota, startup, touch_ui

from . import info, rules

DARK = appbase.rgb565(13, 49, 54)
TEAL = appbase.rgb565(13, 105, 97)
WHITE = appbase.WHITE
GOLD = appbase.rgb565(255, 205, 106)
MUTED = appbase.rgb565(151, 194, 189)
RED = appbase.rgb565(165, 55, 53)
DIM = appbase.rgb565(28, 72, 77)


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
                "/etc/dice-go/remove.py",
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
    """Requests only the verified Dice service, never waits in the UI loop."""
    subprocess.run(
        [
            "/usr/bin/python3",
            "-I",
            "-B",
            "/etc/dice-go/remove.py",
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
        return response
    except (OSError, ValueError, KeyError):
        return {"error": "后台未连接"}


class Panel:
    """A single queued touch action, immutable snapshots and unified screens."""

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
        self.sprite = self.glyphs.pop("tile")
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
        self.page = self.index = self.group = 0
        self.pages = 1
        self.elapsed = self.scan = self.spin = self.until = 0.0
        self.message = ""
        self.history: list[dict] = []
        self.next = 0
        self.detail = None
        self.summary = None
        self.target = 7
        self.confirm = None
        self.port_editor: port_editor.Editor | None = None
        self.edit = None
        self.base = ""
        self.busy = False
        self.dirty = True
        self.finished = False

    def close(self) -> None:
        """Drops ownership after the current IPC request, even on SDK exit."""
        if self.closed:
            return
        self.closed = True
        if (
            not self.quitted
            and self.queued
            and self.queued["op"] in ("background", "config", "roll")
        ):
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
        if "group" in entry.state:
            self.group = entry.state["group"]

    def _push(self, view: str, *, page: int = 0) -> None:
        self._clear_hits()
        self.nav.current.page = self.page
        self.nav.current.state["index"] = self.index
        self.nav.current.state["group"] = self.group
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
        """Replaces current view cleanly without growing redundant history."""
        self._clear_hits()
        self.nav.replace(view, page=0)
        self.view = view
        self.page = 0
        self.review_gate.reset()
        self.elapsed = 0
        self.dirty = True

    def _queue(self, op: str, **fields) -> None:
        if self.busy:
            return
        self.queued = {"op": op, **fields}
        self.busy = True
        self.dirty = True

    def _notify(self, text: str) -> None:
        self.message = text
        self.until = 2.4
        self.dirty = True

    def _result(self, cmd: dict, r: dict) -> None:
        op = cmd["op"]
        if r.get("quit"):
            self.quitted = True
            self.view = "removed"
            self.dirty = True
            return
        if op not in ("state", "storage"):
            self.busy = False
            self.elapsed = 0
            self.dirty = True
        if op == "webport":
            if self.port_editor:
                self.port_editor.result(r)
            if "webAccess" in r:
                self.status["webAccess"] = r["webAccess"]
            return
        if r.get("error"):
            if r.get("startFailed"):
                self.failed = True
                self.status = {}
                self.nav.reset("home")
                self._sync_from_nav()
            self._notify(r["error"])
            return
        if op == "quit":
            if r.get("accepted"):
                self.quitted = True
                self.view = "removed"
            else:
                self._notify(r.get("error") or "退出失败")
            return
        if op == "startupRecheck":
            self.status.update(r)
            return
        if op == "state":
            if self.status != r:
                if r.get("generation") != self.status.get("generation"):
                    self.history = []
                    self.detail = None
                    self.next = 0
                if r.get("revision") != self.status.get("revision"):
                    self.summary = None
                    self.group = 0
                if r.get("latest") and r["latest"] != self.status.get("latest"):
                    self.spin = 0.48
                self.status = r
                self.dirty = True
        elif op == "background":
            self.status.update(r)
            self._pop()
            self._notify("设置已保存")
        elif op == "storage":
            self.status["storage"] = r
            self.dirty = True
        elif op == "history":
            self.history = r["items"]
            self.next = r["next"]
            self.index = 0
            if self.view != "history":
                self._push("history")
            else:
                self.dirty = True
        elif op == "probability":
            self.summary = r
        elif op in ("config", "roll"):
            if op == "config":
                self.status.update(r)
                self.summary = None
                self.group = 0
                if self.view in ("edit", "presets"):
                    self._pop()
                self._notify("规则已更新")
            else:
                self.status["latest"] = r
                self.spin = 0.48
                self.nav.reset("home")
                self._sync_from_nav()
        elif op == "clearHistory":
            self.history = []
            self.detail = None
            self.status.update(r)
            if self.view == "confirm":
                self._pop()
            self._notify("历史已清空")
        elif op == "clearLogs":
            self.status["storage"] = r["storage"]
            if self.view == "confirm":
                self._pop()
            self._notify("日志已清空")
        elif op == "remove":
            if r["removed"]:
                self.view = "removed"
            else:
                self._notify("卸载未完成")
        elif op == "setup":
            if self.view == "confirm":
                self._pop()
            if self.view != "setup":
                self._push("setup")
            self._notify(
                "请等待检查"
                if r["job"]["stage"] != "blocked"
                else "任务启动失败"
            )

    def _poll(self, dt: float) -> None:
        self.scan -= dt
        self.elapsed -= dt
        if self.connection is not None and not self.pending:
            if lifecycle.hold_poll(self.connection) == "quit":
                self.quitted = True
                self.view = "removed"
                self._release()
                return
        if self.pending and self.pending.done():
            try:
                self._result(self.sent, self.pending.result())
            except Exception:  # noqa: BLE001 - sanitize boundary failures
                self.busy = False
                self._notify("操作未完成")
            self.pending = None
        if self.pending or self.view == "removed" or self.quitted:
            return
        if self.queued:
            self.sent, self.queued = self.queued, None
        elif self.failed:
            return
        elif self.status and self.scan <= 0:
            self.sent = {"op": "storage"}
            self.scan = quota.INTERVAL
        elif self.elapsed <= 0:
            self.sent = {
                "op": "state",
                "access": self.view == "web",
                "setupView": self.view == "setup",
            }
            self.elapsed = 0.65
        else:
            return
        self.pending = self.pool.submit(self._request, self.sent)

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
            if act == "roll":
                bg, fg = GOLD, DARK
            elif style == "danger" or act in (
                "set:quit",
                "purge",
                "clearHistory",
                "clearLogs",
            ):
                bg, fg = RED, WHITE
            elif act == "confirm" and self.confirm and self.confirm[1] in (
                "quit",
                "purge",
                "erase",
                "clearHistory",
                "clearLogs",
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

    def _home(self) -> None:
        rule = self.status["config"]["rule"]
        self._header("DICE " + rules.label(rule)[:15])
        result = self.status.get("latest")
        if not result:
            self._text(82, "准备投掷", WHITE)
        else:
            self._text(42, str(result["total"]), GOLD, 3)
            if rule != result["configSnapshot"]:
                self._text(42, "上次", MUTED, cx=self.vp.safe_left + 16)
            groups = result["groups"]
            rows = groups[0]["dice"]
            if (
                len(groups) == 1
                and len(rows) <= 6
                and (
                    len(rows) <= 2
                    or all(len(str(d["value"])) <= 3 for d in rows)
                )
            ):
                columns = 2 if len(rows) == 4 else min(3, len(rows))
                for i, d in enumerate(rows):
                    scale = 2 if len(rows) <= 2 else 1
                    width = min(columns, len(rows) - i // columns * columns)
                    x = self.cx + (2 * (i % columns) - width + 1) * (
                        38 if scale == 2 else 28
                    )
                    y = 104 if len(rows) <= 3 else (78 if i < columns else 116)
                    if self.spin > 0:
                        y -= int(self.spin * 30) % 7
                    self.fb.draw_sprite(
                        x - 16 * scale,
                        self.top + y - 16 * scale,
                        self.sprite,
                        {"x": WHITE if d["kept"] else MUTED},
                        scale,
                    )
                    value = str(d["value"])
                    self._text(
                        y,
                        value,
                        DARK,
                        (
                            2
                            if len(value) < 2 or (len(value) < 4 and scale == 2)
                            else 1
                        ),
                        x,
                    )
                    if not d["kept"]:
                        self.fb.draw_line(
                            x - 15,
                            self.top + y + 13,
                            x + 15,
                            self.top + y - 13,
                            RED,
                        )
            else:
                self._text(74, rules.label(result["configSnapshot"])[:20])
                self._text(
                    100,
                    "共 " + str(sum(len(g["dice"]) for g in groups)) + " 颗",
                )
                self._text(124, "点击明细查看", MUTED)
        self._draw_row(
            touch_ui.ACTION_Y,
            [("掷骰子", "roll"), ("明细", "latest"), ("历史", "history")],
        )
        self._draw_row(
            touch_ui.NAV_Y,
            [("概率", "analysis"), ("规则", "edit"), ("设置", "settings")],
        )

    def _settings_home(self) -> None:
        self._header("Dice 设置")
        for y, items, style in touch_ui.settings_home_rows():
            self._draw_row(y, items, style=style)

    def _runtime(self) -> None:
        s = self.status
        enabled = bool(s.get("backgroundEnabled", False))
        auto = bool(s.get("autoStartEnabled", False))
        self._header("运行设置")
        self._text(32, f"在线网页 {s.get('webClients', 0)} 个", MUTED)
        self._text(50, "关后台退出无网页30秒停", MUTED)
        self._draw_row(
            64, [("开机自启 " + ("开" if auto else "关"), "ask:autoStartEnabled")]
        )
        self._draw_row(
            108,
            [
                (
                    "后台运行 " + ("开" if enabled else "关"),
                    "ask:backgroundEnabled",
                )
            ],
        )
        self._draw_nav(1)

    def _web(self) -> None:
        s = self.status
        lines = []
        for addr in s.get("urls", []):
            host = addr.split("//")[1].split(":")[0]
            lines.append(addr)
            if s.get("shortcut"):
                port = "" if s["port"] == 443 else ":" + str(s["port"])
                lines.append("https://" + host + port + s["shortcut"])
            else:
                lines.append("请使用端口直连")
        if not lines:
            lines = [
                (
                    "网页端口不可用"
                    if s.get("webError") == "port"
                    else "请检查网络和依赖"
                )
            ]
        digest = s.get("fingerprint", "")
        lines.append("原厂登录 SHA-256")
        lines.extend(digest[i : i + 16] for i in range(0, len(digest), 16))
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
        for i, (name, key) in enumerate(
            [
                ("程序", "programBytes"),
                ("历史", "productBytes"),
                ("日志", "logBytes"),
                ("剩余", "freeBytes"),
            ]
        ):
            v = usage.get(key)
            self._text(
                38 + 26 * i,
                name + " " + (_size(v) if v is not None else "未知"),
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
        self._text(
            34, ",".join(snap.get("missing", [])) or "Tornado + cryptography"
        )
        self._text(
            58,
            job.get("reason")
            or ("缺少依赖" if snap.get("missing") else snap.get("problem"))
            or ("检查通过" if snap else "检查中"),
        )
        self._text(
            82,
            startup.detail(self.status.get("startup", {}), self.check_index),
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

    def _features(self) -> None:
        s = self.status
        rule = s["config"]["rule"]
        presets = s["config"].get("presets", [])
        self._header("功能设置")
        self._text(38, "规则 " + rules.label(rule)[:16], MUTED)
        self._text(66, f"预设 {len(presets)} 项", MUTED)
        self._draw_row(108, [("调整规则", "edit"), ("我的预设", "presets")])
        self._draw_row(
            touch_ui.ACTION_Y, [("精确概率", "analysis"), ("历史记录", "history")]
        )
        self._draw_nav(1)

    def _maintenance(self) -> None:
        self._header("应用维护")
        self._text(38, "卸载保留掷骰历史", MUTED)
        self._text(66, "删除配置需二次确认", MUTED)
        if "config" in self.status:
            self._draw_row(
                108, [("清空历史", "clearHistory")], style="danger"
            )
        self._draw_row(
            touch_ui.ACTION_Y, [("卸载应用", "uninstall")], style="danger"
        )
        self._draw_nav(1)

    def _uninstall(self) -> None:
        self._header("卸载应用")
        self._text(38, "卸载保留掷骰历史")
        self._text(66, "退出后在原厂移除应用", MUTED)
        self._draw_row(108, [("保留配置卸载", "keep")])
        self._draw_row(
            touch_ui.ACTION_Y, [("删除配置卸载", "purge")], style="danger"
        )
        self._draw_nav(1)

    def _editor(self) -> None:
        rule = self.edit
        g = rule["groups"][self.group]
        self._header(f"规则 第{self.group + 1}/{len(rule['groups'])}组")
        rows = [
            ("颗数", "count", g["count"]),
            ("面数", "sides", g["sides"]),
            ("修正", "modifier", rule["modifier"]),
        ]
        for i, (name, key, val) in enumerate(rows):
            y_off = 20 + i * 44
            minus_r, mid_r, plus_r = touch_ui.stepper_rects(self.vp, y_off)
            for box, lbl, act in (
                (minus_r, "-", "minus" + key),
                (plus_r, "+", "plus" + key),
            ):
                self.fb.fill_rect(box.x, box.y, box.w, box.h, TEAL)
                self._text(box.cy - self.top, lbl, WHITE, cx=box.cx)
                self.hitmap.add(box, act, label=lbl)
                self.buttons.append((box, act))
            disp = name + " " + str(val if val != "custom" else "权")
            self._text(mid_r.cy - self.top, disp, WHITE, cx=mid_r.cx)
        self._draw_row(
            touch_ui.ACTION_Y,
            [("切组", "group"), ("预设", "presets"), ("保存", "save")],
        )
        self._draw_nav(1)

    def _presets(self) -> None:
        presets = self.status["config"]["presets"]
        visible_items, page, total = touch_ui.Pager.slice_items(
            presets, self.page, 4
        )
        self.page = self.nav.current.page = page
        self.pages = total
        self._header(touch_ui.Pager.header("我的预设", page, total))
        if not visible_items:
            self._text(92, "请在网页保存预设", MUTED)
        for i, p in enumerate(visible_items):
            n = page * 4 + i
            name = p["name"][:7]
            if any(not c.isascii() and c not in self.glyphs for c in name):
                name = rules.label(p["rule"])[:11]
            self._draw_row(
                20 + i * 44, [(f"{n + 1} {name}", "preset" + str(n))]
            )
        self._draw_nav(total)

    def _history(self) -> None:
        if self.history:
            self.index = min(self.index, len(self.history) - 1)
            r = self.history[self.index]
            self._header(f"历史 {self.index + 1}/{len(self.history)}")
            self._text(34, rules.label(r["configSnapshot"])[:20])
            self._text(62, str(r["total"]), GOLD, 2)
            self._text(
                88,
                "精确物理 " + ("是" if r["usedPrecisePhysics"] else "否"),
                MUTED,
            )
            self._draw_row(
                108,
                [("上条", "olderBack"), ("下条", "older"), ("最新", "history")],
            )
            self._draw_row(
                touch_ui.ACTION_Y,
                [("明细", "item"), ("复用", "reuse"), ("清空", "clearHistory")],
            )
        else:
            self._header("投掷历史")
            self._text(84, "暂无记录", MUTED)
            self._draw_row(touch_ui.ACTION_Y, [("刷新", "history")])
        self._draw_nav(1)

    def _detail(self) -> None:
        lines = []
        if self.detail:
            for n, g in enumerate(self.detail["groups"]):
                lines.append(f"组 {n + 1} 小计 {g['subtotal']}")
                for d in g["dice"]:
                    line = (
                        ("弃 " if not d["kept"] else "")
                        + ("爆 " if d["level"] else "")
                        + ">".join(map(str, d["attempts"]))
                    )
                    lines.extend(
                        line[j : j + 20] for j in range(0, len(line), 20)
                    )
        visible_lines, page, total = touch_ui.Pager.slice_items(
            lines or ["暂无记录"], self.page, 6
        )
        self.page = self.nav.current.page = page
        self.pages = total
        self._header(touch_ui.Pager.header("逐颗明细", page, total))
        for i, line in enumerate(visible_lines):
            self._text(36 + i * 24, line)
        self._draw_nav(total)

    def _analysis(self) -> None:
        self._header("精确概率")
        minus_r, mid_r, plus_r = touch_ui.stepper_rects(self.vp, 20)
        for box, lbl, act in ((minus_r, "-", "target-"), (plus_r, "+", "target+")):
            self.fb.fill_rect(box.x, box.y, box.w, box.h, TEAL)
            self._text(box.cy - self.top, lbl, WHITE, cx=box.cx)
            self.hitmap.add(box, act, label=lbl)
            self.buttons.append((box, act))
        self._text(mid_r.cy - self.top, ">=" + str(self.target), WHITE, cx=mid_r.cx)
        if self.summary:
            r = self.summary
            self._text(78, f"范围 {r['min']} ~ {r['max']}")
            self._text(104, f"期望 {r['mean']:.3f}")
            self._text(130, f"达成 {100 * r['chance']:.3f}%", GOLD)
        else:
            self._text(104, "点击计算查看概率", MUTED)
        self._draw_row(touch_ui.ACTION_Y, [("计算", "preview")])
        self._draw_nav(1)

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
            if op in ("quit", "purge", "erase", "clearLogs", "clearHistory")
            else "normal"
        )
        self._draw_row(
            touch_ui.ACTION_Y, [(ok_label, "confirm")], style=style
        )
        self._draw_nav(total)

    def _paint(self) -> None:
        s = self.status
        view = self.view
        if (
            self.busy
            and (self.queued or getattr(self, "sent", {})).get("op")
            in ("remove", "quit")
        ):
            op = (self.queued or getattr(self, "sent", {})).get("op")
            self._header("完全退出" if op == "quit" else "卸载应用")
            self._text(
                104,
                "正在收尾并退出" if op == "quit" else "退出后在原厂移除应用",
            )
            return
        if "config" not in s and view not in (
            "settings",
            "maintenance",
            "uninstall",
            "confirm",
        ):
            self._header("连接骰桌中")
            self._text(86, self.guard.progress or "等待后台响应", MUTED)
            self._draw_row(
                touch_ui.ACTION_Y, [("重试", "retry"), ("设置", "settings")]
            )
            return
        if view == "home":
            self._home()
        elif view == "settings":
            self._settings_home()
        elif view == "runtime":
            self._runtime()
        elif view == "web":
            self._web()
        elif view == "webport":
            self._webport()
        elif view == "storage":
            self._storage()
        elif view == "setup":
            self._setup()
        elif view == "features":
            self._features()
        elif view == "maintenance":
            self._maintenance()
        elif view == "uninstall":
            self._uninstall()
        elif view == "edit":
            self._editor()
        elif view == "presets":
            self._presets()
        elif view == "history":
            self._history()
        elif view == "detail":
            self._detail()
        elif view == "analysis":
            self._analysis()
        elif view == "confirm":
            self._confirm()

    def draw(self, dt: float) -> bool | None:
        """Updates only changed frames and advances a short roll animation."""
        if self.guard.beat():
            self.dirty = True
        if not self.guard.current():
            self.queued = None
            return False
        self._poll(dt)
        if self.view == "removed" or self.quitted:
            self.queued = None
            return False
        if self.spin > 0:
            self.spin -= dt
            self.dirty = True
        if self.until > 0:
            self.until -= dt
            if self.until <= 0:
                self.message = ""
                self.dirty = True
        if not self.dirty:
            return None
        self.fb.clear(DARK)
        self._clear_hits()
        self._paint()
        usage = self.status.get("storage", {})
        warning = (
            "用量未知"
            if usage.get("unknown")
            else (
                "存储预警"
                if usage.get("warning") or usage.get("productFull")
                else ""
            )
        )
        note = self.message or ("处理中" if self.busy else warning)
        if note:
            self.fb.fill_rect(
                self.vp.safe_left, self.vp.y(0), self.vp.usable_w, 20, DARK
            )
            self._text(10, note[:16], GOLD)
        self.dirty = False
        return None

    def tap(self, x: int, y: int) -> None:
        """Uses the exact rendered rectangles and reserves both exit edges."""
        if self.busy:
            return
        act = self.hitmap.hit(x, y, self.vp)
        if act is not None:
            self.dirty = True
            self._act(act)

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
        s = self.status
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
        if act == "settings":
            self._push("settings")
        elif act.startswith("set:"):
            target = act[4:]
            if target == "quit":
                if "config" not in s:
                    self._notify("后台未连接")
                    return
                active = "同桌投掷" if s.get("interactive") else "空闲"
                lines = touch_ui.quit_confirm_lines(
                    active,
                    s.get("webClients", 0),
                    ["完成已受理写入和计算", "取消未结算骰局"],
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
                if "config" not in s and target != "maintenance":
                    self._notify("后台未连接")
                    return
                self._push(target)
        elif act in ("uninstall", "presets", "analysis"):
            self._push(act)
        elif act == "retry":
            self.failed = False
            self.elapsed = 0
        elif act.startswith("ask:"):
            field = act[4:]
            cur = bool(s.get(field, False))
            title, lines = touch_ui.runtime_confirm_lines(field, cur)
            self.confirm = (
                title,
                "background",
                lines,
                {
                    "field": field,
                    "enabled": not cur,
                    "backgroundRevision": s["backgroundRevision"],
                },
            )
            self._push("confirm")
        elif act == "roll":
            self._queue(
                "roll",
                revision=s["revision"],
                generation=s["generation"],
                requestId=secrets.token_hex(16),
            )
        elif act == "edit":
            self.edit = deepcopy(s["config"]["rule"])
            self.base = s["revision"]
            self.group = 0
            self._push("edit")
        elif act == "group":
            self.group = (self.group + 1) % len(self.edit["groups"])
        elif act.startswith(("minus", "plus")):
            sign = 1 if act.startswith("plus") else -1
            key = act[4 if sign == 1 else 5 :]
            g = self.edit["groups"][self.group]
            if key == "sides":
                if "faces" in g:
                    self._notify("加权骰请在网页编辑")
                else:
                    options = rules.STANDARD
                    idx = options.index(g[key]) if g[key] in options else 0
                    g[key] = options[(idx + sign) % len(options)]
            elif key == "count":
                g[key] = max(1, min(100, g[key] + sign))
            else:
                self.edit[key] = max(-10000, min(10000, self.edit[key] + sign))
        elif act == "save" or act.startswith("preset") or act == "reuse":
            if act == "save":
                rule = self.edit
            elif act == "reuse":
                rule = self.history[self.index]["configSnapshot"]
            else:
                rule = s["config"]["presets"][int(act[6:])]["rule"]
            self._queue(
                "config",
                config=s["config"] | {"rule": rule},
                revision=self.base if act == "save" else s["revision"],
                requestId=secrets.token_hex(16),
            )
        elif act == "history":
            self._queue("history")
        elif act == "older":
            if self.index + 1 < len(self.history):
                self.index += 1
            elif self.next:
                self._queue("history", cursor=self.next)
        elif act == "olderBack":
            self.index = max(0, self.index - 1)
        elif act in ("latest", "item"):
            self.detail = (
                s["latest"] if act == "latest" else self.history[self.index]
            )
            self._push("detail")
        elif act in ("target+", "target-"):
            self.target += 1 if act == "target+" else -1
            self.summary = None
        elif act == "preview":
            self._queue(
                "probability", rule=s["config"]["rule"], target=self.target
            )
        elif act == "startupDetail":
            self.check_index += 1
        elif act == "startupRecheck":
            self.check_index = -1
            self._queue(act)
        elif act in ("review", "cancel"):
            self._queue(
                "setup", action=act, approval=s["job"].get("approval", "-")
            )
        elif act in (
            "apply",
            "refresh",
            "clearLogs",
            "clearHistory",
            "keep",
            "purge",
        ):
            text = {
                "apply": ("安装以上软件包", ["写入系统共享目录", "卸载后仍保留"]),
                "refresh": ("刷新软件源索引", ["更新软件源缓存", "不安装软件包"]),
                "clearLogs": ("永久清空日志", ["仅清空本应用日志", "保留历史与配置"]),
                "clearHistory": ("永久清空历史", ["删除全部掷骰记录", "保留配置与预设"]),
                "keep": ("保留配置并卸载", ["保留历史与配置文件", "退出后原厂移除"]),
                "purge": ("删除配置并卸载", ["保留掷骰历史", "下一步二次确认"]),
            }
            title, lines = text[act]
            self.confirm = (
                title,
                act,
                lines,
                {
                    "approval": s.get("job", {}).get("approval", "-"),
                    "generation": s.get("generation"),
                    "last": (s.get("latest") or {}).get("roundId"),
                },
            )
            self._push("confirm")
        elif act == "confirm" and self.confirm:
            _, op, _, payload = self.confirm
            if op == "purge":
                self.confirm = (
                    "再次确认删除配置",
                    "erase",
                    ["即将清除本应用配置", "仅保留掷骰历史"],
                    {},
                )
                self._clear_hits()
            elif op in ("erase", "keep"):
                self._queue("remove", purge=op == "erase")
            elif op == "quit":
                self._queue(
                    "quit",
                    confirm=True,
                    serviceInstance=payload.get("serviceInstance"),
                )
            elif op == "background":
                self._queue(
                    "background",
                    field=payload["field"],
                    enabled=payload["enabled"],
                    backgroundRevision=payload["backgroundRevision"],
                    requestId=secrets.token_hex(16),
                )
            elif op in ("apply", "refresh"):
                self._queue(
                    "setup", action=op, approval=payload.get("approval", "-")
                )
            else:
                self._queue(
                    op,
                    confirm=True,
                    generation=payload.get("generation"),
                    last=payload.get("last"),
                )
