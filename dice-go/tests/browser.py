"""Loopback-only browser acceptance with real TLS handlers and fake OEM."""

import argparse
import asyncio
import secrets
import tempfile
from contextlib import asynccontextmanager
from pathlib import Path

from dice import info, network, server, store, web
from playwright.async_api import async_playwright, expect
from shared import home, shortcut
from tornado import httpserver, netutil
from tornado import web as tw


@asynccontextmanager
async def lab():
    """Starts the real HTTP and IPC handlers on local synthetic state."""
    ip = info.LOOPBACK
    key = secrets.token_hex(16)
    with tempfile.TemporaryDirectory() as folder:
        root = Path(folder)
        for name in ("history", "data"):
            (root / name).mkdir(mode=0o700)
        board = store.Board(root / "data", root / "history")
        ctl = server.Control(board)
        ctx = web.Context(ctl)
        secure, _ = network.tls(root, [ip])
        cert = (root / "web.pem").read_text().split(
            "-----END CERTIFICATE-----"
        )[0] + "-----END CERTIFICATE-----\n"
        entry = shortcut.Shortcut(home.Layout("dice-go", root))
        entry.folder.mkdir(parents=True)
        for f, raw in entry.files.items():
            f.write_bytes(raw)

        class Account(tw.RequestHandler):
            def get(self):
                if self.request.headers.get(web.AUTH) != "Bearer " + key:
                    self.set_status(401)
                    return
                self.write(
                    {"code": 0, "data": dict.fromkeys(["username"], key)}
                )

        class Firmware(tw.StaticFileHandler):
            def set_default_headers(self):
                self.set_header(
                    "Content-Security-Policy",
                    "default-src 'self'; script-src 'self'",
                )

        sockets = netutil.bind_sockets(0, address=ip)
        port = sockets[0].getsockname()[1]
        base = f"https://{ip}:{port}"
        origin = f"https://{ip}:{web.PORT}"
        oem = httpserver.HTTPServer(
            tw.Application(
                [
                    (web.PROFILE_ROUTE, Account),
                    (
                        r"/(.*)",
                        Firmware,
                        {
                            "path": str(entry.web),
                            "default_filename": "index.html",
                        },
                    ),
                ]
            ),
            ssl_options=secure,
        )
        oem.add_sockets(sockets)
        ctx.login = web.Login(cert, port)
        ctx.hosts.add(f"{ip}:{web.PORT}")
        srv = httpserver.HTTPServer(web.application(ctx), ssl_options=secure)
        srv.listen(web.PORT, address=ip)
        address = str(root / "panel.sock")
        listener = await asyncio.start_unix_server(
            lambda r, w: server.panel(ctl, r, w), address
        )
        try:
            yield base, origin, key, ctl, address
        finally:
            listener.close()
            await listener.wait_closed()
            srv.stop()
            oem.stop()
            ctl.worker.shutdown()


async def check_background(page, ctl, address, origin):
    """Verifies the authenticated toggle, dirty draft and client handoff."""
    context = page.context
    banner = page.locator("#serviceNotice")
    await expect(banner).to_contain_text("30 秒")
    other = await context.new_page()
    await other.goto(origin + "/", wait_until="networkidle")
    await other.wait_for_selector("#link.live")
    assert len(ctl.life.pages) == 2
    await page.fill("#modifier", "9")
    await page.click("#prefs")
    await page.click('[data-runtime-toggle="autoStartEnabled"]')
    await page.click(".ui-confirm-dialog .ui-primary")
    await page.locator(".ui-confirm-dialog").wait_for(state="hidden")
    assert ctl.board.auto_start and not ctl.board.background
    background = page.locator('[data-runtime-toggle="backgroundEnabled"]')
    await background.click()
    await page.click(".ui-confirm-dialog .ui-primary")
    await expect(other.locator("#serviceNotice")).to_contain_text(
        "后台运行已开启"
    )
    state = await asyncio.to_thread(info.dispatch, address, {"op": "state"})
    assert state["backgroundEnabled"] and state["webClients"] == 2
    assert state["autoStartEnabled"]
    assert state["revision"] == "0" and state["config"]["rule"]["modifier"] == 0
    await asyncio.to_thread(
        info.dispatch,
        address,
        {
            "op": "background",
            "enabled": False,
            "backgroundRevision": state["backgroundRevision"],
            "requestId": secrets.token_hex(16),
        },
    )
    await expect(background).to_have_text("开启")
    await expect(banner).to_contain_text("30 秒")
    await page.click(".ui-drawer-head button")
    await expect(page.locator("#modifier")).to_have_value("9")
    await expect(page.locator("#save")).to_be_enabled()
    await page.click("#reset")
    await other.close()
    await page.evaluate("""() => {
      Object.defineProperty(document, 'hidden', {value:true, configurable:true});
      document.dispatchEvent(new Event('visibilitychange'));
    }""")
    for _ in range(100):
        if not ctl.life.pages:
            break
        await asyncio.sleep(0.01)
    assert 28 < ctl.life.remaining(False) <= 30
    await page.evaluate("""() => {
      delete document.hidden;
      document.dispatchEvent(new Event('visibilitychange'));
    }""")
    await page.wait_for_selector("#link.live")
    assert ctl.life.remaining(False) is None
    for peer in list(ctl.life.pages):
        peer.close(1001)
    await expect(banner).to_contain_text("重新连接")
    await page.wait_for_selector("#link.live")
    await expect(banner).to_contain_text("30 秒")
    assert not ctl.board.latest


