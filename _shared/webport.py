"""Device-local HTTPS preferences and fixed administrative operations."""

from __future__ import annotations

import errno
import json
import os
import socket
import struct
import subprocess
import time
from contextlib import ExitStack
from pathlib import Path

from . import (
    cleanup,
    deployment,
    home,
    ownership,
    port_policy,
    shortcut,
    storage,
)

FILE = "web-port.json"
# Direct HTTPS support is independent of the OEM shortcut allowlist.
DEFAULTS = {
    "clash-go": 19372,
    "ai-dashboard": 19373,
    "monitor-go": 19374,
    "voice-record": 19375,
    "pet-go": 19376,
    "dice-go": 19377,
}
ROUTES = {
    name: (slug, DEFAULTS[name])
    for name, slug in (
        ("clash-go", "clash"),
        ("ai-dashboard", "ai"),
        ("monitor-go", "monitor"),
        ("voice-record", "record"),
        ("pet-go", "pet"),
        ("dice-go", "dice"),
    )
}
# Fetch, section 2.9 (only entries >= 1024).
BLOCKED = {
    1719,
    1720,
    1723,
    2049,
    3659,
    4045,
    4190,
    5060,
    5061,
    6000,
    6566,
    6665,
    6666,
    6667,
    6668,
    6669,
    6679,
    6697,
    10080,
}
LOCK = "nanokvm.web-ports"


def valid(port: object) -> bool:
    """Checks the persisted format independently of new exclusion policies."""
    return type(port) is int and 1024 <= port <= 65535 and port not in BLOCKED


def identity(name: str) -> str:
    """Maps an allowlisted directory to its immutable package identifier."""
    if name not in DEFAULTS:
        raise ValueError("unknown app")
    return "io.github.jackzhoumh." + name.replace("-", "_")


def preference(layout: home.Layout) -> dict:
    """Returns trusted settings or legacy defaults. Never resets bad data."""
    path = layout.admin / FILE
    if not os.path.lexists(path):
        return {"preferredPort": DEFAULTS[layout.name], "revision": 0}
    home.trusted(layout.admin)
    cleanup.private_file(path, 512)
    data = ownership.record(path, identity(layout.name))
    del data["appId"]
    if (
        set(data) - {"previousPort"} != {"preferredPort", "revision"}
        or ("previousPort" in data and not valid(data["previousPort"]))
        or not valid(data["preferredPort"])
        or type(data["revision"]) is not int
        or not 0 < data["revision"] < 2**53
    ):
        raise ValueError("invalid port settings")
    return data


def retained(layout: home.Layout, purge: bool = False) -> bool:
    """Checks an optional retained file even when deletion was requested."""
    return bool(preference(layout)["revision"]) and not purge


def reservations(layout: home.Layout) -> dict[int, str]:
    """Reads only installed peers' identity and public port preferences."""
    reserved = {}
    for name in DEFAULTS:
        if name == layout.name:
            continue
        other = home.Layout(name, layout.root)
        receipt = "install.json" if name == "clash-go" else "owner.json"
        path = other.admin / receipt
        if not os.path.lexists(path):
            continue
        try:
            home.trusted(other.base)
            home.trusted(other.admin)
            proof = ownership.record(path, identity(name))
            if proof.get("storage") != other.record():
                raise ValueError("invalid installation")
            port = preference(other)["preferredPort"]
        except (OSError, ValueError, TypeError):
            # A damaged neighbour cannot take down another management UI.
            # Protect its known default, never adopt its unverified settings.
            port = DEFAULTS[name]
        reserved[port] = name
    return reserved


def listening(pid: int) -> set[int]:
    """Returns listeners for the existing Clash proxy conflict check."""
    return port_policy.sockets(pid)[1]


class Selection:
    """Single-use check of one port or a consecutive range of candidates."""

    def __init__(
        self,
        reserved: dict[int, str],
        business: set[int],
        root: Path = Path("/"),
        pid: int = 0,
        exempt: int | None = None,
    ):
        self.exclusions = port_policy.Exclusions(root)
        self.used, self.owned = port_policy.sockets(pid, exempt)
        self.reserved = reserved
        self.business = business

    def reason(self, port: int) -> str:
        """Returns the first conflict. No process or address is disclosed."""
        if port < 1024:
            return "system"
        if port in BLOCKED:
            return "invalid"
        if port in self.reserved:
            return "reserved"
        if port in self.business:
            return "business"
        if self.used[port]:
            return "inUse"
        return self.exclusions.reason(port)

    def next_free(self, start: int) -> int | None:
        """Finds the next candidate without wrapping to a low port."""
        return next(
            (p for p in range(max(1024, start), 65536) if not self.reason(p)),
            None,
        )


