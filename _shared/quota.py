"""Allocation accounting, bounded diagnostics and write admission per app."""

from __future__ import annotations

import errno
import fcntl
import json
import os
import stat
import threading
import time
from collections import Counter
from collections.abc import Callable, Iterator
from contextlib import contextmanager, suppress
from pathlib import Path
from typing import NamedTuple

from . import relocate

MIB = 1 << 20
PROGRAM = 256 * MIB
WARNING = 128 * MIB
PRODUCT = 10 << 30
INTERVAL = 10
# Leave room for the privileged rollback ledger even at the normal write limit.
RECOVERY = MIB
LOG_SIZE = 2 * MIB
LOG_COUNT = 8
LOG_NAMES = tuple(f"events.{i}.jsonl" for i in range(LOG_COUNT))
EVENTS = frozenset(
    (
        "start",
        "stop",
        "settings",
        "record",
        "saved",
        "deleted",
        "revision",
        "warning",
        "limit",
        "recovered",
        "error",
        "backup",
        "upgrade",
        "offline",
        "unknown",
    )
)


def asset(web: Path, name: str) -> Path:
    """Locates a fixed UI asset in a standalone ZIP or the shared source."""
    if name not in (
        "web-port.js",
        "web-port.css",
        "storage.js",
        "storage.css",
        "schedule.js",
        "schedule.css",
        "settings-ui.js",
        "settings-ui.css",
    ):
        raise ValueError("unknown asset")
    path = web / name
    if not os.path.lexists(path):
        path = Path(__file__).resolve().parent / name
    if path.resolve() != path or not path.is_file():
        raise OSError("unsafe asset")
    return path


def _require(ok: bool) -> None:
    if not ok:
        raise OSError(errno.EIO, "unsafe storage")


def _check(limit: int, used: int, growth: int) -> None:
    if used + growth > limit:
        raise OSError(errno.EDQUOT, "storage quota")


def allocation(folder: Path, size: int) -> int:
    """Rounds an upcoming write to filesystem blocks, plus a directory block."""
    return _rounded(os.statvfs(folder).f_frsize, size)


def _rounded(block: int, size: int) -> int:
    _require(size >= 0 and block > 0)
    return ((size + block - 1) // block + 1) * block


def _key(info: os.stat_result) -> tuple[int, int]:
    return info.st_dev, info.st_ino


def _measure(
    root: Path,
    exclude: tuple[Path, ...] = (),
    *,
    table: set[Path] | None = None,
) -> dict:
    """Returns inode charges without crossing links or nested mounts."""
    if table is None:
        table = relocate.mounts()
    charges = {}
    todo = [root]
    while todo:
        path = todo.pop()
        info = path.lstat()
        if path != root:
            _require(path not in table)
        key = _key(info)
        if key in charges:
            continue
        charges[key] = info.st_blocks * 512
        if stat.S_ISDIR(info.st_mode):
            with os.scandir(path) as children:
                for child in children:
                    name = Path(child.path)
                    if name not in exclude:
                        todo.append(name)
        else:
            _require(stat.S_ISREG(info.st_mode) or stat.S_ISSOCK(info.st_mode))
    return charges


def overhead(base: Path, *, table: set[Path] | None = None) -> int:
    """Counts the private parent and root-only metadata. Returns bytes only."""
    exclude = (base / "data",)
    if base.name in ("voice-record", "usage"):
        exclude += (base / "recordings",)
    if base.name in (
        "dice-go",
        "dice-usage",
        "monitor-go",
        "monitor-usage",
        "pet-go",
        "pet-usage",
        "ai-dashboard",
        "ai-dashboard-usage",
    ):
        exclude += (base / "history",)
    return sum(_measure(base, exclude, table=table).values())


@contextmanager
def _exclusive(folder: Path, *, wait: bool = True) -> Iterator[None]:
    # The data mount and its host directory refer to the same inode.
    fd = os.open(folder, os.O_DIRECTORY | os.O_NOFOLLOW | os.O_RDONLY)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | (0 if wait else fcntl.LOCK_NB))
        yield
    finally:
        os.close(fd)


