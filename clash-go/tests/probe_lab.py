"""Compare delay dispatch with an independently measured local Unix peer."""

import asyncio
import http.server
import json
import os
import secrets
import socketserver
import tempfile
import threading
import time
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from modules import core, engine, network, server, store

TARGET = "https://probe.invalid/"
NODES = tuple(f"sample-{i}" for i in range(8))


class Peer(socketserver.ThreadingMixIn, socketserver.UnixStreamServer):
    """Counts overlapping requests at the test peer, not submitted tasks."""

    def __init__(self, path: str):
        self.lock = threading.Lock()
        self.active = self.peak = 0
        self.received = []
        super().__init__(path, Reply)


class Reply(http.server.BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_GET(self):
        route = urlsplit(self.path)
        node = route.path.split("/")[2]
        if (
            node not in NODES
            or route.path != f"/proxies/{node}/delay"
            or parse_qs(route.query) != {"url": [TARGET], "timeout": ["5000"]}
        ):
            self.send_error(400)
            return
        with self.server.lock:
            self.server.active += 1
            self.server.peak = max(self.server.peak, self.server.active)
            self.server.received.append(node)
        try:
            time.sleep(0.05)
        finally:
            with self.server.lock:
                self.server.active -= 1
        self.send_response(200)
        self.end_headers()
        self.wfile.write(b'{"delay":50}')


async def trial(width: int) -> dict:
    """Uses identical synthetic grants and the real controller call path."""
    import freetype

    fonts = core.ROOT / "assets/fonts"
    atlas = json.loads((fonts / "rescue.json").read_bytes())
    face = freetype.Face(str(fonts / "base.otf"))
    labels = "探测增强版待验基础版串行机型待核实内存不足暂停已核验网络项"
    if any(c not in atlas or not face.get_char_index(ord(c)) for c in labels):
        raise ValueError("probe captions")
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp)
        sock = str(path / "controller")
        vault = store.Store(path, secrets.token_bytes(32))
        app = engine.Engine(vault, core.Controller(sock))
        app.policy["config"]["proxy-groups"] = [
            {"name": "group", "type": "select", "proxies": list(NODES)}
        ]
        app.policy["schedules"] = {
            "group": {
                "budget": len(NODES),
                "interval": 300,
                "kind": "fallback",
                "target": TARGET,
            }
        }
        app.live = {"group": {"members": list(NODES), "now": NODES[0]}}
        # Override only the disposable object. There is no runtime switch.
        app.probes.limit = width
        manager = server.Manager(app, {"address": network.LOCAL}, "fixture")
        with Peer(sock) as peer:
            thread = threading.Thread(target=peer.serve_forever, args=(0.05,))
            thread.start()
            try:
                timings = []
                for _ in range(3):
                    app.hold.clear()
                    started = time.monotonic()
                    for _ in range(len(NODES) // width):
                        job = await manager.call(app.reserve_delays)
                        if not job:
                            raise RuntimeError("missing probe")
                        await manager.measure_delays(job)
                    timings.append(
                        round((time.monotonic() - started) * 1000, 2)
                    )
                    if (
                        sorted(peer.received) != sorted(NODES)
                        or app.rounds
                        or app.streak
                        or app.live["group"]["now"] != NODES[0]
                        or set(app.cache) != set(NODES)
                    ):
                        raise RuntimeError("probe budget or selection changed")
                    peer.received.clear()
                    app.cache.clear()
                if peer.peak != width or app.probes.peak != width:
                    raise RuntimeError("overlap unconfirmed")
                return {
                    "captions": True,
                    "limit": width,
                    "peerPeak": peer.peak,
                    "roundMs": timings,
                    "requests": 3 * len(NODES),
                }
            finally:
                peer.shutdown()
                thread.join()
                manager.pool.shutdown()


if __name__ == "__main__":
    os.umask(0o077)
    print(json.dumps([asyncio.run(trial(n)) for n in (1, 2)]))
