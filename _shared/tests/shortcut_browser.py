"""Chromium checks of the stock static entry and real app TLS handlers.

Run once per app with its source and tests on PYTHONPATH. Chromium maps 443
to a local, unprivileged static server. All listeners bind to loopback.
"""

import argparse
import asyncio
import base64
import hashlib
import ipaddress
import os
import secrets
import tempfile
from contextlib import asynccontextmanager
from pathlib import Path
from types import SimpleNamespace

from cryptography import x509
from cryptography.hazmat.primitives import serialization
from playwright.async_api import async_playwright, expect
from tornado import httpserver, netutil, web

from shared import deployment, home, shortcut

_HEADERS = {
    "Content-Security-Policy": (
        "default-src 'self'; script-src 'self'; connect-src 'self'; "
        "frame-src 'none'; frame-ancestors 'none'; object-src 'none'"
    ),
    "X-Content-Type-Options": "nosniff",
    "Cross-Origin-Embedder-Policy": "require-corp",
    "Cross-Origin-Opener-Policy": "same-origin",
    "Cross-Origin-Resource-Policy": "same-origin",
    "Referrer-Policy": "no-referrer",
}


class Stock(web.StaticFileHandler):
    """Simulates directory redirects and the firmware's script restrictions."""

    def set_default_headers(self) -> None:
        for header, value in _HEADERS.items():
            self.set_header(header, value)


@asynccontextmanager
async def _app(name, ip, root, port):
    if name == "ai-dashboard":
        from dashboard import network, server, store, web as dashboard_web

        for folder in ("data", "history"):
            (root / folder).mkdir(mode=0o700)
        control = server.Control(
            store.Board(
                root / "data", root / "history", secrets.token_bytes(32)
            )
        )
        ctx = dashboard_web.Context(control)
        value = secrets.token_urlsafe(24)
        ctx.login = SimpleNamespace(
            check=lambda proof: secrets.compare_digest(proof, value)
        )
        ctx.hosts.add(f"{ip}:{port}")
        control.urls = [f"https://{ip}:{port}/"]
        control.access.active = port
        control.access.shortcut = True
        secure, _ = network.tls(root / "data", [str(ip)])
        https = httpserver.HTTPServer(
            dashboard_web.application(ctx), ssl_options=secure
        )
        https.listen(port, address=str(ip))
        try:
            yield (
                root / "data/web.pem",
                secure,
                (dashboard_web.SESSION_FIELD, value),
            )
        finally:
            https.stop()
            await https.close_all_connections()
            control.worker.shutdown()
        return
    # Each application provides a separate loopback lab on its test path.
    import lab

    if name == "voice-record":
        async with lab.Lab(app_port=port) as voice:
            yield voice.root / "public.crt", voice.secure, None
        return
    from modules import engine, server

    fixture = lab.Lab(root)
    app = engine.Engine(fixture.vault, fixture.control, fixture.operations)
    link = {"address": str(ip), "network": f"{ip}/{ip.max_prefixlen}"}
    manager = server.Manager(app, link, "A" * 64)
    secure = lab.certificate(root)
    https = httpserver.HTTPServer(
        server.application(manager), ssl_options=secure
    )
    host = str(ip) if ip.version == 4 else f"[{ip}]"
    manager.origin = f"https://{host}:{port}"
    manager.snapshot = manager._snapshot()
    https.listen(port, address=str(ip))
    try:
        yield root / "tls", secure, manager.access
    finally:
        https.stop()
        await https.close_all_connections()
        manager.pool.shutdown()
        fixture.close()


