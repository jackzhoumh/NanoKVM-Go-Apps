"""Event-loop ownership of application usage and bounded reconnect windows."""

from __future__ import annotations

import json
import os
import secrets
import select
import socket
import stat
import struct
import subprocess
import threading
import time
from collections.abc import Callable, Iterable
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    import asyncio


from . import early, startup

_REQUEST = threading.local()
RECONNECT = 30
LOGIN_SECONDS = 60
QUIT_FRAME = b"QUIT\n"
WS_QUIT_CODE = 4000
QUIT_PHASES = ("accepted", "draining", "completed", "failed")


class PanelGuard:
    """Pin one launcher generation without depending on backend availability."""

    def __init__(self, root: Path, *, system: Path = Path("/")):
        self.valid = True
        self.attached = False
        self.peer_pid = None
        self.progress = ""
        self._painted = ""
        self.service = None
        self._heartbeat = time.monotonic()
        self._halt = threading.Event()
        self._next = 0.0
        self._pins = []
        self._receipt = None
        self._helper = None
        self._journal = None
        if root.parent == system / "kvmcomm/apps":
            name = root.name
            if system == Path("/"):
                self.service = name
            clash = name == "clash-go"
            self._receipt = (
                system
                / "home"
                / name
                / "admin"
                / ("install.json" if clash else "owner.json")
            )
            self._helper = (
                system / "usr/local/libexec" / name / "ops"
                if clash
                else system / "etc" / name / "remove.py"
            )
            self._journal = (
                system
                / ("var/lib" if clash else "etc")
                / (name + "-deployment.json")
            )
        try:
            for path in (root, root / "main.py", root / "app.json"):
                # Holding the inode avoids recycling on a fast reinstall.
                fd = os.open(path, os.O_PATH | os.O_NOFOLLOW | os.O_CLOEXEC)
                self._pins.append((path, fd))
                mode = os.fstat(fd).st_mode
                if not (
                    stat.S_ISDIR(mode) if path == root else stat.S_ISREG(mode)
                ):
                    self.close()
                    return
        except OSError:
            self.close()
            return
        self.current(force=True)
        if self.valid and self._receipt and system == Path("/"):
            threading.Thread(target=self._watch, daemon=True).start()

    def beat(self) -> bool:
        """Update the heartbeat and report a change in launch progress."""
        self._heartbeat = time.monotonic()
        previous, self._painted = self._painted, self.progress
        return previous != self._painted

    def bind(self, conn: socket.socket) -> None:
        """An old panel may reconnect only to its previous service process."""
        if self.service:
            raw = conn.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, 12)
            pid = struct.unpack("3i", raw)[0]
            if self.peer_pid is not None and pid != self.peer_pid:
                self.valid = False
                conn.close()
                raise ConnectionAbortedError("service replaced")
            self.peer_pid = pid
        self.attached = True
        self.progress = ""

    def _watch(self):
        alert = None
        try:
            while not self._halt.wait(0.2):
                if time.monotonic() - self._heartbeat > 0.5:
                    if alert is None:
                        alert = startup._lease(startup.STALL)
                elif alert is not None:
                    alert.close()
                    alert = None
        finally:
            if alert is not None:
                alert.close()

    def current(self, *, force: bool = False) -> bool:
        """Check at most once a second, or immediately before a queued action."""
        if not self.valid:
            return False
        now = time.monotonic()
        if not force and now < self._next:
            return True
        self._next = now + 1
        try:
            for path, fd in self._pins:
                if not os.path.samestat(path.lstat(), os.fstat(fd)):
                    self.valid = False
                    break
            # Receipts change on port updates. Never pin their inode or
            # mistake a pending transaction for a completed admin uninstall.
            if self._receipt is not None and not os.path.lexists(self._journal):
                for marker in (self._receipt, self._helper):
                    if not stat.S_ISREG(marker.lstat().st_mode):
                        self.valid = False
        except OSError:
            self.valid = False
        return self.valid

    def close(self) -> None:
        """Release identity handles, including when a protected file vanished."""
        self._halt.set()
        self.valid = False
        while self._pins:
            _, fd = self._pins.pop()
            os.close(fd)


