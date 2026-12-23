"""Read-only phone transports. Pairing only starts on an operator request."""

import asyncio
import contextlib
import json
import os
import re
import struct
import subprocess
import time
from pathlib import Path

from . import remote, rules

ADB_SAMPLE = """echo @cpu
if test -r /proc/stat; then head -n 16 /proc/stat; else dumpsys -t 2 cpuinfo | grep TOTAL; fi
echo @mem; cat /proc/meminfo
echo @disk; df -k /data
echo @net; cat /proc/net/dev
echo @battery; dumpsys -t 2 battery
echo @wifi; cmd wifi status
echo @temps; dumpsys -t 2 thermalservice | grep 'Temperature{'
true"""
ADB_DETAIL = """echo @system
for k in ro.product.manufacturer ro.product.model ro.build.version.release ro.build.version.sdk ro.hardware ro.soc.model ro.product.cpu.abilist ro.serialno; do echo "$k $(getprop "$k")"; done
uname -a
echo @screen; wm size; wm density; dumpsys -t 2 display | grep 'DisplayDeviceInfo{'
echo @usb; dumpsys -t 2 usb | grep -E 'mCurrentFunctions|manufacturer_name|product_name|vendor_id|product_id'
echo @network; ip addr; ip route
echo @disk; df -k
true"""
ADB_PS = "ps -A -o PID,%CPU,RSS,S,ETIME,NAME"


class Android:
    """Dedicated local ADB server per paired device with a private runtime home."""

    def __init__(self, key, cfg, private):
        self.cfg = cfg
        self.root = remote.RUNTIME / key
        self.root.mkdir(mode=0o700, exist_ok=True)
        home = self.root / ".android"
        home.mkdir(mode=0o700, exist_ok=True)
        self.key = home / "adbkey"
        if private.get("adbKey"):
            self.key.write_text(private["adbKey"])
            self.key.chmod(0o600)
        self.peer = cfg["host"] + ":" + str(cfg["port"])
        self.connected = False
        self.previous = {}

    def _run(self, *args, content=b"", timeout=9):
        return remote.run(
            [
                "/usr/bin/adb",
                "-L",
                "localfilesystem:" + str(self.root / "adb.sock"),
                *args,
            ],
            content,
            remote.ENV
            | {
                "HOME": str(self.root),
                "ANDROID_USER_HOME": str(self.root / ".android"),
                "ADB_MDNS_AUTO_CONNECT": "0",
                "TMPDIR": str(self.root),
            },
            timeout,
        )

    def pair(self, port, code):
        rules.integer(port, 1, 65535)
        rules.require(re.fullmatch("[0-9]{6}", code))
        result = self._run(
            "pair",
            self.cfg["host"] + ":" + str(port),
            content=(code + "\n").encode(),
            timeout=25,
        )
        rules.require(
            "successfully paired" in result.lower(),
            "配对失败，请核对配对端口和验证码",
        )
        return self.key.read_text()

    def reset_rates(self) -> None:
        """Forgets counters collected before a connection gap."""
        self.previous.clear()

    def get(self, task):
        if not self.key.is_file():
            raise PermissionError
        if not self.connected:
            msg = self._run("connect", self.peer)
            if "connected to " not in msg:
                raise ConnectionError
            self.connected = True
        try:
            raw = self._run(
                "-s", self.peer, "shell", (ADB_SAMPLE, ADB_DETAIL, ADB_PS)[task]
            )
            if task == 1:
                return remote.sections(raw)
            if task == 2:
                return remote.process_rows(raw)
            m = remote.system(raw, self.previous)
            if not m:
                raise ConnectionError
            for k, v in re.findall(
                r"(?m)^\s*(temperature|level|voltage):\s*(\d+)",
                m.get("battery", ""),
            ):
                m[
                    {
                        "temperature": "batteryC",
                        "level": "batteryPct",
                        "voltage": "batteryMv",
                    }[k]
                ] = int(v) / (10 if k == "temperature" else 1)
            return m
        except (OSError, subprocess.SubprocessError):
            self.connected = False
            self.previous.clear()
            raise

    def close(self):
        if (self.root / "adb.sock").exists():
            with contextlib.suppress(OSError, subprocess.SubprocessError):
                self._run("kill-server", timeout=3)
        for name in ("adbkey", "adbkey.pub", "adb_known_hosts.pb"):
            (self.root / ".android" / name).unlink(missing_ok=True)


async def native(request):
    """Select the interpreter ABI rather than the advertised processor type."""
    if os.uname().machine not in ("aarch64", "armv7l", "armv8l", "arm64"):
        raise OSError("unsupported ABI")
    arch = "armv7" if struct.calcsize("P") == 4 else "aarch64"
    path = Path(__file__).resolve().parents[1] / "assets/bin" / ("ios-" + arch)
    child = await asyncio.create_subprocess_exec(
        str(path),
        stdin=asyncio.subprocess.PIPE,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.DEVNULL,
        limit=remote.MAX,
        env=remote.ENV,
    )
    try:
        child.stdin.write(json.dumps(request).encode() + b"\n")
        await child.stdin.drain()
        child.stdin.close()
        while line := await child.stdout.readline():
            yield json.loads(line)
    finally:
        if child.returncode is None:
            with contextlib.suppress(ProcessLookupError):
                child.terminate()
        try:
            await asyncio.wait_for(child.wait(), 3)
        except TimeoutError:
            with contextlib.suppress(ProcessLookupError):
                child.kill()
            await child.wait()


