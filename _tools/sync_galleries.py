"""Regenerates Clash & Voice touchscreen cards and refreshes all 6 apps' web galleries."""

from __future__ import annotations

import argparse
import asyncio
import datetime as dt
import importlib
import io
import re
import sys
import tempfile
from contextlib import ExitStack
from pathlib import Path
from unittest import mock

from PIL import Image
from playwright.async_api import async_playwright

ROOT = Path(__file__).resolve().parents[1]
for extra in (ROOT / "_sdk", ROOT / "clash-go", ROOT / "_tools", ROOT):
    text = str(extra)
    if text not in sys.path:
        sys.path.insert(0, text)

import appbase
import gallery
from shared import lifecycle, port_editor, web_access


def _ts(day: int, hour: int, minute: int) -> str:
    return dt.datetime(2000, 1, day, hour, minute, 0).isoformat(
        timespec="seconds"
    )


def _demo_url(port: int) -> str:
    return f"https://device.example.invalid:{port}"


def _fb_png(fb_path: str) -> str:
    raw = Path(fb_path).read_bytes()
    img = Image.frombytes("RGB", (284, 240), raw, "raw", "BGR;16")
    buf = io.BytesIO()
    img.crop((14, 0, 284, 240)).save(buf, "PNG")
    return gallery.image(buf.getvalue())


