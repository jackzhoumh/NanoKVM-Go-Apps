"""Compare three sealed exports without printing identifiers or readings."""

from __future__ import annotations

import csv
import gzip
import io
import json
import sqlite3
import zipfile
from collections import Counter
from contextlib import closing
from pathlib import Path

TABLES = ("inventory", "sample", "process", "event", "schema")
COLUMNS = ("timeMs", "device", "name", "source", "kind", "payload")


def _key(row):
    return json.dumps(row, sort_keys=True, separators=(",", ":"))


def _decode(values, excel=False):
    def unescape(text):
        if (
            excel
            and len(text) > 1
            and text[0] == "'"
            and text[1] in ("=", "-", "+", "@", "'", "\t", "\r")
        ):
            return text[1:]
        return text

    row = dict(zip(COLUMNS, values[:6], strict=True))
    payload = json.loads(row.pop("payload"))
    row["timeMs"] = int(row["timeMs"])
    for key in ("device", "name", "source", "kind"):
        row[key] = unescape(row[key])
    if row.keys() & payload.keys():
        raise ValueError("duplicate fields")
    return _key(row | payload)


def compare(jsonl: Path, csv_zip: Path, database: Path) -> dict:
    """Validate each row including duplicates, then emit counts by source."""
    expected = Counter()
    samples = {}
    with gzip.open(jsonl) as stream:
        for line in stream:
            row = json.loads(line)
            expected[_key(row)] += 1
            if row["kind"] != "sample":
                continue
            source = row["source"]
            if source not in ("local", "browser"):
                raise ValueError("unplanned source")
            counts = samples.setdefault(
                source, {"count": 0, "valid": 0, "gaps": 0, "missed": 0}
            )
            counts["count"] += 1
            fields = ("ramPct",) if source == "local" else ("cores",)
            if row["quality"] == "ok" and all(
                row["metrics"].get(k) is not None for k in fields
            ):
                counts["valid"] += 1
            counts["gaps"] += int(row.get("gapBefore", False))
            counts["missed"] = max(counts["missed"], row["missedSamples"])
    with (
        zipfile.ZipFile(csv_zip) as archive,
        closing(
            sqlite3.connect(database.resolve().as_uri() + "?mode=ro", uri=True)
        ) as db,
    ):
        db.execute("PRAGMA trusted_schema=OFF")
        rows = Counter()
        records = Counter()
        for table in TABLES:
            with archive.open(table + ".csv") as file:
                reader = csv.reader(
                    io.TextIOWrapper(file, encoding="utf-8-sig", newline="")
                )
                if next(reader)[:6] != list(COLUMNS):
                    raise ValueError("columns")
                rows.update(_decode(r, True) for r in reader)
            records.update(
                _decode(r) for r in db.execute("SELECT * FROM " + table)
            )
    if not samples or expected != rows or expected != records:
        raise ValueError("inconsistent exports")
    return {
        "records": sum(expected.values()),
        "samples": samples,
        "consistent": True,
    }
