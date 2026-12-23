"""Regenerate Dice menu cards from the real framebuffer and hit rectangles."""

from __future__ import annotations

import argparse
import base64
import io
import tempfile
from collections.abc import Iterator
from contextlib import contextmanager
from copy import deepcopy
from pathlib import Path
from unittest import mock

import appbase
from dice import engine, rules, screen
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


def sample_record(
    formula: str, samples: list[int], rule: dict | None = None
) -> dict:
    """Creates a synthetic record from fixed integer positions for previews."""
    rule = rule or rules.parse(formula)
    with mock.patch("dice.engine.secrets.randbelow", side_effect=samples):
        return engine.roll(rule) | {
            "configSnapshot": rule,
            "usedPrecisePhysics": False,
        }


def _card(panel, group, title, note, links):
    """Collects labels and real Rects in the cropped 270 × 240 coordinate space."""
    labels = []
    draw_text = panel._text

    def label(y, text, *args, **kwargs):
        labels.append(str(text))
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
        targets.append([x, y, rect.w, rect.h, "dice-" + links[action]])
    assert set(links) <= {a for _, a in panel.buttons}, (title, links)
    from _tools import gallery

    return {
        "group": group,
        "title": title,
        "note": note,
        "labels": labels,
        "targets": targets,
        "img": gallery.image(buf.getvalue()),
        "app": "dice",
    }


