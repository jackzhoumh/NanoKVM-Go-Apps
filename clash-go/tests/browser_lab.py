"""Optional browser acceptance against only a temporary HTTPS loopback server."""

import asyncio
import logging
import os
import tempfile
from pathlib import Path
from unittest import mock

from playwright.async_api import async_playwright

import lab
from modules import engine, network, release, server
from shared import webport
from test_policy import source


async def _stale_storage(browser):
    """A late poll must not restore a cleared log count without broadcast."""
    page = await browser.new_page()
    try:
        await page.set_content('<div id="storageBox"></div>')
        await page.evaluate("window.BroadcastChannel = undefined")
        source = Path(__file__).resolve().parents[2] / "_shared/storage.js"
        await page.add_script_tag(path=source)
        text = await page.evaluate("""async () => {
          let finish;
          storageView.start(() => new Promise(resolve => { finish = resolve }));
          storageView.cleared({
            cleared: 1, freedBytes: 4096,
            storage: {logBytes: 0, logFiles: 0, logGeneration: 1}
          });
          finish({logBytes: 4096, logFiles: 1, logGeneration: 0});
          await new Promise(resolve => setTimeout(resolve, 0));
          return document.querySelector('[data-logs]').textContent;
        }""")
        assert "0 B · 0 份" in text, text
    finally:
        await page.close()


async def _exercise(page, manager):
    origin = manager.origin
    errors = []
    polls = []
    page.on("pageerror", lambda e: errors.append(type(e).__name__))
    page.on("dialog", lambda message: asyncio.create_task(message.accept()))

    async def local(route):
        if route.request.url == origin + "/api/v1/connections":
            errors.append("redundant connection request")
        if route.request.url == origin + "/api/v1/storage":
            polls.append(True)
        if not route.request.url.startswith(origin + "/"):
            errors.append("unexpected external request")
            await route.abort()
        else:
            await route.continue_()

    await page.route("**/*", local)
    await page.goto(origin, wait_until="networkidle")
    await page.locator("#code").fill(manager.access.issue())
    await page.locator("#pair button").click()
    await page.locator("#shell").wait_for()
    for field in ("autoStartEnabled", "backgroundEnabled"):
        await page.uncheck("#" + field)
        await page.wait_for_function(
            "id => !document.getElementById(id).disabled", arg=field
        )
        assert manager.app.runtime[field] is False
        await page.check("#" + field)
        await page.wait_for_function(
            "id => !document.getElementById(id).disabled", arg=field
        )
        assert manager.app.runtime[field] is True
        assert manager.app.state["bootProfile"] is None

    await page.wait_for_function(
        "document.querySelector('#storageBox [data-logs]')?.textContent.includes('份')"
    )
    assert polls
    await page.evaluate("""() => {
      Object.defineProperty(document, 'hidden', {value:true, configurable:true});
      document.dispatchEvent(new Event('visibilitychange'));
    }""")
    before = len(polls)
    await asyncio.sleep(10.5)
    assert len(polls) == before
    async with page.expect_response(origin + "/api/v1/storage"):
        await page.evaluate("""() => {
          delete document.hidden;
          document.dispatchEvent(new Event('visibilitychange'));
        }""")
    async with page.expect_response(origin + "/api/v1/storage", timeout=13000):
        await asyncio.sleep(0)
    assert len(polls) == before + 2

    async def click(text):
        await page.get_by_text(text, exact=True).first.click()

    await click("内核与诊断")
    await page.get_by_text("刷新直连统计", exact=True).wait_for()
    for removed in (
        "当前连接",
        "管理服务内存",
        "连接与命中规则",
        "下载脱敏报告",
    ):
        assert not await page.get_by_text(removed, exact=True).count()
    await click("可选加速")
    await page.get_by_text("预览设置", exact=True).wait_for()
    base = release.baseline("armhf")
    original = manager.app.ops

    def releases(action, **kwargs):
        if action == "upgrade-status":
            return {
                "active": None,
                "previous": None,
                "pending": False,
                "unverified": [],
            }
        if action == "upgrade-check":
            return base
        return original(action, **kwargs)

    with mock.patch.object(manager.app, "ops", side_effect=releases):
        await click("获取最新稳定版")
        await (
            page.locator("#review code").get_by_text(base["sha256"]).wait_for()
        )
        await click("取消")
    await click("定时版本提醒")
    await page.get_by_label("检查间隔（小时，0 关闭）").fill("6")
    await click("预览提醒设置")
    await (
        page.locator("#review")
        .get_by_text("api.github.com", exact=False)
        .wait_for()
    )
    await click("取消")
    await click("资源管理")
    await click("扩展字库与 Emoji")
    await page.get_by_label("字库 HTTPS 地址").fill(
        "https://fonts.example/extra"
    )
    await page.get_by_label("字库包 SHA-256").fill("a" * 64)
    await click("核验字体")
    await page.locator("#review code").get_by_text("a" * 64).wait_for()
    await click("取消")
    await click("订阅与规则")
    await click("添加订阅或粘贴配置")
    await page.get_by_label("来源名称").fill("验收")
    await page.get_by_label("粘贴 YAML").fill(source()["body"])
    await click("预览合并")
    await click("确认应用")
    await page.get_by_text("修订 1", exact=True).wait_for()
    await click("网络接入")
    await click("本机 · 关闭")
    await page.get_by_label("MIXED").first.fill(str(lab.free_port()))
    await click("预览接入")
    await click("确认应用")
    await page.get_by_text("修订 2", exact=True).wait_for()
    await click("节点与策略组")
    await click("选择")
    await click("确认应用")
    await page.get_by_text("修订 3", exact=True).wait_for()
    group = next(iter(manager.app.policy["labels"]))
    assert manager.app.ctrl.current(group) == "REJECT"
    await click("订阅与规则")
    await click("生效规则与启停")
    await page.get_by_text("MATCH", exact=True).first.wait_for()
    await click("内核与诊断")
    for title, check in (
        ("运行监控", "上传速率"),
        ("连接管理", "活动连接"),
        ("流量与用量", "内核流量与用量"),
        ("运行日志", "修订已提交"),
    ):
        await click(title)
        await page.get_by_text(check, exact=True).first.wait_for()
        if title == "运行监控":
            await page.locator(".uplot").first.wait_for()
    await click("总览")
    await click("外部控制与授权")
    await page.get_by_label("启用外部控制 API").check()
    await page.get_by_label("客户端 IP 或 CIDR").fill(network.LOCAL)
    # An OS-assigned ephemeral port may be reserved by the app policy.
    api_port = webport.Selection(
        manager.app.web.reserved,
        manager.app.business_ports() | manager.app.web.protected,
    ).next_free(49152)
    assert api_port is not None
    await page.get_by_label("HTTPS 端口").fill(str(api_port))
    await click("跨域设置")
    await page.locator('input[aria-label="HTTPS 来源"]').wait_for()
    await page.get_by_label("允许专用网络访问").check()
    async with page.expect_response(
        lambda r: r.url.endswith("/external/draft") and r.request.method == "POST"
    ) as submitted:
        await click("保存并审查")
    response = await submitted.value
    assert response.ok, ("draft rejected", response.status)
    await page.get_by_text("等待触屏批准", exact=False).wait_for()
    c = manager.external
    review = await c.local("review", {}, "screen")
    await c.local("approve", review, "screen")
    await click("核对批准结果")
    await click("一次性显示新密钥")
    key = await page.locator("dialog input[readonly]").input_value()
    assert c.grant.accepts(key)
    await click("取消")
    await click("外部控制与授权")
    await click("撤销授权")
    await page.get_by_text("已撤销", exact=True).first.wait_for()
    assert not c.listener and not c.grant.accepts(key)
    await click("取消")
    await page.set_viewport_size({"width": 390, "height": 844})
    for path, title in (
        ("", "总览"),
        ("sources", "订阅与规则"),
        ("groups", "节点与策略组"),
        ("network", "网络接入"),
        ("resources", "资源管理"),
        ("probes", "自动选线"),
        ("kernel", "内核与诊断"),
        ("backup", "配置与备份"),
    ):
        await page.goto(origin + "/#" + path)
        await page.locator("#title").get_by_text(title, exact=True).wait_for()
        if await page.evaluate("document.documentElement.scrollWidth") > 390:
            raise AssertionError(path)
    await page.locator("#storageBox summary:has([data-free])").click()
    await click("清空日志")
    await click("取消")
    await click("清空日志")
    await click("确认清空")
    await page.locator("output").filter(has_text="已清空").wait_for()
    assert not manager.app.logs
    await click("退出网页")
    await page.locator("#code").wait_for()
    for path in ("/panel", "/panel/", "/api/v1/panel/proxies"):
        assert (await page.request.get(origin + path)).status == 404
    if errors:
        raise AssertionError(errors)
    print(
        "HTTPS pairing, native dashboard, selector, mobile navigation and logout passed"
    )


