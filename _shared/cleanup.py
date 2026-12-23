"""Shared, package-local uninstall guards and independent removal watches."""

from __future__ import annotations

import errno
import hashlib
import json
import os
import re
import stat
import subprocess
import sys
import time
from pathlib import Path

from . import home, ownership, relocate, storage

_ATTRIBUTE = "user.nanokvm.appId"
RETRY = (errno.EADDRINUSE, errno.EBUSY, errno.EAGAIN)


class Conflict(ValueError):
    """Reports only a fixed managed directory, never an unknown file name."""

    def __init__(self, folder: Path):
        super().__init__("清理未完成，请核对目录 " + str(folder))


_STOP_FIELDS = (
    "ActiveState",
    "SubState",
    "MainPID",
    "ControlPID",
    "Result",
    "LoadState",
    "ControlGroup",
    "ExecMainCode",
    "ExecMainStatus",
)
_FAILURES = frozenset(
    (
        "exit-code",
        "signal",
        "core-dump",
        "watchdog",
        "timeout",
        "oom-kill",
        "resources",
        "protocol",
        "start-limit-hit",
        "exec-condition",
    )
)


def _system(*args, timeout):
    return subprocess.check_output(
        args,
        text=True,
        timeout=timeout,
        stderr=subprocess.DEVNULL,
        env={"LC_ALL": "C", "PATH": os.defpath},
    )


def _state(unit, execute):
    args = [item for field in _STOP_FIELDS for item in ("-p", field)]
    raw = execute("/usr/bin/systemctl", "show", unit, "--all", *args, timeout=8)
    row = dict(s.split("=", 1) for s in raw.splitlines() if "=" in s)
    if set(row) != set(_STOP_FIELDS) or row["LoadState"] != "loaded":
        raise ValueError("cannot verify service")
    return row


def _empty_group(unit, group):
    if not group:
        return
    if (
        not group.startswith("/")
        or ".." in group.split("/")
        or Path(group).name != unit
    ):
        raise ValueError("invalid service group")
    folder = Path("/sys/fs/cgroup") / group.lstrip("/")
    try:
        if (folder / "cgroup.procs").read_text().strip():
            raise ValueError("service group still occupied")
        events = (folder / "cgroup.events").read_text()
        if "populated 0" not in events.splitlines():
            raise ValueError("service descendants still present")
    except FileNotFoundError:
        if os.path.lexists(folder):
            raise


def _groups(units):
    for path in Path("/proc").glob("[0-9]*/cgroup"):
        try:
            lines = path.read_text().splitlines()
        except (ProcessLookupError, FileNotFoundError):
            continue
        if any(set(row.split("/")) & units for row in lines):
            yield path.parent


def _sockets(units):
    owned = set()
    for process in _groups(units):
        try:
            for fd in (process / "fd").iterdir():
                try:
                    target = os.readlink(fd)
                except FileNotFoundError:
                    continue
                if target.startswith("socket:["):
                    owned.add(target[8:-1])
        except (FileNotFoundError, ProcessLookupError):
            if process.exists():
                raise
    return owned


def _verify_sockets(owned, names):
    for kind in ("tcp", "udp", "tcp6", "udp6", "unix"):
        path = Path("/proc/net") / kind
        if kind.endswith("6") and not path.exists():
            continue
        with path.open(errors="replace") as stream:
            if not next(stream, "").strip():
                raise ValueError("empty socket table")
            for line in stream:
                fields = line.split()
                if fields[6 if kind == "unix" else 9] in owned:
                    raise ValueError("service socket still open")
                if (
                    kind == "unix"
                    and len(fields) > 7
                    and any(
                        fields[7]
                        .removesuffix(" (deleted)")
                        .startswith(
                            "/run/" + unit.removesuffix(".service") + "/"
                        )
                        or fields[7]
                        == "@" + unit.removesuffix(".service") + "-web-port"
                        for unit in names
                    )
                ):
                    raise ValueError("runtime socket still open")


