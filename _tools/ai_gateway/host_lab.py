"""Exercise the private RelayKit host against the existing HTTPS witnesses."""

from __future__ import annotations

import http.client
import json
import secrets
import socket
import subprocess
import sys
import time
from pathlib import Path
from types import SimpleNamespace

from . import contracts, features, runtime, traffic


class UnixClient(http.client.HTTPConnection):
    """HTTP over a single private local socket."""

    def connect(self):
        self.sock = socket.socket(socket.AF_UNIX)
        self.sock.settimeout(self.timeout)
        self.sock.connect(self.host)


def run_case(lab, source, target, stream, n, case="normal", size=0):
    """Observe the vendor, the entire downstream stream and the final meter."""
    replica = n % 2
    model = "bench-" + target
    tag = secrets.token_hex(24)
    body = contracts.payload(source, model, stream, tag, size)
    padding = len(body) - len(contracts.payload(source, model, stream, tag))
    if case in features.CASES:
        body = features.extend(case, source, body)
    refused = case == "reference"
    call = traffic.Attempt(target, replica, case, padding, incremental=stream)
    lab.queue[tag] = call
    parsed = contracts.Parsed(source, stream)
    secret_value = lab.fleet.keys[runtime.account(target, replica)]
    job = dict(
        source=source,
        target=target,
        model=model,
        stream=stream,
        proof=secret_value,
        body=json.loads(body),
    )
    conn = UnixClient("/job/relay.sock", timeout=10)
    first = None
    start = time.monotonic()
    result = {}
    issues = call.problems
    try:
        conn.request(
            "POST", "/infer", contracts.encode(job), {"Host": "localhost"}
        )
        response = conn.getresponse()
        for line in response:
            if any(key.encode() in line for key in lab.fleet.keys):
                issues.add("outgoingLeak")
            record = json.loads(line)
            if "result" in record:
                result = record["result"]
            elif "event" in record:
                event = record["event"]
                parsed.consume(
                    b"[DONE]" if event == "[DONE]" else contracts.encode(event)
                )
                if parsed.parts and first is None:
                    first = time.monotonic()
                    call.first_read.set()
            else:
                issues.add("shape")
    except traffic.FAILURES:
        issues.add("read")
    finally:
        conn.close()
    end = time.monotonic()
    if call.upstream and not call.closed.wait(2):
        issues.add("drain")
    lab.queue.pop(tag)
    if refused:
        if (
            call.upstream
            or result.get("attempts") != 0
            or result.get("status") != 422
        ):
            issues.add("unsafeForward")
        return dict(
            issues=sorted(issues),
            attempts=len(call.upstream),
            status=result.get("status"),
        )
    if len(call.upstream) != 1 or result.get("attempts") != 1:
        issues.add("attempts")
    status = result.get("status")
    if case.isdecimal():
        if status != int(case):
            issues.add("status")
    elif case in ("cut", "eof"):
        if status != 502 or parsed.done:
            issues.add("earlySuccess")
    else:
        if status != 200:
            issues.add(result.get("reason", "http"))
        errors = parsed.issues()
        if case == "details":
            cache, reasoning = features.details(source, parsed.plain)
            if cache != 3:
                issues.add("cache")
            if "messages" not in (source, target) and reasoning != 2:
                issues.add("reasoning")
            if (
                source == "messages"
                and parsed.counts == [10, 7]
                or source == "gemini"
                and parsed.counts == [13, 5]
                and reasoning == 2
            ):
                errors.discard("usage")
        issues.update(errors)
        usage = result.get("usage", {})
        if [usage.get(k) for k in ("input", "output", "total")] != [13, 7, 20]:
            issues.add("meter")
        if stream and (first is None or not call.sent or first >= call.sent):
            issues.add("buffered")
    return dict(
        issues=sorted(issues),
        attempts=len(call.upstream),
        status=status,
        counts=parsed.counts,
        events=parsed.events,
        firstMs=None if first is None else round(1000 * (first - start), 3),
        totalMs=round(1000 * (end - start), 3),
    )


def main():
    """Run only in the read-only developer container with loopback networking."""
    runtime.check_isolation()
    arch, rounds = sys.argv[1], int(sys.argv[2])
    cmd = ["/relay", "/job/relay.sock"]
    if arch == "armv7":
        cmd[:0] = ["/qemu-arm", "-cpu", "cortex-a15"]
    fleet = SimpleNamespace(
        keys=[runtime.key() for _ in range(8)],
        clients=[runtime.key()],
        previous=[],
    )
    with traffic.Lab(fleet) as lab:
        with subprocess.Popen(
            cmd,
            env={
                "GOMAXPROCS": "2",
                "SSL_CERT_FILE": "/job/ca.crt",
                "SSL_CERT_DIR": "/job",
                "GOMEMLIMIT": "48MiB",
            },
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        ) as proc:
            try:
                for _ in range(500):
                    if Path("/job/relay.sock").is_socket():
                        break
                    if proc.poll() is not None:
                        raise RuntimeError("host failed to start")
                    time.sleep(0.02)
                else:
                    raise RuntimeError("host startup timeout")
                for target in runtime.PROVIDERS:
                    sources = contracts.FORMATS
                    if target == "xai":
                        sources = ("responses",)
                    for source in sources:
                        for stream in (False, True):
                            rows = [
                                run_case(lab, source, target, stream, n)
                                for n in range(rounds)
                            ]
                            print(
                                json.dumps(
                                    dict(
                                        source=source,
                                        target=target,
                                        stream=stream,
                                        rows=rows,
                                    )
                                ),
                                flush=True,
                            )
                        if rounds > 1:
                            for test in (
                                *features.CASES,
                                "tools-stream",
                                "image-stream",
                            ):
                                case = test.removesuffix("-stream")
                                rows = [
                                    run_case(
                                        lab,
                                        source,
                                        target,
                                        test.endswith("-stream"),
                                        n,
                                        case,
                                    )
                                    for n in range(rounds)
                                ]
                                print(
                                    json.dumps(
                                        dict(
                                            source=source,
                                            target=target,
                                            case=test,
                                            rows=rows,
                                        )
                                    ),
                                    flush=True,
                                )
                if rounds > 1:
                    for case in (
                        "401",
                        "402",
                        "403",
                        "429",
                        "503",
                        "cut",
                        "eof",
                    ):
                        rows = [
                            run_case(lab, "gemini", "messages", True, n, case)
                            for n in range(rounds)
                        ]
                        print(
                            json.dumps(dict(fault=case, rows=rows)), flush=True
                        )
                if lab.errors:
                    raise RuntimeError("mock vendor errors")
            finally:
                proc.terminate()
                proc.wait(10)
            if proc.returncode:
                raise RuntimeError("host exit failure")


if __name__ == "__main__":
    main()