async def check_table(page, board):
    """Use the actual socket, WebGL scene and SQLite commit in both modes."""
    await page.locator("#tableOptions summary").click()
    for source in ("icepool", "physicalLanding"):
        await page.select_option("#settlement", source)
        await page.click("#appendBatch")
        await expect(page.locator("#commitTable")).to_be_enabled(timeout=16000)
        await page.click("#appendBatch")
        await expect(page.locator("#tableProgress")).to_contain_text(
            "第 2 批已稳定", timeout=16000
        )
        await page.click("#commitTable")
        await expect(page.locator("#tableProgress")).to_be_hidden()
        assert board.latest["resultSource"] == source
        assert board.latest["usedPrecisePhysics"] == (
            source == "physicalLanding"
        )
        assert board.latest["batchId"] == 2
        assert 2 <= board.latest["total"] <= 12
    last = board.latest["roundId"]
    await page.click("#appendBatch")
    await page.click("#cancelTable")
    await expect(page.locator("#link.live")).to_be_visible()
    await expect(page.locator("#tableProgress")).to_be_hidden()
    assert not board.table and last == board.latest["roundId"]
    observer = await page.context.new_page()
    try:
        await observer.goto(page.url, wait_until="networkidle")
        await observer.wait_for_selector("#link.live")
        await page.click("#appendBatch")
        await expect(observer.locator("#tableProgress")).to_contain_text(
            "另一端控制中"
        )
        await expect(observer.locator("#roll")).to_be_disabled()
        await page.reload()
        await expect(observer.locator("#tableProgress")).to_be_hidden()
        assert board.table is None and board.latest["roundId"] == last
    finally:
        await observer.close()


