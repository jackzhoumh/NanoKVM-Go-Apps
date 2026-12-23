"""Private one-request connections to the pinned Go host and report reader."""

from __future__ import annotations

import asyncio
import json
import math
import secrets
import time
from pathlib import Path

from . import rules

LIMIT = 4 << 20


class Host:
    """Owns the relay child, socket and cancellation of in-flight requests."""

    def __init__(self, folder: Path):
        self.folder = folder
        self.proc = None
        self.sock = None
        self.connections = set()

    async def start(
        self, binary: Path, prices: Path | None = None, *, commit=None
    ) -> None:
        """Activates a new child only after its self-check has succeeded."""
        sock = self.folder / ("relay-" + secrets.token_hex(6) + ".sock")
        args = [str(binary), str(sock)]
        if prices:
            args.append(str(prices))
        proc = await asyncio.create_subprocess_exec(
            *args,
            env={"GOMAXPROCS": "2", "GOMEMLIMIT": "48MiB"},
            stdin=asyncio.subprocess.DEVNULL,
            stdout=asyncio.subprocess.DEVNULL,
            stderr=asyncio.subprocess.DEVNULL,
        )
        try:
            for _ in range(200):
                if proc.returncode is not None:
                    break
                if sock.is_socket():
                    reader, writer = await asyncio.wait_for(
                        asyncio.open_unix_connection(sock), 2
                    )
                    try:
                        writer.write(
                            b"GET /ready HTTP/1.0\r\nHost: localhost\r\n\r\n"
                        )
                        await writer.drain()
                        status = await asyncio.wait_for(reader.readline(), 2)
                        rules.require(
                            status.startswith(b"HTTP/1.0 204 "),
                            "网关健康检查失败",
                        )
                    finally:
                        writer.close()
                        await writer.wait_closed()
                    # Keep the previous healthy child until the snapshot and
                    # budget settings have been committed by the sole writer.
                    if commit is not None:
                        await commit()
                    previous = self.proc
                    self.proc, self.sock = proc, sock
                    if previous and previous.returncode is None:
                        await self._terminate(previous)
                    return
                await asyncio.sleep(0.05)
            raise rules.Invalid("网关启动失败")
        except BaseException:
            await self._terminate(proc)
            raise

    @staticmethod
    async def _terminate(proc):
        if proc.returncode is None:
            proc.terminate()
            try:
                await asyncio.wait_for(proc.wait(), 5)
            except TimeoutError:
                proc.kill()
                await proc.wait()

    async def close(self) -> None:
        """Closes active requests, then waits for the owned host to exit."""
        for peer in list(self.connections):
            peer.close()
        if self.proc:
            await self._terminate(self.proc)
            self.proc = None

    async def send(self, path: str, job: dict, emit=None) -> dict:
        """Does not retry a request, including on EOF or cancellation."""
        rules.require(self.proc and self.proc.returncode is None, "网关未就绪")
        raw = json.dumps(job, ensure_ascii=False, allow_nan=False).encode()
        rules.require(len(raw) <= LIMIT, "请求过大")
        async with asyncio.timeout(185 if emit else 30):
            reader, writer = await asyncio.open_unix_connection(
                self.sock, limit=LIMIT * 2
            )
            self.connections.add(writer)
            try:
                head = (
                    f"POST /{path} HTTP/1.0\r\nHost: localhost\r\n"
                    f"Content-Length: {len(raw)}\r\nConnection: close\r\n\r\n"
                )
                writer.write(head.encode())
                writer.write(raw)
                await writer.drain()
                headers = await reader.readuntil(b"\r\n\r\n")
                if not headers.startswith(b"HTTP/1.0 200 "):
                    raise rules.Invalid("网关拒绝请求")
                while line := await reader.readline():
                    item = json.loads(line)
                    if emit is None:
                        return item
                    if "result" in item:
                        return item["result"]
                    await emit(item["event"])
                raise OSError("incomplete")
            finally:
                self.connections.discard(writer)
                writer.close()
                await writer.wait_closed()


def _number(value):
    result = float(value)
    if not math.isfinite(result) or result < 0:
        raise ValueError("amount")
    return result


def summarize(target: str, kind: str, rows: list) -> dict:
    """Reduces one report without persisting original statements or IDs."""
    if not rows:
        return {}
    if target == "xai":
        tokens = 0
        amount = 0
        for row in rows:
            unit, price = row["group"]
            count = sum(_number(p["values"][0]) for p in row["dataPoints"])
            if "token" in unit.lower():
                tokens += count
            amount += count * _number(price) / 10**10
        return {"tokens": tokens, "listedUsd": amount}
    if target == "messages":
        entries = [r[kind] for r in rows]
        if kind == "usage":
            return {"tokens": sum(_number(r["total_tokens"]) for r in entries)}
        if any(row["currency"] != "USD" for row in entries):
            raise ValueError("currency")
        return {"usd": sum(_number(r["amount"]) for r in entries) / 100}
    entries = [r for bucket in rows for r in bucket["results"]]
    if not entries:
        return {}
    if kind == "cost":
        if any(r["amount"]["currency"].lower() != "usd" for r in entries):
            raise ValueError("currency")
        return {"usd": sum(_number(r["amount"]["value"]) for r in entries)}
    return {
        "tokens": sum(
            _number(r["input_tokens"]) + _number(r["output_tokens"])
            for r in entries
        )
    }