async def _exercise(browser, entry, host, access):
    base = f"https://{host}"
    origin = f"{base}:{entry.port}/"
    failures = []

    async def open_page(scripts=True):
        page = await browser.new_page(java_script_enabled=scripts)
        page.set_default_timeout(8000)
        page.on(
            "pageerror", lambda error: failures.append(type(error).__name__)
        )
        return page

    page = await open_page()
    ai = entry.route == "/ai/"
    gate = (
        page.get_by_role("heading", name="登录 AI Dashboard")
        if ai
        else page.locator("#code" if access else "#original")
    )
    await page.goto(origin)
    await expect(gate).to_be_visible()
    for suffix in (entry.route[:-1], entry.route + "?next=invalid#ignored"):
        await page.goto(base + "/")
        await page.goto(base + suffix, wait_until="commit")
        await expect(page).to_have_url(origin)
        await expect(gate).to_be_visible()
        assert not await page.evaluate("document.referrer")
        await page.go_back()
        await expect(page).to_have_url(base + "/")
    await page.goto(base + entry.route, wait_until="commit")
    if ai:
        await expect(gate).to_be_visible()
        await page.context.add_cookies(
            [
                {
                    "name": access[0],
                    "value": access[1],
                    "url": origin,
                    "secure": True,
                    "httpOnly": True,
                }
            ]
        )
        await page.reload()
        await page.locator("#settingsBtn").click()
        await page.locator('[data-settings-tab="web"]').click()
        await expect(
            page.locator('[data-settings-panel="web"]')
        ).to_contain_text(base + entry.route)
    elif access:
        await gate.fill(access.issue())
        await page.locator("#pair button").click()
        await expect(page.locator("#shell")).to_be_visible()
    else:
        async with page.expect_popup() as popup:
            await gate.click()
        original = await popup.value
        await original.wait_for_load_state()
        await original.close()
        await page.bring_to_front()
        await expect(page.locator("#studio")).to_be_visible(timeout=9000)
    await page.close()
    fallback = await open_page(False)
    await fallback.goto(base + entry.route)
    await expect(fallback.locator("body")).to_contain_text(str(entry.port))
    await fallback.close()
    assert not failures, failures


async def run(
    name: str,
    ip: ipaddress.IPv4Address | ipaddress.IPv6Address,
    port: int | None = None,
) -> None:
    """Checks both URL forms, login and script-free fallback in isolation."""
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        entry = shortcut.Shortcut(home.Layout(name, root), port)
        for folder in (entry.web.parent.parent, entry.web.parent, entry.web):
            folder.mkdir(mode=0o755)
        index = entry.web / "index.html"
        index.write_bytes(b"stock")
        index.chmod(0o644)
        tx = deployment.Journal(root / "pending", name, entry.resources())
        tx.begin("install")
        registered = entry.install(tx, None)
        assert registered
        tx.commit()
        async with (
            _app(name, ip, root, entry.port) as (cert, secure, access),
            async_playwright() as pw,
        ):
            key = x509.load_pem_x509_certificate(cert.read_bytes()).public_key()
            der = key.public_bytes(
                serialization.Encoding.DER,
                serialization.PublicFormat.SubjectPublicKeyInfo,
            )
            pin = base64.b64encode(hashlib.sha256(der).digest()).decode()
            host = str(ip) if ip.version == 4 else f"[{ip}]"
            settings = {
                "path": str(entry.web),
                "default_filename": "index.html",
            }
            stock = web.Application([(r"/(.*)", Stock, settings)])
            https = httpserver.HTTPServer(stock, ssl_options=secure)
            sockets = netutil.bind_sockets(0, address=str(ip))
            https.add_sockets(sockets)
            port = sockets[0].getsockname()[1]
            try:
                browser = await pw.chromium.launch(
                    executable_path=os.getenv("SHORTCUT_TEST_BROWSER"),
                    args=[
                        "--ignore-certificate-errors-spki-list=" + pin,
                        f"--host-resolver-rules=MAP *:443 {host}:{port}",
                    ],
                )
                async with browser:
                    await _exercise(browser, entry, host, access)
            finally:
                https.stop()
                await https.close_all_connections()
    print(name, f"IPv{ip.version} direct, shortcut and authentication passed")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "app", choices=("clash-go", "voice-record", "ai-dashboard")
    )
    parser.add_argument("--port", type=int)
    args = parser.parse_args()
    asyncio.run(run(args.app, ipaddress.IPv4Address(0x7F000001), args.port))
    if args.app == "clash-go":
        asyncio.run(run(args.app, ipaddress.IPv6Address(1), args.port))
