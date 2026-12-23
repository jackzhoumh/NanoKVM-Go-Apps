"""Isolated documentation runs for Clash and Voice Record.

Use the selected app's development interpreter. Only the in-tree loopback
fixtures own HTTP listeners. No firmware, host network changes or real input.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import logging
import platform
import resource
import sys
import tempfile
import time
from contextlib import asynccontextmanager, contextmanager
from importlib import metadata
from pathlib import Path
from unittest import mock

from playwright.async_api import async_playwright, expect

ROOT = Path(__file__).resolve().parents[1]


def _sample(action, count):
    elapsed = []
    cpu = time.process_time_ns()
    for _ in range(count):
        start = time.perf_counter_ns()
        action()
        elapsed.append(round((time.perf_counter_ns() - start) / 1e6, 4))
    return {
        "wallMs": elapsed,
        "cpuMs": round((time.process_time_ns() - cpu) / 1e6, 3),
        "peakRssKiB": resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,
    }


@contextmanager
def _panel(name, ctx):
    if name == "clash-go":
        from modules import screen

        with mock.patch.object(screen, "_fetch", return_value={}):
            ui = screen.Screen(ctx)
            try:
                ui._receive("status", {})
                yield ui._draw
            finally:
                ui.close()
    else:
        from voice import audio, routing, screen

        with mock.patch.object(screen.Panel, "_poll", lambda self, dt: None):
            ui = screen.Panel(ctx)
            try:
                cfg = routing.settings(audio.DEFAULTS)
                ui.status = {
                    "mcp": "ready",
                    "id": "",
                    "settings": cfg,
                    "secondsLeft": 3600,
                    "formats": list(audio.FORMATS),
                    "inputs": {"mic1": {"actual": 1}},
                    "plan": routing.plan(
                        cfg, {}, {"m4a": {1: "mono", 2: "stereo", 3: "3.0"}}
                    ),
                }

                def paint():
                    ui._home_key = None
                    ui.draw(1 / 6)

                yield paint
            finally:
                ui.close()


def _touch(name):
    import appbase

    results = {}
    for angle in (0, 90, 180, 270):
        with tempfile.NamedTemporaryFile() as tmp:
            tmp.truncate(284 * 240 * 2)
            with mock.patch.object(
                appbase, "_probe_screeninfo", return_value=(284, 240, 16, 568)
            ):
                fb = appbase.FrameBuffer(tmp.name, angle)
            with fb, _panel(name, appbase.AppContext(fb, None, {})) as paint:

                def redraw(draw=paint, display=fb):
                    draw()
                    display.flush()

                redraw()
                results[str(angle)] = _sample(redraw, 120)
    return results


def _compile():
    import lab
    from modules import policy
    from test_policy import source

    results = {}
    with tempfile.TemporaryDirectory() as folder:
        fixtures = lab.Lab(Path(folder))
        try:
            for n in (1, 4, 16):
                state = fixtures.vault.load()
                state["sources"] = [source(str(i)) for i in range(n)]

                def compile_one(cfg=state, expected=n):
                    policy_data = policy.compile_policy(cfg)
                    assert len(policy_data["labels"]) == expected
                    assert not policy_data["needsFallback"]

                compile_one()
                results[str(n)] = _sample(compile_one, 30)
        finally:
            fixtures.close()
    return results


@asynccontextmanager
async def _service(name):
    import lab

    if name == "voice-record":
        async with lab.Lab() as instance:
            yield instance.url, instance
        return
    from modules import engine, network, server
    from test_policy import source

    with tempfile.TemporaryDirectory() as folder:
        root = Path(folder)
        fixture = lab.Lab(root)
        fixture.vault.save(
            fixture.vault.load()
            | {"sources": [source("演示订阅")], "revision": 1}
        )
        app = engine.Engine(fixture.vault, fixture.control, fixture.operations)
        link = {"address": network.LOCAL, "network": network.LOCAL + "/32"}
        manager = server.Manager(app, link, "sample")
        port = lab.free_port()
        manager.origin = f"https://{network.LOCAL}:{port}"
        https = server.tornado.httpserver.HTTPServer(
            server.application(manager), ssl_options=lab.certificate(root)
        )
        https.listen(port, address=network.LOCAL)
        with mock.patch.object(network, "valid_management", return_value=True):
            task = asyncio.create_task(manager.maintain())
            try:
                yield manager.origin, manager
            finally:
                task.cancel()
                await asyncio.gather(task, return_exceptions=True)
                https.stop()
                manager.pool.shutdown()
                fixture.close()


async def _capture(page, folder, key, selector=None):
    if not folder:
        return
    await page.wait_for_timeout(250)
    if selector:
        await folder.pair(
            page, "web-" + key, "", selector, mask=_mask, height=1200
        )
    else:
        await _mask(page)
        raw = await page.screenshot(animations="disabled")
        folder.add(
            "web-" + key, raw, pair="web-desktop", narrow=key == "mobile"
        )


async def _mask(page):
    # Mask only generated fixture labels. Do not rely on injected CSS,
    # which a strict stock CSP can block.
    await page.evaluate("""()=>{
      const put=(selector,label)=>{
        for(const node of document.querySelectorAll(selector)) node.textContent=label;
      };
      put('[data-free]','容量示例');
      put('.entry .title','示例录音');
      put('.entry .meta','合成音轨 · WAV + FLAC');
      for(const node of document.querySelectorAll('.file span:first-child')){
        node.textContent='示例片段.'+node.textContent.split('.').pop();
      }
      for(const el of document.querySelectorAll('p,small,code,span')){
        if (el.childElementCount) continue;
        if(el.textContent.includes(location.origin)) el.textContent='HTTPS · 管理入口';
        if(/^[a-f0-9]{12}$/i.test(el.textContent)) el.textContent='示例来源';
      }
    }""")


async def _clash(page, folder, fixture):
    async def click(title):
        await page.get_by_text(title, exact=True).first.click()

    if fixture:
        await page.locator("#code").fill(fixture.access.issue())
        await page.locator("#pair button").click()
        await page.locator("#shell").wait_for()
        await page.get_by_text("管理订阅", exact=True).first.wait_for()
        return
    for name, title, visible in (
        ("sources", "订阅与规则", "添加订阅或粘贴配置"),
        ("network", "网络接入", "本机 · 关闭"),
        ("kernel", "内核与诊断", "刷新直连统计"),
        ("backup", "配置与备份", "WebDAV"),
    ):
        await click(title)
        await page.locator("#title").get_by_text(title, exact=True).wait_for()
        await page.get_by_text(visible, exact=False).first.wait_for()
        await _capture(page, folder, name, "#view")
        if name == "sources":
            await click(visible)
            await (
                page.locator("details[open]")
                .get_by_label("来源名称")
                .last.fill("测试规则")
            )
            await _capture(
                page,
                folder,
                "draft",
                "details[open]:has(summary:text-is('添加订阅或粘贴配置'))",
            )
            await click(visible)


async def _voice(page, folder, fixture):
    if fixture:
        await page.goto(
            f"https://{fixture.host.split(':')[0]}:{fixture.oem_port}/"
        )
        await page.goto(fixture.url, wait_until="domcontentloaded")
        await page.locator("#studio").wait_for()
        await expect(page.locator("#record")).to_be_enabled()
        return
    await page.locator("#sampleRateHz").select_option("44100")
    await expect(page.locator("#preview")).to_contain_text("44.1 kHz")
    await page.locator("#format").select_option("wav")
    await expect(page.locator("#preview")).to_contain_text(".wav")
    await page.locator("#secondary").select_option("flac")
    await expect(page.locator("#preview")).to_contain_text("等级 5")
    await _capture(page, folder, "settings", ".settings")
    if folder:
        await folder.pair(
            page,
            "web-channels",
            "声道分配与双格式输出预览",
            ".sources",
            mask=_mask,
        )
        await page.locator("#storageBox summary:has([data-free])").click()
        await folder.pair(
            page, "web-storage", "录音和日志用量", "#storageBox", mask=_mask
        )
        await page.locator("#storageBox summary:has([data-free])").click()
    await page.locator("#record").click()
    await expect(page.locator("#record")).to_have_text(
        "停止并保存", timeout=25000
    )
    await page.wait_for_timeout(1200)
    await _capture(page, folder, "recording", ".console")
    await page.locator("#record").click()
    await expect(page.locator(".entry")).to_have_count(1, timeout=15000)
    await page.get_by_text("详情", exact=True).first.click()
    await expect(page.locator(".file")).to_have_count(2)
    await _capture(page, folder, "files", ".library")
    if folder:
        await page.get_by_role("button", name="重命名").first.click()
        await page.locator("#answer").fill("示例录音")
        await folder.pair(page, "web-rename", "重命名录音", "#dialog")
        await page.locator("#cancel").click()


async def _browser(name, executable, folder):
    samples = {}
    if folder:
        if __package__:
            from _tools import gallery
        else:
            import gallery
        folder = gallery.WebShots(name)
    async with _service(name) as (origin, manager), async_playwright() as pw:
        browser = await pw.chromium.launch(
            executable_path=executable,
            headless=True,
            args=["--use-fake-device-for-media-stream"],
        )
        async with browser:
            samples["chromium"] = browser.version
            clash = name == "clash-go"
            exercise = _clash if clash else _voice
            for width, height in ((1280, 890), (375, 812)):
                batch = []
                for rep in range(3):
                    ctx = await browser.new_context(
                        viewport={"width": width, "height": height},
                        ignore_https_errors=True,
                        locale="zh-CN",
                    )
                    async with ctx:
                        page = await ctx.new_page()
                        page.set_default_timeout(12000)
                        start = time.perf_counter()
                        await page.goto(
                            origin + "/", wait_until="domcontentloaded"
                        )
                        await page.locator(
                            "#code" if clash else "#login"
                        ).wait_for()
                        gate = (time.perf_counter() - start) * 1000
                        if width == 1280 and not rep:
                            await _capture(
                                page,
                                folder,
                                "login",
                                "#pair" if clash else "#login",
                            )
                        start = time.perf_counter()
                        await exercise(page, folder, manager)
                        ready = (time.perf_counter() - start) * 1000
                        if not await page.evaluate(
                            "document.documentElement.scrollWidth<=innerWidth"
                        ):
                            raise AssertionError(
                                "Unexpected horizontal overflow"
                            )
                        batch.append(
                            {
                                "gateMs": round(gate, 2),
                                "authorizeMs": round(ready, 2),
                            }
                        )
                        if rep == 2 and width == 375:
                            await _capture(page, folder, "mobile")
                        if rep == 2 and width == 1280:
                            await _capture(page, folder, "desktop")
                            await exercise(page, folder, None)
                samples[str(width)] = batch
    if folder:
        folder.save()
    return samples


async def main():
    """Writes relative measurements and optional synthetic screenshots."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("app", choices=("clash-go", "voice-record"))
    parser.add_argument("--browser")
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--figures", action="store_true")
    args = parser.parse_args()
    root = ROOT / args.app
    sys.path[:0] = [str(ROOT / "_sdk"), str(root), str(root / "tests")]
    result = {
        "app": args.app,
        "architecture": platform.machine(),
        "python": platform.python_version(),
        "tornado": metadata.version("tornado"),
        "touch": _touch(args.app),
    }
    if args.app == "clash-go":
        result["policy"] = _compile()
    result["web"] = await _browser(
        args.app, args.browser, args.app if args.figures else None
    )
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, indent=2) + "\n")
    print(args.app, "local checks passed")


if __name__ == "__main__":
    logging.disable(logging.CRITICAL)
    asyncio.run(main())
