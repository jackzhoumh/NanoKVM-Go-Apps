"""Exercise the actual HTTPS controller and native host in a private namespace."""

from __future__ import annotations

import asyncio
import http.client
import json
import os
import secrets
import ssl
import subprocess
import sys
import time
from types import SimpleNamespace

from . import contracts, features, runtime, traffic

ROOT = runtime.ROOT
PORT = 19373


def prepare(lab, src, dst, stream, case, size):
    """Register the vendor expectation before sending a synthetic request."""
    tag = runtime.key()
    model = "bench-" + dst
    payload = contracts.payload(src, model, stream, tag, size)
    call = traffic.Attempt(
        dst,
        0,
        case,
        len(payload) - len(contracts.payload(src, model, stream, tag)),
        incremental=stream,
    )
    proof = (
        lab.fleet.keys[runtime.account(dst)]
        if case == "direct"
        else lab.fleet.clients[0]
    )
    lab.queue[tag] = call
    return (
        dict(
            tag=tag,
            src=src,
            dst=dst,
            stream=stream,
            case=case,
            size=size,
            proof=proof,
        ),
        call,
    )


def measure(lab, job, on_first, launch=None):
    """Observe the first parsed content using the shared OS monotonic clock."""
    src, dst, stream = job["src"], job["dst"], job["stream"]
    case = job["case"]
    model = "bench-" + dst
    req = contracts.payload(src, model, stream, job["tag"], job["size"])
    if case in ("tools", "image"):
        req = features.extend(case, src, req)
    material = job["proof"]
    if case == "direct":
        destination = runtime.DOMAINS[runtime.provider_index(dst)]
        port = 443
        tls = lab.vendor_tls
    else:
        destination = runtime.HOST
        port = PORT
        tls = lab.client_tls
    conn = http.client.HTTPSConnection(
        destination, port, context=tls, timeout=15
    )
    parsed = contracts.Parsed(src, stream)
    first = None
    start = time.monotonic()
    try:
        path = contracts.route(src, model, stream)
        headers = {
            runtime.AUTH: "Bearer " + material,
            "Content-Type": "application/json",
        }
        # Finish connection and request preparation in every client before
        # releasing any bytes. Keep all preparation in the latency sample.
        if launch is not None:
            conn.connect()
            conn.putrequest("POST", path)
            conn.putheader("Content-Length", str(len(req)))
            for key, value in headers.items():
                conn.putheader(key, value)
            launch.wait(timeout=10)
            conn.endheaders(req)
        else:
            conn.request("POST", path, req, headers)
        if case == "timeout":
            conn.sock.settimeout(0.25)
        r = conn.getresponse()
        if case.isdecimal():
            if r.status != int(case):
                raise ValueError("wrong error")
            r.read()
        elif r.status != 200:
            raise ValueError("unexpected status " + str(r.status))
        elif not stream:
            parsed.consume(r.read())
        else:
            try:
                for line in r:
                    if not line.startswith(b"data:"):
                        continue
                    parsed.consume(line[5:].strip())
                    if parsed.parts and first is None:
                        first = time.monotonic()
                        on_first()
                        if case == "cancel":
                            break
            except http.client.IncompleteRead:
                if case not in ("cut", "eof"):
                    raise
    except TimeoutError:
        if case != "timeout":
            raise
    finally:
        conn.close()
    return dict(
        start=start,
        first=first,
        done=parsed.done,
        issues=sorted(parsed.issues()),
    )


class DispatchError(ValueError):
    """Expose only bounded fixture labels and counters for failed trials."""

    def __init__(self, call, case, stream):
        super().__init__("incorrect upstream dispatch")
        self.details = {
            "scenario": case
            if case
            in {
                "normal",
                "image",
                "tools",
                "direct",
                "relay",
                "load",
                "overlap",
                "400",
                "403",
                "cancel",
                "timeout",
                "eof",
                "cut",
            }
            else "other",
            "destination": (
                call.dest if call.dest in runtime.PROVIDERS else "other"
            ),
            "stream": bool(stream),
            "attempts": len(call.upstream),
            "closed": call.closed.is_set(),
            "problems": sorted(
                call.problems
                & {
                    "credential",
                    "history",
                    "model",
                    "protocol",
                    "destination",
                    "outgoingLeak",
                    "otherCredential",
                    "secretLocation",
                    "geminiTransport",
                    "addedImageTool",
                    "emptySchemaKey",
                    "image",
                    "tools",
                }
            ),
        }


def verdict(row, call, stream, case):
    """Accept a call only when independent observations agree."""
    if "error" in row:
        raise ValueError("measurement client error")
    first, start = row["first"], row["start"]
    if len(call.upstream) != 1 or call.problems or not call.closed.wait(3):
        raise DispatchError(call, case, stream)
    if case in ("cut", "eof", "cancel", "timeout"):
        if row["done"]:
            raise ValueError("premature terminal")
    elif not case.isdecimal():
        if row["issues"]:
            raise ValueError("client contract mismatch", row["issues"])
        if stream and (not first or first >= call.sent):
            delay = None if not first else round(1000 * (first - call.sent), 3)
            raise ValueError("late first content", delay, _timing(row, call))
    return [
        round((time.monotonic() - start) * 1000, 3),
        round((first - start) * 1000, 3) if first else None,
    ]


