"""Native, paged, non-blocking controls including offline emergency recovery."""

from __future__ import annotations

import copy
import datetime as dt
import queue
import subprocess
import threading
import time
from pathlib import Path

import appbase
from shared import lifecycle, port_editor, quota, startup, touch_ui

from . import glyphs
from .codec import LOCAL, decode, encode, rpc

BG = (17, 37, 60)
ROW = (34, 61, 87)
NAV_BG = (24, 52, 76)
DANGER_BG = (128, 42, 34)
DISABLED_BG = (26, 44, 63)
LIGHT = (227, 242, 249)
MUTED = (145, 178, 198)
MINT = (90, 232, 204)
DANGER = (255, 196, 178)
WARN = (255, 208, 91)
OPS = "/usr/local/libexec/clash-go/ops"
NAMES = {"local": "本机", "usb": "USB", "lan": "局域网"}
REASONS = {
    "busy": "请先停止网络接管",
    "unavailable": "核对权限和服务",
    "unknown": "无法核实",
    "changed": "方案变化请重查",
    "changes": "涉及升级或移除",
    "audit": "检查包管理状态",
    "space": "空间不足",
    "index": "缺少软件源索引",
    "noCandidate": "没有候选版本",
    "interrupted": "上次操作中断",
    "command": "核对网络与包管理",
    "missing": "缺失",
    "incompatible": "版本不兼容",
    "shadow": "同名遮蔽",
    "broken": "加载异常",
    "selfTest": "自检失败",
}


def _local(verb, args=None, *extra):
    result = subprocess.run(
        [OPS, verb, *extra],
        check=False,
        input=encode(args or {}),
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        cwd="/",
        env={},
        timeout=600 if verb == "uninstall" else 85,
    )
    if result.returncode:
        raise ValueError()
    return decode(result.stdout)


def _fetch(action, data):
    if action == "web":
        from shared import shortcut
        from . import system

        entry = shortcut.Shortcut(system.LAYOUT, data.get("port"))
        return entry.route if entry.available(system.RECORD, system.ID) else ""
    if action in ("storage", "logs/clear"):
        try:
            return rpc(LOCAL, {"action": action, **data}, timeout=8)
        except FileNotFoundError:
            return _local(action, data)
    if action == "uninstall":
        return _local(
            "uninstall", {}, "--purge-confirmed" if data["purge"] else "--keep"
        )
    if action in ("setup-launch", "setup-status"):
        return _local(action, data)
    if action in ("inspect", "optional", "reopen"):
        from . import network, packages

    if action in ("inspect", "reopen") and not data.get("fresh"):
        snapshot = _local("reopen" if action == "reopen" else "startup-inspect")
        if action == "reopen" and "caps" not in snapshot:
            return snapshot
        if "caps" not in snapshot:
            return {"job": snapshot}
        snapshot["caps"]["launcher"] = packages.launcher()
        snapshot["links"] = network.management()
        return snapshot
    if action in ("optional", "inspect"):
        from shared import setup, webport

        state = _local("setup-status")
        if state.get("stage") in (
            *setup.WORKING,
            "review",
            "blocked",
        ) and not data.get("fresh"):
            return {"job": state}
        from . import system

        caps = _local("inspect")
        caps["launcher"] = packages.launcher()
        return {
            "caps": caps,
            "preferredPort": webport.preference(system.LAYOUT)["preferredPort"],
            "links": network.management() if action == "inspect" else [],
        }
    if data.get("grant"):
        _local("approve-bypass", data.pop("grant"))
    if action == "start":
        return _local(action, data)
    if action == "stop" and not data.get("serviceInstance"):
        return _local("offline-exit")
    if action == "boot":
        result = rpc(LOCAL, {"action": "plans", "kind": "boot", **data})
        return rpc(
            LOCAL,
            {
                "action": "plans/" + result["planId"] + "/apply",
                "baseRevision": data["baseRevision"],
            },
        )
    return rpc(
        LOCAL,
        {"action": action, **data},
        timeout={"status": 2, "updates/apply": 350}.get(action, 85),
    )


class _Review(Exception):
    """Cold start needs an explicit dependency or interface decision."""


def _worker(tasks, results, stopped, guard):
    connection = None
    try:
        while not stopped.is_set():
            try:
                item = tasks.get(timeout=0.25)
            except queue.Empty:
                if connection and lifecycle.hold_poll(connection) == "quit":
                    connection.close()
                    connection = None
                    if not stopped.is_set():
                        results.put(("_quit", True))
                    return
                continue
            if item is None:
                return
            action, data = item
            try:
                if not guard.current(force=True):
                    return
                if connection:
                    status = lifecycle.hold_poll(connection)
                    if status == "quit":
                        connection.close()
                        connection = None
                        if not stopped.is_set():
                            results.put(("_quit", True))
                        return
                    if action == "uninstall" or status == "closed":
                        connection.close()
                        connection = None
                if action == "reopen" and connection is None:

                    def start():
                        reply = _fetch("reopen", {})
                        if not reply.get("starting"):
                            raise _Review(reply)

                    connection = lifecycle.connect_panel(
                        lambda: lifecycle.hold(LOCAL),
                        start,
                        lambda: stopped.is_set() or not guard.current(),
                        guard=guard,
                    )
                    action = "status"
                if action == "status" and connection is None:
                    try:
                        connection = lifecycle.hold(LOCAL)
                        guard.bind(connection)
                    except OSError:
                        if not guard.valid:
                            return
                        if (
                            guard.service
                            and "coldStart" in data
                            and lifecycle.service_phase(guard.service)
                            in ("inactive", "failed")
                        ):
                            action = "start"
                            raise
                value = _fetch(action, data)
            except _Review as review:
                action, value = "inspect", review.args[0]
            except Exception:  # noqa: BLE001 - redact all device errors
                value = None
            if not stopped.is_set():
                results.put((action, value))
    finally:
        if connection:
            connection.close()