def service_identity(name: str) -> tuple[int, int]:
    """Verify the assigned service PID and UID without NSS, or reject."""
    runtime = Path("/run") / name
    meta = runtime.lstat()
    if (
        not meta.st_uid
        or runtime.resolve() != runtime
        or not stat.S_ISDIR(meta.st_mode)
        or stat.S_IMODE(meta.st_mode) != 0o700
    ):
        raise PermissionError("invalid runtime directory")
    pid = int(
        subprocess.check_output(
            [
                "/usr/bin/systemctl",
                "show",
                name + ".service",
                "-p",
                "MainPID",
                "--value",
            ],
            env={"LC_ALL": "C", "PATH": os.defpath},
            timeout=4,
        )
    )
    if pid <= 1 or (Path("/proc") / str(pid)).stat().st_uid != meta.st_uid:
        raise PermissionError("invalid service identity")
    return pid, meta.st_uid


def service_phase(name: str) -> str:
    """Read systemd state without starting a unit or touching a socket."""
    return subprocess.check_output(
        [
            "/usr/bin/systemctl",
            "show",
            name + ".service",
            "-p",
            "ActiveState",
            "--value",
        ],
        text=True,
        env={"LC_ALL": "C", "PATH": os.defpath},
        stderr=subprocess.DEVNULL,
        timeout=4,
    ).strip()


def connect_panel(
    connect: Callable,
    start: Callable,
    cancelled: Callable[[], bool],
    *,
    guard: PanelGuard | None = None,
) -> socket.socket:
    """Join a live service or start once after the previous one drains.

    Only a fresh launcher may request activation. An early --no-block start
    can be absorbed by a still running old instance. Recheck its actual
    termination before spending the foreground start attempt.
    """
    launch = time.monotonic() if hasattr(_REQUEST, "cold") else startup.origin()
    _REQUEST.cold = None
    launched = early.consume()
    if launched:
        _REQUEST.cold = launch
    service = guard.service if guard else None
    can_start = not (guard and guard.attached)
    for attempt in range(401):
        if cancelled():
            raise ConnectionAbortedError()
        try:
            conn = connect()
        except OSError:
            if attempt == 400 or cancelled():
                raise
            if attempt % 5 == 0:
                if service:
                    phase = service_phase(service)
                    if phase == "failed" or (
                        guard.attached and phase in ("inactive", "deactivating")
                    ):
                        guard.progress = "后台未连接"
                        raise ConnectionError("service failed")
                    guard.progress = (
                        "等待上次退出"
                        if phase == "deactivating"
                        else "正在启动服务"
                    )
                    ready = phase == "inactive" and (
                        not launched or attempt >= 10
                    )
                else:
                    ready = not launched
                if can_start and ready:
                    if cancelled() or (guard and not guard.current(force=True)):
                        raise ConnectionAbortedError()
                    _REQUEST.cold = launch
                    start()
                    can_start = False
            time.sleep(0.15)
        else:
            if guard:
                guard.bind(conn)
            return conn
    raise TimeoutError()


