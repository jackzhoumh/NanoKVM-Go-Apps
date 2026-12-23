"""Bounded encoder workers. Only the parent commits filenames and the index."""

from __future__ import annotations

import errno
import json
import os
import resource
import signal
import socket
import struct
import subprocess
import sys
from contextlib import ExitStack
from pathlib import Path

from . import audio

_STATUS = struct.Struct("!IQ")


class FormatError(Exception):
    """A stopped or failed encoder, distinct from shared storage failure."""


WINDOW = 10  # 200 ms at 50 ticks/second.
RESERVE = 256 << 20


def allowance(desc: dict) -> tuple[int, int]:
    """Returns the slice and trailer budgets for one physical file."""
    rate = desc["sampleRateHz"]
    stride = len(desc["channels"]) * 2
    window = WINDOW * (rate // 50)
    # Account for the fragment, delayed codec block and conversion tail.
    held = 2 * rate if desc["format"] in ("alac", "m4a") else window
    held += desc["frameSize"] + (rate // 50 if rate != audio.RATE else 0)
    pending = held * stride * 2 + (128 << 10)
    return window * stride * 2 + pending, pending + (128 << 10)


class _BoundedFile:
    """Caps muxer bursts, including buffered writes made by trailer flush."""

    def __init__(self, stream, limits):
        self.stream = stream
        self.limit, self.trailer = limits
        self.remaining = self.limit

    def __getattr__(self, name):
        return getattr(self.stream, name)

    def write(self, data: bytes) -> int:
        """Rejects a write before consuming another file's allocation."""
        if len(data) > self.remaining:
            raise OSError(errno.ENOSPC, "output budget")
        fs = os.fstatvfs(self.stream.fileno())
        if fs.f_bavail * fs.f_frsize <= RESERVE + len(data) + fs.f_frsize:
            raise OSError(errno.ENOSPC, "storage reserve")
        self.remaining -= len(data)
        return self.stream.write(data)


class Streams:
    """Owns the current segment's homogeneous set of media containers."""

    def __init__(self, folder: Path, outputs: list[dict]) -> None:
        self.folder = folder
        self.outputs = outputs
        self.stack = ExitStack()
        self.writers = []

    def begin(self, number: int) -> None:
        """Opens a group of private partial files. Propagates storage errors."""
        for desc in self.outputs:
            leaf = f"{number:06d}-" + desc["leaf"] + ".partial"
            stream = self.stack.enter_context(
                (self.folder / leaf).open("xb", buffering=0)
            )
            file = _BoundedFile(stream, allowance(desc))
            writer = audio.Encoder(
                file, desc["format"], desc["layout"], desc["sampleRateHz"]
            )
            self.writers.append(writer)
            if writer.frame_size != desc["frameSize"]:
                raise FormatError("stale codec profile")

    def renew(self) -> None:
        """Grants another bounded slice after the parent checks capacity."""
        for writer in self.writers:
            writer.output.remaining = writer.output.limit

    def write(self, blocks: list[bytes]) -> int:
        """Encodes a bounded batch and returns the largest file position."""
        for writer, block in zip(self.writers, blocks, strict=True):
            writer.write(block)
        return max(w.output.tell() for w in self.writers)

    def flush(self) -> None:
        """Synchronizes periodic recovery checkpoints."""
        for writer in self.writers:
            writer.output.flush()
            os.fsync(writer.output.fileno())

    def finish(self) -> None:
        """Flushes the current group before allowing atomic publication."""
        try:
            for writer in self.writers:
                writer.output.remaining = writer.output.trailer
                writer.finish()
            self.flush()
        finally:
            self.close()

    def close(self) -> None:
        """Discards uncommitted containers, including on partial startup."""
        try:
            for writer in self.writers:
                try:
                    writer.container.close()
                except Exception:
                    pass
            self.writers.clear()
        finally:
            self.stack.close()


def _read(sock: socket.socket, length: int) -> bytes:
    chunks = bytearray()
    while len(chunks) < length:
        block = sock.recv(length - len(chunks))
        if not block:
            raise EOFError
        chunks.extend(block)
    return bytes(chunks)


def _serve(sock: socket.socket) -> None:
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    length = struct.unpack("!I", _read(sock, 4))[0]
    if length > 16384:
        raise ValueError("format configuration")
    folder, outputs = json.loads(_read(sock, length))
    sink = Streams(Path(folder), outputs)
    widths = [len(x["channels"]) * 2 for x in outputs]
    header = struct.Struct("!" + "I" * len(widths))
    try:
        while op := sock.recv(1):
            size = 0
            if op == b"P":
                # No filesystem access before the first captured frame.
                pass
            elif op == b"B":
                sink.begin(struct.unpack("!I", _read(sock, 4))[0])
            elif op == b"W":
                sizes = header.unpack(_read(sock, header.size))
                if any(
                    n % stride or n > stride * audio.SAMPLES * 3
                    for n, stride in zip(sizes, widths, strict=True)
                ):
                    raise FormatError("PCM batch size")
                size = sink.write([_read(sock, n) for n in sizes])
            elif op == b"R":
                sink.renew()
            elif op == b"F":
                sink.flush()
            elif op == b"C":
                sink.finish()
            else:
                return
            sock.sendall(_STATUS.pack(0, size))
    except OSError as exc:
        sock.sendall(
            _STATUS.pack(
                exc.errno
                if exc.errno
                in (
                    errno.ENOSPC,
                    errno.EDQUOT,
                    errno.EROFS,
                    errno.EIO,
                    errno.EACCES,
                )
                else 1,
                0,
            )
        )
    finally:
        sink.close()


class Worker:
    """A dedicated process with at most one bounded batch in flight."""

    def __init__(self, folder: Path, outputs: list[dict]) -> None:
        self.header = struct.Struct("!" + "I" * len(outputs))
        self.sock, child = socket.socketpair()
        self.sock.settimeout(5)
        with child:
            try:
                self.process = subprocess.Popen(
                    [
                        sys.executable,
                        "-B",
                        *(["-s"] if sys.flags.no_user_site else []),
                        "-m",
                        "voice.sinks",
                    ],
                    cwd=Path(__file__).resolve().parents[1],
                    stdin=child,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                )
            except OSError:
                self.sock.close()
                raise
        try:
            data = json.dumps([str(folder.absolute()), outputs]).encode()
            self.sock.sendall(struct.pack("!I", len(data)) + data)
        except Exception:
            self.close()
            raise

    def _call(self, message: bytes) -> int:
        try:
            self.sock.sendall(message)
            err, count = _STATUS.unpack(_read(self.sock, _STATUS.size))
        except (OSError, EOFError):
            raise FormatError("worker") from None
        if err == 1:
            raise FormatError("encoder")
        if err:
            raise OSError(err, "storage")
        return count

    def ready(self) -> None:
        """Waits for the child to load its libraries and parse the plan."""
        self._call(b"P")

    def begin(self, number: int) -> None:
        """Starts another segment, reusing the live worker."""
        self._call(b"B" + struct.pack("!I", number))

    def write(self, blocks: list[bytes]) -> int:
        """Submits up to two ticks or a delayed rate-conversion tail."""
        self.sock.settimeout(0.5)
        try:
            sizes = self.header.pack(*(len(block) for block in blocks))
            return self._call(b"".join([b"W", sizes, *blocks]))
        finally:
            self.sock.settimeout(5)

    def renew(self) -> None:
        """Grants one write window to this worker."""
        self._call(b"R")

    def flush(self) -> None:
        """Syncs pending media to storage."""
        self._call(b"F")

    def finish(self) -> None:
        """Finishes the segment, keeping the process available for rollover."""
        self._call(b"C")

    def close(self) -> None:
        """Reaps the owned encoder even if native code failed."""
        self.sock.close()
        try:
            self.process.wait(timeout=0.25)
        except subprocess.TimeoutExpired:
            self.process.kill()
            self.process.wait()


def warm_workers(folder: Path, outputs: list[dict]) -> dict[str, Worker]:
    """Starts both workers before capture. Reaps all on any startup failure."""
    groups = {}
    for item in outputs:
        groups.setdefault(item["format"], []).append(item)
    workers = {}
    try:
        for fmt, items in groups.items():
            workers[fmt] = Worker(folder, items)
        for worker in workers.values():
            worker.ready()
        return workers
    except BaseException:
        for worker in workers.values():
            worker.close()
        raise


if __name__ == "__main__":
    # A group-wide stop can race the parent's trailer request. Give it a
    # bounded opportunity to send that request, including outside systemd.
    signal.signal(signal.SIGTERM, lambda *_: signal.alarm(3))
    with socket.socket(fileno=0) as connection:
        _serve(connection)
