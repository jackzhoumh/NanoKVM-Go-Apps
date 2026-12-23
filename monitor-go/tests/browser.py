"""Offline rendering and HTTPS integration; never connects to a real device."""

import asyncio
import sys
import math
import os
import tempfile
from pathlib import Path
from unittest.mock import AsyncMock

from monitor import info, network, rules, server, store, web
from playwright.async_api import async_playwright
from tornado.httpserver import HTTPServer
from tornado.netutil import bind_sockets

DOC = Path(__file__).resolve().parents[2] / "docs/monitor-go"


def example(root):
    data = root / "data"
    history = root / "history"
    data.mkdir()
    history.mkdir()
    board = store.Board(data, history, key=os.urandom(32))
    control = server.Control(board)
    control.running = True
    for idx, (key, name, kind) in enumerate(
        [
            ("local", "NanoKVM Go+", "local"),
            ("a" * 12, "工作站", "windows"),
            ("b" * 12, "开发板", "linux"),
            ("c" * 12, "测试手机", "android"),
        ]
    ):
        board.config["devices"][key] = rules.DEFAULT | {
            "name": name,
            "platform": kind,
            "mode": "browser" if idx else "local",
        }
        meta = {
            "device": key,
            "name": name,
            "source": ["local", "ssh", "prometheus", "adb"][idx],
            "quality": "ok",
            "durationMs": 12,
            "timeMs": 1000,
        }
        board.accept(
            meta
            | {
                "kind": "inventory",
                "hardware": {
                    "CPU": {"型号": "Cortex-A53", "核心": 2},
                    "系统": {"内核": "Linux", "版本": "Debian"},
                    "USB": {"状态": "已连接"},
                },
            }
        )
        for n in range(120):
            cpu = (
                36
                + 8 * math.sin(n / 5)
                + 5 * math.cos(n / 2)
                + 3 * math.sin(n * 5)
                + idx * 13
                + max(0, 26 - 11 * abs(n - 84))
            )
            ram = 55 + idx * 7 + 3 * math.sin(n / 17) + math.cos(n / 4)
            v = [
                cpu,
                ram,
                27 + idx * 4 + n / 200,
                None,
                cpu * 0.72,
                42 + idx * 5 + cpu * 0.08,
                64000 * cpu,
                65536 * (ram - 30),
                1320 * ram,
                3500 * cpu,
            ]
            board.accept(
                meta
                | {
                    "kind": "sample",
                    "timeMs": (n + 1) * 1000,
                    "lastSuccessMs": (n + 1) * 1000,
                    "missedSamples": 0,
                    "failedSamples": 0,
                    "intervalMs": 1000,
                    "metrics": dict(zip(rules.TOP, v, strict=True)),
                }
            )
        board.accept(
            meta
            | {
                "kind": "process",
                "timeMs": 120000,
                "rows": [
                    {
                        "name": "render",
                        "pid": 12,
                        "cpuPct": 1.5,
                        "rssBytes": 8388608,
                    }
                ],
            }
        )
    board.config["physical"] = "a" * 12
    return control


