"""Only the package supplies executable code. Price snapshots are data."""

from __future__ import annotations

import asyncio
import hashlib
import platform
import secrets
import subprocess
import time
from http.client import HTTPException, HTTPSConnection
from pathlib import Path

from shared import cleanup, deployment, storage

from . import fees, rules
from .rules import require

ASSETS = Path(__file__).resolve().parents[1] / "assets"
HOST = "genai-prices.pydantic.dev"
PATH = "/v1/prices"
SOURCE = "https://" + HOST + PATH


def binaries() -> dict:
    """Resolve the relay from the package using the actual process ABI."""
    import struct

    name = platform.machine()
    bits = struct.calcsize("P") * 8
    if bits == 32 and name in ("armv7l", "armv8l", "aarch64"):
        name = "armv7"
    elif bits != 64 or name not in ("aarch64", "x86_64"):
        raise rules.Invalid("尚未支持该设备架构")
    return {"relay": ASSETS / "bin" / ("relay-" + name)}


def download() -> bytes:
    """Read one bounded HTTPS response without credentials or redirects."""
    end = time.monotonic() + 25
    conn = HTTPSConnection(HOST, timeout=10)
    try:
        conn.request(
            "GET",
            PATH,
            headers={
                "Accept": "application/json",
                "Accept-Encoding": "identity",
                "User-Agent": "genai-prices-go/" + fees.VERSION.lstrip("v"),
            },
        )
        with conn.getresponse() as response:
            require(response.status == 200, "官方价目下载失败")
            require(response.headers.get_content_type() == "application/json")
            require(
                response.getheader("Content-Encoding", "identity") == "identity"
            )
            length = response.getheader("Content-Length")
            if length is not None:
                require(0 < int(length) <= rules.PRICE_LIMIT)
            data = bytearray()
            while True:
                remaining = end - time.monotonic()
                require(remaining > 0, "下载超时")
                if conn.sock:
                    conn.sock.settimeout(min(remaining, 10))
                chunk = response.read1(65536)
                if not chunk:
                    break
                require(len(data) + len(chunk) <= rules.PRICE_LIMIT)
                data.extend(chunk)
            require(length is None or len(data) == int(length))
            return bytes(data)
    finally:
        conn.close()


def _check_bytes(path: Path, expected: str) -> None:
    cleanup.private_file(path, rules.PRICE_LIMIT)
    with path.open("rb") as stream:
        actual = hashlib.file_digest(stream, "sha256").hexdigest()
    require(actual == expected, "价格文件摘要不符")


def _problem(error: Exception) -> str:
    """Map failures to displayable causes without URLs, paths or responses."""
    if isinstance(error, rules.Invalid):
        return str(error)
    if isinstance(error, rules.Conflict):
        return "配置已变化，请重新确认价目"
    if isinstance(error, subprocess.SubprocessError):
        return "计算库未通过价格文件自检"
    if isinstance(error, (ValueError, OSError)):
        return "价格文件、存储空间或部署状态异常"
    return "未完成价格更新，请复核当前版本"


def digest(item: dict | None) -> str:
    """Identify a snapshot, including the feed embedded in the Go module."""
    return item["sha256"] if item else fees.BUNDLED_SHA256


