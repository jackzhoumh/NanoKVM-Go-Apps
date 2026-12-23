"""Read a service's own startup clock over a verified SSH master.

This observer does not start services or log in to a website. A snapshot is
diagnostic evidence. End-to-end acceptance additionally requires a fresh
interaction with the panel and the authenticated HTTP API.
"""

from __future__ import annotations

import argparse
import json
import math
from pathlib import Path
import socket
import stat
import struct
import subprocess
import sys

APPS = (
    "clash-go",
    "voice-record",
    "monitor-go",
    "dice-go",
    "pet-go",
    "ai-dashboard",
)
MARKS = (
    "imports",
    "mounts",
    "storageReady",
    "providers",
    "inventory",
    "webImport",
    "gateway",
    "tls",
    "panel",
    "core",
    "web",
    "checks",
    "profilesSelected",
    "profilesComplete",
    "dependencies",
    "settings",
    "recovery",
)


def _service(app: str) -> dict:
    raw = subprocess.check_output(
        [
            "/usr/bin/systemctl",
            "show",
            app + ".service",
            "-p",
            "ActiveState",
            "-p",
            "MainPID",
            "-p",
            "NRestarts",
        ],
        timeout=5,
        text=True,
    )
    return dict(line.split("=", 1) for line in raw.splitlines())


def _read(path: Path, pid: int, command: dict) -> dict:
    meta = path.lstat()
    if (
        path.resolve(strict=True) != path
        or not stat.S_ISSOCK(meta.st_mode)
        or not meta.st_uid
        or pid <= 1
    ):
        raise PermissionError("unverified service")
    with socket.socket(socket.AF_UNIX) as client:
        client.settimeout(3)
        client.connect(str(path))
        peer, uid, _ = struct.unpack(
            "3i", client.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, 12)
        )
        if peer != pid or uid != meta.st_uid:
            raise PermissionError("service owner changed")
        client.sendall(json.dumps(command).encode() + b"\n")
        with client.makefile("rb") as stream:
            line = stream.readline(1 << 20)
        if not line.endswith(b"\n"):
            raise ValueError("incomplete response")
        response = json.loads(line)
        if not isinstance(response, dict) or response.get("error"):
            raise ValueError("status unavailable")
        return response


def summary(state: dict, diagnostics: dict) -> dict:
    """Return only fixed status categories, item counts and relative times."""
    info = state.get("startup", {})
    items = info.get("items", {})
    phase = info.get("phase")
    if phase not in (
        "waiting",
        "checking",
        "timeout",
        "done",
        "failed",
        "cancelled",
    ):
        phase = "unknown"
    marks = diagnostics.get("startupMs", {})
    times = {
        k: marks[k]
        for k in MARKS
        if type(marks.get(k)) in (int, float)
        and math.isfinite(marks[k])
        and marks[k] >= 0
    }
    return {
        "stage": phase,
        "itemCount": len(items),
        "cached": sum(v == "cached" for v in items.values()),
        "verified": sum(v == "verified" for v in items.values()),
        "missing": sum(v == "missing" for v in items.values()),
        "failed": sum(v == "failed" for v in items.values()),
        "forced": info.get("forced") is True,
        "waiting": state.get("waitingForFirstUse") is True,
        "panelOpen": state.get("panelOpen") is True,
        "webPublished": bool(state.get("webAccess", {}).get("activePort")),
        "serviceMs": times,
    }


def observe(app: str) -> dict:
    """Read a single active instance. Never serialize the process identity."""
    if app not in APPS:
        raise ValueError("invalid application")
    clash = app == "clash-go"
    path = Path("/run") / app / ("control.sock" if clash else "panel.sock")
    before = _service(app)
    if before["ActiveState"] != "active":
        return {"active": False}
    pid = int(before["MainPID"])
    key = "action" if clash else "op"
    op = "status" if clash or app == "voice-record" else "state"
    state = _read(path, pid, {key: op})
    diagnostics = _read(path, pid, {key: "startup"})
    if before != _service(app):
        raise RuntimeError("process changed")
    return dict(
        active=True,
        restarts=int(before["NRestarts"]),
        **summary(state, diagnostics),
    )


def main() -> None:
    """Query an existing authorized installation. No persistent changes."""
    from _tools import acceptance

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("app", choices=APPS)
    parser.add_argument("--target", required=True)
    parser.add_argument("--socket", required=True, type=Path)
    args = parser.parse_args()
    result = acceptance._read(
        args, sys.modules[__name__], f"m.observe({args.app!r})"
    )
    print(json.dumps(result, allow_nan=False))


if __name__ == "__main__":
    main()
