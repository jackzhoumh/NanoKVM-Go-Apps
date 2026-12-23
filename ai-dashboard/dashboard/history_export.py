"""Session-bound, read-only CSV snapshots of retained local usage."""

from __future__ import annotations

import csv
import datetime as dt
import hmac
import io
import secrets

from . import history, rules

METRICS = (
    "requests",
    "successes",
    "attempts",
    "latencyMs",
    "firstMs",
    "tokensPerSecond",
    "input",
    "output",
    "cacheRead",
    "cacheWrite",
    "reasoning",
    "estimatedUsd",
    "priced",
    "missing",
)
SUMMARY = (
    "kind",
    "startUtc",
    "endUtc",
    "dimension",
    *METRICS,
    "successRate",
    "priceCoverage",
    "gapCount",
)
DETAIL = (
    "stampUtc",
    "requestRef",
    "account",
    "groupRef",
    "vendor",
    "model",
    "outcome",
    "reason",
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
)


def _stamp(seconds: int | None) -> str:
    if seconds is None:
        return ""
    return dt.datetime.fromtimestamp(seconds, dt.UTC).isoformat()


def _cell(value):
    # Quoting alone does not disable formulas in spreadsheet applications.
    if isinstance(value, str) and (
        value.lstrip().startswith(("=", "+", "-", "@"))
        or value.startswith(("\r", "\n", "\t"))
    ):
        return "'" + value
    return value


def _line(writer, fields, row):
    if fields is SUMMARY and row.get("requests"):
        row = row | {
            "priceCoverage": row["priced"] / row["requests"],
            "successRate": row["successes"] / row["requests"],
        }
    writer.writerow([_cell(row.get(k)) for k in fields])


def _boundary(start, unit, width):
    if unit != "month":
        return start + width
    first = dt.datetime.fromtimestamp(start, dt.UTC)
    return int((first + dt.timedelta(days=32)).replace(day=1).timestamp())


class Export:
    """One stream, one bound revision and one append-only SQLite generation."""

    def __init__(self, board, actor: str, cmd: dict):
        self.board = board
        self.actor = actor
        self.cmd = cmd
        self.position = 0
        self.done = False
        self.key = secrets.token_bytes(32)
        self.ref = None

    def check(self) -> None:
        """Fail closed on removal, reconfiguration or clearing history."""
        b = self.board
        if (
            self.cmd.get("revision") != b.config["revision"]
            or self.cmd.get("historyEpoch") != b.config["historyEpoch"]
            or b.uncertain
            or b.config["clearingHistory"]
        ):
            raise rules.Conflict("配置或历史已变化，请重新查询")

    def begin(self) -> dict | None:
        """Return the usual one-use challenge before disclosing details."""
        cmd = self.cmd
        rules.require(
            self.actor.startswith("web-")
            and cmd.keys()
            <= {
                "op",
                "kind",
                "filters",
                "revision",
                "historyEpoch",
                "challenge",
                "otp",
            }
            and cmd.get("op") == "historyExport"
            and cmd.get("kind") in ("summary", "details")
        )
        self.check()
        b = self.board
        self.filters = b.history_filters(cmd["filters"])
        for bound in ("start", "end"):
            if bound in self.filters:
                rules.number(self.filters[bound], 0, 253402300799)
        self.details = cmd["kind"] == "details"
        if self.details:
            if "challenge" not in cmd:
                return b._approval(cmd, self.actor, False)
        else:
            rules.require("challenge" not in cmd and "otp" not in cmd)
        self.ref = b.requested(self.actor, cmd)
        if self.details:
            b._approval(cmd, self.actor, False)
        self.ceiling = b.history.watermark()
        self.gaps = b.history_gaps(self.filters)
        return None

    def _alias(self, value):
        if not value:
            return ""
        return hmac.digest(self.key, value.encode(), "sha256").hex()[:20]

    def chunk(self) -> bytes:
        """Generate one block with no open SQLite cursor between sends."""
        self.check()
        buf = io.StringIO(newline="")
        writer = csv.writer(buf)
        if not self.position:
            buf.write("\ufeff")
            writer.writerow(DETAIL if self.details else SUMMARY)
        if self.details:
            rows = self.board.history.rows(
                self.filters, self.position, self.ceiling
            )
            for row in rows:
                for name in ("account", "requestRef", "groupRef"):
                    row[name] = self._alias(row.get(name))
                row["stampUtc"] = _stamp(row["stamp"])
                _line(writer, DETAIL, row)
            if rows:
                self.position = rows[-1]["position"]
            self.done = (
                len(rows) < history.PAGE or self.position >= self.ceiling
            )
        else:
            self._summary(writer)
        return buf.getvalue().encode()

    def _summary(self, writer):
        f = self.filters
        result = self.board.history.query(
            f, None, ceiling=self.ceiling, offset=self.position
        )
        if not self.position:
            row = dict(
                kind="total",
                startUtc=_stamp(f.get("start")),
                endUtc=_stamp(f.get("end")),
            )
            _line(writer, SUMMARY, row | result["summary"])
            for gap in self.gaps:
                _line(
                    writer,
                    SUMMARY,
                    dict(
                        kind="paused" if gap.get("paused") else "gap",
                        startUtc=_stamp(gap["start"]),
                        endUtc=_stamp(gap["end"]),
                        gapCount=gap.get("count"),
                    ),
                )
        unit = f.get("bucket", "hour")
        for point in reversed(result["points"]):
            start = point["bucket"]
            stop = _boundary(start, unit, result["width"])
            _line(
                writer,
                SUMMARY,
                point
                | dict(kind=unit, startUtc=_stamp(start), endUtc=_stamp(stop)),
            )
        for row in result.get("breakdown", []):
            kind = f["breakdown"]
            key = self._alias(row["key"]) if kind == "account" else row["key"]
            _line(writer, SUMMARY, row | dict(kind=kind, dimension=key))
        self.position += history.PAGE
        self.done = not result.get("more")
