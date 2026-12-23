"""Synthetic mixed workload, executed only in a disposable private namespace."""

from __future__ import annotations

import asyncio
import json
import os
import socket
import sys
import tempfile
import threading
import time
from pathlib import Path
from types import SimpleNamespace

from . import PRODUCT_SOAK_SECONDS, product_lab, runtime, traffic


def report(**fields):
    """Print only counts and relative timings to the device supervisor."""
    print(
        json.dumps(fields, separators=(",", ":"), allow_nan=False), flush=True
    )


class ModelHandler(traffic.Handler):
    """Return only the requested synthetic model, checking its generated key."""

    def handle_one_request(self) -> None:
        """Separate a closed idle TLS connection from a failed request."""
        reused = getattr(self, "_handled", False)
        self.raw_requestline = None
        try:
            super().handle_one_request()
        except BrokenPipeError:
            # The board can report EPIPE while waiting for the NEXT request
            # after a successful keep-alive exchange. Never suppress an error
            # during a first read, header/body processing or response write.
            if not reused or self.raw_requestline is not None:
                raise
            self.close_connection = True
            lab = self.server.lab
            with lab.lock:
                lab.idle_closes = getattr(lab, "idle_closes", 0) + 1
        else:
            self._handled = bool(self.raw_requestline) and (
                not self.close_connection
            )

    def do_GET(self):
        expected = self.path.rsplit("/", 1)[-1]
        host = self.server.vendor
        proof = (
            self.headers.get("x-api-key")
            or self.headers.get("x-goog-api-key")
            or self.headers.get("Authorization", "")[7:]
        )
        if not expected.startswith(
            "bench-"
        ) or proof != self.server.lab.readers.get((host, expected)):
            self.send_error(403)
            return
        raw = json.dumps({"id": expected}).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)


class LocalVendors(traffic.Lab):
    """Only use prebound, namespace-local HTTPS listeners."""

    def __enter__(self):
        context = traffic._certificate()
        for i, fd in enumerate(sys.argv[1:]):
            addr = runtime.address(i)
            if socket.gethostbyname_ex(runtime.DOMAINS[i])[2] != [addr]:
                raise RuntimeError("unverified host")
            http = traffic.Server(
                (addr, 443), ModelHandler, bind_and_activate=False
            )
            http.socket.close()
            sock = socket.socket(fileno=int(fd))
            if sock.getsockname() != (addr, 443):
                raise ValueError("unexpected listener")
            # A listening SSLSocket otherwise finishes every handshake in
            # accept(), serializing independent simulated upstream calls.
            # Let each request thread negotiate TLS on its first read.
            http.socket = context.wrap_socket(
                sock, server_side=True, do_handshake_on_connect=False
            )
            http.vendor = i
            http.lab = self
            t = threading.Thread(
                target=http.serve_forever, args=(0.03,), daemon=True
            )
            t.start()
            self.servers.append((http, t))
        return self


