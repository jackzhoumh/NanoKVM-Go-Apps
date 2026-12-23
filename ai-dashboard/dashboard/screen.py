"""SDK-only AI Dashboard client with unified UI, 4-col keyboard and quit."""

from __future__ import annotations

import datetime as dt
import subprocess
import time
from concurrent import futures
from pathlib import Path

import appbase
from shared import lifecycle, port_editor, quota, startup, touch_ui

from . import info, rules

DARK = appbase.rgb565(23, 58, 65)
TEAL = appbase.rgb565(13, 105, 97)
DIM = appbase.rgb565(30, 74, 80)
WHITE = appbase.WHITE
GOLD = appbase.rgb565(255, 205, 106)
MUTED = appbase.rgb565(151, 194, 189)
RED = appbase.rgb565(165, 55, 53)

OP_LABELS = {
    "enroll": ("绑定验证器", ["生成一次性绑定密钥", "请在触屏核对后验证"]),
    "clearLogs": ("永久清空日志", ["仅清空本应用日志", "保留统计与配置"]),
    "clearHistory": ("永久删除历史", ["清除全部统计历史", "保留账号与路由"]),
    "deleteAccount": ("解绑开发者账号", ["仅从本设备移除", "请另在厂商撤销凭据"]),
    "deleteGroup": ("删除模型路由", ["删除选定路由组", "不影响账号配置"]),
    "revoke": ("撤销访问授权", ["立即撤销选定凭据", "客户端将无法继续调用"]),
}

FIELD_LABELS = {
    "autoStartEnabled": "开机自启",
    "backgroundEnabled": "后台运行",
    "externalEnabled": "内网调用访问",
    "historyEnabled": "统计留存",
    "priceAutoUpdate": "定期更新官方价目",
}

SETUP_LABELS = {
    "review": "依赖安装预演",
    "refresh": "刷新软件源索引",
    "apply": "安装预演软件包",
    "cancel": "取消当前预演",
}


def _size(value: int) -> str:
    if value < 1024**2:
        return f"{value / 1024:.1f} KiB"
    return f"{value / 1024**2:.1f} MiB"


