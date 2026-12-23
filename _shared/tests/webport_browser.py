"""Exercise web port controls on five real loopback applications.

Set PYTHONPATH to the selected application, its tests, SDK and project root.
Only synthetic state is used. Optional screenshots mask the temporary address.
"""

import argparse
import asyncio
import os
import socket
import tempfile
from contextlib import asynccontextmanager
from pathlib import Path
from unittest.mock import AsyncMock
from urllib.parse import urlsplit

from playwright.async_api import async_playwright, expect

from shared import deployment, home, storage, webport


@asynccontextmanager
async def _service(name, folder, page):
    if name in ("voice-record", "clash-go"):
        from _tools import design_lab

        async with design_lab._service(name) as (url, fixture):
            access = (
                fixture.app.web
                if name == "clash-go"
                else fixture.control.access
            )
            yield url, access, fixture
    elif name == "monitor-go":
        import browser
        from monitor import info, network, web
        from tornado.httpserver import HTTPServer
        from tornado.netutil import bind_sockets

        control = browser.example(folder)
        ctx = web.Context(control)
        ctx.allowed = AsyncMock(return_value=True)
        sockets = bind_sockets(0, info.LOOPBACK)
        host = info.LOOPBACK + ":" + str(sockets[0].getsockname()[1])
        ctx.hosts.add(host)
        tls, _ = network.tls(folder, [info.LOOPBACK])
        app = HTTPServer(web.application(ctx), ssl_options=tls)
        app.add_sockets(sockets)
        try:
            yield "https://" + host, control.access, control
        finally:
            app.stop()
            await app.close_all_connections()
    else:
        import browser

        async with browser.lab() as (base, origin, key, control, _):
            await page.context.add_cookies(
                [
                    {
                        "name": browser.web.SESSION_FIELD,
                        "value": key,
                        "url": base,
                        "secure": True,
                        "httpOnly": True,
                    }
                ]
            )
            yield origin, control.access, control


async def _startup(name, page, fixture, url, capture):
    """Check the authenticated action and its desktop and narrow views."""
    ctl = fixture.control if name == "voice-record" else fixture
    session = ctl.startup
    session.phase = "done"
    # Synthetic examples mirror the actual status names of each package.
    session.items = {
        "dice-go": {"web": "verified", "dice": "cached"},
        "pet-go": {"web": "verified", "care": "verified"},
        "monitor-go": {
            "web": "verified",
            "hardware": "verified",
            "ssh": "deferred",
            "adb": "deferred",
        },
        "voice-record": {
            "transport": "verified",
            "m4a-48000": "cached",
            "flac-48000": "deferred",
        },
        "clash-go": {
            "core": "verified",
            "yaml": "cached",
            "orjson": "deferred",
        },
    }[name]
    hits = sum(v == "cached" for v in session.items.values())
    session.reasons = {
        k: "live" for k, v in session.items.items() if v == "verified"
    }
    session.mark("core")
    session.mark("web")
    session.mark("checks")
    seen = []

    async def exercise(current):
        seen.append(current.forced)
        current.items.update(web="verified")
        current.reasons["web"] = "manual"

    session.runner = exercise
    if name == "monitor-go":
        await page.locator('[data-tab="history"]').click()
    prefix = "/api/" if name == "voice-record" else "/api/v1/"
    denied = await page.request.post(
        url + prefix + "startupRecheck",
        headers={"Origin": "https://invalid.example"},
        data={},
    )
    assert denied.status in (401, 403) and not seen
    box = page.locator("#storageBox details").filter(
        has=page.get_by_text("启动检查", exact=True)
    )
    await box.locator("summary").click()
    await expect(box).to_contain_text(f"已复用 {hits} 项")
    if "deferred" in session.items.values():
        await expect(box).to_contain_text("按需检查")
    await expect(box).not_to_contain_text("启动超时")
    if capture:
        from _tools import gallery

        shots = gallery.WebShots(name)
        await shots.pair(
            page, "startup", "启动检查与强制复检", "#storageBox details[open]"
        )
        shots.save()
    await box.get_by_role("button", name="强制复检").click()
    await expect(box).to_contain_text("手动重测")
    assert seen == [True]
    await box.locator("summary").click()