def _build_clash_touch() -> dict:
    """Renders real Clash touchscreen frames & hitboxes for touchscreen-menus.html."""
    p = str(ROOT / "clash-go")
    if p not in sys.path:
        sys.path.insert(0, p)
    screen = importlib.import_module("modules.screen")

    access = web_access.Access("clash-go")
    access.ready = True
    access.active = access.default
    base_state = {
        "coreState": "ready",
        "coreVersion": "v1.19.36",
        "coreNotice": "v1.19.37",
        "activeRevision": 7,
        "runRevision": 1,
        "appliedScopes": {"local": {"ports": {"mixed": 7890}}},
        "bootProfile": False,
        "autoStartEnabled": False,
        "backgroundEnabled": True,
        "webClients": 1,
        "serviceInstance": "inst-clash-demo",
        "address": _demo_url(19372),
        "fingerprint": "0123456789abcdef" * 4,
        "webAccess": access.state(),
        "startup": {
            "phase": "done",
            "items": {"core": "verified", "web": "cached"},
            "reasons": {"core": "live", "web": "cached"},
        },
        "sources": [
            {
                "sourceId": "jms",
                "name": "Just My Socks",
                "active": True,
                "usage": {"resetDay": 23},
                "usageDisplay": {
                    "used": "18.5 GB",
                    "total": "500 GB",
                    "percent": 3.7,
                },
                "usageOrigin": "jms",
                "usageApi": {},
            },
            {
                "sourceId": "travel",
                "name": "Travel",
                "active": False,
                "usage": {"resetDay": 1},
                "usageDisplay": {
                    "used": "120 GB",
                    "total": "100 GB",
                    "percent": 120,
                },
                "usageOrigin": "custom",
                "usageApi": {"error": "超额"},
            },
        ],
        "checks": ["https://example.invalid"],
        "remainingChanges": ["本机代理规则"],
        "verifiedEntries": 8,
    }
    base_usage = {
        "programBytes": 12 << 20,
        "productBytes": 4 << 20,
        "logBytes": 16384,
        "logFiles": 2,
        "freeBytes": 512 << 20,
        "warning": False,
        "unknown": False,
    }
    groups_data = {
        "items": [
            {
                "id": "PROXY",
                "kind": "select",
                "now": "n1",
                "members": ["n1", "n2", "n3", "n4", "n5", "n6", "n7"],
            },
            {
                "id": "AUTO",
                "kind": "url-test",
                "now": "n1",
                "members": ["n1", "n2"],
            },
        ],
        "labels": {
            "PROXY": {"name": "节点选择"},
            "AUTO": {"name": "自动选线"},
            **{f"n{i}": {"name": f"节点{i}"} for i in range(1, 8)},
        },
    }

    cards: dict[str, dict] = {}
    with ExitStack() as stack:
        tmp = Path(stack.enter_context(tempfile.TemporaryDirectory()))
        raw_fb = tmp / "fb"
        raw_fb.write_bytes(bytes(284 * 240 * 2))
        stack.enter_context(
            mock.patch.object(
                appbase, "_probe_screeninfo", return_value=(284, 240, 16, 568)
            )
        )
        fb = stack.enter_context(appbase.FrameBuffer(str(raw_fb), 0))
        ctx = appbase.AppContext(fb, None, {})
        stack.enter_context(
            mock.patch.object(lifecycle, "hold", return_value=mock.Mock())
        )
        stack.enter_context(
            mock.patch.object(screen, "_fetch", return_value=base_state)
        )
        ui = screen.Screen(ctx)
        stack.callback(ui.close)
        ui._request = lambda *a, **kw: None
        ui.usage = dict(base_usage)
        ui.groups_data = dict(groups_data)
        ui.web_route = "/clash/"
        ui.busy = False

        def snap(
            key: str,
            group: str,
            title: str,
            note: str,
            link_by_label: dict[str, str],
        ) -> None:
            ui.dirty = True
            ui._draw()
            fb.flush()
            targets = []
            labels = [title]
            for item in ui.hitmap.targets:
                labels.append(
                    re.sub(r"\d{2}:\d{2}(?::\d{2})?", "时分", item.label)
                )
                dest = link_by_label.get(item.label)
                if dest is None:
                    for prefix, target in link_by_label.items():
                        if prefix.endswith("*") and item.label.startswith(prefix[:-1]):
                            dest = target
                            break
                if dest:
                    x = item.rect.x - ui.vp.area.x
                    y = item.rect.y - ui.vp.area.y
                    assert 40 <= x < x + item.rect.w <= 230, (key, item)
                    targets.append([x, y, item.rect.w, item.rect.h, dest])
            cards[key] = {
                "app": "clash",
                "group": group,
                "title": title,
                "note": note,
                "labels": labels,
                "targets": targets,
                "img": _fb_png(str(raw_fb)),
            }

        # Home (connected) & Settings Home & Maintenance
        ui.state = dict(base_state)
        ui.nav.reset("home")
        snap(
            "c1",
            "主菜单",
            "Clash 首页",
            "底部右下角固定设置入口，核心操作就近直达。",
            {
                "策略节点": "nodes",
                "网络接入": "network1",
                "订阅用量": "usage",
                "内核诊断": "maintenance",
                "设置": "c2",
            },
        )
        ui.nav.reset("settings")
        snap(
            "c2",
            "设置中心",
            "Clash · 设置",
            "统一六组设置入口与独立警示色完全退出。",
            {
                "运行设置": "network3",
                "网页访问": "pair",
                "存储日志": "cstorage1",
                "启动检查": "cstartup",
                "功能设置": "idle2",
                "应用维护": "c3",
                "完全退出": "stop",
                "返回": "c1",
            },
        )
        ui.nav.reset("set_maintenance")
        snap(
            "c3",
            "设置中心",
            "应用维护",
            "聚合内核管理、残留恢复、依赖检查与卸载。",
            {
                "内核管理": "maintenance",
                "残留恢复": "maintenance-more",
                "检查依赖": "cstartup",
                "卸载应用": "cun",
                "返回": "c2",
            },
        )
        ui.nav.reset("set_features")
        snap(
            "idle2",
            "设置中心",
            "功能设置",
            "直达网络接管、节点策略、订阅用量、内核更新与外部授权。",
            {
                "网络接管": "network1",
                "节点策略": "nodes",
                "订阅用量": "usage",
                "内核更新": "maintenance",
                "外部授权": "ctrl-off",
                "返回": "c2",
            },
        )
        ui.nav.reset("set_runtime")
        snap(
            "network3",
            "设置中心",
            "运行设置",
            "开机自启与后台运行独立展示，均须确认后单独提交。",
            {"返回": "c2"},
        )
        ui.nav.reset("set_storage")
        snap(
            "cstorage1",
            "设置中心",
            "存储日志",
            "按程序、产物与日志分项展示，支持确认清空本应用日志。",
            {"返回": "c2"},
        )
        ui.nav.reset("set_startup")
        snap(
            "cstartup",
            "设置中心",
            "启动检查",
            "展示缓存与实时核验结果，支持强制复检与依赖检查。",
            {"返回": "c2"},
        )
        ui.nav.reset("web")
        snap(
            "pair",
            "网页与节点",
            "网页访问",
            "提供首选端口修改、一次性配对码、证书指纹与外部控制。",
            {
                "网页端口*": "port",
                "外部控制": "ctrl-off",
                "返回": "c2",
            },
        )
        ui.port_editor = port_editor.Editor(ui.state)
        ui.nav.reset("webport")
        snap(
            "port",
            "网页与节点",
            "网页端口",
            "四列数字键盘修改首选 HTTPS 端口，下次启动生效。",
            {"返回": "pair"},
        )
        ui.nav.reset("groups")
        snap(
            "nodes",
            "网页与节点",
            "策略组与节点",
            "点击策略组进入循环分页节点选择。",
            {"节点选择": "members", "返回": "c1"},
        )
        ui.active_group = groups_data["items"][0]
        ui.nav.reset("members")
        snap(
            "members",
            "网页与节点",
            "节点选择",
            "底部固定循环翻页，上页/下页仅用于导航。",
            {"返回": "nodes", "上页": "members", "下页": "members"},
        )
        ui.nav.reset("network")
        snap(
            "network1",
            "网络与代理",
            "网络接入 · 1/2",
            "按侧控制本机/USB/局域网代理接管与 Wi-Fi。",
            {"返回": "c1", "上页": "network2", "下页": "network2"},
        )
        ui.nav.reset("network", page=1)
        snap(
            "network2",
            "网络与代理",
            "网络接入 · 2/2",
            "第二页与首页循环翻页。",
            {"返回": "c1", "上页": "network1", "下页": "network1"},
        )
        ui.state = base_state | {"trialId": "t1", "trialRemaining": 45}
        ui.nav.reset("network")
        snap(
            "trial",
            "网络与代理",
            "换网待确认",
            "无线切换倒计时内可确认保留或立即回切。",
            {"返回": "network1"},
        )
        ui.state = dict(base_state)
        ui.nav.reset("maintenance")
        snap(
            "maintenance",
            "维护与诊断",
            "内核诊断",
            "内核版本检查、回退与残留恢复。",
            {"残留恢复": "maintenance-more", "返回": "c3"},
        )
        ui._open_confirm(
            "撤销临时接管",
            ["本机代理规则", "将停止当前代理并核验恢复"],
            lambda: None,
        )
        snap(
            "maintenance-more",
            "维护与诊断",
            "残留恢复确认",
            "独立确认区域执行临时网络接管撤销。",
            {"返回": "maintenance"},
        )
        ui._open_quit()
        snap(
            "stop",
            "完全退出",
            "完全退出确认",
            "跳过 30 秒等待与后台常驻，撤销接管、停内核并核验恢复。",
            {"完全退出": "idle1", "返回": "c2"},
        )
        # Usage screens
        ui.nav.reset("subscriptions")
        snap(
            "usage",
            "订阅用量",
            "订阅用量 · 选择来源",
            "展示已配置订阅，点选查看用量详情。",
            {"1.Just *": "used1", "2.Trave*": "over1", "返回": "c1"},
        )
        ui.subscription_id = "jms"
        ui.nav.reset("subscription", page=0)
        snap(
            "used1",
            "订阅用量",
            "Just My Socks · 用量",
            "展示已用、总额度与重置日。",
            {"返回": "usage", "上页": "used2", "下页": "used2"},
        )
        ui.nav.reset("subscription", page=1)
        snap(
            "used2",
            "订阅用量",
            "Just My Socks · 详情",
            "循环翻页查看订阅来源与刷新入口。",
            {"返回": "usage", "上页": "used1", "下页": "used1"},
        )
        ui.subscription_id = "travel"
        ui.nav.reset("subscription", page=0)
        snap(
            "over1",
            "订阅用量",
            "Travel · 超额提示",
            "超额或查询异常时清晰标示状态。",
            {"返回": "usage", "上页": "over2", "下页": "over2"},
        )
        ui.nav.reset("subscription", page=1)
        snap(
            "over2",
            "订阅用量",
            "Travel · 异常详情",
            "展示最近一次查询异常原因。",
            {"返回": "usage", "上页": "over1", "下页": "over1"},
        )
        # External controller states
        ext_cases = (
            ("ctrl-off", "外部控制 · 未启用", {"enabled": False, "state": "off", "lines": ["外部控制当前未启用"]}),
            ("ctrl-pending", "外部控制 · 待批准", {"enabled": False, "state": "pending", "lines": ["待审外部授权请求"]}),
            ("ctrl-on", "外部控制 · 已开启", {"enabled": True, "state": "on", "lines": ["外部控制已开启", "监听端口 19091"]}),
            ("ctrl-expired", "外部控制 · 已过期", {"enabled": False, "state": "expired", "lines": ["外部控制授权已过期"]}),
            ("ctrl-error", "外部控制 · 端口冲突", {"enabled": False, "state": "error", "lines": ["外部控制端口占用冲突"]}),
            ("ctrl-changed", "外部控制 · 证书变化", {"enabled": False, "state": "changed", "lines": ["证书已变化 需重新审查"]}),
            ("ctrl-revoke", "撤销外部控制", {"enabled": True, "state": "revoke", "lines": ["确认撤销全部外部控制授权"]}),
        )
        for key, title, spec in ext_cases:
            ui._open_info(title, spec["lines"])
            snap(key, "外部控制", title, "外部控制审查与状态提示。", {"返回": "pair"})

        # Uninstall flow + offline home
        ui.state = {}
        ui.nav.reset("home")
        snap(
            "idle1",
            "管理服务",
            "后台未连接",
            "服务停止或未启动时可重新检查并进入设置。",
            {"启动检查": "cstartup", "重新连接": "c1", "设置": "c2"},
        )
        ui.nav.reset("uninstall")
        snap(
            "cun",
            "卸载",
            "卸载应用",
            "默认保留配置，删除配置需二次确认。",
            {
                "保留配置卸载": "ckeep1",
                "删除配置卸载": "cpurge1",
                "返回": "c3",
            },
        )
        ui._open_confirm(
            "卸载并保留数据",
            ["保留订阅和解密密钥", "停服并撤销网络改动", "清除证书和日志"],
            lambda: None,
            confirm_label="确认卸载",
        )
        snap(
            "ckeep1",
            "卸载",
            "保留配置卸载确认",
            "确认后保留订阅与密钥并退出 SDK。",
            {"确认卸载": "cdone", "返回": "cun"},
        )
        ui._open_confirm(
            "删除全部配置",
            ["删除订阅和全部凭据", "清除不可恢复"],
            lambda: None,
            confirm_label="继续",
            danger=True,
        )
        snap(
            "cpurge1",
            "卸载",
            "删除配置卸载 · 1/2",
            "首次确认，仍需二次确认才可执行删除。",
            {"继续": "cagain", "返回": "cun"},
        )
        ui._open_confirm(
            "再次确认删除",
            ["将永久删除解密材料", "请确认已另存备份"],
            lambda: None,
            confirm_label="永久删除",
            danger=True,
        )
        snap(
            "cagain",
            "卸载",
            "再次确认删除",
            "二次确认后才可清除配置并退出。",
            {"永久删除": "cdone", "返回": "cun"},
        )
        ui.busy = True
        ui.active_request = "uninstall"
        snap("cdone", "卸载", "卸载中，成功后自动退出", "清理完成后立即退出 SDK。", {})
        ui.busy = False
        ui.active_request = None

    return cards


