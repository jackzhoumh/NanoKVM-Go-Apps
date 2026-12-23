"""Isolated codec probes. A native encoder must not abort the manager."""

from __future__ import annotations

import array
import io
import json
import math
import os
import random
import resource
import subprocess
import sys
import time
from functools import lru_cache
from pathlib import Path

import av

from . import audio, routing

# All mic channels must be full band, including the last one. No LFE slots.
LAYOUTS = {
    1: "mono",
    2: "stereo",
    3: "3.0",
    4: "4.0",
    5: "5.0",
    6: "6.0",
    7: "7.0",
    8: "octagonal",
}


def _layout(fmt: str, count: int) -> str:
    if count == 4 and fmt == "opus":
        return "quad"
    return LAYOUTS[count]


@lru_cache(maxsize=80)
def _tone(index: int, rate: int = audio.RATE) -> tuple[bytes, list, list]:
    frequency = 300 + 200 * index
    step = 2 * math.pi * frequency / rate
    sine = [math.sin(i * step) for i in range(rate // 50)]
    data = array.array("h", (round(10000 * x) for x in sine)).tobytes()
    length = rate // 100
    return data, sine[:length], [math.cos(i * step) for i in range(length)]


def _energy(samples, index, rate):
    _, sine, cosine = _tone(index, rate)
    if hasattr(math, "sumprod"):
        return math.hypot(
            math.sumprod(samples, sine), math.sumprod(samples, cosine)
        ) / len(sine)
    return math.hypot(
        sum(x * y for x, y in zip(samples, sine)),
        sum(x * y for x, y in zip(samples, cosine)),
    ) / len(sine)


def _decode(buf: io.BytesIO, count: int, rate: int) -> array.array:
    samples = array.array("h")
    buf.seek(0)
    with av.open(buf, "r") as inp:
        converter = None
        for frame in inp.decode(audio=0):
            if len(frame.layout.channels) != count or frame.sample_rate != rate:
                raise ValueError("layout")
            if frame.format.name == "s16":
                blocks = [frame]
            else:
                if converter is None:
                    converter = av.AudioResampler(
                        format="s16", layout=frame.layout, rate=rate
                    )
                blocks = converter.resample(frame)
            for block in blocks:
                size = block.samples * count * 2
                samples.frombytes(memoryview(block.planes[0])[:size])
    return samples


def _check_wavpack(layout, count, rate, frame_size):
    # Cross a native block with non-repeating full-range samples and a tail.
    buf = io.BytesIO()
    writer = audio.Encoder(buf, "wv", layout, rate)
    length = max(38 * (rate // 50), frame_size + 37)
    data = random.Random(452).randbytes(2 * length * count)
    stride = rate // 50 * count * 2
    try:
        for offset in range(0, len(data), stride):
            writer.write(data[offset : offset + stride])
    finally:
        writer.finish()
    return _decode(buf, count, rate).tobytes() == data


def verify(
    fmt: str, layout: str, rate: int = audio.RATE, details: dict | None = None
) -> bool:
    """Checks the encoder, decoded samples and channel separation."""
    count = len(av.AudioLayout(layout).channels)
    data = audio.interleave(*(_tone(i)[0] for i in range(count)))
    converter = _converter(layout, count, rate)
    buf = io.BytesIO()
    writer = audio.Encoder(buf, fmt, layout, rate)
    lossless = fmt in ("wav", "flac", "alac", "aiff", "wv", "caf")
    reference = bytearray()
    try:
        for _ in range(24 if rate < 16000 else 14):
            block = converter.convert(data) if converter else data
            writer.write(block)
            if lossless:
                reference.extend(block)
        if converter:
            tail = converter.convert(None)
            writer.write(tail)
            if lossless:
                reference.extend(tail)
    finally:
        writer.finish()
    decoded_rate = audio.RATE if fmt == "opus" else rate
    samples = _decode(buf, count, decoded_rate)
    if lossless and samples.tobytes() != reference:
        return False
    if fmt == "wv" and not _check_wavpack(
        layout, count, rate, writer.frame_size
    ):
        return False
    # AAC priming at 8 kHz exceeds 100 ms.
    start = decoded_rate // (5 if rate < 16000 else 10)
    length = decoded_rate // 100
    if len(samples) < (start + length) * count:
        return False
    for i in range(count):
        part = samples[start * count + i : (start + length) * count : count]
        levels = [_energy(part, j, decoded_rate) for j in range(count)]
        if levels[i] < 900 or any(
            level > levels[i] * 0.25 for j, level in enumerate(levels) if j != i
        ):
            return False
    if details is not None:
        details["frameSize"] = writer.frame_size
    return True


def _converter(layout, count, rate):
    if rate == audio.RATE:
        return None
    return audio.RateConverter(layout, count, rate)


def _child(fmt: str, rate: int, limit: int = 8) -> None:
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    if fmt not in audio.FORMATS or sys.byteorder != "little":
        return
    for n in LAYOUTS:
        if n > limit or (fmt == "mp3" and n > 2):
            break
        try:
            details = {}
            if verify(fmt, _layout(fmt, n), rate, details):
                print(n, details["frameSize"], flush=True)
        except Exception:
            continue


def startup_test(key: str) -> dict:
    """Use a short-lived child per format with the AV runtime preloaded."""
    fmt, value = key.split("-", 1)
    hz, _, width = value.partition("-")
    rate = int(hz)
    limit = int(width or "8")
    if not 2 <= limit <= 8:
        raise ValueError("invalid width")
    if fmt not in audio.FORMATS or rate not in routing.rates({"format": fmt}):
        raise ValueError("invalid format")
    # The probe is a dedicated single-threaded process. Do not fork the
    # manager, an encoder, a threaded library, or a running event loop.
    if len(list(Path("/proc/self/task").iterdir())) != 1:
        caps = profile(fmt, rate)
        return {"problem": "" if caps else "codec", "caps": caps}
    rfd, wfd = os.pipe()
    try:
        pid = os.fork()
    except OSError:
        os.close(rfd)
        os.close(wfd)
        raise
    if pid == 0:
        try:
            os.close(rfd)
            os.dup2(wfd, 1)
            os.close(wfd)
            _child(fmt, rate, limit)
            os._exit(0)
        except BaseException:
            os._exit(1)
    os.close(wfd)
    with os.fdopen(rfd) as reader:
        raw = reader.read(1024)
    _, status = os.waitpid(pid, 0)
    caps = _parse_caps(fmt, raw)
    return {"problem": "" if caps and status == 0 else "codec", "caps": caps}


def _parse_caps(fmt: str, raw: str) -> dict:
    accepted = {}
    for row in raw.splitlines():
        n, *size = map(int, row.split())
        if n in LAYOUTS:
            accepted[n] = {
                "layout": _layout(fmt, n),
                "frameSize": size[0] if size else 0,
            }
    return accepted if 1 in accepted and 2 in accepted else {}


def _command(*args: str) -> list[str]:
    return [
        sys.executable,
        "-B",
        *(["-s"] if sys.flags.no_user_site else []),
        "-m",
        "voice.probe",
        *args,
    ]


def profile(fmt: str, rate: int) -> dict[int, dict]:
    """Returns layouts confirmed before an isolated probe stopped."""
    if rate not in routing.rates({"format": fmt}):
        return {}
    try:
        proc = subprocess.run(
            _command(fmt, str(rate)),
            cwd=Path(__file__).resolve().parents[1],
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            timeout=30,
            text=True,
            check=False,
        )
        return _parse_caps(fmt, proc.stdout)
    except (OSError, subprocess.SubprocessError, ValueError):
        pass
    return {}


@lru_cache(maxsize=1)
def profiles() -> dict:
    """Checks the capture rate once. Other rates are probed on demand."""
    result = {}
    for fmt in audio.FORMATS:
        supported = profile(fmt, audio.RATE)
        if supported:
            result[fmt] = supported
    return result


def for_options(options: dict) -> dict:
    """Returns the selected profiles for synchronous offline writers."""
    rate = options.get("sampleRateHz") or audio.RATE
    if rate == audio.RATE:
        return profiles()
    return {
        fmt: profile(fmt, rate)
        for fmt in (options["format"], options["secondary"])
        if fmt
    }


def _trial(outputs: list[dict]) -> None:
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    encoders = []
    inputs = {}
    converters = {}
    for row in outputs:
        keys = tuple(row["channels"])
        count = len(keys)
        rate = row["sampleRateHz"]
        if keys not in inputs:
            inputs[keys] = audio.interleave(
                *(_tone(i)[0] for i in range(count))
            )
            if rate != audio.RATE:
                converters[keys] = _converter(row["layout"], count, rate)
        writer = audio.Encoder(io.BytesIO(), row["format"], row["layout"], rate)
        if writer.frame_size != row["frameSize"]:
            raise ValueError("stale codec profile")
        encoders.append((writer, keys))
    started = time.monotonic()
    for _ in range(20):
        blocks = dict(inputs)
        for keys, converter in converters.items():
            blocks[keys] = converter.convert(inputs[keys])
        for writer, keys in encoders:
            writer.write(blocks[keys])
    tails = {keys: c.convert(None) for keys, c in converters.items()}
    for writer, keys in encoders:
        if keys in tails:
            writer.write(tails[keys])
        writer.finish()
    elapsed = time.monotonic() - started
    peak = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    print(json.dumps([elapsed, peak]))


def _inspect_fragment() -> None:
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    total = 0
    shape = None
    with av.open(sys.stdin.buffer, mode="r") as source:
        for frame in source.decode(audio=0):
            current = (frame.sample_rate, len(frame.layout.channels))
            if shape and shape != current:
                raise ValueError("changed stream")
            shape = current
            total += frame.samples
    if shape and total:
        print(json.dumps([*shape, total]))


def inspect_fragment(path: Path, output: dict) -> tuple[int, int]:
    """Returns rate and samples. Crashes or invalid files raise ValueError."""
    try:
        with path.open("rb") as stream:
            proc = subprocess.run(
                _command("fragment"),
                stdin=stream,
                cwd=Path(__file__).resolve().parents[1],
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
                check=True,
                timeout=120,
            )
        rate, channels, samples = json.loads(proc.stdout)
    except (subprocess.SubprocessError, ValueError) as exc:
        raise ValueError("invalid fragment") from exc
    if (
        rate != output.get("decodedSampleRateHz", audio.RATE)
        or output
        and channels != len(output["channels"])
        or samples <= 0
    ):
        raise ValueError("layout")
    return rate, samples


def ready(plan: dict) -> bool:
    """Checks a bounded synthetic workload before opening the source."""
    available = None
    try:
        for line in Path("/proc/meminfo").read_text().splitlines():
            if line.startswith("MemAvailable:"):
                available = int(line.split()[1])
                break
        workers = len({row["format"] for row in plan["outputs"]})
        if available is not None and available < 16384:
            return False
        check = subprocess.run(
            _command("load"),
            input=json.dumps(plan["outputs"]),
            capture_output=True,
            cwd=Path(__file__).resolve().parents[1],
            timeout=12,
            check=True,
            text=True,
        )
        duration, peak = json.loads(check.stdout)
        # MemAvailable already excludes the resident manager. Account for
        # WebRTC startup, every input queue and both concurrent downloads.
        inputs = sum(s["width"] for s in plan["sources"])
        queue_bytes = inputs * audio.BUFFER_FRAMES * len(audio.SILENCE)
        queues = (queue_bytes + 1023) // 1024
        needed = 16384 + 8192 + queues + 2 * 3 * 128
        needed += peak * workers if workers > 1 else max(4096, peak // 4)
        return duration <= 20 * audio.TICK and (
            available is None or available > needed
        )
    except (OSError, ValueError, subprocess.SubprocessError):
        return False


if __name__ == "__main__":
    if sys.argv[1] == "load":
        _trial(json.load(sys.stdin))
    elif sys.argv[1] == "fragment":
        _inspect_fragment()
    else:
        _child(sys.argv[1], int(sys.argv[2]))