def _write_preference(layout, tx, current, port, *, migrated=False):
    data = {
        "appId": tx.app_id,
        "preferredPort": port,
        "revision": current["revision"] + 1,
    }
    if migrated:
        data["previousPort"] = current["preferredPort"]
    if data["revision"] >= 2**53:
        raise ValueError("invalid revision")
    tx.file(
        layout.admin / FILE,
        storage.encode(data),
        replace=bool(current["revision"]),
    )
    saved = preference(layout)
    if saved | {"appId": tx.app_id} != data:
        raise ValueError("settings changed")
    return saved


def install_entry(
    layout: home.Layout,
    tx: deployment.Journal,
    saved: dict | None,
) -> dict | None:
    """Migrates old policy conflicts inside the existing deployment journal.

    Runtime occupancy is deliberately excluded. An occupied default will be
    resolved on the next launch without overwriting the new preference.
    """
    with deployment.exclusive(LOCK, wait=2):
        current = preference(layout)
        port = current["preferredPort"]
        default = DEFAULTS[layout.name]
        if (
            current["revision"]
            and port != default
            and port_policy.Exclusions(layout.root).reason(port)
        ):
            _write_preference(layout, tx, current, default, migrated=True)
            port = default
        if layout.name not in ROUTES:
            if saved is not None:
                raise ValueError("unexpected shortcut receipt")
            return None
        return shortcut.Shortcut(layout, port).install(tx, saved)


def request(
    layout: home.Layout,
    receipt: Path,
    tx: deployment.Journal,
    message: dict,
    pid: int,
) -> dict:
    """Handles a verified peer under the application deployment lock."""
    if tx.app_id != identity(layout.name) or os.path.lexists(tx.path):
        raise ValueError("deployment busy")
    home.trusted(layout.base)
    home.trusted(layout.admin)
    record = ownership.record(receipt, tx.app_id)
    if record.get("storage") != layout.record():
        raise ValueError("invalid installation")
    with deployment.exclusive(LOCK, wait=2):
        current = preference(layout)
        reserved = reservations(layout)
        if message == {"op": "load"}:
            return current | {"reserved": sorted(reserved)}
        port = message.get("port")
        if type(port) is not int or not 1 <= port <= 65535:
            return {"problem": "invalid"}
        publish = message == {"op": "publish", "port": port}
        business = message.get("business", [])
        exempt = port if publish else message.get("activePort")
        if not publish:
            if (
                message.get("op") != "save"
                or set(message) - {"activePort", "business"}
                != {"op", "port", "revision"}
                or (exempt is not None and not valid(exempt))
                or not isinstance(business, list)
                or len(business) > 64
                or any(
                    type(p) is not int or not 1 <= p <= 65535 for p in business
                )
            ):
                raise ValueError("invalid operation")
            if (
                type(message["revision"]) is not int
                or message["revision"] != current["revision"]
            ):
                return {"problem": "stale", **current}
        selection = Selection(reserved, set(business), layout.root, pid, exempt)
        if publish and port not in selection.owned:
            raise ValueError("listener unavailable")
        problem = selection.reason(port)
        if problem:
            return {
                "problem": problem,
                "owner": reserved.get(port),
                "suggestedPort": selection.next_free(port + 1),
            }
        if publish:
            if layout.name not in ROUTES:
                return {"shortcut": False}
            entry = shortcut.Shortcut(layout, port)
            try:
                entry.refresh(tx, receipt, record, boot=True)
                return {"shortcut": entry.available(receipt, tx.app_id)}
            except (OSError, ValueError):
                # A registered but damaged shortcut must not block direct TLS.
                return {"shortcut": False}
        if current["preferredPort"] == port:
            return current
        tx.begin("web-port")
        try:
            saved = _write_preference(layout, tx, current, port)
        except Exception:
            tx.recover()
            raise
        tx.commit()
        return saved


def units(name: str) -> dict[str, str]:
    """Returns per-app socket activation definitions for non-Clash services."""
    identity(name)
    return {
        f"{name}-web-port.socket": f"""[Unit]
Description=Local web port operations for {name}
PartOf={name}.service
StopWhenUnneeded=yes

[Socket]
ListenStream=@{name}-web-port
Accept=yes
MaxConnections=2
""",
        f"{name}-web-port@.service": f"""[Unit]
Description=Check a single web port request for {name}

[Service]
ExecStart=/usr/bin/python3 -I -B /etc/{name}/remove.py web-port
Nice=10
CPUQuota=50%
StandardInput=socket
StandardOutput=socket
StandardError=null
RestrictAddressFamilies=AF_UNIX
NoNewPrivileges=yes
PrivateDevices=yes
RuntimeMaxSec=15
UMask=0077
LimitCORE=0
Slice=system.slice
""",
    }


