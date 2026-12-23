"""One durable SQLite family, with replies committed atomically with actions."""

from __future__ import annotations

import base64
import hashlib
import json
import os
import secrets
import sqlite3
import time
from contextlib import closing
from copy import deepcopy
from pathlib import Path

from shared import cleanup, quota, storage

from . import core, games, home, life, motion, rules, snapshots, theme
from .rules import Invalid, require


class Conflict(ValueError):
    """A stale snapshot or request key reused with new content."""


def _match(actual, expected):
    if type(actual) is not type(expected) or actual != expected:
        raise Conflict("家园已更新，请刷新")


def _encode(value):
    return json.dumps(
        value,
        sort_keys=True,
        ensure_ascii=False,
        separators=(",", ":"),
        allow_nan=False,
    ).encode("utf-8")


def _new_db():
    with closing(sqlite3.connect(":memory:")) as db:
        db.executescript("""
            CREATE TABLE family (
                slot INTEGER PRIMARY KEY CHECK (slot = 1),
                body BLOB NOT NULL
            );
            CREATE TABLE receipts (
                seq INTEGER PRIMARY KEY, rid TEXT UNIQUE NOT NULL,
                digest TEXT NOT NULL, result BLOB NOT NULL
            );
            PRAGMA user_version = 1;
        """)
        return db.serialize()


def _installation() -> str:
    """Local-only binding for automation grants, invalidated on replacement."""
    entry = (Path(__file__).resolve().parents[1] / "main.py").stat()
    return hashlib.sha256(
        f"{entry.st_dev}/{entry.st_ino}/{entry.st_ctime_ns}".encode()
    ).hexdigest()


