"""Browser timing against the real HTTPS controller and a synthetic OEM gate."""

from __future__ import annotations

import argparse
import asyncio
import base64
import hashlib
import json
import logging
import os
import secrets
import tempfile
import time
from pathlib import Path
from types import SimpleNamespace

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.twofactor.totp import TOTP
from dashboard import info, network, server, store, web
from playwright.async_api import async_playwright
from test_dashboard import change, populate
from test_updates import feed
from tornado.httpserver import HTTPServer
from tornado.netutil import bind_sockets


def elapsed(start):
    return round(1000 * (time.monotonic() - start), 3)


async def run(
    browser, base, session, ctl, otp, timebox, width, rounds, shots=None
):
    """Drive real forms on an isolated loopback service, never a real account."""
    ctx = await browser.new_context(
        locale="zh-CN", viewport={"width": width, "height": 850}
    )
    errors = []

    async def local(route):
        if route.request.url.startswith(base + "/"):
            await route.continue_()
        else:
            errors.append("unexpected external request")
            await route.abort()

    await ctx.route("**/*", local)
    await ctx.add_cookies(
        [
            dict(
                name=web.SESSION_FIELD,
                value=session,
                url=base,
                secure=True,
                httpOnly=True,
            )
        ]
    )
    page = await ctx.new_page()
    page.set_default_timeout(5000)
    page.on("pageerror", lambda e: errors.append(e.name))
    samples = []
    try:
        await page.goto(base)
        nav = page.get_by_role("navigation")
        await nav.get_by_text("路由", exact=True).click()
        await page.get_by_role("button", name="编辑", exact=True).first.click()
        assert await page.locator('[name="monthCents"]').input_value() == (
            "1000" if width == 1280 else "250.25"
        )
        value = "250.25" if width == 1280 else "1000"
        await page.locator('[name="monthCents"]').fill(value)
        await page.locator("#save").click()
        await page.locator("#verify").wait_for()
        timebox[0] += 31
        await page.locator("#verify input").fill(
            otp.generate(timebox[0]).decode()
        )
        await page.locator("#verify button.primary").click()
        await page.locator("#editor").wait_for(state="hidden")
        assert ctl.board.config["groups"]["pair"]["monthCents"] == round(
            float(value) * 100
        )
        await nav.get_by_text("API", exact=True).click()
        await page.get_by_role("button", name="签发凭据").click()
        for field in ("accountTotals", "officialReadings"):
            assert not await page.locator(f'[name="{field}"]').is_checked()
        await page.locator("#cancel").click()
        await nav.get_by_text("用量", exact=True).click()
        await page.locator('[name="groupRef"]').select_option(label="pair")
        await page.get_by_role("button", name="查询", exact=True).click()
        await page.get_by_text("该时段没有统计记录").wait_for()
        await nav.get_by_text("总览", exact=True).click()
        for _ in range(rounds):
            start = time.monotonic()
            await page.goto(base)
            await page.get_by_role("heading", name="服务总览").wait_for()
            ready = elapsed(start)
            await (
                page.get_by_role("navigation")
                .get_by_text("设置", exact=True)
                .click()
            )
            await page.get_by_role("button", name="修改", exact=True).click()
            target = page.locator('[name="backgroundEnabled"]')
            old = await target.is_checked()
            await target.click()
            await page.locator("#save").click()
            await page.locator("#verify").wait_for()
            timebox[0] += 31
            await page.locator("#verify input").fill(
                otp.generate(timebox[0]).decode()
            )
            start = time.monotonic()
            await page.locator("#verify button.primary").click()
            await page.locator("#editor").wait_for(state="hidden")
            await (
                page.locator("main")
                .get_by_text("后台关闭" if old else "后台开启", exact=False)
                .wait_for()
            )
            assert ctl.board.background != old
            written = elapsed(start)
            start = time.monotonic()
            await page.reload()
            await (
                page.locator("main")
                .get_by_text("后台关闭" if old else "后台开启", exact=False)
                .wait_for()
            )
            samples.append([ready, written, elapsed(start)])
        # A panel commit must neither apply nor discard another user's draft.
        await page.get_by_role("button", name="修改", exact=True).click()
        await page.locator('[name="historyEnabled"]').click()
        draft = await page.locator('[name="historyEnabled"]').is_checked()
        await ctl.call(
            {
                "op": "runtime",
                "autoStartEnabled": True,
                "confirmed": True,
                "revision": ctl.board.config["revision"],
            },
            True,
        )
        await page.locator("#save").click()
        await (
            page.locator("#warning").get_by_text("变更", exact=False).wait_for()
        )
        assert (
            await page.locator('[name="historyEnabled"]').is_checked()
        ) == draft
        assert ctl.board.config["historyEnabled"] != draft
        await page.locator("#cancel").click()
        await page.wait_for_load_state("networkidle")
        await page.get_by_role("heading", name="价格数据库").wait_for()
        await page.get_by_role("button", name="更新设置").click()
        assert await page.locator('[name="priceAutoUpdate"]').is_checked()
        assert await page.locator('[name="priceUpdateHours"]').input_value() == "24"
        await page.locator("#cancel").click()
        await page.get_by_label("完整价格 JSON").set_input_files(
            dict(name="prices.json", mimeType="application/json", buffer=feed())
        )
        await page.get_by_role("button", name="核对并导入价格").click()
        await page.locator("#verify").wait_for()
        assert hashlib.sha256(feed()).hexdigest() in (
            await page.locator("#verify pre").inner_text()
        )
        await page.locator("#abort").click()
        assert not ctl.updates.slots
        ctl.updates.discard()
        force = page.get_by_role("button", name="强制复检")
        if shots:
            raw = await force.locator("xpath=ancestor::section[1]").screenshot()
            shots.add(
                "startup" if width == 1280 else "startup-mobile",
                raw,
                pair="startup",
                narrow=width != 1280,
                title="启动检查与强制复检",
            )
        async with page.expect_response(
            lambda r: r.url.endswith("/command")
            and "startupRecheck" in (r.request.post_data or "")
        ) as sent:
            await force.click()
        assert (await sent.value).status == 200
        await ctl.startup.finished.wait()
        assert ctl.startup.forced and ctl.startup.phase == "done"
        await ctx.clear_cookies()
        denied = await page.request.post(
            base + "/api/v1/command",
            data={"op": "startupRecheck"},
            headers={"Origin": base, "X-Dashboard": "1"},
            ignore_https_errors=True,
        )
        assert denied.status == 401
        await page.reload()
        await page.get_by_role("heading", name="登录 AI Dashboard").wait_for()
        if errors:
            raise AssertionError(errors)
        return samples
    finally:
        await ctx.close()


