"""Drive the installed Dice panel socket and validate synthetic work in memory."""

from __future__ import annotations

import json
import os
import secrets
import socket
import sqlite3
import threading
import time
from contextlib import closing
from pathlib import Path

PANEL = "/run/dice-go/panel.sock"
RULE = {
    "groups": [{"count": 4, "sides": 6, "keep": "kh", "amount": 3}],
    "modifier": 0,
}
DURATION = 1800


def call(op: str, **fields) -> dict:
    """Send one private IPC operation. Do not log or persist its payload."""
    with socket.socket(socket.AF_UNIX) as conn:
        conn.settimeout(6)
        conn.connect(PANEL)
        with conn.makefile("rb") as response:
            conn.sendall(json.dumps(dict(op=op, **fields)).encode() + b"\n")
            return json.loads(response.readline(1 << 20))


def state() -> dict:
    """Reject missing web owners and unknown storage before starting work."""
    current = call("state")
    if (
        not current.get("webClients")
        or not current["webAccess"]["activePort"]
        or current["storage"]["unknown"]
        or current["setup"].get("problem") != ""
    ):
        raise RuntimeError("unavailable")
    return current


def _history(limit):
    cursor = 0
    keys = set()
    for _ in range(limit // 10 + 1):
        page = call("history", cursor=cursor)
        for entry in page["items"]:
            key = entry["roundId"]
            if key in keys:
                raise RuntimeError("duplicate")
            keys.add(key)
        cursor = page["next"]
        if not cursor:
            return keys
    raise RuntimeError("unexpected history")


def _valid(reply, request):
    if "error" in reply:
        # The installed engine intentionally maps several child failures to
        # one budget error. Only the isolated worker can identify a timeout.
        if request["op"] == "probability" and "超出预算" in reply["error"]:
            return "budget"
        return (
            "busy"
            if "忙" in reply["error"] or "计算中" in reply["error"]
            else "rejected"
        )
    if request["op"] == "probability":
        # Expected mean from enumerating all 6**4 equally likely tuples.
        return (
            "ok"
            if reply["meanExact"] == "15869/1296"
            and len(reply["points"]) == 16
            and sum(int(p[2]) for p in reply["points"])
            == int(reply["denominator"])
            else "mismatch"
        )
    faces = reply["groups"][0]["dice"]
    values = [d["value"] for d in faces]
    valid = (
        reply["roundId"] == request["requestId"]
        and reply["configSnapshot"] == RULE
        and not reply["usedPrecisePhysics"]
        and len(values) == 4
        and all(1 <= n <= 6 for n in values)
        and sorted(d["value"] for d in faces if d["kept"]) == sorted(values)[1:]
        and sum(sorted(values)[1:]) == reply["total"]
    )
    return "ok" if valid else "mismatch"


class Campaign:
    """One installed workload. Never retry a timed out or ambiguous write."""

    def __init__(self):
        snapshot = state()
        if snapshot["config"]["rule"] != RULE:
            raise RuntimeError("rule")
        self.revision = snapshot["revision"]
        self.generation = snapshot["generation"]
        self.before = _history(20000)
        self.sent = set()
        self.accepted = set()
        self.events = {"roll": [], "probability": []}
        self.stop = threading.Event()
        self.errors = []
        self.threads = []
        self.analyzing = threading.Event()

    def _invoke(self, op, request):
        try:
            return _valid(call(**request), request)
        except TimeoutError:
            return "timeout"
        except (ConnectionError, OSError):
            return "connection"
        except (ValueError, TypeError, IndexError, KeyError):
            return "mismatch"

    def _drive(self, op, interval, offset):
        previous = -1.0
        finished = -1.0
        for slot in range(offset, DURATION, interval):
            deadline = self.start + slot
            if finished > deadline:
                self.events[op].append([slot, "skipped", None, None])
                continue
            until = max(deadline, previous + interval)
            if self.stop.wait(max(0, until - time.monotonic())):
                return
            if time.monotonic() >= deadline + interval:
                self.events[op].append([slot, "skipped", None, None])
                continue
            if op == "roll":
                key = secrets.token_hex(16)
                request = dict(
                    op=op,
                    generation=self.generation,
                    revision=self.revision,
                    requestId=key,
                )
                self.sent.add(key)
            else:
                request = dict(op=op, rule=RULE, target=7)
            previous = time.monotonic()
            if op == "probability":
                self.analyzing.set()
            try:
                status = self._invoke(op, request)
            finally:
                self.analyzing.clear()
            finished = time.monotonic()
            elapsed = round(1000 * (finished - previous), 3)
            self.events[op].append(
                [slot, status, elapsed, round(1000 * (previous - deadline), 3)]
            )
            if op == "roll" and status == "ok":
                self.accepted.add(key)
            if status in ("mismatch", "connection", "rejected"):
                self.errors.append(status)
                self.stop.set()
                return

    def launch(self, start: float) -> None:
        """Use independent clocks so probability never serializes all rolls."""
        self.start = start
        for pair in (("roll", 1, 0), ("probability", 60, 15)):
            task = threading.Thread(target=self._drive, args=pair, daemon=True)
            task.start()
            self.threads.append(task)

    def close(self) -> None:
        """End scheduling and wait for bounded in-flight IPC requests."""
        self.stop.set()
        for task in self.threads:
            task.join(timeout=7)
            if task.is_alive():
                raise TimeoutError("worker")

    def verify(self) -> dict:
        """Return counts only. Compare all IDs locally, including late commits."""
        snapshot = state()
        if (
            snapshot["generation"] != self.generation
            or snapshot["revision"] != self.revision
            or self.errors
        ):
            raise RuntimeError("state changed")
        after = _history(len(self.before) + DURATION + 10)
        added = after - self.before
        return dict(
            before=len(self.before),
            after=len(after),
            added=len(added),
            missing=len(self.accepted - added),
            foreign=len(added - self.sent),
            late=len(added - self.accepted),
            lost=len(self.before - after),
            duplicate=len(self.events["roll"])
            - len(self.sent)
            - sum(x[1] == "skipped" for x in self.events["roll"]),
        )


def usage() -> dict:
    """Describe only the allocated and logical size of the history file."""
    path = Path("/home/dice-go/history/rolls.sqlite")
    if not os.path.lexists(path):
        return dict(databaseBytes=0, allocatedBytes=0)
    if path.resolve() != path or not path.is_file():
        raise RuntimeError("unsafe history")
    st = path.stat()
    return dict(databaseBytes=st.st_size, allocatedBytes=st.st_blocks * 512)


def audit_history() -> dict:
    """Check the synthetic board locally. Return no records or identifiers."""
    path = Path("/home/dice-go/history/rolls.sqlite")
    if path.resolve() != path or not path.is_file():
        raise RuntimeError("missing history")
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as db:
        db.execute("PRAGMA query_only=ON")
        db.execute("PRAGMA trusted_schema=OFF")
        db.execute("BEGIN")
        integrity = db.execute("PRAGMA quick_check").fetchall() == [("ok",)]
        count, unique = db.execute(
            "SELECT count(*), count(DISTINCT rid) FROM rolls"
        ).fetchone()
        suffix = mismatches = 0
        for key, payload in db.execute(
            "SELECT rid, payload FROM rolls ORDER BY seq DESC"
        ):
            row = json.loads(payload)
            if row.get("renderMode") != "device2d":
                break
            suffix += 1
            request = {"op": "roll", "requestId": key}
            if _valid(row, request) != "ok":
                mismatches += 1
    return {
        "records": count,
        "unique": unique,
        "integrity": integrity,
        "deviceSuffix": suffix,
        "mismatches": mismatches,
    }


def exercise() -> dict:
    """Test a verified synthetic board without clearing history or preferences."""
    start = state()
    if start["config"]["rule"] != RULE:
        raise RuntimeError("rule")
    before = _history(20000)
    key = secrets.token_hex(16)
    arg = dict(
        generation=start["generation"],
        revision=start["revision"],
        requestId=key,
    )
    result = call("roll", **arg)
    if _valid(result, dict(arg, op="roll")) != "ok":
        raise RuntimeError("result")
    repeated = call("roll", **arg)
    stale = call(
        "roll",
        generation=secrets.token_hex(16),
        revision=start["revision"],
        requestId=secrets.token_hex(16),
    )
    old = call(
        "config",
        revision=secrets.token_hex(16),
        config=start["config"],
        requestId=secrets.token_hex(16),
    )
    p = call("probability", rule=RULE, target=7)
    invalid = call(
        "probability",
        rule={"groups": [{"count": 21, "sides": 6}], "modifier": 0},
        target=7,
    )
    after = _history(20010)
    current = state()
    return {
        "oneNewRecord": after == before | {key},
        "sameRetry": result == repeated,
        "staleGeneration": "error" in stale,
        "staleConfig": "error" in old,
        "unchangedRevision": start["revision"] == current["revision"],
        "probability": _valid(p, {"op": "probability"}),
        "largeRejected": "error" in invalid,
        "latest": result == current["latest"],
        "storage": not call("storage")["unknown"],
    }


def readback() -> dict:
    """Reopen all pages through Dice IPC with a temporary panel hold."""
    with socket.socket(socket.AF_UNIX) as panel:
        panel.settimeout(5)
        panel.connect(PANEL)
        panel.sendall(b'{"op":"hold","kind":"panel"}\n')
        with panel.makefile("rb") as stream:
            if stream.readline(16) != b"OK\n":
                raise RuntimeError("hold")
        for _ in range(30):
            state_now = call("state")
            if state_now.get("webAccess", {}).get("activePort"):
                break
            time.sleep(1)
        first = call("history")["items"]
        keys = _history(20000)
        return {
            "records": len(keys),
            "latestMatches": bool(first) and first[0] == state_now["latest"],
            "ruleMatches": state_now["config"]["rule"] == RULE,
            "autoStart": state_now["autoStartEnabled"],
            "background": state_now["backgroundEnabled"],
            "preferredPort": state_now["webAccess"]["preferredPort"],
            "activePort": state_now["webAccess"]["activePort"],
            "knownStorage": not state_now["storage"]["unknown"],
        }
