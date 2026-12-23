"""Optional real-time recording test with synthetic loopback audio."""

import argparse
import asyncio
import functools
import threading
from contextlib import ExitStack, contextmanager
from unittest import mock
import resource
import time

import av
from lab import Lab, wait_for
from test_recording import tone
from voice import audio, library, routing, sinks


@contextmanager
def diagnostics(enabled: bool):
    """Trace long calls and scheduler gaps without retaining audio or paths."""
    if not enabled:
        yield
        return
    start = time.monotonic()
    stop = threading.Event()

    def report(op, seconds, status):
        print("timing", op, status, round(time.monotonic() - start, 3),
              round(seconds, 3), flush=True)

    def trace(function):
        @functools.wraps(function)
        def measure(*args, **kwargs):
            then = time.monotonic()
            try:
                value = function(*args, **kwargs)
            except Exception as error:
                report(function.__name__, time.monotonic() - then,
                       type(error).__name__)
                raise
            elapsed = time.monotonic() - then
            if elapsed > 0.1:
                report(function.__name__, elapsed, "slow")
            return value

        return measure

    def observe():
        last = time.monotonic()
        while not stop.wait(0.05):
            now = time.monotonic()
            if now - last > 0.12:
                report("schedulerGap", now - last, "slow")
            last = now

    with ExitStack() as stack:
        for owner, keys in (
            (sinks.Worker, ("write", "flush", "renew", "begin", "finish")),
            (library.Take, ("_check_space", "_append", "_save", "extend", "_commit")),
        ):
            for key in keys:
                stack.enter_context(mock.patch.object(
                    owner, key, trace(getattr(owner, key))
                ))
        thread = threading.Thread(target=observe, daemon=True)
        thread.start()
        try:
            yield
        finally:
            stop.set()
            thread.join()


async def exercise(
    seconds: int,
    extension: str,
    mode: str,
    secondary: str = "",
    microphones: int = 1,
    rate: int = 0,
) -> None:
    """Checks one media subscription over segment rollovers."""
    async with Lab() as lab:
        app = lab.control
        await app.command(
            {
                "op": "settings",
                "settings": {
                    "format": extension,
                    "mode": mode,
                    "minutes": 10,
                    "secondary": secondary,
                    "sampleRateHz": rate,
                    "mics": [
                        {"id": f"mic{i + 1}", "channels": 0, "swap": False}
                        for i in range(microphones)
                    ],
                },
            }
        )
        for n in range(microphones):
            app.claim(object(), str(n + 1), f"mic{n + 1}", {"actual": 1})
        await wait_for(lambda: not app.status()["ratePending"], 65)
        await app.command({"op": "start"})
        await wait_for(lambda: app.live and app.live.cursor > 1)
        active = app.live
        start = time.monotonic()
        cpu = time.process_time()
        mics = [tone(1000 + i * 200) for i in range(microphones)]
        index = 0
        while app.live and active.cursor < seconds * 50:
            await asyncio.sleep(0.02)
            slot = active.position()
            while index <= slot:
                for i, mic in enumerate(mics):
                    active.microphone(index, mic, f"mic{i + 1}")
                index += 1
            if time.monotonic() - start > seconds + 20:
                raise TimeoutError()
        await app.shutdown()
        elapsed = time.monotonic() - start
        cpu_used = time.process_time() - cpu
        peak = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
        entry = app.store.read(active.ident)
        print(f"耗时 {elapsed:.2f} s，CPU {cpu_used:.2f} s，峰值 {peak} KiB")
        gaps = []
        for cursor in range(entry["eventPages"] + 1):
            gaps.extend(app.store.detail(active.ident, cursor)["gaps"])
        interior = [
            gap
            for gap in gaps
            if gap["from"] > 0 and gap["to"] < entry["ticks"]
        ]
        print("总帧数", entry["ticks"], "缺失区间数", len(gaps))
        print("前十个缺失区间", gaps[:10])
        print("段内缺失帧数", sum(g["to"] - g["from"] for g in interior))
        print("媒体会话数", lab.calls.count("media_session_create"))
        print(
            "被控端缺失帧数",
            sum(
                gap["to"] - gap["from"]
                for gap in gaps
                if gap["channel"] == "speaker"
            ),
        )
        assert entry["state"] == "saved", (
            entry["state"],
            active.error,
            entry["errors"],
            active.cursor,
            active.stop_tick,
            entry["ticks"],
        )
        assert entry["ticks"] >= seconds * 50
        assert lab.calls.count("media_session_create") == 1
        paths = app.store.files(active.ident)
        segments = (entry["ticks"] + 29999) // 30000
        assert len(paths) == segments * len(entry["plan"]["outputs"])
        for path, part in zip(paths, entry["files"], strict=True):
            with av.open(str(path)) as buf:
                decoded_rate = part["decodedSampleRateHz"]
                assert buf.streams.audio[0].rate == decoded_rate
                actual = sum(f.samples for f in buf.decode(audio=0))
            expected = (part["to"] - part["from"]) * decoded_rate // 50
            assert abs(actual - expected) <= 2048
            print(path.name, actual, "samples")
        assert not interior, "interior audio loss"


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--seconds", type=int, default=610)
    parser.add_argument("--format", choices=audio.FORMATS, default="m4a")
    parser.add_argument("--mode", choices=audio.MODES, default="mix")
    parser.add_argument("--secondary", choices=audio.FORMATS, default=None)
    parser.add_argument("--mics", type=int, choices=(1, 2, 3), default=1)
    parser.add_argument(
        "--rate", type=int, choices=(0, *routing.RATES), default=0
    )
    parser.add_argument("--timings", action="store_true",
                        help="另记超过 100 毫秒的操作及调度停顿")
    args = parser.parse_args()
    if args.seconds < 1:
        parser.error("Duration must be positive")
    with diagnostics(args.timings):
        asyncio.run(
            exercise(
                args.seconds,
                args.format,
                args.mode,
                args.secondary or "",
                args.mics,
                args.rate,
            )
        )
