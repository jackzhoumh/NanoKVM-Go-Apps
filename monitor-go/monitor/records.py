"""Append-only JSON Lines frames, durable byte indexes and bounded conversion."""

from __future__ import annotations

import csv
import errno
import gzip
import hashlib
import io
import json
import os
import re
import secrets
import shutil
import sqlite3
import threading
import time
import zipfile
from pathlib import Path

from shared import quota, storage

from . import rules

try:
    import zstandard
except ImportError:
    zstandard = None
try:
    import orjson
except ImportError:
    orjson = None

LIMIT = 64 << 20
BLOCK = 256 << 10
RESERVE = 256 << 20
INDEX = re.compile(r"([0-9a-f]{32})-(\d{6})\.idx")
TABLES = ("inventory", "sample", "process", "event", "schema")
HEAD = ("timeMs", "device", "name", "source", "kind", "payload")
UNITS = {
    "Pct": "%",
    "Bps": "B/s",
    "Bytes": "B",
    "MHz": "MHz",
    "C": "°C",
    "Ms": "ms",
    "Hz": "Hz",
    "Seconds": "s",
    "Watts": "W",
    "Dbm": "dBm",
}


def encode(item) -> bytes:
    if orjson:
        return orjson.dumps(item) + b"\n"
    return (
        json.dumps(
            item, ensure_ascii=False, separators=(",", ":"), allow_nan=False
        ).encode()
        + b"\n"
    )


def now() -> int:
    return time.time_ns() // 1000000


def safe_open(path: Path, mode: str):
    """Reject foreign paths including hard links, even for downloads."""

    def opener(name, flags):
        fd = os.open(name, flags | os.O_NOFOLLOW | os.O_NONBLOCK, 0o600)
        meta = os.fstat(fd)
        if (
            meta.st_nlink != 1
            or not path.is_file()
            or not os.path.samestat(meta, path.lstat())
        ):
            os.close(fd)
            raise ValueError("unsafe segment")
        return fd

    return open(path, mode, opener=opener)


def indexes(file):
    while line := file.readline(512):
        if not line.endswith(b"\n"):
            return
        first, last, offset, size, digest, codec, count = json.loads(line)
        if codec not in ("gz", "zst") or not 0 < size < 2 * BLOCK or count < 1:
            raise ValueError("invalid frame")
        yield first, last, offset, size, digest, codec, count


def unpack(block, codec):
    if codec == "gz":
        with gzip.GzipFile(fileobj=io.BytesIO(block)) as stream:
            raw = stream.read(BLOCK + 1)
    else:
        rules.require(zstandard is not None, "请先补装 Zstandard")
        rules.require(zstandard.frame_content_size(block) <= BLOCK)
        raw = zstandard.ZstdDecompressor().decompress(
            block, max_output_size=BLOCK
        )
    rules.require(len(raw) <= BLOCK, "数据帧超限")
    return raw


