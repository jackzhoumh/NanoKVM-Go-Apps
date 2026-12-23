"""Loopback vendor simulators and observable end-to-end call checks."""

from __future__ import annotations

import collections
import http.client
import http.server
import json
import re
import socket
import ssl
import subprocess
import threading
import time
import urllib.parse
from dataclasses import dataclass, field

from .contracts import (
    Parsed,
    answer,
    encode,
    kind,
    payload,
    route,
    valid_turns,
)
from .features import CASES, add_detail, details, extend, preserved
from .runtime import (
    AUTH,
    CLOCK,
    DOMAINS,
    HOST,
    ROOT,
    account,
    address,
    alias,
    key,
    provider_index,
)

FAILURES = (
    OSError,
    http.client.HTTPException,
    ValueError,
    LookupError,
    TypeError,
    AttributeError,
)


@dataclass
class Attempt:
    """A transient expectation for a single logical request."""

    dest: str
    replica: int
    scenario: str
    padding: int
    upstream: list = field(default_factory=list)
    problems: set = field(default_factory=set)
    sent: float = 0
    first_sent: float = 0
    stages: dict = field(default_factory=dict)
    drain: float = 0
    closed: threading.Event = field(default_factory=threading.Event)
    first_read: threading.Event = field(default_factory=threading.Event)
    incremental: bool = False


