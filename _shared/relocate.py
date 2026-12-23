"""Reversible moves of private state without embedding user data in receipts."""

from __future__ import annotations

import hashlib
import os
import re
import stat
from contextlib import nullcontext
from pathlib import Path
from typing import TYPE_CHECKING

from . import storage

if TYPE_CHECKING:
    from .deployment import Journal

_CHUNK = 256 * 1024
_BATCH = 64
# Prefix hashes plus the original/created identities, flags and counters.
PROGRESS_RESERVE = 8192


def _require(ok: bool) -> None:
    if not ok:
        raise ValueError("storage relocation conflict")


def mounts() -> set[Path]:
    """Reads Linux mount points including bind mounts. Propagates OSError."""
    paths = set()
    with open("/proc/self/mountinfo", "rb") as stream:
        for line in stream:
            name = line.split(None, 5)[4]
            if b"\\" in name:
                name = re.sub(
                    rb"\\([0-7]{3})", lambda m: bytes([int(m[1], 8)]), name
                )
            paths.add(Path(os.fsdecode(name)))
    return paths


def _identity(path: Path) -> list[int]:
    info = path.lstat()
    return [info.st_dev, info.st_ino]


def _isolated(path: Path) -> None:
    _require(path.parent.resolve() == path.parent)
    _require(not any(p.is_relative_to(path) for p in mounts()))


def _checked(path: Path) -> os.stat_result:
    info = path.lstat()
    _require(
        stat.S_ISDIR(info.st_mode)
        or stat.S_ISREG(info.st_mode)
        and info.st_nlink == 1
    )
    _require(not info.st_mode & 0o7022)
    return info


def _file(path: Path, target: Path | None, digest, check: bool) -> bytes:
    """Streams once for copying, the legacy tree hash and per-file evidence."""
    content = hashlib.sha256() if check else None
    with (
        path.open("rb") as src,
        target.open("r+b") if target else nullcontext() as dst,
    ):
        for chunk in iter(lambda: src.read(_CHUNK), b""):
            digest.update(chunk)
            if content:
                content.update(chunk)
            if dst:
                dst.write(chunk)
        if dst:
            dst.flush()
            os.fsync(dst.fileno())
    return content.digest() if content else b""


def _scan(path: Path, *, digest=None, target=None, visit=None) -> int:
    """Validates a tree, preserving the original digest format for upgrades."""
    info = _checked(path)
    if digest is not None:
        attrs = (info.st_mode, info.st_uid, info.st_gid)
        digest.update(str(attrs).encode() + b"\0")
    content = b""
    if stat.S_ISDIR(info.st_mode):
        size = 4096
        for child in sorted(path.iterdir()):
            if digest is not None:
                digest.update(os.fsencode(child.name) + b"\0")
            dest = target / child.name if target else None
            if dest:
                _create(child, dest)
            size += _scan(child, digest=digest, target=dest, visit=visit)
        if digest is not None:
            digest.update(b"\0")
        if target:
            storage.sync(target)
    else:
        size = info.st_size
        if digest is not None:
            digest.update(str(size).encode() + b"\0")
            content = _file(path, target, digest, visit is not None)
    if visit:
        visit(path, info, content)
    return size


def _create(source: Path, target: Path) -> None:
    info = _checked(source)
    if stat.S_ISDIR(info.st_mode):
        target.mkdir(mode=0o700)
    else:
        target.touch(mode=0o600, exist_ok=False)
    if os.geteuid() == 0:
        os.chown(target, info.st_uid, info.st_gid)
    target.chmod(stat.S_IMODE(info.st_mode))


def _hash(path: Path, target: Path | None = None, *, visit=None) -> str:
    digest = hashlib.sha256()
    _scan(path, digest=digest, target=target, visit=visit)
    return digest.hexdigest()


def _identity_fields(info: os.stat_result) -> tuple:
    # Directory length and times change as children are removed.
    return info.st_dev, info.st_ino, info.st_mode, info.st_uid, info.st_gid


def _entry(
    root: Path, path: Path, info: os.stat_result, content: bytes
) -> bytes:
    name = os.fsencode(path.relative_to(root))
    return hashlib.sha256(
        name + b"\0" + repr(_identity_fields(info)).encode() + content
    ).digest()


def _seal(step: dict, root: Path, target: Path | None = None) -> None:
    """Binds deletion to a postorder chain without storing private names."""
    last = b""
    count = 0

    def add(path, info, content):
        nonlocal last, count
        last = hashlib.sha256(last + _entry(root, path, info, content)).digest()
        count += 1

    step["digest"] = _hash(root, target, visit=add)
    step["tree"] = {"count": count, "hash": last.hex()}


def _partial(source: Path, target: Path) -> None:
    """Only a source-matching prefix can be an unfinished copy."""
    original = _checked(source)
    copied = _checked(target)
    _require(_identity_fields(original)[2:] == _identity_fields(copied)[2:])
    if stat.S_ISDIR(copied.st_mode):
        names = sorted(p.name for p in target.iterdir())
        _require(
            names == sorted(p.name for p in source.iterdir())[: len(names)]
        )
        for name in names:
            _partial(source / name, target / name)
    else:
        with source.open("rb") as src, target.open("rb") as dst:
            for chunk in iter(lambda: dst.read(_CHUNK), b""):
                _require(src.read(len(chunk)) == chunk)


def _prefix(step: dict, left: int) -> tuple[int, bytes]:
    """Recovers exactly one of the persisted in-flight prefix hashes."""
    done = step["tree"]["count"] - left
    batch = step.get("batch", {"start": 0, "hashes": [""]})
    offset = done - batch["start"]
    _require(0 <= offset < len(batch["hashes"]) <= _BATCH + 1)
    return done, bytes.fromhex(batch["hashes"][offset])