def _build_voice_touch() -> dict:
    """Renders real Voice Record touchscreen frames & hitboxes for touchscreen-menus.html."""
    p = str(ROOT / "voice-record")
    if p not in sys.path:
        sys.path.insert(0, p)
    screen = importlib.import_module("voice.screen")

    access = web_access.Access("voice-record")
    access.ready = True
    access.active = access.default
    base_state = {
        "phase": "idle",
        "mcp": "ready",
        "id": None,
        "ticks": 0,
        "formats": ["wav", "flac"],
        "spaceReady": True,
        "secondsLeft": 3600,
        "settings": {
            "format": "wav",
            "secondary": "flac",
            "mode": "stereo",
            "sampleRateHz": 48000,
            "minutes": 30,
            "speakerSwap": False,
            "mics": [
                {"id": "mic1", "channels": 0, "swap": False},
                {"id": "mic2", "channels": 1, "swap": False},
            ],
        },
        "inputs": {
            "speaker": {"online": True, "armed": False, "actual": 2, "levels": [35, 30]},
            "mic1": {"online": True, "armed": False, "actual": 1, "levels": [24]},
            "mic2": {"online": False, "armed": True, "actual": 1, "levels": [0]},
        },
        "plan": {
            "sources": [
                {"id": "speaker", "width": 2},
                {"id": "mic1", "width": 1},
                {"id": "mic2", "width": 1},
            ],
            "outputs": [
                {"leaf": "mix.wav", "channels": ["speakerL", "speakerR"]},
                {"leaf": "mix.flac", "channels": ["speakerL", "speakerR"]},
            ],
            "resampling": False,
            "captureRateHz": 48000,
            "sampleRateHz": 48000,
            "bytesPerHour": 100 << 20,
            "unavailable": False,
        },
        "autoStartEnabled": False,
        "backgroundEnabled": True,
        "runRevision": 1,
        "webClients": 1,
        "serviceInstance": "inst-voice-demo",
        "urls": [_demo_url(19371)],
        "fingerprint": "abcdef0123456789" * 4,
        "webAccess": access.state(),
        "storage": {
            "programBytes": 8 << 20,
            "productBytes": 64 << 20,
            "logBytes": 12288,
            "logFiles": 2,
            "freeBytes": 512 << 20,
            "writableBytes": 512 << 20,
            "warning": False,
            "unknown": False,
            "productFull": False,
        },
        "startup": {"phase": "done", "items": {"core": "verified", "web": "cached"}, "reasons": {}},
        "setup": {"missing": [], "problem": "", "webReady": True},
        "job": None,
        "windows": [
            {"id": "w1", "start": _ts(1, 10, 0), "end": _ts(1, 10, 30), "repeat": "daily"},
        ],
        "scheduleHistory": [
            {"mode": "countdown", "state": "cancelled", "reason": "quit", "start": _ts(1, 9, 0), "end": _ts(1, 9, 10), "count": 1},
        ],
        "deviceTime": _ts(1, 9, 30),
        "scheduleRevision": "rev1",
    }

    cards: dict[str, dict] = {}
    with ExitStack() as stack:
        tmp = Path(stack.enter_context(tempfile.TemporaryDirectory()))
        raw_fb = tmp / "fb"
        raw_fb.write_bytes(bytes(284 * 240 * 2))
        stack.enter_context(
            mock.patch.object(
                appbase, "_probe_screeninfo", return_value=(284, 240, 16, 568)
            )
        )
        fb = stack.enter_context(appbase.FrameBuffer(str(raw_fb), 0))
        ctx = appbase.AppContext(fb, None, {})
        stack.enter_context(
            mock.patch.object(screen.Panel, "_poll", lambda s, dt: None)
        )
        ui = screen.Panel(ctx)
        stack.callback(ui.close)

        def snap(
            key: str,
            group: str,
            title: str,
            note: str,
            links: dict[str, str],
        ) -> None:
            ui._home_key = None
            ui.draw(0)
            fb.flush()
            targets = []
            labels = [title]
            for item in ui.hitmap.targets:
                labels.append(
                    re.sub(r"\d{2}:\d{2}(?::\d{2})?", "时分", item.label)
                )
                dest = links.get(item.action)
                if dest:
                    x = item.rect.x - ui.vp.area.x
                    y = item.rect.y - ui.vp.area.y
                    assert 40 <= x < x + item.rect.w <= 230, (key, item)
                    targets.append([x, y, item.rect.w, item.rect.h, dest])
            cards[key] = {
                "app": "voice",
                "group": group,
                "title": title,
                "note": note,
                "labels": labels,
                "targets": targets,
                "img": _fb_png(str(raw_fb)),
            }

        ui.status = dict(base_state)
        ui.nav.reset("home")
        ui.page = "home"
        snap(
            "v1",
            "录音台",
            "待机",
            "首页右下角固定设置入口，支持一键启停、计划与声道。",
            {
                "start": "v2",
                "open:timers": "vtimers",
                "open:channels": "vchannels2",
                "open:settings": "vsettings",
            },
        )
        ui.status = base_state | {"id": "rec1", "phase": "recording", "ticks": 600}
        snap(
            "v2",
            "录音台",
            "录音中",
            "实时电平显示，录音期间锁定参数。",
            {
                "stop": "vsaving",
                "open:timers": "vtimers",
                "open:channels": "vchannels2",
                "open:settings": "vsettings",
            },
        )
        ui.status = base_state | {"id": "rec1", "phase": "saving", "ticks": 620}
        snap(
            "vsaving",
            "录音台",
            "保存中",
            "正在完成编码封尾与索引写入。",
            {"open:settings": "vsettings"},
        )
        ui.status = base_state | {"mcp": "disabled"}
        snap(
            "vdisabled",
            "录音台",
            "MCP 未开启",
            "可一键开启或进入设置检查。",
            {"enable": "v1", "open:settings": "vsettings"},
        )
        ui.status = base_state | {"mcp": "initialize"}
        snap(
            "vinit",
            "录音台",
            "首次授权",
            "跳转网页访问完成原厂登录。",
            {"open:web": "vweb", "open:settings": "vsettings"},
        )

        # Unified Settings Home + 6 groups + Complete Quit
        ui.status = dict(base_state)
        ui.nav.reset("settings")
        ui.page = "settings"
        snap(
            "vsettings",
            "设置中心",
            "录音 · 设置",
            "统一六组设置入口与独立警示色完全退出。",
            {
                "set:runtime": "vruntime",
                "set:web": "vweb",
                "set:storage": "vstorage",
                "set:startup": "vsetup",
                "set:features": "vfeatures",
                "set:maintenance": "vmaint",
                "set:quit": "vquit",
                "nav:back": "v1",
            },
        )
        ui.nav.reset("set_runtime")
        ui.page = "set_runtime"
        snap(
            "vruntime",
            "设置中心",
            "运行设置",
            "开机自启与后台运行独立展示，均须确认后单独提交。",
            {"nav:back": "vsettings"},
        )
        ui.nav.reset("web")
        ui.page = "web"
        snap(
            "vweb",
            "网页与授权",
            "网页访问",
            "查看地址、指纹并修改首选端口。",
            {"port:open": "vport", "nav:back": "vsettings"},
        )
        ui.port_editor = port_editor.Editor(ui.status)
        ui.nav.reset("webport")
        ui.page = "webport"
        snap(
            "vport",
            "网页与授权",
            "网页端口",
            "四列数字键盘修改端口，下次启动生效。",
            {"port:返": "vweb"},
        )
        ui.nav.reset("storage")
        ui.page = "storage"
        snap(
            "vstorage",
            "设置中心",
            "存储日志",
            "展示程序、录音与日志占用，支持清空日志。",
            {"nav:back": "vsettings"},
        )
        ui.nav.reset("set_startup")
        ui.page = "set_startup"
        snap(
            "vsetup",
            "设置中心",
            "启动检查",
            "展示启动检查结果与强制复检入口。",
            {"nav:back": "vsettings"},
        )
        ui.nav.reset("set_features")
        ui.page = "set_features"
        snap(
            "vfeatures",
            "设置中心",
            "功能设置",
            "直达录音参数、声道路由、输出预览与录制计划。",
            {
                "open:options": "voptions",
                "open:channels": "vchannels2",
                "open:preview": "vpreview",
                "open:timers": "vtimers",
                "nav:back": "vsettings",
            },
        )
        ui.nav.reset("options")
        ui.page = "options"
        snap(
            "voptions",
            "功能设置",
            "录音参数",
            "设置主/副格式、保存方式、采样率与分段时长。",
            {"nav:back": "vfeatures"},
        )
        ui.nav.reset("channels")
        ui.page = "channels"
        snap(
            "vchannels2",
            "功能设置",
            "双格式声道配置",
            "循环翻页切换多只麦克风声道与交换设置。",
            {
                "open:preview": "vpreview",
                "nav:prev": "vchannels2",
                "nav:next": "vchannels2",
                "nav:back": "v1",
            },
        )
        ui.nav.reset("preview")
        ui.page = "preview"
        snap(
            "vpreview",
            "功能设置",
            "输出预览",
            "循环翻页预览每份输出文件编码与估算时长。",
            {
                "nav:prev": "vpreview",
                "nav:next": "vpreview",
                "nav:back": "vchannels2",
            },
        )
        ui.nav.reset("set_maintenance")
        ui.page = "set_maintenance"
        snap(
            "vmaint",
            "设置中心",
            "应用维护",
            "提供卸载与维护操作入口。",
            {"open:remove": "vun", "nav:back": "vsettings"},
        )
        ui._handle_op("set:quit")
        snap(
            "vquit",
            "完全退出",
            "完全退出确认",
            "排空音频并完成封尾，跳过 30 秒等待结束服务。",
            {"nav:back": "vsettings", "do:quit": "v1"},
        )

        # Timers views
        ui.nav.reset("timers")
        ui.page = "timers"
        ui.editor.view = "list"
        snap(
            "vtimers",
            "录制计划",
            "录制计划",
            "查看定时预约、启动倒计时与执行记录。",
            {
                "duration": "vduration",
                "add": "vedit",
                "history": "vhistory",
                "exit": "v1",
            },
        )
        ui.editor.view = "duration"
        snap(
            "vduration",
            "录制计划",
            "倒计时录制",
            "按时长录制，期间临时保留后台。",
            {"list": "vtimers", "begin": "vactive"},
        )
        ui.editor.start = dt.datetime(2000, 1, 1, 10, 0)
        ui.editor.end = dt.datetime(2000, 1, 1, 10, 30)
        ui.editor.view = "edit"
        snap(
            "vedit",
            "录制计划",
            "编辑预约",
            "设置起止时间与重复规则。",
            {"list": "vtimers", "save": "vtimers"},
        )
        ui.editor.view = "history"
        snap(
            "vhistory",
            "录制计划",
            "执行记录",
            "含用户取消（完全退出）与失败原因记录。",
            {"list": "vtimers"},
        )
        ui.status = base_state | {
            "id": "rec2",
            "temporaryBackground": True,
            "timerMode": "countdown",
            "remaining": 300,
        }
        ui.editor.view = "current"
        snap(
            "vactive",
            "录制计划",
            "临时后台",
            "倒计时或已触发预约进行中，临时保活至封存结束。",
            {"list": "vtimers"},
        )

        # Uninstall flow
        ui.status = dict(base_state)
        for key, page_name, title, links in (
            ("vun", "remove", "卸载应用", {"remove-keep": "vkeep", "remove-purge": "vpurge", "nav:back": "vmaint"}),
            ("vkeep", "remove-keep", "保留配置确认", {"remove-ok": "vdone", "nav:back": "vun"}),
            ("vpurge", "remove-purge", "删除配置确认", {"remove-ok": "vagain", "nav:back": "vun"}),
            ("vagain", "remove-again", "再次确认删除配置", {"remove-ok": "vdone", "nav:back": "vun"}),
            ("vdone", "removing", "卸载中，成功后自动退出", {}),
        ):
            ui.nav.reset(page_name)
            ui.page = page_name
            snap(key, "卸载", title, "卸载保留全部历史录音，成功后自动退出 SDK。", links)

    return cards


