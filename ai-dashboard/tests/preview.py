"""Isolated SDK and Chromium previews, synthetic accounts only."""

from __future__ import annotations

import argparse
import io
import os
import secrets
import tempfile
from pathlib import Path
from unittest import mock
from urllib.parse import urlsplit

import appbase
from dashboard import monitoring, screen, server, store
from PIL import Image
from playwright.sync_api import sync_playwright

from _tools import gallery

ASSETS = Path(__file__).resolve().parents[1] / "assets/web"


def fixture(root):
    """Uses only generated values, including for the temporary secret store."""
    for k in ("data", "history"):
        (root / k).mkdir(mode=0o700)
    board = store.Board(
        root / "data", root / "history", secrets.token_bytes(32)
    )

    def save(op, **fields):
        board.command(
            dict(
                op=op,
                confirmed=True,
                revision=board.config["revision"],
                **fields,
            )
        )

    for i, (alias, vendor) in enumerate(
        [("项目甲", "responses"), ("项目乙", "messages"), ("项目丙", "gemini")]
    ):
        save(
            "account",
            name=alias,
            scope="合成项目",
            model="example-" + str(i + 1),
            target=vendor,
            budget=10,
            call=secrets.token_hex(16),
        )
    save(
        "account",
        name="备用甲",
        target="responses",
        scope="独立项目",
        model="example-1",
        budget=10,
        call=secrets.token_hex(16),
    )
    save(
        "addModel",
        ref=board.config["accounts"]["备用甲"]["id"],
        target="chat",
        model="example-4",
    )
    save(
        "group",
        name="daily",
        members=["项目甲", "项目乙"],
        auto=True,
        mappingApproved=True,
        monthCents=5000,
        inputPriceMicros=5000000,
        outputPriceMicros=15000000,
    )
    save("runtime", historyEnabled=True)
    ctl = server.Control(board)
    try:
        snap = board.snapshot()
        snap.update(
            webAccess=ctl.access.state(),
            urls=[],
            refreshing=[],
            otpBound=True,
            storage=board.budget.snapshot(),
            priceUpdate=ctl.updates.state(),
        )
        for index, entry in enumerate(snap["accounts"].values()):
            entry["usage"] = {
                "requests": (index + 1) * 40,
                "input": (index + 1) * 3240,
                "output": (index + 1) * 680,
                "successes": (index + 1) * 40 - 1,
                "estimatedUsd": [1.6, 0.5, 2.4, 8.4][index],
                "priced": (index + 1) * 40 - 1,
            }
            entry["budgetSummary"] = monitoring.budget(entry, entry["usage"])
            entry["reading"] = {"model": {"available": True}}
            entry["rates"] = [200000, 2000000, 8000000]
            if entry["target"] == "messages":
                entry["reading"].update(
                    usageWeek={"tokens": 12340},
                    costWeek={"usd": 2.1},
                    usageMonth={"tokens": 85160},
                    costMonth={"usd": 11.4},
                )
        snap["priceUpdate"].update(
            previous="b" * 64,
            pending=dict(uploadId="example", sha256="a" * 64, models=3),
        )
        snap["storage"].update(
            freeBytes=4096 << 20,
            programBytes=12 << 20,
            productBytes=3 << 20,
            logBytes=1 << 20,
            logFiles=1,
        )
        snap["audit"] = [
            dict(op="refresh", by="panel", result="ok", objectRef="示例组")
        ]
        snap["grants"] = [
            dict(
                name="示例统计",
                role="stats",
                groups=["daily"],
                ref="sample",
                accountTotals=False,
                officialReadings=False,
            )
        ]
        snap["urls"] = ["https://example.invalid:19373/"]
        snap["shortcut"] = "/ai/"
        snap["port"] = 443
        snap["accounts"]["项目甲"]["health"] = {"until": 2**40}
        snap["providerSummary"] = monitoring.suppliers(board, snap["accounts"])
        snap["groups"]["daily"]["id"] = "route"
        snap["groups"]["daily"]["bindings"] = {}
        for i, entry in enumerate(snap["accounts"].values()):
            entry["ref"] = "example" + str(i)
            entry["defaultModelRef"] = "examplemodel0"
            for j, m in enumerate(entry["models"]):
                m["ref"] = "examplemodel" + str(j)
            if entry["alias"] in ("项目甲", "项目乙"):
                snap["groups"]["daily"]["bindings"][entry["ref"]] = (
                    "examplemodel0"
                )
        snap["groups"]["daily"]["members"] = ["项目甲", "项目乙"]

        snap["refreshBatch"] = dict(
            total=4,
            ok=4,
            running=0,
            waiting=0,
            changed=0,
            skipped=0,
            interrupted=0,
            failed=0,
            unfinished=0,
            items={k: "ok" for k in snap["accounts"]},
        )
        snap["webAccess"].update(activePort=19373, ready=True, shortcut=True)
        snap["groups"]["daily"]["recent"] = dict(
            account=snap["accounts"]["项目乙"]["ref"],
            model="example-2",
            outcome="ok",
        )
        snap["groups"]["daily"]["spending"].update(
            period="合成月份", usedMicros=10000000, remainingMicros=40000000
        )
        snap["switches"] = [
            dict(
                group="daily",
                groupRef=snap["groups"]["daily"]["id"],
                actual=snap["accounts"]["项目乙"]["ref"],
                reason="limit",
            )
        ]
        snap["unreadCount"] = 1
        snap["unreadOperation"] = dict(
            op="switchAccount",
            by="panel",
            operationId="sample",
            objectRef="示例账号",
            result="ok",
            revision=1,
            finalRevision=2,
        )
        return snap
    finally:
        ctl.worker.shutdown()