async def exercise(folder: Path, rounds: int, shots=None):
    """Measure isolated application reads, writes and session revocation."""
    data, history = folder / "data", folder / "history"
    data.mkdir(mode=0o700)
    history.mkdir(mode=0o700)
    timebox = [int(time.time())]
    board = store.Board(
        data, history, secrets.token_bytes(32), clock=lambda: timebox[0]
    )
    populate(board)
    material = change(board, "enroll")["enrollment"]
    otp = TOTP(base64.b32decode(material), 6, hashes.SHA1(), 30)
    change(board, "bind", otp=otp.generate(timebox[0]).decode())
    ctl = server.Control(board)

    async def check(session):
        session.items["web"] = "verified"
        session.reasons["web"] = "manual"

    ctl.startup.runner = check
    ctl.startup.phase = "done"
    ctl.startup.items = {"web": "cached", "relay": "verified"}
    ctl.startup.reasons = {"relay": "live"}
    for key in ("core", "web", "checks"):
        ctl.startup.mark(key)
    ctx = web.Context(ctl)
    session = secrets.token_urlsafe(24)
    ctx.login = SimpleNamespace(
        check=lambda proof: secrets.compare_digest(proof, session)
    )
    sockets = bind_sockets(0, address=info.LOOPBACK)
    port = sockets[0].getsockname()[1]
    origin = info.LOOPBACK + ":" + str(port)
    base = "https://" + origin
    ctx.hosts.add(origin)
    ctl.urls = [base]
    ctl.access.active = port
    secure, _ = network.tls(data, [info.LOOPBACK])
    http = HTTPServer(web.application(ctx), ssl_options=secure)
    http.add_sockets(sockets)
    result = {}
    try:
        async with async_playwright() as pw:
            cert = x509.load_pem_x509_certificate(
                (data / "web.pem").read_bytes()
            )
            pub = cert.public_key().public_bytes(
                serialization.Encoding.DER,
                serialization.PublicFormat.SubjectPublicKeyInfo,
            )
            spki = base64.b64encode(hashlib.sha256(pub).digest()).decode()
            browser = await pw.chromium.launch(
                executable_path=os.environ.get("DASHBOARD_BROWSER"),
                args=["--ignore-certificate-errors-spki-list=" + spki],
            )
            try:
                for width in (1280, 390):
                    # Both layouts show the same initial state before the user
                    # asks for a manual inspection.
                    ctl.startup.forced = False
                    ctl.startup.items = {"web": "cached", "relay": "verified"}
                    ctl.startup.reasons = {"relay": "live"}
                    result[str(width)] = await run(
                        browser,
                        base,
                        session,
                        ctl,
                        otp,
                        timebox,
                        width,
                        rounds,
                        shots,
                    )
            finally:
                await browser.close()
    finally:
        http.stop()
        await http.close_all_connections()
        ctl.worker.shutdown()
    return result


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--smoke", action="store_true")
    parser.add_argument("--output", type=Path)
    parser.add_argument("--startup-figures", action="store_true")
    args = parser.parse_args()
    shots = None
    if args.startup_figures:
        from _tools.gallery import WebShots

        shots = WebShots("ai-dashboard")
    logging.disable(logging.CRITICAL)
    os.umask(0o077)
    with tempfile.TemporaryDirectory() as tmp:
        result = asyncio.run(
            exercise(Path(tmp), 1 if args.smoke else 30, shots)
        )
    if shots:
        shots.save()
    if args.output:
        with args.output.open("x") as stream:
            json.dump(result, stream, separators=(",", ":"))
    print("browser cycles", sum(map(len, result.values())))


if __name__ == "__main__":
    main()
