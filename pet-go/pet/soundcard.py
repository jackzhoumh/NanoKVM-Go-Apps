"""Touch-only use of an explicitly selected external USB audio interface."""

from __future__ import annotations

import base64
import io
import os
import stat
import subprocess
import time
import wave
from pathlib import Path

from . import info, rules

ROOT = Path("/sys/class/sound")
LIMIT = 6 * 16000 * 2
TOOLS = {"listen": "/usr/bin/arecord", "speak": "/usr/bin/aplay"}


def devices(direction: str) -> dict[int, tuple]:
    """List physical USB PCM 0 interfaces, excluding gadget and SoC audio."""
    tool = Path(TOOLS[direction])
    if not tool.is_file() or not os.access(tool, os.X_OK):
        return {}
    meta = tool.lstat()
    if not stat.S_ISREG(meta.st_mode) or meta.st_uid or meta.st_mode & 0o022:
        return {}
    suffix = "c" if direction == "listen" else "p"
    result = {}
    for number in range(32):
        card = ROOT / f"card{number}"
        try:
            interface = (card / "device").resolve(strict=True)
            driver = (interface / "driver").resolve(strict=True)
            # USB host audio has a USB interface and vendor attribute.
            # The OEM UAC gadget and virtual cards satisfy neither.
            if (
                driver.name != "snd-usb-audio"
                or not (interface.parent / "idVendor").is_file()
                or (interface / "subsystem").resolve(strict=True).name != "usb"
                or not (card / f"pcmC{number}D0{suffix}").is_dir()
            ):
                continue
            pcm = Path(f"/dev/snd/pcmC{number}D0{suffix}").lstat()
            if stat.S_ISCHR(pcm.st_mode):
                result[number] = (
                    interface.stat().st_ino, pcm.st_rdev, pcm.st_ino,
                )
        except OSError:
            continue
    return result


def wav(pcm: bytes) -> bytes:
    """Frame only complete signed 16-bit samples from this capture."""
    rules.require(0 < len(pcm) <= LIMIT and len(pcm) % 2 == 0)
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as audio:
        audio.setparams((1, 2, 16000, 0, "NONE", ""))
        audio.writeframes(pcm)
    return buffer.getvalue()


def playback(data: bytes) -> tuple[int, bytes]:
    """Reject oversized, compressed, truncated or unsupported audio."""
    with wave.open(io.BytesIO(data), "rb") as audio:
        rate = audio.getframerate()
        frames = audio.getnframes()
        rules.require(
            audio.getnchannels() == 1 and audio.getsampwidth() == 2
            and rate in (16000, 22050, 24000, 44100, 48000)
            and 0 < frames <= rate * 10
        )
        samples = audio.readframes(frames)
        rules.require(len(samples) == frames * 2)
        return rate, samples


def _transfer(direction, number, identity, check, stop, data=b"") -> bytes:
    """Own and reap a single fixed ALSA job, even on revocation."""
    capture = direction == "listen"
    rate, samples = (16000, None) if capture else playback(data)
    rules.require(devices(direction).get(number) == identity and identity)
    args = [
        TOOLS[direction], "-q", "-D", f"hw:{number},0",
        "-t", "raw", "-f", "S16_LE", "-c", "1", "-r", str(rate),
    ]
    if capture:
        args.extend(["-d", "6"])
    with subprocess.Popen(
        args,
        env={"PATH": "/usr/bin:/bin", "LANG": "C"},
        stdin=subprocess.DEVNULL if capture else subprocess.PIPE,
        stdout=subprocess.PIPE if capture else subprocess.DEVNULL,
        stderr=subprocess.DEVNULL, cwd="/",
    ) as process:
        deadline = time.monotonic() + (8 if capture else 12)
        try:
            while time.monotonic() < deadline:
                try:
                    out, _ = process.communicate(samples, timeout=0.2)
                    rules.require(not process.returncode)
                    return out or b""
                except subprocess.TimeoutExpired:
                    samples = None
                check()
                rules.require(devices(direction).get(number) == identity)
                if stop.is_set():
                    if not capture:
                        raise rules.Invalid("播放已停止")
                    process.terminate()
                    out, _ = process.communicate(timeout=1)
                    return out
            raise rules.Invalid("声卡超时")
        finally:
            if process.poll() is None:
                process.kill()
                process.wait()


def run(grant, number, identity, stop, cancelled):
    """Start only after the panel tap and the authenticated web grant."""
    def exchange(action, **fields):
        rules.require(not cancelled.is_set())
        reply = info.dispatch(info.PANEL, {
            "op": "card", "ref": grant["ref"], "action": action, **fields,
        }, timeout=2)
        rules.require(reply.get("ok") is True, "语音授权已失效")
        return reply

    try:
        direction = grant["direction"]
        exchange("start")
        check = lambda: exchange("check")
        if direction == "listen":
            data = wav(_transfer(direction, number, identity, check, stop))
            check()
            for i in range(0, len(data), 16384):
                exchange("chunk", seq=i // 16384,
                         data=base64.b64encode(data[i:i+16384]).decode("ascii"))
            exchange("finish")
            return "请在网页核对文字"
        data = bytearray()
        while True:
            rules.require(not stop.is_set())
            chunk = exchange("read", offset=len(data))
            if chunk.get("wait"):
                time.sleep(0.15)
                continue
            data.extend(base64.b64decode(chunk["data"], validate=True))
            rules.require(len(data) <= 1 << 20)
            if chunk["end"]:
                break
        check()
        _transfer(direction, number, identity, check, stop, bytes(data))
        exchange("finish")
        return "已播报"
    except Exception:
        try:
            info.dispatch(info.PANEL, {
                "op": "card", "ref": grant["ref"], "action": "cancel",
            }, timeout=1)
        except (OSError, ValueError):
            pass
        return "声卡不可用或已停止"
