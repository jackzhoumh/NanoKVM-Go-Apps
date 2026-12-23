"""Exercise concurrent isolated browser sessions against loopback HTTPS."""

import asyncio
from contextlib import suppress
import logging
import os
from pathlib import Path
import tempfile
import time
from unittest import mock

from playwright.async_api import async_playwright, expect

import lab
from modules import engine, network, server


async def until(condition, seconds=10):
    async with asyncio.timeout(seconds):
        while not condition():
            await asyncio.sleep(0.05)


async def exercise(browser, manager):
    errors = []
    access = manager.access
    contexts = []
    pages = []
    sample_count = 0
    traffic = 0

    def observed(page):
        page.on("pageerror", lambda e: errors.append(str(e)[:130]))

        def socket(ws):
            def read(data):
                nonlocal traffic, sample_count
                traffic += len(data.encode() if isinstance(data, str) else data)
                if '"sample"' in str(data):
                    sample_count += 1

            ws.on("framereceived", read)

        page.on("websocket", socket)
        page.set_default_timeout(8000)

    async def new_tab(ctx):
        page = await ctx.new_page()
        observed(page)
        await page.goto(manager.origin, wait_until="networkidle")
        return page

    async def pair(n, width):
        ctx = await browser.new_context(
            ignore_https_errors=True, viewport={"width": width, "height": 840}
        )
        contexts.append(ctx)
        p = await new_tab(ctx)
        await p.locator("#browserName").fill("终端 " + str(n))
        await p.locator("#code").fill(access.issue())
        await p.locator("#pair button").click()
        await expect(p.locator("#shell")).to_be_visible()
        return p

    async def click(page, text):
        await page.get_by_role("button", name=text, exact=True).first.click()

    async def screenshot(page, name):
        folder = os.getenv("CLASH_TEST_SCREENSHOTS")
        if folder:
            await page.screenshot(path=Path(folder) / (name + ".png"))

    first = await pair(1, 1280)
    await until(lambda: len(manager.streams) == 1)
    await first.locator("#settingsBtn").click()
    await first.locator('[data-settings-tab="web"]').click()
    await first.get_by_label("空闲超时（小时）").wait_for()
    await screenshot(first, "settings")
    await first.get_by_label("空闲超时（小时）").fill("2")
    await click(first, "保存有效期")
    await until(lambda: access.db.hours() == 2)
    sid = next(iter(access.sessions))
    assert access.sessions[sid].idle == 3600
    await first.keyboard.press("Escape")
    await click(first, "退出网页")
    await first.locator("#loginNow").wait_for()
    await first.locator("#loginNow").click()
    await until(lambda: len(manager.streams) == 1)
    await expect(first.locator("#title")).to_have_text("总览")
    sids = list(access.sessions)
    assert sids[0] != sid and access.sessions[sids[0]].idle == 7200
    print("Explicit relogin and next-login timeout passed", flush=True)
    for i in range(3):
        head = first if not i else await pair(i + 1, [1280, 375, 320][i])
        tabs = [head] + list(
            await asyncio.gather(*(new_tab(contexts[i]) for _ in range(3)))
        )
        pages.append(tabs)
        await until(
            lambda: (
                len(manager.streams) == i + 1
                and sum(len(s.live()) for s in access.sessions.values())
                == 4 * (i + 1)
            )
        )
        for page in tabs:
            await expect(page.locator("#liveMode")).to_have_text("实时更新")
            assert await page.evaluate(
                "document.documentElement.scrollWidth<=innerWidth"
            )
    assert len(manager.life.pages) == 12

    async def visible(p, show):
        await p.evaluate(
            """on=>{
          Object.defineProperty(document,'hidden',{value:!on,configurable:true});
          document.dispatchEvent(new Event('visibilitychange'));
        }""",
            show,
        )

    original = access.sessions[sids[0]]
    previous = next(s for s in manager.streams if s.sid == sids[0])
    await visible(first, False)
    await until(
        lambda: (
            len(original.live()) == 3
            and previous not in manager.streams
            and len(manager.streams) == 3
        )
    )
    await visible(first, True)
    await until(lambda: len(original.live()) == 4)
    for tab in pages[0]:
        await visible(tab, False)
    await until(lambda: original.release and len(manager.streams) == 2)
    assert access.count() == 3
    for tab in pages[0]:
        await visible(tab, True)
    await until(lambda: len(original.live()) == 4 and len(manager.streams) == 3)
    print(
        "Leader transfer, all-hidden reservation and foreground resume passed",
        flush=True,
    )
    start = time.monotonic()
    cpu = time.process_time()
    sample_count = traffic = 0
    await asyncio.sleep(5.2)
    elapsed = time.monotonic() - start
    memory = next(
        line
        for line in Path("/proc/self/status").read_text().splitlines()
        if line.startswith("VmRSS:")
    )
    print(
        "12 pages, 3 streams:",
        round(elapsed, 2),
        "s",
        round((time.process_time() - cpu) / elapsed * 100, 2),
        "% CPU",
        memory,
        "bytes received",
        traffic,
        "samples",
        sample_count,
        flush=True,
    )
    assert sample_count >= 9
    extra = await new_tab(contexts[0])
    await expect(extra.locator("#modeHeading")).to_contain_text("实时页面数量")
    await click(extra, "接管此页面")
    await click(extra, "确认接管")
    await expect(extra.locator("#liveMode")).to_have_text("实时更新")
    await expect(first.locator("#liveMode")).to_have_text("手动刷新")
    await until(lambda: len(manager.streams) == 3)
    assert sum(len(s.live()) for s in access.sessions.values()) == 12
    fourth = await pair(4, 375)
    await expect(fourth.locator("#modeHeading")).to_contain_text("实时连接")
    assert await fourth.evaluate(
        "document.querySelector('#modes').scrollWidth<=document.querySelector('#modes').clientWidth"
    )
    await screenshot(fourth, "capacity")
    await click(fourth, "申请接管实时连接")
    await click(fourth, "提交接管申请")
    await until(lambda: len(access.reviews) == 1)
    req = access.pending_reviews()[0]
    assert req["kind"] == "takeover"
    await access.manage(
        "screen", "pairings/decision", dict(id=req["id"], approve=True)
    )
    await expect(fourth.locator("#liveMode")).to_have_text(
        "实时更新", timeout=8500
    )
    await expect(extra.locator("#liveMode")).to_have_text("手动刷新")
    await until(lambda: len(manager.streams) == 3)
    assert len(access.sessions) == 4
    await first.locator("#refresh").click()
    await expect(first.locator("#title")).to_have_text("总览")
    await expect(first.locator("#liveMode")).to_have_text("手动刷新")
    print(
        "Page overflow, local switch, approved cross-login transfer passed",
        flush=True,
    )
    await fourth.locator("#settingsBtn").click()
    await fourth.locator('[data-settings-tab="web"]').click()
    card = fourth.locator(".account-item").filter(has_text="终端 1")
    await card.get_by_role("button", name="申请撤销配对").click()
    await click(fourth, "提交撤销申请")
    await until(lambda: len(access.reviews) == 1)
    req = access.pending_reviews()[0]
    assert req["kind"] == "revoke"
    await access.manage(
        "screen", "pairings/decision", dict(id=req["id"], approve=True)
    )
    await expect(first.locator("#identityTitle")).to_contain_text(
        "撤销", timeout=9500
    )
    assert await first.locator("#code").is_visible()
    assert not await first.locator("#loginNow").is_visible()
    await fourth.keyboard.press("Escape")
    await click(fourth, "订阅与规则")
    await fourth.get_by_text("添加订阅或粘贴配置", exact=True).click()
    await fourth.get_by_label("来源名称").fill("未提交草稿")
    other = next(s for s in access.sessions.values() if s.name == "终端 4")
    other.activity -= other.idle + 1
    access.tick()
    await fourth.locator("#loginNow").wait_for()
    assert not await fourth.get_by_label("来源名称").count()
    await screenshot(fourth, "expired")
    await fourth.locator("#loginNow").click()
    await expect(fourth.locator("#title")).to_have_text("总览")
    active = next(s for s in access.sessions.values() if s.name == "终端 4")
    active.activity -= active.idle - 45
    await fourth.reload(wait_until="networkidle")
    await fourth.get_by_text("继续使用", exact=True).click()
    await until(lambda: time.monotonic() - active.activity < 15)
    await expect(fourth.locator("#expiry")).to_be_hidden()
    await click(fourth, "退出网页")
    await fourth.locator("#loginNow").wait_for()
    await fourth.locator("#useCode").click()
    invalid = access.issue()
    await fourth.locator("#code").fill(
        invalid[::-1]
        if invalid != invalid[::-1]
        else str((int(invalid) + 1) % 100000000).zfill(8)
    )
    await fourth.locator("#pair button").click()
    await expect(fourth.locator("#pairFeedback")).to_contain_text("错误")
    await fourth.reload(wait_until="networkidle")
    await fourth.locator("#loginNow").click()
    await expect(fourth.locator("#shell")).to_be_visible()
    await fourth.locator("#settingsBtn").click()
    await fourth.locator('[data-settings-tab="web"]').click()
    await click(fourth, "撤销自身配对")
    await click(fourth, "确认撤销配对")
    await expect(fourth.locator("#identityTitle")).to_contain_text("撤销")
    await expect(fourth.locator("#code")).to_be_visible()
    print(
        "One-minute warning, activity, rejected re-pair and self-revoke passed",
        flush=True,
    )
    assert not errors, errors
    print(
        "Revocation, manual page cleanup, draft discard and recovery passed",
        flush=True,
    )
    for ctx in contexts:
        await ctx.close()