def _certificate():
    cert = ROOT / "ca.crt"
    private = ROOT / "session.pem"
    subprocess.run(
        [
            "openssl",
            "req",
            "-new",
            "-newkey",
            "ec",
            "-pkeyopt",
            "ec_paramgen_curve:P-256",
            "-x509",
            "-nodes",
            "-config",
            "/dev/null",
            "-keyout",
            str(private),
            "-out",
            str(cert),
            "-subj",
            "/CN=mock",
            "-addext",
            "subjectAltName=" + ",".join("DNS:" + d for d in DOMAINS),
        ],
        check=True,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.load_cert_chain(cert, private)
    private.unlink()
    return context


class Server(http.server.ThreadingHTTPServer):
    """Only accepts the local test clients."""

    def handle_error(
        self, request: socket.socket, client_address: tuple
    ) -> None:
        self.lab.errors["handler"] += 1


class Handler(http.server.BaseHTTPRequestHandler):
    """Dispatches synthetic replies solely by upstream request shape."""

    protocol_version = "HTTP/1.1"
    disable_nagle_algorithm = True

    def log_message(self, *args: object) -> None:
        pass

    def do_GET(self) -> None:
        self.server.lab.errors["unexpectedGet"] += 1
        self.send_error(404)

    def do_POST(self) -> None:
        lab = self.server.lab
        size = int(self.headers.get("Content-Length", -1))
        if not 0 < size <= 256 * 1024:
            lab.errors["bodyLength"] += 1
            self.send_error(400)
            return
        raw = self.rfile.read(size)
        tag = re.search(rb"probe-text-([a-f0-9]{48})", raw)
        marker = tag[1].decode() if tag else ""
        call = lab.queue.get(marker)
        if not call:
            lab.errors["unknownAttempt"] += 1
            self.send_error(400)
            return
        with lab.lock:
            lab.live += 1
            lab.peak = max(lab.peak, lab.live)
        try:
            self.dispatch(call, raw, marker)
        except (OSError, http.client.HTTPException):
            pass
        finally:
            with lab.lock:
                lab.live -= 1
            call.drain = CLOCK()
            call.closed.set()

    def dispatch(self, call: Attempt, raw: bytes, marker: str) -> None:
        lab = self.server.lab
        fmt = kind(call.dest)
        slot = account(call.dest, call.replica)
        body = json.loads(raw)
        path = urllib.parse.urlsplit(self.path)
        query = urllib.parse.parse_qs(path.query)
        model = "bench-" + call.dest
        stream = body.get("stream") is True
        if fmt == "gemini":
            stream = path.path.endswith(":streamGenerateContent")
            if stream and query.get("alt", query.get("$alt")) != ["sse"]:
                call.problems.add("geminiTransport")
        elif body.get("model") != model:
            call.problems.add("model")
        call.upstream.append((self.server.vendor, stream))
        if path.path != route(fmt, model, stream).split("?")[0]:
            call.problems.add("protocol")
        if (
            self.server.vendor != provider_index(call.dest)
            or self.headers.get("Host") != DOMAINS[self.server.vendor]
        ):
            call.problems.add("destination")
        proof = lab.fleet.keys[slot]
        headers = dict((k.lower(), v) for k, v in self.headers.items())
        expected = {
            "messages": headers.get("x-api-key"),
            "gemini": headers.get("x-goog-api-key"),
        }.get(fmt, headers.get("authorization", "").removeprefix("Bearer "))
        if proof != expected:
            call.problems.add("credential")
        envelope = str(headers) + self.path + raw.decode()
        if any(k in envelope for k in lab.fleet.clients + lab.fleet.previous):
            call.problems.add("outgoingLeak")
        if proof in self.path or proof in raw.decode():
            call.problems.add("secretLocation")
        if any(k in envelope for k in lab.fleet.keys if k != proof):
            call.problems.add("otherCredential")
        if lab.witnesses is not None:
            # Retain only the simulated vendor and key ordinal. A wrong
            # destination must never receive the expected vendor's response.
            matched = [
                i for i, k in enumerate(lab.fleet.keys) if k in str(headers)
            ]
            lab.witnesses.append([self.server.vendor, matched])
            if call.problems:
                return self.send_json_error(409)
        case = call.scenario
        if case == "tools":
            for entry in body.get("tools", []):
                if entry.get("type") == "image_generation":
                    call.problems.add("addedImageTool")
            if b'"":' in encode(body.get("tools", [])):
                call.problems.add("emptySchemaKey")
        if case in CASES and not preserved(case, fmt, body):
            call.problems.add(case)
        if case not in {"tools", "image"} and not valid_turns(
            fmt, body, marker, call.padding
        ):
            call.problems.add("history")
        if case.isdecimal():
            return self.send_json_error(int(case))
        if case == "timeout":
            time.sleep(0.55)
        detail = add_detail if case == "details" else None
        chunks = answer(fmt, model, stream, case == "fullDelta", detail)
        total = sum(map(len, chunks))
        if case in {"cut", "eof"}:
            chunks = chunks[
                : next(
                    (i + 1 for i, s in enumerate(chunks) if b"segment-" in s), 1
                )
            ]
        self.send_response(200)
        self.send_header(
            "Content-Type",
            "text/event-stream" if stream else "application/json",
        )
        if case == "cut":
            self.close_connection = True
        else:
            total = sum(map(len, chunks))
        self.send_header("Content-Length", str(total))
        self.end_headers()
        first = True
        for chunk in chunks:
            if b"segment-" in chunk and first:
                first = False
                call.first_sent = CLOCK()
                self.wfile.write(chunk)
                self.wfile.flush()
                if stream and case == "overlap":
                    time.sleep(1.0)
                elif stream and case in {"load", "cancel"}:
                    time.sleep(0.15)
                elif stream and call.incremental and case not in {"cut", "eof"}:
                    # A streaming client must observe a real first delta
                    # before the server releases the rest of the stream.
                    call.first_read.wait(0.5)
                continue
            call.sent = CLOCK()
            self.wfile.write(chunk)
            self.wfile.flush()

    def send_json_error(self, code: int) -> None:
        data = b'{"error":{"type":"synthetic","message":"rejected"}}'
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)


