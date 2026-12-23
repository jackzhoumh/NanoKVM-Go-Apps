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
from unittest import mock

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.twofactor.totp import TOTP
from dashboard import fees, identity, info, network, server, store, web
from playwright.async_api import async_playwright
from test_dashboard import change, populate
from test_updates import feed
from tornado.httpserver import HTTPServer
from tornado.netutil import bind_sockets


def elapsed(start):
    return round(1000 * (time.monotonic() - start), 3)


def change_group(board):
    from copy import deepcopy

    all_settings = deepcopy(board.config)
    all_settings["groups"]["pair"]["selected"] = "alpha"
    g = all_settings["groups"]["shared"]
    g.update(members=["alpha", "gamma"], auto=True, selected="alpha")
    g["bindings"] = {
        all_settings["accounts"][name]["id"]: all_settings["accounts"][name][
            "defaultModelRef"
        ]
        for name in g["members"]
    }
    board._commit(all_settings)


async def workflows(page, ctl, otp, clock, shots=None):
    """Verify business writes on a temporary controller with fake data."""
    board = ctl.board
    nav = page.get_by_role("navigation")
    form = page.locator("#editor")

    async def accept():
        await page.locator("#verify").wait_for()
        clock[0] += 31
        await page.locator("#verify input").fill(
            otp.generate(clock[0]).decode()
        )
        await page.locator("#verify button.primary").click()
        await page.locator("#verify").wait_for(state="hidden")
        await form.wait_for(state="hidden")

    await nav.get_by_text("账号", exact=True).click()
    await desktop_session(page, otp, clock, shots)
    assert not await page.get_by_role("button", name="发起授权").count()
    ref = board.config["accounts"]["alpha"]["id"]
    for before, after in (("alpha", "项目甲"), ("项目甲", "alpha")):
        owner = page.locator(".accounts tr").filter(has_text=before)
        await owner.get_by_role("button", name="编辑").click()
        await form.locator("[name=newName]").fill(after)
        await page.locator("#save").click()
        await page.locator("#verify pre").filter(has_text="涉及路由").wait_for()
        await accept()
        assert board.config["accounts"][after]["id"] == ref
        assert board.config["groups"]["pair"]["selected"] == after
        await page.locator("#operation").filter(has_text="已完成").wait_for()

    # Select an independent account, including one route requiring consent.
    owner = page.locator(".accounts tr").filter(has_text="beta")
    await owner.get_by_role("button", name="模型管理").click()
    modal = page.locator(".account-dialog[open]")
    await modal.get_by_role("button", name="添加模型").click()
    await form.locator("[name=model]").fill("o3-mini")
    await page.locator("#save").click()
    await accept()
    assert len(board.config["accounts"]["beta"]["models"]) == 2
    await owner.get_by_role("button", name="切换到此账号").click()
    await modal.locator("[name=peer]").select_option("alpha")
    await modal.locator("[name=mode]").select_option("lock")
    await modal.get_by_text("已选 1 条路由").wait_for()
    addition = modal.get_by_label("授权加入并切换")
    assert not await addition.is_checked()
    initial_width = page.viewport_size["width"]
    for px in (320, 375, initial_width):
        await page.set_viewport_size({"width": px, "height": 850})
        assert await modal.evaluate(
            "d => d.scrollWidth <= d.clientWidth && d.getBoundingClientRect().right <= innerWidth"
        )
    await addition.check()
    await modal.get_by_role("button", name="复核切换").click()
    await page.locator("#verify pre").filter(has_text="新增调用成员").wait_for()
    await accept()
    await modal.wait_for(state="hidden")
    assert all(
        not g["auto"] and g["selected"] == "beta"
        for g in board.config["groups"].values()
    )
    await nav.get_by_text("路由", exact=True).click()
    await page.get_by_role("button", name="切换账号", exact=True).first.click()
    await modal.locator("[name=mode]").select_option("prefer")
    await modal.get_by_text("已选 1 条路由").wait_for()
    await modal.get_by_role("button", name="复核切换").click()
    await accept()
    await modal.wait_for(state="hidden")
    assert board.config["groups"]["pair"]["auto"]
    assert not board.config["groups"]["shared"]["auto"]
    await nav.get_by_text("账号", exact=True).click()
    await owner.get_by_role("button", name="模型管理").click()
    await (
        modal.locator(".model-row")
        .filter(has_text="o3-mini")
        .get_by_role("button", name="移除模型")
        .click()
    )
    await accept()
    await modal.wait_for(state="hidden")
    assert len(board.config["accounts"]["beta"]["models"]) == 1
    # Return this shared controller to its original routing for the next width.
    await ctl.work(change_group, board)
    await page.reload()

    # Exercise bounds, opt-in and secret redaction. Monitoring stays off.
    await page.get_by_role("button", name="添加账号", exact=True).click()
    await form.locator("[name=target]").select_option("gemini")
    await form.locator("[name=exportApproved]").check()
    secret = secrets.token_urlsafe(20)
    project = "test-" + secrets.token_hex(4)
    alias = "demo-" + secrets.token_hex(4)
    suffix = "_".join(secrets.token_hex(3).upper() for _ in range(3))
    fields = {
        "name": alias,
        "model": "example",
        "scope": "demo",
        "project": project,
        "queryProject": project,
        "billing": secret,
        "serviceId": "-".join(secrets.token_hex(2).upper() for _ in range(3)),
        "location": "US",
        "table": project + ".demo.gcp_billing_export_v1_" + suffix,
        "maxBytes": str(1 << 40),
    }
    for key, value in fields.items():
        await form.locator(f"[name={key}]").fill(value)
    await page.locator("#save").click()
    await page.locator("#verify").wait_for()
    summary = await page.locator("#verify pre").inner_text()
    assert secret not in summary and project not in summary
    assert str(1 << 40) in summary
    await accept()
    entry = board.snapshot()["accounts"][alias]
    assert entry["exportBilling"] == {"enabled": True, "maxBytes": 1 << 40}
    assert not entry["monitor"] and not entry["callable"]
    assert secret not in json.dumps(entry) and project not in json.dumps(entry)
    await batches(page, ctl, alias, clock)

    # The browser only offers an approved identity flow. The verification
    # URL is never visited or placed in the dashboard snapshot.
    waiting = asyncio.Event()

    async def start(nonce):
        return "https://example.invalid/consent", nonce

    async def receive(handle, nonce):
        await waiting.wait()

    stub = SimpleNamespace(
        origin="example.invalid", start=start, receive=receive
    )
    with mock.patch.dict(identity.ADAPTERS, {"OpenAI": stub}):
        await page.reload()
        await page.get_by_role("button", name="发起授权").click()
        await form.locator("[name=name]").fill("trial")
        await page.locator("#save").click()
        await accept()
        await page.locator("#official").wait_for()
        assert await page.locator("#official a").get_attribute("href") == (
            "https://example.invalid/consent"
        )
        await page.locator("#official button").click()
        await page.get_by_role("button", name="取消登录").click()
        await accept()
        await page.get_by_role("button", name="取消登录").wait_for(
            state="hidden"
        )
        assert not ctl.identities.tasks
        assert "trial" not in board.config["identities"]

    # Make an outstanding previous-month entry for a retired group and
    # archive synthetic history independently of the live billing tables.
    retired = secrets.token_hex(8)
    period = fees.month(clock[0] - 32 * 86400)
    key = retired + "/" + period

    def seed():
        board.state.setdefault("charges", {})[key] = {"unknown": 800000}
        row = {
            "requestRef": secrets.token_hex(12),
            "stamp": clock[0],
            "groupRef": retired,
            "model": "sample-model",
            "outcome": "ok",
            "attempts": 1,
            "input": 2,
            "output": 1,
        }
        row["account"] = ref
        board.history.add(row)

    await ctl.work(seed)
    await page.reload()
    await nav.get_by_text("路由", exact=True).click()
    await page.get_by_role("button", name="核对未知支出").click()
    await form.locator("[name=actualMicros]").fill("0.123456")
    await form.locator("[name=verified]").check()
    await page.locator("#save").click()
    await page.locator("#verify pre").filter(has_text=period).wait_for()
    await accept()
    assert board.state["charges"][key] == {"used": 123456, "unknown": 0}
    await nav.get_by_text("用量", exact=True).click()
    for mode, label in (("account", "按账号展开"), ("model", "按模型展开")):
        await page.locator("[name=breakdown]").select_option(mode)
        await page.get_by_role("button", name="查询", exact=True).click()
        await page.get_by_role("heading", name=label).wait_for()
    assert await page.get_by_text("sample-model", exact=True).count() == 1
    for kind, label in (
        ("summary", "导出汇总 CSV"),
        ("details", "导出逐次明细 CSV"),
    ):
        async with page.expect_download() as saved:
            await page.get_by_role("button", name=label).click()
            if kind == "details":
                await accept()
        download = await saved.value
        assert download.suggested_filename == f"usage-{kind}.csv"
        csv = (await download.path()).read_text(encoding="utf-8-sig")
        assert "sample-model" in csv and ref not in csv
        await download.delete()
    await nav.get_by_text("API", exact=True).click()
    grant_ref = next(iter(board.config["grants"]))
    old = board.config["grants"][grant_ref].copy()
    await page.get_by_role("button", name="轮换", exact=True).first.click()
    await (
        page.locator("#verify pre").filter(has_text="旧凭据立即失效").wait_for()
    )
    await accept()
    await page.locator("#issued").wait_for()
    issued = await page.locator("#issued code").text_content()
    fresh = board.config["grants"][grant_ref]
    assert fresh["digest"] != old["digest"]
    assert fresh == old | {"digest": fresh["digest"]}
    assert board.authorize(issued, old["role"])[0] == grant_ref
    await page.locator("#issued button").click()
    await (
        page.locator("#issued code")
        .filter(has_text=issued)
        .wait_for(state="detached")
    )
    await audit_pages(page, ctl)