@contextmanager
def product_writer(folder: Path) -> Iterator[None]:
    """Locks the output directory or raises BlockingIOError immediately."""
    with _exclusive(folder, wait=False):
        yield


@contextmanager
def admin_write(path: Path, size: int) -> Iterator[None]:
    """Checks only managed admin writes. Never gates unrelated system files."""
    base = path.parent.parent
    if path.parent.name != "admin" or base.name not in (
        "dice-go",
        "monitor-go",
        "pet-go",
        "ai-dashboard",
        "clash-go",
        "voice-record",
    ):
        yield
        return
    data = base / "data"
    if not data.exists():
        # A deployment rollback may precede creation of the data tree.
        yield
        return
    with _exclusive(data):
        table = relocate.mounts()
        used = overhead(base, table=table) + sum(
            _measure(data, table=table).values()
        )
        maintenance = path.name in (
            "install.json",
            "retained.json",
            "owner.json",
        )
        essential = path.name in (
            "pending",
            "rotation.json",
            "sequence.json",
            "review-required",
        )
        # Reserve recovery space before starting a new transaction. Updating
        # existing rollback records may consume the remaining reserved space.
        limit = PROGRAM if maintenance or essential else PROGRAM - RECOVERY
        fs = os.statvfs(data)
        growth = _rounded(fs.f_frsize, size)
        if fs.f_bavail * fs.f_frsize < growth:
            raise OSError(errno.ENOSPC, "admin space")
        if used + growth > limit:
            prior = 0
            if path.is_file() and not path.is_symlink():
                prior = path.stat().st_blocks * 512
            block = fs.f_frsize
            # Preserve the ability to retain or migrate old oversized installs,
            # and to shrink an existing recovery record when backing out.
            preserving = (
                maintenance
                and size <= (64 << 10)
                and (used > PROGRAM or prior and growth <= prior + block)
            )
            if not preserving and not (
                essential and prior and growth <= prior + block
            ):
                raise OSError(errno.EDQUOT, "admin quota")
        yield


def _logs(
    data: Path, table: set[Path] | None = None
) -> dict[Path, os.stat_result]:
    """Enumerates only recognized private files, rejecting links and mounts."""
    folder = data / "logs"
    if not os.path.lexists(folder):
        return {}
    if table is None:
        table = relocate.mounts()
    info = folder.lstat()
    _require(
        stat.S_ISDIR(info.st_mode)
        and folder not in table
        and stat.S_IMODE(info.st_mode) == 0o700
        and info.st_uid == data.stat().st_uid
    )
    files = {}
    for path in folder.iterdir():
        item = path.lstat()
        _require(
            path.name in LOG_NAMES
            and path not in table
            and stat.S_ISREG(item.st_mode)
            and item.st_nlink == 1
            and item.st_uid == info.st_uid
            and stat.S_IMODE(item.st_mode) == 0o600
        )
        files[path] = item
    return files


def log_files(data: Path) -> list[Path]:
    """Lists private logs or raises OSError if any entry is untrusted."""
    return list(_logs(data))


def _log_bytes(files: dict[Path, os.stat_result]) -> int:
    return sum(item.st_blocks for item in files.values()) * 512


