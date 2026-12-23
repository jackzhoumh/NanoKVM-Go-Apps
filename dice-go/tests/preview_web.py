"""Offline gallery checks and synthetic screenshots of the real Dice web UI."""

from __future__ import annotations

import argparse
import asyncio
import logging
from pathlib import Path
from unittest import mock

from browser import lab
from dice import engine
from playwright.async_api import async_playwright, expect
from profile_web import SIZES, authorize

DOCS = Path(__file__).resolve().parents[2] / "docs" / "screenshots"


async def check_gallery(browser, menu: Path) -> None:
    """Exercises gallery navigation without access to a device or network."""
    context = await browser.new_context(offline=True)
    try:
        page = await context.new_page()
        errors = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.on(
            "request",
            lambda r: (
                errors.append("external request")
                if r.url.startswith(("http:", "https:"))
                else None
            ),
        )
        page.set_default_timeout(5000)
        await page.goto(menu.as_uri() + "#dice")
        count = await page.evaluate(
            "Object.values(data).filter(row => row.app === 'dice').length"
        )
        assert count > 0
        await expect(page.locator(".card")).to_have_count(count)
        assert await page.evaluate("""async () => {
          const images=[...document.images];
          await Promise.all(images.map(img=>img.decode()));
          return images.every(img=>img.naturalWidth===270 && img.naturalHeight===240);
        }""")
        await page.locator('[data-screen="dice-home"]').click()
        await page.click('[data-to="dice-menu"]')
        await page.click('[data-to="dice-background"]')
        await page.click('[data-to="dice-background-on"]')
        await page.click('[data-to="dice-menu"]')
        await page.click('[data-to="dice-history"]')
        await page.click('[data-to="dice-history-detail"]')
        await page.click('[data-to="dice-history"]')
        await page.click("#hint")
        await expect(page.locator("#hint")).to_have_attribute(
            "aria-pressed", "false"
        )
        await page.keyboard.press("ArrowRight")
        await expect(page.locator("#title")).to_have_text("历史明细 · 1")
        await page.keyboard.press("ArrowLeft")
        await page.click("#dismiss")
        await page.set_viewport_size({"width": 375, "height": 812})
        await page.fill("#search", "爆炸")
        await expect(page.locator('[data-screen="dice-chain"]')).to_be_visible()
        await page.click('[data-mode="uninstall"]')
        await page.click('[data-screen="dice-uninstall"]')
        for key in ("purge", "again", "purging"):
            await page.click(f'[data-to="dice-{key}"]')
        await expect(page.locator("#title")).to_have_text("删除配置卸载中")
        await page.click("#dismiss")
        for mode in (
            "clash",
            "voice",
            "overview",
            "uninstall",
            "dice",
            "monitor",
            "pet",
            "ai",
        ):
            count = await page.evaluate(
                """mode=>mode==='uninstall'?38:mode==='overview'?18:
              Object.values(data).filter(x=>x.app===mode).length""",
                mode,
            )
            await page.click(f'[data-mode="{mode}"]')
            await expect(page.locator(".card")).to_have_count(count)
            assert await page.evaluate(
                "document.documentElement.scrollWidth<=innerWidth"
            )
        assert not errors, errors
        print("Offline preview passed")
    finally:
        await context.close()