async def desktop_session(page, otp, clock, shots=None):
    """Drive a synthetic desktop over the real authenticated web handlers."""
    from dashboard import desktop
    from test_desktop import Stream

    section = page.locator('details[data-reading="desktop-session"]')
    await section.locator("summary").click()
    if shots and page.viewport_size["width"] == 1280:
        await shots.pair(page, "desktop-session", "配对电脑与会话",
                         'details[data-reading="desktop-session"]')
    sock = Stream()
    with (
        mock.patch.object(desktop, "_endpoint", return_value="wss://example.invalid/"),
        mock.patch("tornado.websocket.websocket_connect", new_callable=mock.AsyncMock,
                   return_value=sock),
    ):
        await section.locator('[name="clientAlias"]').fill("desk")
        await section.locator('[name="clientPort"]').fill("4590")
        secret = secrets.token_urlsafe(24)
        await section.locator('[name="clientKey"]').fill(secret)
        await section.get_by_text("连接官方客户端", exact=True).click()
        await page.locator("#verify").wait_for()
        clock[0] += 31
        await page.locator("#verify input").fill(otp.generate(clock[0]).decode())
        await page.locator("#verify button.primary").click()
        await section.get_by_text("查额度", exact=True).click()
        await section.get_by_text("300 分钟已用", exact=False).wait_for()
        assert secret not in await page.content()
        assert sock.identity["email"] not in await page.content()
        await section.locator("textarea").fill("hello")
        await section.get_by_text("发送到电脑", exact=True).click()
        dialog = page.locator("dialog[data-desktop]")
        await dialog.get_by_text("current", exact=True).wait_for()
        await dialog.get_by_text("关闭", exact=True).click()
        await section.get_by_text("断开", exact=True).click()
        await section.locator("textarea").wait_for(state="detached")
        assert sock.closed and sock.calls.count("turn/start") == 1
    await section.locator("summary").click()


