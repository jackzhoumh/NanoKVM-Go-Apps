"""Single writer for durable settings and independently retained roll data."""

from __future__ import annotations

import json
import os
import re
import secrets
import sqlite3
import time
from collections.abc import Iterator
from contextlib import ExitStack, contextmanager
from pathlib import Path

from shared import cleanup, quota, storage

from . import engine, rounds, rules


class Conflict(ValueError):
    """The client must refresh its snapshot before retrying."""


def _id() -> str:
    return secrets.token_hex(16)


def _check(value, expected) -> None:
    if value != expected:
        raise Conflict("骰桌已更新，请刷新后再试")


def _request(command: dict) -> str:
    key = command.get("requestId")
    rules.require(
        isinstance(key, str) and bool(re.fullmatch("[a-f0-9]{32}", key))
    )
    return key


class Board:
    """Serializes requests in one executor. No connection crosses threads."""

    def __init__(self, data: Path, history: Path, extra=None):
        self.data = data.resolve(strict=True)
        self.folder = history.resolve(strict=True)
        self.file = self.folder / "rolls.sqlite"
        self.settings = self.data / "settings.json"
        self.budget = quota.Budget(self.data, self.folder, extra)
        self.budget.refresh(force=True)
        self.revision = "0"
        self.background = False
        self.auto_start = False
        self.background_revision = "0"
        self.config = {"rule": rules.DEFAULT, "presets": []}
        self.generation = _id()
        self.latest = None
        self.table: rounds.Session | None = None
        if os.path.lexists(self.settings):
            cleanup.private_file(self.settings, rules.MAX_CONFIG)
            saved = rules.preferences(self.settings.read_bytes())
            self.config = saved["config"]
            self.revision = saved["revision"]
            self.background = saved["backgroundEnabled"]
            self.auto_start = saved["autoStartEnabled"]
            self.background_revision = saved["backgroundRevision"]
        if self._exists():
            with self._db() as db:
                self.generation = db.execute(
                    "SELECT generation FROM meta"
                ).fetchone()[0]
                row = db.execute(
                    "SELECT payload FROM rolls ORDER BY seq DESC LIMIT 1"
                ).fetchone()
                self.latest = json.loads(row[0]) if row else None
        self.budget.event("start")

    def _exists(self) -> bool:
        allowed = {"rolls.sqlite", "rolls.sqlite-journal"}
        present = set()
        for path in self.folder.iterdir():
            rules.require(path.name in allowed, "历史目录异常")
            cleanup.private_file(path, quota.PRODUCT)
            present.add(path.name)
        rules.require(not present or self.file.name in present, "历史文件缺失")
        return bool(present)

    @contextmanager
    def _db(self, *, create: bool = False) -> Iterator[sqlite3.Connection]:
        fresh = not self._exists()
        if fresh:
            rules.require(create, "历史文件缺失")
            # Publish the complete empty schema before the first transaction.
            # A power loss cannot expose an empty file as an installed board.
            db = sqlite3.connect(":memory:")
            try:
                db.execute("BEGIN IMMEDIATE")
                db.execute("CREATE TABLE meta(generation TEXT NOT NULL)")
                db.execute("INSERT INTO meta VALUES (?)", (self.generation,))
                db.execute(
                    "CREATE TABLE rolls(seq INTEGER PRIMARY KEY, rid TEXT UNIQUE, payload TEXT NOT NULL)"
                )
                db.commit()
                storage.write(self.file, db.serialize(), exclusive=True)
            finally:
                db.close()
        db = sqlite3.connect(self.file, timeout=1)
        try:
            db.execute("PRAGMA trusted_schema=OFF")
            db.execute("PRAGMA synchronous=FULL")
            db.execute("PRAGMA cache_size=-512")
            db.execute("PRAGMA temp_store=MEMORY")
            db.execute("PRAGMA journal_mode=DELETE")
            page = db.execute("PRAGMA page_size").fetchone()[0]
            db.execute(
                f"PRAGMA max_page_count={(quota.PRODUCT - 2 * quota.MIB) // page}"
            )
            with db:
                yield db
        except BaseException:
            db.rollback()
            raise
        finally:
            db.close()

    def _preferences(self) -> dict:
        return {
            "revision": self.revision,
            "config": self.config,
            "backgroundEnabled": self.background,
            "autoStartEnabled": self.auto_start,
            "backgroundRevision": self.background_revision,
        }

    def state(self) -> dict:
        """Returns a read-only snapshot suitable for both transports."""
        return self._preferences() | {
            "generation": self.generation,
            "latest": self.latest,
            "interactive": self.table.snapshot() if self.table else None,
            "storage": self.budget.snapshot(),
        }

    def _persist(self, **changes) -> None:
        raw = storage.encode(self._preferences() | changes)
        rules.require(len(raw) <= rules.MAX_CONFIG, "配置容量已满")
        with self.budget.write(len(raw)):
            storage.write(self.settings, raw)
        self.budget.event("settings")

    def _background(self, cmd: dict) -> dict:
        key = _request(cmd)
        enabled = cmd.get("enabled")
        rules.require(type(enabled) is bool)
        field = cmd.get("field", "backgroundEnabled")
        rules.require(field in ("backgroundEnabled", "autoStartEnabled"))
        if self.background_revision == key:
            _check(self._preferences()[field], enabled)
        else:
            _check(cmd.get("backgroundRevision"), self.background_revision)
            self._persist(backgroundRevision=key, **{field: enabled})
            self.background_revision = key
            if field == "backgroundEnabled":
                self.background = enabled
            else:
                self.auto_start = enabled
        return self.state()

    def _save(self, cmd: dict) -> dict:
        key = _request(cmd)
        config = rules.settings(cmd.get("config"))
        if self.revision == key:
            _check(self.config, config)
            return self.state()
        _check(cmd.get("revision"), self.revision)
        self._persist(revision=key, config=config)
        self.config = config
        self.revision = key
        return self.state()

    def _throw(
        self, cmd: dict, device: bool, session: rounds.Session | None = None
    ) -> dict:
        key = _request(cmd)
        _check(cmd.get("generation"), self.generation)
        with quota.product_writer(self.folder), ExitStack() as active:
            fresh = not self._exists()
            if not fresh:
                identity = self.file.lstat()
                db = active.enter_context(self._db())
                old = db.execute(
                    "SELECT payload FROM rolls WHERE rid=?", (key,)
                ).fetchone()
                if old:
                    return json.loads(old[0])
            _check(cmd.get("revision"), self.revision)
            if fresh and self.latest:
                raise Conflict("历史存储已变化")
            if session is not None:
                record = session.record()
            else:
                render = (
                    "device2d" if device else cmd.get("renderMode", "web2d")
                )
                rules.require(render in ("web2d", "web3d") or device)
                rule = self.config["rule"]
                record = engine.roll(rule) | rounds.provenance(rounds.SOURCE)
                record.update(
                    batchId=0,
                    interactionMode="normal",
                    renderMode=render,
                    configSnapshot=rule,
                    physicsEngine=None,
                    visualVariance=None,
                )
            record.update(roundId=key, timestamp=int(time.time()))
            raw = json.dumps(record, separators=(",", ":"))
            # Allow space for B-tree splits, rollback journal and directory.
            reserve = 2 * quota.MIB + quota.allocation(
                self.folder, len(raw) * 3
            )
            self.budget.outputs.scan()
            try:
                self.budget.outputs.require(reserve)
                info = os.statvfs(self.folder)
                if info.f_bavail * info.f_frsize < reserve + 256 * quota.MIB:
                    raise rules.Invalid("磁盘余量不足")
                if fresh:
                    db = active.enter_context(self._db(create=True))
                elif not self._exists() or not os.path.samestat(
                    identity, self.file.lstat()
                ):
                    raise Conflict("历史存储已变化")
                db.execute(
                    "INSERT INTO rolls(rid,payload) VALUES(?,?)", (key, raw)
                )
                # Commit and close before measuring the final allocation.
                active.close()
            except (OSError, sqlite3.Error):
                raise rules.Invalid("历史保存失败，请检查容量") from None
            finally:
                self.budget.outputs.scan()
        self.latest = record
        self.budget.event("saved")
        return record

    def cancel_table(self) -> None:
        """Cancels any unsettled interactive table session safely."""
        if self.table is not None:
            self.table.round.cancel()
            self.table = None

    def interactive(self, owner: object, cmd: dict) -> dict:
        """Serialize one authenticated socket's batch and settlement requests."""
        action = cmd.get("action")
        table = self.table
        if action == "disconnect":
            if table and table.owner is owner:
                table.round.cancel()
                self.table = None
            return {}
        if action == "begin":
            rules.require(table is None, "已有控制端在投掷")
            _check(cmd.get("generation"), self.generation)
            _check(cmd.get("revision"), self.revision)
            table = rounds.Session(owner, _id(), cmd.get("source"))
            self.table = table
            return {"roundId": table.key}
        rules.require(
            table is not None and table.owner is owner, "控制端已失效"
        )
        _check(cmd.get("roundId"), table.key)
        if action == "cancel":
            return self.interactive(owner, {"action": "disconnect"})
        rules.require(type(cmd.get("batch")) is int)
        _check(cmd.get("batch"), table.batch)
        if action == "add":
            return table.add(cmd)
        if action == "settle":
            return table.settle(cmd)
        rules.require(action == "finish")
        record = self._throw(
            dict(
                requestId=table.key,
                generation=self.generation,
                revision=self.revision,
            ),
            False,
            table,
        )
        self.table = None
        return {"roundId": record["roundId"], "total": record["total"]}

    def _visual(self, cmd: dict) -> dict:
        # A receipt can describe a presentation only. It cannot supply scores.
        _check(cmd.get("generation"), self.generation)
        _check(cmd.get("roundId"), (self.latest or {}).get("roundId"))
        status = cmd.get("status")
        rules.require(
            self.latest
            and self.latest.get("interactionMode", "normal") == "normal"
            and self.latest["renderMode"] == "web3d"
            and status in ("matched", "variance", "fallback")
        )
        if self.latest.get("presentation"):
            return {}
        updated = self.latest | {
            "presentation": status,
            "visualVariance": status == "variance",
            "physicsEngine": (
                None if status == "fallback" else "cannon-es 0.20.0"
            ),
        }
        with quota.product_writer(self.folder):
            self.budget.outputs.scan()
            self.budget.outputs.require(2 * quota.MIB)
            fs = os.statvfs(self.folder)
            rules.require(fs.f_bavail * fs.f_frsize >= 258 * quota.MIB)
            with self._db() as db:
                db.execute(
                    "UPDATE rolls SET payload=? WHERE rid=?",
                    (
                        json.dumps(updated, separators=(",", ":")),
                        updated["roundId"],
                    ),
                )
            self.latest = updated
            self.budget.outputs.scan()
        return {}

    def _history(self, cursor: int) -> dict:
        rules.require(type(cursor) is int and 0 <= cursor < 2**63)
        if not self._exists():
            return {"items": [], "next": 0}
        with self._db() as db:
            rows = db.execute(
                "SELECT seq,payload FROM rolls WHERE seq<? ORDER BY seq DESC LIMIT 11",
                (cursor or 2**63 - 1,),
            ).fetchall()
        return {
            "items": [json.loads(row[1]) for row in rows[:10]],
            "next": rows[9][0] if len(rows) > 10 else 0,
        }

    def _clear(self, cmd: dict) -> dict:
        rules.require(cmd.get("confirm") is True)
        _check(cmd.get("generation"), self.generation)
        _check(cmd.get("last"), (self.latest or {}).get("roundId"))
        with quota.product_writer(self.folder):
            if self._exists():
                # Recover any hot journal before unlinking the closed database.
                with self._db() as db:
                    db.execute("SELECT generation FROM meta").fetchone()
                rules.require(
                    set(self.folder.iterdir()) == {self.file}, "历史目录异常"
                )
                self.file.unlink()
                storage.sync(self.folder)
            self.latest = None
            self.generation = _id()
            self.budget.refresh(force=True)
            self.budget.event("deleted")
        return self.state()

    def command(self, cmd: dict, device: bool = False) -> dict:
        """Executes an allowlisted operation. Raises on conflicts or I/O."""
        rules.require(isinstance(cmd, dict))
        op = cmd.get("op")
        if op in ("roll", "config", "clearHistory"):
            rules.require(self.table is None, "请先结束同桌投掷")
        if op == "parse":
            return rules.parse(cmd.get("expression"))
        if op == "state":
            return self.state()
        if op == "config":
            return self._save(cmd)
        if op == "background":
            return self._background(cmd)
        if op == "roll":
            return self._throw(cmd, device)
        if op == "visual" and not device:
            return self._visual(cmd)
        if op == "history":
            return self._history(cmd.get("cursor", 0))
        if op == "clearHistory":
            return self._clear(cmd)
        if op == "storage":
            return self.budget.refresh()
        if op == "clearLogs":
            rules.require(cmd.get("confirm") is True)
            return self.budget.clear()
        raise rules.Invalid("不支持的操作")
