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

from . import (
    PRODUCT_SCHEMA,
    PRODUCT_SOAK_SECONDS,
    product_lab,
    runtime,
    traffic,
)


def report(**fields):
    """Print only counts and relative timings to the device supervisor."""
    print(
        json.dumps(fields, separators=(",", ":"), allow_nan=False), flush=True
    )


def entry_failure(error: Exception) -> str | None:
    """Return fixed categories only, never include exceptions from the app."""
    if type(error) not in (ValueError, RuntimeError) or not error.args:
        return None
    if type(error.args[0]) is not str:
        return None
    return {
        "service stopped before readiness": "early_exit",
        "service did not become ready": "not_ready",
        "missing boot wait": "boot_wait",
        "service did not leave boot wait": "first_use",
        "authentication failure": "anonymous_access",
        "stop failed": "shutdown",
    }.get(error.args[0])


class WorkloadError(ValueError):
    """Distinguish missing archive rows from synthetic transport failures."""

    def __init__(self, phase, lab, gaps):
        super().__init__(phase)
        self.counts = {"archiveGaps": gaps}
        allowed = {"handler", "unexpectedGet", "bodyLength", "unknownAttempt"}
        for key, count in lab.errors.copy().items():
            name = key if key in allowed else "other"
            self.counts[name] = self.counts.get(name, 0) + count
        self.counts["idleCloses"] = getattr(lab, "idle_closes", 0)
        self.counts["resetBeforeNext"] = getattr(lab, "idle_resets", 0)
        self.handler = getattr(lab, "last_handler", None)


class LocalServer(traffic.Server):
    """Retain only the failure class and phase, never the request or peer."""

    def handle_error(self, request, client_address):
        exc = sys.exception()
        phase = "setup"
        trace = exc.__traceback__ if exc else None
        while trace:
            frame = trace.tb_frame
            if frame.f_code.co_name in ("finish", "shutdown_request"):
                phase = "close"
            elif frame.f_code.co_name == "handle_one_request":
                handler = frame.f_locals.get("self")
                if getattr(handler, "raw_requestline", None) is not None:
                    phase = "request"
                elif getattr(handler, "_handled", False):
                    phase = "next"
                else:
                    phase = "first"
            trace = trace.tb_next
        name = type(exc).__name__
        if name not in (
            "SSLError",
            "SSLEOFError",
            "BrokenPipeError",
            "TimeoutError",
            "ConnectionResetError",
            "ConnectionAbortedError",
            "OSError",
            "ValueError",
            "KeyError",
        ):
            name = "other"
        self.lab.last_handler = {"category": name, "phase": phase}
        super().handle_error(request, client_address)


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
        except ConnectionResetError:
            if reused and self.raw_requestline is None:
                lab = self.server.lab
                with lab.lock:
                    lab.idle_resets = getattr(lab, "idle_resets", 0) + 1
            raise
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
            http = LocalServer(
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


def _fault_keys(board):
    """Select the synthetic Chat route's transient restrictions only."""
    account = board.config["accounts"]["bench-chat"]
    ref = account["id"]
    return (
        ("health", ref),
        ("modelCooldowns", account["defaultModelRef"]),
        ("deniedCredentials", board.call_keys[ref]),
    )


def _finish_fault(board, keys, scenario):
    """Check the isolated fault before preparing the next independent case."""
    if board.state["active"] or keys != _fault_keys(board):
        raise ValueError("fault case not settled")
    if scenario == "403" and (
        board.state.get("deniedCredentials", {}).get(keys[2][1]) != 403
    ):
        raise ValueError("missing synthetic denial")
    for field, ref in keys:
        board.state.get(field, {}).pop(ref, None)


class Mixed:
    """Keep functional checks separate from the full device campaign."""

    def __init__(self, rounds=1, section="functional"):
        self.rounds = rounds
        self.section = section
        self.real = section != "functional"

    def repetitions(self, name):
        """Short regression still cycles all widths, field tests run singly."""
        if not self.real:
            return 3
        return int(self.section == name)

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
        if not self.real:
            # A short window needs one actual batch even if the scheduler
            # preempts the worker just after the supervisor starts sampling.
            if func is None:
                await asyncio.sleep(0.01)
            else:
                completed = await func()
        else:
            limit = seconds + 0.1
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
        for _ in range(self.repetitions("disabled")):
            await self.window("disabled", 600)

    async def idle(self, ctl):
        """Authorized identities with no interfaces open."""
        for _ in range(self.repetitions("idle")):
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

        if self.section in ("functional", "protocol"):
            for width in (4, 12, 33, 64):
                samples = []
                for _ in range(self.rounds):
                    start = time.monotonic()
                    await scan(width)
                    samples.append(round(1000 * (time.monotonic() - start), 3))
                rows["refresh" + str(width)] = samples

            await drain()
            keys = _fault_keys(ctl.board)
            if any(ctl.board.state.get(k, {}).get(ref) for k, ref in keys):
                raise ValueError("synthetic route already restricted")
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
                    samples.append(
                        await asyncio.to_thread(
                            product_lab.send, lab, "chat", "chat", True, scenario
                        )
                    )
                    await drain()
                    await ctl.work(_finish_fault, ctl.board, keys, scenario)
                rows[tag] = samples
        report(
            cases={k: len(v) for k, v in rows.items()},
            timings=rows,
            schema=PRODUCT_SCHEMA,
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
                for _ in range(self.repetitions("load" + str(width))):
                    self.peak = 0
                    await self.window(
                        "load" + str(width), 60, lambda n=width: mixed(n)
                    )
                    if self.real and width < 4 and self.peak != width:
                        raise ValueError("upstream concurrency not reached")
            # The 150 ms four-client case above is still measured in full.
            # Independently require four overlapping 1 s streams each round.
            for _ in range(self.repetitions("overlap4")):
                self.peak = 0
                await self.window("overlap4", 60, lambda: mixed(4, "overlap"))
                if self.real and self.peak != 4:
                    raise ValueError("four simultaneous streams not observed")
            if lab.errors or ctl.board.state["gaps"]:
                raise WorkloadError(
                    "short workload incomplete", lab, ctl.board.state["gaps"]
                )
            # A single-pass functional check has no endurance phase.
            if self.section != "soak":
                return
            self.peak = 0
            self.long_run = True
            await self.window("soak", PRODUCT_SOAK_SECONDS, lambda: mixed(1))
            if lab.errors or ctl.board.state["gaps"]:
                raise WorkloadError(
                    "workload incomplete", lab, ctl.board.state["gaps"]
                )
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
    section = os.environ["NKG_SECTION"]
    rounds = 30 if section == "protocol" else 1
    load = Mixed(rounds, section)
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
        if entry := entry_failure(error):
            detail["entry"] = entry
        if isinstance(error, ValueError) and error.args:
            if error.args[0] in (
                "client contract mismatch",
                "measurement client error",
                "incorrect upstream dispatch",
                "fault case not settled",
                "missing synthetic denial",
                "synthetic route already restricted",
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
                if isinstance(error, product_lab.DispatchError):
                    detail["dispatch"] = error.details
                if isinstance(error, WorkloadError):
                    detail["counts"] = error.counts
                    detail["handler"] = error.handler
                if error.args[0] == "late first content":
                    detail["lateMs"] = error.args[1]
                    detail["stages"] = error.args[2]
        report(failed=detail)
        sys.exit(1)
