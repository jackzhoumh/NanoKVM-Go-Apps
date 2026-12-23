"""Synthetic Monitor acceptance with HTTPS on loopback and private storage."""

import asyncio
import csv
import errno
import gzip
import io
import json
import os
import sqlite3
import ssl
import tempfile
import time
import zipfile
from contextlib import closing
from pathlib import Path
from unittest import mock

from monitor import info, network, rules, server, store, web
from tornado.httpclient import AsyncHTTPClient, HTTPRequest
from tornado.httpserver import HTTPServer
from tornado.netutil import bind_sockets
from tornado.websocket import websocket_connect


async def pairing(ctl, folder):
    """Exercises the installed page, public scripts, pairing and revocation."""
    sockets = bind_sockets(0, info.LOOPBACK)
    host = info.LOOPBACK + ":" + str(sockets[0].getsockname()[1])
    ctx = web.Context(ctl)
    ctx.hosts.add(host)
    secure, _ = network.tls(folder, [info.LOOPBACK])
    trust = ssl.create_default_context(cafile=str(folder / "web.pem"))
    origin = "https://" + host
    http = HTTPServer(web.application(ctx), ssl_options=secure)
    http.add_sockets(sockets)
    try:
        for leaf in ("report", "report.js", "style.css"):
            res = await AsyncHTTPClient().fetch(
                origin + "/" + leaf, ssl_options=trust, request_timeout=4
            )
            if res.code != 200 or not res.body:
                raise ValueError("page")
        ws = await websocket_connect(
            HTTPRequest(
                "wss://" + host + "/send",
                ssl_options=trust,
                headers={"Origin": origin},
                connect_timeout=5,
            )
        )
        try:
            key = f"{1:012x}"
            code = await ctl.call({"op": "invite", "id": key})
            ws.write_message({"proof": code["code"]})
            if not json.loads(await ws.read_message()).get("proof"):
                raise ValueError("ticket")
            pending = asyncio.create_task(ctl.browsers.request(key))
            seq = json.loads(await ws.read_message())["sample"]
            ws.write_message(
                {"sequence": seq, "values": {"cores": 2, "unknown": 15}}
            )
            if await pending != {"cores": 2}:
                raise ValueError("upload")
            ctl.browsers.revoke(key)
            if await ws.read_message() is not None:
                raise ValueError("revoke")
        finally:
            ws.close()
    finally:
        http.stop()
        await http.close_all_connections()


def exports(archive, sid):
    """Checks actual per-format conversions against the same immutable prefix."""
    rows = list(archive.read(sid))
    sample_count = sum(row["kind"] == "sample" for row in rows)
    if not sample_count or not any(row["kind"] == "process" for row in rows):
        raise ValueError("empty workload")
    checks = {}
    for fmt in ("jsonl", "csv", "sqlite"):
        try:
            target = archive.export({"sid": sid}, fmt)
        except OSError as exc:
            if exc.errno != errno.ENOTSUP:
                raise
            checks[fmt] = "unsupported"
            continue
        try:
            if fmt == "jsonl":
                with gzip.open(target) as f:
                    if [json.loads(line) for line in f] != rows:
                        raise ValueError("jsonl")
            elif fmt == "csv":
                with zipfile.ZipFile(target) as z:
                    contents = z.read("sample.csv").decode("utf-8-sig")
                    if (
                        len(list(csv.reader(io.StringIO(contents))))
                        != sample_count + 1
                    ):
                        raise ValueError("csv")
            else:
                with closing(sqlite3.connect(target)) as db:
                    if (
                        db.execute("SELECT COUNT(*) FROM sample").fetchone()[0]
                        != sample_count
                    ):
                        raise ValueError("sqlite")
            checks[fmt] = "ok"
        finally:
            archive.release(target)
    return sample_count, checks


async def run(*, coexisting: bool = False):
    """Local + ten synthetic agents. No hardware, account or LAN input."""

    async def fetch(agent, task):
        await asyncio.sleep(0.01)
        if task == 1:
            return {"cores": 2}
        if task == 2:
            return [{"pid": i + 1, "cpuPct": i % 5} for i in range(150)]
        return {"cpuPct": 30.5, "ramPct": 20, "gpuPct": None, "rxBytes": 2**54}

    with tempfile.TemporaryDirectory() as temp:
        root = Path(temp)
        for leaf in ("data", "history"):
            (root / leaf).mkdir(mode=0o700)
        board = store.Board(root / "data", root / "history", key=os.urandom(32))
        for i in range(11):
            key = f"{i:012x}" if i else "local"
            board.config["devices"][key] = rules.DEFAULT | {
                "mode": "adb" if i else "local",
                "platform": "android" if i else "local",
                "intervalMs": 1000 if i else 200,
                "processes": True,
                "processSeconds": 5,
            }
            if coexisting:
                board.config["devices"][key].update(
                    intervalMs=5000 if i else 1000,
                    processes=not i,
                    processSeconds=5,
                )
        ctl = server.Control(board)
        try:
            await asyncio.wait_for(pairing(ctl, root), 12)
            with (
                mock.patch.object(server.Agent, "fetch", fetch),
                mock.patch.object(server.collect, "topology", return_value=()),
            ):
                await ctl.start()
                await asyncio.sleep(1)
                if len(board.series) != 11 or list(
                    board.archive.root.iterdir()
                ):
                    raise ValueError("monitor only")
                await ctl.recording()
                sid = board.archive.session
                start = time.monotonic()
                if coexisting:
                    # Signal readiness after recording starts. The supervisor
                    # requests a seal only after the proxy workload completes.
                    print(json.dumps({"ready": True}), flush=True)
                    if not await asyncio.to_thread(_wait_for_end):
                        raise RuntimeError("disconnected")
                    # Even a short smoke test needs one *new* process sample.
                    await asyncio.sleep(max(0, start + 6 - time.monotonic()))
                else:
                    await asyncio.sleep(6)
                await ctl.stop()
                elapsed = round((time.monotonic() - start) * 1000)
            if ctl.faults or board.archive.error:
                raise ValueError("capture")
            qty, checks = exports(board.archive, sid)
            return dict(
                paired=True,
                monitorOnly=True,
                devices=len(board.series),
                samples=qty,
                recordMs=elapsed,
                missed=ctl.missed,
                compression=board.archive.codec,
                exports=checks,
            )
        finally:
            await ctl.shutdown()
            ctl.worker.shutdown()


def _wait_for_end():
    import select
    import sys

    if not select.select([sys.stdin], [], [], 800)[0]:
        return False
    return sys.stdin.readline() == "seal\n"


if __name__ == "__main__":
    import sys

    os.umask(0o077)
    print(json.dumps(asyncio.run(run(coexisting=sys.argv[1:] == ["coexist"]))))