async def capture(browser) -> None:
    """Uses synthetic rolls and storage totals; never captures real credentials."""
    from _tools import gallery

    shots = gallery.WebShots("dice-go")
    async with lab() as (base, origin, key, ctl, _):
        context = await browser.new_context(
            ignore_https_errors=True,
            viewport={"width": 1280, "height": 890},
            locale="zh-CN",
        )
        page = await context.new_page()
        page.set_default_timeout(12000)
        errors = []
        page.on("pageerror", lambda error: errors.append(str(error)))

        async def save(name, selector=None):
            pair = {"mobile": "desktop", "mobile-3d": "desktop-3d"}.get(
                name, name
            )
            narrow = name.startswith("mobile")
            sizes = ["mobile" if narrow else "desktop"]
            if name not in ("mobile", "desktop"):
                sizes.append("desktop" if narrow else "mobile")
            previous = page.viewport_size
            try:
                for n, layout in enumerate(sizes):
                    if n:
                        await size(layout)
                    await page.wait_for_timeout(240)
                    target = page.locator(selector) if selector else page
                    png = await target.screenshot(
                        style="#entries .small {visibility:hidden} #alert {visibility:hidden}",
                        animations="disabled",
                    )
                    key = (
                        name if not n else pair if narrow else name + "-mobile"
                    )
                    title = (
                        "四骰取高三加二的三维主例"
                        if pair == "desktop-3d"
                        else ""
                    )
                    shots.add(
                        "web-" + key,
                        png,
                        pair="web-" + pair,
                        narrow=layout == "mobile",
                        title=title,
                    )
            finally:
                await page.set_viewport_size(previous)

        async def size(name):
            w, h = SIZES[name]
            await page.set_viewport_size({"width": w, "height": h})
            await page.evaluate("window.scrollTo(0,0)")
            await page.wait_for_timeout(160)
            assert await page.evaluate(
                "document.documentElement.scrollWidth<=innerWidth"
            )

        async def formula(value):
            await page.fill("#expression", value)
            async with page.expect_response(
                lambda r: r.url.endswith("/parse")
            ) as response:
                await page.click("#shortcut button")
            assert (await response.value).ok
            await page.wait_for_selector("#save:enabled")

        async def roll(values):
            rng = mock.Mock()
            rng.randbelow.side_effect = values
            with mock.patch.object(engine, "secrets", rng):
                async with page.expect_response(
                    lambda r: r.url.endswith("/roll")
                ) as response:
                    await page.click("#roll")
                assert (await response.value).ok
                await expect(page.locator("#roll")).to_be_enabled()
                await page.wait_for_timeout(800)

        original = ctl.board.budget.snapshot

        def sample_storage():
            return original() | {
                "freeBytes": 4096 << 20,
                "programBytes": 12 << 20,
                "programPercent": 4.6875,
                "productBytes": 3 << 20,
                "productPercent": 0.0293,
                "logBytes": 1 << 20,
                "logFiles": 1,
            }

        try:
            ctl.life.attach("preview", "panel")
            with mock.patch.object(
                ctl.board.budget, "snapshot", sample_storage
            ):
                await page.goto(origin + "/", wait_until="load")
                await expect(page.locator("#loginText")).to_contain_text(
                    "登录原厂"
                )
                await save("login", "#login")
                await authorize(context, base, key)
                await page.click("#retry")
                await page.wait_for_selector("#link.live")
                ctl.life.detach("preview")
                ctl.notify()
                await expect(page.locator("#serviceNotice")).to_contain_text(
                    "30 秒"
                )
                await formula("4d6kh3+2")
                await roll([0, 4, 3, 5])
                await expect(page.locator("#total")).to_have_text("17")
                await save("desktop")
                await page.locator("#tableOptions summary").click()
                await shots.pair(
                    page, "web-table", "同桌追加投掷与结算方式", ".felt"
                )
                await page.locator("#tableOptions summary").click()
                await save("details", ".lower")
                await page.click("#preset")
                await page.fill("#name", "四骰取高三")
                await page.click("#create button")
                await page.wait_for_selector("#presets", state="hidden")
                await page.click("#preset")
                await save("presets", "#presets")
                await page.click("#presets [data-close]")
                await page.click("[data-page=analysis]")
                await page.click("#calculate")
                await page.wait_for_selector("#chart rect")
                await save("probability", ".lower")
                await size("mobile")
                await save("mobile")
                await page.click("[data-mode=web3d]")
                await expect(page.locator("#notice")).to_contain_text(
                    "3D 物理演示", timeout=11000
                )
                await page.wait_for_timeout(550)
                await save("mobile-3d")
                await size("desktop")
                await formula("d20+2d6+1d4")
                await roll([16, 4, 2, 3])
                await expect(page.locator("#notice")).to_contain_text(
                    "3D 物理演示", timeout=11000
                )
                await page.wait_for_timeout(550)
                await save("3d", ".columns")
                await page.click("#prefs")
                await save("settings", "#preferences")
                await page.check("#background")
                await expect(page.locator("#serviceNotice")).to_contain_text(
                    "后台运行已开启"
                )
                await save("background", "#preferences")
                await page.uncheck("#background")
                await expect(page.locator("#serviceNotice")).to_contain_text(
                    "30 秒"
                )
                await page.click("#preferences [data-close]")
                await formula("2d6")
                await expect(page.locator(".group")).to_have_count(1)
                await page.select_option("[data-key=type]", "custom")
                await page.fill("[data-key=faces]", "1:1, 2:2, 4:1")
                await page.locator(".group summary").click()
                for condition, value in (
                    ("reroll", "1"),
                    ("explode", "4"),
                    ("success", "3"),
                ):
                    await page.check(f"[data-key={condition}]")
                    await page.fill(f"[data-key={condition}Target]", value)
                await save("editor", ".controls")
                await roll([0, 3, 1, 2])
                await expect(page.locator("#notice")).to_contain_text(
                    "已使用 2D"
                )
                await save("fallback", ".felt")
                await page.click("[data-page=history]")
                await expect(page.locator("#entries .item")).to_have_count(3)
                await page.locator("#entries summary").first.click()
                await save("history", ".lower")
                await page.click("#storageBox summary:has([data-free])")
                await save("storage", "#storageBox")
                assert not errors, errors
        finally:
            await context.close()
    shots.save()
    print("Dice web screenshots passed")


async def run(executable: str | None, figures: bool) -> None:
    """Always tests the standalone viewer; optionally publish directly to HTML."""
    async with async_playwright() as pw:
        browser = await pw.chromium.launch(
            executable_path=executable,
            headless=True,
            args=["--use-angle=swiftshader", "--enable-unsafe-swiftshader"],
        )
        async with browser:
            await check_gallery(browser, DOCS / "touchscreen-menus.html")
            if figures:
                await capture(browser)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--browser")
    parser.add_argument("--figures", action="store_true")
    args = parser.parse_args()
    logging.disable(logging.CRITICAL)
    asyncio.run(run(args.browser, args.figures))