class Lab:
    """Keeps credentials, conversations and synthesized replies in memory."""

    def __init__(self, fleet):
        self.fleet = fleet
        self.witnesses = None
        self.queue = {}
        self.errors = collections.Counter()
        self.lock = threading.Lock()
        self.peak = self.live = 0
        self.servers = []

    def __enter__(self):
        tls = _certificate()
        for vendor, name in enumerate(DOMAINS):
            if socket.gethostbyname_ex(name)[2] != [address(vendor)]:
                raise RuntimeError("invalid mock host")
            server = Server((address(vendor), 443), Handler)
            server.vendor = vendor
            server.lab = self
            server.socket = tls.wrap_socket(server.socket, server_side=True)
            task = threading.Thread(
                target=server.serve_forever, args=(0.03,), daemon=True
            )
            task.start()
            self.servers.append((server, task))
        return self

    def __exit__(self, *exc):
        for server, task in self.servers:
            server.shutdown()
            server.server_close()
            task.join()
        (ROOT / "ca.crt").unlink()

    def request(
        self,
        src: str,
        dst: str,
        stream: bool,
        replica: int = 0,
        case: str = "normal",
        size: int = 0,
        *,
        forced_model: str | None = None,
        forced_slot: int | None = None,
    ) -> list:
        """Measures a single call and returns only de-identified assertions."""
        tag = key()
        model = forced_model or alias(dst, replica)
        slot = account(dst, replica) if forced_slot is None else forced_slot
        port, client = self.fleet.target(slot)
        body = payload(src, model, stream, tag, size)
        padding = len(body) - len(payload(src, model, stream, tag))
        if case in CASES:
            body = extend(case, src, body)
        call = Attempt(dst, replica, case, padding, incremental=stream)
        self.queue[tag] = call
        parsed = Parsed(src, stream)
        headers = {"Content-Type": "application/json"}
        if src == "messages":
            headers["x-api-key"] = client
        elif src == "gemini":
            headers["x-goog-api-key"] = client
        else:
            headers[AUTH] = "Bearer " + client
        status = 0
        first = None
        failure = ""
        start = CLOCK()
        conn = http.client.HTTPConnection(
            HOST, port, timeout=0.20 if case == "timeout" else 10
        )
        try:
            conn.request("POST", route(src, model, stream), body, headers)
            with conn.getresponse() as resp:
                status = resp.status
                if status != 200:
                    resp.read(8192)
                elif not stream:
                    parsed.consume(resp.read(512 * 1024))
                    first = CLOCK()
                else:
                    if resp.headers.get_content_type() != "text/event-stream":
                        parsed.errors.add("mime")
                    for line in resp:
                        if not line.startswith(b"data:"):
                            continue
                        parsed.consume(line[5:].strip())
                        if parsed.parts and first is None:
                            first = CLOCK()
                            call.first_read.set()
                            if case == "cancel":
                                break
        except socket.timeout:
            failure = "timeout"
        except FAILURES:
            failure = "read"
        finally:
            conn.close()
        end = CLOCK()
        if call.upstream and not call.closed.wait(2):
            call.problems.add("drain")
        self.queue.pop(tag)
        issues = call.problems
        if len(call.upstream) > 1:
            issues.add("replay")
        extras = [None, None] if case == "details" else []
        if case in CASES or case in {"normal", "load", "fullDelta"}:
            if len(call.upstream) != 1:
                issues.add("attempts")
            if status != 200 or failure:
                issues.add(failure or "http")
            else:
                problems = parsed.issues()
                if case == "details":
                    extras = list(details(src, parsed.plain))
                    if extras[0] != 3:
                        issues.add("cache")
                    if (
                        src != "messages"
                        and dst != "messages"
                        and extras[1] != 2
                    ):
                        issues.add("reasoning")
                    if src == "messages" and parsed.counts == [10, 7]:
                        problems.discard("usage")
                    if src == "gemini" and parsed.counts == [13, 5]:
                        problems.discard("usage")
                    if (
                        src == "gemini"
                        and extras[1] == 2
                        and parsed.counts[1] != 5
                    ):
                        issues.add("candidateBreakdown")
                issues |= problems
                if stream and (
                    not first or not call.sent or first >= call.sent
                ):
                    issues.add("buffered")
        elif case == "denied":
            if (
                status not in (400, 401, 403, 404, 429, 502, 503)
                or call.upstream
            ):
                issues.add("unauthorized")
        else:
            if not call.upstream:
                issues.add("noInjection")
            if case.isdecimal() and status != int(case):
                issues.add("errorStatus")
            if case == "timeout" and failure != "timeout":
                issues.add("timeoutNotObserved")
            if case == "cancel" and first is None:
                issues.add("cancelNotObserved")
            if case in {"cut", "eof"} and (
                first is None or (parsed.done and parsed.finish)
            ):
                issues.add("cutTerminal")
        return [
            status,
            len(call.upstream),
            int(call.upstream[0][1]) if call.upstream else None,
            round((first - start) * 1000, 3) if first else None,
            round((end - start) * 1000, 3),
            round(max(0, call.drain - end) * 1000, 3),
            sorted(issues),
            *parsed.counts,
            *extras,
        ]