async def run(name: str, figures: bool = False, capture=False) -> None:
    """Checks persistence, conflicts and layout with no host deployment."""
    with tempfile.TemporaryDirectory() as temp:
        root = Path(temp)
        layout = home.Layout(name, root)
        layout.base.mkdir(mode=0o700, parents=True)
        layout.admin.mkdir(mode=0o700)
        layout.data.mkdir(mode=0o700)
        receipt = layout.admin / (
            "install.json" if name == "clash-go" else "owner.json"
        )
        storage.write(
            receipt,
            {
                "appId": webport.identity(name),
                "storage": layout.record(),
            },
        )
        peer = "dice-go" if name != "dice-go" else "monitor-go"
        other = home.Layout(peer, root)
        other.base.mkdir(mode=0o700)
        other.admin.mkdir(mode=0o700)
        storage.write(
            other.admin / "owner.json",
            {
                "appId": webport.identity(peer),
                "storage": other.record(),
            },
        )

        def rpc(message):
            tx = deployment.Journal(
                root / "txn",
                webport.identity(name),
                {layout.admin / webport.FILE},
            )
            return webport.request(layout, receipt, tx, message, os.getpid())

        async with async_playwright() as pw:
            chrome = await pw.chromium.launch(
                executable_path=os.getenv("CHROMIUM")
            )
            async with chrome:
                page = await chrome.new_page(ignore_https_errors=True)
                page.set_default_timeout(9000)
                errors = []
                page.on(
                    "pageerror", lambda err: errors.append(type(err).__name__)
                )
                async with _service(name, root, page) as (url, access, fixture):
                    access.rpc = rpc
                    await access.load()
                    access.active = urlsplit(url).port
                    if name == "clash-go":
                        fixture.snapshot = fixture._snapshot()
                    await page.goto(url)
                    if name in ("clash-go", "voice-record"):
                        from _tools import design_lab

                        enter_app = (
                            design_lab._clash
                            if name == "clash-go"
                            else design_lab._voice
                        )
                        await enter_app(page, None, fixture)
                    await page.wait_for_load_state("networkidle")
                    await _startup(name, page, fixture, url, capture)
                    if name not in ("clash-go", "voice-record"):
                        selector = {
                            "monitor-go": "#settings",
                            "pet-go": "#options",
                            "dice-go": "#prefs",
                        }[name]
                        await page.locator(selector).click()
                    path = "/api/" if name == "voice-record" else "/api/v1/"
                    denied = await page.request.post(
                        url + path + "webport",
                        headers={"Origin": "https://invalid.example"},
                        data={"port": 8666, "portRevision": 0},
                    )
                    assert denied.status in (401, 403)
                    assert not (layout.admin / webport.FILE).exists()
                    box = page.locator(".web-port")
                    field = box.get_by_label("首选网页端口")
                    await expect(field).to_have_value(str(access.default))
                    with socket.socket(type=socket.SOCK_DGRAM) as udp:
                        udp.bind((urlsplit(url).hostname, 0))
                        await field.fill(str(udp.getsockname()[1]))
                        await box.get_by_text("保存端口", exact=True).click()
                        await expect(box.get_by_role("status")).to_contain_text(
                            "已占用"
                        )
                    conflict = webport.ROUTES[peer][1]
                    await field.fill(str(conflict))
                    await box.get_by_text("保存端口", exact=True).click()
                    choice = box.get_by_text("选用建议端口", exact=False)
                    await expect(choice).to_be_visible()
                    proposed = int((await choice.inner_text()).split()[-1])
                    assert proposed > conflict
                    await choice.click()
                    await expect(field).to_have_value(str(proposed))
                    assert not (layout.admin / webport.FILE).exists()
                    for port, text in (
                        (6000, "不适用"),
                        (7890, "常见软件"),
                        (8444, "IANA"),
                        (webport.ROUTES[peer][1], "已预留"),
                        (8654, "已保存"),
                    ):
                        await field.fill(str(port))
                        await box.get_by_text("保存端口", exact=True).click()
                        await expect(box.get_by_role("status")).to_contain_text(
                            text
                        )
                    assert webport.preference(layout)["preferredPort"] == 8654
                    assert access.state()["pending"] and page.url.startswith(
                        url
                    )
                    assert access.active == urlsplit(url).port
                    for width in (1280, 375):
                        await page.set_viewport_size(
                            {"width": width, "height": 850}
                        )
                        await page.evaluate("document.fonts.ready")
                        await box.scroll_into_view_if_needed()
                        assert await box.evaluate("""el =>
                            el.scrollWidth <= el.clientWidth + 1 &&
                            el.getBoundingClientRect().right <= innerWidth + 1
                        """)
                        if figures:
                            # Freeze the sample so a live poll cannot reveal
                            # the temporary loopback address in a screenshot.
                            await box.evaluate("""el => {
                                const copy = el.cloneNode(true);
                                copy.id = 'samplePort';
                                copy.querySelector('code').hidden = false;
                                copy.querySelector('code').textContent =
                                  'https://设备IP:8550/';
                                const live = copy.children[1];
                                live.textContent =
                                  '实际 8550（已自动偏移）';
                                el.after(copy);
                            }""")
                            sample = page.locator("#samplePort")
                            raw = await sample.screenshot(animations="disabled")
                            await sample.evaluate("el => el.remove()")
                            from _tools import gallery

                            gallery.capture(name, f"web-port-{width}", raw)
                    await box.get_by_text("恢复默认", exact=True).click()
                    await box.get_by_text("保存端口", exact=True).click()
                    await expect(box.get_by_role("status")).to_have_text(
                        "配置已保存。"
                    )
                    assert (
                        webport.preference(layout)["preferredPort"]
                        == access.default
                    )
                    assert not access.state()["pending"] and not errors
                    await page.close()
    print(name, "port preferences and responsive layout passed")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("app", choices=webport.ROUTES)
    parser.add_argument("--figures", action="store_true")
    parser.add_argument("--startup-figures", action="store_true")
    args = parser.parse_args()
    asyncio.run(run(args.app, args.figures, args.startup_figures))
