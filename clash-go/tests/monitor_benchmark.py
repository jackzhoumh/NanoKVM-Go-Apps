"""Measure loopback telemetry including local clients and one real test core."""

import argparse
import asyncio
import json
import logging
import os
import ssl
import tempfile
import time
from pathlib import Path
from unittest import mock
from urllib.parse import urlencode

from tornado.httpclient import HTTPRequest
from tornado.websocket import websocket_connect

import lab
from modules import engine, network, permissions, server
from test_policy import source


def _proc(pid):
    base = Path("/proc") / str(pid)
    words = (base / "stat").read_text().split()
    usage = {
        k: int(v.split()[0])
        for k, v in (
            line.split(":", 1)
            for line in (base / "smaps_rollup").read_text().splitlines()
            if line.startswith(("Rss:", "Pss:"))
        )
    }
    return (int(words[13]) + int(words[14])) / os.sysconf("SC_CLK_TCK"), usage


async def _measure(manager, fixture, tls, sid, key):
    results = {}
    latencies = []
    sample = manager.samples.packet

    def measured(*args, **kwargs):
        t = time.perf_counter()
        value = sample(*args, **kwargs)
        latencies.append(round((time.perf_counter() - t) * 1000, 3))
        return value

    manager.samples.packet = measured
    for name, n, local in (
        ("idle", 0, False),
        ("local", 1, True),
        ("one", 1, False),
        ("three", 3, False),
    ):
        readers = []
        for _ in range(n):
            endpoints = (
                ["api/v1/events"]
                if local
                else [
                    k + "?" + urlencode([("token", key)])
                    for k in sorted(server.external.STREAMS)
                ]
            )
            for path in endpoints:
                origin = (
                    manager.origin
                    if local
                    else "https://" + manager.external.host
                )
                headers = {
                    "Origin": manager.origin if local else permissions.ORIGIN
                }
                if local:
                    manager.access.realtime(
                        sid,
                        dict(
                            op="join",
                            seq=1,
                            ref=manager.access.sessions[sid].ref,
                            page="benchmark-page",
                            menu="运行监控",
                        ),
                    )
                    headers["Cookie"] = server.SESSION + "=" + sid
                ws = await websocket_connect(
                    HTTPRequest(
                        origin.replace("https:", "wss:") + "/" + path,
                        headers=headers,
                        ssl_options=tls,
                    ),
                    on_message_callback=lambda _: None,
                )
                readers.append(ws)
        await asyncio.sleep(1.3)
        latencies.clear()
        rows = []
        for _ in range(5):
            before = time.monotonic()
            pids = [os.getpid(), fixture.running.pid]
            cpu = sum(_proc(pid)[0] for pid in pids)
            await asyncio.sleep(1)
            samples = [_proc(pid) for pid in pids]
            seconds = time.monotonic() - before
            rows.append(
                {
                    "cpuPercent": round(
                        100 * (sum(v[0] for v in samples) - cpu) / seconds, 2
                    ),
                    "rssKiB": sum(v[1]["Rss"] for v in samples),
                    "pssKiB": sum(v[1]["Pss"] for v in samples),
                    "seconds": round(seconds, 4),
                }
            )
        assert bool(latencies) == bool(n)
        results[name] = {"samples": rows, "packetMs": list(latencies)}
        for client in readers:
            client.close()
        await asyncio.sleep(0.2)
    return results


async def run() -> dict:
    """Starts a disposable server and only test-owned listening sockets."""
    with tempfile.TemporaryDirectory() as temp:
        root = Path(temp)
        fixture = lab.Lab(root, os.environ["CLASH_TEST_CORE"])
        fixture.vault.save(
            fixture.vault.load() | {"revision": 1, "sources": [source()]}
        )
        app = engine.Engine(fixture.vault, fixture.control, fixture.operations)
        link = {"address": network.LOCAL, "network": network.LOCAL + "/32"}
        manager = server.Manager(app, link, "test")
        tls = lab.certificate(root)
        context = ssl.create_default_context(cafile=str(root / "tls"))
        web = server.tornado.httpserver.HTTPServer(
            server.application(manager), ssl_options=tls
        )
        port = lab.free_port()
        manager.origin = f"https://{network.LOCAL}:{port}"
        web.listen(port, address=network.LOCAL)
        sid, _ = manager.access.pair(manager.access.issue())
        api = manager.external
        await api.start(tls, (root / "tls").read_bytes())
        task = asyncio.create_task(manager.maintain())
        try:
            with mock.patch.object(
                network, "valid_management", return_value=True
            ), mock.patch.object(network, "interfaces", return_value=[]):
                args = {
                    "kind": "network",
                    "baseRevision": 1,
                    "scopes": {"local": {"ports": {"mixed": lab.free_port()}}},
                }
                plan = await manager.call(app.preview, args, sid)
                await manager.call(app.apply, plan["planId"], args, sid)
                conf = permissions.defaults() | {
                    "clients": [network.LOCAL],
                    "private": True,
                }
                opts = {"generation": api.grant.generation, "config": conf}
                await api.local("draft", opts, sid)
                opts["reviewId"] = api.grant.pending["id"]
                await api.local("approve", opts, "screen")
                key = (
                    await api.local(
                        "claim", {"generation": api.grant.generation}, sid
                    )
                )["key"]
                return await _measure(manager, fixture, context, sid, key)
        finally:
            api.stop()
            web.stop()
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)
            manager.pool.shutdown()
            fixture.close()


if __name__ == "__main__":
    logging.disable(logging.CRITICAL)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    data = asyncio.run(run())
    args.output.write_text(json.dumps(data, indent=2) + "\n")