class Products:
    """Reconciles history off-thread and charges live files by inode."""

    def __init__(self, root: Path):
        self.root = root
        self.used = 0
        self.known = False
        self._sizes = {}
        self._pending = None
        self._lock = threading.Lock()
        self._walk = threading.Lock()

    def scan(self) -> None:
        """Merges live deltas that occurred during a history scan."""
        with self._walk:
            with self._lock:
                self._pending = {}
            try:
                for attempt in range(2):
                    try:
                        current = _measure(self.root)
                        break
                    except FileNotFoundError:
                        if attempt:
                            raise
                with self._lock:
                    for key, size in self._pending.items():
                        if size is None:
                            current.pop(key, None)
                        else:
                            current[key] = size
                    self._sizes = current
                    self.used = sum(current.values())
                    self.known = True
            except OSError:
                with self._lock:
                    self.known = False
                raise
            finally:
                with self._lock:
                    self._pending = None

    def update(self, *paths: Path, replaced=None) -> None:
        """Charges only in-flight files and directories, including renames."""
        delta = {}
        if replaced is not None:
            delta[_key(replaced)] = None
        for path in paths:
            try:
                item = path.lstat()
            except FileNotFoundError:
                continue
            _require(stat.S_ISREG(item.st_mode) or stat.S_ISDIR(item.st_mode))
            delta[_key(item)] = item.st_blocks * 512
        with self._lock:
            for key, size in delta.items():
                self.used -= self._sizes.pop(key, 0)
                if size is not None:
                    self._sizes[key] = size
                    self.used += size
            if self._pending is not None:
                self._pending.update(delta)

    def current(self) -> int | None:
        """Reads the last complete charge without waiting for a tree walk."""
        with self._lock:
            return self.used if self.known else None

    def require(self, amount: int) -> None:
        """Rejects an unknown or insufficient product allocation."""
        with self._lock:
            _require(self.known)
            _check(PRODUCT, self.used, amount)


class _Usage(NamedTuple):
    """One published scan. Readers never wait for the admin RPC or disk."""

    used: int | None
    free: int | None
    log_size: int | None
    log_count: int | None
    generation: int