PANELS = {
    "home": "总览",
    "accounts": "账号列表",
    "usage": "用量与监控",
    "groups": "模型路由",
    "history": "历史筛选",
    "subscriptions": "订阅条件",
    "routeInfo": "实际目标和预算",
    "batch": "刷新进度",
    "grants": "内网授权",
    "web": "网页访问",
    "settings": "AI · 设置",
    "runtime": "运行设置",
    "storage": "存储日志",
    "features": "功能设置",
    "settings-2": "应用维护",
    "updates": "价格数据库",
    "setup": "启动检查与依赖",
    "uninstall": "卸载确认",
}


def _select_account(alias: str) -> str:
    """Build a panel action from a synthetic account alias."""
    return ":".join(("account", alias))


# Each path ends before I/O. The preview renders even the confirmation
# screens with the SDK, but never submits a change, issues a key or removes.
FLOWS = {
    "providers": ("供应商列表", "providers"),
    "supplier": ("同供应商账号", "providers supplier:OpenAI"),
    "supplierTotals": (
        "供应商用量汇总",
        "providers supplier:OpenAI supplierTotals",
    ),
    "budgetAlerts": ("累计预算提醒", "usage budgetAlerts"),
    "modelList": ("账号模型绑定", _select_account("备用甲") + " modelList"),
    "modelView": (
        "绑定模型管理",
        _select_account("备用甲") + " modelList model:examplemodel0",
    ),
    "newBinding": (
        "添加复用模型",
        _select_account("备用甲") + " modelList newBinding",
    ),
    "bindMembers": ("路由成员模型", "group:daily editGroup field:8"),
    "switchStart": ("切换目标账号", "switchStart"),
    "switchSelect": ("同供应商切换来源", "switchStart switchTo:备用甲"),
    "switchMode": (
        "选择切换方式",
        "switchStart switchTo:备用甲 switchPeer:项目甲",
    ),
    "switchRows": (
        "批量选择路由",
        "switchStart switchTo:备用甲 switchPeer:项目甲 mode:prefer",
    ),
    "unread": ("未确认结果", "unread"),
    "receiptInfo": ("找回操作终态", "unread receiptInfo"),
    "new": ("添加开发者账号", "new"),
    "keyboard": ("别名输入键盘", "new field:0"),
    "masked": ("凭据输入键盘", "new field:4"),
    "history": ("历史筛选", "history"),
    "breakdown": ("按账号或模型展开", "history field:8"),
    "billingHelp": (
        "BigQuery 只读授权范围",
        _select_account("项目丙") + " edit field:6",
    ),
    "startupDetail": ("系统能力检查结果", "startupDetail"),
    "subscriptions": ("订阅条件", "subscriptions"),
    "subscription": ("订阅权限", "subscriptions provider:OpenAI"),
    "capabilities": (
        "订阅阻塞原因与官方入口",
        "subscriptions provider:OpenAI capabilities",
    ),
    "members": ("选择与排序账号", "group:daily editGroup field:1"),
    "lockAccount": ("手动锁定账号", "group:daily editGroup field:2"),
    "grantGroups": ("选择路由组", "grant field:2"),
    "exportBilling": (
        "账单导出设置",
        _select_account("项目丙") + " edit field:15",
    ),
    "group": ("路由管理", "group:daily"),
    "routeInfo": ("实际目标和预算", "group:daily routeInfo"),
    "newGroup": ("新建路由与价格限制", "newGroup"),
    "editGroup": ("编辑优先级与预算", "group:daily editGroup"),
    "deleteGroup": ("删除路由确认", "group:daily deleteGroup"),
    "switches": ("切换记录", "switches"),
    "grant": ("签发访问凭据", "grant"),
    "grantCard": ("统计授权操作", "grant:0"),
    "grantInfo": ("只读统计范围", "grant:0 grantInfo"),
    "rotateGrant": ("轮换访问凭据", "grant:0 rotateGrant"),
    "revoke": ("撤销访问授权", "grant:0 revoke"),
    "authenticator": ("验证器设置", "authenticator"),
    "enroll": ("换绑验证器前确认", "authenticator enroll"),
    "unbind": ("解绑验证器前确认", "authenticator unbind"),
    "webport": ("网页端口数字键盘", "port:open"),
    "portSave": ("端口修改复核", "port:open port:存"),
    "versions": ("价目与程序版本", "versions"),
    "priceAutoUpdate": ("定期更新确认", "priceAutoUpdate"),
    "interval": ("价格更新周期", "interval"),
    "updatePrices": ("在线价格更新确认", "updatePrices"),
    "importPrices": ("手动导入价目确认", "importPrices"),
    "rollbackPrices": ("回退价目确认", "rollbackPrices"),
    "audit": ("操作审计", "audit"),
    "auditInfo": ("审计详情", "audit record:0"),
    "unsettled": ("跨月待核账", "unsettled"),
    "reconcile": ("已删除组的支出核对", "unsettled record:0"),
    "clearHistory": ("清除历史确认", "clearHistory"),
    "clearLogs": ("清除日志确认", "clearLogs"),
    "autoStartEnabled": ("开机自启确认", "ask:autoStartEnabled"),
    "backgroundEnabled": ("后台常驻确认", "ask:backgroundEnabled"),
    "externalEnabled": ("内网访问确认", "externalEnabled"),
    "historyEnabled": ("历史留存确认", "historyEnabled"),
    "stop": ("完全退出确认", "set:quit"),
    "stopOtp": ("完全退出动态码", "set:quit confirm"),
    "keep": ("保留配置卸载", "keep"),
    "purge": ("删除配置卸载", "purge"),
    "again": ("永久删除配置复核", "purge confirm"),
    "review": ("补装预演确认", "review"),
    "apply": ("补装操作确认", "apply"),
    "refresh": ("刷新软件源确认", "refresh"),
}
ACCOUNTS = {
    "项目甲": "first",
    "项目乙": "",
    "项目丙": "third",
    "备用甲": "backup",
}
for alias, stem in ACCOUNTS.items():
    for key, title in (
        ("account", "账号操作"),
        ("info", "用量、价格与窗口"),
        ("edit", "编辑开发者账号"),
        ("deleteAccount", "本地解绑确认"),
    ):
        actions = [_select_account(alias)]
        if key != "account":
            actions.append(key)
        FLOWS[key + ("-" + stem if stem else "")] = (
            alias + " · " + title,
            " ".join(actions),
        )
