"""Regenerate Pet menu cards from the real framebuffer and hit rectangles."""

from __future__ import annotations

import base64
import io
import re
import tempfile
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from unittest import mock

import appbase
from pet import core, games, home, life, rules, screen
from PIL import Image
from shared import port_editor, touch_ui, web_access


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


def _card(panel, group, title, note, links):
    """Collects labels and real Rects in the cropped 270 × 240 coordinate space."""
    labels = []
    draw_text = panel._text

    def label(y, text, *args, **kwargs):
        # Search the operation name, never a clock value in a simulated view.
        labels.append(re.sub(r"\d{2}:\d{2}(?::\d{2})?", "示例时间", str(text)))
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
        targets.append([x, y, rect.w, rect.h, "pet-" + links[action]])
    assert set(links) <= {a for _, a in panel.buttons}, (title, links)
    from _tools import gallery

    return {
        "group": group,
        "title": title,
        "note": note,
        "labels": labels,
        "targets": targets,
        "img": gallery.image(buf.getvalue()),
        "app": "pet",
    }


def read_menu(path: Path) -> tuple[str, dict, str]:
    """Decodes shared screenshots, retaining original pixels."""
    from _tools import gallery

    return gallery.read(path)


def update_menu(path: Path, images: dict) -> None:
    """Updates only this application's SDK records."""
    from _tools import gallery

    gallery.replace_sdk(path, "pet", images)


