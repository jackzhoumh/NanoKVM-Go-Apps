"""Exercise the single-page controls with synthetic samples and no proxy."""

import argparse
import asyncio
import io
import logging
import math
import os
import tempfile
import time
from pathlib import Path
from unittest import mock

import appbase
from PIL import Image
from playwright.async_api import async_playwright

from _tools import design_lab, gallery
from modules import core, network
from test_policy import source


def maintenance_cards() -> None:
    """Refreshes the real two-page SDK menu and manual selection review."""
    from modules import screen

    path = gallery.DOCS / "touchscreen-menus.html"
    cards = gallery.read(path)[1]
    with (
        tempfile.NamedTemporaryFile() as file,
        mock.patch.object(
            appbase, "_probe_screeninfo", return_value=(284, 240, 16, 568)
        ),
    ):
        file.truncate(284 * 240 * 2)
        with (
            appbase.FrameBuffer(file.name, 0) as fb,
            mock.patch.object(screen.Screen, "_request"),
        ):
            ui = screen.Screen(appbase.AppContext(fb, None, {}))

            def capture(key, targets):
                ui._draw()
                fb.flush()
                img = Image.frombytes(
                    "RGB",
                    (284, 240),
                    Path(file.name).read_bytes(),
                    "raw",
                    "BGR;16",
                )
                raw = io.BytesIO()
                img.crop((14, 0, 284, 240)).save(raw, "PNG")
                cards[key].update(
                    img=gallery.image(raw.getvalue()),
                    labels=[s for s, _ in ui.rows[ui.offset : ui.offset + 4]],
                    targets=[
                        [rect.x - 14, rect.y, rect.w, rect.h, dest]
                        for (rect, _), dest in zip(
                            ui.buttons, targets, strict=True
                        )
                    ],
                )

            try:
                ui.state = {
                    "coreVersion": "v1.19.35",
                    "coreNotice": "v1.19.36",
                    "activeRevision": 1,
                    "verifiedEntries": 8,
                    "delayProbes": {
                        "limit": 1,
                        "active": 0,
                        "reason": "unverified",
                    },
                }
                ui._maintenance()
                cards["maintenance-more"] = dict(
                    cards["maintenance"],
                    title="回退与恢复",
                    note="核对当前版本和待恢复项目。",
                )
                capture("maintenance", ["latest", "c1", "maintenance-more"])
                ui.buttons[-1][1]()
                capture(
                    "maintenance-more",
                    ["rollback", "recover", "c1", "maintenance"],
                )
                ui.rows[4][1]()
                capture("rollback", ["c1", "c1", "c1"])
                ui._members(
                    {"labels": {}},
                    {
                        "id": "sample",
                        "kind": "select",
                        "members": ["NODE A", "NODE B"],
                        "now": "NODE A",
                    },
                    1,
                )
                ui.rows[1][1]()
                capture("pick", ["c1", "c1", "c1"])
            finally:
                ui.close()
    gallery.write(path, cards)


def _populate(manager):
    """Builds two fictional providers with distinct proxy groups."""
    a = manager.app
    sources = []
    for n, title in enumerate(["日常线路", "备用线路"]):
        item = source(
            title,
            """proxies:
- {name: 东区节点, type: socks5, server: east.example, port: 8080}
- {name: 西区节点, type: socks5, server: west.example, port: 8080}
proxy-groups:
- {name: 出口选择, type: select, proxies: [东区节点, 西区节点, DIRECT]}
rules: ["DOMAIN-SUFFIX,work.example,出口选择", "MATCH,出口选择"]
""",
        )
        item.update(sourceId=("%012x" % (n + 1)))
        sources.append(item)
    a.state.update(sources=sources, checks=["https://test.example/check"])
    a.policy = core.compile_state(a.state)
    for group in a.policy["config"]["proxy-groups"]:
        a.live[group["name"]] = {
            "members": group["proxies"],
            "now": group["proxies"][0],
        }
    a.maintain = lambda ticks: None
    a.ctrl.rules = lambda: []
    a.ops = lambda action, **kw: (
        {"memoryKiB": 29440} if action == "stats" else {}
    )
    for text in ("策略已提交", "测速已完成", "更新未通过", "检测已恢复"):
        a.logs.append(text)
    for i, key in enumerate(a.policy["labels"]):
        a.cache[key] = {
            "delay": 45 + i * 23,
            "expires": time.monotonic() + 180,
            "revision": 1,
        }
    tick = 0

    def sample(*args):
        nonlocal tick
        tick += 1
        return {
            "count": 5,
            "limited": False,
            "upload": tick * 16384,
            "download": tick * 125000,
            "rows": [
                {
                    "id": str(i).zfill(36),
                    "network": "tcp",
                    "inbound": "Mixed",
                    "rule": "Match",
                    "chains": ["DIRECT"],
                    "upload": i * 2048 + tick * 233,
                    "download": i * 12288 + tick * 1800,
                    "host": "work.example",
                    "rulePayload": "work.example",
                    "destinationPort": "443",
                }
                for i in range(5)
            ],
        }

    a.ctrl.connections = sample
    manager.snapshot = manager._snapshot()