class Manager:
    """Activate only checked data together with its matching budget table."""

    def __init__(self, board):
        self.board = board
        self.root = board.data / "prices"
        self.busy = False
        self.draining = False
        self.lock = asyncio.Lock()
        self.pending = None
        self.expiry = None
        self.status = board.state.get("priceCheck", {})
        self.problem = self.status.get("problem", "")
        self.reschedule()

    @property
    def slots(self) -> list:
        """The first selection is active. None denotes the bundled feed."""
        return self.board.config["priceSlots"]

    def reschedule(self) -> None:
        """Do not poll while the service is stopped."""
        hours = self.board.config["priceUpdateHours"]
        interval = 3600 if self.status.get("problem") else hours * 3600
        last = self.status.get("last")
        self.next_check = last + interval if last else 0

    def state(self, actor="panel") -> dict:
        """Show upload approval details only to its owner and the panel."""
        current = self.slots[0] if self.slots else None
        offer = None
        if (
            self.pending
            and self.pending["revision"] != self.board.config["revision"]
        ):
            self.discard()
        if self.pending and actor in ("panel", self.pending["actor"]):
            offer = self.pending["offer"]
        return dict(
            busy=self.busy,
            draining=self.draining,
            problem=self.problem,
            source=current["source"] if current else "bundled",
            url=SOURCE,
            sha256=digest(current),
            bundled=fees.BUNDLED_SHA256,
            models=sum(map(len, self.board.prices[1].values())),
            last=self.status.get("last"),
            success=self.status.get("success"),
            next=(
                self.next_check
                if self.board.config["priceAutoUpdate"]
                else None
            ),
            previous=digest(self.slots[1]) if self.slots else None,
            pending=offer,
        )

    def discard(self) -> None:
        """Drop an unconfirmed in-memory upload."""
        if self.expiry:
            self.expiry.cancel()
        self.expiry = self.pending = None

    async def upload(self, actor: str, raw: bytes) -> dict:
        """Stage a single price array for five minutes. Never accept a path."""
        require(not self.busy and not self.lock.locked())
        async with self.lock:
            revision = self.board.config["revision"]
            rates = await asyncio.to_thread(fees.parse, raw)
            require(
                revision == self.board.config["revision"],
                "配置已变化，请重新上传",
            )
            offer = dict(
                uploadId=secrets.token_hex(16),
                sha256=rates[0],
                models=sum(map(len, rates[1].values())),
            )
            self.discard()
            self.pending = dict(
                actor=actor,
                revision=revision,
                raw=raw,
                offer=offer,
                expires=time.monotonic() + 300,
            )
            self.expiry = asyncio.get_running_loop().call_later(
                300, self.discard
            )
            return offer

    def check_offer(self, cmd: dict, actor: str) -> None:
        """Recheck the original revision before both preview and consumption."""
        item = self.pending
        if item and item["revision"] != self.board.config["revision"]:
            raise rules.Conflict("配置已变化，请重新上传")
        require(
            item
            and actor in ("panel", item["actor"])
            and time.monotonic() < item["expires"]
            and cmd.get("uploadId") == item["offer"]["uploadId"]
            and cmd.get("sha256") == item["offer"]["sha256"],
            "请重新上传并核对价目",
        )

    def consume(self, cmd: dict, actor: str) -> bytes:
        """Use this upload once, from the same session or physical panel."""
        self.check_offer(cmd, actor)
        item = self.pending
        self.discard()
        return item["raw"]

    def _read(self, item, starting=False):
        if item is None:
            return None, fees.load()
        path = self.root / item["file"]
        cleanup.private_file(path, rules.PRICE_LIMIT)
        rates = fees.parse(path.read_bytes())
        require(rates[0] == digest(item), "价格文件摘要不符")
        if not starting:
            subprocess.run(
                [binaries()["relay"], "--check", path],
                timeout=10,
                capture_output=True,
                check=True,
            )
        return path, rates

    def _clean(self):
        rules.check_prices(self.board.data)
        keep = {item["file"] for item in self.slots if item}
        for name in rules.PRICE_FILES:
            path = self.root / name
            if name not in keep and path.exists():
                cleanup.private_file(path, rules.PRICE_LIMIT)
                path.unlink()
                storage.sync(self.root)

    async def start(self, control) -> None:
        """Verify the active selection on restart and recover locally."""
        async with self.lock:
            if control.host.proc and control.host.proc.returncode is None:
                return
            await asyncio.to_thread(rules.check_prices, self.board.data)
            slots = self.slots
            revision = self.board.config["revision"]
            for index, item in enumerate([*slots, None]):
                try:
                    path, rates = await asyncio.to_thread(
                        self._read, item, True
                    )

                    async def verify_loaded(file=path, expected=rates[0]):
                        # The actual host parses the same data before /ready.
                        if file is not None:
                            await asyncio.to_thread(
                                _check_bytes, file, expected
                            )

                    await control.host.start(
                        binaries()["relay"], path, commit=verify_loaded
                    )
                except (OSError, ValueError, subprocess.SubprocessError):
                    if item is None and index == len(slots):
                        raise
                    continue
                if index:
                    restored = [item, None] if item else []
                    try:
                        await control._ordered(
                            self.board.select_prices,
                            restored,
                            rates,
                            True,
                            revision,
                        )
                    except BaseException:
                        await control.host.close()
                        raise
                    self.problem = "价目损坏，已恢复并暂停定期更新"
                self.board.prices = rates
                break
            await asyncio.to_thread(self._clean)

    def _prepare(self, cmd, raw):
        rules.check_prices(self.board.data)
        current = self.slots[0] if self.slots else None
        if cmd["op"] == "rollbackPrices":
            require(self.slots, "没有可回退的价目")
            item = None if cmd.get("bundled") is True else self.slots[1]
            require(digest(item) == cmd.get("sha256"), "回退目标已改变")
            require(digest(item) != digest(current), "该价目已生效")
        else:
            source = "offline" if raw is not None else "official"
            if raw is None:
                require(cmd["op"] == "updatePrices")
                try:
                    raw = download()
                except (OSError, HTTPException, ValueError) as exc:
                    raise rules.Invalid(
                        "官方价目下载失败，请检查网络或响应"
                    ) from exc
            sha = hashlib.sha256(raw).hexdigest()
            if sha == digest(current):
                if current:
                    _check_bytes(self.root / current["file"], sha)
                return None
            fees.parse(raw)
            used = {item["file"] for item in self.slots if item}
            name = next(k for k in rules.PRICE_FILES if k not in used)
            item = dict(file=name, sha256=sha, source=source)
            with self.board.budget.write(len(raw) + 4096):
                self.root.mkdir(mode=0o700, exist_ok=True)
                rules.check_prices(self.board.data)
                storage.write(self.root / name, raw)
        path, rates = self._read(item)
        return [item, current], path, rates

    async def _activate(self, control, cmd, raw):
        pause = cmd["op"] != "updatePrices"
        revision = cmd["revision"]
        candidate = await asyncio.to_thread(self._prepare, cmd, raw)
        if candidate is None:
            if pause:
                await control._ordered(
                    self.board.select_prices,
                    self.slots,
                    self.board.prices,
                    True,
                    revision,
                )
            return
        slots, path, rates = candidate
        # Do not reject calls while downloading. Only gate the actual handoff.
        while control.calls or control.scans:
            require(not control.life.closing)
            await asyncio.sleep(0.2)
        require(not control.life.closing)
        self.draining = True

        async def commit():
            # The previous relay stays live while we wait for a quiet point.
            # A staged file may have changed since the initial validation.
            if path is not None:
                await asyncio.to_thread(_check_bytes, path, rates[0])
            require(not control.life.closing, "服务已停止更新")
            await control._ordered(
                self.board.select_prices, slots, rates, pause, revision
            )

        await control.host.start(binaries()["relay"], path, commit=commit)
        self.board.budget.event("upgrade")

    async def run(self, control, cmd: dict, raw: bytes | None = None) -> None:
        """Lock deployment and keep the last good selection on failure."""
        require(not self.busy and cmd["op"] in rules.PRICE_ACTIONS)
        self.busy = True
        try:
            async with self.lock:
                with deployment.exclusive(rules.PACKAGE):
                    try:
                        await self._activate(control, cmd, raw)
                    finally:
                        self.draining = False
                        await asyncio.to_thread(self._clean)
            self.problem = ""
        except Exception as error:
            self.problem = _problem(error)
            raise
        finally:
            self.busy = False
            now = int(time.time())
            self.status = dict(
                last=now,
                success=self.status.get("success") if self.problem else now,
                problem=self.problem,
            )
            self.reschedule()
            await control._ordered(self.board.record_prices, self.status)