async def test():
    with (
        tempfile.TemporaryDirectory() as tmp,
        __import__("unittest").mock.patch(
            "monitor.records.now", return_value=120000
        ),
    ):
        root = Path(tmp)
        c = example(root)
        ctx = web.Context(c)
        ctx.allowed = AsyncMock(return_value=True)
        sockets = bind_sockets(0, info.LOOPBACK)
        host = info.LOOPBACK + ":" + str(sockets[0].getsockname()[1])
        url = "https://" + host
        ctx.hosts.add(host)
        secure, _ = network.tls(root, [info.LOOPBACK])
        app = HTTPServer(web.application(ctx), ssl_options=secure)
        app.add_sockets(sockets)
        errors = []
        try:
            async with async_playwright() as pw:
                chrome = await pw.chromium.launch(
                    headless=True, executable_path=os.getenv("MONITOR_CHROMIUM")
                )
                context = await chrome.new_context(ignore_https_errors=True)
                ctx.allowed.return_value = False
                headers = {"Origin": url, "X-Monitor": "1"}
                reply = await context.request.post(
                    url + "/api/v1/state", headers=headers, data={}
                )
                assert reply.status == 401
                figures = "--figures" in sys.argv
                if figures:
                    from _tools import gallery

                    shots = gallery.WebShots("monitor-go")
                    gate = await context.new_page()
                    await gate.goto(url)
                    await gate.locator("#notice a").wait_for(timeout=5000)
                    await shots.pair(gate, "web-login", "等待原厂登录")
                    await gate.close()
                ctx.allowed.return_value = True
                reply = await context.request.post(
                    url + "/api/v1/state",
                    headers={"Origin": "https://example.org", "X-Monitor": "1"},
                    data={},
                )
                assert reply.status == 403
                reply = await context.request.post(
                    url + "/api/v1/setup", headers=headers, data={}
                )
                assert reply.status == 400
                page = await context.new_page()
                page.set_default_timeout(6000)
                page.on("pageerror", lambda exc: errors.append(str(exc)))
                await page.add_init_script(
                    """Date.prototype.toLocaleString=function(){return '模拟采样 · 第 '+Math.floor(this.getTime()/1000)+' 秒'};"""
                )
                await page.goto(url)
                await page.wait_for_load_state("networkidle")
                if errors:
                    raise AssertionError(errors)
                await page.locator(".chart canvas").first.wait_for()
                await (
                    page.locator("#sampleStatus")
                    .filter(has_text="最近成功")
                    .wait_for()
                )
                await page.locator("#compare").select_option("a" * 12)

                async def capture(name, title, selector):
                    if figures:
                        await shots.pair(
                            page, "web-" + name, title, selector, height=1040
                        )

                for w, h, k in ((1328, 864, "desktop"), (390, 860, "mobile")):
                    await page.set_viewport_size({"width": w, "height": h})
                    await (
                        page.locator(".chart em")
                        .first.filter(has_text="%")
                        .wait_for()
                    )
                    await page.wait_for_timeout(260)
                    assert await page.evaluate(
                        "document.documentElement.scrollWidth <= innerWidth"
                    )
                    if figures:
                        shots.add(
                            "web-" + k,
                            await page.screenshot(animations="disabled"),
                            pair="web-desktop",
                            narrow=k == "mobile",
                        )
                if figures:

                    async def mask_free(tab):
                        await tab.locator("#storageBox [data-free]").evaluate(
                            "e=>e.textContent='容量示例'"
                        )

                    await page.click("#settingsBtn")
                    await page.click('[data-settings-tab="storage"]')
                    await shots.pair(
                        page,
                        "web-storage",
                        "监控记录和日志用量",
                        "#storageBox",
                        mask=mask_free,
                    )
                    await page.keyboard.press("Escape")
                await page.click('[data-tab="history"]')
                timer = await c.schedule.countdown(20)
                await c.schedule.finish(timer, "failed", "empty")
                c.notify()
                await page.click(".timer-status button")
                await (
                    page.locator("#calendar [data-log] span")
                    .filter(has_text="没有有效数据")
                    .wait_for()
                )
                await page.click("#calendar [data-ack]")
                await page.locator(".timer-status").wait_for(state="hidden")
                assert not c.schedule.state()["unreadFailures"]
                await page.click("#calendar [data-results] summary")
                await page.click("#calendar > summary")
                await page.click("#calendar > summary")
                await page.locator('#calendar [name="repeat"]').select_option(
                    "weekly"
                )
                await page.click('#calendar [type="submit"]')
                await page.get_by_text("取消预约", exact=True).wait_for()
                await (
                    page.locator("#calendar [data-list] span")
                    .filter(has_text="每周")
                    .wait_for()
                )
                assert await page.evaluate(
                    "document.documentElement.scrollWidth <= innerWidth"
                )
                await page.get_by_text("修改", exact=True).first.click()
                await page.locator('#calendar [name="repeat"]').select_option(
                    "daily"
                )
                await page.click('#calendar [type="submit"]')
                await (
                    page.locator("#calendar [data-list] span")
                    .filter(has_text="每天")
                    .wait_for()
                )
                await page.get_by_text("取消预约", exact=True).click()
                await page.get_by_text("确认取消", exact=True).click()
                await page.locator("#calendar [data-list] span").wait_for(
                    state="detached"
                )
                await page.click("#calendar [data-results] summary")
                await (
                    page.locator("#calendar [data-log] strong")
                    .filter(has_text="已取消")
                    .wait_for()
                )
                await page.click("#calendar [data-results] summary")
                await page.click("#calendar > summary")
                await page.locator('[data-tab="hardware"]').click()
                await page.get_by_text("Cortex-A53").first.wait_for(
                    state="attached"
                )
                await capture("hardware", "硬件与系统清单", "#hardware")
                await page.locator('[data-tab="process"]').click()
                await page.get_by_text("render", exact=True).wait_for()
                await capture("process", "进程与资源明细", "#process")
                await page.click("#rec")
                await capture("duration", "存储监控数据和时长", "#record")
                await page.click("#duration .primary")
                await page.locator("#rec.active").wait_for()
                # Only samples collected after the switch belong to this session.
                for sample in list(c.board.status.values()):
                    await c.save(dict(sample))
                await page.click("#rec")
                await page.get_by_text("确认关闭", exact=True).click()
                await page.locator("#rec:not(.active)").wait_for()
                await page.click('[data-tab="history"]')
                await page.locator("#sessions input").first.wait_for()
                await capture("history", "记录筛选与导出", "#history")
                async with page.expect_download() as pending:
                    await page.click("#range .primary")
                download = await pending.value
                assert download.suggested_filename.endswith("jsonl.gz")
                await page.click("#play")
                await page.locator("#replay").wait_for()
                await capture("replay", "监控回放与返回实时", "#replay")
                await page.click("#return")
                await page.click("#settingsBtn")
                await capture(
                    "settings", "监控与后台设置", ".ui-settings-drawer"
                )
                initial = c.board.background
                for enabled in [False, True] if initial else [True]:
                    await page.click(
                        '[data-runtime-toggle="backgroundEnabled"]'
                    )
                    await page.click(".ui-confirm-dialog .ui-primary")
                    await page.locator(".ui-confirm-dialog").wait_for(
                        state="hidden"
                    )
                    assert c.board.background is enabled
                await page.click(".ui-drawer-head button")
                assert c.board.background
                await page.click("#add")
                await page.fill("#editor [name=name]", "平板")
                await page.select_option("#editor [name=platform]", "android")
                await page.select_option("#editor [name=mode]", "browser")
                await capture("device", "浏览器采集设备配置", "#device")
                await page.click("#editor .primary")
                await page.locator("#device").wait_for(state="hidden")
                await page.click("#pair")
                if figures:
                    await page.locator("#url").evaluate(
                        "e=>e.textContent='HTTPS · 设备采集入口'"
                    )
                await capture("pair", "浏览器配对入口", "#pairing")
                await page.click("#invite")
                await page.locator("#code").filter(has_text="分钟").wait_for()
                code = (await page.inner_text("#code")).split()[0]
                collector = await context.new_page()
                collector.set_default_timeout(10000)
                response = await collector.goto(url + "/report")
                assert response.status == 200
                if figures:
                    await shots.pair(
                        collector, "web-reporter", "采集端配对表单", "form"
                    )

                async def connect(value):
                    await collector.fill("input", value)
                    await collector.click("form button")
                    await (
                        collector.locator("output")
                        .filter(has_text="上次上报")
                        .wait_for()
                    )

                await connect(code)
                await collector.reload()
                await (
                    collector.locator("output")
                    .filter(has_text="上次上报")
                    .wait_for()
                )
                await page.click("#revoke")
                await (
                    collector.locator("output")
                    .filter(has_text="请重新配对")
                    .wait_for()
                )
                assert not c.browsers.live
                await page.click("#invite")
                await page.locator("#code").filter(has_text="分钟").wait_for()
                await connect((await page.inner_text("#code")).split()[0])
                await page.close()
                assert c.running and c.browsers.live
                await collector.click("#stop")
                await collector.locator("form").wait_for(state="visible")
                assert not await collector.evaluate(
                    "sessionStorage.getItem('monitorProof')"
                )
                if figures:
                    shots.save()
                await chrome.close()
                assert not errors, errors
                print("HTTPS, graphs, narrow view, settings and upload passed")
        finally:
            app.stop()
            await c.shutdown()


if __name__ == "__main__":
    asyncio.run(test())
