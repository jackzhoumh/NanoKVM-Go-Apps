"""Bounded SQLite aggregates. Only opaque references and counters are stored."""

from __future__ import annotations

import os
import sqlite3
from contextlib import closing
from pathlib import Path

from shared import quota, storage

from . import rules

COLUMNS = (
    "stamp",
    "account",
    "vendor",
    "model",
    "outcome",
    "attempts",
    "elapsed",
    "firstMs",
    "input",
    "output",
    "cacheRead",
    "cacheWrite",
    "reasoning",
    "estimatedUsd",
    "priceVersion",
    "requestRef",
    "groupRef",
    "project",
    "reason",
)
CREATE = """CREATE TABLE IF NOT EXISTS calls(
 stamp INTEGER,account TEXT,vendor TEXT,model TEXT,outcome TEXT,
 attempts INTEGER,elapsed REAL,firstMs REAL,input INTEGER,output INTEGER,
 cacheRead INTEGER,cacheWrite INTEGER,reasoning INTEGER,estimatedUsd REAL,
 priceVersion TEXT, requestRef TEXT PRIMARY KEY,groupRef TEXT,project TEXT,reason TEXT)"""


def _columns(db):
    return {row[1] for row in db.execute("PRAGMA table_info(calls)")}


class History:
    """Serial, short transactions with bounded spill and no prompt storage."""

    def __init__(self, directory: Path, budget: quota.Budget):
        self.path = directory / "history.sqlite"
        self.journal = directory / "history.sqlite-journal"
        self.meter = budget.outputs
        self.meter.scan()

    def _safe(self):
        for path in (self.path, self.journal):
            if os.path.lexists(path):
                rules.cleanup.private_file(path, quota.PRODUCT)

    def add(self, row: dict) -> None:
        """Writes one finished request, reserving the rollback journal too."""
        with quota.product_writer(self.path.parent):
            self._safe()
            self.meter.require(256 << 10)
            if os.statvfs(self.path.parent).f_bavail * os.statvfs(
                self.path.parent
            ).f_frsize < (257 << 20):
                raise OSError("space")
            try:
                with closing(sqlite3.connect(self.path, timeout=1)) as db:
                    os.chmod(self.path, 0o600)
                    db.execute("PRAGMA trusted_schema=OFF")
                    db.execute("PRAGMA journal_mode=DELETE")
                    db.execute("PRAGMA synchronous=FULL")
                    db.execute("BEGIN IMMEDIATE")
                    db.execute(CREATE)
                    missing = set(COLUMNS[-3:]) - _columns(db)
                    for key in COLUMNS[-3:]:
                        if key in missing:
                            db.execute(
                                "ALTER TABLE calls ADD COLUMN " + key + " TEXT"
                            )
                    db.execute(
                        "INSERT OR IGNORE INTO calls ("
                        + ",".join(COLUMNS)
                        + ") VALUES ("
                        + ",".join("?" for _ in COLUMNS)
                        + ")",
                        tuple(row.get(k) for k in COLUMNS),
                    )
                    db.commit()
            finally:
                self.meter.update(self.path, self.journal)

    def clear(self) -> None:
        """Deletes only this application's explicitly confirmed history."""
        with quota.product_writer(self.path.parent):
            self._safe()
            self.path.unlink(missing_ok=True)
            self.journal.unlink(missing_ok=True)
            storage.sync(self.path.parent)
            self.meter.scan()

    def query(
        self, filters: dict, permitted: list[str] | None, group_refs=None
    ) -> dict:
        """Returns bounded UTC buckets and a filtered usage summary."""
        self._safe()
        if not self.path.exists():
            return {"points": [], "summary": {}}
        width = {
            "hour": 3600,
            "day": 86400,
            "week": 604800,
            "month": 2678400,
        }.get(filters.get("bucket", "hour"))
        rules.require(width, "统计周期无效")
        if filters.get("start") is not None and filters.get("end") is not None:
            rules.require(
                rules.number(filters["start"], 0, 2**53)
                < rules.number(filters["end"], 0, 2**53),
                "结束时间必须晚于开始时间",
            )
        params = []
        where = ["1"]
        if permitted is not None:
            if not permitted:
                return {"points": [], "summary": {}}
            where.append(
                "account IN (" + ",".join("?" for _ in permitted) + ")"
            )
            params.extend(permitted)
        if group_refs is not None:
            if not group_refs:
                return {"points": [], "summary": {}}
            where.append(
                "groupRef IN (" + ",".join("?" for _ in group_refs) + ")"
            )
            params.extend(group_refs)
        for key in (
            "account",
            "vendor",
            "model",
            "project",
            "groupRef",
            "reason",
            "priceVersion",
        ):
            if filters.get(key):
                rules.require(
                    isinstance(filters[key], str) and len(filters[key]) <= 128
                )
                where.append(key + "=?")
                params.append(filters[key])
        for key, op in (("start", ">="), ("end", "<")):
            if filters.get(key) is not None:
                where.append("stamp" + op + "?")
                params.append(rules.number(filters[key], 0, 2**53))
        tail = " FROM calls WHERE " + " AND ".join(where)
        metrics = """count(*) requests, sum(outcome='ok') successes,
        sum(attempts) attempts, avg(elapsed) latencyMs, avg(firstMs) firstMs,
        sum(input) input, sum(output) output, sum(cacheRead) cacheRead,
        sum(cacheWrite) cacheWrite, sum(reasoning) reasoning,
        sum(estimatedUsd) estimatedUsd, count(estimatedUsd) priced,
        count(*)-count(input) missing,
        avg(CASE WHEN firstMs<elapsed THEN output*1000.0/(elapsed-firstMs)
        END) tokensPerSecond"""
        with closing(sqlite3.connect(self.path, timeout=1)) as db:
            db.row_factory = sqlite3.Row
            db.execute("PRAGMA query_only=ON")
            db.execute("PRAGMA trusted_schema=OFF")
            db.execute("PRAGMA temp_store=MEMORY")
            cols = _columns(db)
            if (group_refs is not None and "groupRef" not in cols) or any(
                filters.get(k) and k not in cols for k in COLUMNS[-3:]
            ):
                return {"points": [], "summary": {}}
            summary = dict(
                db.execute("SELECT " + metrics + tail, params).fetchone()
            )
            group = "(stamp/?)*?"
            periods = (width, width)
            if filters.get("bucket") == "week":
                group = "((stamp+259200)/?)*?-259200"
            elif filters.get("bucket") == "month":
                group = "unixepoch(stamp,'unixepoch','start of month')"
                periods = ()
            rows = db.execute(
                "SELECT "
                + group
                + " bucket, "
                + metrics
                + tail
                + " GROUP BY bucket ORDER BY bucket DESC LIMIT 512",
                (*periods, *params),
            )
            points = list(reversed([dict(r) for r in rows]))
        return {"summary": summary, "points": points, "width": width}
