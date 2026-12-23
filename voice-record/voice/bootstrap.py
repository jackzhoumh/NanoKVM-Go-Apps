"""Offline startup checks and a local panel for missing libraries."""

from __future__ import annotations

import asyncio
import importlib
import importlib.machinery
import json
import os
import socket
import ssl
import struct
import subprocess
import sys
import tempfile
import time
from pathlib import Path

from shared import dependencies, home, lifecycle, quota, schedule

from . import firmware, routing

APP = Path(__file__).resolve().parents[1]
REQUIRED = ("av", "aiortc", "cryptography", "tornado", "audioop")
# Import name -> distribution and potential Debian provider. An installed but
# broken extension must be diagnosed rather than reinstalled under another name.
PROVIDERS = {
    "audioop": ("audioop-lts", "python3-audioop-lts"),
    "av": ("av", "python3-av"),
    "aiortc": ("aiortc", "python3-aiortc"),
    "cryptography": ("cryptography", "python3-cryptography"),
    "tornado": ("tornado", "python3-tornado"),
    "aioice": ("aioice", "python3-aioice"),
    "dns": ("dnspython", "python3-dnspython"),
    "ifaddr": ("ifaddr", "python3-ifaddr"),
    "pyee": ("pyee", "python3-pyee"),
    "pylibsrtp": ("pylibsrtp", "python3-pylibsrtp"),
    "OpenSSL": ("pyOpenSSL", "python3-openssl"),
    "cffi": ("cffi", "python3-cffi"),
    "pycparser": ("pycparser", "python3-pycparser"),
    "typing_extensions": ("typing-extensions", "python3-typing-extensions"),
    "google_crc32c": ("google-crc32c", "python3-google-crc32c"),
}


async def _rtc() -> None:
    from aiortc import RTCConfiguration, RTCPeerConnection

    peer = RTCPeerConnection(RTCConfiguration(iceServers=[]))
    try:
        peer.addTransceiver("audio", direction="recvonly")
        sdp = (await peer.createOffer()).sdp.lower()
        if "opus/48000" not in sdp or "a=recvonly" not in sdp:
            raise ValueError("Opus is unavailable")
    finally:
        await peer.close()


async def _https() -> None:
    """Exchanges a local HTTPS request without opening any TCP listener."""
    from . import engine, library, server, web

    with tempfile.TemporaryDirectory() as directory:
        root = Path(directory)
        names = [firmware.LOOPBACK]
        context, _ = server.tls(root, names)
        app = web.application(
            web.Context(engine.Engine(library.Library(root), profiles={}))
        )
        if not app:
            raise ValueError("web")
        # The probe owns this temporary pair and trusts just its public part.
        from cryptography import x509
        from cryptography.hazmat.primitives import serialization

        public = x509.load_pem_x509_certificate((root / "web.pem").read_bytes())
        trust = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        trust.load_verify_locations(
            cadata=public.public_bytes(serialization.Encoding.PEM).decode()
        )
        trust.verify_flags |= ssl.VERIFY_X509_PARTIAL_CHAIN
        left, right = socket.socketpair()
        left.setblocking(False)
        right.setblocking(False)

        async def reply(reader, writer):
            try:
                await reader.readuntil(b"\r\n\r\n")
                writer.write(b"HTTP/1.1 204 No Content\r\n\r\n")
                await writer.drain()
            finally:
                writer.close()

        loop = asyncio.get_running_loop()
        protocol = asyncio.StreamReaderProtocol(
            asyncio.StreamReader(), client_connected_cb=reply
        )
        async with asyncio.timeout(5):
            accept = loop.connect_accepted_socket(
                lambda: protocol, left, ssl=context
            )
            dial = asyncio.open_connection(
                sock=right, ssl=trust, server_hostname=names[0]
            )
            (transport, _), (reader, writer) = await asyncio.gather(
                accept, dial
            )
            try:
                writer.write(b"GET / HTTP/1.1\r\nHost: localhost\r\n\r\n")
                await writer.drain()
                if not (await reader.readline()).startswith(b"HTTP/1.1 204"):
                    raise ValueError("HTTPS")
            finally:
                writer.close()
                transport.close()


