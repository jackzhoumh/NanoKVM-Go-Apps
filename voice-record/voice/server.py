"""Unprivileged local UI and device-bound HTTPS service."""

from __future__ import annotations

import asyncio
import datetime as dt
import importlib
import ipaddress
import json
import logging
import os
import signal
import socket
import ssl
import struct
import subprocess
import time
from contextlib import nullcontext
from pathlib import Path
from typing import TYPE_CHECKING

from shared import (
    home,
    lifecycle,
    schedule,
    selftest,
    startup,
    storage,
    web_access,
)

from . import bootstrap, engine, firmware, library, media, routing

if TYPE_CHECKING:
    from . import web


ROOT = Path(__file__).resolve().parents[1]


def addresses() -> list[str]:
    """Returns active private LAN/USB IPv4 addresses, never a wildcard."""
    result = subprocess.run(
        ["/usr/sbin/ip", "-j", "-4", "addr", "show", "up"],
        check=True,
        capture_output=True,
        timeout=3,
    )
    hosts = set()
    for link in json.loads(result.stdout):
        if not link["ifname"].startswith(
            ("wl", "usb", "eth", "en", "rndis", "ncm")
        ):
            continue
        for record in link["addr_info"]:
            ip = ipaddress.IPv4Address(record["local"])
            if (
                ip.is_private
                and not ip.is_loopback
                and not ip.is_unspecified
                and not ip.is_reserved
                and not ip.is_multicast
            ):
                hosts.add(str(ip))
    return sorted(hosts)


def tls(
    root: Path, hosts: list[str], budget=None
) -> tuple[ssl.SSLContext, str]:
    """Creates an application-only TLS identity with the actual address SANs."""
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import ec

    now = dt.datetime.now(dt.UTC)
    bundle = root / "web.pem"
    names = [x509.IPAddress(ipaddress.ip_address(addr)) for addr in hosts]
    current = None
    if bundle.exists():
        data = bundle.read_bytes()
        current = x509.load_pem_x509_certificate(data)
        expiry = getattr(current, "not_valid_after_utc", None)
        if expiry is None:
            expiry = current.not_valid_after.replace(tzinfo=dt.UTC)
        listed = current.extensions.get_extension_for_class(
            x509.SubjectAlternativeName
        ).value
        if list(listed) != names or expiry < now + dt.timedelta(days=7):
            current = None
    if current is None:
        key = ec.generate_private_key(ec.SECP256R1())
        subject = x509.Name(
            [x509.NameAttribute(x509.NameOID.COMMON_NAME, "Voice Record")]
        )
        current = (
            x509.CertificateBuilder()
            .subject_name(subject)
            .issuer_name(subject)
            .public_key(key.public_key())
            .serial_number(x509.random_serial_number())
            .not_valid_before(now - dt.timedelta(days=1))
            .not_valid_after(now + dt.timedelta(days=365))
            .add_extension(x509.SubjectAlternativeName(names), critical=False)
            .add_extension(
                x509.BasicConstraints(ca=False, path_length=None), critical=True
            )
            .sign(key, hashes.SHA256())
        )
        pem = serialization.Encoding.PEM
        data = current.public_bytes(pem) + key.private_bytes(
            pem, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()
        )
        with budget.write(len(data)) if budget else nullcontext():
            storage.write(bundle, data)
    secure = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    secure.minimum_version = ssl.TLSVersion.TLSv1_2
    secure.load_cert_chain(bundle)
    return secure, current.fingerprint(hashes.SHA256()).hex().upper()