def stop_services(*names: str, execute=_system) -> tuple[str, ...]:
    """Stop registered services. Return redacted anomalies only after quiescence.

    Raises if any identity, process or terminal state cannot be confirmed.
    The caller must still verify mounts, products and any network recovery.
    """
    if not names or not all(
        re.fullmatch(r"[a-z][a-z0-9-]*(?:@(?:port|tun))?\.service", n)
        for n in names
    ):
        raise ValueError("invalid services")
    before = {unit: _state(unit, execute) for unit in names}
    owned = _sockets(set(names))
    warnings = []
    try:
        execute("/usr/bin/systemctl", "stop", *names, timeout=75)
    except (subprocess.CalledProcessError, subprocess.TimeoutExpired):
        warnings.extend(unit + "/stop-command" for unit in names)
    for unit in names:
        row = _state(unit, execute)
        if (
            (row["ActiveState"], row["SubState"])
            not in (("inactive", "dead"), ("failed", "failed"))
            or row["MainPID"] != "0"
            or row["ControlPID"] != "0"
            or row["Result"] not in _FAILURES | {"success"}
            or not row["ExecMainCode"].isdigit()
            or not row["ExecMainStatus"].isdigit()
        ):
            raise ValueError("unconfirmed service stop")
        for group in {before[unit]["ControlGroup"], row["ControlGroup"]}:
            _empty_group(unit, group)
        outcome = row["Result"]
        if outcome == "success" and before[unit]["Result"] in _FAILURES:
            outcome = before[unit]["Result"]
        if outcome != "success" or row["ActiveState"] == "failed":
            warnings.append(unit + "/" + outcome)
        elif (row["ExecMainCode"], row["ExecMainStatus"]) not in (
            ("0", "0"),
            ("1", "0"),
            ("2", "15"),
        ):
            warnings.append(unit + "/abnormal")
    if any(_groups(set(names))):
        raise ValueError("service still occupied")
    if warnings:
        _verify_sockets(owned, names)
        # systemd and the local caller can both see a sanitized warning,
        # including when a touchscreen worker redirects its standard error.
        message = "停服异常，须复核资源与数据 " + ", ".join(warnings)
        print(message, file=sys.stderr)
        try:
            import syslog

            syslog.syslog(syslog.LOG_WARNING, message)
        except (ImportError, OSError):
            pass
    return tuple(warnings)


def settle_failures(warnings: tuple[str, ...], execute=_system) -> None:
    """Forget only a verified, stopped app failure after integrity checks."""
    for unit in sorted({item.split("/", 1)[0] for item in warnings}):
        state = _state(unit, execute)
        if state["ActiveState"] == "failed":
            if state["MainPID"] != "0" or state["ControlPID"] != "0":
                raise ValueError("service resumed")
            _empty_group(unit, state["ControlGroup"])
            execute("/usr/bin/systemctl", "reset-failed", unit, timeout=8)
            state = _state(unit, execute)
        if (
            state["ActiveState"],
            state["SubState"],
            state["MainPID"],
            state["ControlPID"],
        ) != ("inactive", "dead", "0", "0"):
            raise ValueError("failure not cleared")


def _verify_recordings(folder):
    for take in folder.iterdir():
        if not take.is_dir() or take.is_symlink():
            raise Conflict(folder)
        home.check_data(take)
        index = take / "index.json"
        private_file(index, ownership.MAX_FILE)
        meta = json.loads(index.read_bytes())
        if meta["state"] not in ("saved", "interrupted", "partial"):
            raise Conflict(folder)
        expected = {index}
        for part in meta["files"]:
            leaf = part["name"]
            if Path(leaf).name != leaf or leaf.endswith(".partial"):
                raise Conflict(folder)
            path = take / leaf
            private_file(path, 10 << 30)
            if path in expected or path.stat().st_size != part["bytes"]:
                raise Conflict(folder)
            expected.add(path)
        for path in take.iterdir():
            private_file(path, 10 << 30)
            if path not in expected and not re.fullmatch(
                r"events-\d+\.json", path.name
            ):
                raise Conflict(folder)