def _check_meter(package, installed: dict) -> None:
    # Reject a namesake or the obsolete built-in even if its API is similar.
    if installed.get("audioop", {}).get("version", "unknown") == "unknown":
        raise ImportError("audioop-lts")
    extension = importlib.import_module("audioop._audioop")
    if (
        package.max is not extension.max
        or not extension.__file__.endswith(
            tuple(importlib.machinery.EXTENSION_SUFFIXES)
        )
        or package.max(bytes(16), 2) != 0
        or package.max(struct.pack("<hh", -32768, 1), 2) != 32768
        or package.max(struct.pack("<hh", -256, 1), 2) != 256
    ):
        raise ImportError("audioop-lts")


def inspect_runtime(*, codecs: bool = True) -> dict:
    """Checks the real service environment, returning only sanitized facts."""
    installed = dependencies.inventory(PROVIDERS)
    missing = set()
    failed = [n for n, v in installed.items() if v.get("problem")]
    shadow = bool(failed)
    for module in REQUIRED:
        if module in failed:
            continue
        try:
            package = importlib.import_module(module)
            if module == "audioop":
                _check_meter(package, installed)
        except ModuleNotFoundError as exc:
            name = exc.name or ""
            if name in PROVIDERS and name not in installed:
                missing.add(name)
            else:
                failed.append(module)
        except Exception:  # noqa: BLE001 - classify native import failures
            failed.append(module)
    result = {
        "missing": sorted(missing),
        "installed": installed,
        **dependencies.runtime(),
        "problem": "broken" if failed else "missing" if missing else "",
        "failed": failed,
    }
    if shadow:
        result["problem"] = "shadow"
    if failed or missing:
        return result
    try:
        result["problem"] = "codec"
        from . import audio, probe, routing

        result["failed"] = [
            fmt
            for fmt in (routing.BASE if codecs else ())
            if not all(
                probe.verify(fmt, layout) for layout in ("mono", "stereo")
            )
        ]
        if result["failed"]:
            return result
        audio.Mixer().combine(audio.SILENCE, audio.SILENCE)
        result["problem"] = "rtc"
        asyncio.run(_rtc())
        result["problem"] = "tls"
        asyncio.run(_https())
    except Exception:  # noqa: BLE001 - return only the failed stage
        return result
    result["problem"] = ""
    return result


def _minimum() -> dict:
    """Check mandatory providers before opening the service or any website."""
    installed = dependencies.inventory(PROVIDERS)
    missing = sorted(set(REQUIRED) - installed.keys())
    failed = [k for k, v in installed.items() if v.get("problem")]
    problem = "shadow" if failed else "missing" if missing else ""
    if not problem:
        for name in ("audioop", "av"):
            try:
                module = importlib.import_module(name)
                if name == "audioop":
                    _check_meter(module, installed)
            except Exception:
                failed.append(name)
                problem = "broken"
    return dict(
        installed=installed,
        missing=missing,
        failed=failed,
        problem=problem,
        **dependencies.runtime(),
    )


def check(*, minimum: bool = False) -> dict:
    """Runs native checks in isolation so broken ABIs cannot crash the UI."""
    try:
        proc = subprocess.run(
            [
                sys.executable,
                "-B",
                "-s",
                "-m",
                "voice.bootstrap",
                "minimum" if minimum else "probe",
            ],
            cwd=APP,
            timeout=15 if minimum else 50,
            capture_output=True,
            check=True,
        )
        return json.loads(proc.stdout)
    except subprocess.TimeoutExpired:
        return {"problem": "timeout", "missing": [], "failed": []}
    except (OSError, ValueError, subprocess.SubprocessError):
        return {"problem": "broken", "missing": [], "failed": []}


