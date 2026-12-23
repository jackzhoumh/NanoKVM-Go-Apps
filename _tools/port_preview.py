"""Regenerate the two legacy SDK menu groups with synthetic web port data."""

import argparse
import io
import tempfile
from pathlib import Path
from unittest import mock

import appbase
from PIL import Image
from shared import port_editor, web_access

if __package__:
    from _tools import gallery
else:
    import gallery

DOCS = gallery.DOCS


def _card(ui, key, title, labels, targets):
    fb = ui.ctx.fb
    fb.flush()
    raw = Path(fb.device).read_bytes()
    preview = Image.frombytes("RGB", (284, 240), raw, "raw", "BGR;16")
    out = io.BytesIO()
    preview.crop((14, 0, 284, 240)).save(out, "PNG")
    voice = key.startswith("v")
    return {
        "app": "voice" if voice else "clash",
        "group": "网页与授权" if voice else "网页与节点",
        "title": title,
        "note": "点按端口设置。下次启动生效，占用顺延。仅演示跳转。",
        "labels": labels,
        "targets": [
            [box.x - 14, box.y, box.w, box.h, target] for box, target in targets
        ],
        "img": gallery.image(out.getvalue()),
    }


def _clash(ctx, prefs):
    from modules import screen

    cards = {}
    with mock.patch.object(screen, "_fetch", return_value={}):
        ui = screen.Screen(ctx)
        try:
            ui._receive("status", {})
            ui.state = dict(
                coreState="ready",
                appliedScopes=["local"],
                startup={
                    "phase": "done",
                    "items": {"core": "cached", "orjson": "deferred"},
                },
            )
            ui._home()
            ui.offset = 8
            ui._draw()
            cards["c3"] = _card(
                ui,
                "c3",
                "主菜单 · 3/3",
                [label for label, _ in ui.rows[8:]],
                [
                    (ui.buttons[i][0], k)
                    for i, k in (
                        (0, "usage"),
                        (2, "cun"),
                        (3, "cstartup"),
                        (4, "c1"),
                    )
                ],
            )
            ui._checks()
            ui._draw()
            cards["cstartup"] = _card(
                ui,
                "cstartup",
                "启动检查",
                [label for label, _ in ui.rows],
                [(ui.buttons[0][0], "c3"), (ui.buttons[-1][0], "c3")],
            )
            cards["cstartup"].update(group="管理服务", note="合成复检结果。")
            ui.state = {}
            ui._uninstall()
            ui._draw()
            cards["cun"] = _card(
                ui,
                "cun",
                "卸载应用",
                [caption for caption, _ in ui.rows],
                zip(
                    (b for b, _ in ui.buttons),
                    ("ckeep1", "cpurge1", "c1", "c1"),
                    strict=True,
                ),
            )
            ui.busy, ui.active_request = True, "uninstall"
            ui._draw()
            cards["cdone"] = _card(
                ui,
                "cdone",
                "卸载中，成功后自动退出",
                ["处理中", "退出后在原厂移除应用"],
                [],
            )
            ui.busy, ui.active_request = False, ""

            ui._confirm(
                "授权 HTTPS",
                ["usb0 kvm.example", "USB", "首选端口 19372"],
                ui._home,
            )
            ui._draw()
            cards["allow1"] = _card(
                ui,
                "allow1",
                "授权 HTTPS · 1/2",
                [caption for caption, _ in ui.rows[:4]],
                zip(
                    (b for b, _ in ui.buttons),
                    ("c1", "idle1", "allow2"),
                    strict=True,
                ),
            )
            ui.state.update(
                webAccess=prefs,
                address="https://设备IP:19372",
                fingerprint="A" * 64,
            )
            ui._web_addresses("/clash/")
            for key, title, links in (
                (
                    "pair",
                    "网页与配对 · 1/2",
                    ("port", "paircode", "cert", "c1", "pairmore"),
                ),
                (
                    "pairmore",
                    "网页与配对 · 2/2",
                    ("review", "ctrl-off", "c1", "pair"),
                ),
            ):
                ui.offset = 0 if key == "pair" else 4
                ui._draw()
                cards[key] = _card(
                    ui,
                    key,
                    title,
                    [v for v, _ in ui.rows[ui.offset : ui.offset + 4]],
                    zip((b for b, _ in ui.buttons), links, strict=True),
                )
            from modules import permissions

            cfg = permissions.defaults()
            cfg.update(
                clients=["客户端地址"], private=True, write=["select", "delay"]
            )
            for state, caption in (
                ("off", "未启用"),
                ("pending", "待批准"),
                ("on", "已开启"),
                ("expired", "授权已过期"),
                ("error", "端口冲突"),
                ("changed", "证书变化需重审"),
            ):
                ui._external(
                    dict(
                        config=cfg,
                        draft=cfg if state == "pending" else None,
                        enabled=state == "on",
                        status=caption,
                        readLabels=permissions.READ,
                        writeLabels=permissions.WRITE,
                        generation="",
                        reviewId="",
                    )
                )
                for offset in range(0, len(ui.rows), 4):
                    ui.offset = offset
                    ui._draw()
                    name = "ctrl-" + state
                    more = len(ui.rows) > 4
                    choices = []
                    for text, fn in ui.rows[offset : offset + 4]:
                        if fn:
                            choices.append(
                                {
                                    "批准外部访问": "ctrl-on",
                                    "拒绝": "ctrl-off",
                                    "紧急撤销授权": "ctrl-revoke",
                                }.get(text, "pairmore")
                            )
                    choices.append("c1")
                    if more:
                        choices.append(
                            name
                            + (
                                str(offset + 4)
                                if offset + 4 < len(ui.rows)
                                else ""
                            )
                        )
                    item = _card(
                        ui,
                        name,
                        caption + " · " + str(1 + offset // 4),
                        [v for v, _ in ui.rows[offset : offset + 4]],
                        zip((b for b, _ in ui.buttons), choices, strict=True),
                    )
                    item.update(
                        group="外部控制",
                        note="合成授权示例，操作只在图库内演示。",
                    )
                    cards[name + (str(offset) if offset else "")] = item
            ui._confirm("关闭外部控制", ["断开全部外部面板"], ui._home)
            ui._draw()
            cards["ctrl-revoke"] = _card(
                ui,
                "ctrl-revoke",
                "撤销外部控制",
                [v for v, _ in ui.rows],
                zip(
                    (b for b, _ in ui.buttons),
                    ["ctrl-off", "ctrl-on", "c1"],
                    strict=True,
                ),
            )
            cards["ctrl-revoke"].update(
                group="外部控制", note="确认后外部密钥失效。"
            )
            ui._edit_port()
            ui._draw()
            cards["port"] = _card(
                ui,
                "port",
                "网页端口",
                ["端口 19372", "首选", "默认", "返回", "保存"],
                [(ui.buttons[-3][0], "pair")],
            )
        finally:
            ui.close()
    return cards


def _voice(ctx, prefs):
    from voice import screen

    cards = {}
    ui = screen.Panel(ctx)
    ui.status.update(
        webAccess=prefs,
        startup={
            "phase": "done",
            "items": {
                "transport": "verified",
                "m4a-48000": "cached",
                "flac-48000": "deferred",
            },
        },
        urls=["https://设备IP:19375"],
        fingerprint="0123456789ABCDEF" * 4,
    )
    ui.web_task = mock.Mock()
    ui.web_task.result.return_value = "/record/"
    try:
        with mock.patch.object(ui, "_poll"):
            modes = ("vneither", "vauto", "vruntime", "vboth")
            for mask, key in enumerate(modes):
                ui.page = "runtime"
                ui.status.update(
                    autoStartEnabled=bool(mask & 1),
                    backgroundEnabled=bool(mask & 2),
                )
                with mock.patch.object(ui, "_text", wraps=ui._text) as draw:
                    ui.draw(0)
                links = dict(
                    autoStartEnabled=modes[mask ^ 1],
                    backgroundEnabled=modes[mask ^ 2],
                    settings="vsettings",
                    timers="vtimers",
                    startupRecheck=key,
                    startupDetail=key,
                )
                cards[key] = _card(
                    ui,
                    key,
                    "运行设置",
                    [call.args[2] for call in draw.call_args_list],
                    [(b, links[k]) for b, k in ui.targets if k in links],
                )
            for key, page, title, links in (
                (
                    "vun",
                    "remove",
                    "卸载应用",
                    {
                        "home": "v1",
                        "remove-keep": "vkeep",
                        "remove-purge": "vpurge",
                    },
                ),
                (
                    "vkeep",
                    "remove-keep",
                    "保留配置确认",
                    {"home": "v1", "remove-ok": "vdone"},
                ),
                (
                    "vpurge",
                    "remove-purge",
                    "删除配置确认",
                    {"home": "v1", "remove-ok": "vagain"},
                ),
                (
                    "vagain",
                    "remove-again",
                    "再次确认删除配置",
                    {"home": "v1", "remove-ok": "vdone"},
                ),
                ("vdone", "removing", "卸载中，成功后自动退出", {}),
                (
                    "vweb",
                    "web",
                    "网页管理",
                    {"home": "v1", "port:open": "vport"},
                ),
                ("vport", "webport", "网页端口", {"port:返": "vweb"}),
            ):
                ui.page = page
                ui.port_editor = port_editor.Editor(ui.status)
                with mock.patch.object(ui, "_text", wraps=ui._text) as draw:
                    ui.draw(0)
                labels = [call.args[2] for call in draw.call_args_list]
                cards[key] = _card(
                    ui,
                    key,
                    title,
                    labels,
                    [(b, links[k]) for b, k in ui.targets if k in links],
                )
    finally:
        ui.close()
    return cards


def main() -> None:
    """Preserves unrelated gallery records while replacing actual SDK frames."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("app", choices=("clash-go", "voice-record"))
    name = parser.parse_args().app
    path = DOCS / "touchscreen-menus.html"
    _, old, _ = gallery.read(path)
    access = web_access.Access(name)
    access.active = access.default
    access.ready = True
    render = _clash if name == "clash-go" else _voice
    with tempfile.NamedTemporaryFile() as tmp:
        tmp.truncate(284 * 240 * 2)
        with (
            mock.patch.object(
                appbase, "_probe_screeninfo", return_value=(284, 240, 16, 568)
            ),
            appbase.FrameBuffer(tmp.name, 0) as fb,
        ):
            cards = render(appbase.AppContext(fb, None, {}), access.state())
    for key in ("c3", "vneither", "vauto", "vruntime", "vboth"):
        if key in cards:
            old[key] = cards.pop(key) | {
                "group": old[key]["group"],
                "note": "强制复检仅重测本机能力。图库不操作设备。",
            }
    for key in ("vun", "vkeep", "vpurge", "vagain", "vdone", "cun", "cdone"):
        if key in cards:
            cards[key].update(
                group=old[key]["group"],
                note="清理成功立即退出，再到原厂 Apps 移除。仅演示跳转。",
            )
            old[key] = cards.pop(key)
    anchor = "pair" if name == "clash-go" else "vweb"
    result = {}
    for key, value in old.items():
        if key == anchor:
            result.update({k: v for k, v in cards.items() if k != "allow1"})
        elif key in {"allow1"} or key not in cards:
            result[key] = cards.get(key, value)
    assert all(
        t[-1] in result for item in result.values() for t in item["targets"]
    )
    gallery.write(path, result)


if __name__ == "__main__":
    main()
