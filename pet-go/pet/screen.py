"""SDK-only Pet client with unified layout, cyclic paging and active quit."""

from __future__ import annotations

import json
import math
import secrets
import subprocess
from concurrent import futures
from pathlib import Path

import appbase
from shared import lifecycle, port_editor, quota, startup, touch_ui

from . import home, info, life, motion, rules

DARK = appbase.rgb565(23, 58, 65)
TEAL = appbase.rgb565(13, 105, 97)
DIM = appbase.rgb565(30, 74, 80)
WHITE = appbase.WHITE
GOLD = appbase.rgb565(255, 205, 106)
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
                "/etc/pet-go/remove.py",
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
    """Requests only the verified Pet service, never waits in the UI loop."""
    subprocess.run(
        [
            "/usr/bin/python3",
            "-I",
            "-B",
            "/etc/pet-go/remove.py",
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
            info.PANEL, cmd, timeout=20 if op == "chat" else 6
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


ASSETS = Path(__file__).resolve().parents[1] / "assets"
COLORS = (0x03CD, 0xF4C5, 0x43F9, 0xDB33, 0x8317)
SKY = (0xB75D, 0x9E7F, 0xFE93)
GRASS = (0xB731, 0x65FC, 0xED6D)
AUTO = {"wander": "游走", "nap": "打盹", "greet": "招呼"}
PHRASES = ("你好呀", "今天开心吗", "讲个小故事", "想玩什么")
MENU_ITEMS = [
    ("伙伴", "pets"),
    ("照料", "care"),
    ("娱乐", "games"),
    ("成长", "growth"),
    ("物品", "items"),
    ("陪伴", "chat"),
    ("领养", "adopt"),
    ("设置", "settings"),
]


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
        atlas = json.loads((ASSETS / "sprites.json").read_bytes())
        self.palette = atlas["palette"]
        self.sprites = atlas["sprites"]
        self.pool = futures.ThreadPoolExecutor(1)
        self.connection = self.pending = self.queued = None
        self.status: dict = {}
        self.failed = self.busy = self.closed = self.quitted = False
        self.view = "home"
        self.page = self.step = self.scope = 0
        self.pages = 1
        self.group = "manual"
        self.elapsed = self.scan = self.until = self.frame = 0.0
        self.dirty = True
        self.message = ""
        self.motion_time = 0.0
        self.preview_pose = 0
        self.buttons: list[tuple[appbase.Rect, str]] = []
        self.confirm = None
        self.port_editor: port_editor.Editor | None = None
        self.outbound: dict = {}
        self.lines: list[str] = []

    def close(self) -> None:
        """Drains an already accepted command and releases panel ownership."""
        if self.closed:
            return
        self.closed = True
        if (
            not self.quitted
            and self.queued
            and self.queued["op"] not in ("setup", "remove", "quit")
        ):
            self.pool.submit(self._request, self.queued)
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

    def _push(self, view: str, *, page: int = 0) -> None:
        self._clear_hits()
        self.nav.current.page = self.page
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
        """Replaces current view cleanly and clears stale hitboxes."""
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

    def _result(self, cmd: dict, reply: dict) -> None:
        op = cmd["op"]
        self.dirty = True
        if reply.get("quit"):
            self.quitted = True
            self.view = "removed"
            return
        if op not in ("state", "storage"):
            self.busy = False
            self.elapsed = 0
        if op == "webport":
            if self.port_editor:
                self.port_editor.result(reply)
            if "webAccess" in reply:
                self.status["webAccess"] = reply["webAccess"]
            return
        if reply.get("error"):
            if reply.get("startFailed"):
                self.failed = True
                self.status = {}
                self.nav.reset("home")
                self._sync_from_nav()
            self._notify(reply["error"])
            return
        if op == "quit":
            if reply.get("accepted"):
                self.quitted = True
                self.view = "removed"
            else:
                self._notify(reply.get("error") or "退出失败")
            return
        if op == "startupRecheck":
            self.status.update(reply)
            return
        if op == "state":
            if reply.get("current") != self.status.get("current"):
                self.nav.reset("home")
                self._sync_from_nav()
            self.status = reply
        elif op in ("storage", "clearLogs"):
            self.status["storage"] = reply.get("storage", reply)
            if op == "clearLogs":
                if self.view == "confirm":
                    self._pop()
                self._notify("日志已清空")
        elif op == "previewImport":
            self._confirm_action(
                "恢复家园备份",
                "commitImport",
                [
                    f"将恢复 {reply['incoming']} 宠 {reply['memories']} 记忆",
                    "将保留当前恢复点",
                ],
                id=reply["id"],
                digest=reply["digest"],
            )
        elif op == "commitImport":
            self.nav.reset("home")
            self._sync_from_nav()
            self._notify("已恢复家园")
        elif op == "setup":
            if self.view == "confirm":
                self._pop()
            if self.view != "setup":
                self._push("setup")
            self._notify("请等待检查")
        elif op == "remove":
            if reply.get("removed"):
                self.view = "removed"
            else:
                self._notify("卸载未完成")
        elif op == "runtime":
            self.status.update(reply)
            if self.view == "confirm":
                self._pop()
            self._notify("运行设置已保存")
        elif op in ("chat", "memories"):
            if self.status.get("current") == cmd["petId"]:
                lines = (
                    reply.get("items", [])
                    if op == "memories"
                    else [reply["text"]]
                )
                self.lines = [
                    s[j : j + 10] for s in lines for j in range(0, len(s), 10)
                ]
                if self.view == "external":
                    self._pop()
                self._push("response")
        else:
            self._notify(reply.get("result", "已完成"))
            if op in ("select", "adopt"):
                self.nav.reset("home")
                self._sync_from_nav()
            elif op in ("startGame", "stopGame"):
                if self.view != "games":
                    self._push("games")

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
            except Exception:  # noqa: BLE001 - sanitize failures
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
            if act in ("feed", "adopt"):
                bg, fg = GOLD, DARK
            elif style == "danger" or act in (
                "set:quit",
                "purge",
                "clearLogs",
                "uninstall",
            ):
                bg, fg = RED, WHITE
            elif act == "confirm" and self.confirm and self.confirm[1] in (
                "quit",
                "purge",
                "erase",
                "clearLogs",
            ):
                bg, fg = RED, WHITE
            elif style == "nav":
                bg, fg = DIM, WHITE
            else:
                bg, fg = TEAL, WHITE
            self.fb.fill_rect(box.x, box.y, box.w, box.h, bg)
            self._text(box.cy - self.top, title, fg, box.cx)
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

    def _pet(self):
        return self.status.get("pets", {}).get(self.status.get("current"))

    def _grid(self, title: str, options: list[tuple[str, str]]) -> None:
        visible_items, page, total = touch_ui.Pager.slice_items(
            options, self.page, 8
        )
        self.page = self.nav.current.page = page
        self.pages = total
        self._header(touch_ui.Pager.header(title, page, total))
        if not visible_items:
            self._text(96, "暂无可选项", MUTED)
        for row_idx in range(0, len(visible_items), 2):
            self._draw_row(
                20 + (row_idx // 2) * 44, visible_items[row_idx : row_idx + 2]
            )
        self._draw_nav(total)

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

    def _sprite(self, pet: dict, cx: int, y: int, scale: int) -> None:
        palette = self.palette | {chr(256): COLORS[pet["color"]]}
        self.fb.draw_sprite(
            cx - 24 * scale,
            self.top + y,
            self.sprites[pet["kind"]],
            palette,
            scale,
        )

    def _garden(self) -> None:
        s = self.status
        pet = self._pet()
        sky, floor = SKY[s["scene"]], GRASS[s["scene"]]
        self.fb.fill_rect(self.area.x, self.top + 20, self.area.w, 80, sky)
        self.fb.fill_rect(self.area.x, self.top + 100, self.area.w, 26, floor)
        self.fb.fill_rect(self.cx + 42, self.top + 38, 36, 7, WHITE)
        self.fb.fill_rect(self.cx + 50, self.top + 32, 16, 6, WHITE)
        if not pet:
            self._sprite({"kind": "fox", "color": 0}, self.cx, 24, 2)
            self._header("Pet 宠物家园")
            self._text(142, "请领养你的第一只伙伴")
            self._draw_row(
                touch_ui.NAV_Y, [("领养", "adopt"), ("设置", "settings")]
            )
            return
        self._header(pet["name"] + " 星币 " + str(s["coins"]))
        others = [p for uid, p in s["pets"].items() if uid != s["current"]]
        dx_friend = min(68, self.vp.usable_w // 2 - 26)
        for i, other in enumerate(others[:2]):
            self._sprite(
                other, self.cx + (-dx_friend if i == 0 else dx_friend), 64, 1
            )
        moving = pet["policy"]["auto"]["wander"] and not (
            pet["paused"] or s["vacation"]
        )
        if self.view == "previewPose" or pet.get("pose"):
            index = (
                self.preview_pose if self.view == "previewPose" else pet["pose"]
            )
            name, period, dx, dy, _r, _p, _y, limb, _b, prop = motion.pose(
                pet["kind"], index
            )
            phase = 2 * math.pi * self.motion_time * 1000 / period
            swing = math.sin(phase)
            wave = (1 - math.cos(phase)) / 2
            x = self.cx + round(dx * swing)
            y = max(20, min(30, 24 - round(dy * wave)))
            self._sprite(pet, x, y, 2)
            if prop:
                self._text(42 - round(limb * wave / 7), prop, GOLD, x + 54)
            if self.view == "previewPose":
                self._text(144, name, GOLD)
                self._draw_row(
                    touch_ui.NAV_Y,
                    [
                        ("上个", "priorPose"),
                        ("返回", "nav:back"),
                        ("下个", "nextPose"),
                    ],
                    style="nav",
                )
                return
        else:
            self._sprite(pet, self.cx, 24 + (self.step if moving else 0), 2)
        if s["vacation"] or pet["paused"]:
            label = "休假中" if s["vacation"] else "已暂停"
        elif s.get("speech", {}).get("text"):
            label = s["speech"]["text"][:10]
        elif pet.get("state"):
            needs = pet["state"]["needs"]
            label = f"饱腹 {int(needs['food'])} 心情 {int(needs['joy'])}"
        else:
            label = "核心不可用"
        self._text(138, label)
        self._draw_row(
            touch_ui.ACTION_Y,
            [
                ("喂食", "feed") if s.get("core") else ("伙伴", "pets"),
                ("娱乐", "games"),
                ("互动", "menu"),
            ],
        )
        self._draw_row(
            touch_ui.NAV_Y,
            [("照料", "care"), ("成长", "growth"), ("设置", "settings")],
        )

    def _settings_home(self) -> None:
        self._header("Pet 设置")
        for y, items, style in touch_ui.settings_home_rows():
            self._draw_row(y, items, style=style)

    def _runtime(self) -> None:
        s = self.status
        auto = bool(s.get("autoStartEnabled", False))
        bg = bool(s.get("backgroundEnabled", False))
        self._header("运行设置")
        self._text(32, f"在线网页 {s.get('webClients', 0)} 个", MUTED)
        self._text(50, "网页常驻" if bg else "末页退出等30秒停服", MUTED)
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
        for addr in s.get("urls", []):
            lines.append(addr)
            if s.get("shortcut"):
                host = addr.split("//")[1].split(":")[0]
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
        for i, (label, key) in enumerate(
            (
                ("程序", "programBytes"),
                ("家园", "productBytes"),
                ("日志", "logBytes"),
                ("剩余", "freeBytes"),
            )
        ):
            v = usage.get(key)
            self._text(
                38 + 26 * i, label + " " + (_size(v) if v is not None else "未知")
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
            self._draw_row(touch_ui.ACTION_Y, [("依赖预演", "review")])
        self._draw_nav(1)

    def _features(self) -> None:
        s = self.status
        pet = self._pet()
        self._header("功能设置")
        self._text(
            36,
            ("主宠 " + pet["name"]) if pet else "尚未领养伙伴",
            MUTED,
        )
        self._text(
            64,
            "外部对话已连接" if s.get("companion") else "仅本地陪伴短句",
            MUTED,
        )
        if pet:
            self._draw_row(
                108, [("行为开关", "policy"), ("陪伴对话", "chat")]
            )
            self._draw_row(
                touch_ui.ACTION_Y,
                [
                    ("结束假期" if s.get("vacation") else "家园休假", "vacation"),
                    ("家园备份", "archives"),
                ],
            )
        else:
            self._draw_row(
                touch_ui.ACTION_Y,
                [("领养伙伴", "adopt"), ("家园备份", "archives")],
            )
        self._draw_nav(1)

    def _maintenance(self) -> None:
        self._header("应用维护")
        self._text(38, "卸载保留家园存档", MUTED)
        self._text(66, "删除配置需二次确认", MUTED)
        if self.status.get("generation"):
            self._draw_row(108, [("家园备份", "archives")])
        self._draw_row(
            touch_ui.ACTION_Y, [("卸载应用", "uninstall")], style="danger"
        )
        self._draw_nav(1)

    def _chat(self) -> None:
        s = self.status
        visible_phrases, page, total = touch_ui.Pager.slice_items(
            PHRASES, self.page, 2
        )
        self.page = self.nav.current.page = page
        self.pages = total
        self._header(touch_ui.Pager.header("陪伴", page, total))
        self._text(
            38, "已配置外部服务" if s.get("companion") else "仅本地短句", MUTED
        )
        for i, phrase in enumerate(visible_phrases):
            self._draw_row(64 + i * 44, [(phrase, "say:" + phrase)])
        self._draw_row(touch_ui.ACTION_Y, [("长期记忆", "memories")])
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
            self._text(34 + i * 22, line[:18])
        ok_label = "确认退出" if op == "quit" else "确定"
        style = (
            "danger"
            if op in ("quit", "purge", "erase", "clearLogs")
            else "normal"
        )
        self._draw_row(
            touch_ui.ACTION_Y, [(ok_label, "confirm")], style=style
        )
        self._draw_nav(total)

    def _paint(self) -> None:
        s, view, pet = self.status, self.view, self._pet()
        if (
            self.busy
            and (self.queued or getattr(self, "sent", {})).get("op")
            in ("remove", "quit")
        ):
            op = (self.queued or getattr(self, "sent", {})).get("op")
            self._header("完全退出" if op == "quit" else "卸载应用")
            self._text(
                104,
                "正在保存家园并退出"
                if op == "quit"
                else "退出后在原厂移除应用",
            )
            return
        if view == "uninstall":
            self._header("卸载应用")
            self._text(38, "卸载保留家园存档")
            self._text(66, "退出后在原厂移除应用", MUTED)
            self._draw_row(108, [("保留配置卸载", "keep")])
            self._draw_row(
                touch_ui.ACTION_Y, [("删除配置卸载", "purge")], style="danger"
            )
            self._draw_nav(1)
        elif view == "confirm":
            self._confirm()
        elif not s.get("generation") and view not in (
            "settings",
            "maintenance",
        ):
            self._header("Pet")
            self._text(86, "等待家园服务", MUTED)
            self._draw_row(
                touch_ui.ACTION_Y, [("重试", "retry"), ("设置", "settings")]
            )
        elif view == "settings":
            self._settings_home()
        elif view == "maintenance":
            self._maintenance()
        elif s.get("dataError") and view == "home":
            self._header("Pet 存档异常")
            self._text(86, "已保护原件 请核对挂载")
            self._draw_row(touch_ui.NAV_Y, [("设置", "settings")])
        elif view in ("home", "previewPose"):
            self._garden()
        elif view == "menu":
            self._grid("互动菜单", MENU_ITEMS)
        elif view == "runtime":
            self._runtime()
        elif view == "webport":
            self._webport()
        elif view == "web":
            self._web()
        elif view == "setup":
            self._setup()
        elif view == "storage":
            self._storage()
        elif view == "features":
            self._features()
        elif view == "archives":
            self._header("家园备份")
            self._draw_row(64, [("保存本机备份", "saveHome")])
            self._draw_row(108, [("预览本机备份", "restore:manual")])
            self._draw_row(
                touch_ui.ACTION_Y, [("预览恢复点", "restore:rollback")]
            )
            self._draw_nav(1)
        elif view == "adopt":
            self._grid(
                "选择物种",
                [
                    (name, "adopt:" + kind)
                    for kind, (name, _) in rules.SPECIES.items()
                ],
            )
        elif not pet:
            self._header("Pet")
            self._text(78, "请先领养伙伴")
            self._draw_row(touch_ui.ACTION_Y, [("领养", "adopt")])
            self._draw_nav(1)
        elif view == "pets":
            self._grid(
                "切换主宠",
                [
                    (p["name"][:4], "select:" + uid)
                    for uid, p in s["pets"].items()
                ],
            )
        elif view == "care":
            if s.get("core"):
                self._grid("照料", [(v, k) for k, v in rules.ACTIONS.items()])
            else:
                self._lines_screen("照料", ["核心不可用", "暂时无法进行照料"])
        elif view == "games":
            game = s.get("game")
            if game:
                self._header(game["name"] + " " + str(game["seconds"]) + "s")
                self._text(32, game["note"][:18])
                self._text(50, "进度 " + str(game["hits"]), MUTED)
                for row_idx, base_k in enumerate((0, 3)):
                    y_off = 64 + row_idx * 44
                    rects = touch_ui.row_rects(self.vp, y_off, 3)
                    for offset, box in enumerate(rects):
                        k = base_k + offset
                        cell = game["cells"][k]
                        self.fb.fill_rect(
                            box.x, box.y, box.w, box.h, TEAL if cell else DIM
                        )
                        if cell:
                            self._text(
                                box.cy - self.top, cell, WHITE, box.cx
                            )
                            act = "cell:" + str(k)
                            self.hitmap.add(box, act, label=cell)
                            self.buttons.append((box, act))
                self._draw_row(touch_ui.ACTION_Y, [("结束本局", "stopGame")])
                self._draw_nav(1)
            else:
                self._grid(
                    "娱乐", [(v, "game:" + k) for k, v in rules.GAMES.items()]
                )
        elif view == "journey":
            story = pet["life"]
            options = [
                ("一起玩", "friends"),
                ("配对", "pairing"),
                ("谱系", "tree"),
                ("学习" + ("开" if story["learning"] else "关"), "learning"),
                (
                    "不死" + ("开" if pet["state"]["immortal"] else "关"),
                    "immortal",
                ),
                ("自动照料", "carePlan"),
                ("任务领奖", "daily"),
                ("读信", "letter"),
                ("孵蛋", "egg"),
                ("重孵", "rehatch"),
                ("旅行", "destinations"),
                ("动作", "previewPose"),
            ]
            self._grid("伙伴生活", options)
        elif view in ("friends", "pairing"):
            self._grid(
                "选择伙伴",
                [
                    (p["name"][:4], "peer:" + key)
                    for key, p in s["pets"].items()
                    if key != s["current"]
                ],
            )
        elif view == "destinations":
            self._grid(
                "旅行消耗15精力",
                [(v, "trip:" + str(i)) for i, v in enumerate(life.PLACES)],
            )
        elif view == "tree":
            detail = pet["activity"]
            names = [s["pets"][key]["name"] for key in pet["life"]["parents"]]
            self._lines_screen(
                "伙伴谱系",
                [
                    "性格 " + detail["nature"] + " " + detail["branch"],
                    "偏好 " + detail["preference"],
                    "双亲 " + (" ".join(names) or "初代"),
                    "后代 "
                    + str(
                        sum(
                            s["current"] in p["life"]["parents"]
                            for p in s["pets"].values()
                        )
                    ),
                    detail["period"] + " " + detail["weather"],
                    "今日进度 " + str(detail["task"]) + "/3",
                ],
            )
        elif view == "carePlan":
            data = pet["life"]
            options = [
                (
                    rules.ACTIONS[k] + ("开" if k in data["enabled"] else "关"),
                    "assist:" + k,
                )
                for k in life.CARE
            ]
            options += [
                (
                    "离线" + ("开" if data["offline"] else "关"),
                    "assist:offline",
                ),
                ("日限" + str(data["limit"]), "assist:limit"),
                ("全部关", "assist:off"),
            ]
            self._grid("自动照料", options)
        elif view == "growth":
            self._header(pet["name"])
            self._text(
                32,
                pet.get("activity", pet.get("state") or {}).get(
                    "stage", "核心不可用"
                ),
            )
            state = pet.get("state") or {}
            if state:
                needs = state["needs"]
                self._text(52, f"健康 {needs['health']} 精力 {needs['energy']}")
                self._text(72, f"水分 {needs['water']} 清洁 {needs['hygiene']}")
                self._text(
                    92,
                    f"赢得 {pet['wins']} 局 徽章 {len(pet['medals'])}",
                    MUTED,
                )
            self._draw_row(
                108,
                [
                    ("恢复" if pet["paused"] else "暂停", "pause"),
                    ("结束假期" if s["vacation"] else "休假", "vacation"),
                ],
            )
            self._draw_row(touch_ui.ACTION_Y, [("伙伴生活", "journey")])
            self._draw_nav(1)
        elif view == "items":
            self._header(f"背包 星币 {s['coins']}")
            for i, (key, (title, cost)) in enumerate(rules.SHOP.items()):
                self._draw_row(
                    20 + 44 * i,
                    [
                        (
                            f"{title}{s['inventory'][key]} 买{cost}币",
                            "buy:" + key,
                        )
                    ],
                )
            self._draw_row(
                touch_ui.ACTION_Y,
                [("换装", "color"), ("场景", "scene"), ("领奖", "claim")],
            )
            self._draw_nav(1)
        elif view == "policy":
            self._header("行为开关")
            self._text(36, "点击切换开关或继承", MUTED)
            self._draw_row(
                64, [("家园默认" if self.scope else "当前宠物", "scope")]
            )
            self._draw_row(
                108, [("手动", "manual"), ("自主", "auto"), ("需求", "needs")]
            )
            self._draw_nav(1)
        elif view == "switches":
            fields = {
                "manual": rules.ACTIONS,
                "needs": rules.NEEDS,
                "auto": AUTO,
            }
            values = (
                s["defaults"][self.group]
                if self.scope
                else pet["overrides"].get(self.group, {})
            )
            self._grid(
                "家园默认" if self.scope else "单宠覆盖",
                [
                    (
                        title
                        + {True: "开", False: "关", None: "继"}[
                            values.get(key)
                        ],
                        "rule:" + key,
                    )
                    for key, title in fields[self.group].items()
                ],
            )
        elif view == "chat":
            self._chat()
        elif view == "external":
            cfg = s.get("companion")
            if not cfg or cfg.get("grant") != self.outbound.get("grant"):
                self._pop()
                self._notify("授权已变化")
                self._chat()
                return
            self._header("确认外发至模型")
            address = cfg["endpoint"].split("/")[2]
            for i in range(3):
                chunk = address[18 * i : 18 * i + 18]
                if chunk:
                    self._text(34 + i * 20, chunk)
            self._text(98, self.outbound["text"][:10])
            self._text(
                122, "发送物种" + ("及记忆" if cfg["recall"] else ""), MUTED
            )
            if len(address) <= 54:
                self._draw_row(touch_ui.ACTION_Y, [("发送", "sendChat")])
            else:
                self._text(156, "请在网页操作", MUTED)
            self._draw_nav(1)
        elif view == "response":
            self._lines_screen("陪伴", self.lines or ["还没有记忆"])

    def draw(self, dt: float) -> bool | None:
        """Draws changed screens and animates the selected species at low cost."""
        self.guard.beat()
        if not self.guard.current():
            self.queued = None
            return False
        self._poll(dt)
        if self.view == "removed" or self.quitted:
            self.queued = None
            return False
        self.motion_time += dt
        if self.view == "previewPose" or (
            self.view == "home" and (self._pet() or {}).get("pose")
        ):
            self.dirty = True
        self.frame += dt
        if self.frame >= 0.45:
            self.frame = 0
            self.step = 2 - self.step
            self.dirty |= self.view == "home"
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

    def _command(self, op: str, **args) -> None:
        s = self.status
        self._queue(
            op,
            revision=s["revision"],
            generation=s["generation"],
            petId=s["current"],
            requestId=secrets.token_hex(16),
            args=args,
        )

    def _confirm_action(
        self, title: str, op: str, lines: list[str], **args
    ) -> None:
        self.confirm = (
            title,
            "family",
            lines,
            (
                op,
                args,
                self.status["generation"],
                self.status["revision"],
                self.status["current"],
            ),
        )
        self._push("confirm")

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
        s, p = self.status, self._pet()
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
            return
        if act.startswith("set:"):
            target = act[4:]
            if target == "quit":
                if not s.get("generation"):
                    self._notify("后台未连接")
                    return
                active = (
                    "小游戏进行中"
                    if s.get("game")
                    else "外部对话已授权"
                    if s.get("companion")
                    else "空闲"
                )
                lines = touch_ui.quit_confirm_lines(
                    active,
                    s.get("webClients", 0),
                    ["保存家园与离开时间", "撤销临时授权释放资源"],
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
                if not s.get("generation") and target != "maintenance":
                    self._notify("后台未连接")
                    return
                self._push(target)
            return
        if act.startswith("ask:"):
            field = act[4:]
            cur = bool(s.get(field, False))
            title, lines = touch_ui.runtime_confirm_lines(field, cur)
            self.confirm = (
                title,
                "runtime",
                lines,
                {
                    "field": field,
                    "enabled": not cur,
                    "runRevision": s["runRevision"],
                },
            )
            self._push("confirm")
            return
        op, _, key = act.partition(":")
        if act in ("nextPose", "priorPose", "previewPose"):
            self.preview_pose = (
                (self.preview_pose + (1 if act == "nextPose" else -1))
                % len(motion.POSES)
                if act != "previewPose"
                else 0
            )
            self.motion_time = 0
            if self.view != "previewPose":
                self._push("previewPose")
            return
        if act in (
            "menu",
            "care",
            "growth",
            "games",
            "items",
            "chat",
            "adopt",
            "pets",
            "uninstall",
            "policy",
            "journey",
            "friends",
            "pairing",
            "tree",
            "carePlan",
            "destinations",
            "archives",
        ):
            self._push(act)
            return
        if act == "saveHome":
            self._confirm_action(
                "替换本机备份", "backup", ["用当前家园覆盖本机备份"]
            )
            return
        if op == "restore":
            self._command("previewImport", slot=key)
            return
        if act in ("daily", "letter"):
            self._command(act)
            return
        if act in ("immortal", "learning"):
            owner = p["state"] if act == "immortal" else p["life"]
            self._confirm_action(
                "修改伙伴设置",
                act,
                ["调整当前伙伴行为设置"],
                enabled=not owner[act],
            )
            return
        if act in ("egg", "rehatch"):
            if act == "egg":
                self._confirm_action(
                    "孵化新伙伴",
                    "incubate",
                    ["孵化同种新伙伴蛋"],
                    kind=p["kind"],
                )
            else:
                self._confirm_action(
                    "保留纪念重孵", "rehatch", ["保留原伙伴纪念并重孵"]
                )
            return
        if op == "peer":
            if self.view == "pairing":
                self._confirm_action(
                    "伙伴配对",
                    "pair",
                    ["与" + s["pets"][key]["name"] + "配对"],
                    target=key,
                )
            else:
                self._command("social", target=key)
            return
        if op == "trip":
            self._command("travel", destination=int(key))
            return
        if op == "assist":
            data = p["life"]
            actions = set(data["enabled"])
            offline = data["offline"]
            limit = data["limit"]
            if key == "off":
                actions.clear()
                limit = 0
            elif key == "limit":
                limit = limit % 12 + 1
            elif key == "offline":
                offline = not offline
            else:
                actions.symmetric_difference_update({key})
            self._confirm_action(
                "授权自动照料",
                "autoCare",
                ["更新当前宠物自动照料"],
                actions=sorted(actions),
                limit=limit,
                offline=offline,
            )
            return
        if act == "retry":
            self.failed = False
            self.elapsed = 0
        elif op == "adopt":
            self._command("adopt", kind=key)
        elif op == "select":
            self._command("select", target=key)
        elif op == "game":
            self._command("startGame", key=key)
        elif op == "cell" and s.get("game"):
            self._command(
                "move",
                id=s["game"]["id"],
                step=s["game"]["step"],
                cell=int(key),
            )
        elif act == "stopGame":
            self._command(act, id=s["game"]["id"])
        elif op == "buy":
            self._command(op, item=key)
        elif act in ("pause", "vacation"):
            self._command(
                act,
                enabled=not (p["paused"] if act == "pause" else s["vacation"]),
            )
        elif act in ("color", "scene"):
            if act == "color":
                self._command("look", color=(p["color"] + 1) % len(COLORS))
            else:
                self._command("look", scene=(s["scene"] + 1) % len(home.SCENES))
        elif act in rules.ACTIONS or act == "claim":
            self._command(act)
        elif act == "scope":
            self.scope = not self.scope
        elif act in ("manual", "auto", "needs"):
            self.group = act
            self._push("switches")
        elif op == "rule":
            default = s["defaults"][self.group][key]
            value = p["overrides"].get(self.group, {}).get(key)
            new = (
                not default
                if self.scope
                else {None: True, True: False, False: None}[value]
            )
            self._command(
                "policy",
                group=self.group,
                field=key,
                scope="home" if self.scope else "pet",
                enabled=new,
            )
        elif act == "memories":
            self._queue("memories", petId=s["current"])
        elif op == "say":
            self.outbound = {
                "revision": s["revision"],
                "generation": s["generation"],
                "petId": s["current"],
                "text": key,
                "grant": s["companion"].get("grant"),
            }
            if self.outbound["grant"]:
                self._push("external")
            else:
                self._queue("chat", **self.outbound)
        elif act == "sendChat":
            self._queue("chat", **self.outbound)
        elif act == "startupDetail":
            self.check_index += 1
        elif act == "startupRecheck":
            self.check_index = -1
            self._queue(act)
        elif act in ("review", "cancel"):
            self._queue(
                "setup", action=act, approval=s["job"].get("approval", "-")
            )
        elif act in ("apply", "refresh", "clearLogs", "keep", "purge"):
            text = {
                "apply": ("安装以上软件包", ["写入系统共享目录", "卸载后仍保留"]),
                "refresh": ("刷新软件源索引", ["更新软件源缓存", "不安装软件包"]),
                "clearLogs": ("永久清空日志", ["仅清空本应用日志", "保留家园与配置"]),
                "keep": ("保留配置并卸载", ["保留家园存档和配置", "退出后原厂移除"]),
                "purge": ("删除配置并卸载", ["保留家园存档", "下一步二次确认"]),
            }
            title, lines = text[act]
            self.confirm = (
                title,
                act,
                lines,
                {"approval": s.get("job", {}).get("approval", "-")},
            )
            self._push("confirm")
        elif act == "confirm" and self.confirm:
            _, action, _, payload = self.confirm
            if action == "family":
                op_name, args, generation, revision, uid = payload
                self._pop()
                if (generation, revision, uid) != (
                    s["generation"],
                    s["revision"],
                    s["current"],
                ):
                    self._notify("家园已更新")
                else:
                    self._command(op_name, confirm=True, **args)
            elif action == "purge":
                self.confirm = (
                    "再次确认删除配置",
                    "erase",
                    ["即将清除本应用配置", "仅保留家园存档"],
                    {},
                )
                self._clear_hits()
            elif action in ("keep", "erase"):
                self._queue("remove", purge=action == "erase")
            elif action == "quit":
                self._queue(
                    "quit",
                    confirm=True,
                    serviceInstance=payload.get("serviceInstance"),
                )
            elif action == "runtime":
                self._queue(
                    "runtime",
                    field=payload["field"],
                    enabled=payload["enabled"],
                    runRevision=payload["runRevision"],
                    requestId=secrets.token_hex(16),
                )
            elif action in ("apply", "refresh"):
                self._queue(
                    "setup", action=action, approval=payload.get("approval", "-")
                )
            else:
                self._queue(action, confirm=True)
