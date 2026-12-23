"""Mihomo and the candidate probe scheduler against a private HTTPS origin."""

import asyncio
import http.client
import http.server
import json
import os
import statistics
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

import lab
from modules import codec, engine, network, server, store
from probe_lab import NODES


class Origin(http.server.ThreadingHTTPServer):
    """Independent proof of concurrency at the destination."""

    def __init__(self, directory: Path):
        self.lock = threading.Lock()
        self.active = self.peak = self.requests = self.mixed = 0
        super().__init__((network.LOCAL, 0), Handler)
        self.socket = lab.certificate(directory).wrap_socket(
            self.socket, server_side=True
        )


class Handler(http.server.BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_HEAD(self):
        peer = self.server
        if self.path != "/check":
            self.send_error(404)
            return
        with peer.lock:
            peer.active += 1
            peer.requests += 1
            peer.peak = max(peer.active, peer.peak)
        try:
            time.sleep(0.15)
        finally:
            with peer.lock:
                peer.active -= 1
        self.send_response(204)
        self.end_headers()

    def do_GET(self):
        if self.path != "/mixed":
            self.send_error(404)
            return
        with self.server.lock:
            self.server.mixed += 1
        self.send_response(204)
        self.end_headers()


def _mixed(path, port, origin):
    import ssl

    client = http.client.HTTPSConnection(
        network.LOCAL,
        port,
        timeout=5,
        context=ssl.create_default_context(cafile=str(path / "tls")),
    )
    try:
        client.set_tunnel(network.LOCAL, origin.server_port)
        client.request("GET", "/mixed")
        if client.getresponse().status != 204:
            raise ValueError("mixed")
    finally:
        client.close()


def _setup(fixture, peer, width):
    path = fixture.directory
    port = lab.free_port()
    layout = network.build({"local": {"ports": {"mixed": port}}}, [])
    config = {
        "mode": "rule",
        "proxies": [{"name": name, "type": "direct"} for name in NODES],
        "proxy-groups": [
            {"name": "group", "type": "select", "proxies": list(NODES)}
        ],
        "rules": ["MATCH,group"],
    }
    cfg = network.configure(config, layout, fixture.control.path)
    cfg["ca-certificates"] = [(path / "tls").read_text()]
    destination = path / "config.yaml"
    store.atomic(destination, codec.encode(cfg))
    command = [fixture.binary, "-d", str(path), "-f", str(destination)]
    env = {"SSL_CERT_FILE": str(path / "tls"), "GOMAXPROCS": "2"}
    subprocess.run(
        [*command, "-t"], env=env, capture_output=True, timeout=12, check=True
    )
    fixture.running = subprocess.Popen(
        command, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL
    )
    app = engine.Engine(fixture.vault, fixture.control)
    app.live = fixture.control.verify(config, layout, {})
    fixture.control.select("group", NODES[-1])
    fixture.control.select("group", NODES[0])
    app.policy["config"] = config
    app.policy["schedules"] = {
        "group": {
            "budget": len(NODES),
            "interval": 300,
            "kind": "fallback",
            "target": f"https://{network.LOCAL}:{peer.server_port}/check",
        },
    }
    # The production admission flag is never read from the environment.
    app.probes.limit = width
    return app, port


async def run(binary: str, width: int, rounds: int, interval: int) -> dict:
    """Exercise one fixed load, with no external host or system credentials."""
    if width not in (1, 2) or rounds < 1 or interval < 0:
        raise ValueError("workload")
    with tempfile.TemporaryDirectory() as tmp, Origin(Path(tmp)) as peer:
        path = Path(tmp)
        fixture = lab.Lab(path, binary)
        thread = threading.Thread(target=peer.serve_forever, args=(0.05,))
        thread.start()
        manager = None
        try:
            app, port = _setup(fixture, peer, width)
            manager = server.Manager(app, {"address": network.LOCAL}, "lab")
            times = []
            origin = time.monotonic()
            print(
                json.dumps({"ready": True, "child": fixture.running.pid}),
                flush=True,
            )
            for index in range(rounds):
                await asyncio.sleep(
                    max(0, origin + index * interval - time.monotonic())
                )
                app.hold.clear()
                app.cache.clear()
                peer.peak = 0
                started = time.monotonic()
                for _ in range(len(NODES) // width):
                    job = await manager.call(app.reserve_delays)
                    if not job:
                        raise RuntimeError("missing probe")
                    await manager.measure_delays(job)
                times.append(round((time.monotonic() - started) * 1000, 2))
                if (
                    peer.peak != width
                    or app.probes.peak != width
                    or peer.requests != (index + 1) * len(NODES)
                    or set(app.cache) != set(NODES)
                    or app.rounds
                    or app.streak
                    or fixture.control.current("group") != NODES[0]
                    or (interval and times[-1] >= interval * 1000)
                ):
                    raise ValueError("probe result")
                _mixed(path, port, peer)
            if peer.mixed != rounds:
                raise ValueError("mixed count")
            if interval:
                await asyncio.sleep(
                    max(0, origin + rounds * interval + 5 - time.monotonic())
                )
            return {
                "limit": width,
                "peerPeak": peer.peak,
                "rounds": rounds,
                "mixed": peer.mixed,
                "requests": peer.requests,
                "roundMedianMs": statistics.median(times),
                "roundMaxMs": max(times),
                "roundMs": times,
            }
        finally:
            peer.shutdown()
            thread.join()
            if manager:
                manager.pool.shutdown()
            fixture.close()


if __name__ == "__main__":
    os.umask(0o077)
    print(json.dumps(asyncio.run(run(sys.argv[1], *map(int, sys.argv[2:])))))