class Budget:
    """Reports trusted local usage without exposing paths or sensitive text."""

    def __init__(
        self,
        data: Path,
        products: Path | None = None,
        extra: Callable[[], int] | None = None,
    ):
        self.data = data.resolve(strict=True)
        self.outputs = (
            Products(products.resolve(strict=True))
            if products is not None
            else None
        )
        self.extra = extra or (lambda: 0)
        self._lock = threading.Lock()
        self._queue = Counter()
        self._queue_lock = threading.Lock()
        self._poll = threading.Lock()
        self._next = 0.0
        self._warning = False
        self.index_bytes = 0
        self.generation = 0
        self._scan_program()

    @property
    def known(self) -> bool:
        """Whether the last program scan can authorize writes."""
        return self._usage.used is not None

    def event(self, code: str) -> None:
        """Buffers only fixed categories. Repeated events share a counter."""
        if code not in EVENTS:
            return
        with self._queue_lock:
            self._queue[code] = min(999999, self._queue[code] + 1)

    def _scan_program(self, *, notify: bool = True) -> None:
        try:
            fs = os.statvfs(self.data)
            free = fs.f_bavail * fs.f_frsize
            other = self.extra()
            _require(type(other) is int and other >= 0)
            excluded = (self.outputs.root,) if self.outputs else ()
            table = relocate.mounts()
            charges = _measure(self.data, excluded, table=table)
            files = _logs(self.data, table)
            used = sum(charges.values()) + other
            self._usage = _Usage(
                used, free, _log_bytes(files), len(files), self.generation
            )
        except (OSError, ValueError, KeyError, RuntimeError):
            self._usage = _Usage(None, None, None, None, self.generation)
            return
        warning = used > WARNING
        if warning != self._warning:
            self._warning = warning
            if notify:
                self.event("warning" if warning else "recovered")

    def retry_accounting(self) -> None:
        """Retry program accounting without rescanning the full output tree."""
        with self._lock:
            if not self.known:
                self._scan_program()

    def recent(self) -> dict | None:
        """Return a completed, unexpired poll without blocking the event loop."""
        if self._poll.locked() or time.monotonic() >= self._next:
            return None
        return self._summary()

    def refresh(self, *, force: bool = False) -> dict:
        """Coalesces foreground polls. Call from a worker, never the UI loop."""
        with self._poll:
            now = time.monotonic()
            if force or now >= self._next:
                with self._lock:
                    self._scan_program()
                if self.outputs:
                    with suppress(OSError):
                        self.outputs.scan()
                self._next = now + INTERVAL
        return self._summary()

    def _summary(self) -> dict:
        return self.snapshot() | {
            "nextCheckMs": max(
                250, int((self._next - time.monotonic()) * 1000) + 1
            )
        }

    @contextmanager
    def write(self, size: int) -> Iterator[None]:
        """Reserves atomic writing headroom until actual allocation is known."""
        with self._lock, _exclusive(self.data):
            self._scan_program()
            usage = self._usage
            _require(usage.used is not None and usage.free is not None)
            need = allocation(self.data, size)
            reserve = 256 * MIB if self.outputs is not None else 0
            if usage.free < reserve + need:
                raise OSError(errno.ENOSPC, "system reserve")
            _check(PROGRAM - RECOVERY, usage.used, need)
            try:
                yield
            finally:
                self._scan_program()

    def snapshot(self) -> dict:
        """Returns the last numeric summary. Unknown values stay unknown."""
        product = self.outputs.current() if self.outputs else 0
        used, free, log_size, log_count, generation = self._usage
        return {
            "freeBytes": free,
            "programBytes": used,
            "programLimit": PROGRAM,
            "programPercent": (
                round(100 * used / PROGRAM, 2) if used is not None else None
            ),
            "warningBytes": WARNING,
            "warning": used is not None and used > WARNING,
            "programFull": used is not None and used >= PROGRAM,
            "logBytes": log_size,
            "logFiles": log_count,
            "logGeneration": generation,
            "productBytes": product,
            "productLimit": PRODUCT,
            "productPercent": (
                round(100 * product / PRODUCT, 2)
                if product is not None
                else None
            ),
            "productFull": product is not None and product >= PRODUCT,
            "unknown": used is None or product is None,
        }

    def flush(self) -> None:
        """Writes one sanitized batch, never displacing configuration data."""
        with self._queue_lock:
            if not self._queue:
                return
            batch, self._queue = self._queue, Counter()
            epoch = self.generation
        stamp = int(time.time())
        raw = b"".join(
            (
                json.dumps(
                    {"event": code, "count": count, "time": stamp},
                    separators=(",", ":"),
                )
                + "\n"
            ).encode()
            for code, count in batch.items()
        )
        if len(raw) > LOG_SIZE:
            return
        try:
            with self.write(len(raw) + 8192):
                if epoch != self.generation:
                    return
                folder = self.data / "logs"
                folder.mkdir(mode=0o700, exist_ok=True)
                files = _logs(self.data)
                current = folder / LOG_NAMES[0]
                if (
                    current in files
                    and files[current].st_size + len(raw) > LOG_SIZE
                ):
                    (folder / LOG_NAMES[-1]).unlink(missing_ok=True)
                    for i in range(LOG_COUNT - 2, -1, -1):
                        old = folder / LOG_NAMES[i]
                        if old in files:
                            old.rename(folder / LOG_NAMES[i + 1])
                fd = os.open(
                    current,
                    os.O_WRONLY | os.O_APPEND | os.O_CREAT | os.O_NOFOLLOW,
                    0o600,
                )
                with os.fdopen(fd, "ab") as stream:
                    stream.write(raw)
        except OSError:
            # Diagnostics cannot block safe shutdown, recovery or deletions.
            return

    def clear(self) -> dict:
        """Deletes verified logs, invalidating pending batches under lock."""
        with self._lock, _exclusive(self.data):
            files = _logs(self.data)
            before = _log_bytes(files)
            with self._queue_lock:
                self._queue.clear()
                self.generation += 1
            try:
                for path in files:
                    path.unlink()
            finally:
                self._scan_program(notify=False)
            remaining = self._usage.log_size
            if remaining is None:
                remaining = _log_bytes(_logs(self.data))
            return {
                "cleared": len(files),
                "freedBytes": max(0, before - remaining),
                "storage": self.snapshot(),
            }