async def main():
    logging.getLogger("tornado.general").disabled = True
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp)
        fixture = lab.Lab(path)
        app = engine.Engine(fixture.vault, fixture.control, fixture.operations)
        link = dict(
            address=network.LOCAL,
            network=network.LOCAL + "/32",
            device="test",
            index=1,
            usb=True,
        )
        manager = server.Manager(app, link, "F" * 64)
        port = lab.free_port()
        manager.origin = "https://" + network.LOCAL + ":" + str(port)
        http = server.tornado.httpserver.HTTPServer(
            server.application(manager), ssl_options=lab.certificate(path)
        )
        http.listen(port, address=network.LOCAL)
        with mock.patch.object(network, "interfaces", return_value=[link]):
            maintain = asyncio.create_task(manager.maintain())
            try:
                async with async_playwright() as pw:
                    launch = getattr(
                        pw, os.getenv("CLASH_TEST_FAMILY", "chromium")
                    )
                    browser = await launch.launch(
                        headless=True,
                        executable_path=os.getenv("CLASH_TEST_BROWSER"),
                    )
                    try:
                        await exercise(browser, manager)
                    finally:
                        await browser.close()
            finally:
                maintain.cancel()
                with suppress(asyncio.CancelledError):
                    await maintain
                http.stop()
                await http.close_all_connections()
                manager.pool.shutdown(wait=True)
                fixture.close()


if __name__ == "__main__":
    asyncio.run(main())
