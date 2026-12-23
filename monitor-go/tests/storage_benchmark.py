"""Compare Monitor recording and analysis formats on deterministic input.

Run via PYTHONPATH=monitor-go python3 -B monitor-go/tests/storage_benchmark.py.
Only benchmark code uses optional analytics packages. Each child measures one
format and one repetition, with its own files and fresh interpreter.
"""

from __future__ import annotations

import argparse
import csv
import gzip
import hashlib
import importlib
import importlib.metadata
import io
import itertools
import json
import math
import os
import platform
import random
import sqlite3
import statistics
import subprocess
import sys
import tempfile
import time
import zipfile
from collections.abc import Iterable, Iterator
from contextlib import closing, contextmanager
from pathlib import Path
from unittest import mock

from monitor import records, rules
from shared import quota, storage

DIRECT = (
    "monitor",
    "jsonl",
    "jsonl.gz",
    "jsonl.zst",
    "csv",
    "csv.zst",
    "csv.wide",
    "csv.wide.zst",
    "sqlite.wal",
    "sqlite.wide",
    "msgpack",
    "msgpack.zst",
    "cbor",
    "cbor.zst",
)
PRODUCT = {
    "export.jsonl.gz": "jsonl",
    "export.csv.zip": "csv",
    "export.sqlite": "sqlite",
}
COLUMNAR = ("parquet", "feather", "duckdb")
METHODS = DIRECT + tuple(PRODUCT) + ("json",) + COLUMNAR
COUNTERS = (
    tuple(f"core{i}MHz" for i in range(8))
    + tuple(
        f"disk.{i}.{k}"
        for i in range(3)
        for k in (
            "readBytes",
            "writeBytes",
            "readIops",
            "writeIops",
            "busyMs",
            "totalBytes",
        )
    )
    + tuple(
        f"net.{i}.{k}"
        for i in range(3)
        for k in ("rxBytes", "txBytes", "errin", "errout")
    )
)
METRICS = rules.TOP + COUNTERS
BATCH_MS = 5000
SCENARIOS = ("default", "mixed")
SOURCES = ("local", "ssh", "prometheus", "adb", "ios", "browser")
BASE_COLUMNS = records.HEAD
QUERY_COUNT = 3


def observations(scenario: str, seconds: int) -> Iterator[dict]:
    """Yield ordinary application events without any actual machine data."""
    rng = random.Random(240)
    mixed = scenario == "mixed"
    devices = ["local"] + [f"{i:012x}" for i in range(1, 11)]
    intervals = [200 if mixed else 1000] + [1000 if mixed else 5000] * 10
    peers = [
        {
            "device": key,
            "name": f'设备 {i}, "模拟"',
            "source": SOURCES[i % len(SOURCES)],
        }
        for i, key in enumerate(devices)
    ]
    yield {
        "timeMs": 0,
        "device": "",
        "name": "Monitor",
        "source": "local",
        "kind": "event",
        "event": "start",
        "devices": {
            k: {"intervalMs": intervals[i]} for i, k in enumerate(devices)
        },
    }
    for i, peer in enumerate(peers):
        yield peer | {
            "kind": "inventory",
            "timeMs": 0,
            "quality": "ok",
            "hardware": {
                "cores": i + 2,
                "usb": [{"type": "显示器\n扩展坞", "speed": None}],
                "disk": {"totalBytes": 2**54 + 31 + i},
            },
        }
    for t in range(0, seconds * 1000, 200):
        for i, peer in enumerate(peers):
            if t % intervals[i]:
                continue
            values = [rng.randrange(10001) / 100 for _ in range(6)]
            if i % 3 != 1:
                values[4] = None
            values += [rng.randrange(1 << 24) for _ in range(4)]
            values += [rng.randrange(8, 40) * 100 for _ in range(8)]
            values += [
                t * 1024 + i * 4096 + rng.randrange(1024)
                if k.endswith("Bytes")
                else rng.randrange(1000)
                for k in COUNTERS[8:]
            ]
            values[-1] = 2**54 + t + i
            metrics = dict(zip(METRICS, values, strict=True))
            lag = rng.randrange(5)
            yield peer | {
                "kind": "sample",
                "timeMs": t + lag,
                "plannedMs": t,
                "intervalMs": intervals[i],
                "lateMs": lag,
                "durationMs": rng.randrange(1000) / 100,
                "quality": "ok",
                "metrics": metrics,
                "missing": {"npuPct": "unavailable"}
                if values[4] is None
                else {},
            }
            if mixed and t % 30000 == 0:
                tasks = [
                    {
                        "pid": p + 100,
                        "name": f"proc{p % 49:03d}",
                        "cpuPct": rng.randrange(1000) / 10,
                        "rssBytes": rng.randrange(1 << 24),
                        "state": "run" if p % 8 else "sleep",
                        "threads": p % 7 + 1,
                        "readBytes": (t + 1000) * (p + 1),
                        "writeBytes": (t + 30) * p,
                    }
                    for p in range(150)
                ]
                yield peer | {
                    "timeMs": t + lag,
                    "kind": "process",
                    "quality": "ok",
                    "rows": tasks,
                }
    yield peers[1] | {
        "kind": "event",
        "timeMs": seconds * 1000 - 1,
        "event": "source",
        "quality": "offline",
    }