class Client:
    """A single isolated client process with one to four HTTPS connections."""

    def __init__(self):
        self.proc = subprocess.Popen(
            [sys.executable, "-B", "-s", "-m", "ai_gateway.device_client"],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            bufsize=0,
            stderr=subprocess.DEVNULL,
        )
        try:
            if self.read() != {"ready": True}:
                raise RuntimeError("client did not start")
        except BaseException:
            self.close()
            raise

    def read(self):
        import select

        if not select.select([self.proc.stdout], [], [], 45)[0]:
            raise TimeoutError("client monitoring timeout")
        return json.loads(self.proc.stdout.readline(8192))

    def batch(self, jobs, calls):
        self.proc.stdin.write(json.dumps(jobs).encode() + b"\n")
        self.proc.stdin.flush()
        while True:
            msg = self.read()
            if "first" in msg:
                calls[msg["first"]].first_read.set()
            else:
                rows = msg["rows"]
                if len(rows) != len(calls):
                    raise ValueError("measurement client error")
                return rows

    def close(self):
        self.proc.stdin.close()
        try:
            self.proc.wait(5)
        except subprocess.TimeoutExpired:
            self.proc.kill()
            self.proc.wait()
        self.proc.stdout.close()


def observe_delivery(lab, ctl, web):
    """Observe real writes and first content without changing event delivery."""
    send = ctl.host.send
    begin = ctl.board.begin_batch
    running = {}

    def start(requests):
        before = time.monotonic()
        results = begin(requests)
        committed = time.monotonic()
        for request, result in zip(requests, results, strict=True):
            _, source, _, stream, body = request
            if (
                source != "gemini"
                or not stream
                or isinstance(result, Exception)
            ):
                continue
            _, job = result
            text = body["contents"][-1]["parts"][0].get("text", "")
            call = lab.queue.get(text.removeprefix("probe-text-"))
            if call and call.scenario in ("load", "overlap"):
                call.stages["writerStart"] = before
                call.stages["reserved"] = committed
                running[id(job)] = call
        return results

    async def forward(path, job, emit=None):
        call = running.pop(id(job), None)
        if not call:
            return await send(path, job, emit)
        call.stages["dispatch"] = time.monotonic()

        async def first(event):
            if (
                "read" not in call.stages
                and isinstance(event, dict)
                and web._content(job["source"], event)
            ):
                call.stages["read"] = time.monotonic()
                await emit(event)
                call.stages["flushed"] = time.monotonic()
            else:
                await emit(event)

        return await send(path, job, first)

    ctl.board.begin_batch = start
    ctl.host.send = forward


def _timing(row, call):
    observed = call.stages | dict(
        start=row.get("start"),
        client=row.get("first"),
        upstream=call.first_sent,
        last=call.sent,
    )
    if not all(observed.values()):
        return {}
    return {
        k: round((v - observed["upstream"]) * 1000, 4)
        for k, v in observed.items()
    }


def batch(lab, src, dst, stream, case, size, width):
    """Keep every witness alive until all clients return their observations."""
    jobs, calls = zip(
        *(prepare(lab, src, dst, stream, case, size) for _ in range(width))
    )
    try:
        client = getattr(lab, "client", None)
        if client is None:
            if width != 1:
                raise ValueError("measurement client missing")
            rows = [measure(lab, jobs[0], calls[0].first_read.set)]
        else:
            rows = client.batch(jobs, calls)
        if case in ("load", "overlap") and getattr(lab, "witness", None):
            for row, call in zip(rows, calls, strict=True):
                lab.witness(_timing(row, call))
        return [
            verdict(row, call, stream, case)
            for row, call in zip(rows, calls, strict=True)
        ]
    finally:
        for job in jobs:
            lab.queue.pop(job["tag"], None)


def send(lab, src, dst, stream, case="normal", size=0):
    """Check one synthetic request against its independent vendor witness."""
    return batch(lab, src, dst, stream, case, size, 1)[0]


def grant(board, fleet):
    """Prepare authorized synthetic accounts without persistent credentials."""

    def put(op, **items):
        return board.command(
            dict(
                op=op,
                confirmed=True,
                revision=board.config["revision"],
                **items,
            )
        )

    # Synthetic model prices live only in the network-isolated supervisor.
    from dashboard import fees

    names = []
    for dst in runtime.PROVIDERS:
        name = "bench-" + dst
        names.append(name)
        put(
            "account",
            name=name,
            target=dst,
            scope=name,
            model=name,
            call=fleet.keys[runtime.account(dst)],
        )
        board.prices[1][fees.PROVIDERS[dst]][name] = [1000000, 1, 1]
        put(
            "group",
            name=name,
            members=[name],
            monthCents=100000,
            inputPriceMicros=1,
            outputPriceMicros=1,
        )
    put("runtime", externalEnabled=True, historyEnabled=True)
    fleet.clients.append(
        put("grant", name="sample", groups=names, role="invoke", days=1)[
            "issued"
        ]
    )