async def panel(control: engine.Engine, reader, writer) -> None:
    """Serves one bounded request from the local launcher only."""
    try:
        peer = writer.get_extra_info("socket").getsockopt(
            socket.SOL_SOCKET, socket.SO_PEERCRED, 12
        )
        uid = struct.unpack("3i", peer)[1]
        if uid not in (0, os.getuid()):
            return
        try:
            request = json.loads(await asyncio.wait_for(reader.readline(), 2))
            if request.get("op") == "hold":
                if request.get("kind") == "panel":
                    control.startup.earlier(request.get("coldStart"))
                await lifecycle.register(
                    control.life, reader, writer, request.get("kind")
                )
                return
            if (
                request.get("op") in ("launchingJob", "launchFailed")
                and uid == 0
            ):
                control.life.launching_job(request["op"] == "launchingJob")
                result = {"accepted": True}
            elif request == {"op": "recheck"} and uid == 0:
                if control.startup.runner is None:
                    raise ValueError("service unavailable")
                if control.startup.task:
                    await control.startup.finished.wait()
                control.startup.launch(force=True)
                await control.startup.finished.wait()
                report = control.setup_error or control.startup.report
                if control.startup.phase != "done" and not report.get(
                    "problem"
                ):
                    report = report | {"problem": "broken"}
                result = {"setup": report}
            elif request == {"op": "startup"}:
                # Only the authenticated local control socket serves timings.
                result = {
                    "startupMs": control.startup_ms | control.startup.timings()
                }
            else:
                result = await control.command(request)
                if control.setup_error and request.get("op") == "status":
                    result["setup"] = control.setup_error
        except (ValueError, KeyError, TypeError, OSError):
            result = control.status() | {"error": "refused"}
        writer.write(json.dumps(result).encode() + b"\n")
        await writer.drain()
    finally:
        writer.close()


async def _network(ctx: web.Context) -> None:
    listeners = {}
    try:
        await _watch_addresses(ctx, listeners)
    finally:
        for server in listeners.values():
            server.stop()
        ctx.hosts.clear()
        ctx.control.urls = []
        ctx.control.access.active = None


async def _watch_addresses(ctx: web.Context, listeners: dict) -> None:
    from tornado.httpserver import HTTPServer

    from . import web

    control = ctx.control
    started = time.monotonic_ns()
    app = web.application(ctx)
    configured = None
    previous = None
    while control.startup.web_ok:
        try:
            await control.access.load()
            endpoint = await media.ask("endpoint")
            if endpoint.get("cert"):
                if endpoint != previous:
                    ctx.login = web.Login(endpoint["cert"], endpoint["port"])
                    previous = endpoint
            else:
                previous = ctx.login = None
            found = await asyncio.to_thread(addresses)
            if configured != found:
                ctx.hosts.clear()
                control.access.active = None
                control.urls = []
                for server in listeners.values():
                    server.stop()
                for client in list(ctx.clients | control.life.logins):
                    client.close()
                listeners.clear()
                if found:
                    secure, control.fingerprint = await startup.paced(
                        control.startup,
                        tls,
                        control.store.root,
                        found,
                        control.budget,
                    )
                configured = found
            if found and not listeners:
                listeners.update(
                    await web_access.bind(
                        ctx,
                        found,
                        lambda: HTTPServer(
                            app,
                            ssl_options=secure,
                            max_body_size=4096,
                            max_buffer_size=65536,
                        ),
                        "",
                    )
                )
            control.web_error = "port" if len(found) != len(listeners) else ""
            if listeners and not control.web_error:
                control.startup_ms.setdefault(
                    "web", (time.monotonic_ns() - started) // 1_000_000
                )
        except (OSError, ValueError, subprocess.SubprocessError):
            ctx.hosts.clear()
            control.access.active = None
            control.urls = []
            configured = None
            control.web_error = "network"
            for server in listeners.values():
                server.stop()
            listeners.clear()
        await asyncio.sleep(5)


def _identity() -> tuple:
    manifest = ROOT / "app.json"
    return (
        ROOT.stat().st_ino,
        (ROOT / "main.py").stat().st_ino,
        manifest.is_file() and not manifest.is_symlink(),
    )


