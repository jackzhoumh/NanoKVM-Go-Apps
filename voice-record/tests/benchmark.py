"""Linux CPU benchmark with WebRTC and WSS senders in a separate process."""

from __future__ import annotations

import argparse
import asyncio
import json
import multiprocessing
import os
import secrets
import statistics
import struct
import time
from pathlib import Path
from unittest import mock

import av
from tornado.httpclient import HTTPRequest
from tornado.websocket import websocket_connect

from lab import Lab, wait_for
from test_recording import tone
from voice import audio, firmware, library, media, probe, sinks, web


async def _upload(socket, widths):
    status = {}

    async def read():
        while (msg := await socket.read_message()) is not None:
            status.update(json.loads(msg))

    reader = asyncio.create_task(read())
    try:
        blocks = [
            audio.interleave(
                *(tone(1000 + 400 * i + 200 * j) for j in range(width))
            )
            for i, width in enumerate(widths)
        ]
        await wait_for(
            lambda: (
                status.get("id")
                and status.get("phase") in ("starting", "recording")
            ),
            30,
        )
        ident = status["id"]
        start = time.monotonic()
        index = 0
        while status.get("id") == ident:
            for number, block in enumerate(blocks, start=1):
                header = struct.pack("<IBB", index, number, widths[number - 1])
                await socket.write_message(
                    bytes.fromhex(ident) + header + block, binary=True
                )
            index += 1
            await asyncio.sleep(
                max(0, start + index * audio.TICK - time.monotonic())
            )
    finally:
        socket.close()
        reader.cancel()
        await asyncio.gather(reader, return_exceptions=True)


async def _sender(pipe):
    async with Lab() as source:
        upload = None
        try:
            while command := await asyncio.to_thread(pipe.recv):
                if command[0] == "mic":
                    _, host, cookie, cert, widths = command
                    headers = {
                        "Origin": "https://" + host,
                        "Cookie": f"{web.SESSION_FIELD}={cookie}",
                    }
                    socket = await websocket_connect(
                        HTTPRequest(
                            "wss://" + host + "/live",
                            headers=headers,
                            ssl_options=firmware.trust(cert),
                        )
                    )
                    await socket.write_message(
                        {"op": "hello", "proof": secrets.token_hex(32)}
                    )
                    for i, width in enumerate(widths, start=1):
                        await socket.write_message(
                            {"op": "arm", "slot": f"mic{i}", "actual": width}
                        )
                    upload = asyncio.create_task(_upload(socket, widths))
                    pipe.send(True)
                elif command == "finish":
                    # Closing must not depend on where the upload is cancelled.
                    socket.close()
                    upload.cancel()
                    await asyncio.gather(upload, return_exceptions=True)
                    upload = None
                    pipe.send(source.calls.count("media_session_create"))
                else:
                    pipe.send(await media.ask(command))
        finally:
            if upload:
                upload.cancel()
                await asyncio.gather(upload, return_exceptions=True)


def _run_sender(pipe):
    asyncio.run(_sender(pipe))


def _memory(pids):
    pss = rss = 0
    for pid in pids:
        path = Path("/proc") / str(pid) / "smaps_rollup"
        for row in path.read_text().splitlines():
            if row.startswith("Pss:"):
                pss += int(row.split()[1])
            if row.startswith("Rss:"):
                rss += int(row.split()[1])
    return pss, rss


def _cpu(pids):
    total = time.process_time()
    for pid in pids[1:]:
        ticks = (
            (Path("/proc") / str(pid) / "stat")
            .read_text()
            .rsplit(")", 1)[1]
            .split()
        )
        total += (int(ticks[11]) + int(ticks[12])) / os.sysconf("SC_CLK_TCK")
    return total


async def _sample(live, workers, args):
    await wait_for(
        lambda: live.cursor >= max(2, args.warmup * 50) or live.stop.is_set(),
        args.warmup + 35,
    )
    if live.stop.is_set():
        raise RuntimeError(live.error or "capture stopped")
    pids = [os.getpid(), *(p.pid for p in workers)]
    if len(workers) != (2 if args.secondary else 0):
        raise RuntimeError("missing worker")
    pss = []
    rss = []
    lag = 0
    start = time.monotonic()
    cpu = _cpu(pids)
    while True:
        if live.stop.is_set() or any(p.poll() is not None for p in workers):
            raise RuntimeError(live.error or "capture stopped")
        current, resident = _memory(pids)
        pss.append(current)
        rss.append(resident)
        lag = max(lag, live.position() - 7 - live.cursor)
        elapsed = time.monotonic() - start
        if elapsed >= args.seconds:
            break
        await asyncio.sleep(min(1, args.seconds - elapsed))
    return {
        "cpuPercent": round((_cpu(pids) - cpu) * 100 / elapsed, 3),
        "medianPssKiB": statistics.median(pss),
        "peakPssKiB": max(pss),
        "peakRssKiB": max(rss),
        "sampledBacklogTicks": lag,
    }