class Lifetime:
    """Tracks live connections by identity, independently of UI polling."""

    def __init__(self, clock: Callable[[], float] = time.monotonic):
        import asyncio

        self.clock = clock
        self.changed = asyncio.Event()
        self.closing = False
        self.instance_id = secrets.token_hex(8)
        self.quit_requested = False
        self.quit_phase: str | None = None
        self.quit_detail = ""
        self.first_use = os.environ.get("NANOKVM_BOOT") == "1"
        self.panels = set()
        self.jobs = set()
        self.pages = set()
        self.logins = set()
        self.login_until = 0.0
        self.handoff_until = 0.0
        # Also bounds an orphaned start or recovery after a service crash.
        self.start_until = clock() + RECONNECT
        self.reconnect_until = 0.0

    def attach(self, client: object, kind: str) -> None:
        """Registers an acknowledged panel, setup job or authenticated page."""
        if kind == "setup":
            self.jobs.add(client)
            self.handoff_until = 0.0
        else:
            self.first_use = False
            self.start_until = self.reconnect_until = 0.0
            (self.panels if kind == "panel" else self.pages).add(client)
        self.changed.set()

    def launching_job(self, active: bool = True) -> None:
        """Bridges the short gap between systemd-run and setup registration."""
        self.handoff_until = self.clock() + 15 if active else 0
        self.changed.set()

    def login(self, client: object, enabled: bool) -> float:
        """Returns seconds allowed for an anonymous, data-free login wait."""
        now = self.clock()
        if self.closing or len(self.logins) >= 6:
            return 0
        # Only an existing owner can grant a new window. Repeated anonymous
        # requests after panel exit cannot move either deadline forward.
        if self.login_until <= now and (self.panels or self.pages or enabled):
            self.login_until = now + LOGIN_SECONDS
        if self.login_until <= now:
            return 0
        self.logins.add(client)
        self.changed.set()
        return self.login_until - now

    def detach(self, client: object) -> None:
        """Releases one owner. Only a departing last page starts a grace."""
        now = self.clock()
        if client in self.pages:
            self.pages.remove(client)
            if not self.pages and not self.panels:
                self.reconnect_until = now + RECONNECT
        elif client in self.logins:
            self.logins.remove(client)
            if not self.logins and not self.pages and not self.panels:
                self.reconnect_until = max(
                    self.reconnect_until, min(self.login_until, now + RECONNECT)
                )
        else:
            self.panels.discard(client)
            self.jobs.discard(client)
        if not self.logins:
            self.login_until = 0.0
        self.changed.set()

    def remaining(self, enabled: bool) -> float | None:
        """Returns None while occupied, zero at idle, or the remaining delay."""
        if self.first_use or enabled or self.panels or self.pages or self.jobs:
            return None
        deadline = max(
            self.start_until,
            self.handoff_until,
            self.reconnect_until,
            self.login_until if self.logins else 0,
        )
        return max(0.0, deadline - self.clock())

    def begin_quit(
        self, instance_id: str | None = None, *, allow_jobs: bool = False
    ) -> tuple[bool, str]:
        """Accepts an explicit complete-quit request after verifying instance."""
        if instance_id != self.instance_id:
            return False, "instance_mismatch"
        if not allow_jobs and (
            self.jobs or self.handoff_until > self.clock()
        ):
            return False, "setup_active"
        if not self.quit_requested:
            self.quit_requested = True
            self.quit_phase = "accepted"
            self.quit_detail = ""
        self.closing = True
        self.changed.set()
        return True, self.quit_phase or "accepted"

    def mark_quit(self, phase: str, detail: str = "") -> None:
        """Records explicit complete-quit phase transitions."""
        if phase not in QUIT_PHASES:
            raise ValueError("invalid quit phase")
        self.quit_requested = True
        self.quit_phase = phase
        self.quit_detail = detail
        if phase in ("accepted", "draining", "completed"):
            self.closing = True
        self.changed.set()

    async def close_listener(self, listener: asyncio.AbstractServer) -> None:
        """Stop accepting local requests and release acknowledged holds.

        An idle panel waits for the service to close its socket. Waiting for
        all connections first would make the service wait for that same panel.
        Short RPCs and remote clients have independent completion paths.
        When shutting down via explicit complete quit, send QUIT_FRAME first so
        connected panels exit the SDK instead of re-launching the service.
        """
        import asyncio

        self.closing = True
        listener.close()
        if self.quit_requested:
            for panel in list(self.panels):
                try:
                    panel.write(QUIT_FRAME)
                    await asyncio.wait_for(panel.drain(), 0.3)
                except (OSError, asyncio.TimeoutError):
                    pass
        for owner in self.panels | self.jobs:
            owner.close()
        await listener.wait_closed()

    def state(self, enabled: bool) -> dict:
        """Exposes aggregate presence to authorized clients only."""
        return {
            "waitingForFirstUse": self.first_use,
            "panelOpen": bool(self.panels),
            "webClients": len(self.pages),
            "stopAfterSeconds": self.remaining(enabled),
            "serviceInstance": self.instance_id,
            "quitPhase": self.quit_phase,
            "quitDetail": self.quit_detail,
            "setupActive": bool(
                self.jobs or self.handoff_until > self.clock()
            ),
        }