def cards() -> dict:
    """Renders synthetic states and example transitions without any service."""
    result = {}
    basic = sample_record("4d6kh3+2", [0, 4, 3, 5])
    chain = rules.parse("2d6")
    chain["groups"][0].update(
        reroll={"op": "=", "target": 1, "depth": 1},
        explode={"op": "=", "target": 6, "depth": 1},
        success={"op": ">=", "target": 4},
    )
    extra = sample_record("", [0, 5, 4, 1], chain)
    fixtures = {
        "home": basic,
        "single": sample_record("d20", [16]),
        "pair": sample_record("2d6", [3, 5]),
        "six": sample_record("6d6", list(range(6))),
        "large": sample_record("10d6", list(range(6)) + list(range(4))),
        "mixed": sample_record("d20+2d6+1d4", [16, 4, 2, 3]),
        "chain": extra,
    }
    config = {
        "rule": basic["configSnapshot"],
        "presets": [
            {"name": title, "rule": fixtures[key]["configSnapshot"]}
            for key, title in (
                ("single", "单骰"),
                ("pair", "双骰"),
                ("home", "取舍"),
                ("chain", "重投"),
                ("mixed", "混骰"),
            )
        ],
    }
    status = {
        "config": config,
        "latest": basic,
        "job": {"stage": "waiting"},
        "setup": {"missing": [], "problem": ""},
        "startup": {
            "phase": "done",
            "items": {"web": "verified", "dice": "cached"},
        },
        "storage": {},
        "revision": "0",
        "backgroundEnabled": False,
        "backgroundRevision": "0",
        "webClients": 1,
    }
    topic = "骰桌与结算"

    def add(
        name, title, note, links, *, view=None, state=None, message="", **props
    ):
        with simulator() as ui:
            ui.status = (
                deepcopy(status | (state or {})) if name != "retry" else {}
            )
            ui.goto(view or name)
            for key, value in props.items():
                setattr(ui, key, value)
            if message:
                ui._notify(message)
            result["dice-" + name] = _card(ui, topic, title, note, links)

    main = {
        "edit": "edit",
        "analysis": "analysis",
        "history": "history",
        "settings": "menu",
    }
    add(
        "waiting",
        "准备投掷",
        "预览按固定样例切换。真实投掷由设备取样。",
        main | {"roll": "home", "latest": "empty-detail"},
        view="home",
        state={"latest": None},
    )
    add(
        "empty-detail",
        "明细 · 暂无记录",
        "还没有投掷结果。",
        {"nav:back": "waiting"},
        view="detail",
    )
    titles = {
        "home": "四骰取高三",
        "single": "单骰",
        "pair": "双骰",
        "six": "六骰网格",
        "large": "十骰汇总",
        "mixed": "混骰汇总",
        "chain": "重投、爆炸、成功计数",
    }
    for key, item in fixtures.items():
        detail = "detail" if key == "home" else key + "-detail"
        formula = rules.label(item["configSnapshot"])
        note = (
            f"{formula} 的示例。点明细看每颗骰，点掷骰子查看同规则的另一局示例。"
            if key == "home"
            else f"{formula} 的固定示例。点明细查看本局依据。"
        )
        links = main | {"latest": detail}
        if key == "home":
            links["roll"] = "repeat"
        add(
            key,
            titles[key],
            note,
            links,
            view="home",
            state={
                "latest": item,
                "config": config | {"rule": item["configSnapshot"]},
            },
        )
        pages = 2 if key in ("large", "mixed", "six") else 1
        targets = {"nav:back": key}
        if pages == 2:
            targets.update({"nav:prev": detail + "2", "nav:next": detail + "2"})
        add(
            detail,
            titles[key] + " · 明细",
            "每组列出小计，弃为丢弃骰，爆为追加骰，箭头表示重投。",
            targets,
            view="detail",
            detail=item,
        )
        if pages == 2:
            add(
                detail + "2",
                titles[key] + " · 明细续页",
                "上页、下页循环查看。",
                {"nav:prev": detail, "nav:next": detail, "nav:back": key},
                view="detail",
                detail=item,
                page=1,
            )
    repeat = sample_record("4d6kh3+2", [2, 3, 5, 1])
    add(
        "repeat",
        "再次投掷",
        "同一规则下的新记录。",
        main | {"latest": "repeat-detail", "roll": "home"},
        view="home",
        state={"latest": repeat},
    )
    add(
        "repeat-detail",
        "再次投掷 · 明细",
        "只保留点数最高的三颗。",
        {"nav:back": "repeat"},
        view="detail",
        detail=repeat,
    )

    topic = "配置与预设"
    add(
        "edit",
        "快调 · 当前组",
        "加减调整当前组，总修正值对整局有效。示例演示修正值加减。",
        {
            "plusmodifier": "edit-up",
            "minusmodifier": "edit-down",
            "nav:back": "home",
            "save": "home",
        },
        edit=config["rule"],
    )
    for n, label, back in (
        (3, "up", "minusmodifier"),
        (1, "down", "plusmodifier"),
    ):
        add(
            "edit-" + label,
            "快调 · 修正 " + str(n),
            "保存后回主屏。上次结果保留，不会自动掷骰。",
            {back: "edit", "nav:back": "home", "save": "changed-" + label},
            view="edit",
            edit=config["rule"] | {"modifier": n},
        )
        add(
            "changed-" + label,
            "规则已更新 · 修正 " + str(n),
            "上次表示结果仍对应上一条规则。",
            {"latest": "detail", "settings": "menu", "edit": "edit"},
            view="home",
            state={
                "config": config | {"rule": config["rule"] | {"modifier": n}}
            },
        )
    for i in (0, 1, 2):
        add(
            f"group{i}",
            "混骰快调 · 第 " + str(i + 1) + " 组",
            "切组在三组间循环。",
            {
                "group": "group" + str((i + 1) % 3),
                "nav:back": "mixed",
                "save": "mixed",
            },
            view="edit",
            edit=fixtures["mixed"]["configSnapshot"],
            group=i,
        )
    # In mixed mode the edit hot spot opens the mixed-rule editor.
    mixed = result["dice-mixed"]
    for target in mixed["targets"]:
        if target[-1] == "dice-edit":
            target[-1] = "dice-group0"
    add(
        "presets",
        "预设 · 第一页",
        "每页最多四条，点选后切换共享规则。此处跳到对应结果示例。",
        {
            "preset0": "single",
            "preset1": "pair",
            "preset2": "home",
            "preset3": "chain",
            "nav:prev": "presets2",
            "nav:next": "presets2",
            "nav:back": "home",
        },
    )
    add(
        "presets2",
        "预设 · 第二页",
        "切换规则不会触发投掷。",
        {
            "preset4": "mixed",
            "nav:prev": "presets",
            "nav:next": "presets",
            "nav:back": "home",
        },
        view="presets",
        page=1,
    )
    add(
        "no-presets",
        "预设 · 空列表",
        "在网页编辑并保存预设。",
        {"nav:back": "home"},
        view="presets",
        state={"config": config | {"presets": []}},
    )

    topic = "菜单、历史与概率"
    add(
        "menu",
        "Dice · 设置",
        "统一六组设置与独立完全退出入口。",
        {
            "set:runtime": "background",
            "set:web": "web",
            "set:storage": "storage",
            "set:startup": "setup",
            "set:features": "features",
            "set:maintenance": "maintenance",
            "set:quit": "quit",
            "nav:back": "home",
        },
        view="settings",
    )
    add(
        "features",
        "功能设置",
        "直达规则、预设、概率分析与投掷历史。",
        {
            "edit": "edit",
            "presets": "presets",
            "analysis": "analysis",
            "history": "history",
            "nav:back": "menu",
        },
        view="features",
    )
    add(
        "maintenance",
        "应用维护",
        "保留历史清空与卸载入口。",
        {
            "clearHistory": "clear-store",
            "uninstall": "uninstall",
            "nav:back": "menu",
        },
        view="maintenance",
    )
    with simulator() as panel:
        panel.status = deepcopy(status)
        panel._act("set:quit")
        quit_text = panel.confirm
    add(
        "quit",
        "完全退出确认",
        "跳过 30 秒等待与后台常驻，立即结束本次服务。",
        {"nav:back": "menu", "confirm": "home"},
        view="confirm",
        confirm=quit_text,
    )
    for enabled in (False, True):
        add(
            "background-on" if enabled else "background",
            "运行设置 · 后台" + ("开" if enabled else "关"),
            "开机自启与后台运行独立展示，均须确认后单独提交。",
            {
                "nav:back": "menu",
                "ask:autoStartEnabled": "auto-on" if not enabled else "both-on",
                "ask:backgroundEnabled": (
                    "background" if enabled else "background-on"
                ),
            },
            view="runtime",
            state={"backgroundEnabled": enabled},
        )
    for enabled in (False, True):
        add(
            "both-on" if enabled else "auto-on",
            "运行设置 · 自启开",
            "开机等待首次使用。退出后是否常驻由后台运行决定。",
            {
                "nav:back": "menu",
                "ask:autoStartEnabled": "background-on" if enabled else "background",
                "ask:backgroundEnabled": "auto-on" if enabled else "both-on",
            },
            view="runtime",
            state={"autoStartEnabled": True, "backgroundEnabled": enabled},
        )
    for i, r in enumerate((basic, extra)):
        key = "history" if not i else "past"
        nav = {
            "item": key + "-detail",
            "reuse": "chain" if i else "home",
            "clearHistory": "clear-history",
            "nav:back": "features",
        }
        nav["older" if not i else "olderBack"] = "history" if i else "past"
        add(
            key,
            "历史 · " + ("上一局" if i else "最新一局"),
            "精确物理模型为否。复用仅切换规则，不重复写历史。",
            nav,
            view="history",
            history=[basic, extra],
            index=i,
        )
        add(
            key + "-detail",
            "历史明细 · " + str(i + 1),
            "沿用当局规则，返回到历史。",
            {"nav:back": key},
            view="detail",
            detail=r,
        )
    add(
        "empty-history",
        "历史 · 空列表",
        "没有可用的投掷记录。",
        {"nav:back": "features"},
        view="history",
    )
    add(
        "analysis",
        "精确概率 · 目标值",
        "按已保存规则计算达到或超过目标值的概率。",
        {"target+": "target", "preview": "probability", "nav:back": "features"},
    )
    add(
        "target",
        "精确概率 · 调高目标",
        "调整后清空旧摘要。",
        {"target-": "analysis", "preview": "probability8", "nav:back": "features"},
        view="analysis",
        target=8,
    )
    for target, name in ((7, "probability"), (8, "probability8")):
        add(
            name,
            "概率结果 · 目标 " + str(target),
            "给出范围、期望和达成率，不产生历史。",
            {
                "nav:back": "features",
                "target+" if target == 7 else "target-": (
                    "target" if target == 7 else "analysis"
                ),
            },
            view="analysis",
            target=target,
            summary=engine.preview(config["rule"], target),
        )
    add(
        "limit",
        "概率超限",
        "预算不足时提示减少面数、颗数或爆炸深度，仍可普通投掷。",
        {"nav:back": "features"},
        view="analysis",
        message="概率预算超限，请减少面数、颗数或爆炸深度",
    )

    topic = "网络与依赖"
    access = web_access.Access("dice-go")
    access.ready = True
    access.active = access.default
    endpoint = {
        "webAccess": access.state(),
        "urls": ["https://IP:19377/"],
        "port": 443,
        "shortcut": "/dice/",
        "fingerprint": "A1B2C3D4" * 8,
    }
    for index, key, other in (
        (0, "web", "fingerprint"),
        (1, "fingerprint", "web"),
    ):
        add(
            key,
            "网页入口" if not index else "网页 · 指纹续页",
            "IP 和指纹均为合成占位。实际使用时请逐页核对指纹。",
            {
                "nav:back": "menu",
                "nav:next": other,
                "nav:prev": other,
                "port:open": "webport",
            },
            view="web",
            state=endpoint,
            page=index,
        )
    add(
        "direct",
        "网页 · 仅端口",
        "入口冲突时保留直连。",
        {"nav:back": "menu", "port:open": "webport"},
        view="web",
        state=endpoint | {"shortcut": "", "fingerprint": ""},
    )
    add(
        "offline",
        "网页 · 无监听地址",
        "核对接口、依赖和原厂服务。",
        {"nav:back": "menu", "port:open": "webport"},
        view="web",
        state={"webAccess": access.state() | {"activePort": None}},
    )
    add(
        "webport",
        "网页端口",
        "输入端口并保存，下次服务启动时生效。",
        {"port:返": "web"},
        state=endpoint,
        port_editor=port_editor.Editor(endpoint),
    )
    missing = {"missing": ["tornado"], "problem": "missing"}
    failed = {"phase": "failed", "items": {"web": "failed", "dice": "cached"}}
    add(
        "setup",
        "网页依赖缺失",
        "预演仅展示计划，不执行安装。",
        {
            "nav:back": "menu",
            "review": "review",
            "startupRecheck": "ready",
            "startupDetail": "ready",
        },
        state={"setup": missing, "startup": failed},
    )
    add(
        "blocked",
        "依赖 · 索引不可用",
        "刷新索引和安装需要分别确认。",
        {
            "nav:back": "menu",
            "refresh": "refresh",
            "review": "review",
            "startupRecheck": "ready",
            "startupDetail": "ready",
        },
        view="setup",
        state={
            "setup": missing,
            "startup": failed,
            "job": {
                "stage": "blocked",
                "approval": "demo",
                "reason": "请更新索引",
            },
        },
    )
    add(
        "ready",
        "依赖 · 复检通过",
        "网页服务可尝试绑定管理地址。",
        {"nav:back": "menu", "startupRecheck": "ready", "startupDetail": "ready"},
        view="setup",
    )
    package = {
        "name": "python3-tornado",
        "origin": "sample",
        "version": "6.4.2",
        "direct": True,
        "download": 350000,
        "expanded": 1744 * 1024,
    }
    plan = {
        "download": package["download"],
        "expanded": package["expanded"],
        "packages": [package],
    }
    for index, key, dest in (
        (0, "review", "package"),
        (1, "package", "review"),
    ):
        links = {
            "nav:prev": dest,
            "nav:next": dest,
            "cancel": "setup",
        }
        if index:
            links["apply"] = "apply"
        else:
            links["refresh"] = "refresh"
        with simulator() as panel:
            panel.status = deepcopy(
                status | {"setup": missing, "job": {"stage": "review", "plan": plan}}
            )
            panel.goto("setup")
            if index:
                panel.draw(0)
                for p_idx in range(panel.pages):
                    panel.review_gate.visit(p_idx, panel.pages)
                panel.dirty = True
            panel.page = panel.nav.current.page = index
            result["dice-" + key] = _card(
                panel,
                topic,
                "依赖 · " + ("包明细" if index else "安装预演"),
                "底部固定循环翻页，审查完全部页面后在独立操作区确认。",
                links,
            )

    topic = "存储与卸载"
    usage = {
        "programBytes": 12 << 20,
        "productBytes": 3 << 20,
        "logBytes": 1 << 20,
        "freeBytes": 4096 << 20,
    }
    storage_links = {
        "clearLogs": "logs",
        "nav:back": "menu",
    }
    add(
        "storage",
        "存储日志",
        "程序、历史、日志和剩余空间均为示例。",
        storage_links,
        state={"storage": usage},
    )
    add(
        "warning",
        "容量预警",
        "程序数据超过 128 MiB，保留已有历史。",
        storage_links,
        view="storage",
        state={"storage": usage | {"programBytes": 136 << 20, "warning": True}},
    )
    add(
        "cleared",
        "日志已清空",
        "清日志保留历史和配置。",
        storage_links,
        view="storage",
        state={"storage": usage | {"programBytes": 11 << 20, "logBytes": 0}},
        message="日志已清空",
    )
    add(
        "uninstall",
        "卸载应用",
        "默认保留配置，两种方案均保留历史。",
        {"nav:back": "maintenance", "keep": "keep", "purge": "purge"},
    )
    for key, op, back, yes, title in (
        ("logs", "clearLogs", "storage", "cleared", "清空日志"),
        ("clear-history", "clearHistory", "history", "waiting", "从历史清空"),
        ("clear-store", "clearHistory", "maintenance", "waiting", "从维护清空历史"),
        ("apply", "apply", "package", "ready", "确认安装"),
        ("refresh", "refresh", "blocked", "review", "确认刷新"),
        ("keep", "keep", "uninstall", "removed", "保留配置卸载"),
        ("purge", "purge", "uninstall", "again", "删除配置卸载"),
        ("again", "erase", "uninstall", "purging", "删除配置二次确认"),
    ):
        if key in ("apply", "refresh"):
            topic = "网络与依赖"
        else:
            topic = "存储与卸载"
        with simulator() as panel:
            panel.status = deepcopy(status)
            panel._act("purge" if op == "erase" else op)
            if op == "erase":
                panel._act("confirm")
            text = panel.confirm
        add(
            key,
            title,
            "确认和取消仅演示跳转，不会修改设备。",
            {"nav:back": back, "confirm": yes},
            view="confirm",
            confirm=text,
        )
        if op in ("keep", "erase"):
            # A successful removal exits the panel without a final tap.
            add(
                yes,
                "保留配置卸载中" if op == "keep" else "删除配置卸载中",
                "清理成功后退出，再到原厂 Apps 移除程序。预览不执行操作。",
                {},
                view="confirm",
                confirm=text,
                sent={"op": "remove", "purge": op == "erase"},
                busy=True,
            )
    topic = "网络与依赖"
    add(
        "retry",
        "连接异常",
        "后台无响应时可重试或进入设置维护。",
        {"retry": "waiting", "settings": "menu"},
        view="home",
        message="后台未连接",
    )
    return result


def read_menu(path: Path) -> tuple[str, dict, str]:
    """Decodes shared screenshots, retaining original pixels."""
    from _tools import gallery

    return gallery.read(path)


def update_menu(path: Path, images: dict) -> None:
    """Updates only this application's SDK records."""
    from _tools import gallery

    gallery.replace_sdk(path, "dice", images)


def draw(menus: Path) -> None:
    """Publishes all frames directly into the offline menu."""
    images = cards()
    update_menu(menus, images)
    print("Screens", len(images))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--menus",
        type=Path,
        default=Path("docs/screenshots/touchscreen-menus.html"),
    )
    args = parser.parse_args()
    draw(args.menus)
