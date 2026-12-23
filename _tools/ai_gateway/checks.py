"""Independent synthetic fault, configuration and egress checks."""

from __future__ import annotations

import json
import re
import socketserver
import threading
import time
from collections import Counter
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor

from .contracts import kind
from .runtime import (
    CLOCK,
    DOMAINS,
    HOST,
    ROOT,
    Fleet,
    StartupError,
    address,
    alias,
    key,
    read_status,
)
from .traffic import Lab

INJECTIONS = (
    ("401", "chat", 0),
    ("403", "messages", 0),
    ("429", "gemini", 0),
    ("503", "xai", 0),
    ("cut", "responses", 1),
    ("eof", "gemini", 1),
    ("cancel", "xai", 1),
    ("timeout", "messages", 1),
)


def faults(arch: str, mode: str, rounds: int = 30) -> Iterator[dict]:
    """Restarts to avoid mistaking an existing cooldown for a new fault."""
    n = failures = 0
    while n < rounds:
        fleet = Fleet(arch, mode)
        with Lab(fleet) as lab:
            reason = None
            try:
                fleet.start()
                calls = {}
                for case, dst, replica in INJECTIONS:
                    calls[case] = lab.request("chat", dst, True, replica, case)
                    if case == "401":
                        calls["sameVendor"] = lab.request("chat", dst, True, 1)
                    if case == "429":
                        calls["crossVendor"] = lab.request(
                            "chat", "messages", True, 1
                        )
                fleet.check_ports()
            except StartupError as exc:
                reason = str(exc)
            finally:
                stopped = fleet.stop()
            if reason:
                failures += 1
                yield dict(interrupted=n + 1, reason=reason, stop=stopped)
                if failures >= 15 or stopped["flags"]:
                    raise StartupError(reason)
                continue
            n += 1
            yield dict(
                round=n, calls=calls, stop=stopped, errors=dict(lab.errors)
            )


def stability(arch: str, mode: str) -> Iterator[dict]:
    """Counts failed launches as outcomes instead of replacing them."""
    for n in range(30):
        fleet = Fleet(arch, mode, disable_image_tool=True)
        result = {"round": n + 1}
        with Lab(fleet) as lab:
            try:
                result["startMs"] = fleet.start()
                result["rows"] = [
                    lab.request("messages", "responses", False, i, "tools")
                    for i in range(2)
                ]
            except StartupError as exc:
                result["failed"] = str(exc)
            finally:
                result["stop"] = fleet.stop()
            result["errors"] = dict(lab.errors)
            yield result


def switching(
    arch: str, mode: str, trace_route: bool = False
) -> Iterator[dict]:
    """Tests only public priority/cooldown behavior, without a retry shim."""
    scenarios = (("same", ("chat", 1)), ("cross", ("messages", 0)))
    if trace_route:
        scenarios = (
            ("immediate", ("messages", 0)),
            ("delayed", ("messages", 0)),
        )
    for label, backup in scenarios:
        for n in range(30):
            fleet = Fleet(arch, mode)
            fleet.approved_pair = (("chat", 0), backup)
            result = dict(route=label, round=n + 1)
            with Lab(fleet) as lab:
                try:
                    fleet.start()
                    if trace_route:
                        lab.witnesses = []
                    selection = {"forced_model": "granted/chosen"}
                    rows = [
                        lab.request("chat", "chat", True, **selection),
                        lab.request(
                            "chat", "chat", True, case="429", **selection
                        ),
                    ]
                    if not fleet.multi:
                        # A second process cannot take over a call on this
                        # port. Confirm rejection, then test its own listener.
                        rows.append(
                            lab.request(
                                "chat", "chat", True, case="denied", **selection
                            )
                        )
                    if label == "delayed":
                        time.sleep(0.25)
                    rows.append(
                        lab.request(
                            "chat", backup[0], True, backup[1], **selection
                        )
                    )
                    result["rows"] = rows
                    if trace_route:
                        result["witnesses"] = lab.witnesses
                except StartupError as exc:
                    result["failed"] = str(exc)
                finally:
                    result["stop"] = fleet.stop()
                result["errors"] = dict(lab.errors)
                yield result


def followup(arch: str, mode: str) -> Iterator[dict]:
    """Checks target ordinals immediately and 250 ms after the rejection."""
    yield from switching(arch, mode, trace_route=True)


class Resolver(socketserver.BaseRequestHandler):
    """Isolated non-forwarding DNS responder. Retains only fixed categories."""

    def handle(self) -> None:
        packet, sock = self.request
        if len(packet) < 17:
            return
        pos = 12
        labels = []
        while pos < len(packet) and 0 < packet[pos] <= 63:
            end = pos + 1 + packet[pos]
            labels.append(packet[pos + 1 : end])
            pos = end
        if pos >= len(packet) or packet[pos] != 0:
            return
        name = b".".join(labels).lower()
        group = "other"
        if name == b"registry.npmjs.org":
            group = "npm"
        if name.startswith(b"antigravity-hub-auto-updater-") and name.endswith(
            b".run.app"
        ):
            group = "antigravity"
        self.server.queries[group] += 1
        negative = packet[:2] + b"\x81\x83\x00\x01" + bytes(6)
        sock.sendto(negative + packet[12 : pos + 5], self.client_address)