def _verify_frames(folder):
    expected = set()
    for index in folder.glob("*.idx"):
        private_file(index, 10 << 30)
        expected.add(index)
        offset = 0
        previous = None
        with index.open("rb") as stream:
            while row := stream.readline(512):
                if not row.endswith(b"\n"):
                    raise Conflict(folder)
                _, _, pos, size, digest, codec, count = json.loads(row)
                if (
                    codec not in ("gz", "zst")
                    or not 0 < size < 512 << 10
                    or pos != offset
                    or count < 1
                ):
                    raise Conflict(folder)
                data = index.with_suffix(".jsonl." + codec)
                if not offset:
                    private_file(data, 10 << 30)
                    expected.add(data)
                elif data != previous:
                    raise Conflict(folder)
                previous = data
                with data.open("rb") as f:
                    f.seek(offset)
                    if hashlib.sha256(f.read(size)).hexdigest() != digest:
                        raise Conflict(folder)
                offset += size
        if previous is None or previous.stat().st_size != offset:
            raise Conflict(folder)
    check_tree(folder, expected)


def verify_products(name: str, folder: Path) -> None:
    """Check preserved products after abnormal termination, without rewriting."""
    home.check_data(folder)
    if name == "voice-record":
        _verify_recordings(folder)
    elif name == "monitor-go":
        _verify_frames(folder)
    elif any(folder.iterdir()):
        import sqlite3
        from contextlib import closing

        leaf = {
            "dice-go": "rolls.sqlite",
            "pet-go": "home.sqlite",
            "ai-dashboard": "history.sqlite",
        }[name]
        database = folder / leaf
        check_tree(folder, {database})
        private_file(database, 10 << 30)
        if database.stat().st_size == 0:
            raise Conflict(folder)
        uri = database.as_uri() + "?mode=ro&immutable=1"
        with closing(sqlite3.connect(uri, uri=True)) as db:
            db.execute("PRAGMA trusted_schema=OFF")
            if db.execute("PRAGMA quick_check(1)").fetchone() != ("ok",):
                raise Conflict(folder)


def verify_network() -> None:
    """Refuse an abnormal Clash teardown with unverified network resources."""
    if os.path.lexists("/sys/class/net/nkg-tun"):
        raise ValueError("tunnel still present")
    tables = {"17273", "17274", "17275"}
    for family, name in (("-4", "iptables"), ("-6", "ip6tables")):
        snapshot = _system("/usr/sbin/" + name + "-save", timeout=10)
        if re.search(r"\bclash-go-[a-f0-9]{16}\b", snapshot):
            raise ValueError("firewall recovery incomplete")
        for args in (("rule", "show"), ("route", "show", "table", "all")):
            rows = json.loads(
                _system("/usr/sbin/ip", "-j", family, *args, timeout=8)
            )
            if not isinstance(rows, list) or any(
                str(r.get("table")) in tables
                or str(r.get("priority")) in tables
                or r.get("dev") == "nkg-tun"
                for r in rows
            ):
                raise ValueError("routing recovery incomplete")


def running_check(name: str) -> bool:
    """Bound the special reload path to the check service's main process."""
    pid = _system(
        "/usr/bin/systemctl",
        "show",
        name + "-check.service",
        "-p",
        "MainPID",
        "--value",
        timeout=8,
    )
    return int(pid) == os.getpid()


def queue_reload(name: str) -> None:
    """Order a one-shot daemon reload after the watcher's own start job."""
    subprocess.run(
        [
            "/usr/bin/systemd-run",
            "--unit=" + name + "-reload.service",
            "--quiet",
            "--collect",
            "--no-block",
            "--property=After=" + name + "-check.service",
            "--property=Type=oneshot",
            "--property=TimeoutStartSec=60",
            "--property=UMask=0077",
            "--property=LimitCORE=0",
            "--",
            "/usr/bin/systemctl",
            "daemon-reload",
        ],
        stdin=subprocess.DEVNULL,
        capture_output=True,
        check=True,
        timeout=10,
    )


