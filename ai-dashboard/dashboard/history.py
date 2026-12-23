"""Bounded SQLite aggregates. Only opaque references and counters are stored."""

from __future__ import annotations

import os
import sqlite3
from contextlib import closing
from pathlib import Path

from shared import cleanup, quota, storage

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
 priceVersion TEXT, requestRef TEXT PRIMARY KEY,groupRef TEXT,
 project TEXT,reason TEXT)"""
PAGE = 512
FIELDS = (
    "account",
    "vendor",
    "model",
    "project",
    "groupRef",
    "reason",
    "priceVersion",
)


def predicate(filters: dict) -> tuple[list, list]:
    """Validate a shared UTC range and return bound SQL predicates."""
    rules.require(isinstance(filters, dict))
    rules.require(
        filters.keys() <= {*FIELDS, "start", "end", "bucket", "breakdown"},
        "统计筛选项无效",
    )
    rules.require(
        filters.get("bucket", "hour") in ("hour", "day", "week", "month")
    )
    rules.require(filters.get("breakdown", "") in ("", "account", "model"))
    where, params = ["1"], []
    for key in FIELDS:
        value = filters.get(key, "")
        rules.require(isinstance(value, str) and len(value) <= 128)
        if value:
            where.append(key + "=?")
            params.append(value)
    for key, op in (("start", ">="), ("end", "<")):
        if key in filters:
            where.append("stamp" + op + "?")
            params.append(rules.number(filters[key], 0, 2**53))
    if "start" in filters and "end" in filters:
        rules.require(
            filters["start"] < filters["end"], "结束时间必须晚于开始时间"
        )
    return where, params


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
                cleanup.private_file(path, quota.PRODUCT)

    def recorded(self, ref: str) -> dict | None:
        """Read a legacy terminal row before recovering an interrupted call."""
        self._safe()
        if not self.path.exists():
            return None
        with closing(sqlite3.connect(self.path, timeout=1)) as db:
            db.row_factory = sqlite3.Row
            db.execute("PRAGMA trusted_schema=OFF")
            db.execute("PRAGMA query_only=ON")
            if "requestRef" not in _columns(db):
                return None
            row = db.execute(
                "SELECT * FROM calls WHERE requestRef=?", (ref,)
            ).fetchone()
            return dict(row) if row else None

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
                    actual = db.execute(
                        "SELECT "
                        + ",".join(COLUMNS)
                        + " FROM calls WHERE requestRef=?",
                        (row["requestRef"],),
                    ).fetchone()
                    rules.require(
                        actual == tuple(row.get(k) for k in COLUMNS),
                        "历史记录与待归档结果冲突",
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

    def watermark(self) -> int:
        """Freeze membership of an append-only generation without a read lock."""
        self._safe()
        if not self.path.exists():
            return 0
        with closing(sqlite3.connect(self.path, timeout=1)) as db:
            db.execute("PRAGMA trusted_schema=OFF")
            return db.execute(
                "SELECT ifnull(max(rowid),0) FROM calls"
            ).fetchone()[0]

    def rows(self, filters: dict, start: int, ceiling: int) -> list[dict]:
        """Read one bounded batch. Release the database before writing HTTPS."""
        where, params = predicate(filters)
        self._safe()
        if start >= ceiling:
            return []
        with closing(
            sqlite3.connect(
                self.path.as_uri() + "?mode=ro", uri=True, timeout=1
            )
        ) as db:
            db.row_factory = sqlite3.Row
            db.execute("PRAGMA trusted_schema=OFF")
            cols = _columns(db)
            if any(filters.get(k) and k not in cols for k in FIELDS):
                return []
            selected = [k for k in COLUMNS if k in cols and k != "project"]
            return [
                dict(row)
                for row in db.execute(
                    "SELECT rowid AS position,"
                    + ",".join(selected)
                    + " FROM calls WHERE rowid>? AND rowid<=? AND "
                    + " AND ".join(where)
                    + " ORDER BY rowid LIMIT ?",
                    (start, ceiling, *params, PAGE),
                )
            ]

    def query(
        self,
        filters: dict,
        permitted: list[str] | None,
        group_refs=None,
        expanded=(),
        *,
        ceiling: int | None = None,
        offset: int = 0,
        size: int = PAGE,
    ) -> dict:
        """Returns bounded UTC buckets and a filtered usage summary."""
        where, params = predicate(filters)
        self._safe()
        if not self.path.exists():
            return {"points": [], "summary": {}}
        width = {
            "hour": 3600,
            "day": 86400,
            "week": 604800,
            "month": 2678400,
        }.get(filters.get("bucket", "hour"))
        if ceiling is not None:
            where.append("rowid<=?")
            params.append(ceiling)
        if permitted is not None:
            if not permitted:
                return {"points": [], "summary": {}}
            where.append(
                "account IN (" + ",".join("?" for _ in permitted) + ")"
            )
            params.extend(permitted)
        metrics = """count(*) requests, sum(outcome='ok') successes,
        sum(attempts) attempts, avg(elapsed) latencyMs, avg(firstMs) firstMs,
        sum(input) input, sum(output) output, sum(cacheRead) cacheRead,
        sum(cacheWrite) cacheWrite, sum(reasoning) reasoning,
        sum(estimatedUsd) estimatedUsd, count(estimatedUsd) priced,
        count(*)-count(input+output) missing,
        avg(CASE WHEN firstMs<elapsed THEN output*1000.0/(elapsed-firstMs)
        END) tokensPerSecond"""
        with closing(
            sqlite3.connect(
                self.path.as_uri() + "?mode=ro", uri=True, timeout=1
            )
        ) as db:
            db.row_factory = sqlite3.Row
            db.execute("PRAGMA query_only=ON")
            db.execute("PRAGMA trusted_schema=OFF")
            db.execute("PRAGMA temp_store=MEMORY")
            cols = _columns(db)
            if any(filters.get(k) and k not in cols for k in COLUMNS[-3:]):
                return {"points": [], "summary": {}}
            if group_refs is not None:
                choices = []
                if group_refs and "groupRef" in cols:
                    choices.append(
                        "groupRef IN ("
                        + ",".join("?" for _ in group_refs)
                        + ")"
                    )
                    params.extend(group_refs)
                if expanded:
                    choices.append(
                        "account IN (" + ",".join("?" for _ in expanded) + ")"
                    )
                    params.extend(expanded)
                if not choices:
                    return {"points": [], "summary": {}}
                where.append("(" + " OR ".join(choices) + ")")
            tail = " FROM calls WHERE " + " AND ".join(where)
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
                + " GROUP BY bucket ORDER BY bucket DESC LIMIT ? OFFSET ?",
                (*periods, *params, size + 1, offset),
            )
            points = [dict(r) for r in rows]
            breakdown = []
            key = filters.get("breakdown")
            if key:
                rules.require(key in ("account", "model"))
                breakdown = [
                    dict(row)
                    for row in db.execute(
                        "SELECT "
                        + key
                        + " AS key, "
                        + metrics
                        + tail
                        + " GROUP BY "
                        + key
                        + " ORDER BY requests DESC, key LIMIT ? OFFSET ?",
                        (*params, size + 1, offset),
                    )
                ]
        return dict(
            summary=summary,
            points=points[:size][::-1],
            width=width,
            breakdown=breakdown[:size],
            more=max(len(points), len(breakdown)) > size,
        )