def lookup_jobs(board, name, manual=False, identity=None):
    """Returns separate model and billing jobs with independent secrets."""
    a = board.config["accounts"].get(name)
    if identity and (not a or identity != (a["id"], a["generation"])):
        raise rules.Conflict("刷新期间账号已变更")
    if not a:
        return None
    ref = a["id"]
    last = board.state["readings"].get(ref, {})
    now = board.clock()
    if (
        not a["enabled"]
        or last.get("blockedUntil", 0) > now
        or (not manual and (not a["monitor"] or last.get("next", 0) > now))
    ):
        return None
    jobs = []
    for k in ("call", "billing"):
        if not a.get(k):
            continue
        proof = board.open_field(a[k], ref + k)
        kinds = (
            ["model"]
            if k == "call"
            else (
                ["usage", "balance"]
                if a["target"] == "xai"
                else ["usage", "cost"]
            )
        )
        if k == "billing" and a["target"] == "xai" and a.get("multiPeriod"):
            kinds.append("invoices")
        project = (
            board.open_field(a["project"], ref + "project")
            if (k == "billing" and a.get("project"))
            else ""
        )
        for kind in kinds:
            periods = (
                ("day", "week", "month")
                if (kind in ("usage", "cost") and a.get("multiPeriod"))
                else ("day",)
            )
            for period in periods:
                jobs.append(
                    dict(
                        kind=kind,
                        period=period,
                        target=a["target"],
                        proof=proof,
                        project=project,
                        model=a["model"],
                    )
                )
    return ref, a["generation"], a["period"], jobs


def _key(job):
    period = job.get("period", "day")
    return job["kind"] + (period.capitalize() if period != "day" else "")


async def refresh(host: Host, jobs: list) -> dict:
    """Retains partial successes and distinguishes denied and absent fields."""
    results = {}
    for job in jobs:
        kind = job["kind"]
        slot = _key(job)
        try:
            response = await host.send("lookup", job)
            code = response["status"]
            if code != 200:
                results[slot] = {"error": str(code)}
                if code == 429:
                    results["blockedUntil"] = int(time.time()) + max(
                        1, response.get("retryAfter", 60)
                    )
                    break
                continue
            if kind == "model":
                value = {"available": True}
            elif kind == "invoices":
                count = response["paidCount"]
                if not count:
                    results[slot] = {"error": "noData"}
                    continue
                value = dict(
                    paidCount=count,
                    paidUsd=response["paidCents"] / 100,
                    start=response["start"],
                    end=response["end"],
                )
            elif kind == "balance":
                cents = response["balanceCents"]
                rules.require(type(cents) is int)
                value = {"prepaidUsd": cents / 100}
            else:
                value = summarize(job["target"], kind, response["rows"])
                if not value:
                    results[slot] = {"error": "noData"}
                    continue
                value.update(start=response["start"], end=response["end"])
            results[slot] = value | {
                "success": int(time.time()),
                "source": (
                    "catalog"
                    if job["target"] == "xai" and kind == "usage"
                    else "developer"
                ),
                "period": (
                    job.get("period", "day")
                    if kind in ("usage", "cost")
                    else None
                ),
            }
        except (KeyError, TypeError, OSError, ValueError, IndexError, EOFError):
            results[slot] = {"error": "unavailable"}
    return results


def save_reading(board, job, result):
    """Merges by account generation. Errors never erase a successful value."""
    ref, generation, period, jobs = job
    if not any(
        a["id"] == ref and a["generation"] == generation
        for a in board.config["accounts"].values()
    ):
        return "changed"
    old = board.state["readings"].get(ref, {})
    now = int(board.clock())
    reading = {
        "attempt": now,
        "next": now + period,
        "error": False,
        "blockedUntil": result.get("blockedUntil", 0),
    }
    for part in jobs:
        k = _key(part)
        update = result.get(k, {"error": "skipped"})
        if update.get("error"):
            reading["error"] = True
            reading[k] = old.get(k, {}) | update
        else:
            reading[k] = update
        reading[k]["attempt"] = now
    reading["success"] = old.get("success") if reading["error"] else now
    readings = board.state["readings"] | {ref: reading}
    board._save("status.json", board.state | {"readings": readings})
    board.state["readings"] = readings
    return "failed" if reading["error"] else "ok"