PANELS.update({key: value[0] for key, value in FLOWS.items()})
PANELS.update(
    removed="卸载中，成功后自动退出",
    stopped="完全退出中",
    setupPlan="依赖补装方案",
    setupBlocked="补装受阻",
    disconnected="服务未连接",
    historyResult="历史查询结果",
    conflict="配置变更对照",
)


def _prepare(ui, name):

    ui.status["job"] = {}
    ui.status["setup"] = {
        "problem": "",
        "missing": [],
        "system": {"ip": "verified", "ca": "verified", "sqlite": "verified"},
    }
    ui.status["startup"] = {
        "phase": "done",
        "items": {"web": "cached", "relay": "verified"},
    }
    if name in FLOWS:
        for action in FLOWS[name][1].split():
            ui._act(action)
            # Exercise the same local preview projection as the service.
            # Only the read-only calls below may complete in this fixture.
            if not ui.queued:
                continue
            cmd, ui.queued = ui.queued, None
            if cmd["op"] == "preview":
                cfg = ui.status | {
                    "grants": {g["ref"]: g for g in ui.status["grants"]}
                }
                reply = dict(
                    revision=cfg["revision"],
                    impact=monitoring.impact(cfg, cmd["command"]),
                )
            elif cmd["op"] == "accountModels":
                account = ui.status["accounts"]["备用甲"]
                reply = dict(
                    models=account["models"],
                    defaultModelRef=account["defaultModelRef"],
                    revision=ui.status["revision"],
                )
            elif cmd["op"] == "switchPreview":
                reply = switch_example(ui.status)
            elif cmd["op"] == "audit":
                rows = ui.status["audit"]
                reply = dict(items=rows, total=len(rows))
            elif cmd["op"] == "unsettled":
                row = dict(
                    name="",
                    groupRef="示例组",
                    period="合成月份",
                    usedMicros=100000,
                    unknownMicros=20000,
                )
                reply = dict(items=[row], total=1)
            else:
                raise AssertionError("预览不执行写入或调用")
            ui._result(cmd, reply)
    elif name in ("removed", "stopped"):
        ui.goto("uninstall" if name == "removed" else "settings")
        ui.busy = True
        ui.sent = {"op": "remove" if name == "removed" else "stop"}
    elif name == "disconnected":
        ui.status = {}
        ui.failed = True
    elif name == "conflict":
        ui._act("account:项目甲")
        ui._act("edit")
        ui.draft["period"] = 180
        accounts = dict(ui.status["accounts"])
        accounts["项目甲"] = accounts["项目甲"] | {"period": 120}
        ui._result(
            {"op": "state"},
            ui.status
            | {
                "revision": ui.status["revision"] + 1,
                "accounts": accounts,
            },
        )
    elif name == "historyResult":
        ui._result(
            {"op": "history"},
            {
                "summary": {
                    "requests": 6,
                    "successes": 6,
                    "input": 360,
                    "output": 120,
                    "missing": 0,
                }
            },
        )
    elif name == "settings-2":
        ui.goto("maintenance")
    elif name == "setupPlan":
        ui.goto("setup")
        ui.status["job"] = dict(
            stage="review",
            plan=dict(
                download=512 << 10,
                expanded=2 << 20,
                packages=[
                    dict(
                        direct=True,
                        name="python3-tornado",
                        origin="示例源",
                        version="示例版本",
                        download=512 << 10,
                        expanded=2 << 20,
                    )
                ],
            ),
        )
    elif name == "setupBlocked":
        ui.goto("setup")
        ui.status["startup"] = {"phase": "failed", "items": {"web": "failed"}}
        ui.status["job"] = dict(
            stage="blocked", reason="索引需要更新", approval=True
        )
    else:
        ui.goto(name)


