"""Exercise real usage controls with an isolated server and synthetic counters."""

import argparse
import asyncio
import logging
import os
import secrets
import tempfile
from pathlib import Path
from unittest import mock

from playwright.async_api import async_playwright

import lab
from modules import engine, network, server, transfer
from test_policy import source
from test_usage import counters


async def _exercise(page, manager, figures):
    errors = []
    page.on("pageerror", lambda e: errors.append(type(e).__name__))

    async def local(route):
        if route.request.url.startswith(manager.origin + "/"):
            await route.continue_()
        else:
            errors.append("unexpected external request")
            await route.abort()

    if figures:
        from _tools import gallery

        shots = gallery.WebShots("clash-go")

    async def capture(name, selector):
        if not figures:
            return
        if name in ("usage-settings", "usage-review"):
            await shots.pair(page, name, "", selector, height=1100)
            return
        frame = await page.locator(selector).screenshot(animations="disabled")
        shots.add(
            name, frame, pair="usage-desktop", narrow=name == "usage-mobile"
        )

    async def click(name):
        await page.get_by_role("button", name=name, exact=True).click()

    async def wait(text):
        await page.get_by_text(text, exact=True).first.wait_for()

    await page.route("**/*", local)
    await page.goto(manager.origin + "/#sources", wait_until="networkidle")
    await page.locator("#code").fill(manager.access.issue())
    await page.locator("#pair button").click()
    await wait("未绑定 API")
    secret = secrets.token_hex(16)
    with mock.patch.object(transfer, "request", return_value=counters()) as get:
        await click("用量设置")
        await wait("订阅用量设置")
        await capture("usage-settings", "dialog[open]")
        await page.get_by_label("用量查询 API").fill(
            "https://meter.example/members/getbwcounter.php?id=" + secret
        )
        await page.get_by_label("允许经直连查询", exact=False).check()
        assert not get.called
        await click("识别并预览")
        await wait("识别成功")
        assert secret not in await page.locator("#review").inner_text()
        await capture("usage-review", "dialog[open]")
        await click("确认保存")
        await wait("查询正常")
        await wait("125 GB")
        assert get.call_count == 1
        await page.locator("output").wait_for(state="hidden")
        await capture("usage-desktop", ".usage-section")
        await page.set_viewport_size({"width": 390, "height": 844})
        await capture("usage-mobile", ".usage-section")
        assert (
            await page.evaluate("document.documentElement.scrollWidth") <= 390
        )
        await click("用量设置")
        await page.get_by_label("更新周期（分钟）").fill("1")
        assert await page.locator("dialog[open]").evaluate(
            "el => el.scrollWidth <= el.clientWidth"
        )
        await click("预览设置")
        await click("确认保存")
        await wait("每 1 分钟")
        assert get.call_count == 1
        await page.locator(".usage-actions summary").first.click()
        edit = page.locator(".usage-actions").get_by_label("来源名称")
        await edit.fill("unsubmitted")
        get.return_value = counters(501)
        await click("立即查询")
        await wait("超出额度")
        assert await edit.input_value() == "unsubmitted"
        get.side_effect = TimeoutError(secret)
        await click("立即查询")
        await wait("查询失败")
        await wait("501 GB")
        assert secret not in await page.locator("body").inner_text()
        get.side_effect = None
        get.return_value = counters(2)
        row = next(iter(manager.app.readings.values()))
        row.due = 0
        await wait("2 GB")
        assert await edit.input_value() == "unsubmitted"
        await page.get_by_label("全局显示单位").select_option("MB")
        await click("保存单位")
        await click("确认应用")
        await wait("2000 MB")
        await click("用量设置")
        await (
            page.locator("dialog[open]")
            .get_by_label("显示单位")
            .select_option("auto")
        )
        await page.get_by_label("自动查询", exact=True).uncheck()
        await click("预览设置")
        await click("确认保存")
        await wait("2 GB")
        await wait("仅手动")
        await click("用量设置")
        await click("解除绑定")
        await click("确认保存")
        await wait("未绑定 API")
        assert get.call_count == 4
    assert not errors, errors
    if figures:
        shots.save()


async def main(figures: bool) -> None:
    """Runs browser checks and optionally renders documentation figures."""
    logging.getLogger("tornado.general").disabled = True
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        fixture = lab.Lab(root)
        item = dict(source("Just My Socks"), sourceId="aabbcc112233")
        state = fixture.vault.load()
        state.update(sources=[item], revision=1)
        fixture.vault.save(state)
        app = engine.Engine(fixture.vault, fixture.control, fixture.operations)
        link = {"address": network.LOCAL, "network": network.LOCAL + "/32"}
        manager = server.Manager(app, link, "test")
        port = lab.free_port()
        manager.origin = "https://" + network.LOCAL + ":" + str(port)
        web = server.tornado.httpserver.HTTPServer(
            server.application(manager), ssl_options=lab.certificate(root)
        )
        web.listen(port, address=network.LOCAL)
        with mock.patch.object(network, "valid_management", return_value=True):
            maintain = asyncio.create_task(manager.maintain())
            try:
                async with async_playwright() as pw:
                    browser = await pw.chromium.launch(
                        headless=True,
                        executable_path=os.getenv("CLASH_TEST_BROWSER"),
                    )
                    try:
                        page = await browser.new_page(
                            ignore_https_errors=True,
                            device_scale_factor=1.25,
                            viewport={"width": 1180, "height": 920},
                        )
                        page.set_default_timeout(9000)
                        await _exercise(page, manager, figures)
                    finally:
                        await browser.close()
            finally:
                web.stop()
                maintain.cancel()
                manager.pool.shutdown(wait=True)
                fixture.close()
    print("Subscription usage browser checks passed")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--figures", action="store_true")
    asyncio.run(main(parser.parse_args().figures))