async def _exercise(pipe, args):
    async with Lab() as local:
        app = local.control
        original_ask = media.ask
        original_worker = sinks.Worker
        original_write = library.Take.extend
        workers = []
        sessions = 0
        widths = [int(w) for w in args.widths]
        settings = {
            "format": args.format,
            "secondary": args.secondary,
            "mode": args.mode,
            "minutes": 10,
            "sampleRateHz": args.rate,
            "mics": [
                {"id": f"mic{i + 1}", "channels": 0, "swap": False}
                for i in range(len(widths))
            ],
        }
        # Keep the same benchmark usable on the pre-optimization checkout.
        if not args.rate and "sampleRateHz" not in audio.DEFAULTS:
            settings.pop("sampleRateHz")

        async def remote(op):
            if op not in ("open", "close"):
                return await original_ask(op)
            pipe.send(op)
            return await asyncio.to_thread(pipe.recv)

        def worker(*values):
            instance = original_worker(*values)
            workers.append(instance.process)
            return instance

        def write(take, batch):
            nonlocal first_written, max_write
            before = time.monotonic()
            original_write(take, batch)
            now = time.monotonic()
            first_written = first_written or now
            max_write = max(max_write, now - before)

        def written_or_stopped():
            return first_written or live.stop.is_set()

        with (
            mock.patch.object(media, "ask", remote),
            mock.patch.object(sinks, "Worker", worker),
            mock.patch.object(library.Take, "extend", write),
        ):
            await app.command({"op": "settings", "settings": settings})
            await wait_for(lambda: not app.status().get("ratePending"), 65)
            for _ in range(args.repeat):
                workers.clear()
                first_written = max_write = 0
                pipe.send(
                    (
                        "mic",
                        local.host,
                        local.proof,
                        (local.root / "public.crt").read_text(),
                        widths,
                    )
                )
                if not await asyncio.to_thread(pipe.recv):
                    raise RuntimeError("microphone setup failed")
                await wait_for(lambda: len(app.links) == len(widths))
                start = time.monotonic()
                await app.command({"op": "start"})
                live = app.live
                await wait_for(written_or_stopped, 35)
                stats = await _sample(live, workers, args)
                await app.command({"op": "stop", "id": live.ident})
                await wait_for(lambda: app.live is None, 45)
                pipe.send("finish")
                count = await asyncio.to_thread(pipe.recv)
                await wait_for(lambda: not app.links)
                entry = app.store.read(live.ident)
                assert entry["state"] == "saved", entry["state"]
                gaps = []
                for page in range(entry.get("eventPages", 0) + 1):
                    gaps.extend(app.store.detail(live.ident, page)["gaps"])
                for path, row in zip(
                    app.store.files(live.ident), entry["files"], strict=True
                ):
                    with av.open(str(path)) as buf:
                        samples = sum(f.samples for f in buf.decode(audio=0))
                    rate = row.get("decodedSampleRateHz", 48000)
                    assert (
                        abs(samples - (row["to"] - row["from"]) * rate // 50)
                        <= 2048
                    )
                stats.update(
                    firstWriteSeconds=round(first_written - start, 3),
                    maxWriteMs=round(max_write * 1000, 3),
                    mediaSessions=count - sessions,
                    audioBytes=entry["size"],
                    ticks=entry["ticks"],
                    gaps=len(gaps),
                    interiorFrames=sum(
                        g["to"] - g["from"]
                        for g in gaps
                        if g["from"] and g["to"] < entry["ticks"]
                    ),
                )
                print(json.dumps(stats), flush=True)
                assert count == sessions + 1 and not stats["interiorFrames"]
                sessions = count
                app.store.manage(live.ident, None)


def main() -> None:
    """Measures the local recording process and its actual encoder children."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--format", choices=audio.FORMATS, default="m4a")
    parser.add_argument("--secondary", choices=audio.FORMATS, default="")
    parser.add_argument("--mode", choices=audio.MODES, default="stereo")
    parser.add_argument(
        "--widths", default="1", help="One digit per mic, e.g. 222"
    )
    parser.add_argument("--rate", type=int, default=0)
    parser.add_argument("--seconds", type=int, default=20)
    parser.add_argument("--warmup", type=int, default=2)
    parser.add_argument("--repeat", type=int, default=3)
    args = parser.parse_args()
    if (
        not 1 <= len(args.widths) <= 3
        or set(args.widths) - set("12")
        or args.seconds <= 0
        or args.warmup < 0
        or args.repeat <= 0
    ):
        parser.error("Invalid widths or duration")
    probe.profiles()
    ctx = multiprocessing.get_context("fork")
    pipe, child = ctx.Pipe()
    process = ctx.Process(target=_run_sender, args=(child,), daemon=True)
    process.start()
    child.close()
    try:
        asyncio.run(_exercise(pipe, args))
    finally:
        if process.is_alive():
            pipe.send(None)
        process.join(5)
        if process.is_alive():
            process.terminate()
            process.join()
        pipe.close()


if __name__ == "__main__":
    main()