async def _check(control, session):
    """Test the selected outputs. Only explicit full checks scan the rest."""
    checks = selftest.Checks(session, control.budget, "voice", ROOT)
    await asyncio.to_thread(checks.load)
    default = routing.CAPTURE_RATE
    rate = control.options["sampleRateHz"] or default
    chosen = {
        f
        for f in (control.options["format"], control.options["secondary"])
        if f
    }
    first = [(f, rate) for f in sorted(chosen)]
    others = [
        (f, default) for f in routing.FORMATS if (f, default) not in first
    ]
    source = ("probe.py", "routing.py", "audio.py")
    if not session.forced:
        control.probing = set(first)
        for fmt, hz in others:
            session.items[f"{fmt}-{hz}"] = "deferred"

    async def verify(items, *, transport=False):
        # A smaller layout set must never satisfy a wider configuration.
        # Keep the width in the private cache key only.
        limits = {
            fmt: 8
            if session.forced
            else routing.layout_limit(control.options, fmt)
            for fmt, _ in items
        }
        keys = {(fmt, hz): f"{fmt}-{hz}-{limits[fmt]}" for fmt, hz in items}
        specs = {key: (source, ("av", "audioop")) for key in keys.values()}
        if transport:
            # The single-threaded worker forks each isolated codec test
            # before importing the WebRTC runtime.
            specs["transport"] = (
                ("bootstrap.py", "media.py", "server.py", "web.py"),
                tuple(bootstrap.PROVIDERS),
            )
        try:
            results = await checks.batch(specs)
        finally:
            for (fmt, hz), key in keys.items():
                for table in (session.items, session.reasons):
                    if key in table:
                        table[f"{fmt}-{hz}"] = table.pop(key)
        for fmt, hz in items:
            reply = results[keys[fmt, hz]]
            control.layout_limits[fmt, hz] = limits[fmt]
            caps = {int(k): v for k, v in reply.get("caps", {}).items()}
            if reply["problem"] or not {1, 2} <= caps.keys():
                caps = {}
            control.by_rate.setdefault(hz, {})[fmt] = caps
            rates = list(routing.rates({"format": fmt}))
            if not caps:
                rates.remove(hz)
            if caps or fmt in control.format_rates:
                control.format_rates[fmt] = [
                    n
                    for n in rates
                    if control.by_rate.get(n, {}).get(fmt) != {}
                ]
            control.probing.discard((fmt, hz))
        control.notify()
        return results.get("transport")

    try:
        if not session.forced:
            # The mandatory bootstrap has already checked providers. The
            # actual site additionally requires TLS, address and OEM login.
            session.web_ok = True
            session.web_checked.set()
        with session.priority():
            report = await verify(
                first + (others if session.forced else []), transport=True
            )
        session.mark("profilesSelected")
        if not session.forced:
            for fmt, _ in others:
                control.format_rates.setdefault(
                    fmt, list(routing.rates({"format": fmt}))
                )
        session.report = report
        session.web_ok = not report["problem"]
        control.media_fault = not session.web_ok
        control.setup_error = report if control.media_fault else {}
        session.web_checked.set()
        control.notify()
        if session.forced:
            session.mark("profilesComplete")
        if session.forced and any(
            not control.by_rate[default].get(f) for f in routing.BASE
        ):
            control.media_fault = True
            control.setup_error = report | {
                "problem": "codec",
                "failed": [
                    f
                    for f in routing.BASE
                    if not control.by_rate[default].get(f)
                ],
            }
            session.web_ok = False
        control.mark_core_ready()
        await asyncio.to_thread(checks.commit)
    finally:
        control.probing.clear()
        control.notify()


async def _manage(control):
    """Web dependencies never delay the local control socket."""
    await control.startup.web_checked.wait()
    while not control.closing:
        if not control.startup.web_ok:
            control.web_error = "setup"
            await asyncio.sleep(0.25)
            continue
        try:
            web = await startup.paced(
                control.startup, importlib.import_module, __package__ + ".web"
            )
            ctx = web.Context(control)
            control.web_context = ctx
            await _network(ctx)
        except (ImportError, OSError, ValueError):
            control.web_error = "network"
            await asyncio.sleep(1)