class IOS:
    """Maintain a single live stream, retaining only the latest observations."""

    def __init__(self, cfg, private):
        self.cfg = cfg
        self.pair = private.get("iosPair", {})
        self.data = {}
        self.last = 0
        self.task = None
        self.frame = 0
        self.delivered = {}
        self.changed = asyncio.Event()
        self.starting = asyncio.Lock()
        self.interval = cfg["intervalMs"]
        if cfg["processes"]:
            self.interval = min(
                self.interval, cfg.get("processSeconds", 30) * 1000
            )

    async def _stream(self):
        async for part in native(
            {
                "host": self.cfg["host"],
                "interval": self.interval,
                "processes": self.cfg["processes"],
                "pair": self.pair["pair"],
            }
        ):
            # Each native line is a complete observation, including nulls.
            # Dropping empty fields would silently repeat old process rows.
            if not isinstance(part, dict):
                raise ValueError("sample")
            self.data = part
            self.last = time.monotonic()
            self.frame += 1
            self.changed.set()

    async def get(self, task):
        if not self.pair:
            raise PermissionError
        if task == 1:
            return {k: self.pair[k] for k in ("name", "model")}
        async with self.starting:
            if self.task and (
                self.task.done()
                or time.monotonic() - self.last > max(20, self.interval * 0.003)
            ):
                await self.close()
            if not self.task:
                self.last = time.monotonic()
                self.task = asyncio.create_task(self._stream())
                self.task.add_done_callback(lambda _: self.changed.set())
        if self.frame == self.delivered.get(task, 0):
            self.changed.clear()
            await asyncio.wait_for(self.changed.wait(), 3)
        if self.frame == self.delivered.get(task, 0):
            raise ConnectionError
        self.delivered[task] = self.frame
        if task == 2:
            if "processes" not in self.data:
                raise NotImplementedError
            if self.data["processes"] is None:
                raise PermissionError
            return [
                dict(
                    pid=r["pid"],
                    **{k: v for k, v in r["values"].items() if k != "pid"},
                )
                for r in self.data["processes"]
            ]
        result = {
            k: self.data[k] for k in ("system", "cpu") if self.data.get(k)
        }
        if not result:
            raise ConnectionError
        cpu = result.get("cpu", {}).get("CPU_TotalLoad")
        if type(cpu) in (float, int) and 0 <= cpu <= 1:
            result["cpuPct"] = 100 * cpu
        return result

    async def close(self):
        if self.task:
            self.task.cancel()
            await asyncio.gather(self.task, return_exceptions=True)
            self.task = None
            self.data = {}
            self.frame = 0
            self.delivered.clear()


class Browsers:
    """A one-use code becomes a revocable, upload-only connection ticket."""

    def __init__(self):
        self.codes = {}
        self.tickets = {}
        self.live = {}
        self.sequence = 0
        self.pending = {}

    def invite(self, key):
        import secrets

        self.revoke(key)
        code = str(secrets.randbelow(90000000) + 10000000)
        while code in self.codes:
            code = str(secrets.randbelow(90000000) + 10000000)
        self.codes[code] = (key, time.monotonic() + 120)
        return code

    def attach(self, proof, peer):
        import secrets

        rules.require(isinstance(proof, str))
        if proof in self.codes:
            key, until = self.codes.pop(proof)
            rules.require(time.monotonic() <= until)
            proof = secrets.token_urlsafe(32)
            self.tickets[proof] = key
        key = self.tickets.get(proof)
        rules.require(key)
        if key in self.live:
            self.detach(key, self.live[key])
        self.live[key] = peer
        return key, proof

    def detach(self, key: str, peer: object) -> None:
        """Retires one connection and releases only its outstanding sample."""
        if key not in self.live or self.live[key] is not peer:
            return
        self.live.pop(key)
        pending = self.pending.pop(key, None)
        if pending and not pending[1].done():
            pending[1].set_exception(ConnectionError())
        peer.close(1008)

    def revoke(self, key):
        for code, (who, _) in list(self.codes.items()):
            if who == key:
                self.codes.pop(code)
        for token, who in list(self.tickets.items()):
            if who == key:
                self.tickets.pop(token)
        if key in self.live:
            self.detach(key, self.live[key])

    async def request(self, key):
        if key not in self.live:
            raise ConnectionError
        self.sequence += 1
        seq = self.sequence
        future = asyncio.get_running_loop().create_future()
        if key in self.pending:
            raise RuntimeError("sample pending")
        self.pending[key] = (seq, future)
        try:
            await self.live[key].write_message({"sample": seq})
            return await asyncio.wait_for(future, 3)
        finally:
            if self.pending.get(key) == (seq, future):
                self.pending.pop(key)
            if future.done() and not future.cancelled():
                future.exception()

    def submit(self, key, peer, message):
        if self.live.get(key) != peer or key not in self.pending:
            return
        seq, future = self.pending[key]
        if message.get("sequence") != seq or future.done():
            return
        fields = {}
        for k, v in message["values"].items():
            if (
                k
                in (
                    "screenWidth",
                    "screenHeight",
                    "viewportWidth",
                    "viewportHeight",
                    "scale",
                    "cores",
                    "ramHintGiB",
                    "batteryPct",
                    "downlinkMbps",
                    "rttMs",
                )
                and type(v) in (float, int)
                and 0 <= v <= 1000000
            ):
                fields[k] = v
            if k in (
                "platform",
                "browser",
                "visibility",
                "network",
                "orientation",
                "charging",
            ):
                fields[k] = rules.label(v, 512)
        rules.require(fields)
        future.set_result(fields)