def _fit(text: str, max_px: int) -> str:
    """Truncates text by actual glyph width without breaking CJK/ASCII balance."""
    out = []
    used = 0
    for ch in str(text):
        w = 8 if ch.isascii() else 16
        if used + w > max_px:
            break
        out.append(ch)
        used += w
    return "".join(out)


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
                "/etc/ai-dashboard/remove.py",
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
    """Requests only the verified AI Dashboard service, never waits in UI."""
    subprocess.run(
        [
            "/usr/bin/python3",
            "-I",
            "-B",
            "/etc/ai-dashboard/remove.py",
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
        if op == "systemReview":
            from . import setup

            return {"packages": setup.upgrade_review()}
        if op == "remove":
            return {"removed": _remove(cmd["purge"])}
        if op == "setup":
            from . import setup

            return {"job": setup.panel_state({}, cmd)}
        response = info.dispatch(info.PANEL, cmd, timeout=8)
        if op == "state" and "setup" in response:
            if cmd.get("setupView") or response["setup"].get("problem"):
                from . import setup

                response["job"] = setup.panel_state(response["setup"], cmd)
            else:
                response["job"] = {"stage": "waiting"}
        return response
    except (OSError, ValueError, KeyError):
        return {"error": "后台未连接"}


ASSETS = Path(__file__).resolve().parents[1] / "assets"


class Panel:
    """One non-blocking UI loop using only public framebuffer operations."""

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
        with (ASSETS / "glyphs.hex").open(encoding="ascii") as source:
            self.glyphs = bytearray()
            for row in source:
                self.glyphs.extend(bytes.fromhex(row))
        self.draft: dict = {}
        self.one_time = ""
        self.one_time_until = 0.0
        self.binding = False
        self.details: list[str] = []
        self.detail_title = "详情"
        self.history_filters: dict = {}
        self.filter_choices: dict = {}
        self.selected = ""
        self.grant: dict = {}
        self.fields: list = []
        self.field = None
        self.kb: touch_ui.CharKeyboard | None = None
        self.port_editor: port_editor.Editor | None = None
        self.pool = futures.ThreadPoolExecutor(1)
        self.connection = self.pending = self.queued = None
        self.status: dict = {}
        self.failed = self.busy = self.closed = self.quitted = False
        self.view = "home"
        self.page = self.step = self.scope = 0
        self.pages = 1
        self.labels: list[str] = []
        self.caption = ""
        self.elapsed = self.scan = self.until = self.frame = 0.0
        self.dirty = True
        self.message = ""
        self.buttons: list[tuple[appbase.Rect, str]] = []
        self.confirm: dict | None = None

    def close(self) -> None:
        """Drains an already accepted command and releases panel ownership."""
        if self.closed:
            return
        self.closed = True
        self.confirm = self.queued = None
        self.draft.clear()
        self.one_time = ""
        self.kb = None
        self.pool.submit(self._release)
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
        if cmd["op"] == "stop" and res.get("accepted"):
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
        if entry.selected is not None:
            self.selected = entry.selected

    def _push(self, view: str, *, page: int = 0) -> None:
        self._clear_hits()
        self.nav.current.page = self.page
        self.nav.current.selected = self.selected
        self.nav.push(view, page=page, selected=self.selected)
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
        """Replaces current view and clears stale hitboxes."""
        self._clear_hits()
        self.nav.replace(view, page=0, selected=self.selected)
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

    def _result(self, cmd: dict, reply: dict) -> None:
        op = cmd["op"]
        self.busy = self.queued is not None
        self.dirty = True
        if reply.get("quit"):
            self.quitted = True
            self.view = "removed"
            return
        if "error" in reply:
            if self.view == "confirm":
                for key, _, kind in self.fields:
                    if kind == "masked":
                        self.draft.pop(key, None)
                self._pop()
            self.failed = reply.get("startFailed", False)
            self._notify(reply["error"])
        elif op == "state":
            self.status = reply
            self.failed = False
        elif op == "storage":
            self.status["storage"] = reply
        elif op == "startupRecheck":
            self.status.update(reply)
            self.elapsed = 0
        elif op == "systemReview":
            self.detail_title = "升级预演"
            self.details = reply["packages"]
            self._push("details")
        elif op == "refresh":
            self.elapsed = 0
            if self.view != "batch":
                self._push("batch")
        elif op == "history":
            self.detail_title = "历史统计"
            self.details = [f"{k} {v}" for k, v in reply["summary"].items()]
            for point in reply.get("points", []):
                label = dt.datetime.fromtimestamp(point["bucket"], dt.UTC)
                self.details.append(
                    label.strftime("%m-%d %Hh UTC")
                    + " 请求 "
                    + str(point["requests"])
                )
            self._push("details")
        elif op == "webport":
            if self.port_editor:
                self.port_editor.result(reply)
            if "webAccess" in reply:
                self.status["webAccess"] = reply["webAccess"]
            if self.view == "confirm":
                self._pop()
        elif op == "remove":
            if reply.get("removed"):
                self.view = "removed"
            else:
                if self.view == "confirm":
                    self._pop()
                self._notify("卸载未完成")
        elif op == "stop":
            self.quitted = True
            self._release()
            self.view = "removed"
        elif "enrollment" in reply or "issued" in reply:
            self.draft = {}
            self.one_time = reply.get("enrollment", reply.get("issued"))
            self.binding = "enrollment" in reply
            self.one_time_until = time.monotonic() + 90
            if self.view == "confirm":
                self._pop()
            self._push("reveal")
        else:
            self.elapsed = 0
            self.draft = {}
            if op == "clearLogs" and "storage" in reply:
                self.status["storage"] = reply["storage"]
            if self.view == "confirm":
                self._pop()
                if self.view == "form":
                    self._pop()
            self._notify("操作已受理")

    def _poll(self, dt_sec: float) -> None:
        self.scan -= dt_sec
        self.elapsed -= dt_sec
        if self.connection is not None and not self.pending:
            if lifecycle.hold_poll(self.connection) == "quit":
                self.quitted = True
                self.view = "removed"
                self._release()
                return
        if self.pending and self.pending.done():
            try:
                self._result(self.sent, self.pending.result())
            except Exception:  # noqa: BLE001 - sanitize failures
                self.busy = False
                self._notify("操作未完成")
            self.sent = {}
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

    def _text(self, y: int, s: str, color=WHITE, cx=None) -> None:
        text = str(s)
        width = sum(8 if c.isascii() else 16 for c in text)
        x = (self.cx if cx is None else cx) - width // 2
        for c in text:
            n = ord(c)
            size = 1 if c.isascii() else 2
            if 32 <= n < 127:
                start = (n - 32) * 16
            elif 0x4E00 <= n < 0xA000:
                start = 95 * 16 + (n - 0x4E00) * 32
            else:
                self.fb.draw_text(x, self.top + y - 4, "?", color)
                x += 8 * size
                continue
            for row in range(16):
                i = start + row * size
                bits = int.from_bytes(self.glyphs[i : i + size], "big")
                while bits:
                    dx = 8 * size - bits.bit_length()
                    self.fb.put_pixel(x + dx, self.top + y - 8 + row, color)
                    bits ^= 1 << (bits.bit_length() - 1)
            x += 8 * size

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
        for box, (title, act) in zip(rects, items):
            if act in ("save", "kb:done"):
                bg, fg = GOLD, DARK
            elif style == "danger" or act in (
                "set:quit",
                "purge",
                "clearLogs",
                "clearHistory",
                "uninstall",
            ):
                bg, fg = RED, WHITE
            elif act == "confirm" and self.confirm and self.confirm.get("op") in (
                "stop",
                "remove",
                "clearLogs",
                "clearHistory",
                "deleteAccount",
                "deleteGroup",
                "revoke",
            ):
                bg, fg = RED, WHITE
            elif style == "nav":
                bg, fg = DIM, WHITE
            else:
                bg, fg = TEAL, WHITE
            self.fb.fill_rect(box.x, box.y, box.w, box.h, bg)
            max_px = max(24, box.w - 6)
            self._text(box.cy - self.top, _fit(title, max_px), fg, box.cx)
            self.hitmap.add(box, act, label=title, kind=kind)
            self.buttons.append((box, act))

    def _draw_nav(
        self, total: int = 1, *, back_op: str = "nav:back"
    ) -> None:
        self._draw_row(
            touch_ui.NAV_Y,
            touch_ui.Pager.nav_row(total, back_action=back_op),
            style="nav",
        )

    def _lines_screen(self, title: str, lines: list[str]) -> None:
        visible_lines, page, total = touch_ui.Pager.slice_items(
            lines, self.page, 6
        )
        self.page = self.nav.current.page = page
        self.pages = total
        self._header(touch_ui.Pager.header(title, page, total))
        for i, line in enumerate(visible_lines):
            self._text(36 + i * 24, line)
        self._draw_nav(total)

    def _menu(self, title: str, pairs: list[tuple[str, str]]) -> None:
        visible_items, page, total = touch_ui.Pager.slice_items(
            pairs, self.page, 8
        )
        self.page = self.nav.current.page = page
        self.pages = total
        self._header(touch_ui.Pager.header(title[:10], page, total))
        if not visible_items:
            self._text(96, "暂无项目", MUTED)
        for row_idx in range(0, len(visible_items), 2):
            self._draw_row(
                20 + (row_idx // 2) * 44, visible_items[row_idx : row_idx + 2]
            )
        self._draw_nav(total)

    def _edit(self, op: str, fields: list, **values) -> None:
        self.draft = {"op": op, "revision": self.status["revision"], **values}
        self.fields = fields
        self._push("form")

    def _confirm(self, cmd: dict, title: str, lines: list[str]) -> None:
        self.confirm = {"revision": self.status.get("revision"), **cmd}
        self.caption = title
        self.labels = lines or ["请核对后确认"]
        self._push("confirm")

    def _setup(self) -> None:
        snap = self.status.get("setup", {})
        job = self.status.get("job", {})
        stage = job.get("stage")
        if stage == "review":
            plan = job["plan"]
            pages = [
                [
                    "仅新增 系统推荐策略",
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
                        value[j : j + 18] for j in range(0, len(value), 18)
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
            self._draw_row(
                touch_ui.ACTION_Y,
                [("依赖预演", "review"), ("升级预演", "systemReview")],
            )
        self._draw_nav(1)

    def _web_lines(self, s: dict) -> list[str]:
        lines = list(
            s.get("urls") or [s.get("webError") or "未监听", "请检查网络与依赖"]
        )
        if fingerprint := s.get("fingerprint"):
            lines.append("证书 SHA-256")
            lines.extend(
                fingerprint[i : i + 18] for i in range(0, len(fingerprint), 18)
            )
        return lines

    def _account_lines(self, data: dict) -> list[str]:
        use = data["usage"]
        reading = data["reading"]
        info_lines = [
            self.selected,
            rules.PROVIDERS[data["target"]],
            data["model"],
            "额度组 " + data["scope"],
            "调用已配置" if data["callable"] else "未授权调用",
            "查账已配置" if data["billable"] else "查账未授权",
            "已启用" if data["enabled"] else "已停用",
            (
                "每 " + str(data["period"]) + " 秒查询"
                if data["monitor"]
                else "自动查询关"
            ),
            "请求 " + str(use.get("requests", 0)),
            "输入 " + str(use.get("input", "未知")),
            "输出 " + str(use.get("output", "未知")),
            "估价 USD " + str(use.get("estimatedUsd", "未知")),
            "今日账单 USD " + str(reading.get("cost", {}).get("usd", "未知")),
            "官方 Token " + str(reading.get("usage", {}).get("tokens", "未知")),
        ]
        if reading.get("stale"):
            info_lines.append("旧读数 已过期")
        if reading.get("success"):
            info_lines.append(
                "距成功 "
                + str(max(0, int(time.time() - reading["success"])))
                + " 秒"
            )
        if item := reading.get("invoices"):
            info_lines.append(
                "上月已付 USD "
                + str(item.get("paidUsd", "未知"))
                + (" 已过期" if item.get("stale") else "")
            )
        if reading.get("balance"):
            info_lines.append(
                "预付余额 USD "
                + str(reading["balance"].get("prepaidUsd", "未知"))
            )
        for suffix, label in (("Week", "本周"), ("Month", "本月")):
            for key, unit in (("usage", "tokens"), ("cost", "usd")):
                item = reading.get(key + suffix)
                if item:
                    info_lines.append(
                        label
                        + " "
                        + unit
                        + " "
                        + str(item.get(unit, "未知"))
                        + (" 已过期" if item.get("stale") else "")
                    )
        if data.get("rates"):
            _, i_rate, o_rate = data["rates"]
            info_lines.extend(["最高微美元每百万", f"输入 {i_rate}", f"输出 {o_rate}"])
        for what in (
            "model",
            "cost",
            "usage",
            "balance",
            "invoices",
            "costWeek",
            "usageWeek",
            "costMonth",
            "usageMonth",
        ):
            if reason := reading.get(what, {}).get("error"):
                info_lines.append(what + " " + reason)
        if health := data["health"].get("reason"):
            info_lines.append("状态 " + health)
        for item in data.get("windows", []):
            info_lines.append(item["unit"] + " 剩余 " + str(item["remaining"]))
            if item.get("reset"):
                left = int(item["reset"] - time.time())
                info_lines.append(str(left) + " 秒后重置" if left > 0 else "等待刷新")
        return info_lines

    def _paint(self) -> None:
        s, v = self.status, self.view
        if (
            self.busy
            and (self.queued or getattr(self, "sent", {})).get("op")
            in ("remove", "stop")
        ):
            op = (self.queued or getattr(self, "sent", {})).get("op")
            self._header("完全退出" if op == "stop" else "卸载应用")
            self._text(
                104,
                "正在结束网关并退出"
                if op == "stop"
                else "退出后在原厂移除应用",
            )
            return
        if v == "uninstall":
            self._header("卸载应用")
            self._text(38, "卸载保留统计历史")
            self._text(66, "退出后在原厂移除应用", MUTED)
            self._draw_row(108, [("保留配置卸载", "keep")])
            self._draw_row(
                touch_ui.ACTION_Y, [("删除配置卸载", "purge")], style="danger"
            )
            self._draw_nav(1)
            return
        if v == "confirm":
            lines = self.labels or ["请核对后确认"]
            visible_lines, page, total = touch_ui.Pager.slice_items(
                lines, self.page, 4
            )
            self.page = self.nav.current.page = page
            self.pages = total
            self.review_gate.visit(page, total)
            self._header(touch_ui.Pager.header(self.caption[:10], page, total))
            for i, line in enumerate(visible_lines):
                self._text(34 + i * 24, line[:18])
            ready = self.review_gate.ready(total)
            if total > 1 and not ready:
                self._text(134, "请翻页核对全部内容", MUTED)
            else:
                cmd_op = (self.confirm or {}).get("op", "")
                ok_label = "确认退出" if cmd_op == "stop" else "确认"
                style = (
                    "danger"
                    if cmd_op
                    in ("stop", "remove", "clearLogs", "clearHistory", "revoke")
                    else "normal"
                )
                self._draw_row(
                    touch_ui.ACTION_Y, [(ok_label, "confirm")], style=style
                )
            self._draw_nav(total)
            return
        if "accounts" not in s and v not in ("settings", "maintenance"):
            self._header("AI Dashboard")
            self._text(86, "后台未连接" if self.failed else "正在连接设备", MUTED)
            self._draw_row(
                touch_ui.ACTION_Y, [("重试", "retry"), ("设置", "settings")]
            )
            return
        if v == "home":
            self._header("AI Dashboard")
            self._text(42, f"{len(s['accounts'])} 账号 {len(s['groups'])} 路由")
            self._text(
                72,
                "调用已开启" if s["externalEnabled"] else "内网调用已关闭",
                MUTED,
            )
            self._draw_row(108, [("账号", "accounts"), ("用量", "usage")])
            self._draw_row(
                touch_ui.ACTION_Y, [("路由", "groups"), ("授权", "grants")]
            )
            self._draw_row(
                touch_ui.NAV_Y, [("网页", "web"), ("设置", "settings")]
            )
        elif v == "settings":
            self._header("AI 设置")
            for y, items, style in touch_ui.settings_home_rows():
                self._draw_row(y, items, style=style)
        elif v == "runtime":
            auto = bool(s.get("autoStartEnabled", False))
            bg = bool(s.get("backgroundEnabled", False))
            self._header("运行设置")
            self._text(32, f"在线网页 {s.get('webClients', 0)} 个", MUTED)
            self._text(50, "关后台退出无网页30秒停", MUTED)
            self._draw_row(
                64,
                [
                    (
                        "开机自启 " + ("开" if auto else "关"),
                        "ask:autoStartEnabled",
                    )
                ],
            )
            self._draw_row(
                108,
                [
                    (
                        "后台运行 " + ("开" if bg else "关"),
                        "ask:backgroundEnabled",
                    )
                ],
            )
            self._draw_nav(1)
        elif v == "web":
            lines = self._web_lines(s)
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
        elif v == "webport":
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
        elif v == "storage":
            st = s.get("storage", {})
            self._header("存储日志")
            for i, (k, name) in enumerate(
                (
                    ("programBytes", "程序"),
                    ("productBytes", "历史"),
                    ("logBytes", "日志"),
                    ("freeBytes", "剩余"),
                )
            ):
                val = st.get(k)
                self._text(
                    38 + 26 * i,
                    name + " " + (_size(val) if val is not None else "未知"),
                )
            self._draw_row(
                touch_ui.ACTION_Y, [("清空日志", "clearLogs")], style="danger"
            )
            self._draw_nav(1)
        elif v == "setup":
            self._setup()
        elif v == "features":
            self._menu(
                "功能设置",
                [
                    ("验证器", "enroll"),
                    ("价格库", "updates"),
                    (
                        "内网" + ("开" if s["externalEnabled"] else "关"),
                        "externalEnabled",
                    ),
                    (
                        "留存" + ("开" if s["historyEnabled"] else "关"),
                        "historyEnabled",
                    ),
                    ("账号", "accounts"),
                    ("路由", "groups"),
                    ("授权", "grants"),
                    ("用量", "usage"),
                ],
            )
        elif v == "maintenance":
            self._header("应用维护")
            self._text(38, "卸载保留统计历史", MUTED)
            self._text(66, "删除配置需二次确认", MUTED)
            if "accounts" in s:
                self._draw_row(
                    108,
                    [("操作审计", "audit"), ("清空历史", "clearHistory")],
                )
            self._draw_row(
                touch_ui.ACTION_Y, [("卸载应用", "uninstall")], style="danger"
            )
            self._draw_nav(1)
        elif v == "accounts":
            self._menu(
                "账号",
                [
                    ("添加", "new"),
                    ("全刷新", "refreshAll"),
                    ("订阅", "subscriptions"),
                ]
                + [(k, "account:" + k) for k in s["accounts"]],
            )
        elif v == "account":
            self._menu(
                self.selected,
                [
                    ("详情", "info"),
                    ("编辑", "edit"),
                    ("刷新", "refreshOne"),
                    ("解绑", "deleteAccount"),
                    ("历史", "filter"),
                ]
                + (
                    [("核实计费", "verifyBilling")]
                    if s["accounts"]
                    .get(self.selected, {})
                    .get("health", {})
                    .get("billing")
                    else []
                ),
            )
        elif v == "usage":
            self._menu(
                "用量与监控",
                [
                    ("历史筛选", "history"),
                    ("全刷新", "refreshAll"),
                    ("刷新进度", "batch"),
                ]
                + [(k, "usage:" + k) for k in s["accounts"]],
            )
        elif v == "batch":
            batch = s.get("refreshBatch")
            rows = ["暂无刷新记录"]
            if batch:
                rows = [
                    f"总计 {batch['total']} 等待 {batch['waiting']}",
                    f"执行 {batch['running']} 成功 {batch['ok']}",
                    f"失败 {batch['failed']} 跳过 {batch['skipped']}",
                    f"变更 {batch['changed']} 中断 {batch['interrupted']}",
                ]
                rows.extend(
                    f"{k} {v_item}"
                    for k, v_item in batch["items"].items()
                    if v_item not in ("ok", "waiting", "running")
                )
            self._lines_screen("刷新进度", rows)
        elif v == "groups":
            self._menu(
                "模型路由",
                [("新路由", "newGroup"), ("切换记录", "switches")]
                + [(k, "group:" + k) for k in s["groups"]],
            )
        elif v == "group":
            self._menu(
                self.selected,
                [
                    ("详情", "routeInfo"),
                    ("编辑", "editGroup"),
                    ("删除", "deleteGroup"),
                ]
                + (
                    [("核对支出", "reconcile")]
                    if s["groups"]
                    .get(self.selected, {})
                    .get("spending", {})
                    .get("unknownMicros")
                    else []
                ),
            )
        elif v == "grants":
            self._menu(
                "内网授权",
                [("签发", "grant"), ("访问开关", "externalEnabled")]
                + [
                    (g["name"], "grant:" + str(i))
                    for i, g in enumerate(s["grants"])
                ],
            )
        elif v == "grant":
            self._menu(
                self.selected, [("详情", "grantInfo"), ("撤销", "revoke")]
            )
        elif v == "updates":
            u = s["priceUpdate"]
            options = [
                ("价目详情", "versions"),
                ("立即更新", "updatePrices"),
                (
                    "定期" + ("开" if s["priceAutoUpdate"] else "关"),
                    "priceAutoUpdate",
                ),
                ("周期", "interval"),
            ]
            if u["pending"]:
                options.append(("导入确认", "importPrices"))
            if u["previous"]:
                options.append(("上一价目", "rollbackPrices"))
            if u["bundled"] not in (u["sha256"], u["previous"]):
                options.append(("随包价目", "rollbackPrices:bundled"))
            title = "价格数据库"
            if s["pricePaused"]:
                title = "定期已暂停"
            if u["busy"]:
                title = "更新价格中"
            elif u["problem"]:
                title = "价格异常"
            self._menu(title, options)
        elif v == "details":
            rows = []
            for item in self.details:
                clean = str(item)
                rows.extend(clean[i : i + 14] for i in range(0, len(clean), 14))
            self._lines_screen(self.detail_title, rows or ["暂无记录"])
        elif v == "form":
            choices = []
            for i, (key, title, kind) in enumerate(self.fields):
                val = self.draft.get(key, "")
                desc = ("开" if val else "关") if kind == "bool" else ""
                choices.append((title + desc, "field:" + str(i)))
            query = self.draft.get("op") == "history"
            self._menu(
                "历史筛选" if query else "编辑表单",
                choices + [("查询" if query else "核对保存", "save")],
            )
        elif v == "keyboard" and self.kb:
            self._header(self.kb.header())
            self._text(26, self.kb.preview(18))
            for y, items in self.kb.key_rows():
                self._draw_row(y, items, kind="key")
            for y, items, style in self.kb.action_rows():
                self._draw_row(y, items, style=style)
        elif v == "reveal":
            self._header("验证器绑定密钥" if self.binding else "仅显示一次")
            for i in range(0, len(self.one_time), 16):
                self._text(46 + (i // 16) * 24, self.one_time[i : i + 16])
            if self.binding:
                self._draw_row(touch_ui.ACTION_Y, [("输入动态码验证", "bind")])
            self._draw_row(touch_ui.NAV_Y, [("关闭", "hide")], style="nav")

    def draw(self, dt_sec: float) -> bool | None:
        """Repaints snapshots without blocking on network or disk."""
        self.guard.beat()
        if not self.guard.current():
            self.queued = None
            return False
        self._poll(dt_sec)
        if self.view == "removed" or self.quitted:
            self.queued = None
            return False
        if self.one_time and time.monotonic() > self.one_time_until:
            self.one_time = ""
            if self.view == "reveal":
                self._pop()
        self.frame += dt_sec
        if self.frame >= 0.45:
            self.frame = 0
            self.step = 2 - self.step
            self.dirty |= self.view == "home"
        if self.until > 0:
            self.until -= dt_sec
            if self.until <= 0:
                self.message = ""
                self.dirty = True
        if not self.dirty:
            return None
        self.fb.clear(DARK)
        self._clear_hits()
        self._paint()
        usage = self.status.get("storage", {})
        warning = ""
        if usage.get("unknown"):
            warning = "用量未知"
        elif usage.get("warning") or usage.get("productFull"):
            warning = "存储预警"
        note = self.message or ("处理中" if self.busy else warning)
        if note:
            self.fb.fill_rect(
                self.vp.safe_left, self.vp.y(0), self.vp.usable_w, 20, DARK
            )
            self._text(10, note[:14], GOLD)
        self.dirty = False
        return None

    def tap(self, x: int, y: int) -> None:
        """Matches painted targets while leaving both edge gestures untouched."""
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
                    self._confirm(
                        cmd,
                        "更改网页端口",
                        [f"首选端口 {cmd['port']}", "保存后下次启动生效"],
                    )
            return
        if self.view == "keyboard" and self.kb:
            result = self.kb.act(act)
            if result == "done":
                name, _, kind = self.field
                value = self.kb.value
                if kind == "int":
                    if not value.isdecimal() or len(value) > 10:
                        self._notify("请输入数字")
                        return
                    value = int(value)
                elif kind == "otp":
                    if not value.isdecimal() or len(value) != 6:
                        self._notify("请输入6位数字")
                        return
                elif kind == "list":
                    value = [x.strip() for x in value.split(",") if x.strip()]
                self.draft[name] = value
                self.kb = None
                self._pop()
            elif result == "cancel":
                self.kb = None
                self._pop()
            else:
                self._clear_hits()
            return
        s = self.status
        if act == "nav:back":
            if self.view == "form":
                self.draft = {}
            elif self.view == "confirm":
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
            return
        if act.startswith("set:"):
            target = act[4:]
            if target == "quit":
                if "accounts" not in s:
                    self._notify("后台未连接")
                    return
                active_n = len(s.get("active", []))
                refresh_n = len(s.get("refreshing", []))
                active_txt = (
                    f"{active_n} 调用 {refresh_n} 刷新"
                    if active_n or refresh_n
                    else "空闲"
                )
                lines = touch_ui.quit_confirm_lines(
                    active_txt,
                    s.get("webClients", 0),
                    ["停止接收新调用", "结束在途连接与网关", "保留审计与历史记录"],
                )
                self._confirm(
                    {
                        "op": "stop",
                        "serviceInstance": s.get("serviceInstance"),
                    },
                    "确认完全退出",
                    lines,
                )
            elif target == "startup":
                self._push("setup")
            elif target in (
                "runtime",
                "web",
                "storage",
                "features",
                "maintenance",
            ):
                if "accounts" not in s and target != "maintenance":
                    self._notify("后台未连接")
                    return
                self._push(target)
            return
        if act.startswith("ask:"):
            field = act[4:]
            cur = bool(s.get(field, False))
            title, lines = touch_ui.runtime_confirm_lines(field, cur)
            self._confirm({"op": "runtime", field: not cur}, title, lines)
            return
        op, _, key = act.partition(":")
        if op == "retry":
            self.failed = False
            self.elapsed = 0
        elif op in ("new", "edit"):
            a = s["accounts"].get(self.selected, {}) if op == "edit" else {}
            self._edit(
                "account",
                [
                    ("name", "别名", "text"),
                    ("target", "接口", "target"),
                    ("model", "模型", "text"),
                    ("scope", "额度组", "text"),
                    ("call", "调用密钥", "masked"),
                    ("billing", "查账密钥", "masked"),
                    ("project", "项目标识", "masked"),
                    ("enabled", "启用", "bool"),
                    ("monitor", "监控", "bool"),
                    ("multiPeriod", "周月查询", "bool"),
                    ("period", "周期秒", "int"),
                    ("budget", "预算美元", "int"),
                    ("warn", "提醒比例", "int"),
                    ("clearCall", "清调用", "bool"),
                    ("clearBilling", "清查账", "bool"),
                ],
                name=self.selected if a else "",
                ref=a.get("ref"),
                target=a.get("target", "responses"),
                model=a.get("model", ""),
                scope=a.get("scope", ""),
                enabled=a.get("enabled", True),
                monitor=a.get("monitor", False),
                multiPeriod=a.get("multiPeriod", False),
                period=a.get("period", 300),
                budget=a.get("budget", 0),
                warn=a.get("warn", 80),
            )
        elif op in ("newGroup", "editGroup"):
            g = s["groups"].get(self.selected, {}) if op == "editGroup" else {}
            self._edit(
                "group",
                [
                    ("name", "模型别名", "text"),
                    ("members", "逗号顺序", "list"),
                    ("selected", "锁定账号", "text"),
                    ("auto", "自动", "bool"),
                    ("inputPriceMicros", "输入微元", "int"),
                    ("outputPriceMicros", "输出微元", "int"),
                    ("monthCents", "月限美分", "int"),
                    ("mappingApproved", "跨平台确认", "bool"),
                ],
                name=self.selected if g else "",
                members=g.get("members", []),
                selected=g.get("selected", ""),
                auto=g.get("auto", False),
                inputPriceMicros=g.get("inputPriceMicros", 0),
                outputPriceMicros=g.get("outputPriceMicros", 0),
                monthCents=g.get("monthCents", 0),
            )
        elif op == "grant" and key:
            self.grant = s["grants"][int(key)]
            self.selected = self.grant["name"]
            self._push("grant")
        elif op == "grant":
            self._edit(
                "grant",
                [
                    ("name", "用途", "text"),
                    ("role", "权限", "role"),
                    ("groups", "逗号分组", "list"),
                    ("days", "有效天数", "int"),
                    ("accountTotals", "跨组累计", "bool"),
                    ("officialReadings", "官方读数", "bool"),
                ],
                role="invoke",
                days=30,
                groups=[],
            )
        elif op in rules.PRICE_ACTIONS:
            u = s["priceUpdate"]
            cmd = {"op": op}
            lines = ["获取官方价目", "验证后空闲生效"]
            if op == "importPrices":
                offer = u["pending"]
                if not offer:
                    self._notify("请在网页重新上传")
                    return
                cmd.update(uploadId=offer["uploadId"], sha256=offer["sha256"])
            elif op == "rollbackPrices":
                bundled = key == "bundled"
                cmd.update(
                    bundled=bundled,
                    sha256=u["bundled" if bundled else "previous"],
                )
            if op != "updatePrices":
                lines = (
                    ["请核对 SHA-256"]
                    + [cmd["sha256"][i : i + 16] for i in range(0, 64, 16)]
                    + ["成功后暂停定期更新"]
                )
            self._confirm(
                cmd,
                {
                    "importPrices": "导入价格",
                    "updatePrices": "更新价格",
                    "rollbackPrices": "回退价格",
                }[op],
                lines,
            )
        elif op == "interval":
            self._edit(
                "runtime",
                [("priceUpdateHours", "周期小时", "int")],
                priceUpdateHours=s["priceUpdateHours"],
            )
        elif op == "field":
            self.field = self.fields[int(key)]
            name, title, kind = self.field
            val = self.draft.get(name, "")
            if kind == "bool":
                self.draft[name] = not val
            elif kind == "choice":
                options = self.filter_choices[name]
                index = options.index(val) if val in options else 0
                self.draft[name] = options[(index + 1) % len(options)]
                self._notify(self.draft[name] or "全部")
            elif kind in ("role", "target"):
                options = (
                    list(rules.PROVIDERS)
                    if kind == "target"
                    else ["invoke", "stats", "admin"]
                )
                val = options[(options.index(val) + 1) % len(options)]
                self.draft[name] = val
                self._notify(val)
            else:
                initial = ",".join(val) if kind == "list" else str(val)
                self.kb = touch_ui.CharKeyboard(
                    title,
                    initial,
                    numeric=kind in ("int", "otp"),
                    masked=kind in ("masked", "otp"),
                    max_len=6 if kind == "otp" else 4096,
                )
                self._push("keyboard")
        elif op == "save" and self.draft.get("op") == "history":
            self.history_filters = {
                k: self.draft.get(k, "") for k, _, _ in self.fields
            }
            filters = {k: v for k, v in self.history_filters.items() if v}
            try:
                for k in ("start", "end"):
                    if k in filters:
                        date = dt.datetime.strptime(
                            filters[k], "%Y%m%d"
                        ).replace(tzinfo=dt.UTC)
                        filters[k] = int(date.timestamp()) + (
                            86400 if k == "end" else 0
                        )
                if "account" in filters:
                    filters["account"] = s["accounts"][filters["account"]][
                        "ref"
                    ]
                if "groupRef" in filters:
                    filters["groupRef"] = s["groups"][filters["groupRef"]]["id"]
            except (ValueError, KeyError, OverflowError):
                self._notify("核对日期或选项")
                return
            self._queue("history", filters=filters)
        elif op == "save":
            lines = []
            for name, title, kind in self.fields:
                val = self.draft.get(name, "")
                if kind in ("masked", "otp"):
                    val = "已输入" if val else "未输入"
                line = f"{title} {val}"
                lines.extend(line[i : i + 13] for i in range(0, len(line), 13))
            if self.draft["op"] == "group":
                for name in self.draft.get("members", []):
                    a = s["accounts"].get(name, {})
                    lines.extend(
                        [
                            name,
                            a.get("target", "未知"),
                            a.get("model", "待核对"),
                        ]
                    )
                lines.extend(
                    [
                        "单价为每百万",
                        "Token 微美元",
                        "零上限禁止调用",
                        "核对目标及费用",
                    ]
                )
            self._confirm(self.draft, "确认变更", lines)
        elif op == "confirm":
            cmd = self.confirm
            if not cmd:
                self._pop()
                return
            self.confirm = None
            if cmd["op"] == "remove" and cmd["purge"] and not cmd.get("again"):
                self.confirm = dict(cmd, again=True)
                self.caption = "再次确认删配置"
                self.labels = ["即将清除本应用配置", "仅保留统计历史"]
                self.page = self.nav.current.page = 0
                self.review_gate.reset()
                self._clear_hits()
            else:
                self._queue(**cmd, confirmed=True)
        elif op == "cancelEdit":
            self.confirm = None
            self._pop()
        elif op == "hide":
            self.one_time = ""
            self._pop()
        elif op == "bind":
            self.one_time = ""
            self._pop()
            self._edit("bind", [("otp", "动态码", "otp")])
        elif op in ("account", "usage", "group") and key:
            self.selected = key
            if op == "usage":
                self._act("info")
            else:
                self._push(op)
        elif op in (
            "info",
            "routeInfo",
            "grantInfo",
            "audit",
            "switches",
            "versions",
        ):
            self.details = []
            titles = {
                "info": "账号详情",
                "routeInfo": "路由详情",
                "grantInfo": "授权详情",
                "audit": "操作审计",
                "switches": "切换记录",
                "versions": "价目详情",
            }
            self.detail_title = titles[op]
            if op == "info":
                data = s["accounts"].get(self.selected, {})
            elif op == "routeInfo":
                data = s["groups"].get(self.selected, {})
            elif op == "grantInfo":
                data = self.grant
            elif op == "versions":
                u = s["priceUpdate"]
                source = {
                    "bundled": "随包",
                    "official": "官方",
                    "offline": "导入",
                }
                self.details = [
                    source[u["source"]] + " 可计价 " + str(u["models"]),
                    "周期 " + str(s["priceUpdateHours"]) + " 小时",
                    "定期" + ("开启" if s["priceAutoUpdate"] else "暂停"),
                    "genai-prices.pydantic.dev",
                ]
                for k, title in (
                    ("last", "检查"),
                    ("success", "成功"),
                    ("next", "下次"),
                ):
                    value = (
                        time.strftime("%m-%d %H:%M", time.localtime(u[k]))
                        if u[k]
                        else "--"
                    )
                    if k == "next" and u[k] == 0:
                        value = "首次使用后"
                    self.details.append(title + " " + value)
                self.details.append("SHA-256")
                self.details.extend(
                    u["sha256"][i : i + 16] for i in range(0, 64, 16)
                )
                self.details.extend(
                    [
                        "RelayKit v0.3.9",
                        "GenAI Prices Go v0.4.0",
                        "uPlot 1.6.32",
                        "程序随安装包升级",
                        "请在网页上传价目",
                    ]
                )
                if u["problem"]:
                    self.details[:0] = [
                        u["problem"][i : i + 11]
                        for i in range(0, len(u["problem"]), 11)
                    ]
                self._push("details")
                return
            else:
                data = dict(enumerate(s[op]))
            if op == "info" and data:
                self.details = self._account_lines(data)
            elif op == "routeInfo" and data:
                self.details = [
                    self.selected,
                    "自动" if data["auto"] else "手动",
                    "首选 "
                    + (
                        data["members"][0] if data["auto"] else data["selected"]
                    ),
                    "组内顺序",
                ] + data["members"]

                def alias(ref):
                    return next(
                        (
                            k
                            for k, a in s["accounts"].items()
                            if a["ref"] == ref
                        ),
                        "无",
                    )

                for active in s.get("active", []):
                    if active["group"] == self.selected:
                        self.details.append("在途 " + alias(active["ref"]))
                recent = data.get("recent") or {}
                self.details.extend(
                    [
                        "最近 " + alias(recent.get("account")),
                        recent.get("model", "暂无结果"),
                        recent.get("outcome", ""),
                    ]
                )
                for item in s.get("switches", []):
                    if item.get("groupRef") == data["id"]:
                        self.details.append("切换 " + item["reason"])
                        break
                b = data.get("spending", {})
                for k, label in (
                    ("limit", "月限"),
                    ("used", "结算"),
                    ("held", "在途"),
                    ("unknown", "未知"),
                    ("remaining", "可用"),
                ):
                    self.details.append(
                        label + " USD " + str(b.get(k + "Micros", 0) / 1e6)
                    )
            else:
                for k, val in data.items():
                    if k != "ref":
                        self.details.append(str(k) + " " + str(val))
            self._push("details")
        elif op == "cancel":
            self._queue(
                "setup",
                action="cancel",
                approval=s.get("job", {}).get("approval", "-"),
            )
        elif op in ("review", "refresh", "apply"):
            cmd = dict(
                op="setup",
                action=op,
                approval=s.get("job", {}).get("approval", "-"),
            )
            self._confirm(cmd, "确认依赖操作", [SETUP_LABELS[op], "请核对后继续"])
        elif op == "startupDetail":
            self.check_index += 1
        elif op in ("systemReview", "startupRecheck"):
            self.check_index = -1
            self._queue(op)
        elif op in ("refreshAll", "refreshOne"):
            self._queue(
                "refresh", name=self.selected if op == "refreshOne" else ""
            )
        elif op == "subscriptions":
            self.detail_title = "个人订阅"
            self.details = [
                item
                for k, v in rules.RESTRICTIONS.items()
                for item in (k, v, rules.SITES[k])
            ]
            self._push("details")
        elif op == "verifyBilling":
            a = s["accounts"][self.selected]
            self._confirm(
                dict(op=op, name=self.selected, ref=a["ref"], verified=True),
                "确认恢复计费",
                [self.selected, "已核实官方计费", "解除计费暂停"],
            )
        elif op == "reconcile":
            b = s["groups"][self.selected]["spending"]
            self._edit(
                op,
                [
                    ("actualMicros", "实付微元", "int"),
                    ("verified", "已核账", "bool"),
                ],
                name=self.selected,
                period=b["period"],
                unknownMicros=b["unknownMicros"],
            )
        elif op in ("history", "filter"):
            self.filter_choices = dict(
                account=["", *s["accounts"]],
                vendor=["", *rules.PROVIDERS],
                groupRef=["", *s["groups"]],
                bucket=["hour", "day", "week", "month"],
                model=[
                    "",
                    *sorted({a["model"] for a in s["accounts"].values()}),
                ],
                project=[
                    "",
                    *sorted({a["scope"] for a in s["accounts"].values()}),
                ],
            )
            values = {"bucket": "hour", **self.history_filters}
            if op == "filter":
                values["account"] = self.selected
            self._edit(
                "history",
                [
                    ("account", "账号", "choice"),
                    ("vendor", "平台", "choice"),
                    ("model", "模型", "choice"),
                    ("groupRef", "路由", "choice"),
                    ("project", "额度组", "choice"),
                    ("start", "始年月日", "int"),
                    ("end", "末年月日", "int"),
                    ("bucket", "周期", "choice"),
                ],
                **values,
            )
        elif op in (
            "externalEnabled",
            "historyEnabled",
            "priceAutoUpdate",
        ):
            label = FIELD_LABELS[op]
            cur = bool(s.get(op, False))
            self._confirm(
                {"op": "runtime", op: not cur},
                "变更功能设置",
                [
                    f"{label} {'开启' if cur else '关闭'} -> {'关闭' if cur else '开启'}",
                    "仅提交当前开关",
                ],
            )
        elif op in ("keep", "purge"):
            self._confirm(
                {"op": "remove", "purge": op == "purge"},
                "确认卸载应用",
                [
                    "保留统计历史",
                    "退出后在原厂移除应用",
                    "删除配置" if op == "purge" else "保留配置",
                ],
            )
        elif op in OP_LABELS:
            cmd = {"op": op}
            if op == "revoke":
                cmd["ref"] = self.grant["ref"]
            if op.startswith("delete"):
                cmd["name"] = self.selected
            title, base_lines = OP_LABELS[op]
            lines = (
                [self.selected, *base_lines]
                if "name" in cmd or op == "revoke"
                else list(base_lines)
            )
            self._confirm(cmd, title, lines)
        elif act in (
            "accounts",
            "usage",
            "batch",
            "groups",
            "grants",
            "web",
            "updates",
            "uninstall",
        ):
            self._push(act)