def _key(name, index):
    return "ai-" + name + ("-" + str(index + 1) if index else "")


def _destination(ui, name, action):
    if action in ("kb:prev", "kb:next") and ui.kb and ui.kb.total_pages > 1:
        delta = -1 if action == "kb:prev" else 1
        return _key(name, (ui.kb.page + delta) % ui.kb.total_pages)
    if action in ("nav:prev", "nav:next") and ui.pages > 1:
        return _key(
            name, (ui.page + (-1 if action == "nav:prev" else 1)) % ui.pages
        )
    if action == "nav:back":
        back_map = {
            "providers": "accounts",
            "unread": "settings-2",
            "receiptInfo": "unread",
            "modelList": "account-backup",
            "newBinding": "modelList",
            "switchStart": "home",
            "bindMembers": "editGroup",
            "runtime": "settings",
            "web": "settings",
            "storage": "settings",
            "setup": "settings",
            "features": "settings",
            "settings-2": "settings",
            "uninstall": "settings-2",
            "keep": "uninstall",
            "purge": "uninstall",
            "again": "uninstall",
            "stop": "settings",
            "portSave": "web",
            "updates": "features",
            "audit": "settings-2",
            "auditInfo": "audit",
            "members": "editGroup",
            "lockAccount": "editGroup",
            "grantGroups": "grant",
            "breakdown": "history",
            "billingHelp": "edit-third",
            "startupDetail": "setup",
            "conflict": "edit-first",
            "unsettled": "groups",
        }
        parent = (
            ui.nav.entries[-2].screen if len(ui.nav.entries) > 1 else "home"
        )
        action = back_map.get(name, parent)
    elif action == "switchTo:备用甲" or (
        name == "account-backup" and action == "switchTo"
    ):
        action = "switchSelect"
    elif action == "supplier:OpenAI":
        action = "supplier"
    elif action.startswith("model:"):
        action = "modelView"
    elif action == "switchPeer:项目甲":
        action = "switchMode"
    elif action in ("mode:lock", "mode:prefer"):
        action = "switchRows"
    elif name == "editGroup" and action == "field:8":
        action = "bindMembers"
    elif action.startswith("set:"):
        target = action[4:]
        action = {
            "startup": "setup",
            "maintenance": "settings-2",
            "quit": "stop",
        }.get(target, target)
    elif action.startswith("ask:"):
        action = action[4:]
    elif action.partition(":")[0] in ("account", "usage") and ":" in action:
        category, alias = action.split(":", 1)
        suffix = ACCOUNTS[alias]
        action = ("account" if category == "account" else "info") + (
            "-" + suffix if suffix else ""
        )
    elif name.startswith("account-") and action in (
        "info",
        "edit",
        "deleteAccount",
    ):
        action += name[len("account") :]
    elif action.startswith("group:"):
        action = "group"
    elif action == "provider:OpenAI":
        action = "subscription"
    elif name == "editGroup" and action in ("field:1", "field:2"):
        action = "members" if action == "field:1" else "lockAccount"
    elif name == "edit-third" and action == "field:15":
        action = "exportBilling"
    elif name == "edit-third" and action == "field:6":
        action = "billingHelp"
    elif name == "history" and action == "field:8":
        action = "breakdown"
    elif name == "grant" and action == "field:2":
        action = "grantGroups"
    elif action == "record:0":
        action = "auditInfo" if name == "audit" else "reconcile"
    elif action == "confirm":
        action = {
            "keep": "removed",
            "purge": "again",
            "again": "removed",
            "review": "setupPlan",
            "stop": "stopOtp",
            "portSave": "web",
        }.get(name)
    elif action == "save" and name == "history":
        action = "historyResult"
    elif action == "field:4" and name in ("new", "edit"):
        action = "masked"
    elif action == "field:0" and name in ("new", "edit"):
        action = "keyboard"
    else:
        action = {
            "port:open": "webport",
            "port:返": "web",
            "port:存": "portSave",
            "filter": "history",
            "refreshOne": "batch",
            "refreshAll": "batch",
            "grant:0": "grantCard",
            "kb:done": "stopped" if name == "stopOtp" else "new",
            "kb:cancel": "stop" if name == "stopOtp" else "new",
            "retry": "home",
            "startupRecheck": "setup",
            "cancel": "setup",
        }.get(action, action)
    return _key(action, 0) if action in PANELS else None