class Board:
    """All public operations run in one executor, with no cross-thread cursor."""

    def __init__(
        self,
        data: Path,
        history: Path,
        extra=None,
        *,
        clock=time.time,
        memory_key: bytes | None = None,
    ):
        self.data = data.resolve(strict=True)
        self.folder = history.resolve(strict=True)
        self.file = self.folder / "home.sqlite"
        self.settings = self.data / "settings.json"
        if clock is time.time:
            anchor = time.time() - time.monotonic()
            self.clock = lambda: anchor + time.monotonic()
        else:
            self.clock = clock
        self.memory_key = memory_key
        self.budget = quota.Budget(self.data, self.folder, extra)
        self.budget.refresh(force=True)
        self.preferences = rules.DEFAULTS.copy()
        if os.path.lexists(self.settings):
            cleanup.private_file(self.settings, rules.MAX_CONFIG)
            self.preferences = rules.preferences(self.settings.read_bytes())
        self.provider = core.selected()
        self.staged = None
        self.theme_preview = None
        self.installation = _installation()
        self.reauthorize = False
        self.present = False
        self.data_error = False
        self._projection = None
        self.family = home.fresh()
        self.identity = None
        try:
            if self._exists():
                with closing(self._open()) as db:
                    row = db.execute("SELECT body FROM family").fetchone()
                    require(row, "家园存档缺失")
                    saved = json.loads(row[0])
                    home.check(saved)
                    for pet in saved["pets"].values():
                        if pet["provider"]:
                            require(
                                self.provider
                                and self.provider.name == pet["provider"]
                            )
                    if db.execute(
                        "SELECT 1 FROM sqlite_master WHERE type='table' AND name='authorization'"
                    ).fetchone():
                        marker = db.execute(
                            "SELECT scope FROM authorization"
                        ).fetchall()
                        self.reauthorize = marker != [(self.installation,)]
                    else:
                        self.reauthorize = True
                    self.family = saved
                self.identity = self._identity()
        except (
            OSError,
            ValueError,
            TypeError,
            KeyError,
            AttributeError,
            sqlite3.Error,
            RecursionError,
            IndexError,
        ):
            self.data_error = True
            self.budget.event("error")
        self.budget.event("start")

    @property
    def background(self) -> bool:
        """Reports the current web retention policy."""
        return self.preferences["backgroundEnabled"]

    def _identity(self):
        st = self.file.lstat()
        return st.st_dev, st.st_ino

    def _exists(self):
        allowed = {self.file, self.folder / "home.sqlite-journal"}
        cleanup.check_tree(self.folder, allowed)
        for path in self.folder.iterdir():
            cleanup.private_file(path, quota.PRODUCT)
        if not self.file.exists():
            require(not any(self.folder.iterdir()), "家园存档缺失")
            return False
        return True

    def _open(self):
        db = sqlite3.connect(
            self.file.as_uri() + "?mode=rw", uri=True, timeout=1
        )
        try:
            db.execute("PRAGMA trusted_schema=OFF")
            db.execute("PRAGMA synchronous=FULL")
            db.execute("PRAGMA secure_delete=ON")
            db.execute("PRAGMA temp_store=MEMORY")
            db.execute("PRAGMA cache_size=-512")
            require(db.execute("PRAGMA user_version").fetchone()[0] == 1)
            require(db.execute("PRAGMA journal_mode").fetchone()[0] == "delete")
            return db
        except BaseException:
            db.close()
            raise

    def _save(self, draft, receipt=None, *, save_point=None):
        home.check(draft)
        raw = _encode(draft)
        require(len(raw) <= 512 * 1024, "家园存档过大")
        with quota.product_writer(self.folder):
            existed = self._exists()
            if existed != bool(self.identity) or (
                existed and self.identity != self._identity()
            ):
                raise Conflict("家园文件已变化")
            extra = len(save_point[1]) if save_point else 0
            require(extra <= 512 * 1024, "恢复点容量不足")
            reserve = 2 * quota.MIB + quota.allocation(
                self.folder, 3 * (len(raw) + extra)
            )
            self.budget.outputs.scan()
            self.budget.outputs.require(reserve)
            fs = os.statvfs(self.folder)
            require(
                fs.f_bavail * fs.f_frsize >= reserve + 256 * quota.MIB,
                "磁盘余量不足",
            )
            with closing(
                self._open() if existed else sqlite3.connect(":memory:")
            ) as db:
                if not existed:
                    db.deserialize(_new_db())
                with db:
                    db.execute("BEGIN IMMEDIATE")
                    if existed:
                        current = db.execute(
                            "SELECT body FROM family WHERE slot=1"
                        ).fetchone()
                        if not current or current[0] != _encode(self.family):
                            raise Conflict("家园文件已变化")
                    db.execute(
                        "CREATE TABLE IF NOT EXISTS authorization(scope TEXT NOT NULL)"
                    )
                    db.execute("DELETE FROM authorization")
                    db.execute(
                        "INSERT INTO authorization VALUES(?)",
                        (self.installation,),
                    )
                    if save_point:
                        db.execute(
                            "CREATE TABLE IF NOT EXISTS snapshots("
                            "name TEXT PRIMARY KEY, body BLOB NOT NULL)"
                        )
                        db.execute(
                            "REPLACE INTO snapshots VALUES (?,?)", save_point
                        )
                    db.execute("REPLACE INTO family VALUES (1, ?)", (raw,))
                    if receipt:
                        db.execute(
                            "INSERT INTO receipts(rid,digest,result) "
                            "VALUES (?,?,?)",
                            receipt,
                        )
                        db.execute(
                            "DELETE FROM receipts WHERE seq <= "
                            "(SELECT max(seq)-512 FROM receipts)"
                        )
                if not existed:
                    storage.write(self.file, db.serialize(), exclusive=True)
                    self.identity = self._identity()
            self.family = draft
            self.reauthorize = False
            try:
                self.budget.outputs.scan()
            except OSError:
                self.budget.event("error")

    def _lookup(self, key, digest):
        if not self.identity:
            return None
        if not self._exists() or self.identity != self._identity():
            raise Conflict("家园文件已变化")
        with closing(self._open()) as db:
            row = db.execute(
                "SELECT digest,result FROM receipts WHERE rid=?", (key,)
            ).fetchone()
        if row:
            _match(row[0], digest)
            return json.loads(row[1])
        return None

    def presence(self, active: bool, now: int) -> None:
        """Accounts for leaving and returning independently of server uptime."""
        if active == self.present:
            return
        if not active:
            self.staged = None
            self.theme_preview = None
        if self.identity and not self.data_error:
            draft = self._advance(now)
            if active:
                draft["awayUsed"] = 0
            if draft != self.family:
                try:
                    self._save(draft)
                except (OSError, ValueError, sqlite3.Error):
                    self.data_error = True
                    raise
        self.present = active

    def _advance(self, now, *, automate=True):
        draft = deepcopy(self.family)
        if self.reauthorize:
            for pet in draft["pets"].values():
                if "life" in pet:
                    pet["life"].update(enabled=[], limit=0, coinLimit=0, offline=False)
        # Settle existing pets first. Legacy profiles never owed care before
        # the library was introduced, so their first interval starts here.
        home.advance(
            draft, now, not self.present, self.provider, automate=automate
        )
        for uid, pet in draft["pets"].items():
            if not pet["provider"]:
                pet["state"] = self.provider.create(pet["kind"], uid)
                pet["provider"] = self.provider.name
            require(pet["provider"] == self.provider.name, "养成核心不匹配")
            life.ensure(pet)
        return draft

    def state(self) -> dict:
        """Projects a view without mutating the clock, inventory or receipts."""
        now = int(self.clock())
        # Reads never advance the persisted family. Reuse only the public
        # projection of this exact generation during the same clock tick.
        marker = (
            now,
            self.present,
            self.reauthorize,
            self.data_error,
            self.provider,
            self.family["revision"],
        )
        if (
            self._projection is None
            or self._projection[0] is not self.family
            or self._projection[1] != marker
        ):
            self._projection = (self.family, marker, self._project(now))
        data = self._projection[2]
        return (
            data
            | self.preferences
            | {
                "storage": self.budget.snapshot(),
                "core": self.provider.name if self.provider else None,
                "dataError": self.data_error,
                "memoryAvailable": self.memory_key is not None,
                "clockWarning": data["last"] > now,
            }
        )

    def _project(self, now):
        data = (
            deepcopy(self.family)
            if self.data_error
            else self._advance(now, automate=False)
        )
        for pet in data["pets"].values():
            if pet["state"]:
                pet["activity"] = life.describe(pet, now)
                pet["pose"], pet["activity"]["reason"] = (
                    motion.decision(data, pet, now)
                    if pet is data["pets"].get(data["current"])
                    else (0, "")
                )
            pet["memoryCount"] = len(pet.pop("memories"))
            pet["policy"] = rules.effective(data, pet)
        data["game"] = games.view(data["game"], now)
        return data

    def tick(self) -> bool:
        """Commit at most one visible time boundary, separate from UI reads."""
        now = int(self.clock())
        last = self.family["last"]
        if (
            self.data_error
            or not self.present
            or not self.identity
            or now // life.CARE_PERIOD <= last // life.CARE_PERIOD
        ):
            return False
        draft = self._advance(now)
        draft["revision"] += 1
        self._save(draft)
        return True

    def _runtime(self, cmd):
        key = rules.identifier(cmd.get("requestId"))
        field, enabled = cmd.get("field"), cmd.get("enabled")
        require(field in rules.RUNTIME and type(enabled) is bool)
        if self.preferences["runRevision"] == key:
            _match(self.preferences[field], enabled)
            return self.preferences.copy()
        _match(cmd.get("runRevision"), self.preferences["runRevision"])
        values = self.preferences | {field: enabled, "runRevision": key}
        raw = _encode(values)
        if os.path.lexists(self.settings):
            cleanup.private_file(self.settings, rules.MAX_CONFIG)
        with self.budget.write(len(raw)):
            storage.write(self.settings, raw)
        self.preferences = values
        self.budget.event("settings")
        return values.copy()

    def _vault(self):
        require(self.memory_key is not None, "记忆未启用")
        try:
            from cryptography.hazmat.primitives.ciphers.aead import AESGCM
        except ImportError:
            raise Invalid("请先检查加密依赖") from None
        return AESGCM(self.memory_key)

    def memories(self, uid: str) -> list[str]:
        """Returns only one selected pet's explicitly requested memories."""
        _match(uid, self.family["current"])
        require(uid)
        vault = self._vault()
        values = []
        for item in self.family["pets"][uid]["memories"]:
            raw = base64.b64decode(item, validate=True)
            values.append(
                vault.decrypt(raw[:12], raw[12:], uid.encode()).decode()
            )
        return values

    def _remember(self, family, op, args):
        uid = family["current"]
        require(uid)
        records = family["pets"][uid]["memories"]
        if op == "deleteMemory":
            index = args.get("index")
            require(args.get("confirm") is True)
            require(type(index) is int and index in range(len(records)))
            del records[index]
            return "已删除记忆"
        if op == "clearMemory":
            require(args.get("confirm") is True)
            records.clear()
            return "已清空本宠记忆"
        text = args.get("text")
        require(
            isinstance(text, str)
            and text.isprintable()
            and 1 <= len(text.strip()) <= 120,
            "记忆限一百二十字",
        )
        nonce = secrets.token_bytes(12)
        cipher = self._vault().encrypt(
            nonce, text.strip().encode(), uid.encode()
        )
        record = base64.b64encode(nonce + cipher).decode()
        if "index" in args:
            index = args["index"]
            require(type(index) is int and index in range(len(records)))
            records[index] = record
        else:
            require(len(records) < 24, "记忆已满，请先整理")
            records.append(record)
        return "已保存记忆"

    def _snapshot(self, name):
        require(
            name in ("manual", "rollback") and self.identity, "没有可用备份"
        )
        require(self._exists() and self._identity() == self.identity)
        with closing(self._open()) as db:
            if not db.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name='snapshots'"
            ).fetchone():
                raise Invalid("没有可用备份")
            row = db.execute(
                "SELECT body FROM snapshots WHERE name=?", (name,)
            ).fetchone()
        require(row, "没有可用备份")
        return row[0]

    def _transfer(self, cmd):
        op = cmd["op"]
        _match(cmd.get("generation"), self.family["generation"])
        _match(cmd.get("revision"), self.family["revision"])
        _match(cmd.get("petId"), self.family["current"])
        args = cmd.get("args", {})
        require(isinstance(args, dict))
        if op == "cancelImport":
            self.staged = None
            return {"result": "已取消导入"}
        if op == "export":
            exported = snapshots.portable(
                self._advance(int(self.clock()), automate=False)
            )
            require(len(_encode(exported)) <= snapshots.LIMIT, "备份过大")
            return exported
        if op == "previewImport":
            self.staged = None
            local = "text" not in args
            if local:
                raw = self._snapshot(args.get("slot", "manual"))
            else:
                require(isinstance(args["text"], str))
                raw = args["text"].encode()
            data = snapshots.decode(raw, local=local)
            ident = secrets.token_hex(16)
            preview = dict(
                id=ident,
                digest=hashlib.sha256(raw).hexdigest(),
                current=len(self.family["pets"]),
                incoming=len(data["pets"]),
                memories=sum(len(p["memories"]) for p in data["pets"].values()),
            )
            self.staged = (
                preview,
                self.family["generation"],
                self.family["revision"],
                data,
                time.monotonic() + 120,
            )
            return preview
        require(args.get("confirm") is True, "请确认操作")
        key = rules.identifier(cmd.get("requestId"))
        now = int(self.clock())
        if op == "backup":
            draft = self._advance(now)
            point = ("manual", _encode(draft))
            msg = "已保存本机备份"
        else:
            require(self.staged, "请重新预览")
            preview, generation, revision, data, expires = self.staged
            _match(generation, self.family["generation"])
            _match(revision, self.family["revision"])
            _match(preview["id"], args.get("id"))
            _match(preview["digest"], args.get("digest"))
            require(time.monotonic() < expires, "预览已过期")
            draft = snapshots.switch(data, now)
            point = ("rollback", _encode(self._advance(now, automate=False)))
            msg = "已恢复家园"
        draft["revision"] = self.family["revision"] + 1
        reply = dict(
            result=msg,
            generation=draft["generation"],
            revision=draft["revision"],
        )
        self._save(
            draft,
            (key, hashlib.sha256(_encode(cmd)).hexdigest(), _encode(reply)),
            save_point=point,
        )
        self.staged = None
        return reply

    def command(self, cmd: dict, device: bool = False, grant=None) -> dict:
        """Checks identity and revision before any durable state change."""
        require(type(cmd) is dict and isinstance(cmd.get("op"), str))
        op = cmd["op"]
        if op == "state":
            return self.state()
        if op == "storage":
            return self.budget.refresh()
        if op == "clearLogs":
            require(cmd.get("confirm") is True)
            return self.budget.clear()
        if op == "runtime":
            return self._runtime(cmd)
        require(not self.data_error, "存档异常，已保护原文件")
        if op in snapshots.OPS:
            if op in ("backup", "commitImport"):
                _match(cmd.get("generation"), self.family["generation"])
                key = rules.identifier(cmd.get("requestId"))
                old = self._lookup(
                    key, hashlib.sha256(_encode(cmd)).hexdigest()
                )
                if old:
                    return old
            return self._transfer(cmd)
        if op == "memories":
            return {"items": self.memories(cmd.get("petId"))}
        if op == "previewTheme":
            require(not device and self.present and self.family["current"])
            self.theme_preview = None
            for field, key in (
                ("generation", "generation"), ("revision", "revision"),
                ("petId", "current"),
            ):
                _match(cmd.get(field), self.family[key])
            args = cmd.get("args")
            require(type(args) is dict)
            pack, digest = theme.parse(args.get("text"))
            ref = secrets.token_hex(16)
            self.theme_preview = (
                ref, digest, self.family, time.monotonic() + 120
            )
            return {"pack": pack, "ref": ref, "digest": digest}
        key = rules.identifier(cmd.get("requestId"))
        _match(cmd.get("generation"), self.family["generation"])
        digest = hashlib.sha256(_encode(cmd)).hexdigest()
        old = self._lookup(key, digest)
        if old:
            return old
        _match(cmd.get("revision"), self.family["revision"])
        _match(cmd.get("petId"), self.family["current"])
        args = cmd.get("args", {})
        require(type(args) is dict)
        now = int(self.clock())
        draft = self._advance(now)
        if op == "applyTheme":
            require(not device and self.present and args.get("confirm") is True)
            require(self.theme_preview, "请先预览资源包")
            ref, expected, family, deadline = self.theme_preview
            require(
                args.get("ref") == ref and self.family is family
                and time.monotonic() < deadline,
                "资源包预览已失效",
            )
            pack, actual = theme.parse(args.get("text"))
            require(actual == expected, "资源包已变更")
            draft["theme"] = pack
            note = "已应用像素资源包"
        elif op == "removeTheme":
            require(args.get("confirm") is True and "theme" in draft)
            del draft["theme"]
            note = "已恢复内置主题"
        elif op == "journalEntry":
            require(grant is not None and grant() and self.present, "日记未授权")
            pet = draft["pets"][draft["current"]]
            data = life.ensure(pet)
            require(data["localPrompt"] == "journal" and now >= draft["last"])
            day = now // life.DAY
            if day <= data["journalDay"]:
                return {"saved": False}
            detail = life.describe(pet, now)
            summary = (
                f"日记 · {time.strftime('%m-%d', time.localtime(now))} "
                f"{detail['season']}季 {detail['weather']} · {detail['stage']} "
                f"今日任务 {detail['task']}/3 · 旅行 {data['returned']} 次 "
                f"徽章 {len(pet['medals'])} 枚"
            )
            self._remember(draft, "remember", {"text": summary})
            data["journalDay"] = day
            require(grant(), "日记授权已撤销")
            note = "已加密保存当日日记"
        elif op == "modelResult":
            # Only the service can supply a live authorization callback.
            require(grant is not None and grant(), "本次授权已撤销")
            if args.get("memory"):
                self._remember(draft, "remember", {"text": args["memory"]})
            action = args.get("action")
            applied = action and life.propose(draft, now, self.provider, action)
            if not applied and not args.get("memory"):
                return {"applied": False}
            note = "陪伴照料 " + rules.ACTIONS[action] if applied else "已保存偏好"
        elif op in ("remember", "clearMemory", "deleteMemory"):
            note = self._remember(draft, op, args)
        else:
            note = home.apply(
                draft, op, args, max(now, draft["last"]), self.provider,
                device=device,
            )
        draft["revision"] += 1
        reply = {
            "requestId": key,
            "generation": draft["generation"],
            "revision": draft["revision"],
            "result": note,
        }
        if op == "modelResult":
            reply["applied"] = bool(applied)
            require(grant(), "本次授权已撤销")
        draft["events"] = (
            [
                {
                    "revision": draft["revision"],
                    "petId": draft["current"],
                    "op": op,
                    "at": now,
                    "note": note,
                    "source": "touch" if device else "web",
                }
            ]
            + draft["events"]
        )[:8]
        self._save(draft, (key, digest, _encode(reply)))
        self.theme_preview = None
        self.budget.event("saved")
        return reply
