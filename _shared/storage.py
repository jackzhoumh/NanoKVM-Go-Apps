"""Durable, private metadata on a single filesystem."""

import json
import os
import tempfile
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import BinaryIO


def sync(folder: Path) -> None:
    """Flushes directory changes. Propagates I/O errors."""
    fd = os.open(folder, os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def encode(data: dict) -> bytes:
    """Serializes metadata exactly as written, including backup content."""
    return json.dumps(data, sort_keys=True).encode()


def write(
    path: Path, data: bytes | dict, mode: int = 0o600, exclusive: bool = False
) -> None:
    """Publishes bytes or JSON atomically, rejecting symlink destinations."""
    if isinstance(data, dict):
        data = encode(data)
    from . import quota

    with (
        quota.admin_write(path, len(data)),
        atomic(path, mode, exclusive) as out,
    ):
        out.write(data)


@contextmanager
def atomic(
    path: Path, mode: int = 0o600, exclusive: bool = False
) -> Iterator[BinaryIO]:
    """Streams a pre-budgeted file and publishes it only on successful exit."""
    if path.is_symlink() or path.parent.resolve() != path.parent.absolute():
        raise ValueError("unsafe destination")
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as out:
        tmp = Path(out.name)
        try:
            yield out
            out.flush()
            os.fchmod(out.fileno(), mode)
            os.fsync(out.fileno())
            if exclusive:
                os.link(tmp, path)
            else:
                os.replace(tmp, path)
        finally:
            tmp.unlink(missing_ok=True)
        sync(path.parent)