def touch(snapshot, name="home", cards=None):
    """Render every reachable page of one state using the real framebuffer."""
    with tempfile.NamedTemporaryFile() as f:
        f.truncate(284 * 240 * 2)
        with mock.patch.object(
            appbase, "_probe_screeninfo", return_value=(284, 240, 16, 568)
        ):
            fb = appbase.FrameBuffer(f.name, 0)
        ui = screen.Panel(appbase.AppContext(fb, None, {}))
        try:
            ui.status = snapshot.copy()
            _prepare(ui, name)
            labels = []
            draw = ui._text

            def label(y, text, *args, **kwargs):
                labels.append(str(text))
                draw(y, text, *args, **kwargs)

            with (
                mock.patch.object(ui, "_poll"),
                mock.patch.object(ui, "_text", label),
            ):
                page_idx = 0
                while True:
                    labels.clear()
                    if ui.view == "keyboard" and ui.kb:
                        ui.kb.page = page_idx
                    else:
                        ui.page = ui.nav.current.page = page_idx
                    ui.dirty = True
                    ui.draw(0)
                    total = (
                        ui.kb.total_pages
                        if ui.view == "keyboard" and ui.kb
                        else ui.pages
                    )
                    fb.flush()
                    image = Image.frombytes(
                        "RGB",
                        (284, 240),
                        Path(f.name).read_bytes(),
                        "raw",
                        "BGR;16",
                    )
                    buf = io.BytesIO()
                    image.crop((14, 0, 284, 240)).save(buf, "PNG")
                    if cards is None:
                        return buf.getvalue()
                    targets = []
                    for rect, action in ui.buttons:
                        dest = _destination(ui, name, action)
                        if dest:
                            targets.append(
                                [
                                    rect.x - ui.area.x,
                                    rect.y - ui.area.y,
                                    rect.w,
                                    rect.h,
                                    dest,
                                ]
                            )
                    suffix = f" · {page_idx + 1}/{total}" if total > 1 else ""
                    cards[_key(name, page_idx)] = dict(
                        app="ai",
                        group="设备菜单",
                        title=PANELS[name] + suffix,
                        note="SDK 模拟与合成数据。按键仅演示页面跳转。",
                        img=gallery.image(buf.getvalue()),
                        labels=list(labels),
                        targets=targets,
                    )
                    if page_idx + 1 >= total:
                        break
                    page_idx += 1
        finally:
            ui.close()
            fb.close()