async def batches(page, ctl, account, clock):
    """A second client must not replace the initiating client's batch."""
    started = asyncio.Event()
    release = asyncio.Event()

    async def lookup(path, job):
        assert path == "lookup"
        if job["kind"] == "export":
            started.set()
            await release.wait()
            return dict(
                status=200,
                currency="USD",
                cost=0.75,
                credits=-0.02,
                exported=clock[0],
                billedBytes=12345,
                start=clock[0] - 1,
                end=clock[0],
            )
        return {"status": 429}

    owner = page.locator(".accounts tr").filter(has_text=account)
    batch = page.locator("#batch")
    with mock.patch.object(ctl.host, "send", side_effect=lookup):
        await owner.get_by_role("button", name="刷新", exact=True).click()
        try:
            await asyncio.wait_for(started.wait(), 3)
            await batch.get_by_text("共 1", exact=False).wait_for()
            await ctl.call(dict(op="refresh", names=["alpha", "beta"]), True)
            await batch.get_by_role(
                "button", name="查看设备最新批次"
            ).wait_for()
        finally:
            release.set()
            await asyncio.gather(*ctl.batch_tasks)
    await batch.get_by_text("成功 1", exact=False).wait_for()
    await owner.get_by_text("BigQuery 导出", exact=False).first.wait_for()
    assert "0.75 USD" in await owner.inner_text()
    await batch.get_by_role("button", name="查看设备最新批次").click()
    await batch.get_by_text("失败 2", exact=False).wait_for()


