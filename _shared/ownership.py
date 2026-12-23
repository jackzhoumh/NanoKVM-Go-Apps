"""Exact identities of installer-owned resources, excluding user data."""

import base64
import hashlib
import json
import os
import stat
from collections.abc import Callable, Iterable
from pathlib import Path

from . import relocate

MAX_FILE = 4 << 20


def trusted(path: Path, directory: bool = False) -> os.stat_result:
    """Returns checked metadata or raises on unsafe deployment resources."""
    info = path.lstat()
    if (
        not (stat.S_ISDIR if directory else stat.S_ISREG)(info.st_mode)
        or info.st_uid != os.geteuid()
        or info.st_mode & 0o022
        or path.resolve() != path
        or (not directory and info.st_nlink != 1)
    ):
        raise ValueError("resource conflict")
    return info


def inventory(
    root: Path, paths: Iterable[Path], check: Callable = trusted
) -> dict[str, str]:
    """Checks the application's selection and indexes regular files by name."""
    result = {}
    for path in paths:
        check(path)
        result[str(path.relative_to(root))] = digest(path.read_bytes())
    return result


def digest(data: bytes) -> str:
    """Returns the SHA-256 recorded for a fixed file."""
    return hashlib.sha256(data).hexdigest()


def _read(path: Path, info: os.stat_result) -> bytes:
    if (
        not stat.S_ISREG(info.st_mode)
        or info.st_nlink != 1
        or info.st_size > MAX_FILE
    ):
        raise ValueError("unexpected file")
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, "rb") as file:
        if not os.path.samestat(info, os.fstat(fd)):
            raise ValueError("resource replaced")
        data = file.read(info.st_size + 1)
        if len(data) != info.st_size:
            raise ValueError("resource changed")
        return data


def record(path: Path, app_id: str) -> dict:
    """Reads an owned private JSON receipt. Raises on invalid identity."""
    info = path.lstat()
    if (
        path.parent.resolve() != path.parent
        or info.st_uid != os.geteuid()
        or stat.S_IMODE(info.st_mode) != 0o600
        or path in relocate.mounts()
    ):
        raise ValueError("untrusted record")
    data = json.loads(_read(path, info))
    if not isinstance(data, dict) or data.get("appId") != app_id:
        raise ValueError("foreign record")
    return data


def file_state(data: bytes, mode: int) -> dict:
    """Returns the expected identity of a deployed regular file."""
    return {
        "kind": "file",
        "mode": mode,
        "sha256": digest(data),
    }


def observe(
    path: Path, backup: bool = False, *, table: set[Path] | None = None
) -> dict:
    """Reads a single object without traversing links or mounted directories."""
    if path.parent.resolve() != path.parent:
        raise ValueError("parent changed")
    try:
        info = path.lstat()
    except FileNotFoundError:
        return {"kind": "absent"}
    if info.st_uid != os.geteuid():
        raise ValueError("foreign owner")
    if stat.S_ISLNK(info.st_mode):
        return {"kind": "link", "target": os.readlink(path)}
    mode = stat.S_IMODE(info.st_mode)
    if table is None:
        table = relocate.mounts()
    if mode & 0o022 or path in table:
        raise ValueError("resource conflict")
    if stat.S_ISDIR(info.st_mode):
        return {"kind": "directory", "mode": mode}
    if (
        not backup
        and info.st_size > MAX_FILE
        and stat.S_ISREG(info.st_mode)
        and info.st_nlink == 1
    ):
        # Newly published retained blobs never enter a journal as plaintext.
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        with os.fdopen(fd, "rb") as stream:
            if not os.path.samestat(info, os.fstat(fd)):
                raise ValueError("resource replaced")
            sha = hashlib.file_digest(stream, "sha256").hexdigest()
        return {"kind": "file", "mode": mode, "sha256": sha}
    data = _read(path, info)
    result = file_state(data, mode)
    if backup:
        result["content"] = base64.b64encode(data).decode()
    return result