VIEWS = {
    "web": "总览",
    "accounts": "账号",
    "usage": "用量",
    "routes": "路由",
    "access": "API",
    "settings": "设置",
}


LOGIN_VIEW = "login"
DIALOGS = {
    "model-list": "同账号多模型管理",
    "switch-preview": "批量切换与新增授权",
    LOGIN_VIEW: "原厂登录提示",
    "add": "添加开发者账号",
    "account-edit": "编辑账号和查账授权",
    "route-edit": "路由单价与月预算",
    "grant": "签发凭据与统计范围",
    "runtime": "开机自启与后台运行",
    "price-options": "价格更新设置",
    "port": "首选 HTTPS 端口",
    "verify": "敏感变更复核",
    "conflict": "修订冲突与草稿对照",
    "export": "BigQuery 查账设置",
    "reconcile": "旧路由组待核账",
    "audit": "运行审计与操作结果",
}


def switch_example(snapshot):
    """Return a synthetic approval prompt, never a usable credential."""
    return dict(
        source="项目甲",
        target="备用甲",
        scope="独立项目",
        revision=snapshot["revision"],
        items=[
            dict(
                groupRef="route",
                name="daily",
                target="responses",
                model="example-1",
                eligible=True,
                needsApproval=True,
                auto=True,
                reason="",
                monthCents=5000,
                inputPriceMicros=5000000,
                outputPriceMicros=15000000,
            )
        ],
    )


