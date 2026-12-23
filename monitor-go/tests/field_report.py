"""Ephemeral Monitor upload test. Run inside the private device namespace."""

import asyncio
import base64
import hashlib
import json
import os
import shutil
import sys
import tempfile
from pathlib import Path
from unittest import mock

from cryptography import x509
from cryptography.hazmat.primitives import serialization
from tornado.httpserver import HTTPServer
from tornado.netutil import bind_sockets

from field_exports import compare
from monitor import info, network, rules, server, store, web

KEY = f"{1:012x}"


def _send(**frame):
    print(json.dumps(frame, separators=(",", ":")), flush=True)


async def _stream(number, reader):
    try:
        while data := await reader.read(8192):
            _send(channel=number, data=base64.b64encode(data).decode())
    finally:
        _send(channel=number, data="")


def _verify(archive, sid):
    with tempfile.TemporaryDirectory() as folder:
        files = []
        for fmt in ("jsonl", "csv", "sqlite"):
            path = archive.export({"sid": sid}, fmt)
            try:
                files.append(Path(folder) / fmt)
                shutil.copyfile(path, files[-1])
            finally:
                archive.release(path)
        return compare(*files)


async def _action(ctl, op):
    board = ctl.board
    if op in ("invite", "revoke"):
        result = await ctl.call({"op": op, "id": KEY})
        _send(action=op, value=result["code"] if op == "invite" else True)
    elif op == "sample":
        sample = await ctl.browsers.request(KEY)
        _send(action=op, value=all(sample.get(k) for k in ("cores", "browser")))
    elif op == "start":
        if KEY not in ctl.browsers.live:
            raise ValueError("not paired")
        await ctl.start()
        await asyncio.sleep(2)
        if list(board.archive.root.iterdir()) or KEY not in board.series:
            raise RuntimeError("monitor only")
        await ctl.call(
            {
                "op": "record",
                "revision": board.config["revision"],
                "duration": 16,
            }
        )
        _send(action=op, value=bool(board.archive.session))
    elif op == "finish":
        if (
            board.archive.session
            or ctl.timed
            or board.config["storeDataEnabled"]
        ):
            raise ValueError("timer not sealed")
        await ctl.stop()
        (sid,) = await asyncio.to_thread(board.archive.catalog)
        playback = await ctl.call({"op": "playback", "session": sid["id"]})
        result = await asyncio.to_thread(_verify, board.archive, sid["id"])
        result["played"] = len(playback[KEY]["series"])
        _send(action=op, value=result)
    elif op == "stopped":
        _send(action=op, value=KEY not in ctl.browsers.live)
    else:
        raise ValueError("unknown request")


async def _checked(ctl, action):
    try:
        await _action(ctl, action)
    except Exception:
        _send(action=action, value=False)
        raise


async def _serve(ctl, port):
    # Relay only encrypted traffic to this one loopback-only, in-jail server.
    outputs = {}
    actions = []
    try:
        while True:
            line = await asyncio.to_thread(sys.stdin.buffer.readline, 16384)
            if not line:
                raise EOFError
            frame = json.loads(line)
            if "action" in frame:
                if frame["action"] == "close":
                    break
                if len(actions) >= 18:
                    raise ValueError("limit")
                actions.append(
                    asyncio.create_task(_checked(ctl, frame["action"]))
                )
                continue
            number = frame["channel"]
            if type(number) is not int or not 0 <= number < 32:
                raise ValueError("channel")
            if "open" in frame:
                if number in outputs:
                    raise ValueError("duplicate")
                inp, out = await asyncio.open_connection(info.LOOPBACK, port)
                outputs[number] = out, asyncio.create_task(_stream(number, inp))
            else:
                out, _ = outputs[number]
                if not frame["data"]:
                    out.close()
                elif not out.is_closing():
                    out.write(base64.b64decode(frame["data"], validate=True))
                    await out.drain()
        await asyncio.gather(*actions)
    finally:
        for out, task in outputs.values():
            out.close()
            task.cancel()


async def run(port: int, synthetic: bool) -> None:
    """Use the real upload-only application without an administrator session."""
    if not 1024 <= port <= 65535:
        raise ValueError("port")
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        for leaf in ("data", "history"):
            (root / leaf).mkdir(mode=0o700)
        board = store.Board(root / "data", root / "history", key=os.urandom(32))
        board.config["devices"][KEY] = rules.DEFAULT | {
            "platform": "linux",
            "mode": "browser",
            "intervalMs": 1000,
        }
        ctl = server.Control(board)
        ctx = web.Context(ctl)
        ctx.hosts.add(f"{info.LOOPBACK}:{port}")
        ssl_ctx, _ = network.tls(root, [info.LOOPBACK])
        cert = x509.load_pem_x509_certificate((root / "web.pem").read_bytes())
        public = cert.public_key().public_bytes(
            serialization.Encoding.DER,
            serialization.PublicFormat.SubjectPublicKeyInfo,
        )
        app = HTTPServer(web.application(ctx), ssl_options=ssl_ctx)
        sockets = bind_sockets(0, info.LOOPBACK)
        app.add_sockets(sockets)
        _send(pin=base64.b64encode(hashlib.sha256(public).digest()).decode())
        fetch = server.Agent.fetch

        async def limited(agent, task):
            if agent.mode == "browser":
                return await fetch(agent, task)
            if task:
                return {}
            if synthetic:
                return {"cpuPct": 32, "ramPct": 25}
            local = await asyncio.to_thread(agent.local.sample)
            return {k: local.get(k) for k in ("cpuPct", "ramPct")}

        try:
            with (
                mock.patch.object(server.Agent, "fetch", limited),
                mock.patch.object(server.collect, "topology", return_value=()),
            ):
                await _serve(ctl, sockets[0].getsockname()[1])
        finally:
            app.stop()
            await app.close_all_connections()
            await ctl.shutdown()
            ctl.worker.shutdown()


if __name__ == "__main__":
    os.umask(0o077)
    asyncio.run(
        asyncio.wait_for(
            run(int(sys.argv[1]), sys.argv[2] != "browser"), timeout=120
        )
    )