def units(app: Path, command: str) -> dict[str, str]:
    """Returns independent path and boot checks for the fixed app entry."""
    service = app.name + "-check.service"
    return {
        app.name + "-watch.path": f"""[Unit]
Description=Watch {app.name} installation
RequiresMountsFor={app.parent} /home

[Path]
PathChanged={app}
PathChanged={app}/main.py
PathChanged={app}/app.json
Unit={service}

[Install]
WantedBy=multi-user.target
""",
        service: f"""[Unit]
Description=Check {app.name} installation and finish removal
RequiresMountsFor={app.parent} /home
After=local-fs.target
StartLimitIntervalSec=0

[Service]
Type=oneshot
ExecStart={command} check
Restart=on-failure
RestartPreventExitStatus=1
RestartSec=15s
TimeoutStartSec=10min
UMask=0077
LimitCORE=0

[Install]
WantedBy=multi-user.target
""",
    }


def absent(app: Path, parent_inode: int) -> bool:
    """Confirms sustained absence under the original accessible apps folder."""
    for delay in (0, 2):
        if delay:
            time.sleep(delay)
        try:
            parent = ownership.trusted(app.parent, True)
        except FileNotFoundError as error:
            raise BlockingIOError(errno.EAGAIN, "apps unavailable") from error
        if parent.st_ino != parent_inode:
            raise ValueError("application parent changed")
        try:
            app.lstat()
        except FileNotFoundError:
            continue
        return False
    return True


def expect_absent(paths: set[Path]) -> None:
    """Rejects residual objects, including dangling links and empty mounts."""
    for path in paths:
        try:
            path.lstat()
        except FileNotFoundError:
            continue
        raise Conflict(path)


def check_tree(root: Path, allowed: set[Path]) -> None:
    """Refuses unexpected children before a transactional tree retirement."""
    if not {p for p in root.iterdir()} <= allowed:
        raise Conflict(root)


def check_files(root: Path, files: set[Path]) -> None:
    """Checks a two-level external tool directory against its fixed manifest."""
    shared = root / "shared"
    home.trusted(root)
    home.trusted(shared)
    check_tree(root, files | {shared})
    check_tree(shared, files)


def private_file(path: Path, limit: int) -> None:
    """Rejects non-private, replaced, linked or excessive service files."""
    info = path.lstat()
    if (
        path.resolve() != path
        or not stat.S_ISREG(info.st_mode)
        or stat.S_IMODE(info.st_mode) != 0o600
        or info.st_nlink != 1
        or info.st_size > limit
        or info.st_uid not in (os.geteuid(), path.parent.stat().st_uid)
    ):
        raise ValueError("invalid private file")


def mark(base: Path, app_id: str, *, private: bool = True) -> None:
    """Binds an owned root to its package or raises on an untrusted path."""
    home.trusted(base, private=private)
    try:
        os.setxattr(
            base,
            _ATTRIBUTE,
            app_id.encode(),
            os.XATTR_CREATE,
            follow_symlinks=False,
        )
    except OSError as error:
        if error.errno != errno.EEXIST:
            raise
    verify_mark(base, app_id, private=private)
    storage.sync(base)


def verify_mark(base: Path, app_id: str, *, private: bool = True) -> None:
    """Raises if package ownership, permissions or mount isolation changed."""
    home.trusted(base.parent, private=False)
    home.trusted(base, private=private)
    try:
        actual = os.getxattr(base, _ATTRIBUTE, follow_symlinks=False)
    except OSError as error:
        raise ValueError("cannot verify retained data") from error
    if actual != app_id.encode() or any(
        p.is_relative_to(base) for p in relocate.mounts()
    ):
        raise ValueError("foreign retained directory")


def retire_tools(tx, paths: list[Path], tools: Path) -> None:
    """Defers removal of independently usable tools until data cleanup ends."""
    shared = tools / "shared"
    check_files(tools, set(paths))
    entries = {"ops", "remove.py", "uninstall", "recover"}
    tx.defer([p for p in paths if p.name not in entries])
    tx.defer([shared, *(p for p in paths if p.name in entries), tools])