def cards() -> dict:
    """Captures real panel states using a private synthetic family."""
    provider = core.selected()
    family = home.fresh()
    # Stable synthetic identities also fix temperament and weather.
    for index, kind in enumerate(("fox", "cat", "rabbit"), 1):
        with mock.patch.object(
            home.secrets, "token_hex", return_value=f"{index:032x}"
        ):
            home.apply(family, "adopt", {"kind": kind}, 0, provider)
    uid = next(iter(family["pets"]))
    family["current"] = uid
    for pet in family["pets"].values():
        pet["policy"] = family["defaults"]
        pet["activity"] = life.describe(pet, 86400 * 8)
    state = family | {
        "storage": {},
        "job": {},
        "setup": {"problem": "", "missing": []},
        "startup": {
            "phase": "done",
            "items": {"web": "verified", "care": "verified"},
        },
        "dataError": False,
        "companion": {},
        "webClients": 1,
        "backgroundEnabled": False,
        "autoStartEnabled": False,
        "speech": {},
        "core": provider.name,
    }
    images = {}

    def add(name, title, links, view=None, **fields):
        with simulator() as panel:
            panel.status = state
            panel.goto(view or name)
            for key, value in fields.items():
                setattr(panel, key, value)
            if "page" in fields:
                panel.nav.current.page = fields["page"]
            images["pet-" + name] = _card(
                panel, group, title, "合成家园，仅演示菜单路径。", links
            )

    group = "家园与互动"
    add("home", "家园", {"menu": "menu", "games": "games", "settings": "settings"})
    menu = {
        "pets": "pets",
        "care": "care",
        "games": "games",
        "growth": "growth",
        "items": "items",
        "adopt": "adopt",
        "chat": "chat",
    }
    add("menu", "主菜单", menu | {"nav:back": "home"})
    for name, title in [
        ("pets", "伙伴"),
        ("care", "照料"),
        ("games", "八种小游戏"),
        ("growth", "成长"),
        ("items", "物品"),
        ("adopt", "领养伙伴"),
    ]:
        links = {"nav:back": "menu"}
        if name == "growth":
            links["journey"] = "journey"
        if name == "pets":
            links["rename"] = "nameEditor"
        if name == "adopt":
            links.update({"nav:prev": "adopt-2", "nav:next": "adopt-2"})
        if name == "games":
            links.update({"game:" + key: "game-" + key for key in rules.GAMES})
            links.update({"nav:next": "levels", "nav:prev": "levels"})
        add(name, title, links)
    add("levels", "游戏难度", {
        "nav:next": "games", "nav:prev": "games", "nav:back": "menu",
    }, "games", page=1)
    pages = touch_ui.Pager.total_pages(len(screen.NAME_KEYS), 12)
    keys = ["nameEditor"] + [f"nameEditor-{n}" for n in range(2, pages + 1)]
    for index, key in enumerate(keys):
        add(
            key, "伙伴改名 " + str(index + 1),
            {
                "nav:back": "pets", "kb:done": "pets",
                "nav:prev": keys[index - 1],
                "nav:next": keys[(index + 1) % pages],
            },
            "nameEditor", page=index,
            name_editor=touch_ui.CharKeyboard("改名", "小星", max_len=6),
        )
    add(
        "journey",
        "伙伴生活",
        {
            "nav:back": "growth",
            "carePlan": "carePlan",
            "tree": "tree",
            "nav:next": "journey-2",
            "nav:prev": "journey-2",
        },
    )
    add(
        "journey-2",
        "伙伴生活第2页",
        {
            "nav:back": "growth",
            "nav:next": "journey",
            "nav:prev": "journey",
            "decor": "decor",
            "destinations": "destinations",
            "previewPose": "previewPose",
            "why": "why",
            "frameMode": "home",
        },
        "journey",
        page=1,
    )
    add("decor", "家具服饰", {"nav:back": "journey-2"})
    plans = ["carePlan", "carePlan-2", "carePlan-3"]
    for index, key in enumerate(plans):
        links = {
            "nav:back": "journey", "nav:next": plans[(index + 1) % len(plans)],
            "nav:prev": plans[index - 1],
        }
        if index == 2:
            links["localPrompt"] = "localPrompt"
        title = "自动照料" + (f"第{index + 1}页" if index else "")
        add(key, title, links, "carePlan", page=index)
    add("localPrompt", "在场陪伴", {"nav:back": "carePlan-3"})
    for name, title in (
        ("tree", "谱系"),
        ("destinations", "旅行目的地"),
    ):
        add(name, title, {"nav:back": "journey"})
    add("previewPose", "动作预览", {"nav:back": "journey-2"})
    family["pets"][uid]["activity"]["reason"] = "精力充足 去探索"
    family["pets"][uid]["pose"] = 15
    add("why", "行动原因", {"nav:back": "journey-2"})
    add("archives", "备份与恢复", {"nav:back": "maintenance"})
    add(
        "adopt-2",
        "领养伙伴 · 2/2",
        {"nav:prev": "adopt", "nav:next": "adopt", "nav:back": "menu"},
        "adopt",
        page=1,
    )
    for key, label in rules.GAMES.items():
        session = games.start(key, 0, "touch")
        session["target"] = 4
        if key in ("pair", "bubble"):
            session["deck"] = ["桃", "梅", "梨", "桃", "梅", "梨"]
        if key == "puzzle":
            session["deck"] = [1, 2, 3, 4, 0, 5]
        state["game"] = games.view(session, 2)
        add(
            "game-" + key,
            label,
            {"nav:back": "games", "stopGame": "games"},
            "games",
        )
    state["game"] = {}
    for page, key in enumerate(("chat", "chat-2")):
        other = "chat" if page else "chat-2"
        add(key, "文字陪伴" + ("第2页" if page else ""), {
            "memories": "response", "soundCard": "soundCard",
            "nav:prev": other, "nav:next": other, "nav:back": "menu",
        }, "chat", page=page)
    add("soundCard", "独立声卡授权指引", {"nav:back": "chat"})
    add("response", "本宠记忆", {"nav:back": "chat"}, lines=["喜欢散步"])
    group = "设置与维护"
    add(
        "settings",
        "Pet · 设置",
        {
            "set:runtime": "runtime",
            "set:web": "web",
            "set:storage": "storage",
            "set:startup": "setup",
            "set:features": "features",
            "set:maintenance": "maintenance",
            "set:quit": "quit",
            "nav:back": "home",
        },
    )
    add(
        "features",
        "功能设置",
        {
            "policy": "policy",
            "chat": "chat",
            "archives": "archives",
            "nav:back": "settings",
        },
    )
    add(
        "maintenance",
        "应用维护",
        {
            "archives": "archives",
            "uninstall": "uninstall",
            "nav:back": "settings",
        },
    )
    add(
        "quit",
        "完全退出确认",
        {"nav:back": "settings", "confirm": "home"},
        "confirm",
        confirm=(
            "确认完全退出",
            "quit",
            ["保存家园并记录离开时间", "撤销临时授权并释放资源"],
            None,
        ),
    )
    for scope, prefix, title in [
        (0, "", "单宠覆盖"),
        (1, "default-", "家园默认"),
    ]:
        policy = prefix + "policy"
        actions = {
            "scope": "policy" if scope else "default-policy",
            "nav:back": "features",
        }
        for field, key, label in (
            ("manual", "switches", "手动"),
            ("auto", "auto", "自主"),
            ("needs", "needs", "需求"),
        ):
            name = prefix + key
            actions[field] = name
            add(
                name,
                title + " · " + label,
                {"nav:back": policy},
                "switches",
                scope=scope,
                group=field,
            )
        add(policy, "行为开关 · " + title, actions, "policy", scope=scope)
    add("runtime", "运行设置", {"nav:back": "settings"})
    add("storage", "存储日志", {"nav:back": "settings", "clearLogs": "clear"})
    add(
        "clear",
        "确认清日志",
        {"nav:back": "storage", "confirm": "storage"},
        "confirm",
        confirm=("永久清空日志", "clearLogs", ["清空诊断日志并保留家园"], None),
    )
    access = web_access.Access("pet-go")
    access.ready = True
    access.active = access.default
    state.update(
        webAccess=access.state(),
        urls=["https://IP:19376/"],
        port=443,
        shortcut="/pet/",
    )
    add("web", "网页访问", {"nav:back": "settings", "port:open": "webport"})
    add(
        "webport",
        "网页端口",
        {"port:返": "web"},
        port_editor=port_editor.Editor(state),
    )
    add(
        "setup",
        "启动检查与依赖",
        {
            "nav:back": "settings",
            "review": "review",
            "startupRecheck": "setup",
            "startupDetail": "setup",
        },
    )
    state["job"] = dict(
        stage="review",
        plan=dict(
            download=512 << 10,
            expanded=2 << 20,
            packages=[
                dict(
                    name="python3-tornado",
                    direct=True,
                    origin="示例源",
                    version="示例版本",
                    download=512 << 10,
                    expanded=2 << 20,
                )
            ],
        ),
    )
    add(
        "review",
        "补装预演",
        {
            "nav:prev": "package",
            "nav:next": "package",
            "cancel": "setup",
        },
        "setup",
    )
    with simulator() as panel:
        panel.status = state
        panel.goto("setup")
        panel.review_gate.visit(0, 2)
        panel.review_gate.visit(1, 2)
        panel.page = panel.nav.current.page = 1
        images["pet-package"] = _card(
            panel,
            group,
            "软件包信息",
            "底部固定循环翻页，审查完所有页后独立显示确认操作。",
            {
                "nav:prev": "review",
                "nav:next": "review",
                "cancel": "setup",
            },
        )
    state["job"] = {}
    group = "卸载"
    add(
        "uninstall",
        "卸载选择",
        {"keep": "keep", "purge": "purge", "nav:back": "maintenance"},
    )
    for key, title, target in [
        ("keep", "保留配置并卸载", "removed"),
        ("purge", "删除配置并卸载", "erase"),
        ("erase", "再次确认删除配置", "removed"),
    ]:
        add(
            key,
            title,
            {"nav:back": "uninstall", "confirm": target},
            "confirm",
            confirm=(title, key, [title], None),
        )
    add(
        "removed",
        "卸载中，成功后自动退出",
        {},
        "uninstall",
        busy=True,
        sent={"op": "remove"},
    )
    return images


if __name__ == "__main__":
    docs = Path(__file__).resolve().parents[2] / "docs" / "screenshots"
    images = cards()
    update_menu(docs / "touchscreen-menus.html", images)
    print(
        len(images),
        "screens,",
        sum(len(v["targets"]) for v in images.values()),
        "targets",
    )