async def suite(lab, ctl, rounds):
    """Returns only relative, numeric results. Never emits payloads."""
    rows = {}
    for dst in runtime.PROVIDERS:
        for src in ("responses",) if dst == "xai" else contracts.FORMATS:
            for stream in (False, True):
                name = "xai" if dst == "xai" else src + "-" + dst
                name += "-stream" if stream else "-plain"
                for case in ("normal", "image", "tools"):
                    key = name if case == "normal" else name + "-" + case
                    rows[key] = [
                        await asyncio.to_thread(
                            send, lab, src, dst, stream, case
                        )
                        for _ in range(rounds)
                    ]
    for size in (4096, 65536):
        for route in ("direct", "relay"):
            rows[route + str(size)] = [
                await asyncio.to_thread(
                    send, lab, "chat", "chat", True, route, size
                )
                for _ in range(rounds)
            ]
    if lab.errors:
        raise ValueError("vendor witness error")
    for _ in range(100):
        if not ctl.calls:
            break
        await asyncio.sleep(0.03)
    totals = (await ctl.work(ctl.board.query, {}))["summary"]
    if (
        totals["successes"] != 104 * rounds
        or totals["attempts"] != 104 * rounds
    ):
        raise ValueError("incorrect ledger count")
    return rows


async def exercise(lab, arch, rounds, extended=None):
    """Only the test supervisor knows temporary paths, certificates and mocks."""
    from dashboard import network, server, store, web
    from tornado.httpserver import HTTPServer

    data, archive = ROOT / "data", ROOT / "history"
    data.mkdir(mode=0o700)
    archive.mkdir(mode=0o700)
    board = store.Board(data, archive, secrets.token_bytes(32))
    ctl = server.Control(board)
    ctl.host.folder = ROOT
    path = ROOT / "relay.sock"
    ctx = web.Context(ctl)
    ctx.hosts = {runtime.HOST + ":" + str(PORT)}
    secure, _ = network.tls(data, [runtime.HOST], board.budget)
    lab.client_tls = ssl.create_default_context(cafile=str(data / "web.pem"))
    lab.vendor_tls = ssl.create_default_context(cafile=str(ROOT / "ca.crt"))
    https = HTTPServer(
        web.application(ctx), ssl_options=secure, max_body_size=4 << 20
    )
    cmd = ["/relay", str(path)]
    if arch == "armv7":
        cmd[:0] = ["/qemu-arm", "-cpu", "cortex-a15"]
    try:
        ctl.host.proc = await asyncio.create_subprocess_exec(
            *cmd,
            env=dict(
                GOMAXPROCS="2",
                GOMEMLIMIT="48MiB",
                SSL_CERT_FILE=str(ROOT / "ca.crt"),
                SSL_CERT_DIR=str(ROOT),
            ),
            stderr=asyncio.subprocess.DEVNULL,
        )
        ctl.host.sock = path
        for _ in range(500):
            if path.is_socket():
                break
            await asyncio.sleep(0.02)
        if not path.is_socket():
            raise RuntimeError("start failed")
        https.listen(PORT, address=runtime.HOST)
        if extended:
            observe_delivery(lab, ctl, web)
            await extended.empty(ctl)
        grant(board, lab.fleet)
        if extended:
            await extended.idle(ctl)
        if extended:
            lab.client = await asyncio.to_thread(Client)
        if extended and extended.section not in ("functional", "protocol"):
            result = {}
        else:
            result = await suite(lab, ctl, rounds)
        if extended:
            await extended(lab, ctl, result)
        return result
    finally:
        if getattr(lab, "client", None):
            await asyncio.to_thread(lab.client.close)
        https.stop()
        await https.close_all_connections()
        await ctl.host.close()
        ctl.worker.shutdown()


def main():
    """Require loopback-only, rootless operation even for one request."""
    runtime.check_isolation()
    os.umask(0o077)
    sys.path.insert(0, "/app")
    fleet = SimpleNamespace(
        keys=[runtime.key() for _ in range(8)], clients=[], previous=[]
    )
    mixed = None
    if "standard" in sys.argv[3:]:
        from dashboard import web

        class Standard(web.Inference):
            """A/B control for the app hook. The Tornado library is unchanged."""

            def _stream_delivery(self):
                pass

        web.Inference = Standard
    if any(k in sys.argv[3:] for k in ("mixed", "load1", "load2", "load4", "overlap4")):
        from .device_load import Mixed, ModelHandler

        traffic.Handler = ModelHandler
        mixed = Mixed(1, "functional" if sys.argv[3] == "mixed" else sys.argv[3])
    with traffic.Lab(fleet) as lab:
        result = asyncio.run(
            exercise(lab, sys.argv[1], int(sys.argv[2]), mixed)
        )
    print(json.dumps(result))


if __name__ == "__main__":
    main()