def hold(path: str, kind: str = "panel") -> socket.socket:
    """Registers a local owner until its socket closes. Raises on rejection."""
    conn = socket.socket(socket.AF_UNIX)
    try:
        conn.settimeout(3)
        conn.connect(path)
        msg = {"op": "hold", "kind": kind}
        stamp = getattr(_REQUEST, "cold", None)
        if kind == "panel" and stamp:
            msg["coldStart"] = stamp
        conn.sendall(json.dumps(msg).encode() + b"\n")
        # Don't buffer a QUIT frame that follows the acknowledgement.
        with conn.makefile("rb", buffering=0) as stream:
            if stream.readline(64) != b"OK\n":
                raise ConnectionError("service unavailable")
        return conn
    except BaseException:
        conn.close()
        raise


def hold_poll(conn: socket.socket | None) -> str:
    """Checks an active panel hold socket without blocking.

    Returns:
        "open" if still live, "quit" if the service sent QUIT_FRAME for an
        active complete quit, or "closed" on ordinary EOF/socket error.
    """
    if conn is None:
        return "closed"
    try:
        ready, _, _ = select.select([conn], [], [], 0)
        if not ready:
            return "open"
        data = conn.recv(64)
    except (TypeError, ValueError):
        return "open"
    except OSError:
        return "closed"
    if not data:
        return "closed"
    if QUIT_FRAME.startswith(data) or QUIT_FRAME.strip() in data:
        return "quit"
    return "open"


def notify_websockets(
    clients: Iterable[object],
    *,
    phase: str = "draining",
    message: str = "应用已完全退出，请在设备触屏重新打开。",
    detail: str = "",
) -> None:
    """Best-effort quit broadcast and close(4000) to stop browser reconnect."""
    payload = json.dumps(
        {
            "type": "quit",
            "quitPhase": phase,
            "quitDetail": detail,
            "message": message,
        },
        ensure_ascii=False,
    )
    for client in list(clients):
        try:
            write = getattr(client, "write_message", None)
            if callable(write):
                write(payload)
        except Exception:
            pass
        try:
            client.close(WS_QUIT_CODE, "app_quit")
        except TypeError:
            try:
                client.close()
            except Exception:
                pass
        except Exception:
            pass


async def register(life: Lifetime, reader, writer, kind: str) -> None:
    """Keeps a verified local client registered through orderly exit or EOF."""
    if life.closing or kind not in ("panel", "setup"):
        return
    import asyncio

    life.attach(writer, kind)
    try:
        writer.write(b"OK\n")
        await asyncio.wait_for(writer.drain(), 3)
        await reader.read(1)
    finally:
        life.detach(writer)


def login_handler():
    """Creates the bounded login endpoint only when Tornado is available."""
    import asyncio

    from tornado import websocket

    class LoginWait(websocket.WebSocketHandler):
        def initialize(self, life, hosts, enabled, allow=lambda req: True):
            self.allow = allow
            self.life = life
            self.hosts = hosts
            self.enabled = enabled
            self.timer = None

        def open(self):
            if (
                not self.allow(self.request)
                or self.request.host not in self.hosts()
                or self.request.headers.get("Origin")
                != "https://" + self.request.host
            ):
                self.close(1008)
                return
            delay = self.life.login(self, self.enabled())
            if delay <= 0:
                self.close()
                return
            self.timer = asyncio.get_running_loop().call_later(
                delay, self.close
            )

        def on_message(self, message):
            self.close(1008)

        def on_close(self):
            if self.timer:
                self.timer.cancel()
                self.life.detach(self)

    return LoginWait
