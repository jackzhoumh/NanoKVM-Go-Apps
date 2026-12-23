"""Recovery of the required call ledger and optional SQLite archive."""

from __future__ import annotations

import re
import sqlite3

from . import rules

COUNTERS = ("input", "output", "cacheRead", "cacheWrite", "reasoning")


def unsettled(board) -> list[dict]:
    """Return outstanding charges including retired groups, for admins only."""
    names = {g["id"]: name for name, g in board.config["groups"].items()}
    items = []
    for key, charge in board.state.get("charges", {}).items():
        if charge.get("unknown"):
            ref, period = key.split("/")
            items.append(
                dict(
                    groupRef=ref,
                    name=names.get(ref, ""),
                    period=period,
                    usedMicros=charge.get("used", 0),
                    unknownMicros=charge["unknown"],
                )
            )
    return sorted(items, key=lambda item: (item["period"], item["groupRef"]))


def reconcile(board, command: dict) -> None:
    """Consume the exact outstanding amount for the original UTC month."""
    ref = command.get("groupRef")
    if "name" in command and (command["name"] or not ref):
        group = board.config["groups"].get(command["name"])
        rules.require(group and ref in (None, group["id"]), "路由组已变化")
        ref = group["id"]
    rules.text(ref, re.compile("[0-9a-f]{16}"))
    period = rules.text(
        command["period"], re.compile("[0-9]{4}-(0[1-9]|1[0-2])")
    )
    key = ref + "/" + period
    entry = board.state.get("charges", {}).get(key)
    rules.require(
        entry
        and command.get("verified") is True
        and entry.get("unknown", 0) > 0
        and type(command.get("unknownMicros")) is int
        and command["unknownMicros"] == entry["unknown"],
        "请核对待结算金额",
    )
    amount = rules.number(command["actualMicros"], 0, 2**53 - 1)
    new = dict(used=entry.get("used", 0) + amount, unknown=0)
    charges = board.state["charges"] | {key: new}
    board._save("status.json", board.state | {"charges": charges})
    board.state["charges"] = charges


def mark_gap(state: dict, row: dict) -> None:
    """Retain bounded loss intervals without any request content."""
    state["gaps"] += 1
    stamp = row["stamp"]
    spans = state.get("gapIntervals", [])
    if spans and spans[-1]["end"] <= stamp <= spans[-1]["end"] + 1:
        prior = spans[-1]
        spans = [
            *spans[:-1],
            prior | dict(end=stamp + 1, count=prior["count"] + 1),
        ]
    else:
        spans = [*spans[-127:], dict(start=stamp, end=stamp + 1, count=1)]
    state["gapIntervals"] = spans


def flush(board) -> None:
    """Finish an already settled archive intent without redoing accounting."""
    row = board.state.get("archiveIntent")
    if not row:
        return
    clean = board.state.copy()
    del clean["archiveIntent"]
    if board.config["historyEnabled"] and row[
        "historyEpoch"
    ] == board.config.get("historyEpoch", 0):
        try:
            board.history.add(row)
        except (OSError, sqlite3.Error):
            # A failed acknowledgement can occur after the SQLite commit.
            try:
                present = board.history.recorded(row["requestRef"])
            except (OSError, sqlite3.Error):
                present = None
            if not present:
                mark_gap(clean, row)
            else:
                rules.require(
                    all(row.get(k) == v for k, v in present.items()),
                    "历史记录内容冲突",
                )
    board._save("status.json", clean)
    board.state = clean


def recover(board) -> None:
    """Recover on-device evidence only. Never send an inference request."""
    flush(board)
    for ref, row in list(board.state["active"].items()):
        # Older releases wrote history first. Recover only the same request.
        saved = (
            board.history.recorded(ref) if "historyEpoch" not in row else None
        )
        outcome = dict(outcome="unknown", attempts=1, elapsed=None)
        if saved:
            rules.require(
                all(
                    saved.get(k) == row.get(k)
                    for k in (
                        "account",
                        "stamp",
                        "vendor",
                        "groupRef",
                        "project",
                    )
                ),
                "历史记录归属不一致",
            )
            outcome.update(
                {
                    k: saved[k]
                    for k in (
                        "outcome",
                        "attempts",
                        "priceVersion",
                        "estimatedUsd",
                        "firstMs",
                        "elapsed",
                        "reason",
                    )
                    if k in saved
                }
            )
            outcome.update(
                actualModel=saved["model"],
                usage={
                    k: saved[k] for k in COUNTERS if saved.get(k) is not None
                },
                archived=True,
            )
        board.finish(ref, outcome)


def history_change(board, cfg: dict, clear: bool) -> None:
    """Invalidate in-flight archives across deletion and recording changes."""
    flush(board)
    cfg["historyEpoch"] = cfg.get("historyEpoch", 0) + 1
    now = int(board.clock())
    if not cfg["historyEnabled"]:
        # Store only the control transition, never requests sent while off.
        cfg["historyPauses"] = [*cfg["historyPauses"][-127:], [now, None]]
    elif cfg["historyPauses"] and cfg["historyPauses"][-1][1] is None:
        start = cfg["historyPauses"][-1][0]
        cfg["historyPauses"][-1] = [start, max(start + 1, now)]
    if clear:
        cfg["historyPauses"] = []
        # Make a deletion resumable. No calls are admitted during cleanup.
        board._commit(cfg | {"clearingHistory": True})
        complete_clear(board)
        return
    board._commit(cfg)


def complete_clear(board) -> None:
    """Resume an explicitly approved, durable history deletion."""
    board.history.clear()
    clean = board.state | {"gaps": 0, "gapIntervals": []}
    board._save("status.json", clean)
    board.state = clean
    board._commit(board.config | {"clearingHistory": False})
