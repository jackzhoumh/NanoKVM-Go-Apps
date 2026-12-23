"""Loopback-only browser acceptance with real TLS handlers and fake OEM."""

import argparse
import asyncio
import io
import json
import logging
import secrets
import tempfile
import wave
from contextlib import asynccontextmanager
from pathlib import Path
from unittest import mock

from pet import info, network, server, speech, store, web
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
        board = store.Board(
            root / "data", root / "history", memory_key=secrets.token_bytes(32)
        )
        ctl = server.Control(board)
        ctx = web.Context(ctl)
        secure, _ = network.tls(root, [ip])
        cert = (root / "web.pem").read_text().split(
            "-----END CERTIFICATE-----"
        )[0] + "-----END CERTIFICATE-----\n"
        entry = shortcut.Shortcut(home.Layout("pet-go", root))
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
            await asyncio.sleep(0.05)
            await asyncio.to_thread(ctl.worker.shutdown)


async def _speech_controls(page, origin, ctl, address):
    """Use a synthetic Chromium microphone and an in-memory silent reply."""
    await page.context.grant_permissions(["microphone"], origin=origin)
    panel = page.locator("details").filter(has_text="语音识别与播报")
    await panel.locator("summary").click()
    press = panel.get_by_role("button", name="按住说话")
    await press.scroll_into_view_if_needed()
    with mock.patch.object(
        speech, "request", new=mock.AsyncMock(return_value={"text": "合成语音"})
    ) as recognize:
        await press.click()
        await expect(panel).to_contain_text("请填写服务")
        recognize.assert_not_awaited()
        inputs = panel.locator("input")
        await inputs.nth(0).fill(
            "https://example.invalid/v1/audio/transcriptions"
        )
        await inputs.nth(1).fill("local")
        await inputs.nth(3).check()
        await press.hover()
        await page.mouse.down()
        try:
            await expect(panel).to_contain_text("录音中")
            await page.wait_for_timeout(600)
        finally:
            await page.mouse.up()
        await expect(page.get_by_placeholder("和伙伴说句话…")).to_have_value(
            "合成语音"
        )
        recognize.assert_awaited_once()
        audio = recognize.await_args.args[2]
        assert audio.startswith(bytes.fromhex("1a45dfa3"))
        assert 100 < len(audio) <= speech.MAX_AUDIO
        await expect(inputs.nth(3)).not_to_be_checked()
    await page.get_by_role("button", name="发送", exact=True).click()
    await expect(page.get_by_placeholder("和伙伴说句话…")).to_have_value("")
    assert ctl.last_reply["text"]
    reply = io.BytesIO()
    with wave.open(reply, "wb") as wav:
        wav.setparams((1, 2, 16000, 0, "NONE", "NONE"))
        wav.writeframes(bytes(32000))
    with mock.patch.object(
        speech, "request", new=mock.AsyncMock(return_value=reply.getvalue())
    ) as speak:
        if not await panel.evaluate("el=>el.open"):
            await panel.locator("summary").click()
        await inputs.nth(4).fill("https://example.invalid/v1/audio/speech")
        await inputs.nth(5).fill("local")
        await inputs.nth(7).check()
        await panel.get_by_role("button", name="播报最近回复").click()
        await expect(panel).to_contain_text("正在播报")
        speak.assert_awaited_once()
        assert speak.await_args.args[3] == ctl.last_reply["text"]
        await expect(panel).to_contain_text("已停止")
    await page.context.clear_permissions()
    # A paired page supplies one destination. Only the simulated panel starts
    # the operation. No hardware, external credentials or real audio are used.
    import threading
    from pet import soundcard

    ctl.attach("synthetic", "panel")
    try:
        for i, direction in enumerate(("listen", "speak")):
            name = "授权触屏使用外置声卡"
            path = "transcriptions" if i == 0 else "speech"
            await inputs.nth(4 * i).fill("https://example.invalid/v1/audio/" + path)
            await inputs.nth(1 + 4 * i).fill("local")
            await inputs.nth(3 + 4 * i).check()
            result = {"text": "声卡样本"} if i == 0 else reply.getvalue()
            with (
                mock.patch.object(info, "PANEL", address),
                mock.patch.object(speech, "request", return_value=result) as remote,
                mock.patch.object(soundcard, "_transfer", return_value=bytes(1600)) as card,
            ):
                await panel.get_by_role("button", name=name).nth(i).click()
                await expect(panel).to_contain_text("选择独立声卡")
                remote.assert_not_awaited()
                assert "card" not in await ctl.call({"op": "state"})
                grant = (await ctl.call({"op": "state"}, True))["card"]
                assert grant["direction"] == direction
                message = await asyncio.to_thread(
                    soundcard.run, grant, 4, (1, 2, 3),
                    threading.Event(), threading.Event(),
                )
                card.assert_called_once()
                if i == 0:
                    assert message == "请在网页核对文字"
                    await expect(page.get_by_placeholder("和伙伴说句话…")).to_have_value(
                        "声卡样本"
                    )
                    assert remote.await_args.args[2] == soundcard.wav(bytes(1600))
                else:
                    assert message == "已播报"
                    await expect(panel).to_contain_text("声卡播放完成")
                    assert card.call_args.args[-1] == reply.getvalue()
                remote.assert_awaited_once()
    finally:
        ctl.detach("synthetic")