class Archive:
    """One writer, independent immutable frame readers; no deletion on overflow."""

    def __init__(self, budget):
        self.usage = budget.outputs
        self.root = self.usage.root
        self.session = ""
        self.buffer = bytearray()
        self.times = []
        self.seq = 0
        self.error = ""
        self.last = time.monotonic()
        self.compressor = None
        self.guard = threading.Lock()
        self.convert = threading.Lock()
        self._lease = None
        self.usage.scan()
        self._recover()

    def _recover(self):
        """A partial final line or unindexed tail never enters the read view."""
        for path in self.root.iterdir():
            if re.fullmatch(
                r"[a-f0-9]{32}-export\.(sqlite(-journal)?|zip|gz)", path.name
            ):
                with safe_open(path, "rb") as f:
                    try:
                        owned = (
                            os.getxattr(f.fileno(), "user.monitor.export")
                            == path.name.encode()
                        )
                    except OSError:
                        owned = False
                    if owned:
                        self._unlink(path)
                    else:
                        self.error = "发现未登记的临时文件"
            elif INDEX.fullmatch(path.name):
                try:
                    last = None
                    with safe_open(path, "rb") as file:
                        for last in indexes(file):
                            pass
                        if file.tell() and not last:
                            self.error = "存在未完成的记录"
                    if last:
                        _, _, pos, size, digest, codec, _ = last
                        with safe_open(
                            path.with_suffix(".jsonl." + codec), "rb"
                        ) as data:
                            data.seek(pos)
                            if hashlib.sha256(
                                data.read(size)
                            ).hexdigest() != digest or data.read(1):
                                self.error = "记录尾部不完整"
                except (OSError, ValueError, TypeError):
                    self.error = "历史索引异常"

    def start(self):
        global zstandard, orjson
        if zstandard is None or orjson is None:
            import importlib

            for name in ("zstandard", "orjson"):
                try:
                    module = importlib.import_module(name)
                except (ImportError, OSError):
                    continue
                if name == "zstandard":
                    zstandard = module
                else:
                    orjson = module
        rules.require(not self.session, "正在记录")
        self._admit(BLOCK)
        self.compressor = (
            zstandard.ZstdCompressor(level=1, write_checksum=True)
            if zstandard
            else None
        )
        self.codec = "zst" if self.compressor else "gz"
        self.session = secrets.token_hex(16)
        self.seq = 0
        self.offset = 0
        self.born = self.last = time.monotonic()
        self.error = ""
        self.descriptions = {}
        self.add(
            {
                "timeMs": now(),
                "kind": "schema",
                "device": "",
                "name": "Monitor",
                "source": "local",
                "version": 1,
                "units": UNITS,
                "timeBase": "unix-ms",
                "columns": list(HEAD),
            }
        )

    def _admit(self, count):
        amount = quota.allocation(self.root, count) + 16384
        self.usage.require(amount)
        if shutil.disk_usage(self.root).free < RESERVE + amount:
            raise OSError("insufficient reserve")

    def add(self, item):
        if not self.session:
            return

        # A dictionary covers both nested hardware and per-interface names.
        if item["kind"] == "sample":
            keys = tuple(item["metrics"])
            # Most samples share the previous ordered schema. Keep a single
            # bounded entry and still re-emit headers after every reset.
            if keys != getattr(self, "_last_columns", None):
                self._last_ref = hashlib.sha256(encode(keys)).hexdigest()[:16]
                self._last_columns = keys
            ref = self._last_ref
            if ref not in self.descriptions:
                header = {k: item[k] for k in HEAD[:-1]}
                header.update(kind="schema", columns=keys, ref=ref, units=UNITS)
                if len(self.descriptions) >= 256:
                    self.descriptions.clear()
                self.descriptions[ref] = True
                self.add(header)
            item = dict(item, metrics=list(item["metrics"].values()), ref=ref)
        raw = encode(item)
        rules.require(len(raw) <= 16 << 20, "单次采集超限")
        if len(raw) > BLOCK:
            # Preserve large observations as ordered fragments of UTF-8 JSON.
            import base64

            tag = secrets.token_hex(8)
            for pos in range(0, len(raw), 131072):
                self.add(
                    {
                        "timeMs": item["timeMs"],
                        "device": item["device"],
                        "name": item["name"],
                        "source": item["source"],
                        "kind": "fragment",
                        "tag": tag,
                        "last": pos + 131072 >= len(raw),
                        "data": base64.b64encode(
                            raw[pos : pos + 131072]
                        ).decode(),
                    }
                )
            return
        if self.buffer and len(raw) + len(self.buffer) > BLOCK:
            self.flush()
        self.buffer.extend(raw)
        self.times.append(item["timeMs"])
        self.tick()

    def tick(self):
        if self.session and self.buffer and time.monotonic() - self.last >= 5:
            self.flush()

    def _append(self, path, raw, start):
        try:
            with safe_open(path, "xb" if not start else "ab") as f:
                if start and f.tell() != start:
                    raise OSError("unexpected file length")
                f.write(raw)
                f.flush()
                os.fsync(f.fileno())
        finally:
            if path.exists():
                self.usage.update(self.root, path)

    def flush(self):
        if not self.buffer:
            return
        data = bytes(self.buffer)
        block = (
            self.compressor.compress(data)
            if self.compressor
            else gzip.compress(data, 1, mtime=0)
        )
        stamp = time.monotonic()
        if self.offset and (
            stamp - self.born >= 3600 or self.offset + len(block) > LIMIT
        ):
            self.seq += 1
            self.offset = 0
            self.born = stamp
        stem = self.session + f"-{self.seq:06d}"
        idx = self.root / (stem + ".idx")
        line = encode(
            [
                min(self.times),
                max(self.times),
                self.offset,
                len(block),
                hashlib.sha256(block).hexdigest(),
                self.codec,
                len(self.times),
            ]
        )
        with self.guard:
            self._admit(len(block) + len(line))
            self._append(
                self.root / (stem + ".jsonl." + self.codec), block, self.offset
            )
            self._append(idx, line, idx.stat().st_size if self.offset else 0)
            if not self.offset:
                storage.sync(self.root)
        self.offset += len(block)
        self.last = stamp
        self.buffer.clear()
        self.times.clear()

    def stop(self, error=""):
        try:
            if not error:
                self.flush()
        finally:
            self.session = ""
            self.buffer.clear()
            self.times.clear()
            self.compressor = None
            self.descriptions = {}
            if error:
                self.error = error

    def _paths(self, sid):
        rules.require(
            isinstance(sid, str) and re.fullmatch("[a-f0-9]{32}", sid)
        )
        return sorted(
            p for p in self.root.glob(sid + "-*.idx") if INDEX.fullmatch(p.name)
        )

    def catalog(self):
        entries = {}
        for path in self.root.glob("*.idx"):
            hit = INDEX.fullmatch(path.name)
            if not hit:
                continue
            sid = hit[1]
            try:
                with safe_open(path, "rb") as f:
                    for a, b, pos, size, *_ in indexes(f):
                        row = entries.setdefault(
                            sid,
                            {"id": sid, "startMs": a, "endMs": b, "bytes": 0},
                        )
                        row.update(
                            startMs=min(row["startMs"], a),
                            endMs=max(row["endMs"], b),
                        )
                        row["bytes"] += size
            except (OSError, ValueError, TypeError):
                self.error = "历史索引异常"
        return sorted(entries.values(), key=lambda x: x["endMs"], reverse=True)

    def _limits(self, sid):
        with self.guard:
            return [(p, p.stat().st_size) for p in self._paths(sid)]

    def read(self, sid, device="", start=0, end=2**53 - 1, limits=None):
        """Iterates a committed prefix and includes the earlier configuration."""
        import base64

        columns = {}
        fragments = bytearray()
        tag = None
        inventory = {}
        if limits is None:
            limits = self._limits(sid)
        rules.require(limits, "未找到记录")
        for path, limit in limits:
            with safe_open(path, "rb") as file:
                for _, _, pos, size, digest, codec, _ in indexes(file):
                    if file.tell() > limit:
                        break
                    with safe_open(
                        path.with_suffix(".jsonl." + codec), "rb"
                    ) as data:
                        data.seek(pos)
                        block = data.read(size)
                    rules.require(
                        hashlib.sha256(block).hexdigest() == digest,
                        "历史帧校验失败",
                    )
                    for line in unpack(block, codec).splitlines():
                        r = json.loads(line)
                        if r["kind"] == "fragment":
                            rules.require(not tag or tag == r["tag"])
                            tag = r["tag"]
                            fragments.extend(
                                base64.b64decode(r["data"], validate=True)
                            )
                            rules.require(len(fragments) <= 16 << 20)
                            if not r["last"]:
                                continue
                            r = json.loads(fragments)
                            fragments.clear()
                            tag = None
                        if r["kind"] == "schema" and "ref" in r:
                            columns[r["ref"]] = r["columns"]
                        key = r["device"]
                        if key and device and key != device:
                            continue
                        if device and not key and "devices" in r:
                            r["devices"] = {
                                k: v
                                for k, v in r["devices"].items()
                                if k == device
                            }
                            if r.get("physical") != device:
                                r["physical"] = ""
                        if r["kind"] == "schema":
                            yield r
                            continue
                        if r["timeMs"] < start:
                            if r["kind"] == "inventory":
                                inventory[key] = r
                            continue
                        if r["timeMs"] > end:
                            continue
                        if key in inventory:
                            yield inventory.pop(key)
                        if r["kind"] == "sample":
                            r["metrics"] = dict(
                                zip(
                                    columns[r["ref"]], r["metrics"], strict=True
                                )
                            )
                        yield r

    def _unlink(self, path):
        old = path.lstat()
        path.unlink()
        self.usage.update(self.root, replaced=old)

    def delete(self, sid):
        rules.require(
            sid != self.session and self.convert.acquire(False), "记录正在使用"
        )
        try:
            paths = self._paths(sid)
            rules.require(paths, "未找到记录")
            for p in paths:
                for target in (
                    p.with_suffix(".jsonl.gz"),
                    p.with_suffix(".jsonl.zst"),
                    p,
                ):
                    if target.exists():
                        with safe_open(target, "rb"):
                            self._unlink(target)
            storage.sync(self.root)
        finally:
            self.convert.release()

    def export(self, options, fmt):
        """Serializes one conversion at a time. Caller must release the result."""
        rules.require(fmt in ("jsonl", "csv", "sqlite"))
        rules.require(self.convert.acquire(False), "正在导出")
        path = self.root / (
            secrets.token_hex(16)
            + "-export."
            + {"jsonl": "gz", "csv": "zip", "sqlite": "sqlite"}[fmt]
        )
        try:
            self._admit(BLOCK)
            # Hold the original inode until the consumer releases its lease.
            # Some older tmpfs mounts cannot store user extended attributes.
            temp = safe_open(path, "xb")
            self._lease = (path, temp)
            try:
                os.setxattr(
                    temp.fileno(), "user.monitor.export", path.name.encode()
                )
            except OSError as exc:
                if exc.errno != errno.ENOTSUP:
                    raise
                # A later process cannot prove ownership without this mark.
                # _recover deliberately preserves any unmarked orphan.
            self._verify_export(path)
            options = options | {"limits": self._limits(options["sid"])}
            rows = self.read(**options)
            if fmt == "sqlite":
                self._sql(rows, path)
            elif fmt == "csv":
                with zipfile.ZipFile(
                    temp, "w", zipfile.ZIP_DEFLATED, compresslevel=1
                ) as z:
                    for table in TABLES:
                        with z.open(
                            table + ".csv", "w", force_zip64=True
                        ) as member:
                            out = io.TextIOWrapper(
                                member, "utf-8-sig", write_through=True
                            )
                            writer = csv.writer(out)
                            writer.writerow(
                                HEAD + rules.TOP if table == "sample" else HEAD
                            )
                            for r in self.read(**options):
                                if r["kind"] == table:
                                    self._reserve(path, len(encode(r)) * 3)
                                    values = flat(r, True)
                                    if table == "sample":
                                        values.extend(
                                            r["metrics"].get(k)
                                            if isinstance(
                                                r["metrics"].get(k),
                                                (float, int),
                                            )
                                            else None
                                            for k in rules.TOP
                                        )
                                    writer.writerow(values)
                            out.detach()
            else:
                with gzip.GzipFile(
                    fileobj=temp,
                    mode="wb",
                    compresslevel=1,
                    filename="",
                    mtime=0,
                ) as fp:
                    for r in rows:
                        raw = encode(r)
                        self._reserve(path, len(raw) * 2)
                        fp.write(raw)
            temp.flush()
            self._verify_export(path)
            self.usage.update(path, self.root)
            return path
        except BaseException:
            if self._lease is not None:
                self.release(path)
            else:
                self.convert.release()
            raise

    def _reserve(self, path, size):
        with self.guard:
            self.usage.update(path, self.root)
            self._admit(size + 131072)

    def _sql(self, rows, path):
        db = sqlite3.connect(path)
        try:
            db.executescript(
                "PRAGMA journal_mode=OFF; PRAGMA cache_size=-512; PRAGMA temp_store=MEMORY;"
            )
            for name in TABLES:
                db.execute(
                    f"CREATE TABLE {name}(timeMs INTEGER,device TEXT,name TEXT,source TEXT,kind TEXT,payload TEXT)"
                )
                db.execute(f"CREATE INDEX {name}_time ON {name}(device,timeMs)")
            metrics = ", ".join(
                "json_extract(payload,'$.metrics." + k + "') AS " + k
                for k in rules.TOP
            )
            db.execute(
                "CREATE VIEW resources AS SELECT timeMs,device,name,source,"
                + metrics
                + " FROM sample"
            )
            db.execute(
                "CREATE VIEW tasks AS SELECT p.timeMs,p.device,p.name,j.value AS fields FROM process p, json_each(p.payload,'$.rows') j"
            )
            for row in rows:
                values = flat(row, False)
                self._reserve(path, len(values[-1].encode()) * 3 + (1 << 20))
                db.execute(
                    "INSERT INTO " + row["kind"] + " VALUES(?,?,?,?,?,?)"
                    if row["kind"] in TABLES
                    else "",
                    values,
                )
            db.commit()
        finally:
            db.close()

    def _verify_export(self, path):
        rules.require(self._lease and path == self._lease[0], "导出任务已变化")
        info = os.fstat(self._lease[1].fileno())
        rules.require(
            info.st_nlink == 1 and os.path.samestat(info, path.lstat()),
            "导出文件归属冲突",
        )

    def download(self, path: Path):
        """Opens only the current export, refusing any substitute inode."""
        stream = safe_open(path, "rb")
        try:
            self._verify_export(path)
            rules.require(
                os.path.samestat(
                    os.fstat(stream.fileno()), os.fstat(self._lease[1].fileno())
                )
            )
            return stream
        except BaseException:
            stream.close()
            raise

    def release(self, path):
        rules.require(self._lease and path == self._lease[0], "导出任务已变化")
        try:
            if os.path.lexists(path):
                self._verify_export(path)
                self._unlink(path)
        finally:
            self._lease[1].close()
            self._lease = None
            self.convert.release()


def flat(row, excel):
    payload = {k: v for k, v in row.items() if k not in HEAD[:-1]}
    values = [row[k] for k in HEAD[:-1]] + [encode(payload).decode().strip()]
    if excel:
        return [
            "'" + v
            if isinstance(v, str)
            and v.startswith(("=", "-", "+", "@", "'", "\t", "\r"))
            else v
            for v in values
        ]
    return values