def browser(snapshot):
    """Runs actual scripts with network replaced by a restricted fixture."""
    from shared import quota

    base = "https://dashboard.example.invalid"
    errors = []
    authorized = False
    snapshot = snapshot | {
        "unsettled": [
            dict(
                groupRef="example",
                name="",
                period="合成月份",
                unknownMicros=2400000,
                usedMicros=1200000,
            )
        ],
        "audit": [
            dict(
                op="refresh",
                by="panel",
                result="partial",
                operationId="sample",
                objectRef="示例组",
                revision=2,
                finalRevision=2,
            )
        ],
        "auditCount": 1,
    }
    snapshot["accounts"] = snapshot["accounts"] | {
        "项目乙": snapshot["accounts"]["项目乙"]
        | {
            "windows": [
                dict(
                    unit="tokens",
                    source="responseHeader",
                    usedPercent=84,
                    warning=True,
                ),
                dict(
                    unit="requests",
                    source="responseHeader",
                    remaining=0,
                    waiting=True,
                    stale=True,
                ),
            ]
        }
    }

    def serve(route):
        path = urlsplit(route.request.url).path
        if not route.request.url.startswith(base + "/"):
            errors.append("network")
            return route.abort()
        if path == "/access":
            return route.fulfill(json={"port": 443})
        if path == "/api/v1/state":
            if not authorized:
                return route.fulfill(status=401, json={"error": "unauthorized"})
            return route.fulfill(json=snapshot)
        if path == "/api/v1/storage":
            return route.fulfill(json=snapshot["storage"])
        if path == "/api/v1/startup":
            return route.fulfill(
                json={"phase": "done", "items": {"web": "verified"}}
            )
        if path == "/api/v1/command":
            fields = route.request.post_data_json
            if (
                fields.get("revision", snapshot["revision"])
                != snapshot["revision"]
            ):
                return route.fulfill(status=409, json={"error": "修订已变化"})
            if fields["op"] == "switchPreview":
                return route.fulfill(json=switch_example(snapshot))
            if fields["op"] == "history":
                return route.fulfill(
                    json={
                        "summary": {
                            "input": 360,
                            "output": 120,
                            "requests": 6,
                            "successes": 6,
                            "priced": 0,
                            "missing": 0,
                        },
                        "width": 3600,
                        "points": [
                            dict(
                                bucket=n * 3600,
                                input=v,
                                output=v // 3,
                                requests=1,
                                successes=1,
                            )
                            for n, v in enumerate((30, 60, 42, 72, 102, 54))
                        ],
                    }
                )
            if fields["op"] == "refresh":
                return route.fulfill(json={"started": 1})
            return route.fulfill(
                json={"challenge": "example", "impact": ["仅改变当前开关"]}
            )
        leaf = path.lstrip("/") or "index.html"
        if leaf in {
            "settings-ui.js",
            "settings-ui.css",
            "web-port.css",
            "web-port.js",
            "storage.js",
            "storage.css",
        }:
            asset = quota.asset(ASSETS, leaf)
        else:
            asset = ASSETS / leaf
        if "/" in leaf or not asset.is_file():
            return route.fulfill(status=404)
        return route.fulfill(path=asset)

    captures = {}
    with sync_playwright() as pw:
        browser = pw.chromium.launch(
            executable_path=os.environ.get("DASHBOARD_BROWSER")
        )
        try:
            page = browser.new_page(locale="zh-CN")
            page.set_default_timeout(7000)
            page.on("pageerror", lambda error: errors.append(error.name))
            page.route("**/*", serve)
            page.route_web_socket("**/*", lambda ws: None)
            for label, width in (("web", 1280), ("narrow", 390)):
                page.set_viewport_size({"width": width, "height": 900})
                authorized = False
                page.goto(base)
                page.get_by_role("heading", name="登录 AI Dashboard").wait_for()
                suffix = "-narrow" if label == "narrow" else ""
                captures[LOGIN_VIEW + suffix] = page.screenshot(full_page=True)
                authorized = True
                page.reload()
                page.get_by_role("heading", name="服务总览").wait_for()
                for stem, name in VIEWS.items():
                    if stem == "settings":
                        page.locator("#settingsBtn").click()
                        page.locator(".ui-settings-drawer[open]").wait_for()
                        captures["settings" + suffix] = page.screenshot()
                        break
                    page.get_by_role("navigation").get_by_text(
                        name, exact=True
                    ).click()
                    if stem == "access" and label == "narrow":
                        for px in (320, 375, 390):
                            page.set_viewport_size({"width": px, "height": 900})
                            for caption in ("轮换", "撤销"):
                                entry = (
                                    page.locator(".grants")
                                    .get_by_role(
                                        "button", name=caption, exact=True
                                    )
                                    .first
                                )
                                entry.wait_for()
                                visible = entry.evaluate("""button => {
                                  const bounds = button.getBoundingClientRect();
                                  const box = button.closest('.scroll');
                                  const view = box.getBoundingClientRect();
                                  return box.scrollWidth <= box.clientWidth &&
                                    bounds.left >= Math.max(0, view.left) &&
                                    bounds.right <= view.right &&
                                    bounds.right <= innerWidth &&
                                    bounds.height >= 44 && bounds.width >= 44;
                                }""")
                                if not visible:
                                    raise AssertionError(
                                        (px, caption, "clipped")
                                    )
                    if name == "用量":
                        page.locator(".uplot").wait_for()
                    key = (
                        stem
                        if label == "web"
                        else ("narrow" if name == "总览" else stem + "-narrow")
                    )
                    captures[key] = page.screenshot(full_page=True)
                    if page.evaluate(
                        "document.documentElement.scrollWidth>innerWidth"
                    ):
                        raise AssertionError((label, name, "overflow"))
                    if stem == "accounts":
                        owner = page.locator(".accounts tr").filter(
                            has_text="备用甲"
                        )
                        for title, shot in (
                            ("模型管理", "model-list"),
                            ("切换到此账号", "switch-preview"),
                        ):
                            owner.get_by_role("button", name=title).click()
                            modal = page.locator(".account-dialog[open]")
                            modal.wait_for()
                            if shot == "switch-preview":
                                modal.get_by_label("授权加入并切换").wait_for()
                            captures[shot + suffix] = modal.screenshot()
                            modal.get_by_role("button", name="返回").click()
                    dialogs = {
                        "accounts": [
                            ("add", "添加账号"),
                            ("account-edit", "编辑"),
                            ("export", "添加账号"),
                        ],
                        "routes": [
                            ("route-edit", "编辑"),
                            ("reconcile", "核对未知支出"),
                        ],
                        "access": [("grant", "签发凭据")],
                    }
                    for shot, button in dialogs.get(stem, []):
                        page.get_by_role(
                            "button", name=button, exact=True
                        ).first.click()
                        page.locator("#editor").wait_for()
                        page.set_viewport_size({"width": width, "height": 2300})
                        if shot == "grant":
                            page.locator("#editor [name=role]").select_option(
                                "stats"
                            )
                        elif shot == "export":
                            page.locator("[name=target]").select_option(
                                "gemini"
                            )
                            check = page.locator("[name=exportApproved]")
                            assert not check.is_checked()
                            assert page.locator("[name=table]").is_hidden()
                            check.check()
                            assert page.locator("[name=table]").is_visible()
                        elif shot == "route-edit":
                            move = page.get_by_role("button", name="上移")
                            move.click()
                            assert page.locator(
                                "[name=members]"
                            ).input_value() == ("项目乙,项目甲")
                            page.get_by_role("button", name="下移").click()
                        elif shot == "reconcile":
                            assert (
                                "合成月份"
                                in page.locator("#editor").inner_text()
                            )
                        page.locator("#editor").evaluate("e=>e.scrollTop=0")
                        captures[shot + suffix] = page.locator(
                            "#editor"
                        ).screenshot()
                        page.locator("#cancel").click()
                        page.set_viewport_size({"width": width, "height": 900})
                drawer = page.locator(".ui-settings-drawer")
                for tab, key in (
                    ("运行设置", "runtime"),
                    ("网页访问", "port"),
                    ("应用维护", "audit"),
                    ("功能设置", "price-options"),
                ):
                    drawer.get_by_role("tab", name=tab).click()
                    if key == "price-options":
                        drawer.get_by_role("button", name="更新设置").click()
                        captures[key + suffix] = page.locator(
                            "#editor"
                        ).screenshot()
                        page.locator("[name=priceUpdateHours]").fill("48")
                        snapshot["priceUpdateHours"] = 36
                        snapshot["revision"] += 1
                        page.locator("#save").click()
                        page.locator("#conflict").wait_for()
                        captures["conflict" + suffix] = page.locator(
                            "#editor"
                        ).screenshot()
                        snapshot["priceUpdateHours"] = 24
                        snapshot["revision"] += 1
                        page.locator("#cancel").click()
                        page.reload()
                        page.locator("#settingsBtn").click()
                    else:
                        captures[key + suffix] = drawer.screenshot()
                drawer.get_by_role("tab", name="运行设置").click()
                drawer.locator(
                    '[data-runtime-toggle="backgroundEnabled"]'
                ).click()
                page.get_by_role("button", name="下一步验证动态码").click()
                captures["verify" + suffix] = page.locator(
                    "#verify"
                ).screenshot()
                page.locator("#abort").click()
                drawer.locator(".ui-drawer-head button").click()
            if errors:
                raise AssertionError(errors)
        finally:
            browser.close()
    return captures


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--gallery", action="store_true")
    parser.add_argument("--inspect", type=Path)
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as temp:
        snapshot = fixture(Path(temp))
        images = browser(snapshot) | {"touch": touch(snapshot)}
    if args.inspect:
        if args.inspect.resolve().is_relative_to(ASSETS.parents[2]):
            raise ValueError("截图检查目录须在工程外")
        for name, data in images.items():
            (args.inspect / (name + ".png")).write_bytes(data)
    if args.gallery:
        path = gallery.DOCS / "web-menus.html"
        _, items, _ = gallery.read(path)
        for stem, name in (VIEWS | DIALOGS).items():
            for narrow in (False, True):
                key = (
                    stem
                    if not narrow
                    else ("narrow" if stem == "web" else stem + "-narrow")
                )
                mode = "窄屏" if narrow else "桌面"
                items["ai-" + key] = dict(
                    app="ai",
                    title=mode + name,
                    note="本机合成数据",
                    layout=mode,
                    pair=stem,
                    group=(
                        "管理页面 · 弹窗与登录"
                        if stem in DIALOGS
                        else "设备管理"
                    ),
                    img=gallery.image(images[key]),
                )
        gallery.write(path, items)
        write_touch(snapshot)
    print("SDK and both browser layouts passed")


def write_touch(snapshot):
    """Replace the SDK tree in one atomic publication, keeping old links."""
    path = gallery.DOCS / "touchscreen-menus.html"
    _, items, _ = gallery.read(path)
    cards = {}
    for name in PANELS:
        touch(snapshot, name, cards)
    items["plate-ai-touch"].update(
        img=cards["ai-home"]["img"], title="设备总览与菜单", note="本机合成数据"
    )
    keep = {
        k: v for k, v in items.items() if v["app"] != "ai" or v.get("plate")
    }
    gallery.write(path, keep | cards)


if __name__ == "__main__":
    main()