async def wait_for_packages(report: dict) -> bool:
    """Serves status while a separate low-privilege child retests the ABI."""
    path = Path(firmware.PANEL)
    inode = APP.stat().st_ino
    ready = asyncio.Event()
    life = lifecycle.Lifetime()
    background = False
    if os.environ.get("STATE_DIRECTORY"):
        config = home.Layout("voice-record").service_path() / "settings.json"
        try:
            run = routing.preferences(json.loads(config.read_bytes()))[1]
            background = run["backgroundEnabled"]
        except FileNotFoundError:
            background = True
        except (ValueError, TypeError, OSError):
            pass
    lock = asyncio.Lock()
    usage = None
    calendar = None
    watcher = None

    def budget():
        return quota.Budget(
            home.Layout("voice-record").service_path(),
            home.Layout("voice-record", recordings=True).service_path(),
            lambda: firmware.dispatch(firmware.HELPER, {"op": "storage"})[
                "bytes"
            ],
        )

    if os.environ.get("STATE_DIRECTORY") and os.path.lexists(
        config.parent / schedule.FILE
    ):
        usage = await asyncio.to_thread(budget)
        await schedule.wait_for_accounting(usage)
        calendar = await asyncio.to_thread(
            schedule.Schedule,
            budget=usage,
            launched=float(os.environ.get("VOICE_SERVICE_START", time.time())),
        )

        async def unavailable(end):
            raise ValueError("unavailable")

        watcher = asyncio.create_task(calendar.run(unavailable, lambda: None))

    async def handle(reader, writer):
        nonlocal report, usage
        try:
            peer = writer.get_extra_info("socket").getsockopt(
                socket.SOL_SOCKET, socket.SO_PEERCRED, 12
            )
            uid = struct.unpack("3i", peer)[1]
            if uid not in (0, os.geteuid()):
                return
            request = json.loads(await asyncio.wait_for(reader.readline(), 2))
            if request.get("op") == "hold" and uid == 0:
                await lifecycle.register(
                    life, reader, writer, request.get("kind")
                )
                return
            if (
                request.get("op") in ("launchingJob", "launchFailed")
                and uid == 0
            ):
                life.launching_job(request["op"] == "launchingJob")
                writer.write(b'{"accepted":true}\n')
                await writer.drain()
                return
            if request.get("op") == "quit" and request.get("confirm") is True:
                ok, reason = life.begin_quit(request.get("serviceInstance"))
                if ok:
                    life.mark_quit("draining")
                writer.write(
                    json.dumps(
                        {"accepted": ok, "quitPhase": reason}
                    ).encode()
                    + b"\n"
                )
                await writer.drain()
                return
            if request == {"op": "recheck"} and uid == 0:
                async with lock:
                    report = await asyncio.to_thread(check)
            elif request in (
                {"op": "storage"},
                {"op": "clearlogs", "confirm": True},
            ):
                if usage is None:
                    usage = await asyncio.to_thread(budget)
                result = await asyncio.to_thread(
                    usage.clear
                    if request["op"] == "clearlogs"
                    else usage.refresh
                )
                writer.write(json.dumps(result).encode() + b"\n")
                await writer.drain()
                return
            elif request != {"op": "status"}:
                return
            response = {"mcp": "checking", "id": "", "setup": report}
            response.update(life.state(False))
            if calendar:
                response.update(calendar.state())
            writer.write(json.dumps(response).encode() + b"\n")
            await writer.drain()
        except (ValueError, OSError):
            pass
        finally:
            writer.close()
            if not report["problem"]:
                ready.set()

    listener = await asyncio.start_unix_server(handle, path, limit=512)
    try:
        while (APP / "main.py").is_file() and (APP / "app.json").is_file():
            if (
                life.closing
                or APP.stat().st_ino != inode
                or life.remaining(background) == 0
            ):
                break
            try:
                await asyncio.wait_for(ready.wait(), 1)
                if not life.first_use:
                    os.environ.pop("NANOKVM_BOOT", None)
                return True
            except TimeoutError:
                pass
    finally:
        await life.close_listener(listener)
        if watcher:
            watcher.cancel()
            await asyncio.gather(watcher, return_exceptions=True)
        path.unlink(missing_ok=True)
    return False


def main() -> None:
    """Executes the media server only once the service UID passes its probe."""
    os.umask(0o077)
    if sys.argv[1:] == ["minimum"]:
        print(json.dumps(_minimum()))
        return
    if sys.argv[1:] == ["probe"]:
        print(json.dumps(inspect_runtime()))
        return
    launched = time.time()
    started = time.monotonic_ns()
    os.environ["VOICE_SERVICE_START"] = str(launched)
    result = check(minimum=True)
    os.environ["VOICE_CHECK_MS"] = str(
        (time.monotonic_ns() - started) // 1_000_000
    )
    if not result.get("problem") and os.environ.get("STATE_DIRECTORY"):
        # Reuse the verified interpreter and already loaded standard library.
        # A package replacement in the guided path must still exec afresh.
        from . import server

        asyncio.run(server.serve())
        return
    if not result.get("problem") or asyncio.run(wait_for_packages(result)):
        # Missing libraries during a due window must never authorize backfill.
        os.environ["VOICE_SERVICE_START"] = str(
            time.time() if result.get("problem") else launched
        )
        os.execv(
            sys.executable, [sys.executable, "-B", "-s", "-m", "voice.server"]
        )


if __name__ == "__main__":
    main()