def _stamp(info: os.stat_result) -> tuple:
    # Detect modification between hashing and unlink, including in-place edits.
    if stat.S_ISREG(info.st_mode):
        return (*_identity_fields(info), info.st_size, info.st_ctime_ns)
    return _identity_fields(info)


def _inventory(root: Path, step: dict) -> tuple[int, str, list]:
    """Validates all remaining objects before authorizing another unlink."""
    entries = []

    def add(path, info, content):
        entries.append((path, _stamp(info), _entry(root, path, info, content)))

    digest = _hash(root, visit=add)
    if "tree" not in step:
        # Legacy records only prove a complete tree. A partial one must wait.
        _require(step.get("digest") == digest)
        step["tree"] = {"count": len(entries), "hash": None}
    done, last = _prefix(step, len(entries))
    prefix = last.hex()
    for index, (path, identity, token) in enumerate(entries):
        last = hashlib.sha256(last + token).digest()
        entries[index] = (path, identity, last.hex())
    if step["tree"]["hash"] is None:
        _require(not done and step.get("digest") == digest)
        step["tree"]["hash"] = last.hex()
    _require(step["tree"]["hash"] == last.hex())
    return done, prefix, entries


def _discard(root: Path, step: dict, journal: Journal, verified=None) -> None:
    done, prefix, entries = verified or _inventory(root, step)
    for start in range(0, len(entries), _BATCH):
        batch = entries[start : start + _BATCH]
        step["batch"] = {
            "start": done + start,
            "hashes": [prefix, *(item[2] for item in batch)],
        }
        journal.persist()
        _isolated(root)
        for path, identity, expected in batch:
            info = _checked(path)
            _require(_stamp(info) == identity)
            if stat.S_ISDIR(info.st_mode):
                path.rmdir()
            else:
                path.unlink()
            storage.sync(path.parent)
            prefix = expected
    step.pop("batch", None)
    step["cleaned"] = True


def _backup(source: Path) -> Path:
    return source.with_name("." + source.name + ".retiring")


def _rename(source: Path, target: Path) -> None:
    _require(not os.path.lexists(target))
    source.rename(target)
    storage.sync(source.parent)
    if source.parent != target.parent:
        storage.sync(target.parent)


def _crosses(source: Path, target: Path) -> bool:
    return source.stat().st_dev != target.parent.stat().st_dev


def move(journal: Journal, source: Path, target: Path | None) -> None:
    """Moves owned data or stages an approved purge. Raises on drift or I/O."""
    _require(source in journal.allowed)
    _isolated(source)
    size = _scan(source)
    original = _identity(source)
    step = {"move": str(source), "original": original}
    if target is not None:
        _require(target in journal.allowed)
        _isolated(target)
        _require(not os.path.lexists(target))
        step["to"] = str(target)
        if _crosses(source, target):
            fs = os.statvfs(target.parent)
            if fs.f_bavail * fs.f_frsize < size + (1 << 20):
                raise OSError("insufficient migration space")
            step["copy"] = True
    if target is None:
        _seal(step, source)
    if target is None or step.get("copy"):
        _require(not os.path.lexists(_backup(source)))
    journal.intent(step)
    if step.get("copy"):
        _create(source, target)
        step["created"] = _identity(target)
        journal.persist()
        _seal(step, source, target)
        storage.sync(target.parent)
        _require(_hash(target) == step["digest"])
        journal.persist()
    if target is None or step.get("copy"):
        target = _backup(source)
    _rename(source, target)
    _require(_identity(target) == original)


def verify(step: dict, allowed: set[Path]) -> tuple | None:
    """Checks staged originals before recording the commit decision."""
    source = Path(step["move"])
    _require(source in allowed)
    if "to" in step:
        dest = Path(step["to"])
        _require(dest in allowed)
        _require(_identity(dest) == step.get("created", step["original"]))
        if not step.get("copy"):
            return None
    parked = _backup(source)
    _isolated(parked)
    _require(_identity(parked) == step["original"])
    return _inventory(parked, step)


def _rollback_copy(
    step: dict, journal: Journal, source: Path, dest: Path
) -> None:
    _isolated(dest)
    _require(_identity(dest) == step.get("created"))
    if not step.get("rollingBack"):
        # Copied inodes differ from the originals. Establish their own proof
        # only after the original is back and the copy is independently valid.
        if "digest" not in step:
            _partial(source, dest)
            step["digest"] = _hash(dest)
        step.pop("tree", None)
        step["rollingBack"] = True
    _discard(dest, step, journal)


def finish(
    step: dict, journal: Journal, *, commit: bool, verified: tuple | None = None
) -> None:
    """Finishes only the matching move. Conflicts retain the transaction."""
    source = Path(step["move"])
    target = Path(step["to"]) if "to" in step else None
    _require(source in journal.allowed)
    _require(target is None or target in journal.allowed)
    copy = step.get("copy")
    if commit and target is not None and not copy:
        return
    parked = _backup(source) if copy or target is None else target
    _isolated(parked)
    if commit:
        if step.get("cleaned"):
            _require(not os.path.lexists(parked))
            return
        if os.path.lexists(parked):
            _require(_identity(parked) == step["original"])
            if copy:
                _require(_identity(target) == step["created"])
            _discard(parked, step, journal, verified)
        elif "tree" in step:
            # A missing root is legitimate only after the last authorized batch.
            _prefix(step, 0)
        return
    _isolated(source)
    if os.path.lexists(parked):
        _require(_identity(parked) == step["original"])
        _rename(parked, source)
    _require(_identity(source) == step["original"])
    if copy and os.path.lexists(target):
        _rollback_copy(step, journal, source, target)