def _peer(sock: socket.socket) -> tuple[int, int]:
    pid, uid, _ = struct.unpack(
        "3i", sock.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, 12)
    )
    return pid, uid


def wait_for_requests(name: str) -> None:
    """Wait for the app's accepted port jobs after stopping its socket.

    Failed jobs, an ambiguous listing or a drain timeout block removal of the
    registered units and helpers. Never reset a failure or terminate a peer.
    """
    identity(name)
    prefix = name + "-web-port@"
    deadline = time.monotonic() + 17
    while True:
        rows = subprocess.check_output(
            [
                "/usr/bin/systemctl",
                "list-units",
                "--plain",
                "--all",
                "--full",
                "--no-pager",
                "--no-legend",
                prefix + "*.service",
            ],
            text=True,
            timeout=5,
            env={"LC_ALL": "C", "PATH": os.defpath},
        )
        busy = False
        for line in rows.splitlines():
            fields = line.split()
            if not fields:
                continue
            if (
                len(fields) < 4
                or not fields[0].startswith(prefix)
                or not fields[0].endswith(".service")
                or fields[1] != "loaded"
                or fields[2] == "failed"
            ):
                raise ValueError("unresolved web port job")
            busy |= fields[2:4] != ["inactive", "dead"]
        if not busy:
            return
        if time.monotonic() >= deadline:
            raise TimeoutError("web port job did not stop")
        time.sleep(0.25)


def _serve_request(deploy, pid, msg):
    with ExitStack() as stack:
        try:
            stack.enter_context(
                deployment.exclusive(identity(deploy.layout.name), wait=2)
            )
        except OSError as error:
            # An uninstall holds this lock while stopping the client. Only
            # contention acquiring this specific lock is a normal refusal.
            if error.errno != errno.EADDRINUSE:
                raise
            return {"problem": "unavailable"}
        deploy.verify(mounted=True)
        return request(
            deploy.layout, deploy.receipt, deploy._journal(), msg, pid
        )


def serve(deploy: object) -> None:
    """Authenticate one peer and refuse a closing service without a write."""
    name = deploy.layout.name
    with socket.fromfd(0, socket.AF_UNIX, socket.SOCK_STREAM) as sock:
        pid, uid = _peer(sock)
        if not uid or uid != (Path("/run") / name).stat().st_uid:
            raise PermissionError()
        raw = subprocess.check_output(
            [
                "/usr/bin/systemctl",
                "show",
                name + ".service",
                "-p",
                "MainPID",
                "-p",
                "ActiveState",
                "--all",
            ],
            text=True,
            timeout=3,
        )
        state = dict(line.split("=", 1) for line in raw.splitlines())
        if pid <= 1 or str(pid) != state.get("MainPID"):
            raise PermissionError()
        sock.settimeout(3)
        with sock.makefile("rb") as stream:
            line = stream.readline(256)
        if not line.endswith(b"\n"):
            raise ValueError("invalid frame")
        msg = json.loads(line)
        if not isinstance(msg, dict) or msg.get("op") not in (
            "load",
            "publish",
            "save",
        ):
            raise ValueError("invalid operation")
        if state.get("ActiveState") == "deactivating":
            result = {"problem": "unavailable"}
        elif state.get("ActiveState") in ("activating", "active", "reloading"):
            result = _serve_request(deploy, pid, msg)
        else:
            raise PermissionError()
        try:
            sock.sendall(storage.encode(result) + b"\n")
        except (BrokenPipeError, ConnectionResetError):
            # A cancelled RPC has no recipient. Keep all verification and
            # transaction exceptions outside this handler.
            return


def call(name: str, message: dict) -> dict:
    """Calls the fixed systemd socket. Rejects a substituted abstract peer."""
    identity(name)
    with socket.socket(socket.AF_UNIX) as sock:
        sock.settimeout(12)
        sock.connect("\0" + name + "-web-port")
        if _peer(sock)[1] != 0:
            raise PermissionError()
        sock.sendall(storage.encode(message) + b"\n")
        with sock.makefile("rb") as stream:
            return json.loads(stream.readline(1024))