def _classify_traces(count):
    """Classifies connect destinations and discards the traces."""
    result = Counter()
    for i in range(count):
        path = ROOT / f"trace{i}"
        trace = path.read_text()
        if "connect(" not in trace:
            raise RuntimeError("incomplete trace")
        for line in trace.splitlines():
            if "connect(" not in line:
                continue
            if "AF_UNIX" in line:
                result["unix"] += 1
                continue
            port = re.search(r"sin_port=htons\((\d+)\)", line)
            host = re.search(r'inet_addr\("([0-9.]+)"\)', line)
            if not (port and host):
                result["unclassified"] += 1
            elif port[1] == "53" and host[1] == HOST:
                result["isolatedDns"] += 1
            elif port[1] == "443" and host[1] in {
                address(j) for j in range(len(DOMAINS))
            }:
                result["syntheticTls"] += 1
            else:
                result["unexpected"] += 1
        path.unlink()
    return dict(result)


def network(arch: str, mode: str) -> Iterator[dict]:
    """Verifies listeners, gated management, startup DNS and real egress."""
    dns = socketserver.UDPServer((HOST, 53), Resolver)
    dns.queries = Counter()
    thread = threading.Thread(
        target=dns.serve_forever, args=(0.05,), daemon=True
    )
    thread.start()
    fleet = Fleet(arch, mode, trace=True)
    try:
        with Lab(fleet) as lab:
            try:
                fleet.start()
                gates = {}
                for name, path in (
                    ("oldAdmin", "/v0/management/config"),
                    ("admin", "/v8/management/config"),
                    ("panel", "/management.html"),
                    ("debug", "/debug/pprof/"),
                    ("anonymous", "/v1/models"),
                ):
                    gates[name] = [
                        read_status(
                            18361 + i,
                            path,
                            "" if name == "anonymous" else fleet.clients[i],
                        )[0]
                        for i in range(len(fleet.clients))
                        for _ in range(30)
                    ]
                rows = [
                    lab.request(kind(d), d, False, rep)
                    for d in ("chat", "responses", "messages", "gemini", "xai")
                    for rep in (0, 1)
                ]
                time.sleep(1)
                fleet.check_ports()
            finally:
                stopped = fleet.stop()
            traces = _classify_traces(len(fleet.clients))
    finally:
        dns.shutdown()
        dns.server_close()
        thread.join()
    yield dict(
        gates=gates,
        connections=traces,
        dns=dict(dns.queries),
        stop=stopped,
        rows=rows,
        errors=dict(lab.errors),
    )


def _catalog(fleet, i):
    code, data = read_status(18361 + i, "/v1/models", fleet.clients[i])
    if code != 200:
        return None
    return {row["id"] for row in json.loads(data)["data"]}


def _wait(predicate):
    end = CLOCK() + 5
    while CLOCK() < end:
        if predicate():
            return True
        time.sleep(0.05)
    return False


def identity(lab: Lab) -> Iterator[dict]:
    """Exercises independent credentials, removal, rotation and reactivation."""
    fleet = lab.fleet
    with ThreadPoolExecutor(8) as pool:
        for n in range(30):
            futures = [
                pool.submit(lab.request, kind(dst), dst, True, rep)
                for dst in ("chat", "messages", "gemini", "xai")
                for rep in (0, 1)
            ]
            rows = [r.result() for r in futures]
            for model in ("bench-chat", "absent/bench-chat"):
                rows.append(
                    lab.request(
                        "chat", "chat", False, case="denied", forced_model=model
                    )
                )
            if not fleet.multi:
                rows.append(
                    lab.request(
                        "chat", "chat", False, 1, "denied", forced_slot=0
                    )
                )
            yield dict(round=n + 1, rows=rows)
    for n in range(30):
        old = fleet.clients[0]
        fleet.offline.add(0)
        fleet.write_config(0)
        removed = _wait(
            lambda: (
                (catalog := _catalog(fleet, 0)) is not None
                and alias("chat") not in catalog
            )
        )
        denial = lab.request("chat", "chat", False, case="denied")
        other = lab.request("chat", "chat", False, 1)
        fleet.previous.extend([old, fleet.keys[0]])
        fleet.clients[0] = key()
        fleet.keys[0] = key()
        fleet.offline.clear()
        fleet.write_config(0)
        restored = _wait(lambda: alias("chat") in (_catalog(fleet, 0) or set()))
        revoked = read_status(18361, "/v1/models", old)[0]
        recovered = lab.request("chat", "chat", False)
        yield dict(
            rotation=n + 1,
            removed=removed,
            restored=restored,
            oldStatus=revoked,
            rows=[denial, other, recovered],
        )


def sizes(lab: Lab) -> Iterator[dict]:
    """Compares both request sizes with identical per-protocol markers."""
    for size in (4096, 65536):
        for stream in (False, True):
            yield dict(
                size=size,
                stream=stream,
                rows=[
                    lab.request("chat", "chat", stream, i % 2, size=size)
                    for i in range(30)
                ],
            )