class Screen:
    """Unified Clash touchscreen panel with cyclic paging and nav history."""

    def __init__(self, ctx: appbase.AppContext):
        self.ctx = ctx
        self.vp = touch_ui.Viewport.from_context(ctx)
        self.hitmap = touch_ui.HitMap()
        self.buttons: list[tuple[appbase.Rect, object]] = []
        self.nav = touch_ui.NavStack("home")
        self.review_gate = touch_ui.ReviewGate()
        self.launch_at = startup.origin()
        self.waiting_at = None
        self.starting = False
        self.guard = lifecycle.PanelGuard(Path(__file__).absolute().parents[1])
        self.text = glyphs.Text()
        self.state: dict = {}
        self.usage: dict = {}
        self.web_route = ""
        self.edit_hours = False
        self.port_editor: port_editor.Editor | None = None
        self.busy = False
        self.active_request: str | None = None
        self.inspect_pending = False
        self.refresh = 0.0
        self.scan = 0.0
        self.setup_wait = False
        self.code_value = ""
        self.code_until = 0.0
        self.groups_data: dict = {}
        self.active_group: dict | None = None
        self.external_view: dict = {}
        self.inspect_data: dict = {}
        self.optional_caps: dict = {}
        self.setup_job: dict = {}
        self.wifi_scan_data: dict = {}
        self.subscription_id: str | None = None
        self.confirm_spec: dict | None = None
        self.info_title = ""
        self.info_lines: list[str] = []
        self.info_actions: list[tuple[str, object]] = []
        self.done = False
        self.dirty = True
        self.page = "Clash"
        self.rows: list = []
        self.offset = 0
        self.tasks, self.results = queue.Queue(1), queue.Queue(1)
        self.stop = threading.Event()
        self.thread = threading.Thread(
            target=_worker,
            daemon=True,
            args=(self.tasks, self.results, self.stop, self.guard),
        )
        self.thread.start()
        self._request("reopen" if self.guard.service else "status")

    @property
    def screen(self) -> str:
        return self.nav.current.screen

    def _clear_hits(self) -> None:
        self.hitmap.clear()
        self.buttons = []

    def _enter(self, name: str, *, selected=None, state=None) -> None:
        self._clear_hits()
        self.nav.push(name, page=0, selected=selected, state=state)
        self.review_gate.reset()
        self.dirty = True

    def _replace(self, name: str, *, selected=None, state=None) -> None:
        self._clear_hits()
        self.nav.replace(name, page=0, selected=selected, state=state)
        self.review_gate.reset()
        self.dirty = True

    def _reset_home(self) -> None:
        self._clear_hits()
        self.nav.reset("home")
        self.review_gate.reset()
        self.dirty = True

    def _go_back(self) -> None:
        self._clear_hits()
        if len(self.nav.entries) <= 1 and self.screen == "home":
            self.done = True
            return
        if self.screen == "confirm":
            self.confirm_spec = None
        self.nav.pop("home")
        self.review_gate.reset()
        self.dirty = True

    def _request(self, action: str, **data) -> None:
        if action == "inspect" and self.screen == "home" and not self.state:
            if self.busy and self.active_request not in ("storage", "status"):
                return
            self._enter("checking")
            if self.busy:
                self.inspect_pending = True
                return
        if not self.busy:
            if action in ("start", "reopen"):
                self.starting = True
            if action == "status" and self.starting:
                data["coldStart"] = self.launch_at
            self.active_request = action
            self.tasks.put_nowait((action, data))
            self.busy = self.dirty = True

    def _open_confirm(
        self,
        title: str,
        lines: list[str],
        callback,
        *,
        confirm_label: str = "确认执行",
        danger: bool = False,
        require_review: bool = False,
        replace: bool = False,
    ) -> None:
        self.confirm_spec = {
            "title": title,
            "lines": list(lines),
            "callback": callback,
            "confirm_label": confirm_label,
            "danger": danger,
            "require_review": require_review,
        }
        if replace:
            self._replace("confirm")
        else:
            self._enter("confirm")

    def _open_info(
        self, title: str, lines: list[str], actions=None, *, replace=False
    ) -> None:
        self.info_title = title
        self.info_lines = list(lines)
        self.info_actions = list(actions or [])
        if replace:
            self._replace("info")
        else:
            self._enter("info")

    def _open_settings(self) -> None:
        self._enter("settings")

    def _open_quit(self) -> None:
        instance = self.state.get("serviceInstance")
        revision = self.state.get("activeRevision")
        applied = self.state.get("appliedScopes") or {}
        scopes = " ".join(NAMES[k] for k in applied) or "未接管"
        impacts = [
            f"当前接管 {scopes}",
            (
                "将回切待确认换网"
                if self.state.get("trialId")
                else "撤销临时接管并停内核"
            ),
        ]
        lines = touch_ui.quit_confirm_lines(
            "代理运行" if self.state else "待机",
            self.state.get("webClients", 0),
            impacts,
        )
        self._open_confirm(
            "确认完全退出",
            lines,
            lambda: self._request(
                "stop",
                confirm=True,
                serviceInstance=instance,
                baseRevision=revision,
            ),
            confirm_label="完全退出",
            danger=True,
        )

    def _open_runtime_toggle(self, field: str) -> None:
        rev = self.state["activeRevision"]
        current = bool(self.state.get(field, True))
        extra = (
            "关闭后无人时撤销接管并停服"
            if field == "backgroundEnabled" and current
            else ""
        )
        title, lines = touch_ui.runtime_confirm_lines(field, current, extra)
        self._open_confirm(
            title,
            lines,
            lambda: self._request(
                "runtime",
                field=field,
                enabled=not current,
                baseRevision=rev,
                runRevision=self.state.get("runRevision", 0),
            ),
            confirm_label="确认修改",
        )

    def _open_web(self) -> None:
        if not self.state:
            self._open_info("网页访问", ["后台未运行", "请先启动管理服务"])
            return
        if not self.state.get("address"):
            self._enter("web")
            return
        self._request(
            "web", port=self.state.get("webAccess", {}).get("activePort")
        )

    def _edit_port(self) -> None:
        self.port_editor = port_editor.Editor(self.state)
        self._enter("webport")

    def _port_key(self, key: str) -> None:
        self.dirty = True
        if key == "返":
            self._go_back()
            return
        cmd = self.port_editor.act(key)
        if cmd:
            cmd.pop("op")
            self._request(
                "webport", baseRevision=self.state["activeRevision"], **cmd
            )

    def _toggle_scope(self, side: str) -> None:
        rev = self.state["activeRevision"]
        scopes = copy.deepcopy(self.state.get("appliedScopes") or {})
        if side in scopes:
            del scopes[side]
        else:
            source = self.state.get("desired", {}).get(side)
            if not source and side != "local":
                self._open_info(
                    "需要授权",
                    ["请先在网页配置接口与名单"],
                    [("网页访问", self._open_web)],
                )
                return
            scopes[side] = source or {"ports": {"mixed": 7890}}
        self._request("plans", kind="network", baseRevision=rev, scopes=scopes)

    def _wifi_approval(
        self, action: str, rev: int, label: str, **fields
    ) -> None:
        if fields.get("enabled") is False:
            self._open_confirm(
                "关闭无线",
                ["可能中断管理连接", "请在 60 秒内确认"],
                lambda: self._request(action, baseRevision=rev, **fields),
                danger=True,
            )
            return
        targets = self.state.get("wifiTargets", [])
        if not targets:
            self._open_info("选择验证目标", ["请先在网页批准验证目标"])
            return
        self.nav.current.state["wifi_pending"] = (action, rev, label, fields)
        self._enter("wifi_targets")

    def _review_plan(self, plan: dict) -> None:
        if (
            not plan
            or plan.get("needsFallback")
            or plan.get("kind") != "network"
        ):
            self._open_info("变更审查", ["请在网页完成策略预览"])
            return
        details = [f"修订 {plan['baseRevision']} · {plan['mode']}"]
        grant = None
        for key, entry in plan["after"].items():
            if entry.get("singleArm"):
                details.extend(
                    [
                        "同口旁路专项批准",
                        entry["device"],
                        "上游 " + entry["nextHop"],
                        entry["network"],
                        (
                            "地址伪装"
                            if entry.get("masquerade", True)
                            else "保留源地址"
                        ),
                    ]
                )
                grant = {
                    "scope": entry,
                    "baseline": plan["networkBaseline"],
                    "expiry": time.monotonic() + 110,
                }
            if entry.get("udp"):
                details.append("授权 UDP")
            if entry.get("ipv6"):
                details.append("授权 IPv6")
            if entry.get("dnsPort"):
                details.append("DNS " + str(entry["dnsPort"]))
            details.append(NAMES[key] + " " + entry.get("path", "off"))
            if "address" in entry:
                details.append(entry["address"])
            details.extend(
                f"{k} {v}" for k, v in entry.get("ports", {}).items()
            )
        details.extend(
            "关闭 " + NAMES[k] for k in plan["before"] if k not in plan["after"]
        )
        self._open_confirm(
            "变更审查",
            details,
            lambda: self._request(
                "plans/" + plan["planId"] + "/apply",
                baseRevision=plan["baseRevision"],
                grant=grant,
            ),
            confirm_label="批准应用",
            require_review=True,
        )

    def _setup_handle(self, job: dict) -> None:
        from shared import setup

        self.setup_job = job
        stage = job.get("stage")
        self.setup_wait = stage in setup.WORKING
        if self.setup_wait:
            self.refresh = 0.0
            self._enter("setup_wait")
        elif stage == "review":
            self._enter("setup_review")
        elif stage == "blocked":
            self._enter("setup_blocked")
        elif stage == "checked":
            self._request("optional" if self.state else "inspect", fresh=True)
        else:
            self._go_back()

    def _receive(self, action: str, result) -> None:
        self.busy = False
        self.active_request = None
        self.dirty = True
        if action == "_quit":
            self.done = True
            self._clear_hits()
            return
        if action == "inspect":
            self.starting = False
        if action in ("start", "reopen"):
            self._reset_home()
            if result is None:
                self.starting = False
                self._open_info(
                    "启动未完成",
                    ["请检查依赖和恢复记录"],
                    [("重试", lambda: self._request("reopen"))],
                )
            else:
                self._request("status")
            return
        if self.inspect_pending and action in ("storage", "status"):
            self.inspect_pending = False
            if action == "storage":
                self.usage = result or {"unknown": True}
            if self.screen == "checking" and not (
                action == "status" and result
            ):
                self._request("inspect")
                return
        if action == "storage":
            self.usage = result or {"unknown": True}
            return
        if action == "logs/clear" and result and "freedBytes" in result:
            self.usage = result["storage"]
            self._open_info(
                "日志已清空",
                [f"已释放 {result['freedBytes'] / 1024:.1f} KiB"],
                replace=True,
            )
            return
        if action == "status":
            if result and result.get("quitPhase") in ("accepted", "draining"):
                self.done = True
                self._clear_hits()
                return
            if result and "storage" in result:
                self.starting = False
                self.usage = result["storage"]
            old_trial = self.state.get("trialId")
            old_address = self.state.get("address")
            self.state = result or {}
            if self.screen == "web" and old_address != self.state.get(
                "address"
            ):
                self.web_route = ""
                if self.state.get("address"):
                    self._open_web()
            if self.screen == "checking" and self.state:
                self._reset_home()
            elif (
                self.state.get("trialId")
                and not old_trial
                and self.screen == "confirm"
            ):
                self._replace("network")
            return
        if action == "uninstall":
            if result is None:
                self._open_info(
                    "卸载未完成", ["请核对日志和设备状态"], replace=True
                )
            else:
                self.done = True
                self._clear_hits()
            return
        if action == "stop":
            if not result or result.get("accepted") is not True:
                self._open_info(
                    "退出未完成",
                    ["请核对实例和补装任务", "检查网络恢复状态"],
                    [("重试退出", self._open_quit)],
                    replace=True,
                )
            else:
                self.state = {}
                self.done = True
                self._clear_hits()
            return
        if result is None:
            self._open_info(
                "操作未完成",
                ["请核对依赖、权限与网络状态"],
                [("完全退出", self._open_quit)],
            )
            return
        if action == "runtime":
            self.state.update(result)
            if self.screen == "confirm":
                self._go_back()
        elif action.startswith("pairings") or action == "realtime":
            self._accounts_result(action, result)
        elif action == "webport":
            if self.port_editor:
                self.port_editor.result(result)
            if "webAccess" in result:
                self.state["webAccess"] = result["webAccess"]
        elif action == "web":
            self.web_route = result
            if self.screen != "web":
                self._enter("web")
        elif action == "code":
            self.code_value = result["code"]
            self.code_until = time.monotonic() + 120
            self._enter("code")
        elif action == "external/review" and "draft" in result:
            self.external_view = result
            self._enter("external")
        elif action.startswith("external/"):
            self._open_info(
                "外部控制",
                [result.get("status", "操作已完成")],
                [("重新查看", lambda: self._request("external/review"))],
                replace=True,
            )
        elif action in ("plan", "plans"):
            self._review_plan(result)
        elif action == "groups":
            self.groups_data = result
            self._enter("groups")
        elif action == "wifi/scan":
            self.wifi_scan_data = result
            self._enter("wifi_scan")
        elif action == "probes":
            self._open_info("延迟结果", [f"{result['delay']} ms"], replace=True)
        elif action == "updates/check":
            if result.get("available"):
                self._open_confirm(
                    "确认下载并安装",
                    [
                        result["candidate"] + " " + result["arch"],
                        str(result["size"] // 1024) + " KiB",
                        "官方 SHA-256",
                        *(
                            result["digest"][i : i + 16]
                            for i in range(0, 64, 16)
                        ),
                    ],
                    lambda: self._request(
                        "updates/apply",
                        offer=result["offer"],
                        baseRevision=self.state["activeRevision"],
                    ),
                    confirm_label="确认安装",
                    require_review=True,
                )
            else:
                self._open_info("内核更新", ["已是当前可用版本"], replace=True)
        elif action in ("setup-status", "setup-launch"):
            self._setup_handle(result)
        elif action in ("inspect", "optional") and "job" in result:
            self._setup_handle(result["job"])
        elif action == "optional":
            self.optional_caps = result["caps"]
            self._enter("optional")
        elif action == "inspect":
            self.inspect_data = result
            self._enter("inspect")
        elif action == "startupRecheck":
            if isinstance(result, dict):
                self.state.update(result)
                self._request("status")
        else:
            if self.screen == "confirm":
                self._go_back()
            self._request("status")

    # ------------------------------------------------------------------
    # Rendering primitives enforcing >=48x40 / >=36x36 bounds & 4px gap
    # ------------------------------------------------------------------
    def _draw_header(self, title: str, color=MINT) -> None:
        self.page = title
        vp = self.vp
        box = appbase.Rect(vp.area.x + 2, vp.y(0), vp.area.w - 4, 20)
        self.text.draw(self.ctx.fb, box, title, color, BG)

    def _draw_lines(
        self, lines: list[str], start_y: int = 24, step: int = 20, color=LIGHT
    ) -> None:
        vp = self.vp
        for idx, line in enumerate(lines):
            box = appbase.Rect(
                vp.area.x + 4, vp.y(start_y + idx * step), vp.area.w - 8, 19
            )
            self.text.draw(self.ctx.fb, box, line, color, BG)

    def _draw_row(
        self,
        y_offset: int,
        items: list[tuple[str, object]],
        *,
        kind: str = "normal",
        style: str = "normal",
        enabled: bool = True,
    ) -> None:
        if not items:
            return
        rects = touch_ui.row_rects(self.vp, y_offset, len(items), kind=kind)
        fb = self.ctx.fb
        for rect, (label, handler) in zip(rects, items, strict=True):
            can_tap = enabled and handler is not None
            if not can_tap:
                bg, fg = DISABLED_BG, MUTED
            elif style == "danger":
                bg, fg = DANGER_BG, DANGER
            elif style == "nav":
                bg, fg = NAV_BG, MINT
            else:
                bg, fg = ROW, LIGHT
            fb.fill_rect(rect.x, rect.y, rect.w, rect.h, appbase.rgb565(*bg))
            self.text.draw(fb, rect, label, fg, bg)
            if can_tap:
                act_id = f"{self.screen}:{y_offset}:{label}"
                self.hitmap.add(rect, act_id, label=label, kind=kind)
                self.buttons.append((rect, handler))

    def _draw_nav(
        self,
        total: int,
        *,
        allow_flip: bool = True,
        back_handler=None,
    ) -> None:
        back = back_handler or self._go_back
        if total > 1 and allow_flip:
            items = [
                ("上页", lambda t=total: self._flip(-1, t)),
                ("返回", back),
                ("下页", lambda t=total: self._flip(1, t)),
            ]
        else:
            items = [("返回", back)]
        self._draw_row(touch_ui.NAV_Y, items, style="nav")

    def _flip(self, delta: int, total: int) -> None:
        self._clear_hits()
        if self.screen == "account_edit":
            self._account_key("kb:next" if delta > 0 else "kb:prev")
            return
        if self.screen == "account_list":
            if not self.busy:
                page = (self.nav.current.page + delta) % total
                self._request("pairings", offset=4 * page)
            return
        self.nav.flip(delta, total)
        self.dirty = True

    def _draw_grid_menu(
        self,
        title: str,
        entries: list[tuple[str, object]],
        *,
        subtitle: str = "",
        per_page: int = 6,
    ) -> int:
        page_items, page, total = touch_ui.Pager.slice_items(
            entries, self.nav.current.page, per_page
        )
        self.nav.current.page = page
        self._draw_header(touch_ui.Pager.header(title, page, total))
        if subtitle:
            self._draw_lines([subtitle], start_y=22, step=18, color=MUTED)
            row_ys = (44, 88, 132)
        elif per_page == 8:
            row_ys = (20, 64, 108, 152)
        else:
            row_ys = (28, 76, 124)
        for idx, y in enumerate(row_ys):
            pair = page_items[idx * 2 : idx * 2 + 2]
            if pair:
                self._draw_row(y, pair, enabled=not self.busy)
        if not page_items:
            self._draw_lines(["暂无可选项"], start_y=84, color=MUTED)
        self._draw_nav(total)
        return total

    def _draw_detail(
        self,
        title: str,
        lines: list[str],
        *,
        actions: list[tuple[str, object]] | None = None,
        action_style: str = "normal",
        action_enabled: bool = True,
        require_review: bool = False,
        back_handler=None,
    ) -> int:
        per_page = 5 if actions else 7
        chunk, page, total = touch_ui.Pager.slice_items(
            lines, self.nav.current.page, per_page
        )
        self.nav.current.page = page
        if require_review:
            self.review_gate.visit(page, total)
        self._draw_header(touch_ui.Pager.header(title, page, total))
        self._draw_lines(chunk, start_y=24, step=22, color=LIGHT)
        if actions:
            ready = self.review_gate.ready(total) if require_review else True
            if require_review and not ready:
                self._draw_lines(
                    [f"请翻阅全部 {total} 页后确认"],
                    start_y=130,
                    step=18,
                    color=WARN,
                )
            self._draw_row(
                touch_ui.ACTION_Y,
                actions,
                style=action_style,
                enabled=action_enabled and ready and not self.busy,
            )
        self._draw_nav(total, back_handler=back_handler)
        return total

    # ------------------------------------------------------------------
    # Individual screens
    # ------------------------------------------------------------------
    def _home(self) -> None:
        self._reset_home()

    def _network(self) -> None:
        reason = self.state.get("resumeNotice", "")
        if reason:
            self._open_info(
                "代理未恢复",
                [reason[i : i + 11] for i in range(0, len(reason), 11)],
                [("网络接入", lambda: self._replace("network"))],
            )
        else:
            self._enter("network")

    def _draw_home(self) -> int:
        title, ink = "Clash", MINT
        if not self.busy:
            if self.usage.get("unknown"):
                title, ink = "存储用量未知", DANGER
            elif self.usage.get("programFull"):
                title, ink = "程序存储已满", DANGER
            elif self.usage.get("warning"):
                title, ink = "程序超 128 MiB", WARN
        elif self.active_request not in ("status", "storage"):
            title = "Clash · 处理中"
        self._draw_header(title, ink)
        if self.state:
            core_label = {
                "fault": "故障保护",
                "ready": "内核就绪",
                "stopped": "仅管理",
            }.get(self.state.get("coreState", "stopped"), "仅管理")
            applied = self.state.get("appliedScopes")
            scope_txt = (
                "待核对"
                if applied is None
                else (" ".join(NAMES[k] for k in applied) or "未接管")
            )
            sub = f"{core_label} · {scope_txt}"
            if self.state.get("resumeNotice"):
                sub = "恢复待确认 · 网络接入"
            elif self.state.get("pendingApprovals"):
                sub = "网页访问 · 待审批"
            elif self.state.get("webError"):
                sub = "网页异常 · 设置中复检"
            if self.state.get("trialId"):
                sub = f"换网确认剩余 {self.state.get('trialRemaining', 0)} 秒"
            self._draw_lines([sub], start_y=24, step=18, color=LIGHT)
            can_local = not self.busy or self.active_request in (
                "status",
                "storage",
            )
            self._draw_row(
                64,
                [
                    ("网络接入", self._network),
                    ("节点策略", lambda: self._request("groups")),
                ],
                enabled=can_local,
            )
            self._draw_row(
                108,
                [
                    ("订阅用量", lambda: self._enter("subscriptions")),
                    ("内核诊断", lambda: self._enter("maintenance")),
                ],
                enabled=can_local,
            )
            self._draw_row(
                touch_ui.NAV_Y,
                [("返回 Apps", self._exit_sdk), ("设置", self._open_settings)],
                style="nav",
            )
        else:
            sub = "正在连接后台…" if self.busy else "服务未运行"
            if self.starting:
                sub = self.guard.progress or "正在启动服务"
            self._draw_lines([sub], start_y=28, step=20, color=MUTED)
            can_start = not self.busy or self.active_request in (
                "status",
                "storage",
            )
            self._draw_row(
                64,
                [
                    ("启动检查", lambda: self._request("inspect")),
                    ("重新连接", lambda: self._request("reopen")),
                ],
                enabled=can_start,
            )
            self._draw_row(
                touch_ui.NAV_Y,
                [("返回 Apps", self._exit_sdk), ("设置", self._open_settings)],
                style="nav",
            )
        return 1

    def _exit_sdk(self) -> None:
        self.done = True

    def _draw_settings(self) -> int:
        self._draw_header("Clash · 设置")
        handlers = {
            "set:runtime": lambda: self._enter("set_runtime"),
            "set:web": self._open_web,
            "set:storage": lambda: self._enter("set_storage"),
            "set:startup": lambda: self._enter("set_startup"),
            "set:features": lambda: self._enter("set_features"),
            "set:maintenance": lambda: self._enter("set_maintenance"),
            "set:quit": self._open_quit,
            "nav:back": self._go_back,
        }
        for y, items, style in touch_ui.settings_home_rows():
            self._draw_row(
                y,
                [(label, handlers[act]) for label, act in items],
                style=style,
            )
        return 1

    def _draw_set_runtime(self) -> int:
        if not self.state:
            return self._draw_detail(
                "运行设置", ["后台未运行", "启动后可调整运行开关"]
            )
        auto_on = bool(self.state.get("autoStartEnabled", True))
        bg_on = bool(self.state.get("backgroundEnabled", True))
        web_n = self.state.get("webClients", 0)
        self._draw_header("运行设置")
        self._draw_lines(
            [f"在线网页 {web_n} 个", "关后台无触屏 30 秒停服"],
            start_y=22,
            step=18,
            color=MUTED,
        )
        self._draw_row(
            64,
            [
                (
                    "自启 " + ("开" if auto_on else "关"),
                    lambda: self._open_runtime_toggle("autoStartEnabled"),
                ),
                (
                    "后台 " + ("开" if bg_on else "关"),
                    lambda: self._open_runtime_toggle("backgroundEnabled"),
                ),
            ],
            enabled=not self.busy,
        )
        boot_on = bool(self.state.get("bootProfile"))
        rev = self.state["activeRevision"]
        self._draw_row(
            108,
            [
                (
                    "取消代理恢复" if boot_on else "授权代理恢复",
                    lambda: self._open_confirm(
                        "代理恢复授权",
                        [
                            "仅恢复本次批准范围"
                            if not boot_on
                            else "不影响应用自启"
                        ],
                        lambda: self._request(
                            "boot", baseRevision=rev, enabled=not boot_on
                        ),
                    ),
                )
            ],
            enabled=not self.busy,
        )
        self._draw_nav(1)
        return 1

    def _draw_web(self) -> int:
        if not self.state.get("address"):
            reason = {
                "address": "管理地址已变化",
                "port": "无可用网页端口",
                "preference": "端口配置读取失败",
                "publish": "监听或发布失败",
            }.get(self.state.get("webError"), "正在启动 HTTPS")
            return self._draw_detail(
                "网页访问",
                [reason, "复检后自动更新地址"],
                actions=[
                    ("重新检查", lambda: self._request("startupRecheck")),
                    ("网页端口", self._edit_port),
                ],
            )
        origin = self.state["address"]
        link = (
            origin.rsplit(":", 1)[0] + self.web_route
            if self.web_route and ":" in origin
            else "入口不可用 请端口直连"
        )
        fp = self.state.get("fingerprint", "")
        entries = [
            (port_editor.caption(self.state), self._edit_port),
            ("生成配对码", lambda: self._request("code")),
            (
                "证书指纹",
                lambda: self._open_info(
                    "证书 SHA256",
                    [fp[i : i + 16] for i in range(0, len(fp), 16)] or ["--"],
                ),
            ),
            ("待审变更", lambda: self._request("plan")),
            ("外部控制", lambda: self._request("external/review")),
            (
                "查看地址",
                lambda: self._open_info(
                    "管理地址",
                    [
                        *[
                            origin[i : i + 20]
                            for i in range(0, len(origin), 20)
                        ],
                        *[link[i : i + 20] for i in range(0, len(link), 20)],
                    ],
                ),
            ),
        ]
        entries.extend(
            [
                ("配对管理", self._account_list),
                ("登录有效期", lambda: self._account_list(True)),
                ("实时连接", lambda: self._request("realtime")),
                ("接管与撤销", lambda: self._request("pairings/review")),
            ]
        )
        return self._draw_grid_menu("网页访问", entries, subtitle=origin[:22])

    def _accounts_result(self, action, result):
        if "message" in result:
            while self.screen in (
                "confirm",
                "account_edit",
                "account_detail",
                "approval",
                "account_list",
                "approvals",
            ):
                self._go_back()
            self._open_info("访问管理", [result["message"]])
            return
        if action == "realtime":
            lines = []
            for s in result["sessions"]:
                lines.extend(
                    [
                        s["name"][:10],
                        "编号 " + s["ref"][-6:],
                        f"连接 {s['seconds']} 秒",
                        *s["menus"],
                    ]
                )
                if s["releaseSeconds"]:
                    lines.append(f"剩余 {s['releaseSeconds']} 秒")
            self._open_info("实时连接", lines or ["暂无实时连接"])
        elif action == "pairings/review":
            self.approvals = result["items"]
            self._enter("approvals")
        else:
            self.accounts = result
            if self.edit_hours:
                self.edit_hours = False
                self._edit_account(None)
            elif self.screen != "account_list":
                self._enter("account_list")
            else:
                self.nav.current.page = result["offset"] // 4

    def _account_list(self, hours=False):
        self.edit_hours = hours
        self._request("pairings", offset=0)

    def _edit_account(self, row):
        self.edit_row = row
        self.account_keys = touch_ui.CharKeyboard(
            "名称" if row else "空闲小时",
            row["name"] if row else str(self.accounts["hours"]),
            numeric=not row,
            max_len=32 if row else 2,
        )
        self._enter("account_edit")

    def _account_key(self, action):
        self._clear_hits()
        self.dirty = True
        result = self.account_keys.act(action)
        if result == "cancel":
            self._go_back()
        if result != "done":
            return
        value = self.account_keys.value.strip()
        row = self.edit_row
        if row:
            if not value:
                self._open_info("名称不能为空", ["请返回修改"])
                return
            self._request(
                "pairings/rename",
                name=value,
                target=row["id"],
                version=self.accounts["version"],
            )
        elif value.isdigit() and 1 <= int(value) <= 48:
            self._open_confirm(
                "登录有效期",
                [f"空闲 {value} 小时", "最长 48 小时", "下次登录生效"],
                lambda: self._request(
                    "pairings/hours",
                    hours=int(value),
                    before=self.accounts["hours"],
                ),
                confirm_label="保存",
            )
        else:
            self._open_info("有效期超出范围", ["请输入 1 到 48"])

    def _draw_account_edit(self):
        kb = self.account_keys
        self._draw_header(kb.header() + " " + kb.preview(8))
        for y, keys in kb.key_rows():
            self._draw_row(
                y,
                [(k, lambda key=v: self._account_key(key)) for k, v in keys],
                kind="key",
                enabled=not self.busy,
            )
        for y, keys, style in kb.action_rows():
            self._draw_row(
                y,
                [(k, lambda key=v: self._account_key(key)) for k, v in keys],
                style=style,
                enabled=not self.busy,
            )
        return kb.total_pages

    def _revoke(self, ident, name):
        self._open_confirm(
            "撤销配对",
            [name[:10], "编号 " + ident[-6:], "立即结束登录", "下次须触屏配对"],
            lambda: self._request(
                "pairings/revoke",
                target=ident,
                confirm=True,
                version=self.accounts["version"],
            ),
            confirm_label="确认撤销",
            danger=True,
        )

    def _draw_accounts(self):
        data = self.accounts
        total = max(1, (data["total"] + 3) // 4)
        page = min(self.nav.current.page, total - 1)
        self.nav.current.page = page
        self._draw_header(touch_ui.Pager.header("配对管理", page, total))
        self._draw_lines(
            [f"登录 {data['logins']}/8 实时 {data['connections']}/3"],
            start_y=22,
        )
        start = 4 * page - data["offset"]
        rows = data["items"][start : start + 4] if start >= 0 else []
        if not rows:
            self._draw_lines(["暂无配对"], start_y=65)
        for i in range(0, len(rows), 2):
            self._draw_row(
                44 + 22 * i,
                [
                    (
                        r["name"][:5],
                        lambda item=r: self._enter(
                            "account_detail", selected=item
                        ),
                    )
                    for r in rows[i : i + 2]
                ],
                enabled=not self.busy,
            )
        self._draw_row(
            132,
            [
                ("刷新", lambda: self._request("pairings", offset=4 * page)),
                ("全部撤销", lambda: self._revoke("all", "全部浏览器")),
            ],
            enabled=not self.busy,
        )
        self._draw_nav(total)
        return total

    def _draw_account_detail(self):
        row = self.nav.current.selected
        key = row["id"]
        lines = [
            row["name"][i : i + 10] for i in range(0, len(row["name"]), 10)
        ]
        lines.extend(
            [
                "编号 " + key[-6:],
                row["state"],
                f"可见 {row['visible']} 实时 {row['live']}",
            ]
        )
        for k, title in (("created", "配对"), ("last", "登录")):
            if row.get(k):
                at = dt.datetime.fromtimestamp(row[k], dt.UTC)
                lines.extend(
                    [
                        title + " UTC",
                        at.strftime("%Y-%m-%d"),
                        at.strftime("%H:%M:%S"),
                    ]
                )
        actions = [("撤销", lambda: self._revoke(key, row["name"]))]
        if row.get("temporary"):
            actions.clear()
        elif not row.get("damaged"):
            actions.append(("改名", lambda: self._edit_account(row)))
        if s := row.get("session"):
            lines.extend(
                [
                    f"空闲余 {s['idleMs'] // 1000} 秒",
                    f"最长余 {s['absoluteMs'] // 1000} 秒",
                ]
            )
            actions.append(
                (
                    "登出",
                    lambda: self._open_confirm(
                        "结束登录",
                        [row["name"][:10], "保留配对关系"],
                        lambda: self._request(
                            "pairings/end", ref=s["ref"], confirm=True
                        ),
                    ),
                )
            )
        return self._draw_detail("配对详情", lines, actions=actions)

    def _draw_approval(self):
        r = self.nav.current.selected
        title = "接管实时连接" if r["kind"] == "takeover" else "撤销配对"

        def decide(yes):
            self._request("pairings/decision", id=r["id"], approve=yes)

        lines = []
        for key, label in (("source", "申请方"), ("target", "目标")):
            value = r[key]
            lines.append(label + " " + r[key + "Ref"])
            lines.extend(value[i : i + 10] for i in range(0, len(value), 10))
        lines.extend(
            [
                "目标改手动刷新"
                if r["kind"] == "takeover"
                else "目标须重新配对",
                f"读取时余 {r['seconds']} 秒",
            ]
        )
        return self._draw_detail(
            title,
            lines,
            actions=[
                ("拒绝", lambda: decide(False)),
                ("批准", lambda: decide(True)),
            ],
            require_review=True,
        )

    def _draw_webport(self) -> int:
        if not self.port_editor:
            self.port_editor = port_editor.Editor(self.state)
        lines, rows = self.port_editor.layout(self.state)
        self.page = "网页端口"
        for idx, (y, content) in enumerate(lines):
            box = appbase.Rect(
                self.vp.area.x + 4, self.vp.y(y), self.vp.area.w - 8, 18
            )
            self.text.draw(
                self.ctx.fb, box, content, MINT if idx == 0 else LIGHT, BG
            )
        for y, kind, pairs in rows:
            self._draw_row(
                y,
                [
                    (lbl, lambda k=act[5:]: self._port_key(k))
                    for lbl, act in pairs
                ],
                kind=kind,
                style="nav" if kind == "normal" and y >= 160 else "normal",
                enabled=not self.busy,
            )
        return 1

    def _draw_set_storage(self) -> int:
        info = self.usage

        def amount(key, scale):
            value = info.get(key)
            return "未知" if value is None else f"{value / scale:.2f}"

        logs = f"日志 {amount('logBytes', 1024)} KiB · {info.get('logFiles') or 0} 份"

        def ask_clear():
            self._open_confirm(
                "清空本应用日志",
                [logs, "清空后无法恢复", "保留配置与恢复记录"],
                lambda: self._request(
                    "logs/clear",
                    confirm=True,
                    baseRevision=self.state.get("activeRevision", 0),
                ),
                confirm_label="确认清空",
                danger=True,
            )

        lines = [
            f"程序 {amount('programBytes', 1 << 20)} / 256 MiB",
            f"数据 {amount('productBytes', 1 << 30)} / 10 GiB",
            logs,
            f"系统可用 {amount('freeBytes', 1 << 30)} GiB",
        ]
        return self._draw_detail(
            "存储日志",
            lines,
            actions=[("清空日志", ask_clear)],
            action_style="danger",
        )

    def _draw_set_startup(self) -> int:
        report = self.state.get("startup", {})
        items = report.get("items", {})
        lines = (
            [startup.caption(report)] if report else ["服务未运行 暂无启动缓存"]
        )
        lines.extend(startup.detail(report, i) for i in range(len(items)))
        actions = []
        if self.state:
            actions.append(
                ("强制复检", lambda: self._request("startupRecheck"))
            )
        actions.append(("依赖检查", lambda: self._request("inspect")))
        return self._draw_detail("启动检查", lines, actions=actions)

    def _draw_set_features(self) -> int:
        if not self.state:
            return self._draw_detail("功能设置", ["后台未运行", "请先启动服务"])
        entries = [
            ("网络接管", lambda: self._enter("network")),
            ("节点策略", lambda: self._request("groups")),
            ("订阅用量", lambda: self._enter("subscriptions")),
            ("内核更新", lambda: self._enter("maintenance")),
            ("可选加速", lambda: self._request("optional")),
            ("外部授权", lambda: self._request("external/review")),
        ]
        return self._draw_grid_menu("功能设置", entries)

    def _draw_set_maintenance(self) -> int:
        entries = []
        if self.state:
            rev = self.state["activeRevision"]
            entries.extend(
                [
                    ("内核管理", lambda: self._enter("maintenance")),
                    (
                        "残留恢复",
                        lambda: self._open_confirm(
                            "撤销临时接管",
                            self.state.get("remainingChanges")
                            or ["将停止当前代理并核验恢复"],
                            lambda: self._request("recover", baseRevision=rev),
                        ),
                    ),
                ]
            )
        entries.extend(
            [
                ("检查依赖", lambda: self._request("inspect")),
                ("卸载应用", lambda: self._enter("uninstall")),
            ]
        )
        return self._draw_grid_menu("应用维护", entries)

    def _draw_uninstall(self) -> int:
        self._draw_header("卸载应用")
        self._draw_lines(
            ["卸载后在原厂移除应用"], start_y=24, step=18, color=MUTED
        )
        self._draw_row(
            64,
            [
                (
                    "保留配置卸载",
                    lambda: self._open_confirm(
                        "卸载并保留数据",
                        [
                            "保留订阅和解密密钥",
                            "停服并撤销网络改动",
                            "清除证书和日志",
                        ],
                        lambda: self._request("uninstall", purge=False),
                        confirm_label="确认卸载",
                    ),
                )
            ],
            enabled=not self.busy,
        )
        self._draw_row(
            108,
            [
                (
                    "删除配置卸载",
                    lambda: self._open_confirm(
                        "删除全部配置",
                        ["删除订阅和全部凭据", "清除不可恢复"],
                        lambda: self._open_confirm(
                            "再次确认删除",
                            ["将永久删除解密材料", "请确认已另存备份"],
                            lambda: self._request("uninstall", purge=True),
                            confirm_label="永久删除",
                            danger=True,
                            replace=True,
                        ),
                        confirm_label="继续",
                        danger=True,
                    ),
                )
            ],
            style="danger",
            enabled=not self.busy,
        )
        self._draw_nav(1)
        return 1

    def _draw_network(self) -> int:
        if not self.state:
            return self._draw_detail("网络接入", ["服务未运行"])
        rev = self.state["activeRevision"]
        if self.state.get("trialId"):
            rem = self.state.get("trialRemaining", 0)
            return self._draw_detail(
                "换网待确认",
                [f"回切剩余 {rem} 秒", "确认后保留当前无线连接"],
                actions=[
                    (
                        "确认保留",
                        lambda: self._request(
                            "wifi/confirm",
                            baseRevision=rev,
                            trialId=self.state["trialId"],
                            keep=True,
                        ),
                    ),
                    (
                        "立即回切",
                        lambda: self._request(
                            "wifi/confirm",
                            baseRevision=rev,
                            trialId=self.state["trialId"],
                            keep=False,
                        ),
                    ),
                ],
            )
        entries = []
        applied = self.state.get("appliedScopes") or {}
        for key, title in NAMES.items():
            on = key in applied
            entries.append(
                (
                    title + (" 关" if on else " 开"),
                    lambda k=key: self._toggle_scope(k),
                )
            )
        entries.extend(
            [
                (
                    "开 Wi-Fi",
                    lambda: self._wifi_approval(
                        "wifi/power", rev, "原厂无线开关", enabled=True
                    ),
                ),
                (
                    "关 Wi-Fi",
                    lambda: self._wifi_approval(
                        "wifi/power", rev, "原厂无线开关", enabled=False
                    ),
                ),
                (
                    "扫描 Wi-Fi",
                    lambda: self._open_confirm(
                        "原厂扫描",
                        ["可能启动无线服务"],
                        lambda: self._request("wifi/scan", baseRevision=rev),
                    ),
                ),
            ]
        )
        return self._draw_grid_menu("网络接入", entries)

    def _draw_maintenance(self) -> int:
        if not self.state:
            return self._draw_detail("内核诊断", ["服务未运行"])
        rev = self.state["activeRevision"]
        ver = self.state.get("coreVersion") or "等待内核"
        entries = [
            (
                "有新版" if self.state.get("coreNotice") else "检查更新",
                lambda: self._open_confirm(
                    "查询稳定版",
                    ["查询 GitHub 官方发布"],
                    lambda: self._request("updates/check", baseRevision=rev),
                ),
            ),
            (
                "回退内核",
                lambda: self._open_confirm(
                    "回退内核",
                    ["将重启转发服务", "暂停定时检查"],
                    lambda: self._request("updates/rollback", baseRevision=rev),
                    danger=True,
                ),
            ),
            (
                "残留恢复",
                lambda: self._open_confirm(
                    "撤销临时接管",
                    self.state.get("remainingChanges") or ["将停止当前代理"],
                    lambda: self._request("recover", baseRevision=rev),
                ),
            ),
            ("可选加速", lambda: self._request("optional")),
        ]
        return self._draw_grid_menu("内核诊断", entries, subtitle=f"内核 {ver}")

    def _draw_groups(self) -> int:
        rev = self.state.get("activeRevision", 0)
        labels = self.groups_data.get("labels", {})
        entries = [
            (
                labels.get(g["id"], {}).get("name", g["id"])[:6],
                lambda item=g: self._enter_members(item, rev),
            )
            for g in self.groups_data.get("items", [])
        ]
        return self._draw_grid_menu("策略组", entries)

    def _enter_members(self, group: dict, rev: int) -> None:
        self.active_group = group
        self._enter("members", selected=group["id"], state={"rev": rev})

    def _draw_members(self) -> int:
        group = self.active_group or {}
        rev = self.nav.current.state.get(
            "rev", self.state.get("activeRevision", 0)
        )
        labels = self.groups_data.get("labels", {})
        targets = self.state.get("checks", [])
        entries = []
        for idx, name in enumerate(group.get("members", []), 1):
            label = labels.get(name, {}).get("name", name)
            prefix = "*" if name == group.get("now") else ""
            if group.get("kind") in ("select", "url-test", "fallback"):
                entries.append(
                    (
                        (prefix + label)[:6],
                        lambda n=name, t=label: self._open_confirm(
                            "切换共享节点",
                            [t, "暂停自动选线 10 分钟"],
                            lambda: self._request(
                                "groups/" + group["id"] + "/select",
                                member=n,
                                baseRevision=rev,
                            ),
                        ),
                    )
                )
            if targets and name in labels:
                entries.append(
                    (
                        f"测速 #{idx}",
                        lambda n=name: self._open_confirm(
                            "一次测速",
                            [targets[0]],
                            lambda: self._request(
                                "probes",
                                node=n,
                                target=targets[0],
                                baseRevision=rev,
                            ),
                        ),
                    )
                )
        return self._draw_grid_menu("节点选择", entries)

    def _draw_subscriptions(self) -> int:
        entries = [
            (
                f"{i}.{s['name'][:5]}",
                lambda sid=s["sourceId"]: self._enter_subscription(sid),
            )
            for i, s in enumerate(self.state.get("sources", []), 1)
        ]
        return self._draw_grid_menu("订阅用量", entries)

    def _enter_subscription(self, sid: str) -> None:
        self.subscription_id = sid
        self._enter("subscription", selected=sid)

    def _draw_subscription(self) -> int:
        source = next(
            (
                s
                for s in self.state.get("sources", [])
                if s["sourceId"] == self.subscription_id
            ),
            None,
        )
        if source is None:
            return self._draw_detail("用量详情", ["订阅已变更请返回"])
        info = source.get("usage") or {}
        values = source.get("usageDisplay", {})
        api = source.get("usageApi") or {}
        now = time.time()
        observed = source.get("usageAt")
        updated = "更新时间未知"
        if observed:
            minutes = max(0, int((now - observed) / 60))
            updated = f"更新于 {minutes} 分钟前" if minutes else "刚刚更新"
        percent = values.get("percent")
        dates = []
        if info.get("resetDay"):
            dates.append(f"每月 {info['resetDay']} 日重置")
        if 0 < info.get("expire", 0) < 253402300800:
            expiry = dt.date(1970, 1, 1) + dt.timedelta(
                days=info["expire"] // 86400
            )
            dates.append(f"到期 {expiry} UTC")
        lines = [
            "已用 " + values.get("used", "未知"),
            "总量 " + values.get("total", "未知"),
            ("超出 " if values.get("over") else "剩余 ")
            + values.get("balance", "未知"),
            "使用率 " + ("未知" if percent is None else f"{percent:g}%"),
            *(dates or ["到期未知"]),
            updated,
            "待重新授权"
            if api.get("review")
            else "查询正常"
            if info
            else "暂无用量",
        ]
        return self._draw_detail(source["name"][:10], lines)

    def _draw_external(self) -> int:
        view = self.external_view
        cfg = view.get("draft") or view.get("config") or {}
        req = {
            "generation": view.get("generation"),
            "reviewId": view.get("reviewId"),
        }
        lines = [
            "待批准" if view.get("draft") else view.get("status", "未启用"),
            f"HTTPS 端口 {cfg.get('port', '--')}",
            "专用网络 " + ("允许" if cfg.get("private") else "关闭"),
        ]
        for key, title in (("origins", "来源 "), ("clients", "客户端 ")):
            for value in cfg.get(key, []):
                lines.append(title + value[:16])
        actions = []
        if view.get("draft"):
            actions = [
                ("拒绝", lambda: self._request("external/reject", **req)),
                ("批准", lambda: self._request("external/approve", **req)),
            ]
        elif view.get("enabled"):
            actions = [
                (
                    "撤销授权",
                    lambda: self._open_confirm(
                        "关闭外部控制",
                        ["断开全部外部面板"],
                        lambda: self._request("external/revoke", **req),
                        danger=True,
                    ),
                )
            ]
        return self._draw_detail(
            "外部控制",
            lines,
            actions=actions or None,
            require_review=bool(view.get("draft")),
        )

    def _draw_inspect(self) -> int:
        from shared import webport
        from . import packages

        result = self.inspect_data
        caps = result.get("caps", {})
        missing = caps.get("missing", [])
        issues = caps.get("problems", {})
        blocking = {k for k in issues if k in packages.PACKAGES}
        if missing or blocking:
            lines = [
                *(
                    f"{k} {REASONS.get(issues[k], issues[k])}"
                    for k in sorted(blocking)
                ),
                *(f"缺少 {m}" for m in missing),
            ]
            actions = []
            if missing:
                actions.append(
                    (
                        "预演安装",
                        lambda: self._request(
                            "setup-launch", operation="review"
                        ),
                    )
                )
            actions.append(
                (
                    "复检",
                    lambda: self._request("setup-launch", operation="recheck"),
                )
            )
            return self._draw_detail("共享包检查", lines, actions=actions)
        entries = []
        for link in sorted(result.get("links", []), key=lambda i: not i["usb"]):
            target = ("USB " if link["usb"] else "LAN ") + link["address"][:11]
            entries.append(
                (
                    target,
                    lambda i=link: self._open_confirm(
                        "授权 HTTPS",
                        [
                            i["device"] + " " + i["address"],
                            i["network"],
                            f"首选端口 {result.get('preferredPort', webport.ROUTES['clash-go'][1])}",
                        ],
                        lambda: self._request("start", **i),
                        confirm_label="启动服务",
                    ),
                )
            )
        return self._draw_grid_menu("选择管理接口", entries)

    def _draw_setup_review(self) -> int:
        job = self.setup_job
        plan = job.get("plan", {})
        lines = [
            "采用设备默认依赖策略",
            f"下载 {plan.get('download', 0) // 1024} KiB",
            f"展开 {plan.get('expanded', 0) // 1024} KiB",
            f"暂存峰值 {plan.get('peakBytes', 0) // 1024} KiB",
        ]
        for row in plan.get("packages", []):
            lines.extend(
                [
                    ("直接 " if row["direct"] else "传递 ") + row["name"],
                    f"{row['version']} · {row['origin']}",
                ]
            )

        def send(op):
            self._request(
                "setup-launch", operation=op, approval=job.get("approval", "-")
            )

        actions = [
            (
                "确认安装",
                lambda: self._open_confirm(
                    "写入系统共享目录",
                    ["卸载后保留共享包"],
                    lambda: send("apply"),
                    confirm_label="开始安装",
                ),
            ),
        ]
        return self._draw_detail(
            "安装预演",
            lines,
            actions=actions,
            require_review=True,
            back_handler=lambda: send("cancel"),
        )

    def _draw_setup_blocked(self) -> int:
        job = self.setup_job
        reason = job.get("reason", "unknown")

        def send(op):
            self._request(
                "setup-launch", operation=op, approval=job.get("approval", "-")
            )

        actions = [("复检", lambda: send("recheck"))]
        if job.get("approval") and reason in (
            "index",
            "noCandidate",
            "command",
        ):
            actions.append(
                (
                    "更新索引",
                    lambda: self._open_confirm(
                        "更新索引",
                        ["联网更新系统共享缓存"],
                        lambda: send("refresh"),
                    ),
                )
            )
        return self._draw_detail(
            "任务未完成", [REASONS.get(reason, reason)], actions=actions
        )

    def _draw_optional(self) -> int:
        from . import packages

        caps = self.optional_caps
        entries = []
        for key in packages.OPTIONAL:
            if key in caps.get("backends", {}):
                entries.append((key + " 已有", None))
            elif caps.get("problems", {}).get(key) != "missing":
                entries.append((key + " 异常", None))
            else:
                entries.append(
                    (
                        "预演 " + key,
                        lambda k=key: self._request(
                            "setup-launch", operation="review-" + k
                        ),
                    )
                )
        return self._draw_grid_menu("可选加速", entries)

    def _draw_wifi_targets(self) -> int:
        pending = (
            self.nav.entries[-2].state.get("wifi_pending")
            if len(self.nav.entries) >= 2
            else None
        )
        if not pending:
            return self._draw_detail("选择目标", ["请返回重试"])
        action, rev, label, fields = pending
        entries = []
        for idx, url in enumerate(self.state.get("wifiTargets", [])):
            host = url.split("/")[2] if "/" in url else url
            entries.append(
                (
                    host[:10],
                    lambda i=idx, u=url: self._open_confirm(
                        "批准换网验证",
                        [
                            label,
                            "直连 DNS 和 HTTPS",
                            u[:22],
                            "请在 60 秒内确认",
                        ],
                        lambda: self._request(
                            action,
                            baseRevision=rev,
                            probeIndex=i,
                            confirmProbe=True,
                            **fields,
                        ),
                    ),
                )
            )
        return self._draw_grid_menu("选择验证目标", entries)

    def _draw_wifi_scan(self) -> int:
        rev = self.state.get("activeRevision", 0)
        entries = [
            (
                r["name"][:8],
                lambda t=r: self._wifi_approval(
                    "wifi/trial",
                    rev,
                    t["name"] + " " + t["security"],
                    targetId=t["id"],
                ),
            )
            for r in self.wifi_scan_data.get("targets", [])
            if r.get("allowed")
        ]
        return self._draw_grid_menu("可切换 Wi-Fi", entries)

    def _draw_confirm(self) -> int:
        spec = self.confirm_spec or {
            "title": "确认操作",
            "lines": [],
            "callback": self._go_back,
            "confirm_label": "确认",
            "danger": False,
            "require_review": False,
        }
        return self._draw_detail(
            spec["title"],
            spec["lines"],
            actions=[(spec["confirm_label"], spec["callback"])],
            action_style="danger" if spec["danger"] else "normal",
            require_review=spec["require_review"],
        )

    def _draw(self) -> None:
        self.vp = touch_ui.Viewport.from_context(self.ctx)
        self.ctx.fb.clear(appbase.rgb565(*BG))
        self._clear_hits()
        if self.busy and self.active_request == "uninstall":
            self._draw_header("卸载应用")
            self._draw_lines(["处理中", "退出后在原厂移除应用"], start_y=84)
            self.dirty = False
            return
        scr = self.screen
        if scr == "home":
            self._current_total = self._draw_home()
        elif scr == "settings":
            self._current_total = self._draw_settings()
        elif scr == "set_runtime":
            self._current_total = self._draw_set_runtime()
        elif scr == "web":
            self._current_total = self._draw_web()
        elif scr == "account_list":
            self._current_total = self._draw_accounts()
        elif scr == "account_detail":
            self._current_total = self._draw_account_detail()
        elif scr == "account_edit":
            self._current_total = self._draw_account_edit()
        elif scr == "approvals":
            self._current_total = self._draw_grid_menu(
                "接管与撤销",
                [
                    (
                        ("接管 " if r["kind"] == "takeover" else "撤销 ")
                        + r["sourceRef"][-3:],
                        lambda item=r: self._enter("approval", selected=item),
                    )
                    for r in self.approvals
                ],
            )
        elif scr == "approval":
            self._current_total = self._draw_approval()
        elif scr == "webport":
            self._current_total = self._draw_webport()
        elif scr == "set_storage":
            self._current_total = self._draw_set_storage()
        elif scr == "set_startup":
            self._current_total = self._draw_set_startup()
        elif scr == "set_features":
            self._current_total = self._draw_set_features()
        elif scr == "set_maintenance":
            self._current_total = self._draw_set_maintenance()
        elif scr == "uninstall":
            self._current_total = self._draw_uninstall()
        elif scr == "network":
            self._current_total = self._draw_network()
        elif scr == "maintenance":
            self._current_total = self._draw_maintenance()
        elif scr == "groups":
            self._current_total = self._draw_groups()
        elif scr == "members":
            self._current_total = self._draw_members()
        elif scr == "subscriptions":
            self._current_total = self._draw_subscriptions()
        elif scr == "subscription":
            self._current_total = self._draw_subscription()
        elif scr == "external":
            self._current_total = self._draw_external()
        elif scr == "inspect":
            self._current_total = self._draw_inspect()
        elif scr == "setup_review":
            self._current_total = self._draw_setup_review()
        elif scr == "setup_blocked":
            self._current_total = self._draw_setup_blocked()
        elif scr == "setup_wait":
            stage = self.setup_job.get("stage", "")
            lbl = {
                "resolving": "预演安装",
                "refreshing": "更新索引",
                "installing": "正在安装",
            }.get(stage, "依赖检查")
            self._current_total = self._draw_detail(
                "共享包任务", [lbl, "可以退出触屏"]
            )
        elif scr == "checking":
            self._current_total = self._draw_detail(
                "依赖检查", ["正在核对服务与依赖", "可以退出触屏"]
            )
        elif scr == "optional":
            self._current_total = self._draw_optional()
        elif scr == "wifi_targets":
            self._current_total = self._draw_wifi_targets()
        elif scr == "wifi_scan":
            self._current_total = self._draw_wifi_scan()
        elif scr == "code":
            self._current_total = self._draw_detail(
                "一次性配对码", [self.code_value, "有效期 120 秒"]
            )
        elif scr == "confirm":
            self._current_total = self._draw_confirm()
        else:
            self._current_total = self._draw_detail(
                self.info_title or "提示",
                self.info_lines or ["无内容"],
                actions=self.info_actions or None,
            )
        self.dirty = False

    def tick(self, dt: float) -> bool:
        """Advances polling by SDK seconds, avoiding redraws of clean frames."""
        if self.guard.beat():
            self.dirty = True
        if self.done or not self.guard.current():
            return False
        if not self.results.empty():
            self._receive(*self.results.get_nowait())
            if self.done:
                return False
        self.scan -= dt
        if (
            self.scan <= 0
            and not self.busy
            and (self.state or self.screen == "set_storage")
        ):
            self.scan = quota.INTERVAL
            self._request("storage")
        self.refresh += dt
        if (
            self.setup_wait
            and self.screen == "setup_wait"
            and not self.busy
            and self.refresh >= 1
        ):
            self.refresh = 0
            self._request("setup-status")
        if (
            self.refresh >= 1
            and self.screen == "network"
            and self.state.get("trialId")
            and not self.busy
        ):
            self.refresh = 0
            self._request("status")
        if (
            self.refresh >= (0.25 if self.starting else 4)
            and (
                self.starting
                or self.screen
                in ("home", "subscriptions", "subscription", "network")
                or (self.screen == "web" and not self.state.get("address"))
            )
            and not self.busy
        ):
            self.refresh = 0
            self._request("status")
        if self.screen == "code" and time.monotonic() >= self.code_until:
            self._go_back()
        if self.dirty:
            self._draw()
            if (
                not self.state
                and not self.starting
                and self.buttons
                and self.screen in ("home", "inspect", "confirm")
                and self.waiting_at is None
            ):
                self.waiting_at = time.monotonic()
        return not self.done

    def tap(self, x: int, y: int) -> None:
        """Dispatches only a visible, previously rendered hit box."""
        if not self.vp.in_safe_zone(x, y):
            return
        for rect, handler in list(self.buttons):
            if rect.contains(x, y):
                if self.waiting_at is not None:
                    self.launch_at += time.monotonic() - self.waiting_at
                    self.waiting_at = None
                self._clear_hits()
                handler()
                break

    def swipe(self, kind: str, x: int, y: int) -> None:
        """Full-page cyclic swipe matching button paging, leaving edges to host."""
        if (
            not self.vp.in_safe_zone(x, y)
            or self.busy
            or self.screen == "webport"
            or getattr(self, "_current_total", 1) <= 1
        ):
            return
        if kind == appbase.UP:
            self._flip(1, self._current_total)
        elif kind == appbase.DOWN:
            self._flip(-1, self._current_total)

    def close(self) -> None:
        """Ends polling and discards codes without stopping the service."""
        self.stop.set()
        if self.tasks.empty():
            self.tasks.put_nowait(None)
        self.thread.join(timeout=2.5)
        self.guard.close()
        self._clear_hits()
        self.text.close()
