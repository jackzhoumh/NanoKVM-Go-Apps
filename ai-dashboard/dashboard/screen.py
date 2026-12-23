"""SDK-only AI Dashboard client with unified UI, 4-col keyboard and quit."""

from __future__ import annotations

import copy
import datetime as dt
import subprocess
import time
from concurrent import futures
from pathlib import Path

import appbase
from shared import lifecycle, port_editor, startup, touch_ui

from . import account_ui, info, rules

DARK = appbase.rgb565(23, 58, 65)
TEAL = appbase.rgb565(13, 105, 97)
DIM = appbase.rgb565(30, 74, 80)
WHITE = appbase.WHITE
GOLD = appbase.rgb565(255, 205, 106)
MUTED = appbase.rgb565(151, 194, 189)
RED = appbase.rgb565(165, 55, 53)

OP_LABELS = {
    "enroll": ("绑定验证器", ["生成一次性绑定密钥", "请在触屏核对后验证"]),
    "unbind": ("解绑验证器", ["需要原验证器动态码"]),
    "clearLogs": ("永久清空日志", ["仅清空本应用日志", "保留统计与配置"]),
    "clearHistory": ("永久删除历史", ["清除全部统计历史", "保留账号与路由"]),
    "deleteAccount": (
        "解绑开发者账号",
        ["仅从本设备移除", "请另在厂商撤销凭据"],
    ),
    "deleteGroup": ("删除模型路由", ["删除选定路由组", "不影响账号配置"]),
    "rotateGrant": ("轮换访问凭据", ["旧凭据立即失效", "新凭据仅显示一次"]),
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

PROVIDERS = {
    "responses": "OpenAI",
    "messages": "Claude",
    "gemini": "Antigravity",
    "xai": "Grok",
}
ROLE_NAMES = {"invoke": "调用", "stats": "只读", "admin": "管理"}
ACCOUNT_KIND = "account"
RESULTS = {
    "requested": "已受理",
    "waiting": "等待",
    "running": "进行中",
    "ok": "成功",
    "failed": "失败",
    "changed": "配置已变更",
    "skipped": "已跳过",
    "conflict": "版本冲突",
    "interrupted": "已中断",
    "denied": "已拒绝",
    "cancelled": "已取消",
    "unknown": "结果未知",
    "partial": "部分完成",
}
EXPORT_FIELDS = (
    ("exportProject", "用量项目", "masked"),
    ("queryProject", "查询项目", "masked"),
    ("table", "导出表", "masked"),
    ("location", "地区", "text"),
    ("serviceId", "服务标识", "masked"),
    ("maxBytes", "扫描字节", "int"),
)


def _stamp(value: float | None) -> str:
    """Format a vendor instant without exposing the platform's local zone."""
    try:
        return dt.datetime.fromtimestamp(value, dt.UTC).strftime(
            "%Y-%m-%d %H:%M UTC"
        )
    except (TypeError, ValueError, OSError, OverflowError):
        return "未知"


def _wrap(lines: list[str], width: int) -> list[str]:
    """Lay out complete text without discarding a long alias or digest."""
    rows = []
    for item in lines:
        remaining = (
            str(item)
            .replace("→", "->")
            .replace("、", ",")
            .replace("，", ",")
            .replace("·", "/")
        )
        while remaining:
            row = _fit(remaining, width)
            rows.append(row)
            remaining = remaining[len(row) :]
    return rows


def _result_name(value: str | None) -> str:
    return RESULTS.get(value, value or "未知")


def _describe(value: object) -> str:
    if isinstance(value, bool):
        return "开" if value else "关"
    if isinstance(value, list):
        return ", ".join(value) or "无"
    return "无" if value in ("", None) else str(value)


def _reading_lines(reading: dict) -> list[str]:
    """Display vendor readings with their own scope and observation time."""
    lines = []
    for field, label in (
        ("success", "最近成功"),
        ("attempt", "最近尝试"),
        ("next", "下次刷新"),
        ("blockedUntil", "限流至"),
    ):
        if reading.get(field):
            lines.append(label + " " + _stamp(reading[field]))
    for key, title in (
        ("model", "模型目录"),
        ("subscription", "订阅读数"),
        ("balance", "预付余额"),
        ("invoices", "上月账单"),
        ("usage", "今日用量"),
        ("cost", "今日费用"),
        ("export", "今日账单导出"),
        ("usageWeek", "本周用量"),
        ("costWeek", "本周费用"),
        ("exportWeek", "本周账单导出"),
        ("usageMonth", "本月用量"),
        ("costMonth", "本月费用"),
        ("exportMonth", "本月账单导出"),
    ):
        item = reading.get(key)
        if not item:
            continue
        lines.append(title + (" 已过期" if item.get("stale") else ""))
        if item.get("available"):
            lines.append("可见 调用权限待验")
        for field, name in (
            ("plan", "套餐"),
            ("source", "来源"),
            ("error", "失败"),
            ("tokens", "Token"),
            ("listedUsd", "目录价 USD"),
            ("usd", "账单 USD"),
            ("prepaidUsd", "余额 USD"),
            ("paidUsd", "已付 USD"),
            ("billedBytes", "计费字节"),
        ):
            if item.get(field) is not None:
                lines.append(f"{name} {item[field]}")
        if item.get("skipped"):
            lines.append("本轮跳过")
        if key.startswith("export"):
            unit = item.get("currency", "")
            for field, name in (("cost", "成本"), ("credits", "抵扣")):
                val = item.get(field)
                lines.append(
                    f"{name} {unit} " + ("未知" if val is None else str(val))
                )
        for field, label in (
            ("start", "起"),
            ("end", "止"),
            ("exported", "导出"),
            ("success", "成功"),
            ("attempt", "尝试"),
            ("next", "下次"),
            ("blockedUntil", "限流至"),
        ):
            if item.get(field):
                lines.append(label + " " + _stamp(item[field]))
    return lines


def _window_lines(windows: list) -> list[str]:
    """Use real quota windows only. A reset never implies recovered access."""
    lines = []
    now = time.time()
    for item in windows:
        lines.append(
            " ".join(
                str(item[key])
                for key in ("period", "bucket", "unit", "model")
                if item.get(key)
            )
        )
        if item.get("remaining") is not None:
            lines.append(
                "剩余 "
                + str(item["remaining"])
                + (" / " + str(item["limit"]) if "limit" in item else "")
            )
        if item.get("usedPercent") is not None:
            lines.append(f"已用 {item['usedPercent']:.1f}%")
        if item.get("source"):
            lines.append("来源 " + item["source"])
        if item.get("observed"):
            lines.append("采样 " + _stamp(item["observed"]))
        reset = item.get("reset")
        if item.get("clockInvalid"):
            lines.append("时钟待同步")
            continue
        if item.get("stale"):
            lines.append("旧读数 已过期")
        if item.get("waiting") or (reset and reset <= now):
            lines.append("等待刷新")
            continue
        if not item.get("stale"):
            if item.get("exhausted"):
                lines.append("额度耗尽")
            elif item.get("warning"):
                lines.append("额度临界")
        if reset:
            lines.append(f"{max(1, int(reset - now))} 秒后重置")
    return lines


def _details(entry: dict) -> list[str]:
    """Use a strict list of audit fields. Never stringify a command."""
    rows = [
        entry.get("op", ""),
        _result_name(entry.get("result", "")),
        _stamp(entry.get("at")),
        "主体 " + entry.get("by", "未知"),
        "对象 " + entry.get("objectRef", "未知"),
        "修订 {} -> {}".format(
            entry.get("revision", "?"), entry.get("finalRevision", "?")
        ),
    ]
    if entry.get("completed"):
        rows.append("完成 " + _stamp(entry["completed"]))
    if entry.get("operationId"):
        rows.append("操作 " + entry["operationId"])
    for key, title in RESULTS.items():
        if key in entry:
            rows.append(f"{title} {entry[key]}")
    if entry.get("op") in ("grant", "rotateGrant", "enroll") and (
        entry.get("result") == "ok"
    ):
        rows += ["密钥只在签发时显示", "遗失请撤销重签或重新绑定"]
    if entry.get("op") == "switchAccount":
        rows.append("涉及路由 " + str(len(entry.get("groupRefs", []))))
        rows.append("首选" if entry.get("mode") == "prefer" else "锁定")
    return rows


def _history_lines(reply: dict, aliases: dict | None = None) -> list[str]:
    """Keep unavailable quantities distinct from zero and list time gaps."""
    totals = reply["summary"]
    rows = ["范围 UTC 含始不含末"]
    if not totals.get("requests"):
        rows.append("无样本")
    else:
        rows.append(f"成功率 {totals['successes'] / totals['requests']:.1%}")
        for key, label in (
            ("requests", "请求"),
            ("successes", "成功"),
            ("attempts", "上游尝试"),
            ("latencyMs", "耗时 ms"),
            ("firstMs", "首字 ms"),
            ("tokensPerSecond", "Token/s"),
            ("input", "输入"),
            ("output", "输出"),
            ("cacheRead", "缓存读"),
            ("cacheWrite", "缓存写"),
            ("reasoning", "推理"),
            ("estimatedUsd", "估价 USD"),
            ("priced", "有估价"),
            ("missing", "缺样"),
        ):
            val = totals.get(key)
            rows.append(label + " " + ("未知" if val is None else str(val)))
    for gap in reply.get("gaps", []):
        rows += [
            "留存已关闭"
            if gap.get("paused")
            else "缺口 {} 条".format(gap.get("count", "未知")),
            _stamp(gap.get("start")),
            _stamp(gap.get("end")),
        ]
    for record in reply.get("breakdown", []):
        key = record["key"]
        label = key if aliases is None else aliases.get(key, "已解绑 " + key)
        value = record.get("estimatedUsd")
        rows += [
            label,
            f"成功 {record['successes']} / {record['requests']}",
            "估价 USD " + ("未知" if value is None else str(value)),
            "缺样 " + str(record.get("missing", 0)),
        ]
    for point in reply.get("points", []):
        rows += [
            _stamp(point.get("bucket")),
            f"请求 {point['requests']} 缺样 {point.get('missing', 0)}",
        ]
    return rows


def _size(value: int) -> str:
    if value < 1024**2:
        return f"{value / 1024:.1f} KiB"
    return f"{value / 1024**2:.1f} MiB"


def _fit(text: str, max_px: int) -> str:
    """Fit a line using the real width of CJK and ASCII glyphs."""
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


def _web_route(port: int) -> str:
    from shared import shortcut

    from . import install

    entry = shortcut.Shortcut(install.LAYOUT, port)
    if entry.available(Path("/") / install.RECEIPT, install.PACKAGE):
        return entry.route
    return ""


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
        wire = {k: v for k, v in cmd.items() if not k.startswith("_")}
        if op == "refresh":
            start = info.dispatch(
                info.PANEL, {"op": "preview", "command": wire}
            )
            if "operationId" not in start:
                return {"error": "未取得刷新操作号"}
            wire["operationId"] = start["operationId"]
        try:
            response = info.dispatch(info.PANEL, wire, timeout=8)
        except (OSError, ValueError):
            if "operationId" in wire and op != "ackOperation":
                return dict(error="结果待核实", lost=wire["operationId"])
            raise
        if op == "state" and "revision" in response:
            if detail := cmd.get("_detail"):
                kind, name = detail
                _load_item(response, kind, name)
            for key, method, param in (
                ("batch", "refreshStatus", "batchId"),
                ("operation", "operationStatus", "operationId"),
            ):
                ref = cmd.get("_" + key)
                if ref:
                    result = info.dispatch(
                        info.PANEL, {"op": method, param: ref}
                    )
                    response["_" + key] = result
        if op == "state" and "setup" in response:
            if cmd.get("setupView") or response["setup"].get("problem"):
                from . import setup

                response["job"] = setup.panel_state(response["setup"], cmd)
            else:
                response["job"] = {"stage": "waiting"}
            port = response.get("webAccess", {}).get("activePort")
            if cmd.get("access") and port and response.get("urls"):
                response["shortcut"] = _web_route(port)
        return response
    except (OSError, ValueError, KeyError):
        return {"error": "后台未连接"}


def _load_item(state: dict, kind: str, name: str) -> None:
    """Fetch only the visible card when the index omits heavy fields."""
    collection = state[kind + "s"]
    detail_key = "usage" if kind == "account" else "members"
    if name not in collection or detail_key in collection[name]:
        return
    reply = info.dispatch(
        info.PANEL,
        {
            "op": "detail",
            "kind": kind,
            "name": name,
            "revision": state["revision"],
        },
    )
    if reply.get("revision") == state["revision"] and "item" in reply:
        collection[name] = collection[name] | reply["item"]


ASSETS = Path(__file__).resolve().parents[1] / "assets"


class Panel(account_ui.AccountViews):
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
            self.glyphs = bytes.fromhex(source.read())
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
        self.batch: dict = {}
        self.operation: dict = {}
        self.records: list = []
        self.record_count = self.record_offset = 0
        self.original: dict = {}
        self.initial_refs: dict = {}
        self.verify_url = ""
        self.verify_until = 0.0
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
        self.original.clear()
        self.verify_url = ""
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
            if reply.get("lost"):
                self.operation = dict(
                    operationId=reply["lost"], result="requested"
                )
                self.elapsed = 0
            if self.view == "confirm" and (
                op == "preview" or op == (self.confirm or {}).get("op")
            ):
                self._forget_secrets()
                self.confirm = None
                self._pop()
                self.elapsed = 0
            self.failed = reply.get("startFailed", False)
            self._notify(reply["error"])
        elif op == "chooseDesktop":
            self._notify("已选择电脑会话")
            self.elapsed = 0
        elif op == "state":
            if cmd.get("_batch") == self.batch.get("batchId"):
                batch = reply.pop("_batch", None)
                if batch:
                    self.batch = batch
            if cmd.get("_operation") == self.operation.get("operationId"):
                result = reply.pop("_operation", None)
                if result:
                    self.operation = result
                    if result.get("result") != "requested":
                        self._notify(_result_name(result.get("result")))
                        self.verify_url = ""
            if (
                self.status.get("job") != reply.get("job")
                and self.view == "setup"
            ):
                self.review_gate.reset()
            if self.view == "conflict" and self.status.get(
                "revision"
            ) != reply.get("revision"):
                self.review_gate.reset()
                self.page = self.nav.current.page = 0
            self.status = reply
            self.failed = False
            self._check_conflict()
        elif op == "identityDetail":
            if reply["revision"] != self.status["revision"]:
                self._notify("配置已变化 请重开")
                return
            self.status["identities"][cmd["name"]] = reply["item"]
            self._authorization("capabilities")
        elif op == "switchPreview":
            if reply["revision"] == self.status["revision"]:
                self.switch_result(cmd, reply)
            else:
                self._notify("配置已变化 请重新选择")
        elif op == "accountModels":
            if reply["revision"] != self.status["revision"]:
                self._notify("配置已变化 请重新选择")
                return
            self._push("modelList")
            self.nav.current.state.update(
                member=cmd.get("_member"),
                models=reply["models"],
                default=reply["defaultModelRef"],
                ref=cmd["ref"],
                revision=reply["revision"],
            )
        elif op == "ackOperation":
            self._pop()
            self.elapsed = 0
        elif op == "detail":
            kind = cmd["kind"]
            name = cmd["name"]
            if (
                reply.get("revision") != self.status.get("revision")
                or cmd.get("revision") != reply.get("revision")
                or name not in self.status[kind + "s"]
            ):
                self._notify("配置已变更 请重开")
                self.elapsed = 0
                return
            self.status[kind + "s"][name].update(reply["item"])
            self._act(cmd["_resume"])
        elif op == "preview":
            if self.view != "confirm" or cmd["command"] != self.confirm:
                return
            if reply.get("revision") != self.confirm["revision"]:
                self._forget_secrets()
                self.confirm = None
                self._pop()
                self._notify("修订冲突 请核对")
                self.elapsed = 0
                return
            if reply.get("operationId"):
                self.confirm["operationId"] = reply["operationId"]
            self.labels.extend(reply["impact"])
            self.nav.current.state["reviewed"] = True
            self.review_gate.reset()
            self.page = self.nav.current.page = 0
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
            self.batch = reply
            self.elapsed = 0
            if self.view != "batch":
                self._push("batch")
        elif op in ("audit", "unsettled"):
            if cmd.get("offset") and not reply["items"]:
                self._queue(op, offset=0)
                return
            self.records = reply["items"]
            self.record_count = reply["total"]
            self.record_offset = cmd.get("offset", 0)
            page = cmd.get("_page", 0)
            if self.view != op:
                self._push(op, page=page)
            self.page = self.nav.current.page = page
            self._clear_hits()
        elif op == "history":
            self.detail_title = "历史统计"
            aliases = None
            if cmd.get("filters", {}).get("breakdown") == ACCOUNT_KIND:
                aliases = {
                    a["ref"]: n for n, a in self.status["accounts"].items()
                }
            self.details = _history_lines(reply, aliases)
            if self.view != "details" or not self.nav.current.state.get(
                "history"
            ):
                self._push("details")
            self.page = self.nav.current.page = 0
            self.nav.current.state.update(
                history=cmd.get("filters", {}),
                previous=cmd.get("_previous", []),
                more=reply.get("nextCursor"),
            )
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
            if reply.get("accepted"):
                self.quitted = True
                self._release()
                self.view = "removed"
            else:
                self._pop()
                self._notify("退出未确认")
        elif "enrollment" in reply or "issued" in reply:
            self.draft = {}
            self.one_time = reply.get("enrollment", reply.get("issued"))
            self.binding = "enrollment" in reply
            self.one_time_until = time.monotonic() + 90
            if self.view == "confirm":
                self._pop()
            if self.view == "form":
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
            if op in (
                "deleteAccount",
                "deleteGroup",
                "revoke",
                "reconcile",
            ) and self.view in ("account", "group", "grant", "unsettled"):
                self._pop()
            if op == "switchAccount":
                while self.view in (
                    "switchRows",
                    "switchMode",
                    "switchSelect",
                    "switchStart",
                ):
                    self._pop()
            if op in ("addModel", "updateModel", "removeModel"):
                while self.view in ("modelList", "modelView"):
                    self._pop()
            if op == "account" and self.view == "account":
                self._pop()
            if reply.get("verificationUrl"):
                self.verify_url = reply["verificationUrl"]
                self.verify_until = time.monotonic() + 300
                self._push("verification")
            elif op in ("linkCancel", "linkForget"):
                self.verify_url = ""
                if op == "linkForget" and self.view == "subscription":
                    self._pop()
            if reply.get("operationId"):
                self.operation = {
                    "operationId": reply["operationId"],
                    "result": "requested",
                }
            self._notify("操作已受理")
        if op not in ("state", "storage", "preview") and not self.queued:
            self.confirm = None

    def _poll(self, dt_sec: float) -> None:
        self.scan -= dt_sec
        self.elapsed -= dt_sec
        if (
            self.connection is not None
            and not self.pending
            and lifecycle.hold_poll(self.connection) == "quit"
        ):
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
            from shared import quota

            self.sent = {"op": "storage"}
            self.scan = quota.INTERVAL
        elif self.elapsed <= 0:
            self.sent = {
                "op": "state",
                "access": self.view == "web",
                "setupView": self.view == "setup",
            }
            card = self._current_card()
            if card:
                self.sent["_detail"] = card
            if (
                self.view == "batch"
                and self.batch.get("batchId")
                and (self.batch.get("waiting") or self.batch.get("running"))
            ):
                self.sent["_batch"] = self.batch["batchId"]
            if self.operation.get("result") == "requested":
                self.sent["_operation"] = self.operation["operationId"]
            self.elapsed = 0.65
        else:
            return
        self.pending = self.pool.submit(self._request, self.sent)

    def _text(self, y: int, s: str, color=WHITE, cx=None) -> None:
        text = _fit(str(s), self.width)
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
        for box, (title, act) in zip(rects, items, strict=True):
            if act == "kb:done" and (self.confirm or {}).get("op") == "stop":
                title = "退出"
                bg, fg = RED, WHITE
            elif act in ("save", "kb:done"):
                bg, fg = GOLD, DARK
            elif (
                style == "danger"
                or act
                in (
                    "set:quit",
                    "purge",
                    "clearLogs",
                    "clearHistory",
                    "uninstall",
                    "unbind",
                )
                or (
                    act == "confirm"
                    and self.confirm
                    and self.confirm.get("op")
                    in (
                        "stop",
                        "unbind",
                        "remove",
                        "clearLogs",
                        "clearHistory",
                        "deleteAccount",
                        "deleteGroup",
                        "revoke",
                        "rotateGrant",
                    )
                )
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

    def _draw_nav(self, total: int = 1, *, back_op: str = "nav:back") -> None:
        self._draw_row(
            touch_ui.NAV_Y,
            touch_ui.Pager.nav_row(total, back_action=back_op),
            style="nav",
        )

    def _lines_screen(self, title: str, lines: list[str]) -> None:
        state = self.nav.current.state
        actions = []
        if self.view == "desktop":
            actions.append(("选择会话", "chooseDesktop:" + state["ref"]))
        if state.get("previous"):
            actions.append(("上一批", "historyPrevious"))
        if state.get("more"):
            actions.append(("下一批", "historyMore"))
        visible_lines, page, total = touch_ui.Pager.slice_items(
            _wrap(lines, self.width), self.page, 4 if actions else 6
        )
        self.page = self.nav.current.page = page
        self.pages = total
        self._header(touch_ui.Pager.header(title, page, total))
        for i, line in enumerate(visible_lines):
            color = (
                RED
                if "已达上限" in line
                else GOLD
                if "预算提醒" in line
                else WHITE
            )
            self._text(36 + i * 24, line, color)
        if actions:
            self._draw_row(touch_ui.ACTION_Y, actions)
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
        self.original = copy.deepcopy(self.draft)
        self.initial_refs = self._refs()
        self.fields = fields
        self._push("form")

    def _confirm(self, cmd: dict, title: str, lines: list[str]) -> None:
        self.confirm = {"revision": self.status.get("revision"), **cmd}
        self.caption = title
        self.labels = lines or ["请核对后确认"]
        self._push("confirm")
        if cmd["op"] in ("remove", "setup"):
            self.nav.current.state["reviewed"] = True
        else:
            self._queue("preview", command=self.confirm)

    def _refs(self) -> dict:
        return {
            kind: {n: it.get(field) for n, it in self.status[kind].items()}
            for kind, field in (("accounts", "ref"), ("groups", "id"))
        }

    def _forget_secrets(self) -> None:
        for key, _, kind in self.fields:
            if kind in ("masked", "otp"):
                self.draft.pop(key, None)
        if self.kb and self.kb.masked:
            self.kb.value = ""

    def _current_card(self):
        for entry in reversed(self.nav.entries):
            if "card" in entry.state:
                return entry.state["card"]
        return None

    def _check_conflict(self, *, saving=False):
        """Preserve safe edits and require explicit review of a fresh index."""
        if (
            not self.draft
            or self.draft["op"] == "history"
            or self.draft["revision"] == self.status.get("revision")
            or self.view not in ("form", "confirm", "keyboard", "picker")
            or self.busy
        ):
            return False
        if self.view == "keyboard" and self.kb and not self.kb.masked:
            # Finish or cancel a public field before presenting the conflict.
            return True
        if (
            not saving
            and self.view == "form"
            and self.nav.current.state.get("seenConflict")
            == self.status["revision"]
        ):
            return False
        self._forget_secrets()
        self.confirm = self.kb = None
        while self.view != "form" and len(self.nav.entries) > 1:
            self._pop()
        self._push("conflict")
        return True

    def _comparison(self):
        """Compare by immutable references, even when an alias was reused."""
        d, s = self.draft, self.status
        kind = d["op"]
        name = d.get("name", "")
        rows = [
            "其他端已改配",
            "修订 {} -> {}".format(d["revision"], s["revision"]),
            "保留非敏感草稿",
            "密钥和动态码已清除",
        ]
        current = s
        safe = kind not in ("bind", "reconcile", "linkStart")
        if kind in ("account", "group"):
            key = kind + "s"
            ref = self.initial_refs[key].get(name)
            current = s[key].get(name, {})
            if ref != self._refs()[key].get(name):
                safe = False
            if ref and kind == "group" and "members" not in current:
                safe = False
            rows.append(name)
        references = self._refs()
        for key, title, form in self.fields:
            if form in ("otp", "masked"):
                continue
            previous = self.original.get(key)
            live = current.get(key, previous)
            if key in ("members", "groups"):
                field = "accounts" if key == "members" else "groups"
                if any(
                    self.initial_refs[field].get(n) != references[field].get(n)
                    for n in d[key]
                ):
                    safe = False
            if previous != live or previous != d.get(key):
                rows += [
                    title + " 原 " + _describe(previous),
                    "当前 " + _describe(live),
                    "草稿 " + _describe(d.get(key)),
                ]
        if not safe:
            rows.append("对象已变 请返回重开")
        return rows, safe

    def _review(self, title: str, lines: list[str], button, danger=False):
        """Keep navigation separate from confirmation and deletion."""
        rows, page, total = touch_ui.Pager.slice_items(
            _wrap(lines, self.width), self.page, 4
        )
        self.page = self.nav.current.page = page
        self.pages = total
        self.review_gate.visit(page, total)
        self._header(touch_ui.Pager.header(title, page, total))
        for i, line in enumerate(rows):
            self._text(34 + i * 24, line)
        if not self.review_gate.ready(total):
            self._text(134, "请翻页核对全部内容", MUTED)
        elif button:
            self._draw_row(
                touch_ui.ACTION_Y,
                [button],
                style="danger" if danger else "normal",
            )
        self._draw_nav(total)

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
                [("确认安装", "apply")] if ready else [("刷新源", "refresh")]
            )
            self._draw_row(touch_ui.ACTION_Y, action_items)
            self._draw_nav(total, back_op="cancel")
            return
        self._header("启动检查")
        system = snap.get("system", {})
        affected = [k for k, v in system.items() if v != "verified"]
        self._text(
            30, ",".join(snap.get("missing", [])) or "Tornado/cryptography"
        )
        self._text(
            50,
            job.get("reason")
            or ("缺少依赖" if snap.get("missing") else snap.get("problem"))
            or ("检查通过" if snap else "检查中"),
        )
        self._text(
            70,
            startup.detail(self.status.get("startup", {}), self.check_index),
            MUTED,
        )
        self._text(
            90,
            "需复核 " + ",".join(affected)
            if affected
            else "系统检查通过"
            if system
            else "系统待检查",
            GOLD if affected else MUTED,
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
        lines = []
        for url in s.get("urls", []):
            lines.append(url)
            if s.get("shortcut"):
                port = s.get("port", 443)
                suffix = "" if port == 443 else f":{port}"
                lines.append(url.rsplit(":", 1)[0] + suffix + s["shortcut"])
            else:
                lines.append("请使用端口直连")
        if not lines:
            lines = [s.get("webError") or "未监听", "请检查网络与依赖"]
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
            ("订阅查额已授权" if data.get("canReadQuota") else "订阅查额未授权")
            if data.get("identityRef")
            else ("查账已配置" if data["billable"] else "查账未授权"),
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
            "目录状态 " + data.get("accessStatus", "待验证"),
            "计费范围内的多把密钥不重复累计",
        ]
        info_lines += account_ui.budget_lines(data)
        info_lines += ["关联模型 " + str(data.get("modelCount", 1))]
        for m in data.get("models", []):
            info_lines.append(m["target"] + " / " + m["model"])
            if (m.get("cooldownUntil") or 0) > time.time():
                info_lines.append("模型冷却至 " + _stamp(m["cooldownUntil"]))
        if data.get("identityRef"):
            lines = self.status.get("identities", {})
            alias = next(
                (
                    n
                    for n, r in lines.items()
                    if r.get("ref") == data["identityRef"]
                ),
                "待验证",
            )
            info_lines.append("订阅 " + alias)
        if data.get("exportBilling"):
            export = data["exportBilling"]
            info_lines += [
                "BigQuery 只读导出",
                "每次最多 {} 字节".format(export.get("maxBytes", "未知")),
                "独立查询可能计费",
            ]
        if reading.get("stale"):
            info_lines.append("旧读数 已过期")
        if tightest := data.get("tightest"):
            info_lines += ["最紧张窗口", *_window_lines([tightest])]
        if data.get("nextReset"):
            info_lines.append("最近重置 " + _stamp(data["nextReset"]))
        info_lines += _reading_lines(reading) or ["暂无官方读数"]
        if data.get("rates"):
            _, i_rate, o_rate = data["rates"]
            info_lines.extend(
                ["最高微美元每百万", f"输入 {i_rate}", f"输出 {o_rate}"]
            )
        if health := data["health"].get("reason"):
            info_lines.append("状态 " + health)
        if until := data["health"].get("until"):
            info_lines.append("冷却至 " + _stamp(until))
        info_lines += _window_lines(data.get("windows", []))
        return info_lines

    def _picker(self):
        """Show the full alias before changing any reference or priority."""
        name, title, _ = self.field
        options = self.filter_choices[name]
        page = touch_ui.Pager.clamp(self.page, len(options), 1)
        self.page = self.nav.current.page = page
        self.pages = max(1, len(options))
        self._header(touch_ui.Pager.header(title, page, self.pages))
        if options:
            key = options[page]
            label = key or ("全部" if name != "identityRef" else "不使用订阅")
            if name == "identityRef" and key:
                label = self._identity_alias(key)
            elif name == "breakdown":
                label = "不展开"
                if key:
                    label = "按账号" if key == "account" else "按模型"
            elif name == "bucket":
                label = {
                    "hour": "小时",
                    "day": "日",
                    "week": "周",
                    "month": "月",
                }[key]
            lines = _wrap([label], self.width)
            # The longest legal route is 128 ASCII bytes, up to seven lines.
            for i, row in enumerate(lines[:7]):
                self._text(30 + 17 * i, row)
            if name in ("members", "groups"):
                selected = self.draft[name]
                if key in selected:
                    order = selected.index(key) + 1
                    buttons = [(f"移除{order}", "pick:remove")]
                    if order > 1 and name == "members":
                        buttons.append(("上移", "pick:up"))
                    if order < len(selected) and name == "members":
                        buttons.append(("下移", "pick:down"))
                else:
                    buttons = [(f"加入第 {len(selected) + 1} 位", "pick:add")]
            else:
                buttons = [("选择", "pick:use")]
            self._draw_row(touch_ui.ACTION_Y, buttons)
        else:
            self._text(88, "暂无可选项", MUTED)
        self._draw_nav(self.pages)

    def _identity_alias(self, ref):
        for name, value in self.status.get("identities", {}).items():
            if value.get("ref") == ref:
                return name
        return "失效授权"

    def _pick(self, action):
        name = self.field[0]
        item = self.filter_choices[name][self.page]
        if action == "use":
            self.draft[name] = item
            if name == "identityRef" and item:
                self.draft.pop("call", None)
                self.draft["clearCall"] = True
            self._pop()
            return
        selected = list(self.draft[name])
        if action == "add" and item not in selected:
            if name == "members" and len(selected) >= 32:
                self._notify("最多32个成员")
                return
            selected.append(item)
        elif item in selected:
            pos = selected.index(item)
            selected.pop(pos)
            if action in ("up", "down"):
                selected.insert(
                    max(0, pos + (1 if action == "down" else -1)), item
                )
        self.draft[name] = selected
        if name == "members":
            self.draft["mappingApproved"] = False
            if self.draft["selected"] not in selected:
                self.draft["selected"] = selected[0] if selected else ""
        self._clear_hits()

    def _records(self, audit):
        """Order server pages in one cyclic list, keeping only one page."""
        total = touch_ui.Pager.total_pages(self.record_count, 3)
        page = touch_ui.Pager.clamp(self.page, self.record_count, 3)
        self.page = self.nav.current.page = page
        self.pages = total
        caption = "操作审计" if audit else "待核账 UTC"
        self._header(touch_ui.Pager.header(caption, page, total))
        if not self.record_count:
            self._text(75, "暂无记录", MUTED)
        offset = page * 3 - self.record_offset
        for i, row in enumerate(self.records[offset : offset + 3]):
            if audit:
                title = row["op"] + " " + _result_name(row["result"])
            else:
                title = row["period"] + " " + (row["name"] or "已删组")
            self._draw_row(20 + i * 44, [(title, "record:" + str(offset + i))])
        self._draw_row(touch_ui.ACTION_Y, [("重新读取", self.view)])
        self._draw_nav(total)

    def _subscriptions(self):
        s = self.status
        items = [
            ("Google" if k == "Antigravity" else k, "provider:" + k)
            for k in rules.SITES
        ]
        for peer in s.get("desktop", []):
            label = ("*" if peer["selected"] else "") + peer["alias"][:5]
            items.append((label, "desktop:" + peer["ref"]))
        for name in s.get("identities", {}):
            items.append((name, "identity:" + name))
        self._menu("个人订阅", items)

    def _authorization(self, op):
        s = self.status
        state = self.nav.current.state
        name, provider = state["identity"], state["provider"]
        item = s.get("subscriptions", {}).get(provider, {})
        record = s.get("identities", {}).get(name, {})
        if name and (
            "ref" in record and record["ref"] != state.get("ref") or not record
        ):
            self._notify("授权已变更 请重开")
            return
        if op == "capabilities":
            if (
                record.get("ref")
                and "models" not in record
                and s.get("compact")
            ):
                self._queue(
                    "identityDetail",
                    name=name,
                    ref=record["ref"],
                    revision=s["revision"],
                )
                return
            self.detail_title = "订阅授权"
            self.details = [provider, name]
            if record.get("status"):
                self.details += [
                    "状态 " + record["status"],
                    "到期 " + _stamp(record.get("expires")),
                ]
                self.details += [
                    "已授 " + _describe(record.get("permissions")),
                    "模型 " + _describe(record.get("models")),
                ]
            for field, label in (
                ("canLogin", "设备登录"),
                ("usage", "读取额度"),
                ("invoke", "统一调用"),
                ("switch", "账号切换"),
            ):
                self.details.append(
                    label + (" 已开放" if item.get(field) else " 未获准")
                )
            if reason := item.get("reason"):
                self.details.append(reason)
            if provider in rules.SITES:
                self.details += ["官方入口", rules.SITES[provider]]
            self._push("details")
            return
        if op == "linkStart" and not name:
            if item.get("canLogin"):
                self._edit(
                    op, [("name", "授权别名", "text")], provider=provider
                )
            return
        title = {
            "linkStart": "重新授权",
            "linkCancel": "取消登录",
            "linkRenew": "续期授权",
            "linkRevoke": "撤销授权",
            "linkForget": "移除本机登记",
        }[op]
        cmd = {"op": op, "name": name}
        if record.get("ref"):
            cmd["ref"] = record["ref"]
        self._confirm(cmd, title, [provider, name, title])

    def _account_fields(self):
        """Exclude optional inputs unless permitted for this account type."""
        d = self.draft
        self.fields = [
            row
            for row in self.fields
            if row not in EXPORT_FIELDS
            and row[0] not in ("configureExport", "identityRef")
        ]
        provider = PROVIDERS.get(d["target"])
        site = self.status.get("subscriptions", {}).get(provider, {})
        if site.get("invoke") or site.get("usage") or d.get("identityRef"):
            self.fields.append(("identityRef", "订阅授权", "choice"))
        gemini = d["target"] == "gemini"
        for index, (key, _, _) in enumerate(self.fields):
            if key == "billing":
                title = "只读令牌" if gemini else "查账密钥"
                self.fields[index] = ("billing", title, "masked")
            elif key in ("project", "billingHelp"):
                self.fields[index] = (
                    ("billingHelp", "查账说明", "help")
                    if gemini
                    else ("project", "项目标识", "masked")
                )
        if gemini:
            self.fields.append(("configureExport", "设导出", "bool"))
            if d.get("configureExport"):
                self.fields.extend(EXPORT_FIELDS)
            else:
                for key, _, _ in EXPORT_FIELDS:
                    d.pop(key, None)
        else:
            for key, _, _ in EXPORT_FIELDS:
                d.pop(key, None)

    def _prepare_command(self):
        """Build a single preview command, transforming only UI fields."""
        cmd = self.draft.copy()
        if cmd["op"] == "group":
            selected = [
                self.status["accounts"].get(n, {}) for n in cmd["members"]
            ]
            cmd["bindings"] = {
                a["ref"]: cmd.get("bindings", {}).get(
                    a["ref"], a.get("defaultModelRef")
                )
                for a in selected
                if a.get("defaultModelRef")
            }
            original = self.original["name"]
            if original and cmd["name"] != original:
                self._notify("改名请新建路由")
                return None
            if not original and cmd["name"] in self.status["groups"]:
                self._notify("已有同名路由")
                return None
        if cmd["op"] == "group" and (
            not cmd["members"] or cmd["selected"] not in cmd["members"]
        ):
            self._notify("请选择成员与锁定账号")
            return None
        if cmd["op"] == "reconcile" and (
            not cmd.get("verified") or "actualMicros" not in cmd
        ):
            self._notify("请先核实账单及金额")
            return None
        if cmd["op"] != ACCOUNT_KIND:
            return cmd
        if cmd.get("newName") == cmd.get("name"):
            cmd.pop("newName", None)
        if cmd.get("identityRef") and any(
            cmd.get(k) for k in ("call", "billing", "project")
        ):
            self._notify("请只选一种调用授权")
            return None
        if cmd.pop("configureExport", False):
            if (
                cmd["target"] != "gemini"
                or not cmd.get("billing")
                or cmd.get("clearBilling")
                or not all(cmd.get(k) for k, _, _ in EXPORT_FIELDS)
                or not 1 <= cmd["maxBytes"] <= 2**40
            ):
                self._notify("请核对只读授权与导出表")
                return None
            fields = {k: cmd.pop(k) for k, _, _ in EXPORT_FIELDS}
            fields["project"] = fields.pop("exportProject")
            cmd["exportBilling"] = fields
        elif (
            cmd["target"] == "gemini"
            and cmd.get("billing")
            and not (
                self.status["accounts"]
                .get(cmd["name"], {})
                .get("exportBilling")
            )
        ):
            self._notify("请确认导出查询范围")
            return None
        return cmd

    def _reconcile(self, row):
        context = [
            row.get("name") or "路由组已删除",
            "组引用 " + row["groupRef"],
            "UTC " + row["period"],
            f"已结算 {row.get('usedMicros', 0)} 微美元",
            f"待核实 {row['unknownMicros']} 微美元",
            "按该月全部待结算核账",
        ]
        self._edit(
            "reconcile",
            [
                ("actualMicros", "实付微元", "int"),
                ("verified", "已核账", "bool"),
            ],
            groupRef=row["groupRef"],
            period=row["period"],
            unknownMicros=row["unknownMicros"],
        )
        self.nav.current.state["context"] = context

    def _route_lines(self, group: dict) -> list[str]:
        """Distinguish current policy, active calls and last finished call."""
        s = self.status
        members = group["members"]
        aliases = {a["ref"]: n for n, a in s["accounts"].items()}
        rows = [
            self.selected,
            "自动" if group["auto"] else "手动锁定",
            "首选 " + (members[0] if group["auto"] else group["selected"]),
            "组内顺序",
        ]
        for i, name in enumerate(members, 1):
            account = s["accounts"].get(name, {})
            model = group.get("modelNames", {}).get(
                account.get("ref"), account.get("model", "")
            )
            rows.extend(
                [
                    f"{i}. {name}",
                    f"{account.get('provider', account.get('target', ''))} {model}",
                ]
            )
            if account.get("enabled") is False:
                rows.append("已停用")
        for active in s.get("active", []):
            if active.get("groupRef") == group.get("id") and group.get("id"):
                rows.append("在途 " + aliases.get(active["ref"], "已移除"))
        recent = group.get("recent") or {}
        rows += [
            "最近 " + aliases.get(recent.get("account"), "无"),
            recent.get("model", "暂无结果"),
            _result_name(recent.get("outcome")),
        ]
        for item in s.get("switches", []):
            if item.get("groupRef") == group["id"]:
                rows.append("切换 " + item["reason"])
                break
        spending = group.get("spending", {})
        rows.append("UTC " + spending.get("period", "未知"))
        for key, label in (
            ("limit", "月限"),
            ("used", "结算"),
            ("held", "在途"),
            ("unknown", "未知"),
            ("remaining", "可用"),
        ):
            value = spending.get(key + "Micros")
            rows.append(
                label
                + " USD "
                + ("未知" if value is None else f"{value / 1e6:g}")
            )
        return rows

    def _subscription(self):
        state = self.nav.current.state
        name, provider = state["identity"], state["provider"]
        item = self.status.get("subscriptions", {}).get(provider, {})
        buttons = [("授权范围", "capabilities")]
        if name:
            record = self.status["identities"].get(name, {})
            if record.get("pending"):
                buttons.append(("取消登录", "linkCancel"))
            elif record and item.get("canLogin"):
                buttons.append(("重新授权", "linkStart"))
                if record.get("status") in ("valid", "failed", "expiring"):
                    buttons.append(("续期", "linkRenew"))
                if record.get("status") != "revoked":
                    buttons.append(("撤销", "linkRevoke"))
            if record.get("ref") and not record.get("pending"):
                buttons.append(("移除本机登记", "linkForget"))
        elif item.get("canLogin"):
            buttons.append(("新建授权", "linkStart"))
        self._menu(name or provider, buttons)

    def _batch(self):
        batch = self.batch or self.status.get("refreshBatch")
        if not batch or batch.get("error"):
            rows = [(batch or {}).get("error", "暂无刷新记录")]
        else:
            rows = [
                f"总计 {batch['total']} 等待 {batch['waiting']}",
                f"执行 {batch['running']} 成功 {batch['ok']}",
                f"失败 {batch['failed']} 跳过 {batch['skipped']}",
                f"变更 {batch['changed']} 中断 {batch['interrupted']}",
                f"未完成 {batch.get('unfinished', 0)}",
            ]
            for name, phase in batch["items"].items():
                info = batch.get("details", {}).get(name, {})
                rows.append(name + " " + _result_name(phase))
                if info.get("reason"):
                    rows.append("原因 " + info["reason"])
                if info.get("next"):
                    rows.append("下次 " + _stamp(info["next"]))
        self._lines_screen("刷新进度", rows)

    def _paint(self) -> None:
        s, v = self.status, self.view
        if self.busy and (self.queued or getattr(self, "sent", {})).get(
            "op"
        ) in ("remove", "stop"):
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
            op = (self.confirm or {}).get("op")
            needs_otp = op in ("stop", "unbind", "enroll") and s.get("otpBound")
            button = None
            if self.nav.current.state.get("reviewed"):
                button = (
                    "输入动态码"
                    if needs_otp
                    else "确认退出"
                    if op == "stop"
                    else "确认",
                    "confirm",
                )
            self._review(
                self.caption,
                self.labels,
                button,
                danger=op
                in (
                    "stop",
                    "unbind",
                    "remove",
                    "clearLogs",
                    "clearHistory",
                    "revoke",
                    "rotateGrant",
                    "linkRevoke",
                    "linkForget",
                ),
            )
            return
        if v == "conflict":
            lines, safe = self._comparison()
            self._review(
                "配置冲突",
                lines,
                ("重新编辑", "rebase") if safe else None,
            )
            return
        if "accounts" not in s and v not in ("settings", "maintenance"):
            self._header("AI Dashboard")
            message = self.guard.progress or "正在连接设备"
            self._text(86, "后台未连接" if self.failed else message, MUTED)
            self._draw_row(
                touch_ui.ACTION_Y, [("重试", "retry"), ("设置", "settings")]
            )
            return
        if self.paint_accounts():
            return
        if v == "home":
            self._header("AI Dashboard")
            self._text(42, f"{len(s['accounts'])} 账号 {len(s['groups'])} 路由")
            self._text(
                72,
                ("维护 待确认 " + str(s["unreadCount"]) + " 项")
                if s.get("unreadCount")
                else (
                    "调用已开启" if s["externalEnabled"] else "内网调用已关闭"
                ),
                MUTED,
            )
            self._draw_row(
                108,
                [
                    ("账号", "accounts"),
                    ("用量", "usage"),
                    ("切换", "switchStart"),
                ],
            )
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
            lines = _wrap(self._web_lines(s), self.width)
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
                    30 + 19 * i,
                    name + " " + (_size(val) if val is not None else "未知"),
                )
            self._draw_row(
                108,
                [("留存" + _describe(s["historyEnabled"]), "historyEnabled")],
            )
            self._draw_row(
                touch_ui.ACTION_Y,
                [("清空日志", "clearLogs"), ("清除历史", "clearHistory")],
                style="danger",
            )
            self._draw_nav(1)
        elif v == "setup":
            self._setup()
        elif v == "features":
            self._menu(
                "功能设置",
                [
                    (
                        "验证器",
                        "authenticator" if s.get("otpBound") else "enroll",
                    ),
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
        elif v == "authenticator":
            self._menu(
                "验证器",
                [("换绑", "enroll"), ("解绑", "unbind")]
                if s.get("otpBound")
                else [("绑定", "enroll")],
            )
        elif v == "maintenance":
            self._header("应用维护")
            self._text(38, "卸载保留统计历史", MUTED)
            if "accounts" in s:
                self._draw_row(
                    64, [("版本信息", "versions"), ("未确认", "unread")]
                )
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
                    ("供应商", "providers"),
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
                    ("模型管理", "modelList"),
                    ("切换到此", "switchTo"),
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
                    ("供应商", "providers"),
                    ("预算提醒", "budgetAlerts"),
                ]
                + [(k, "usage:" + k) for k in s["accounts"]],
            )
        elif v == "batch":
            self._batch()
        elif v in ("audit", "unsettled"):
            self._records(v == "audit")
        elif v == "picker":
            self._picker()
        elif v == "subscriptions":
            self._subscriptions()
        elif v == "subscription":
            self._subscription()
        elif v == "verification":
            self._lines_screen(
                "仅本次登录",
                ["请在官方页面确认", self.verify_url]
                if self.verify_url
                else ["验证链接已失效"],
            )
        elif v == "groups":
            self._menu(
                "模型路由",
                [
                    ("新路由", "newGroup"),
                    ("切换记录", "switches"),
                    ("待核账", "unsettled"),
                    ("批量切换", "switchStart"),
                ]
                + [(k, "group:" + k) for k in s["groups"]],
            )
        elif v == "group":
            self._menu(
                self.selected,
                [
                    ("详情", "routeInfo"),
                    ("编辑", "editGroup"),
                    ("删除", "deleteGroup"),
                    ("切换账号", "switchRoute"),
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
                self.selected,
                [
                    ("详情", "grantInfo"),
                    ("轮换", "rotateGrant"),
                    ("撤销", "revoke"),
                ],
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
        elif v == "desktop":
            self._lines_screen("电脑会话", self.details)
        elif v == "details":
            card = self._current_card()
            if card and self.detail_title in ("账号详情", "路由详情"):
                data = s[card[0] + "s"].get(card[1], {})
                field = "ref" if card[0] == "account" else "id"
                if not data or data.get(field) != self.nav.current.state.get(
                    "ref"
                ):
                    self.details = ["对象已变更 请返回"]
                elif card[0] == "account" and "usage" in data:
                    self.details = self._account_lines(data)
                elif card[0] == "group" and "members" in data:
                    self.details = self._route_lines(data)
                else:
                    self.details = ["正在回读详情"]
            self._lines_screen(self.detail_title, self.details or ["暂无记录"])
        elif v == "form":
            choices = []
            for i, (key, title, kind) in enumerate(self.fields):
                val = self.draft.get(key, "")
                desc = _describe(bool(val)) if kind == "bool" else ""
                if kind in ("masked", "otp") and val:
                    desc = "*"
                if kind == "target":
                    title = val
                if kind == "role":
                    title = "授权" + ROLE_NAMES[val]
                if kind == "list":
                    desc = str(len(val))
                choices.append((title + desc, "field:" + str(i)))
            query = self.draft.get("op") == "history"
            self._menu(
                "历史筛选 UTC" if query else "编辑表单",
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
                if self.status.get("otpBound"):
                    self._text(104, "请等下一周期验证新码", MUTED)
                self._draw_row(touch_ui.ACTION_Y, [("输入动态码验证", "bind")])
            self._draw_row(touch_ui.NAV_Y, [("关闭", "hide")], style="nav")

    def draw(self, dt_sec: float) -> bool | None:
        """Repaints snapshots without blocking on network or disk."""
        if self.guard.beat():
            self.dirty = True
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
        if self.verify_url and time.monotonic() > self.verify_until:
            self.verify_url = ""
            self.dirty = True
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
        if self.status.get("storageUncertain"):
            warning = "存储未确认 请复检"
        elif self.status.get("clockValid") is False:
            warning = "时钟待同步"
        elif usage.get("unknown"):
            warning = "用量未知"
        elif usage.get("warning") or usage.get("productFull"):
            warning = "存储预警"
        note = self.message or ("处理中" if self.busy else warning)
        if note:
            self.fb.fill_rect(
                self.vp.safe_left, self.vp.y(0), self.vp.usable_w, 20, DARK
            )
            self._text(10, note, GOLD)
        self.dirty = False
        return None

    def tap(self, x: int, y: int) -> None:
        """Match painted targets while preserving both edge gestures."""
        if self.busy:
            return
        act = self.hitmap.hit(x, y, self.vp)
        if act is not None:
            self._act(act)
            self.dirty = True

    def _edit_account(self, op) -> None:
        s = self.status
        a = s["accounts"].get(self.selected, {}) if op == "edit" else {}
        self._edit(
            "account",
            [
                ("newName" if a else "name", "别名", "text"),
                ("target", "接口", "target"),
                ("model", "模型", "text"),
                ("scope", "额度组", "text"),
                ("call", "调用密钥", "masked"),
                ("billing", "查账密钥", "masked"),
                ("project", "项目标识", "masked"),
                ("enabled", "启用", "bool"),
                ("monitor", "监控", "bool"),
                ("multiPeriod", "周月查", "bool"),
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
        if a:
            self.draft["newName"] = a.get("alias", self.selected)
            self.original["newName"] = self.draft["newName"]
        if a.get("identityRef"):
            self.draft["identityRef"] = a["identityRef"]
        self._account_fields()

    def _edit_group(self, op) -> None:
        s = self.status
        g = s["groups"].get(self.selected, {}) if op == "editGroup" else {}
        self._edit(
            "group",
            [
                ("name", "模型别名", "text"),
                ("members", "顺序", "list"),
                ("selected", "锁定账号", "choice"),
                ("auto", "自动", "bool"),
                ("inputPriceMicros", "输入微元", "int"),
                ("outputPriceMicros", "输出微元", "int"),
                ("monthCents", "月限美分", "int"),
                ("mappingApproved", "跨映射", "bool"),
                ("modelChoices", "成员模型", "bindings"),
            ],
            name=self.selected if g else "",
            groupRef=g.get("id"),
            bindings=dict(g.get("bindings", {})),
            members=list(g.get("members", [])),
            selected=g.get("selected", ""),
            auto=g.get("auto", False),
            inputPriceMicros=g.get("inputPriceMicros", 0),
            outputPriceMicros=g.get("outputPriceMicros", 0),
            monthCents=g.get("monthCents", 0),
        )

    def _price_action(self, op, key) -> None:
        s = self.status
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

    def _edit_field(self, key) -> None:
        s = self.status
        self.field = self.fields[int(key)]
        name, title, kind = self.field
        val = self.draft.get(name, "")
        if kind == "bindings":
            self._push("bindMembers")
        elif kind == "help":
            self.detail_title = "BigQuery 查账"
            self.details = [
                "只查询已有的账单导出",
                "请使用独立短时只读令牌",
                "无需输入 Bearer 前缀",
                "模型调用密钥不能查账",
                "不接收文件或查询脚本",
                "设置导出及扫描上限",
                "每个周期均可能产生查询费用",
                "不改配时保留已有授权",
                "清查账会移除导出设置",
            ]
            self._push("details")
        elif kind == "bool":
            self.draft[name] = not val
            if name == "configureExport":
                self._account_fields()
            self._clear_hits()
        elif kind in ("choice", "list"):
            if name == "members":
                self.filter_choices[name] = list(val) + [
                    n
                    for n, item in s["accounts"].items()
                    if item.get("callable") and n not in val
                ]
            elif name == "selected":
                self.filter_choices[name] = list(self.draft["members"])
            elif name == "groups":
                self.filter_choices[name] = list(s["groups"])
            elif name == "identityRef":
                provider = PROVIDERS.get(self.draft["target"])
                self.filter_choices[name] = [""] + [
                    item["ref"]
                    for item in s.get("identities", {}).values()
                    if item.get("provider") == provider
                    and item.get("status") in ("valid", "expiring")
                ]
            options = self.filter_choices[name]
            self._push(
                "picker", page=options.index(val) if val in options else 0
            )
        elif kind in ("role", "target"):
            options = (
                list(rules.PROVIDERS)
                if kind == "target"
                else ["invoke", "stats", "admin"]
            )
            val = options[(options.index(val) + 1) % len(options)]
            self.draft[name] = val
            if name == "target":
                self._forget_secrets()
                self.draft.pop("identityRef", None)
                self.draft.pop("configureExport", None)
                if self.draft["op"] == "account":
                    self._account_fields()
            elif val != "stats":
                self.draft.update(accountTotals=False, officialReadings=False)
                if val == "admin":
                    self.draft["groups"] = []
            self._notify(val)
        else:
            self.kb = touch_ui.CharKeyboard(
                title,
                str(val),
                numeric=kind in ("int", "otp"),
                masked=kind in ("masked", "otp"),
                max_len=6 if kind == "otp" else 4096,
            )
            self._push("keyboard")

    def _query_history(self) -> None:
        s = self.status
        self.history_filters = {
            k: self.draft.get(k, "") for k, _, _ in self.fields
        }
        filters = {k: v for k, v in self.history_filters.items() if v}
        try:
            for k in ("start", "end"):
                if k in filters:
                    if len(str(filters[k])) != 8:
                        raise ValueError
                    date = dt.datetime.strptime(
                        str(filters[k]), "%Y%m%d"
                    ).replace(tzinfo=dt.UTC)
                    filters[k] = int(date.timestamp()) + (
                        86400 if k == "end" else 0
                    )
            if "account" in filters:
                filters["account"] = s["accounts"][filters["account"]]["ref"]
            if "groupRef" in filters:
                filters["groupRef"] = s["groups"][filters["groupRef"]]["id"]
        except (ValueError, KeyError, OverflowError):
            self._notify("核对日期或选项")
            return
        self._queue("history", filters=filters | {"pageSize": 12})

    def _review_draft(self) -> None:
        if self._check_conflict(saving=True):
            return
        cmd = self._prepare_command()
        if not cmd:
            return
        lines = []
        if cmd["op"] == "reconcile":
            lines += self.nav.current.state["context"]
        for name, title, kind in self.fields:
            val = self.draft.get(name, "")
            if kind in ("masked", "otp"):
                val = "已输入" if val else "未输入"
            elif name == "identityRef" and val:
                val = self._identity_alias(val)
            elif kind in ("list", "help", "bindings"):
                continue
            elif kind == "bool":
                val = bool(val)
            lines.append(f"{title} {_describe(val)}")
        if cmd["op"] == "grant":
            lines += cmd["groups"]
        if "exportBilling" in cmd:
            lines += [
                "只读 BigQuery 既有导出",
                "每次查询均可能计费",
                "扫描上限按字节计算",
                "周月查询会额外读取",
                "与模型调用预算分开",
            ]
        if self.draft["op"] == "group":
            # The preview resolves every selected binding on the device.
            lines.extend(
                [
                    "单价为每百万",
                    "Token 微美元",
                    "零上限禁止调用",
                    "核对目标及费用",
                    "只影响后续请求",
                    "在途请求不会重放",
                ]
            )
        self._confirm(cmd, "确认变更", lines)

    def _commit_review(self) -> None:
        s = self.status
        cmd = self.confirm
        if not cmd:
            self._pop()
            return
        if not self.nav.current.state.get("reviewed"):
            return
        if not self.review_gate.ready(self.pages):
            return
        if cmd["op"] in ("stop", "unbind", "enroll") and s.get("otpBound"):
            title = "验证后退出" if cmd["op"] == "stop" else "输入原动态码"
            self.field = ("otp", title, "otp")
            self.kb = touch_ui.CharKeyboard(
                title, numeric=True, masked=True, max_len=6
            )
            self._push("keyboard")
            return
        if cmd["op"] == "remove" and cmd["purge"] and not cmd.get("again"):
            self.confirm = dict(cmd, again=True)
            self.caption = "再次确认删配置"
            self.labels = ["即将清除本应用配置", "仅保留统计历史"]
            self.page = self.nav.current.page = 0
            self.review_gate.reset()
            self._clear_hits()
        else:
            self._queue(**cmd, confirmed=True)

    def _edit_query(self, op) -> None:
        s = self.status
        self.filter_choices = {
            "account": ["", *s["accounts"]],
            "vendor": ["", *rules.PROVIDERS],
            "groupRef": ["", *s["groups"]],
            "bucket": ["hour", "day", "week", "month"],
            "breakdown": ["", "account", "model"],
            "model": [
                "",
                *sorted({a["model"] for a in s["accounts"].values()}),
            ],
            "project": [
                "",
                *sorted({a["scope"] for a in s["accounts"].values()}),
            ],
        }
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
                ("breakdown", "展开明细", "choice"),
                ("reason", "失败原因", "text"),
                ("priceVersion", "价目版本", "text"),
            ],
            **values,
        )

    def _act(self, act: str) -> None:
        if act.startswith(("desktop:", "chooseDesktop:")):
            key, ref = act.split(":", 1)
            peer = next(
                (item for item in self.status.get("desktop", [])
                 if item["ref"] == ref), None
            )
            if not peer:
                self._notify("电脑连接已失效")
                return
            if key == "chooseDesktop":
                self._queue("chooseDesktop", ref=ref)
                self._pop()
                return
            self.details = [
                peer["alias"],
                "回复中" if peer["busy"] else "已连接",
                "当前选择" if peer["selected"] else "可切换",
            ]
            self.details.extend(
                f"{w['minutes']}m 已用 {w['used']}%"
                for w in peer["windows"]
            )
            if not peer["windows"]:
                self.details.append("额度未取得")
            self._push("desktop")
            self.nav.current.state["ref"] = ref
            return
        if act.startswith("port:"):
            if act == "port:open":
                self.port_editor = port_editor.Editor(self.status)
                self._push("webport")
            elif act == "port:返":
                self._pop()
            else:
                cmd = (
                    self.port_editor.act(act[5:]) if self.port_editor else None
                )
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
                if kind == "int" and not (
                    name in ("start", "end") and not value
                ):
                    if not value.isdecimal() or len(value) > 16:
                        self._notify("请输入数字")
                        return
                    value = int(value)
                elif kind == "otp":
                    if not value.isdecimal() or len(value) != 6:
                        self._notify("请输入6位数字")
                        return
                    if (self.confirm or {}).get("op") in (
                        "stop",
                        "unbind",
                        "enroll",
                    ):
                        self.kb = None
                        self._pop()
                        self._queue(**self.confirm, otp=value, confirmed=True)
                        return
                self.draft[name] = value
                self.kb = None
                self._pop()
                self._check_conflict()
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
            elif self.view == "conflict":
                self._pop()
                self.nav.current.state["seenConflict"] = s["revision"]
                return
            elif self.view == "confirm":
                self.confirm = None
                self._forget_secrets()
            elif self.view == "verification":
                self.verify_url = ""
            self._pop()
            return
        if act in ("nav:prev", "nav:next"):
            self._clear_hits()
            delta = 1 if act == "nav:next" else -1
            next_page = (self.page + delta) % self.pages
            if self.view in ("audit", "unsettled"):
                offset = (next_page * 3 // 30) * 30
                if self.record_offset != offset:
                    self._queue(self.view, offset=offset, _page=next_page)
                    return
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
                    [
                        "停止接收新调用",
                        "结束在途连接与网关",
                        "保留审计与历史记录",
                    ],
                )
                if s.get("otpBound"):
                    lines.append("输入动态码完成退出")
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
        if op in (
            "edit",
            "info",
            "verifyBilling",
            "editGroup",
            "routeInfo",
            "reconcile",
            "deleteAccount",
            "deleteGroup",
            "refreshOne",
            "switchRoute",
            "modelList",
        ):
            kind = (
                "group"
                if op
                in (
                    "editGroup",
                    "routeInfo",
                    "reconcile",
                    "deleteGroup",
                    "switchRoute",
                )
                else "account"
            )
            data = s[kind + "s"].get(self.selected)
            ref_field = "ref" if kind == "account" else "id"
            if not data or (
                self.view == kind
                and self.nav.current.state.get("ref") != data.get(ref_field)
            ):
                self._notify("对象已变 请返回")
                return
            detail = "usage" if kind == "account" else "members"
            if detail not in data:
                self._queue(
                    "detail",
                    kind=kind,
                    name=self.selected,
                    revision=s["revision"],
                    _resume=act,
                )
                return
        if op == "receiptInfo":
            self.show_lines(
                "操作结果", _details(self.nav.current.state["item"])
            )
        elif self.account_action(op, key):
            return
        elif op == "pick":
            self._pick(key)
        elif op == "rebase":
            if self._comparison()[1] and self.review_gate.ready(self.pages):
                self.draft["revision"] = s["revision"]
                self.initial_refs = self._refs()
                self._pop()
                self._notify("请重新核对并保存")
        elif op in ("audit", "unsettled"):
            self._queue(op, offset=0)
        elif op == "record":
            row = self.records[int(key)]
            if self.view == "audit":
                self.detail_title = "审计详情"
                self.details = _details(row)
                self._push("details")
            else:
                self._reconcile(row)
        elif op == "retry":
            self.failed = False
            self.elapsed = 0
        elif op in ("new", "edit"):
            self._edit_account(op)
        elif op in ("newGroup", "editGroup"):
            self._edit_group(op)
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
                    ("groups", "分组", "list"),
                    ("days", "有效天数", "int"),
                    ("accountTotals", "跨组", "bool"),
                    ("officialReadings", "读官方", "bool"),
                ],
                role="invoke",
                days=30,
                groups=[],
            )
        elif op in rules.PRICE_ACTIONS:
            self._price_action(op, key)
        elif op == "interval":
            self._edit(
                "runtime",
                [("priceUpdateHours", "周期小时", "int")],
                priceUpdateHours=s["priceUpdateHours"],
            )
        elif op == "field":
            self._edit_field(key)
        elif op == "save" and self.draft.get("op") == "history":
            self._query_history()
        elif op == "save":
            self._review_draft()
        elif op == "confirm":
            self._commit_review()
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
                data = s[op + "s"][key]
                self.nav.current.state.update(
                    card=(op, key),
                    ref=data["ref" if op == "account" else "id"],
                )
        elif op in (
            "info",
            "routeInfo",
            "grantInfo",
            "switches",
            "versions",
        ):
            self.details = []
            titles = {
                "info": "账号详情",
                "routeInfo": "路由详情",
                "grantInfo": "授权详情",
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
                        "GenAI Prices Go v0.4.1",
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
            if op in ("info", "routeInfo"):
                self._push("details")
                account_card = op == "info"
                self.nav.current.state.update(
                    card=(
                        "account" if account_card else "group",
                        self.selected,
                    ),
                    ref=data["ref" if account_card else "id"],
                )
                return
            if op == "grantInfo":
                self.details = [
                    data["name"],
                    ROLE_NAMES[data["role"]],
                    "到期 " + _stamp(data.get("expires")),
                    "跨组累计 " + _describe(data.get("accountTotals", False)),
                    "官方读数 "
                    + _describe(data.get("officialReadings", False)),
                    "授权范围",
                    *data.get("groups", []),
                ]
            elif op == "switches":
                aliases = {a["ref"]: n for n, a in s["accounts"].items()}
                for entry in s.get("audit", []):
                    if entry["op"] == "switchAccount":
                        self.details += [
                            "配置切换 " + _result_name(entry["result"]),
                            aliases.get(entry.get("fromRef"), "已解绑")
                            + " → "
                            + aliases.get(entry.get("toRef"), "已解绑"),
                        ]
                for active in s.get("active", []):
                    if active.get("retired"):
                        self.details.append(
                            "在途 已删除路由组 " + active["group"]
                        )
                for item in s["switches"]:
                    self.details += [
                        item.get("group", "路由"),
                        _stamp(item.get("stamp")),
                        "原 " + aliases.get(item.get("previous"), "未知"),
                        "实际 " + aliases.get(item.get("actual"), "未知"),
                        "原因 " + item.get("reason", "未知"),
                    ]
            self._push("details")
        elif op == "cancel":
            self._queue(
                "setup",
                action="cancel",
                approval=s.get("job", {}).get("approval", "-"),
            )
        elif op in ("review", "refresh", "apply"):
            cmd = {
                "op": "setup",
                "action": op,
                "approval": s.get("job", {}).get("approval", "-"),
            }
            self._confirm(
                cmd, "确认依赖操作", [SETUP_LABELS[op], "请核对后继续"]
            )
        elif op == "startupDetail":
            state = s.get("startup", {})
            system = s.get("setup", {}).get("system", {})
            self.detail_title = "检查结果"
            self.details = [startup.caption(state)]
            self.details += [
                startup.detail(state, index)
                for index in range(len(state.get("items", {})))
            ]
            for field, title in (
                ("ip", "iproute2"),
                ("ca", "系统信任根"),
                ("sqlite", "SQLite 文件事务"),
            ):
                value = system.get(field)
                label = {
                    "verified": "已检",
                    "missing": "缺失",
                    "broken": "异常",
                }.get(value, "待检查")
                self.details.append(title + " " + label)
            self.details.append("预演仅含 Python 绑定")
            self._push("details")
        elif op in ("systemReview", "startupRecheck"):
            self.check_index = -1
            self._queue(op)
        elif op in ("refreshAll", "refreshOne"):
            self._queue(
                "refresh", name=self.selected if op == "refreshOne" else ""
            )
        elif op == "subscriptions":
            self._push("subscriptions")
        elif op in ("provider", "identity"):
            name = key if op == "identity" else ""
            record = s.get("identities", {}).get(name, {})
            provider = record.get("provider", "") if name else key
            self._push("subscription")
            self.nav.current.state.update(
                provider=provider, identity=name, ref=record.get("ref")
            )
        elif op in (
            "capabilities",
            "linkStart",
            "linkCancel",
            "linkRenew",
            "linkRevoke",
            "linkForget",
        ):
            self._authorization(op)
        elif op == "verifyBilling":
            a = s["accounts"][self.selected]
            self._confirm(
                {
                    "op": op,
                    "name": self.selected,
                    "ref": a["ref"],
                    "billingRevision": a["health"]["billingRevision"],
                    "verified": True,
                },
                "确认恢复计费",
                [self.selected, "已核实官方计费", "解除整组计费暂停"],
            )
        elif op == "reconcile":
            group = s["groups"][self.selected]
            self._reconcile(
                dict(
                    group["spending"], name=self.selected, groupRef=group["id"]
                )
            )
        elif op in ("historyMore", "historyPrevious"):
            current = self.nav.current.state
            queries = current["previous"].copy()
            if op == "historyMore":
                queries.append(current["history"])
                filters = current["history"] | {"cursor": current["more"]}
            else:
                filters = queries.pop()
            self._queue("history", filters=filters, _previous=queries)
        elif op in ("history", "filter"):
            self._edit_query(op)
        elif op in (
            "externalEnabled",
            "historyEnabled",
            "priceAutoUpdate",
        ):
            label = FIELD_LABELS[op]
            cur = bool(s.get(op, False))
            before, after = ("开启", "关闭") if cur else ("关闭", "开启")
            self._confirm(
                {"op": "runtime", op: not cur},
                "变更功能设置",
                [
                    f"{label} {before} -> {after}",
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
            if op in ("revoke", "rotateGrant"):
                cmd["ref"] = self.grant["ref"]
            if op.startswith("delete"):
                cmd["name"] = self.selected
            title, base_lines = OP_LABELS[op]
            if op == "enroll" and s.get("otpBound"):
                title = "换绑验证器"
                base_lines = ["先核验原动态码", "新码验证成功后换绑"]
            lines = (
                [self.selected, *base_lines]
                if "name" in cmd or op in ("revoke", "rotateGrant")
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
            "authenticator",
            "uninstall",
        ):
            if act == "batch":
                self.batch = {}
            self._push(act)