def batches(rows: Iterable[dict]) -> Iterator[list[dict]]:
    """Group consecutive observations into simulated five-second intervals."""
    for _, group in itertools.groupby(rows, lambda r: r["timeMs"] // BATCH_MS):
        yield list(group)


def archive(folder: Path) -> records.Archive:
    """Construct a real recorder with isolated data and product quotas."""
    for sub in ("data", "history"):
        (folder / sub).mkdir(exist_ok=True)
    return records.Archive(quota.Budget(folder / "data", folder / "history"))


def begin(a: records.Archive) -> None:
    """Only the header timestamp is fixed. The compressor and fsync are real."""
    with mock.patch.object(records, "now", lambda: 0):
        a.start()
    if a.codec != "zst" or not records.orjson:
        raise RuntimeError("Install orjson and zstandard for this benchmark")


def digest(rows: Iterable[dict]) -> dict:
    """Check exact types and values within each ordered logical table."""
    sums = {n: hashlib.sha256() for n in records.TABLES}
    counts = dict.fromkeys(records.TABLES, 0)
    processes = 0
    for r in rows:
        kind = r["kind"]
        sums[kind].update(
            records.orjson.dumps(r, option=records.orjson.OPT_SORT_KEYS) + b"\n"
        )
        counts[kind] += 1
        processes += len(r.get("rows", ()))
    return {
        "counts": counts,
        "processes": processes,
        "digests": {k: d.hexdigest() for k, d in sums.items()},
    }


def source(root: Path, scenario: str, seconds: int) -> dict:
    """Create an untimed input archive and independent semantic reference."""
    a = archive(root)
    begin(a)
    sid = a.session
    for chunk in batches(observations(scenario, seconds)):
        for row in chunk:
            a.add(row)
        a.flush()
    a.stop()
    original = digest(observations(scenario, seconds))

    def business():
        for row in a.read(sid):
            if row["kind"] != "schema":
                row.pop("ref", None)
                yield row

    if digest(business()) != original:
        raise ValueError("Reference archive did not preserve its input")
    return {"session": sid, "expected": digest(a.read(sid))}


def size(files: Iterable[Path]) -> tuple[int, int]:
    """Return logical bytes and allocated file blocks, including sidecars."""
    stats = [p.stat() for p in files if p.is_file()]
    return sum(s.st_size for s in stats), sum(s.st_blocks * 512 for s in stats)


def ticks() -> tuple[int, int]:
    return time.perf_counter_ns(), time.process_time_ns()


def elapsed(start: tuple[int, int]) -> tuple[float, float]:
    wall, cpu = ticks()
    return (wall - start[0]) / 1e6, (cpu - start[1]) / 1e6


def peak() -> int:
    # Linux ru_maxrss can include the parent's footprint before execve.
    for line in Path("/proc/self/status").read_text().splitlines():
        if line.startswith("VmHWM:"):
            return int(line.split()[1])
    raise RuntimeError("Linux VmHWM is required")


def written() -> int:
    for row in Path("/proc/self/io").read_text().splitlines():
        if row.startswith("write_bytes:"):
            return int(row.split()[1])
    raise RuntimeError("Linux task I/O counters are required")


def sync_file(file) -> None:
    file.flush()
    os.fsync(file.fileno())


def prepare(method: str) -> dict:
    """Load only the optional dependencies used by this particular child."""
    modules = {}
    if method.startswith("msgpack"):
        modules["binary"] = importlib.import_module("msgpack")
    elif method.startswith("cbor"):
        modules["binary"] = importlib.import_module("cbor2")
    elif method in COLUMNAR:
        import pyarrow as pa

        pa.set_cpu_count(1)
        pa.set_io_thread_count(1)
        modules["pa"] = pa
        if method == "parquet":
            modules["pq"] = importlib.import_module("pyarrow.parquet")
        elif method == "feather":
            modules["ipc"] = importlib.import_module("pyarrow.ipc")
        elif method == "duckdb":
            modules["duck"] = importlib.import_module("duckdb")
    return modules


def wide(row: dict, excel: bool) -> list:
    """Remove sample metrics from the residual document and type each column."""
    data = row.copy()
    metrics = data.pop("metrics", {})
    return records.flat(data, excel) + [metrics.get(k) for k in METRICS]


def encode_batch(method: str, rows: list[dict], libs: dict) -> bytes:
    """Use one complete document per message, with no discarded fields."""
    if method == "jsonl":
        return b"".join(map(records.encode, rows))
    if method.startswith("csv"):
        stream = io.StringIO(newline="")
        writer = csv.writer(stream)
        for r in rows:
            if method == "csv.wide":
                writer.writerow(wide(r, True))
                continue
            values = records.flat(r, True)
            metrics = r.get("metrics", {})
            writer.writerow(values + [metrics.get(k) for k in rules.TOP])
        return stream.getvalue().encode()
    codec = libs["binary"]
    return b"".join(codec.dumps(r) for r in rows)


def sql_open(path: Path, columns: bool) -> sqlite3.Connection:
    """Mirror the export's payload/index layout, with durable WAL commits."""
    db = sqlite3.connect(path)
    db.executescript(
        "PRAGMA journal_mode=WAL; PRAGMA synchronous=FULL; PRAGMA cache_size=-512"
    )
    db.execute("BEGIN")
    for table in records.TABLES:
        extra = ""
        if columns and table == "sample":
            extra = "".join(
                f',"{k}" ' + ("REAL" if k in rules.TOP[:6] else "INTEGER")
                for k in METRICS
            )
        db.execute(
            f"CREATE TABLE {table}(timeMs INTEGER,device TEXT,name TEXT,source TEXT,kind TEXT,payload TEXT{extra})"
        )
        db.execute(f"CREATE INDEX {table}_time ON {table}(device,timeMs)")
    return db


def direct(
    method: str, libs: dict, src: records.Archive, sid: str, folder: Path
) -> tuple:
    """Time incremental writes excluding replay, generator and size probes."""
    path = folder / method
    target = archive(folder) if method == "monitor" else None
    latencies = []
    high = 0
    file = db = compress = None
    before = ticks()
    if target:
        begin(target)
        result = target.session
    elif method.startswith("sqlite."):
        db = sql_open(path, method == "sqlite.wide")
        result = path
    else:
        result = path
        file = path.open("xb")
        if method.endswith(".zst"):
            compress = records.zstandard.ZstdCompressor(
                level=1, write_checksum=True
            ).compress
        elif method.endswith(".gz"):
            compress = lambda data: gzip.compress(data, 1, mtime=0)
    wall, cpu = elapsed(before)
    for chunk in batches(src.read(sid)):
        if target:
            chunk = [r for r in chunk if r["kind"] != "schema"]
            for r in chunk:
                r.pop("ref", None)
        before = ticks()
        if target:
            for r in chunk:
                target.add(r)
            target.flush()
        elif db:
            for table in records.TABLES:
                expanded = method == "sqlite.wide" and table == "sample"
                n = len(BASE_COLUMNS) + (len(METRICS) if expanded else 0)
                bind = ",".join("?" for _ in range(n))
                flatten = wide if expanded else records.flat
                db.executemany(
                    f"INSERT INTO {table} VALUES({bind})",
                    (flatten(r, False) for r in chunk if r["kind"] == table),
                )
            db.commit()
        else:
            buf = encode_batch(
                method.removesuffix(".zst").removesuffix(".gz"), chunk, libs
            )
            if not latencies and method.startswith("csv"):
                buf = (
                    ",".join(
                        BASE_COLUMNS
                        + (METRICS if ".wide" in method else rules.TOP)
                    )
                    + "\r\n"
                ).encode() + buf
            file.write(compress(buf) if compress else buf)
            sync_file(file)
        if not latencies and not target:
            storage.sync(folder)
        w, c = elapsed(before)
        wall += w
        cpu += c
        latencies.append(w)
        files = target.root.iterdir() if target else folder.iterdir()
        high = max(high, size(files)[1])
    before = ticks()
    if target:
        target.stop()
    elif db:
        db.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchall()
        db.close()
    else:
        file.close()
    w, c = elapsed(before)
    latencies.sort()
    return (
        result,
        target,
        {
            "wallMs": wall + w,
            "cpuMs": cpu + c,
            "commits": len(latencies),
            "p95Ms": latencies[math.ceil(0.95 * len(latencies)) - 1],
            "maxMs": max(latencies),
            "activeKiB": high // 1024,
        },
    )


def duck_open(lib, path: Path, readonly: bool):
    return lib.connect(str(path), read_only=readonly, config={"threads": 1})


def columnar(method: str, libs: dict, path: Path, rows: Iterable[dict]) -> None:
    """Project all numeric signals. Keep variable nested details as JSON."""
    pa = libs["pa"]
    fields = [("timeMs", pa.int64())] + [
        (k, pa.string()) for k in BASE_COLUMNS[1:]
    ]
    fields.extend(
        (k, pa.float64() if k in rules.TOP[:6] else pa.int64()) for k in METRICS
    )
    schema = pa.schema(fields)

    def projected():
        for r in rows:
            metrics = r.pop("metrics", {})
            yield (
                dict(zip(BASE_COLUMNS, records.flat(r, False), strict=True))
                | metrics
            )

    def tables():
        for part in itertools.batched(projected(), 1024):
            yield pa.Table.from_pylist(part, schema=schema)

    if method == "parquet":
        with libs["pq"].ParquetWriter(
            path, schema, compression="zstd", compression_level=1
        ) as writer:
            for table in tables():
                writer.write_table(table)
    elif method == "feather":
        ipc = libs["ipc"]
        options = ipc.IpcWriteOptions(
            compression=pa.Codec("zstd", compression_level=1), use_threads=False
        )
        with ipc.new_file(str(path), schema, options=options) as writer:
            for table in tables():
                writer.write_table(table)
    elif method == "duckdb":
        with closing(duck_open(libs["duck"], path, False)) as db:
            db.execute("BEGIN")
            for i, table in enumerate(tables()):
                db.register("chunk", table)
                action = (
                    "INSERT INTO history" if i else "CREATE TABLE history AS"
                )
                db.execute(action + " SELECT * FROM chunk")
                db.unregister("chunk")
            db.execute("COMMIT")
            db.execute("CHECKPOINT")


def convert(
    method: str, libs: dict, src: records.Archive, sid: str, folder: Path
) -> tuple:
    """Close the deliverable, then separately measure an extra sync barrier."""
    before = ticks()
    if method in PRODUCT:
        path = src.export({"sid": sid}, PRODUCT[method])
    else:
        path = folder / method
        rows = src.read(sid)
        if method == "json":
            with path.open("xb") as f:
                f.write(b"[")
                for i, r in enumerate(rows):
                    if i:
                        f.write(b",")
                    f.write(records.orjson.dumps(r))
                f.write(b"]")
        else:
            columnar(method, libs, path, rows)
    wall, cpu = elapsed(before)
    before = ticks()
    with path.open("rb") as f:
        os.fsync(f.fileno())
    storage.sync(path.parent)
    sync, sync_cpu = elapsed(before)
    return (
        path,
        None,
        {
            "wallMs": wall,
            "cpuMs": cpu,
            "extraSyncMs": sync,
            "extraSyncCpuMs": sync_cpu,
        },
    )


def unflatten(
    values: list, csv_row: bool = False, expanded: bool = False
) -> dict:
    """Recover the same logical object from Monitor's flat export fields."""
    row = dict(zip(BASE_COLUMNS, values[: len(BASE_COLUMNS)], strict=True))
    if csv_row:
        row["timeMs"] = int(row["timeMs"])
        for k in ("device", "name", "source", "kind"):
            row[k] = row[k].removeprefix("'")
    row.update(records.orjson.loads(row.pop("payload")))
    if expanded and row["kind"] == "sample":
        cells = values[len(BASE_COLUMNS) :]
        if csv_row:
            cells = [records.orjson.loads(v) if v else None for v in cells]
        row["metrics"] = dict(zip(METRICS, cells, strict=True))
    return row


@contextmanager
def decoded(path: Path, method: str):
    with path.open("rb") as raw:
        if method.endswith(".zst"):
            with (
                records.zstandard.ZstdDecompressor().stream_reader(
                    raw, read_across_frames=True
                ) as z,
                io.BufferedReader(z) as f,
            ):
                yield f
        elif method.endswith(".gz"):
            with gzip.GzipFile(fileobj=raw) as f:
                yield f
        else:
            yield raw


def csv_rows(
    method: str, path: Path, sample_only: bool = False
) -> Iterator[list]:
    csv.field_size_limit(32 << 20)

    def parse(stream):
        with io.TextIOWrapper(stream, encoding="utf-8-sig", newline="") as f:
            reader = csv.reader(f)
            next(reader)
            yield from reader

    if method == "export.csv.zip":
        with zipfile.ZipFile(path) as zipped:
            for name in ("sample",) if sample_only else records.TABLES:
                with zipped.open(name + ".csv") as f:
                    yield from parse(f)
    else:
        with decoded(path, method) as f:
            yield from parse(f)


def binary_rows(method: str, libs: dict, path: Path) -> Iterator[dict]:
    binary = libs["binary"]
    with decoded(path, method) as f:
        if method.startswith("msgpack"):
            yield from binary.Unpacker(f, raw=False)
        else:
            decoder = binary.CBORDecoder(f)
            while f.peek(1):
                yield decoder.decode()


def column_rows(
    method: str, libs: dict, path: Path, project=False
) -> Iterator[dict]:
    columns = ["timeMs", "device", "kind", "cpuPct"] if project else None
    if method == "duckdb":
        with closing(duck_open(libs["duck"], path, True)) as db:
            cur = db.execute("SELECT * FROM history")
            keys = [c[0] for c in cur.description]
            while rows := cur.fetchmany(512):
                for row in rows:
                    yield dict(zip(keys, row, strict=True))
    elif method == "parquet":
        with libs["pq"].ParquetFile(path) as f:
            for batch in f.iter_batches(
                1024, columns=columns, use_threads=False
            ):
                yield from batch.to_pylist()
    else:
        options = libs["ipc"].IpcReadOptions(use_threads=False)
        with path.open("rb") as f:
            reader = libs["ipc"].open_file(f, options=options)
            for i in range(reader.num_record_batches):
                batch = reader.get_batch(i)
                if project:
                    batch = batch.select(columns)
                yield from batch.to_pylist()


def read_rows(method, libs, result, target) -> Iterator[dict]:
    if target:
        yield from target.read(result)
    elif method in ("sqlite.wal", "sqlite.wide", "export.sqlite"):
        with closing(sqlite3.connect(result)) as db:
            for table in records.TABLES:
                for values in db.execute(
                    f"SELECT * FROM {table} ORDER BY rowid"
                ):
                    yield unflatten(values, expanded=method == "sqlite.wide")
    elif "csv" in method:
        for values in csv_rows(method, result):
            yield unflatten(values, True, ".wide" in method)
    elif method == "json":
        yield from records.orjson.loads(result.read_bytes())
    elif method in COLUMNAR:
        for row in column_rows(method, libs, result):
            restored = unflatten([row[k] for k in BASE_COLUMNS])
            if row["kind"] == "sample":
                restored["metrics"] = {k: row[k] for k in METRICS}
            yield restored
    elif method.startswith(("msgpack", "cbor")):
        yield from binary_rows(method, libs, result)
    else:
        with decoded(result, method) as f:
            for line in f:
                yield records.orjson.loads(line)


def query(method, libs, result, target, start: int) -> tuple:
    """One device over the last minute. Reopen even when the OS cache is warm."""
    if method in ("sqlite.wal", "sqlite.wide", "export.sqlite", "duckdb"):
        if method == "duckdb":
            conn = duck_open(libs["duck"], result, True)
            expr = "cpuPct"
            table = "history WHERE kind='sample' AND"
        else:
            conn = sqlite3.connect(result)
            expr = (
                "cpuPct"
                if method == "sqlite.wide"
                else "json_extract(payload,'$.metrics.cpuPct')"
            )
            table = "sample WHERE"
        with closing(conn) as db:
            return db.execute(
                f"SELECT count(*),sum({expr}) FROM {table} device=? AND timeMs>=?",
                ("local", start),
            ).fetchone()
    if "csv" in method:
        pts = (
            float(r[6])
            for r in csv_rows(method, result, True)
            if r[4] == "sample" and r[1] == "local" and int(r[0]) >= start
        )
    elif method in COLUMNAR:
        pts = (
            r["cpuPct"]
            for r in column_rows(method, libs, result, True)
            if r["kind"] == "sample"
            and r["device"] == "local"
            and r["timeMs"] >= start
        )
    else:
        rows = (
            target.read(result, device="local", start=start)
            if target
            else read_rows(method, libs, result, target)
        )
        pts = (
            r["metrics"]["cpuPct"]
            for r in rows
            if r["kind"] == "sample"
            and r["device"] == "local"
            and r["timeMs"] >= start
        )
    values = list(pts)
    return len(values), math.fsum(values)


def single(method: str, root: Path, folder: Path, seconds: int) -> dict:
    """Measure one method per process, separating import, write, read and query."""
    before = ticks()
    libs = prepare(method)
    imports = elapsed(before)[0]
    src = archive(root)
    sid = src.catalog()[0]["id"]
    baseline = peak()
    previous = written()
    action = direct if method in DIRECT else convert
    result, target, stats = action(method, libs, src, sid, folder)
    io_bytes = written() - previous
    peak_write = peak()
    try:
        logical, allocated = size(target.root.iterdir() if target else [result])
        before = ticks()
        count = sum(1 for _ in read_rows(method, libs, result, target))
        read_wall, read_cpu = elapsed(before)
        durations = []
        start = (seconds - 60) * 1000
        for _ in range(QUERY_COUNT):
            before = ticks()
            hits, total = query(method, libs, result, target, start)
            durations.append(elapsed(before)[0])
        peak_all = peak()
        checked = digest(read_rows(method, libs, result, target))
        return stats | {
            "importMs": imports,
            "bytes": logical,
            "allocatedBytes": allocated,
            "writeIoBytes": io_bytes,
            "baselineKiB": baseline,
            "writePeakKiB": peak_write,
            "peakKiB": peak_all,
            "scanMs": read_wall,
            "scanCpuMs": read_cpu,
            "windowMs": statistics.median(durations),
            "rows": count,
            "hits": hits,
            "total": total,
            "check": checked,
        }
    finally:
        if method in PRODUCT:
            src.release(result)


def run(args: argparse.Namespace) -> dict:
    """Run in randomized serial order, retaining every measured repetition."""
    dependencies = [
        "zstandard",
        "orjson",
        "msgpack",
        "cbor2",
        "pyarrow",
        "duckdb",
        "numpy",
    ]
    report = {
        "app": "monitor-go",
        "python": platform.python_version(),
        "sqlite": sqlite3.sqlite_version,
        "arch": platform.machine(),
        "versions": {},
        "seconds": args.seconds,
        "rounds": args.rounds,
        "windowSeconds": 60,
        "batchMs": BATCH_MS,
        "sampleFields": len(METRICS),
        "memorySource": "Linux VmHWM",
        "readCache": "warm",
        "orderSeed": 420,
        "queriesPerRound": QUERY_COUNT,
        "cases": {},
    }
    for pkg in dependencies:
        try:
            report["versions"][pkg] = importlib.metadata.version(pkg)
        except importlib.metadata.PackageNotFoundError:
            pass
    rng = random.Random(420)
    for scenario in args.scenarios:
        with tempfile.TemporaryDirectory(dir=args.temp) as temp:
            root = Path(temp)
            case = source(root, scenario, args.seconds)
            sid = case.pop("session")
            reference = archive(root)
            hits, total = query(
                "monitor", {}, sid, reference, (args.seconds - 60) * 1000
            )
            case.update(hits=hits, cpuSum=total, measurements=[])
            report["cases"][scenario] = case
            for trial in range(args.rounds):
                order = list(args.methods)
                rng.shuffle(order)
                for method in order:
                    with tempfile.TemporaryDirectory(dir=root) as f:
                        proc = subprocess.run(
                            [
                                sys.executable,
                                "-B",
                                __file__,
                                "--child",
                                method,
                                str(root),
                                f,
                                str(args.seconds),
                            ],
                            check=True,
                            text=True,
                            stdout=subprocess.PIPE,
                            timeout=180,
                        )
                    data = json.loads(proc.stdout)
                    if (
                        data.pop("check") != case["expected"]
                        or data.pop("rows")
                        != sum(case["expected"]["counts"].values())
                        or data.pop("hits") != hits
                        or not math.isclose(
                            data.pop("total"), total, rel_tol=1e-12
                        )
                    ):
                        raise ValueError(
                            f"Round trip mismatch in {scenario} {method}"
                        )
                    row = {"method": method, "round": trial + 1}
                    row.update(
                        {
                            k: round(v, 4) if type(v) is float else v
                            for k, v in data.items()
                        }
                    )
                    case["measurements"].append(row)
                    print(
                        scenario,
                        trial + 1,
                        method,
                        row["bytes"],
                        row["wallMs"],
                        file=sys.stderr,
                        flush=True,
                    )
    return report


def main() -> None:
    """Print a measurement report only if every child validated its result."""
    if sys.argv[1:2] == ["--child"]:
        _, _, method, root, folder, seconds = sys.argv
        print(
            json.dumps(single(method, Path(root), Path(folder), int(seconds)))
        )
        return
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--scenarios", choices=SCENARIOS, nargs="+", default=SCENARIOS
    )
    parser.add_argument(
        "--methods", choices=METHODS, nargs="+", default=METHODS
    )
    parser.add_argument("--temp", type=Path)
    parser.add_argument("--seconds", type=int, default=600)
    parser.add_argument("--rounds", type=int, default=5)
    args = parser.parse_args()
    if args.seconds < 60 or args.seconds % 5 or args.rounds < 1:
        parser.error("Use at least one round and a multiple of 5 seconds >= 60")
    print(json.dumps(run(args), indent=2))


if __name__ == "__main__":
    main()