async def exercise(executable: str | None, snapshots: bool) -> None:
    """Verifies direct and shortcut entry, login, rules, charts and replay."""
    async with lab() as (base, origin, key, ctl, address):
        board = ctl.board
        ctl.life.attach("panel", "panel")
        async with async_playwright() as pw:
            browser = await pw.chromium.launch(
                executable_path=executable,
                headless=True,
                args=[
                    "--use-angle=swiftshader",
                    "--enable-unsafe-swiftshader",
                ],
            )
            context = await browser.new_context(
                ignore_https_errors=True,
                viewport={"width": 1280, "height": 890},
            )
            page = await context.new_page()
            errors = []
            page.on("pageerror", lambda e: errors.append(str(e)[:100]))
            page.on(
                "dialog",
                lambda dialog: asyncio.create_task(dialog.accept()),
            )
            page.set_default_timeout(12000)
            try:
                await page.goto(
                    base + "/dice/?q=1#ignored", wait_until="commit"
                )
                await page.wait_for_url(origin + "/", wait_until="load")
                await expect(page.locator("#retry")).to_be_visible()
                await expect(page.locator("#loginWait")).to_contain_text(
                    "60 秒"
                )
                for _ in range(100):
                    if ctl.life.logins:
                        break
                    await asyncio.sleep(0.01)
                ctl.life.detach("panel")
                assert 55 < ctl.life.remaining(False) <= 60
                assert not ctl.life.pages
                assert (
                    await context.request.put(
                        origin + "/api/v1/background",
                        headers={"Origin": origin, "X-Dice": "1"},
                        data={},
                    )
                ).status == 401
                assert (
                    await context.request.get(origin + "/api/v1/state")
                ).status == 401
                await context.add_cookies(
                    [
                        {
                            "name": web.SESSION_FIELD,
                            "value": key,
                            "url": base,
                            "secure": True,
                            "httpOnly": True,
                        }
                    ]
                )
                await page.click("#retry")
                await page.wait_for_selector("#link.live")
                await check_background(page, ctl, address, origin)
                assert (
                    await context.request.put(
                        origin + "/api/v1/background", data={}
                    )
                ).status == 403
                assert (
                    await context.request.post(origin + "/api/v1/roll", data={})
                ).status == 403
                assert (
                    await context.request.post(
                        origin + "/api/v1/rounds",
                        data={},
                        headers={"Origin": origin, "X-Dice": "1"},
                    )
                ).status == 404
                await page.fill("#expression", "4d6kh3+2")
                await page.click("#shortcut button")
                await expect(page.locator("[data-key=count]")).to_have_value(
                    "4"
                )
                await page.click("#roll")
                await page.wait_for_selector("#flat svg")
                await expect(page.locator(".drop")).to_have_count(1)
                await page.click("#preset")
                await page.fill("#name", "能力值")
                await page.click("#create button")
                await page.wait_for_selector("#presets", state="hidden")
                await page.click("[data-page=analysis]")
                await page.click("#calculate")
                await page.wait_for_selector("#chart rect")
                await page.wait_for_timeout(600)
                if snapshots:
                    assert (await page.screenshot(full_page=True)).startswith(
                        b"\x89PNG"
                    )
                await page.set_viewport_size({"width": 375, "height": 812})
                await page.wait_for_timeout(250)
                if snapshots:
                    assert (await page.screenshot(full_page=True)).startswith(
                        b"\x89PNG"
                    )
                assert await page.evaluate(
                    "document.documentElement.scrollWidth<=innerWidth"
                )
                await page.click("[data-mode=web3d]")
                await page.click("#roll")
                await expect(page.locator("#notice")).to_contain_text(
                    "3D 物理演示"
                )
                assert board.latest["usedPrecisePhysics"] is False
                if snapshots:
                    await page.wait_for_timeout(520)
                    assert (await page.screenshot()).startswith(b"\x89PNG")
                for _ in range(60):
                    if board.latest.get("presentation") == "matched":
                        break
                    await asyncio.sleep(0.05)
                assert board.latest.get("presentation") == "matched"
                # Local panel event reaches the live browser over WSS.
                from dice import rules

                update = {
                    "rule": rules.parse("4dF"),
                    "presets": board.config["presets"],
                }
                await ctl.call(
                    {
                        "op": "config",
                        "requestId": secrets.token_hex(16),
                        "revision": board.revision,
                        "config": update,
                    },
                    True,
                )
                await expect(page.locator("#formula")).to_have_text("4dF")
                result = await ctl.call(
                    {
                        "op": "roll",
                        "revision": board.revision,
                        "generation": board.generation,
                        "requestId": secrets.token_hex(16),
                    },
                    True,
                )
                await expect(page.locator("#total")).to_have_text(
                    str(result["total"])
                )
                await expect(page.locator("#notice")).to_contain_text(
                    "已使用 2D"
                )
                await page.select_option("[data-key=type]", "custom")
                await page.fill("[data-key=faces]", "1:1, 2:2, 4:1")
                await page.locator(".group summary").click()
                await page.check("[data-key=explode]")
                await page.fill("[data-key=explodeTarget]", "4")
                await page.click("#roll")
                await expect(page.locator("#formula")).to_have_text("4加权!")
                await expect(page.locator("#notice")).to_contain_text(
                    "已使用 2D"
                )
                await page.click("[data-page=history]")
                await expect(page.locator("#entries .item")).to_have_count(4)
                await page.click("#clear")
                await page.click(".ui-confirm-dialog .ui-danger-solid")
                await expect(page.locator("#entries")).to_have_text("暂无记录")
                # Same-table adapter: test a previous die bumped after
                # addDice, plus natural percentile zero/zero and isolation.
                assert await page.evaluate("""async () => {
                  const {settleBatch}=await import('/tray.js');
                  const scene={
                    isRolling:()=>false, addDice:async()=>({variances:[]}),
                    getCurrentResults:()=>({
                      results:[{type:'d20', visible:18},{type:'d6',visible:5}],
                      variances:[{expected:17,visible:18}]
                    })
                  };
                  const after=await settleBatch(scene,[{sides:20,rolled:17}],
                    [{sides:6,rolled:5}],'icepool');
                  if (after.faces[0]!==18 || !after.variances.length) return false;
                  scene.roll=async d=>{if('rolled' in d[0]) throw Error()};
                  scene.getCurrentResults=()=>({
                    results:[{type:'d100',visible:0},{type:'d100',visible:0}],
                    variances:[]
                  });
                  const next=await settleBatch(scene,[],[{sides:100}],'physicalLanding');
                  return next.faces[0]===100;
                }""")
                assert board.latest is None
                await check_table(page, board)
                fallback = await browser.new_page(
                    java_script_enabled=False, ignore_https_errors=True
                )
                await fallback.goto(base + "/dice")
                await expect(fallback.locator("body")).to_contain_text("19377")
                await fallback.close()
                await context.clear_cookies()
                await page.reload(wait_until="load")
                await expect(page.locator("main")).to_be_hidden()
                assert not errors, errors
                print("Dice browser checks passed")
            except Exception:
                print(
                    "errors",
                    errors,
                    await page.locator("body").inner_text(),
                )
                raise
            finally:
                await browser.close()


if __name__ == "__main__":
    args = argparse.ArgumentParser()
    args.add_argument("--browser")
    args.add_argument("--snapshots", action="store_true")
    opts = args.parse_args()
    import logging

    logging.disable(logging.CRITICAL)
    asyncio.run(exercise(opts.browser, opts.snapshots))