async def main() -> None:
    """Runs the same handlers and actual test engine, with an emulated supervisor."""
    logging.getLogger("tornado.general").disabled = True
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        fixture = lab.Lab(root, os.environ["CLASH_TEST_CORE"])
        app = engine.Engine(fixture.vault, fixture.control, fixture.operations)
        link = {"address": network.LOCAL, "network": network.LOCAL + "/32"}
        manager = server.Manager(app, link, "F" * 64)
        port = lab.free_port()
        manager.origin = "https://" + network.LOCAL + ":" + str(port)
        tls = lab.certificate(root)
        await manager.external.start(tls, (root / "tls").read_bytes())
        web = server.tornado.httpserver.HTTPServer(
            server.application(manager), ssl_options=tls
        )
        web.listen(port, address=network.LOCAL)
        with mock.patch.object(
            network,
            "interfaces",
            return_value=[{**link, "device": "test", "index": 1, "usb": True}],
        ) as interfaces:
            manager.link = interfaces.return_value[0]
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
                            viewport={"width": 1180, "height": 760},
                        )
                        page.set_default_timeout(9000)
                        await _stale_storage(browser)
                        await _exercise(page, manager)
                    finally:
                        await browser.close()
            finally:
                manager.external.stop()
                web.stop()
                maintain.cancel()
                manager.pool.shutdown(wait=True)
                fixture.close()


if __name__ == "__main__":
    asyncio.run(main())