async def audit_pages(page, ctl):
    """Exercise cyclic paging on a real bounded audit, including short runs."""
    while len(ctl.board.audit) < 31:
        await ctl.call(
            dict(
                op="runtime",
                confirmed=True,
                revision=ctl.board.config["revision"],
                historyEnabled=ctl.board.config["historyEnabled"],
            ),
            True,
        )
    await page.reload()
    await page.locator("#settingsBtn").click()
    await page.get_by_role("tab", name="应用维护").click()
    count = len(ctl.board.audit)
    total = (count + 29) // 30
    panel = page.locator(".audit")
    await panel.get_by_role("button", name="上一页").click()
    await panel.get_by_text(f"最近操作 {total}/{total}").wait_for()
    assert await panel.locator(".box").count() == count - 30 * (total - 1)
    await panel.get_by_role("button", name="下一页").click()
    await panel.get_by_text(f"最近操作 1/{total}").wait_for()
    assert await panel.locator(".box").count() == 30
    await panel.get_by_role("button", name="回读结果").first.click()
    await page.locator("#drawerNotice").filter(has_text="操作编号").wait_for()
    await page.locator(".ui-drawer-head button").click()


async def run(
    browser, base, session, ctl, otp, timebox, width, rounds, shots=None
):
    """Drive real forms on a local service without using a real account."""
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
            await page.locator("#settingsBtn").click()
            target = page.locator('[data-runtime-toggle="backgroundEnabled"]')
            old = ctl.board.background
            assert await target.inner_text() == ("关闭" if old else "开启")
            await target.click()
            await page.get_by_role(
                "button", name="下一步验证动态码", exact=True
            ).click()
            await page.locator("#verify").wait_for()
            timebox[0] += 31
            await page.locator("#verify input").fill(
                otp.generate(timebox[0]).decode()
            )
            start = time.monotonic()
            await page.locator("#verify button.primary").click()
            await page.locator("#verify").wait_for(state="hidden")
            await (
                page.locator('[data-runtime-toggle="backgroundEnabled"]')
                .filter(has_text="开启" if old else "关闭")
                .wait_for()
            )
            assert ctl.board.background != old
            written = elapsed(start)
            start = time.monotonic()
            await page.reload()
            await (
                page.locator("#presence")
                .filter(has_text="按需运行" if old else "后台运行")
                .wait_for()
            )
            samples.append([ready, written, elapsed(start)])
        # A panel commit must neither apply nor discard another user's draft.
        await page.locator("#settingsBtn").click()
        await page.get_by_role("tab", name="功能设置").click()
        await page.get_by_role("button", name="更新设置").click()
        hours = page.locator('[name="priceUpdateHours"]')
        assert await page.locator('[name="priceAutoUpdate"]').is_checked()
        assert await hours.input_value() == "24"
        await hours.fill("48")
        await ctl.call(
            {
                "op": "runtime",
                "priceUpdateHours": 36,
                "confirmed": True,
                "revision": ctl.board.config["revision"],
            },
            True,
        )
        await page.locator("#save").click()
        warning = page.locator("#warning")
        await warning.filter(has_text="变更").wait_for()
        diff = await page.locator("#conflict td").all_inner_texts()
        assert diff[-3:] == ["24", "48", "36"]
        assert await hours.input_value() == "48"
        assert ctl.board.config["priceUpdateHours"] == 36
        await page.locator("#cancel").click()
        await ctl.call(
            dict(
                op="runtime",
                priceUpdateHours=24,
                confirmed=True,
                revision=ctl.board.config["revision"],
            ),
            True,
        )
        await page.get_by_role("heading", name="价格数据库").wait_for()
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
        await page.get_by_role("tab", name="启动检查").click()
        force = page.get_by_role("button", name="强制复检")
        if shots:
            raw = await page.locator("#startupBox").screenshot()
            shots.add(
                "startup" if width == 1280 else "startup-mobile",
                raw,
                pair="startup",
                narrow=width != 1280,
                title="启动检查与强制复检",
            )
        async with page.expect_response(
            lambda r: (
                r.url.endswith("/command")
                and "startupRecheck" in (r.request.post_data or "")
            )
        ) as sent:
            await force.click()
        assert (await sent.value).status == 200
        await ctl.startup.finished.wait()
        assert ctl.startup.forced and ctl.startup.phase == "done"
        await page.locator(".ui-drawer-head button").click()
        await workflows(page, ctl, otp, timebox, shots)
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