async def _refresh_web_gallery(*, access_only: bool = False) -> None:
    """Refreshes updated desktop (1280px) & narrow (375px) web screenshots across all 6 apps."""
    import verify_web_contract as vwc

    path = gallery.DOCS / "web-menus.html"
    _, items, _ = gallery.read(path)
    updated = 0

    async with async_playwright() as pw:
        browser = await pw.chromium.launch(executable_path=vwc._find_chromium())
        try:
            async def shoot_pair(
                page,
                desk_key: str,
                mob_key: str,
                *,
                selector: str | None = None,
                full_page: bool = False,
            ) -> None:
                nonlocal updated
                for narrow, key in ((False, desk_key), (True, mob_key)):
                    if key not in items:
                        continue
                    if access_only and desk_key not in (
                        "ai-port",
                        "clash-web-login",
                    ):
                        continue
                    await page.set_viewport_size(
                        {"width": 375 if narrow else 1280, "height": 900}
                    )
                    await page.wait_for_timeout(160)
                    if desk_key == "clash-web-kernel":
                        await page.get_by_text(
                            "Mihomo 官方稳定版", exact=True
                        ).wait_for()
                        await page.locator("output").first.wait_for(
                            state="hidden"
                        )
                    if desk_key == "ai-price-options":
                        await page.get_by_text(
                            "官方数据源 https://genai-prices.pydantic.dev"
                        ).first.wait_for()
                        if await page.locator("#notice").is_visible():
                            raise ValueError("价格页背景仍有未处理的提示")
                    if desk_key in ("ai-port", "ai-price-options"):
                        await page.evaluate("""() => {
                          const nodes = document.createTreeWalker(
                            document.body, NodeFilter.SHOW_TEXT);
                          while (nodes.nextNode()) {
                            const n = nodes.currentNode;
                            n.nodeValue = n.nodeValue
                              .replaceAll(location.hostname, 'example.invalid')
                              .replaceAll(location.port, '19373');
                          }
                        }""")
                    target = page.locator(selector).first if selector else page
                    raw = await target.screenshot(
                        animations="disabled",
                        **({"full_page": full_page} if selector is None else {}),
                    )
                    items[key]["img"] = gallery.image(raw)
                    updated += 1

            async def open_drawer_tab(page, trigger: str, tab_idx: int) -> None:
                if not await page.locator("dialog.ui-settings-drawer[open]").is_visible():
                    await page.locator(trigger).click()
                    await page.locator("dialog.ui-settings-drawer[open]").wait_for(
                        state="visible"
                    )
                await page.locator(".ui-drawer-tabs button").nth(tab_idx).click()
                await page.wait_for_timeout(120)

            async def close_drawer(page) -> None:
                if await page.locator("dialog.ui-settings-drawer[open]").is_visible():
                    await page.keyboard.press("Escape")
                    await page.locator("dialog.ui-settings-drawer[open]").wait_for(
                        state="hidden"
                    )

            for app_name in (
                "clash-go",
                "voice-record",
                "dice-go",
                "monitor-go",
                "pet-go",
                "ai-dashboard",
            ):
                if access_only and app_name not in ("clash-go", "ai-dashboard"):
                    continue
                env = vwc._MockEnv(app_name)
                origin = env.start()
                try:
                    ctx = await browser.new_context(
                        ignore_https_errors=True,
                        viewport={"width": 1280, "height": 900},
                        locale="zh-CN",
                    )
                    page = await ctx.new_page()
                    page.set_default_timeout(5000)
                    if access_only and app_name == "clash-go":
                        await page.route(
                            "**/api/v1/status",
                            lambda route: route.fulfill(status=403, json={}),
                        )
                    await page.goto(origin, wait_until="domcontentloaded")
                    await page.wait_for_timeout(200)

                    if access_only:
                        if app_name == "clash-go":
                            await page.locator("#code").wait_for()
                            await shoot_pair(
                                page,
                                "clash-web-login",
                                "clash-web-login-mobile",
                            )
                        else:
                            await open_drawer_tab(page, "#settingsBtn", 1)
                            await shoot_pair(page, "ai-port", "ai-port-narrow")
                        await ctx.close()
                        continue
                    if app_name == "clash-go":
                        if await page.locator("#pair").is_visible():
                            await shoot_pair(page, "clash-web-login", "clash-web-login-mobile")
                            await page.locator("#code").fill("12345678")
                            await page.locator("#pair button").click()
                        await page.locator("#shell").wait_for(state="visible")
                        await page.wait_for_timeout(150)
                        for tab_name, dk, mk in (
                            ("总览", "clash-web-desktop", "clash-web-mobile"),
                            ("订阅与规则", "clash-web-sources", "clash-web-sources-mobile"),
                            ("节点与策略组", "clash-groups", "clash-groups-mobile"),
                            ("网络接入", "clash-web-network", "clash-web-network-mobile"),
                            ("资源管理", "clash-assets", "clash-assets-mobile"),
                            ("自动选线", "clash-probes", "clash-probes-mobile"),
                            ("内核与诊断", "clash-web-kernel", "clash-web-kernel-mobile"),
                            ("配置与备份", "clash-web-backup", "clash-web-backup-mobile"),
                        ):
                            await page.locator("aside nav button").filter(has_text=tab_name).click()
                            await page.wait_for_timeout(120)
                            await shoot_pair(page, dk, mk)
                            if tab_name == "订阅与规则":
                                rf = page.locator("#view details").filter(has_text="生效规则与启停")
                                if await rf.count():
                                    await rf.locator("summary").click()
                                    await page.wait_for_timeout(120)
                                    await shoot_pair(page, "clash-rules", "clash-rules-mobile")
                        await page.locator("aside nav button").filter(has_text="总览").click()
                        await open_drawer_tab(page, "#settingsBtn", 1)
                        await shoot_pair(page, "clash-web-port-1280", "clash-web-port-375")
                        await open_drawer_tab(page, "#settingsBtn", 3)
                        await shoot_pair(page, "clash-startup", "clash-startup-mobile")
                        await close_drawer(page)

                    elif app_name == "voice-record":
                        await page.locator("#studio").wait_for(state="visible")
                        await page.wait_for_timeout(150)
                        await shoot_pair(page, "voice-web-desktop", "voice-web-mobile")
                        await shoot_pair(page, "voice-web-files", "voice-web-files-mobile", selector=".library")
                        await shoot_pair(page, "voice-web-channels", "voice-web-channels-mobile", selector="#sourcesCard")
                        await page.locator("#calendar > summary").click()
                        await page.wait_for_timeout(100)
                        await shoot_pair(page, "voice-web-calendar", "voice-web-calendar-mobile", selector="#calendar")
                        await open_drawer_tab(page, "#settingsBtn", 0)
                        await shoot_pair(page, "voice-web-settings", "voice-web-settings-mobile")
                        await open_drawer_tab(page, "#settingsBtn", 1)
                        await shoot_pair(page, "voice-web-port-1280", "voice-web-port-375")
                        await open_drawer_tab(page, "#settingsBtn", 2)
                        await shoot_pair(page, "voice-web-storage", "voice-web-storage-mobile")
                        await open_drawer_tab(page, "#settingsBtn", 3)
                        await shoot_pair(page, "voice-startup", "voice-startup-mobile")
                        await close_drawer(page)

                    elif app_name == "dice-go":
                        await page.locator("main.wrap").wait_for(state="visible")
                        await page.wait_for_timeout(150)
                        await shoot_pair(page, "dice-web-desktop", "dice-web-mobile")
                        await page.locator('.lower nav button[data-page="details"]').click()
                        await shoot_pair(page, "dice-web-details", "dice-web-details-mobile", selector=".lower")
                        await page.locator('.lower nav button[data-page="history"]').click()
                        await page.wait_for_timeout(100)
                        await shoot_pair(page, "dice-web-history", "dice-web-history-mobile", selector=".lower")
                        await open_drawer_tab(page, "#prefs", 0)
                        await shoot_pair(page, "dice-web-background", "dice-web-background-mobile")
                        await open_drawer_tab(page, "#prefs", 1)
                        await shoot_pair(page, "dice-web-port-1280", "dice-web-port-375")
                        await open_drawer_tab(page, "#prefs", 2)
                        await shoot_pair(page, "dice-web-storage", "dice-web-storage-mobile")
                        await open_drawer_tab(page, "#prefs", 3)
                        await shoot_pair(page, "dice-startup", "dice-startup-mobile")
                        await open_drawer_tab(page, "#prefs", 4)
                        await shoot_pair(page, "dice-web-settings", "dice-web-settings-mobile")
                        await close_drawer(page)

                    elif app_name == "monitor-go":
                        await page.locator("main.wrap").wait_for(state="visible")
                        await page.wait_for_timeout(150)
                        await shoot_pair(page, "monitor-web-desktop", "monitor-web-mobile")
                        for tab_id, dk, mk in (
                            ("hardware", "monitor-web-hardware", "monitor-web-hardware-mobile"),
                            ("process", "monitor-web-process", "monitor-web-process-mobile"),
                            ("history", "monitor-web-history", "monitor-web-history-mobile"),
                        ):
                            await page.locator(f'#workspace nav button[data-tab="{tab_id}"]').click()
                            await page.wait_for_timeout(100)
                            await shoot_pair(page, dk, mk)
                            if tab_id == "history":
                                await page.locator("#calendar > summary").click()
                                await page.wait_for_timeout(80)
                                await shoot_pair(page, "monitor-web-calendar", "monitor-web-calendar-mobile", selector="#calendar")
                        await open_drawer_tab(page, "#settingsBtn", 0)
                        await shoot_pair(page, "monitor-web-settings", "monitor-web-settings-mobile")
                        await open_drawer_tab(page, "#settingsBtn", 1)
                        await shoot_pair(page, "monitor-web-port-1280", "monitor-web-port-375")
                        await open_drawer_tab(page, "#settingsBtn", 2)
                        await shoot_pair(page, "monitor-web-storage", "monitor-web-storage-mobile")
                        await open_drawer_tab(page, "#settingsBtn", 3)
                        await shoot_pair(page, "monitor-startup", "monitor-startup-mobile")
                        await close_drawer(page)
                        await page.goto(origin + "/report", wait_until="domcontentloaded")
                        await page.wait_for_timeout(120)
                        await shoot_pair(page, "monitor-web-reporter", "monitor-web-reporter-mobile")

                    elif app_name == "pet-go":
                        await page.locator("#options").wait_for(state="visible")
                        await page.wait_for_timeout(150)
                        await shoot_pair(page, "pet-app-desktop", "pet-app-mobile")
                        for tab_lbl, dk, mk in (
                            ("照料", "pet-app-care", "pet-app-care-mobile"),
                            ("娱乐", "pet-app-games", "pet-app-games-mobile"),
                            ("成长", "pet-app-growth", "pet-app-growth-mobile"),
                            ("物品", "pet-app-items", "pet-app-items-mobile"),
                            ("陪伴", "pet-app-chat", "pet-app-chat-mobile"),
                        ):
                            btn = page.locator("#tabs button").filter(has_text=tab_lbl)
                            if await btn.count():
                                await btn.first.click()
                                await page.wait_for_timeout(100)
                                await shoot_pair(page, dk, mk)
                        await open_drawer_tab(page, "#options", 0)
                        await shoot_pair(page, "pet-app-settings", "pet-app-settings-mobile")
                        await open_drawer_tab(page, "#options", 1)
                        await shoot_pair(page, "pet-web-port-1280", "pet-web-port-375")
                        await open_drawer_tab(page, "#options", 2)
                        await shoot_pair(page, "pet-app-storage", "pet-app-storage-mobile")
                        await open_drawer_tab(page, "#options", 3)
                        await shoot_pair(page, "pet-startup", "pet-startup-mobile")
                        await close_drawer(page)

                    elif app_name == "ai-dashboard":
                        await page.locator("#settingsBtn").wait_for(state="visible")
                        await page.wait_for_timeout(150)
                        for tab_lbl, dk, mk in (
                            ("总览", "ai-web", "ai-narrow"),
                            ("账号", "ai-accounts", "ai-accounts-narrow"),
                            ("用量", "ai-usage", "ai-usage-narrow"),
                            ("路由", "ai-routes", "ai-routes-narrow"),
                            ("API", "ai-access", "ai-access-narrow"),
                        ):
                            btn = page.locator("header nav button").filter(has_text=tab_lbl)
                            if await btn.count():
                                await btn.first.click()
                                await page.wait_for_timeout(100)
                                await shoot_pair(page, dk, mk)
                        await open_drawer_tab(page, "#settingsBtn", 0)
                        await shoot_pair(page, "ai-settings", "ai-settings-narrow")
                        await shoot_pair(page, "ai-runtime", "ai-runtime-narrow")
                        await open_drawer_tab(page, "#settingsBtn", 1)
                        await shoot_pair(page, "ai-port", "ai-port-narrow")
                        await open_drawer_tab(page, "#settingsBtn", 3)
                        await shoot_pair(page, "ai-startup", "ai-startup-mobile")
                        await open_drawer_tab(page, "#settingsBtn", 4)
                        await shoot_pair(page, "ai-price-options", "ai-price-options-narrow")
                        await close_drawer(page)

                    await ctx.close()
                finally:
                    env.stop()
        finally:
            await browser.close()

    gallery.write(path, items)
    print(f"Updated {updated} web screenshots in {path.name}")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--touch", action="store_true")
    parser.add_argument("--web", action="store_true")
    parser.add_argument("--access-only", action="store_true")
    args = parser.parse_args()
    if args.access_only:
        asyncio.run(_refresh_web_gallery(access_only=True))
        return 0
    if not args.touch and not args.web:
        args.touch = args.web = True
    if args.touch:
        tpath = gallery.DOCS / "touchscreen-menus.html"
        clash_cards = _build_clash_touch()
        gallery.replace_sdk(tpath, "clash", clash_cards)
        print(f"Updated {len(clash_cards)} clash touchscreen cards")
        voice_cards = _build_voice_touch()
        gallery.replace_sdk(tpath, "voice", voice_cards)
        print(f"Updated {len(voice_cards)} voice touchscreen cards")
    if args.web:
        asyncio.run(_refresh_web_gallery())
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