async def _repair(control):
    """Only old, frozen indexes are eligible. Do not scan live takes."""
    if not control.store.repairing:
        return
    await control.startup.finished.wait()
    while control.live and not control.closing:
        await asyncio.sleep(1)
    if not control.closing:
        await asyncio.to_thread(control.store.recover, pending_only=True)


async def serve() -> None:
    """Runs until a system stop or removal of the installed application."""
    # Third-party exceptions may include signal URLs. Only sanitized status
    # codes are exposed by the UI.
    logging.disable(logging.CRITICAL)
    os.umask(0o077)
    launched = float(os.environ.get("VOICE_SERVICE_START", time.time()))
    identity = _identity()
    if not identity[-1]:
        return
    started = time.monotonic_ns()
    store = library.Library(
        home.Layout("voice-record").service_path(),
        home.Layout("voice-record", recordings=True)
        .service_path()
        .resolve(strict=True),
        extra=lambda: firmware.dispatch(firmware.HELPER, {"op": "storage"})[
            "bytes"
        ],
    )
    if (store.root / schedule.FILE).exists():
        await schedule.wait_for_accounting(store.budget)
    await asyncio.to_thread(store.pending_recovery)
    recovered = time.monotonic_ns()
    control = engine.Engine(store, {}, launched=launched)
    control.startup.runner = lambda session: _check(control, session)
    control.startup.notify = control.notify
    control.access.launch = control.startup
    probed = time.monotonic_ns()
    control.startup_ms.update(
        recovery=(recovered - started) // 1_000_000,
        settings=(probed - recovered) // 1_000_000,
    )
    check = os.environ.pop("VOICE_CHECK_MS", "")
    if check.isascii() and check.isdigit() and len(check) <= 7:
        control.startup_ms["dependencies"] = int(check)
    control.web_context = None
    life = control.life

    def stop():
        life.closing = True
        life.changed.set()

    for sig in (signal.SIGTERM, signal.SIGINT):
        asyncio.get_running_loop().add_signal_handler(sig, stop)
    listener = await asyncio.start_unix_server(
        lambda r, w: panel(control, r, w), firmware.PANEL, limit=4096
    )
    control.startup_ms["panel"] = (time.monotonic_ns() - probed) // 1_000_000
    control.startup.mark("panel")
    control.startup.launch()
    repair = asyncio.create_task(_repair(control))
    tasks = [
        asyncio.create_task(control.monitor()),
        asyncio.create_task(
            control.schedule.run(control.scheduled_start, control.notify)
        ),
        asyncio.create_task(_manage(control)),
    ]
    try:
        while not life.closing:
            life.changed.clear()
            idle = life.remaining(control.keep_running)
            if (
                idle == 0
                and not control.lock.locked()
                and (
                    not control.web_context
                    or not control.web_context.mutations.locked()
                )
            ):
                break
            try:
                await asyncio.wait_for(life.changed.wait(), min(2, idle or 2))
            except TimeoutError:
                try:
                    same = _identity() == identity
                except OSError:
                    same = False
                if not same or any(task.done() for task in tasks):
                    break
    finally:
        if life.quit_requested:
            await asyncio.sleep(0.05)
        control.life.closing = control.closing = True
        if control.web_context:
            control.web_context.hosts.clear()
            if life.quit_requested:
                lifecycle.notify_websockets(
                    control.web_context.clients | life.logins, phase="draining"
                )
            else:
                for client in list(control.web_context.clients):
                    client.close()
        await life.close_listener(listener)
        await control.startup.close()
        await asyncio.gather(repair, return_exceptions=True)
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        control.access.close()
        await control.shutdown()


if __name__ == "__main__":
    asyncio.run(serve())
