"""Opt-in official dashboard compatibility check against a disposable core."""

import asyncio
import logging
import os
import tempfile
from pathlib import Path
from unittest import mock
from urllib.parse import urlsplit

from playwright.async_api import async_playwright

import lab
from modules import dashboard, engine, network, permissions, server
from test_policy import source


async def _exercise(page, control):
    root = permissions.ORIGIN + "/metacubexd/"
    address = "https://" + control.host
    seen = set()
    streams = set()
    errors = []
    page.on("pageerror", lambda exc: errors.append(type(exc).__name__))

    async def restrict(route):
        req = route.request
        if req.url.startswith(address + "/"):
            seen.add((req.method, urlsplit(req.url).path.split("/")[1]))
            await route.continue_()
        elif (
            req.method == "GET"
            and req.url.startswith(root)
            and req.resource_type
            in {"document", "script", "image", "stylesheet", "font", "manifest"}
            and not urlsplit(req.url).query
        ):
            await route.continue_()
        else:
            await route.abort()

    await page.context.grant_permissions(
        ["local-network-access"], origin=permissions.ORIGIN
    )
    await page.route("**/*", restrict)
    page.on("websocket", lambda ws: streams.add(urlsplit(ws.url).path))
    await page.goto(root, wait_until="domcontentloaded", timeout=40000)
    await page.locator("#url").fill(address)
    answer = await control.local(
        "claim", {"generation": control.grant.generation}, page.sid
    )
    await page.locator("#secret").fill(answer["key"])
    await page.locator("#secret").press("Enter")
    await page.wait_for_url(
        "**/overview", timeout=30000, wait_until="domcontentloaded"
    )
    await page.wait_for_timeout(2400)
    assert len(control.sockets) == 4, streams
    for section in ("connections", "traffic", "logs", "rules", "proxies"):
        await page.goto(root + "#/" + section)
        await page.wait_for_timeout(800)
    name = next(iter(dashboard.names_for(control.app).values()))
    await page.get_by_text(name, exact=True).first.click()
    await page.get_by_text("REJECT", exact=True).first.click()
    for _ in range(50):
        if control.app.state["revision"] == 3:
            break
        await asyncio.sleep(0.1)
    group = next(iter(control.app.policy["labels"]))
    assert control.app.ctrl.current(group) == "REJECT"
    assert not errors, errors
    assert ("PUT", "proxies") in seen
    print("Official dashboard: readback passed", sorted(seen), sorted(streams))


async def main():
    """Exercises only fabricated data and a short-lived loopback key."""
    logging.disable(logging.CRITICAL)
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        fixture = lab.Lab(root, os.environ["CLASH_TEST_CORE"])
        fixture.vault.save(
            fixture.vault.load() | {"sources": [source()], "revision": 1}
        )
        app = engine.Engine(fixture.vault, fixture.control, fixture.operations)
        link = {"address": network.LOCAL, "network": network.LOCAL + "/32"}
        mgr = server.Manager(app, link, "demo")
        c = mgr.external
        sid, _ = mgr.access.pair(mgr.access.issue())
        tls = lab.certificate(root)
        await c.start(tls, (root / "tls").read_bytes())
        task = asyncio.create_task(mgr.maintain())
        try:
            with mock.patch.object(
                network, "valid_management", return_value=True
            ), mock.patch.object(network, "interfaces", return_value=[]):
                args = {
                    "kind": "network",
                    "baseRevision": 1,
                    "scopes": {"local": {"ports": {"mixed": lab.free_port()}}},
                }
                proposal = await mgr.call(app.preview, args, sid)
                await mgr.call(app.apply, proposal["planId"], args, sid)
                config = permissions.defaults() | {
                    "private": True,
                    "clients": [network.LOCAL],
                    "write": ["select"],
                }
                opts = {"config": config, "generation": c.grant.generation}
                await c.local("draft", opts, sid)
                opts["reviewId"] = c.grant.pending["id"]
                await c.local("approve", opts, "screen")
                async with async_playwright() as pw:
                    browser = await pw.chromium.launch(
                        executable_path=os.getenv("CLASH_TEST_BROWSER")
                    )
                    async with browser:
                        page = await browser.new_page(
                            ignore_https_errors=True, service_workers="block"
                        )
                        page.set_default_timeout(14000)
                        page.sid = sid
                        await _exercise(page, c)
        finally:
            c.stop()
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)
            mgr.pool.shutdown()
            fixture.close()


if __name__ == "__main__":
    asyncio.run(main())