async def run(publish: bool = False):
    """Checks desktop and narrow controls and optionally embeds captures."""
    async with (
        design_lab._service("clash-go") as (
            origin,
            m,
        ),
        async_playwright() as pw,
    ):
        _populate(m)
        browser = await pw.chromium.launch(
            executable_path=os.environ.get("CLASH_TEST_BROWSER")
        )
        async with browser:
            for width, height in ((1280, 890), (375, 812)):
                page = await browser.new_page(
                    ignore_https_errors=True,
                    viewport={"width": width, "height": height},
                )
                errors = []
                page.on("pageerror", lambda err: errors.append(str(err)))
                page.set_default_timeout(8000)

                async def click(text):
                    await page.get_by_text(text, exact=True).first.click()

                async def shot(key, title, selector="#view", group="管理页面"):
                    await page.mouse.move(0, 0)
                    await page.wait_for_timeout(150)
                    assert await page.evaluate(
                        "document.documentElement.scrollWidth<=innerWidth"
                    ), key
                    if not publish:
                        return
                    await page.evaluate("""()=>{
                      for(const node of document.querySelectorAll('p,code,small,span,td,bdi')){
                        if(node.childElementCount) continue;
                        if(node.textContent.includes(location.hostname)) node.textContent='HTTPS · 设备管理';
                        if(node.matches('[data-free]')) node.textContent='容量示例';
                      }
                    }""")
                    if selector == "dialog":
                        await page.set_viewport_size(
                            {"width": width, "height": 1720}
                        )
                        await page.locator("dialog").evaluate(
                            "el=>el.scrollTop=0"
                        )
                    raw = await page.locator(selector).first.screenshot(
                        animations="disabled"
                    )
                    if selector == "dialog":
                        await page.set_viewport_size(
                            {"width": width, "height": height}
                        )
                    gallery.capture(
                        "clash-go",
                        key + ("-mobile" if width == 375 else ""),
                        raw,
                        title=title,
                        layout="窄屏" if width == 375 else "桌面",
                        group=group,
                        pair=key,
                    )

                await page.goto(origin, wait_until="networkidle")
                await page.fill("#code", m.access.issue())
                await page.click("#pair button")
                await page.locator("#shell").wait_for()
                await click("外部控制与授权")
                for tab, key in (
                    ("外部控制", "api"),
                    ("跨域设置", "origins"),
                    ("读取权限", "reads"),
                    ("操作权限", "writes"),
                ):
                    await click(tab)
                    await shot(key, tab, "dialog", "外部控制 · 弹窗")
                await click("取消")
                await click("订阅与规则")
                await click("生效规则与启停")
                await page.get_by_text("MATCH", exact=True).first.wait_for()
                await shot(
                    "rules",
                    "生效规则与启停",
                    "details[open]:has(.table-scroll)",
                )
                await click("上移")
                await click("变更对照 · 脱敏摘要")
                await page.locator(".changes .added").first.wait_for()
                await shot(
                    "compare", "来源重排与差异", ".changes", "策略审查 · 弹窗"
                )
                await click("取消")
                await click("节点与策略组")
                await click("分组与批量测速")
                await shot("groups", "批量测速和节点选择")
                for caption, key in (
                    ("资源管理", "assets"),
                    ("自动选线", "probes"),
                ):
                    await click(caption)
                    await page.get_by_text(caption, exact=True).last.wait_for()
                    await shot(key, caption)
                await click("内核与诊断")
                await page.evaluate("""() => {
                    const now=Date.now();
                    window.advanceClock=()=>{window.demoSeconds=(window.demoSeconds||0)+1};
                    Date.now=()=>now+(window.demoSeconds||0)*1000;
                }""")
                await click("运行监控")
                await page.locator(".uplot").first.wait_for()
                # Deterministic time series rendered by the real page components.
                for i in range(24):
                    await page.evaluate("advanceClock()")
                    packet = m.samples.packet(m.app)
                    packet.update(
                        traffic={
                            "up": 12000 + i * 510,
                            "down": 185000 + int(45000 * math.sin(i * 0.5)),
                        },
                        memory={"inuse": (28 + i % 4) * 1024**2, "oslimit": 0},
                        sequence=4,
                    )
                    for s in list(m.streams):
                        if s.monitor:
                            await s.write_message(packet)
                    await asyncio.sleep(0.014)
                await shot("live", "内核运行监控", "#view", "运行监控")
                await page.evaluate("Date.now=()=>new Date().getTime()+24000")
                await click("连接管理")
                await page.get_by_text("详情", exact=True).first.wait_for()
                await shot("flows", "活动连接", "#view", "运行监控")
                await click("详情")
                await page.get_by_text("仅本次查看", exact=True).wait_for()
                await shot("detail", "临时展开指定连接", "#view", "运行监控")
                await click("流量与用量")
                await page.wait_for_timeout(2300)
                await shot("traffic", "按链路统计用量", "#view", "运行监控")
                await click("运行日志")
                await page.get_by_text(
                    "检测已恢复", exact=True
                ).first.wait_for()
                await shot("logs", "筛选及暂停事件", "#view", "运行监控")
                await click("总览")
                await click("外部控制与授权")
                await page.get_by_label("启用外部控制 API").check()
                await page.get_by_label("客户端 IP 或 CIDR").fill(network.LOCAL)
                await page.get_by_label("HTTPS 端口").fill("19372")
                await click("保存并审查")
                await (
                    page.locator("output")
                    .filter(has_text="端口不可用")
                    .wait_for()
                )
                await page.get_by_label("客户端 IP 或 CIDR").fill("客户端地址")
                await shot(
                    "conflict", "端口冲突提示", "dialog", "外部控制 · 异常"
                )
                await page.close()
                if errors:
                    raise AssertionError(errors)
                print("Controls passed", width)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--figures", action="store_true")
    logging.disable(logging.CRITICAL)
    figures = parser.parse_args().figures
    if figures:
        maintenance_cards()
    asyncio.run(run(figures))