async def _round_trip(page, ctl):
    """Download and import the synthetic home without exporting permissions."""
    before = ctl.board.family["generation"]
    async with page.expect_download() as future:
        await page.get_by_role("button", name="导出家园").click()
    download = await future.value
    data = (await download.path()).read_bytes()
    await download.delete()
    pets = json.loads(data)["family"]["pets"]
    assert pets and all(
        not p["memories"] and not p["life"]["enabled"] for p in pets.values()
    )
    async with page.expect_response(
        lambda r: r.url.endswith("/command")
        and r.request.post_data_json.get("op") == "commitImport"
    ) as response:
        await page.locator('input[aria-label="导入家园 JSON"]').set_input_files(
            {
                "name": "home.json",
                "mimeType": "application/json",
                "buffer": data,
            }
        )
        await page.get_by_text("确认替换", exact=True).click()
    assert (await response.value).ok and before != ctl.board.family[
        "generation"
    ]
    assert set(pets) == set(ctl.board.family["pets"])


async def run(browser_path, figures: bool, interactive: bool) -> None:
    """Checks OEM login, two browsers and the actual panel socket on loopback."""
    async with (
        lab() as (base, origin, key, ctl, address),
        async_playwright() as p,
    ):
        browser = await p.chromium.launch(
            executable_path=browser_path,
            headless=not interactive,
            args=(
                []
                if interactive
                else ["--use-fake-device-for-media-stream", "--mute-audio"]
            ),
        )
        context = await browser.new_context(
            ignore_https_errors=True,
            reduced_motion="reduce",
            viewport={"width": 1360, "height": 900},
        )
        errors = []
        context.on(
            "page", lambda t: t.on("pageerror", lambda _: errors.append(1))
        )
        context.set_default_timeout(4500)
        page = await context.new_page()
        page.on("dialog", lambda dlg: asyncio.create_task(dlg.accept()))

        if figures:
            from _tools import gallery

            shots = gallery.WebShots("pet-go")

        async def capture(name, title="", selector=".layout"):
            if figures:
                if name == "app-mobile":
                    return
                await shots.pair(
                    page,
                    name,
                    title,
                    selector,
                    mobile="app-mobile" if name == "app-desktop" else None,
                )

        async def local(command):
            return await asyncio.to_thread(info.dispatch, address, command)

        async def click(title):
            await page.get_by_role(
                "button", name=title, exact=True
            ).first.click()

        try:
            await page.goto(origin)
            await expect(page.locator("#hint")).to_contain_text("原厂网页")
            await capture("app-login", "等待原厂登录", "#gate")
            assert not ctl.life.pages
            await context.add_cookies(
                [
                    {
                        "name": web.SESSION_FIELD,
                        "value": key,
                        "url": base,
                        "secure": True,
                    }
                ]
            )
            await page.goto(base + "/pet/")
            await page.wait_for_url(origin + "/")
            await expect(page.locator("#status")).to_have_class("live")
            await expect(page.locator(".pets button")).to_have_count(12)
            if interactive:
                await page.wait_for_event("close", timeout=0)
                return
            await capture("app-adopt", "十二种伙伴选择", ".pets")
            await click("3D")
            if await page.evaluate(
                "!!document.createElement('canvas').getContext('webgl2')"
            ):
                for species in (
                    "犬",
                    "猫",
                    "兔",
                    "熊",
                    "鹦鹉",
                    "金鱼",
                    "海豚",
                    "龟",
                    "守宫",
                    "龙",
                    "独角兽",
                    "狐",
                ):
                    await click(species)
                    await expect(page.locator("#actors")).to_be_hidden()
                    await page.locator("#model").press("ArrowRight")
                await page.locator("#model").blur()
                await capture("app-model")
                await page.locator("#model").dispatch_event("webglcontextlost")
                await expect(page.locator("#poseFrames")).to_be_visible()
                await click("3D")
                await expect(page.locator("#poseFrames")).to_have_count(0)
                print("Pet WebGL 2: checked 12 models and context loss")
            await expect(page.locator("#actors")).to_be_visible()
            await expect(page.locator("#model")).to_have_count(0)
            await click("带回家")
            await expect(page.locator("#heading")).to_have_text("家园")
            snap = await local({"op": "state"})
            assert snap["webClients"] == 1 and not snap["autoStartEnabled"]
            first = snap["current"]
            for kind in ("cat", "rabbit"):
                snapshot = await local({"op": "state"})
                await local(
                    {
                        "op": "adopt",
                        "petId": snapshot["current"],
                        "requestId": secrets.token_hex(16),
                        "generation": snapshot["generation"],
                        "revision": snapshot["revision"],
                        "args": {"kind": kind},
                    }
                )
            await expect(page.locator("#name")).to_have_text("团团")
            await page.locator("#family button").first.click()
            await expect(page.locator("#name")).to_have_text("栗子")
            assert (await local({"op": "state"}))["current"] == first
            await capture("app-desktop", "多宠家园与常用操作")
            initial = await local({"op": "state"})
            assert initial["core"] == "epet_core"
            await click("喂食")
            await expect(page.locator("#meters label").first).to_contain_text(
                "100"
            )
            fed = await local({"op": "state"})
            assert fed["inventory"]["meal"] == initial["inventory"]["meal"] - 1
            assert fed["pets"][first]["state"]["needs"]["food"] == 100
            await click("物品")
            pack = dict(
                title="小树", version=1, license="Original", actors={},
                palette=["#198972", "#b47945"],
                scenery=["......1111......"] * 3
                + ["...1111111111..."] * 4
                + [".11111111111111."] * 5
                + [".......22......."] * 4,
            )
            await page.get_by_label("选择像素资源包").set_input_files(
                dict(name="tree.json", mimeType="application/json",
                     buffer=json.dumps(pack).encode())
            )
            await click("应用资源包")
            await click("确认应用")
            await expect(page.locator("#scenery")).to_be_visible()
            await click("恢复内置主题")
            await click("确认恢复")
            await expect(page.locator("#scenery")).to_have_count(0)
            await click("家园")
            if figures:
                for label, key in (
                    ("照料", "care"),
                    ("成长", "growth"),
                    ("物品", "items"),
                    ("娱乐", "games"),
                    ("陪伴", "chat"),
                ):
                    await click(label)
                    await capture("app-" + key, label + "与伙伴状态")
                await click("家园")
            other = await context.new_page()
            await other.goto(origin)
            await expect(other.locator("#status")).to_have_class("live")
            await page.bring_to_front()
            await click("设置")
            await capture("app-settings", "运行与家园设置")
            if figures:
                await page.click('[data-settings-tab="features"]')
                await click("对话服务")
                await capture("app-service", "对话服务配置")
                await click("设置")

                async def mask_free(tab):
                    await tab.locator("#storageBox [data-free]").evaluate(
                        "e=>e.textContent='容量示例'"
                    )

                await page.click('[data-settings-tab="storage"]')
                await shots.pair(
                    page,
                    "app-storage",
                    "家园和日志用量",
                    "#storageBox",
                    mask=mask_free,
                )
                await page.click('[data-settings-tab="runtime"]')
            background = page.locator(
                '[data-runtime-toggle="backgroundEnabled"]'
            )
            await page.evaluate("window.scrollTo(0,0)")
            await background.click()
            await click("确认保存")
            await expect(other.locator("#lifetime")).to_contain_text("已开启")
            await expect(background).to_have_text("关闭")
            await background.click()
            await click("确认保存")
            await expect(other.locator("#lifetime")).to_contain_text("30 秒")
            await page.click('[data-settings-tab="features"]')
            await click("行为开关")
            await page.locator('select[aria-label="喂食"]').select_option("off")
            await expect(page.locator("#content")).to_contain_text("单宠覆盖")
            await capture("app-policy", "喂食行为的单宠覆盖")
            assert not (await local({"op": "state"}))["pets"][first]["policy"][
                "manual"
            ]["feed"]
            await page.get_by_label("作用范围").select_option("batch")
            await page.get_by_label("选择栗子").check()
            await page.get_by_label("批量状态").select_option("inherit")
            await click("预览变更")
            await click("确认")
            await expect(page.locator("#notice")).to_contain_text("已更新所选伙伴")
            assert (await local({"op": "state"}))["pets"][first]["policy"]["manual"]["feed"]
            # The board refreshes every second. Keep its animation frames
            # active while Playwright verifies that each cell is stable.
            await page.bring_to_front()
            await click("娱乐")
            await click("草丛寻找")
            for hits in range(3):
                await expect(page.locator(".board")).to_be_visible()
                await click("花")
                if hits < 2:
                    await expect(page.locator("#content")).to_contain_text(
                        "进度 " + str(hits + 1)
                    )
            await expect(page.locator("#coins")).to_contain_text("33")
            await click("物品")
            await click("2 星币购买")
            await expect(other.locator("#coins")).to_contain_text("31")
            await click("7 星币购买")
            await click("确认")
            await expect(page.locator("#outfit.crown")).to_be_visible()
            await page.locator(".row").filter(has_text="盆花").get_by_role("button").click()
            await click("确认")
            await expect(page.locator("#furniture.flower")).to_be_visible()
            await expect(other.locator("#coins")).to_contain_text("19")
            await click("陪伴")
            await page.locator("textarea").fill("一起散步吧")
            await click("发送")
            await expect(page.locator("#bubble")).to_contain_text("我在这里")
            await click("长期记忆")
            await capture("app-memory", "长期记忆与偏好")
            await page.locator('input[placeholder="记录一条偏好"]').fill(
                "喜欢散步"
            )
            await click("记住")
            await expect(page.locator("#notice")).to_contain_text("保存记忆")
            await click("查看本宠记忆")
            await expect(page.locator("#content input").first).to_have_value(
                "喜欢散步"
            )
            assert "喜欢散步".encode() not in ctl.board.file.read_bytes()
            await click("家园")
            await page.set_viewport_size({"width": 375, "height": 812})
            await capture("app-mobile")
            for width in (320, 375, 768, 1024):
                await page.set_viewport_size({"width": width, "height": 820})
                for section in ("家园", "物品", "娱乐", "成长", "设置"):
                    await click(section)
                    assert await page.evaluate(
                        "document.documentElement.scrollWidth<=innerWidth"
                    ), (section, width)
                await page.keyboard.press("Escape")
            await click("成长")
            await page.select_option('select[aria-label="预览动作"]', "40")
            await expect(page.locator("#bubble")).to_contain_text("抛接")
            await click("照料")
            await page.locator('input[aria-label="每日自动次数"]').fill("2")
            await page.locator('input[aria-label="自动饮水"]').check()
            await click("保存自动照料")
            await click("确认保存")
            await expect(page.locator("#notice")).to_contain_text(
                "更新自动照料"
            )
            await click("设置")
            await page.click('[data-settings-tab="maintenance"]')
            old_button = await page.get_by_role(
                "button", name="本机备份", exact=True
            ).element_handle()
            async with page.expect_response(
                lambda r: r.url.endswith("/command")
                and r.request.post_data_json.get("op") == "backup"
            ) as capture_backup:
                await click("本机备份")
                await click("确认备份")
            response = await capture_backup.value
            assert response.ok
            receipt = await response.json()
            assert receipt["result"] == "已保存本机备份"
            assert receipt["revision"] == ctl.board.family["revision"]
            await old_button.wait_for_element_state("hidden")
            await expect(
                page.locator('input[aria-label="导入家园 JSON"]')
            ).to_be_attached()
            await _round_trip(page, ctl)
            await click("陪伴")
            await _speech_controls(page, origin, ctl, address)
            with mock.patch.object(
                speech,
                "request",
                new=mock.AsyncMock(return_value={"text": "合成语音"}),
            ) as transcribe:
                text = await page.evaluate("""async () => {
                  const response = await fetch('/api/v1/state');
                  const s=await response.json();
                  const grant=await fetch('/api/v1/voice',{
                    method:'POST',
                    headers:{'X-Pet':'1','Content-Type':'application/json'},
                    body:JSON.stringify({petId:s.current,generation:s.generation,
                      revision:s.revision,direction:'listen',model:'local',
                      consent:true,endpoint:'https://example.invalid/v1/audio/transcriptions'})
                  });
                  if(!grant.ok)return 'grant:'+grant.status;
                  const {proof}=await grant.json();
                  return await new Promise((resolve,reject)=>{
                    const ws=new WebSocket('wss://'+location.host+'/api/v1/voice/stream');
                    const timer=setTimeout(()=>{ws.close();reject(Error('voice timeout'));},4500);
                    ws.onopen=()=>ws.send(proof);
                    ws.onmessage=event=>{
                      const data=JSON.parse(event.data);
                      if(data.ready){
                        ws.send(new Uint8Array([0,0,0,0,26,69,223,163]));
                        ws.send('finish');
                      }else{clearTimeout(timer);ws.close();resolve(data.text);}
                    };
                  });
                }""")
                assert text == "合成语音", text
                transcribe.assert_awaited_once()
            await other.close()
            if figures:
                shots.save()
            await context.clear_cookies()
            await page.reload()
            await expect(page.locator("#gate")).to_be_visible()
            await expect(page.locator("#inside")).to_be_hidden()
            assert not errors
            print(
                "Pet browser: OEM login, shortcut, IPC, WSS, games and memory passed"
            )
        finally:
            await context.close()
            await browser.close()


if __name__ == "__main__":
    logging.disable(logging.CRITICAL)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--browser")
    parser.add_argument("--figures", action="store_true")
    parser.add_argument("--interactive", action="store_true")
    options = parser.parse_args()
    asyncio.run(run(options.browser, options.figures, options.interactive))