class Mixed:
    """Controllable time scale for local tests. Device entry fixes full length."""

    def __init__(self, rounds=30):
        self.rounds = rounds
        self.real = rounds == 30

    def witness(self, stages):
        """Retain the four smallest margins, including any failed stream."""
        if not stages:
            return
        self.observations += 1
        self.closest.append(stages)
        self.closest.sort(key=lambda t: t["last"] - t["client"])
        del self.closest[4:]

    async def window(self, kind, seconds, func=None):
        report(begin=kind)
        start = time.monotonic()
        completed = 0
        self.batches = [0, 0, 0, 0]
        self.observations = 0
        self.closest = []
        limit = seconds + 0.1 if self.real else 0.01
        while time.monotonic() - start < limit:
            if func is None:
                await asyncio.sleep(limit)
            else:
                completed += await func()
        report(
            end=kind,
            completed=completed,
            concurrency=self.peak if func else 0,
            batches=self.batches,
            observations=self.observations,
            closest=self.closest,
        )

    async def empty(self, ctl):
        """No configured accounts or requests."""
        for _ in range(3):
            await self.window("disabled", 600)

    async def idle(self, ctl):
        """Authorized identities with no interfaces open."""
        for _ in range(3):
            await self.window("idle", 600)

    async def __call__(self, lab, ctl, rows):
        async def drain():
            async with asyncio.timeout(5):
                while ctl.calls:
                    await asyncio.sleep(0.02)

        subjects = ("chat", "messages", "gemini", "xai", "responses")
        lab.readers = {}
        aliases = []
        for n in range(64):
            target = subjects[n % len(subjects)]
            name = "bench-" + target
            if n < len(subjects):
                proof = lab.fleet.keys[runtime.account(target)]
            else:
                name += "-" + str(n)
                proof = runtime.key()
                await ctl.work(
                    ctl.board.command,
                    dict(
                        op="account",
                        name=name,
                        target=target,
                        scope=name,
                        model=name,
                        call=proof,
                        confirmed=True,
                        revision=ctl.board.config["revision"],
                    ),
                )
            lab.readers[runtime.provider_index(target), name] = proof
            aliases.append(name)

        async def scan(width):
            batch = await ctl.call(
                dict(op="refresh", names=aliases[:width]), True
            )
            async with asyncio.timeout(90):
                while True:
                    status = await ctl.call(
                        dict(op="refreshStatus", batchId=batch["batchId"]), True
                    )
                    if not status["waiting"] and not status["running"]:
                        break
                    await asyncio.sleep(0.01)
            if status["ok"] != width or status["total"] != width:
                raise ValueError("model read")

        for width in (4, 12, 33, 64):
            samples = []
            for _ in range(self.rounds):
                start = time.monotonic()
                await scan(width)
                samples.append(round(1000 * (time.monotonic() - start), 3))
            rows["refresh" + str(width)] = samples

        for tag, scenario in (
            ("reject", "400"),
            ("cut", "cut"),
            ("denied", "403"),
            ("unknown", "eof"),
            ("timeout", "timeout"),
            ("cancel", "cancel"),
        ):
            samples = []
            for _ in range(self.rounds):
                await drain()
                # Reset only synthetic health between independent fault cases.
                ctl.board.state["health"].clear()
                samples.append(
                    await asyncio.to_thread(
                        product_lab.send, lab, "chat", "chat", True, scenario
                    )
                )
            rows[tag] = samples
        await drain()
        ctl.board.state["health"].clear()
        report(
            cases={k: len(v) for k, v in rows.items()},
            timings=rows,
            schema=2,
            entryVerified=getattr(self, "entry_verified", False),
        )
        ctl.attach(self, "panel")
        ctl.attach(lab, "web")

        async def mixed(width, scenario="load"):
            lab.peak = 0
            results = await asyncio.gather(
                asyncio.to_thread(
                    product_lab.batch,
                    lab,
                    "gemini",
                    "messages",
                    True,
                    scenario,
                    0,
                    width,
                ),
                scan(4),
                ctl.call({"op": "state"}, True),
                ctl.call({"op": "state"}),
                return_exceptions=True,
            )
            await drain()
            # Let all witnesses finish before propagating a failure. Stopping
            # the HTTPS service early loses the other clients' observations.
            for result in results:
                if isinstance(result, BaseException):
                    raise result
            if not 1 <= lab.peak <= width:
                raise ValueError("invalid upstream measurement")
            self.batches[lab.peak - 1] += 1
            self.peak = max(self.peak, lab.peak)
            await asyncio.to_thread(ctl.board.budget.refresh)
            if self.long_run:
                await asyncio.sleep(1)
            return width

        lab.witness = self.witness
        self.long_run = False
        try:
            for width in (1, 2, 4):
                for _ in range(3):
                    self.peak = 0
                    await self.window(
                        "load" + str(width), 60, lambda: mixed(width)
                    )
                    if self.real and width < 4 and self.peak != width:
                        raise ValueError("upstream concurrency not reached")
            # The 150 ms four-client case above is still measured in full.
            # Independently require four overlapping 1 s streams each round.
            for _ in range(3):
                self.peak = 0
                await self.window("overlap4", 60, lambda: mixed(4, "overlap"))
                if self.real and self.peak != 4:
                    raise ValueError("four simultaneous streams not observed")
            if lab.errors or ctl.board.state["gaps"]:
                raise ValueError("short workload incomplete")
            self.peak = 0
            self.long_run = True
            await self.window("soak", PRODUCT_SOAK_SECONDS, lambda: mixed(1))
            if lab.errors or ctl.board.state["gaps"]:
                raise ValueError("workload incomplete")
        finally:
            ctl.detach(self)
            ctl.detach(lab)


async def run():
    """Run after the launcher dropped privileges and checked the chroot."""
    os.umask(0o077)
    if (
        os.getuid() == 0
        or len(sys.argv) != 5
        or any(
            name != "lo" and not name.startswith("sit")
            for _, name in socket.if_nameindex()
        )
    ):
        raise ValueError("unsafe job")
    runtime.check_process(os.getpid())
    if not Path("/app/app.json").is_file():
        raise ValueError("runtime missing")
    sys.path.insert(0, "/app")
    fleet = SimpleNamespace(
        keys=[runtime.key() for _ in range(8)], clients=[], previous=[]
    )
    from . import entry_probe

    with tempfile.TemporaryDirectory(dir="/job") as folder:
        root = Path(folder)
        for name in ("data", "history"):
            (root / name).mkdir(mode=0o700)
        await asyncio.to_thread(entry_probe.verify, root, Path("/app"))
    rounds = 1 if os.environ.get("NKG_FUNCTIONAL_ONLY") == "1" else 30
    load = Mixed(rounds)
    load.entry_verified = True
    with LocalVendors(fleet) as lab:
        await product_lab.exercise(lab, "device", rounds, load)
    report(idleCloses=getattr(lab, "idle_closes", 0))
    report(complete=True)


if __name__ == "__main__":
    try:
        asyncio.run(run())
    except Exception as error:
        # Never send exception text, request bodies, URLs or credentials.
        detail = {"category": type(error).__name__}
        if isinstance(error, ValueError) and error.args:
            if error.args[0] in (
                "client contract mismatch",
                "measurement client error",
                "incorrect upstream dispatch",
                "premature terminal",
                "late first content",
                "model read",
                "upstream concurrency not reached",
                "four simultaneous streams not observed",
                "short workload incomplete",
                "workload incomplete",
                "incorrect ledger count",
                "vendor witness error",
            ):
                detail["reason"] = error.args[0]
                if error.args[0] == "late first content":
                    detail["lateMs"] = error.args[1]
                    detail["stages"] = error.args[2]
        report(failed=detail)
        sys.exit(1)
