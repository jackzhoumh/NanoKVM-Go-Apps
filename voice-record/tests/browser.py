"""Optional Chromium acceptance against the synthetic loopback lab."""

import argparse
import asyncio
import base64
import hashlib
from pathlib import Path

from cryptography import x509
from cryptography.hazmat.primitives import serialization
from playwright.async_api import async_playwright, expect

from lab import Lab, wait_for


async def exercise(snapshots: bool, executable: Path | None) -> None:
    """Tests original login, live mic, background recording and UI downloads."""
    async with Lab() as lab, async_playwright() as tools:
        cert = x509.load_pem_x509_certificate(
            (lab.root / "public.crt").read_bytes()
        )
        spki = cert.public_key().public_bytes(
            serialization.Encoding.DER,
            serialization.PublicFormat.SubjectPublicKeyInfo,
        )
        pin = base64.b64encode(hashlib.sha256(spki).digest()).decode()
        browser = await tools.chromium.launch(
            executable_path=executable,
            args=[
                "--ignore-certificate-errors-spki-list=" + pin,
                "--use-fake-device-for-media-stream",
                "--use-fake-ui-for-media-stream",
            ],
        )
        try:
            context = await browser.new_context(
                viewport={"width": 1280, "height": 850},
                permissions=["microphone"],
                accept_downloads=True,
            )
            page = await context.new_page()
            failures = []
            page.on(
                "pageerror", lambda error: failures.append(type(error).__name__)
            )
            await page.goto(
                lab.url, wait_until="domcontentloaded", timeout=8000
            )
            await expect(page.locator("#login")).to_be_visible()
            async with context.expect_page() as opened:
                await page.locator("#original").click()
            original = await opened.value
            await original.wait_for_load_state()
            await original.close()
            await page.bring_to_front()
            await expect(page.locator("#studio")).to_be_visible(timeout=9000)
            timer = await lab.control.schedule.countdown(20)
            await lab.control.schedule.finish(timer, "failed", "empty")
            lab.control.notify()
            await page.click(".timer-status button")
            await (
                page.locator("#calendar [data-log] span")
                .filter(has_text="没有有效数据")
                .wait_for()
            )
            await page.click("#calendar [data-ack]")
            await page.locator(".timer-status").wait_for(state="hidden")
            assert not lab.control.schedule.state()["unreadFailures"]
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
            await page.click("#settingsBtn")
            auto = page.locator('[data-runtime-toggle="autoStartEnabled"]')
            await auto.click()
            await page.click(".ui-confirm-dialog .ui-primary")
            await wait_for(lambda: lab.control.store.run["autoStartEnabled"])
            await auto.click()
            await page.click(".ui-confirm-dialog .ui-primary")
            await wait_for(
                lambda: not lab.control.store.run["autoStartEnabled"]
            )
            assert lab.control.store.run["backgroundEnabled"]
            await page.locator(".ui-confirm-dialog").wait_for(state="hidden")
            await page.keyboard.press("Escape")
            await expect(page.locator("#recordSeconds")).to_have_value("0")
            rate = page.locator("#sampleRateHz")
            await expect(rate).to_have_value("0")
            await expect(page.locator("#rateInfo")).to_contain_text("同频直通")
            await expect(page.locator("#preview")).to_contain_text("LC fast")
            await rate.select_option("44100")
            await expect(page.locator("#rateInfo")).to_contain_text("44.1 kHz")
            await expect(
                page.locator('#secondary option[value="opus"]')
            ).to_be_disabled()
            await expect(page.locator("#preview")).to_contain_text("44.1 kHz")
            await page.locator("#format").select_option("wav")
            await wait_for(lambda: lab.control.options["format"] == "wav")
            await page.locator('[data-mode="stereo"]').click()
            await wait_for(lambda: lab.control.options["mode"] == "stereo")
            assert lab.control.options["format"] == "wav"
            await page.locator("#secondary").select_option("flac")
            await wait_for(lambda: lab.control.options["secondary"] == "flac")
            await expect(page.locator("#preview")).to_contain_text("等级 5")
            await page.locator("#micCount").select_option("3")
            await wait_for(lambda: len(lab.control.options["mics"]) == 3)
            await page.locator("#microphone").click()
            await wait_for(lambda: "mic1" in lab.control.links)
            await expect(
                page.locator("#device-mic2 option").nth(2)
            ).to_be_attached()
            await page.locator("#device-mic2").select_option(index=2)
            await page.locator("#arm-mic2").click()
            await wait_for(lambda: "mic2" in lab.control.links)
            assert (
                lab.control.links["mic1"]["owner"]
                is lab.control.links["mic2"]["owner"]
            )
            await page.locator("#record").click()
            await wait_for(
                lambda: lab.control.status()["inputs"]["mic1"]["online"]
            )
            await expect(rate).to_be_disabled()
            fixed = lab.control.live.plan
            assert fixed["sources"][-1]["width"] == 1
            guest = await browser.new_context(permissions=["microphone"])
            remote = await guest.new_page()
            await remote.goto(
                f"https://{lab.host.split(':')[0]}:{lab.oem_port}/"
            )
            await remote.goto(lab.url)
            await expect(remote.locator("#arm-mic1")).to_be_disabled()
            await remote.locator("#arm-mic3").click()
            await wait_for(
                lambda: all(
                    lab.control.status()["inputs"][slot]["online"]
                    for slot in ("mic1", "mic2", "mic3")
                )
            )
            assert (
                lab.control.links["mic3"]["owner"]
                is not lab.control.links["mic1"]["owner"]
            )
            assert fixed == lab.control.live.plan
            owner = lab.control.links["mic1"]["owner"]
            # Span both the UI (15 s) and signaling (20 s) heartbeats.
            await wait_for(lambda: lab.control.status()["ticks"] > 1100, 30)
            assert lab.control.links["mic1"]["owner"] is owner
            assert lab.calls.count("media_session_create") == 1
            assert lab.control.status()["inputs"]["mic1"]["online"]
            await expect(page.locator("#elapsed")).not_to_have_text(
                "0" * 2 + ":" + "0" * 2 + ":" + "0" * 2
            )
            if snapshots:
                assert (await page.screenshot(full_page=True)).startswith(
                    b"\x89PNG"
                )
            await page.click("#settingsBtn")
            await page.click('[data-settings-tab="storage"]')
            await page.click(".ui-clear-logs")
            await page.keyboard.press("Escape")
            await page.click(".ui-clear-logs")
            await page.click(".ui-confirm-dialog .ui-danger-solid")
            await page.locator(".ui-confirm-dialog").wait_for(state="hidden")
            await page.keyboard.press("Escape")
            await expect(page.locator("#feedback")).to_contain_text("已清空")
            assert lab.control.links["mic1"]["owner"] is owner
            assert lab.control.status()["inputs"]["mic1"]["online"]
            ident = lab.control.live.ident
            await page.close()
            await wait_for(lambda: "mic1" not in lab.control.links)
            await expect(remote.locator("#arm-mic1")).to_have_text("已保留")
            await expect(remote.locator("#arm-mic1")).to_be_disabled()
            await guest.close()
            await wait_for(lambda: not lab.control.links)
            at = lab.control.live.cursor
            await wait_for(lambda: lab.control.live.cursor > at + 20)
            page = await context.new_page()
            page.on(
                "pageerror", lambda error: failures.append(type(error).__name__)
            )
            await page.set_viewport_size({"width": 375, "height": 820})
            await page.goto(
                lab.url, wait_until="domcontentloaded", timeout=8000
            )
            await expect(page.locator("#record")).to_have_text("停止并保存")
            await expect(page.locator("#sampleRateHz")).to_have_value("44100")
            await expect(page.locator("#sampleRateHz")).to_be_disabled()
            await page.locator("#arm-mic1").click()
            await wait_for(
                lambda: lab.control.status()["inputs"]["mic1"]["online"]
            )
            assert lab.control.live.plan == fixed
            await page.locator("#record").click()
            await expect(page.locator(".entry")).to_have_count(1)
            await page.get_by_text("详情", exact=True).click()
            await expect(page.locator(".file")).to_have_count(2)
            await expect(page.locator(".details")).to_contain_text("44.1 kHz")
            assert await page.evaluate(
                "document.documentElement.scrollWidth <= innerWidth"
            )
            if snapshots:
                assert (await page.screenshot(full_page=True)).startswith(
                    b"\x89PNG"
                )
            async with page.expect_download() as download:
                await page.get_by_text("整组下载", exact=True).click()
            assert not await (await download.value).failure()
            await page.get_by_text("重命名", exact=True).click()
            await page.locator("#answer").fill("测试录音")
            await page.locator("#accept").click()
            await expect(page.locator(".title")).to_have_text("测试录音")
            await page.locator(".danger").click()
            await page.locator("#cancel").click()
            assert lab.control.store.files(ident)
            await page.locator(".danger").click()
            await page.locator("#accept").click()
            await expect(page.locator(".entry")).to_have_count(0)
            lab.enabled = False
            lab.control.refresh.set()
            await expect(page.locator("#resolve")).to_have_text("一键开启")
            await page.locator("#resolve").click()
            await wait_for(lambda: lab.control.state == "ready")
            assert lab.enabled
            # Isolate the cookie heartbeat from the storage poll, which can
            # also revoke the page before the next heartbeat is due.
            await page.evaluate("""() => {
              Object.defineProperty(document, 'hidden', {value:true});
              document.dispatchEvent(new Event('visibilitychange'));
            }""")
            async with page.expect_response(
                lambda r: r.url == lab.url + "/api/session" and r.status == 401,
                timeout=9500,
            ) as poll:
                await context.clear_cookies()
            assert (await poll.value).status == 401
            await expect(page.locator("#login")).to_be_visible(timeout=9500)
            assert not failures, failures
            print("Chromium 模拟录音与管理流程通过")
        finally:
            await browser.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--snapshots", action="store_true")
    parser.add_argument("--browser", type=Path)
    args = parser.parse_args()
    asyncio.run(exercise(args.snapshots, args.browser))
