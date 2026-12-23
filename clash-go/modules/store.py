"""Authenticated device snapshots and portable, authority-free exports."""

import base64
import copy
import hashlib
import os
import stat
import re
import secrets
import struct
from collections.abc import Iterator
from pathlib import Path

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from shared import cleanup, quota, storage

if __package__:
    from .codec import MAX_BODY, Rejected, decode, encode, require
else:
    # The self-contained root helper uses its own verified, flat modules.
    from codec import MAX_BODY, Rejected, decode, encode, require

atomic = storage.write


def seal(key: bytes, purpose: bytes, value: dict) -> bytes:
    """Wraps a fresh data key and authenticates the object identity."""
    raw = encode(value)
    require(len(raw) <= MAX_BODY, "配置总量过大")
    inner = AESGCM.generate_key(bit_length=256)
    a, b = secrets.token_bytes(12), secrets.token_bytes(12)
    return (
        a
        + AESGCM(key).encrypt(a, inner, purpose)
        + b
        + AESGCM(inner).encrypt(b, raw, purpose)
    )


def unseal(key: bytes, purpose: bytes, blob: bytes) -> dict:
    """Authenticates both layers before parsing. Refuses damaged snapshots."""
    require(88 <= len(blob) <= MAX_BODY + 88)
    try:
        inner = AESGCM(key).decrypt(blob[:12], blob[12:60], purpose)
        return decode(AESGCM(inner).decrypt(blob[60:72], blob[72:], purpose))
    except (InvalidTag, ValueError):
        raise Rejected("密钥不匹配或密文损坏") from None


def runtime(data: Path, key: bytes) -> dict:
    """Reads device-local switches independently of network authorizations."""
    path = data / "runtime.enc"
    if not path.exists() and not path.is_symlink():
        return {
            "autoStartEnabled": True,
            "backgroundEnabled": True,
            "runRevision": 0,
        }
    cleanup.private_file(path, 1024)
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, "rb") as src:
        meta = os.fstat(fd)
        require(
            stat.S_ISREG(meta.st_mode) and os.path.samestat(meta, path.lstat())
        )
        raw = src.read(1025)
    require(len(raw) <= 1024)
    prefs = unseal(key, b"runtime/1", raw)
    require(
        set(prefs) == {"autoStartEnabled", "backgroundEnabled", "runRevision"}
    )
    require(
        type(prefs["autoStartEnabled"]) is bool
        and type(prefs["backgroundEnabled"]) is bool
    )
    require(
        type(prefs["runRevision"]) is int and 0 < prefs["runRevision"] < 2**53
    )
    return prefs


def empty() -> dict:
    """Returns initial management-only settings with no permissions."""
    return {
        "schemaVersion": 2,
        "updates": {},
        "resources": [],
        "geo": {},
        "disabledRules": [],
        "media": {},
        "dav": {},
        "ipv6": False,
        "revision": 0,
        "mode": "rule",
        "sources": [],
        "selections": {},
        "scopes": {},
        "override": "",
        "manual": "",
        "checks": [],
        "fallback": None,
        "bootProfile": None,
        "features": [],
    }


CHUNK = 256 * 1024
MAX_DATA = 32 << 20


def blocks(path: Path, key: bytes, item: dict) -> Iterator[bytes]:
    """Yields authenticated object blocks and checks their total and digest."""
    digest = item["digest"]
    require(re.fullmatch("[a-f0-9]{64}", digest))
    require(not path.is_symlink() and not path.parent.is_symlink())
    aad = ("object/2/" + digest).encode()
    sha = hashlib.sha256()
    total = 0
    with path.open("rb") as stream:
        cipher = AESGCM(
            AESGCM(key).decrypt(stream.read(12), stream.read(48), aad)
        )
        while chunk := stream.read(4):
            require(len(chunk) == 4)
            size = struct.unpack("!I", chunk)[0]
            require(16 < size <= CHUNK + 16 and total < MAX_DATA)
            value = stream.read(size)
            require(len(value) == size)
            raw = cipher.decrypt(total.to_bytes(12, "big"), value, aad)
            sha.update(raw)
            total += len(raw)
            yield raw
    require(
        0 < total == item["bytes"] <= MAX_DATA and sha.hexdigest() == digest
    )


def _disable(source):
    source.update(enabled=False, interval=0)
    if "usageApi" in source:
        source["usageApi"] = dict(source["usageApi"], auto=False, review=True)


def _draft(state: dict) -> dict:
    """Retains user-authored input only, without scheduling or runtime grants."""
    result = empty()
    for field in (
        "mode",
        "ipv6",
        "override",
        "manual",
        "disabledRules",
        "fallback",
        "usageDisplayUnit",
    ):
        if field in state:
            result[field] = state[field]
    for source in state["sources"]:
        saved = {
            k: source[k]
            for k in (
                "sourceId",
                "name",
                "body",
                "url",
                "headers",
                "usageApi",
                "usageDisplayUnit",
                "edits",
                "override",
            )
            if k in source
        }
        saved["revision"] = 1
        _disable(saved)
        result["sources"].append(saved)
    for resource in state.get("resources", []):
        saved = {k: resource[k] for k in ("id", "kind", "url", "body")}
        result["resources"].append(dict(saved, interval=0))
    for name, item in state.get("geo", {}).items():
        if not item.get("public"):
            result["geo"][name] = dict(item, interval=0)
    if "profileClass" in state:
        result["profileClass"] = state["profileClass"]
    return result


def retained(data: Path, key: bytes) -> tuple[dict, dict[Path, str]]:
    """Checks the active revision and objects without opening a writable store."""
    require(len(key) == 32)
    pointer = data / "current.json"
    cleanup.private_file(pointer, 4096)
    rev = decode(pointer.read_bytes())["current"]
    require(type(rev) is int and rev > 0)
    name = f"{rev}.enc"
    path = data / "revisions" / name
    cleanup.private_file(path, MAX_BODY + 88)
    state = unseal(key, ("state/1/" + name).encode(), path.read_bytes())
    require(state["revision"] == rev and state["schemaVersion"] in (1, 2))
    draft = _draft(state)
    objects = {}
    for item in draft["geo"].values():
        digest = item["digest"]
        require(re.fullmatch("[a-f0-9]{64}", digest))
        blob = data / "objects" / (digest + ".enc")
        cleanup.private_file(blob, MAX_DATA + 65536)
        for _ in blocks(blob, key, item):
            pass
        with blob.open("rb") as stream:
            objects[blob] = hashlib.file_digest(stream, "sha256").hexdigest()
    return draft, objects


class Store:
    """Keeps one encrypted revision plus its immediate predecessor."""

    def __init__(self, directory: Path, key: bytes, *, extra=None):
        require(len(key) == 32, "设备密钥不可用")
        self.key = key
        self.budget = quota.Budget(directory, extra=extra)
        self.directory = self.budget.data / "revisions"
        if not self.directory.exists():
            with self.budget.write(4096):
                self.directory.mkdir(mode=0o700)
        self.pointer = self.budget.data / "current.json"
        self.cleanup_pending = False

    def _read(self, rev):
        require(type(rev) is int and rev > 0)
        filename = f"{rev}.enc"
        state = unseal(
            self.key,
            ("state/1/" + filename).encode(),
            (self.directory / filename).read_bytes(),
        )
        require(state["revision"] == rev and state["schemaVersion"] in (1, 2))
        return state

    def load(self) -> dict:
        """Reads the current state. Never initializes over a missing pointer."""
        if not self.pointer.exists():
            require(not any(self.directory.iterdir()), "活动指针丢失，需恢复")
            return empty()
        state = self._read(decode(self.pointer.read_bytes())["current"])
        prior = state.get("updates", {})
        require(type(prior) is dict)
        # Retire the installation schedule, including in the on-disk revision.
        # Unknown channels and paused or malformed schedules never opt in.
        reminder = {}
        seconds = prior.get("reminderSeconds", prior.get("interval"))
        if prior.get("paused") is True:
            reminder = {"paused": True}
        elif (set(prior) in ({"interval"}, {"reminderSeconds"})
              and type(seconds) is int and 3600 <= seconds <= 604800):
            reminder = {"reminderSeconds": seconds}
        state["updates"] = reminder
        if state["schemaVersion"] == 1:
            from .core import compile_state

            candidate = {
                **empty(),
                **state,
                "schemaVersion": 2,
                "revision": state["revision"] + 1,
                "bootProfile": None,
            }
            compile_state(candidate)
            self.save(candidate)
            return candidate
        if prior != reminder:
            state["revision"] += 1
            self.save(state)
        return state

    def revoke(self) -> None:
        """Clears device-specific grants before reading a retained installation."""
        (self.budget.data / "external.enc").unlink(missing_ok=True)
        state = self.load()
        for src in state["sources"]:
            _disable(src)
        for item in [
            *state.get("resources", []),
            *state.get("geo", {}).values(),
        ]:
            item["interval"] = 0
        state.update(
            scopes={},
            checks=[],
            bootProfile=None,
            selections={},
            features=[],
            updates={},
            media={},
            dav={},
            revision=state["revision"] + 1,
        )
        self.save(state, purge=True)

    def save_runtime(self, value: dict) -> None:
        """Persists only the independent device settings under the program quota."""
        raw = seal(self.key, b"runtime/1", value)
        with self.budget.write(len(raw)):
            atomic(self.budget.data / "runtime.enc", raw)
        require(runtime(self.budget.data, self.key) == value)

    def save(self, state: dict, purge: bool = False) -> None:
        """Commits the next revision after readback or restores its pointer."""
        raw = seal(self.key, f"state/1/{state['revision']}.enc".encode(), state)
        with self.budget.write(len(raw) + 8192):
            self._commit(state, purge, raw)

    def _commit(self, state, purge, raw):
        rev = state["revision"]
        old = self.pointer.read_bytes() if self.pointer.exists() else None
        require(rev == (decode(old)["current"] if old else 0) + 1, "修订冲突")
        filename = f"{rev}.enc"
        path = self.directory / filename
        try:
            atomic(path, raw)
            require(self._read(rev) == state)
            atomic(self.pointer, encode({"current": rev}))
        except Exception:
            if old:
                atomic(self.pointer, old)
            else:
                self.pointer.unlink(missing_ok=True)
            path.unlink(missing_ok=True)
            raise
        for p in self.directory.glob("*.enc"):
            if p.stem.isdecimal() and int(p.stem) < rev - (not purge):
                try:
                    p.unlink()
                except OSError:
                    self.cleanup_pending = True


def backup(state: dict, include: list[str], key: bytes) -> bytes:
    """Encrypts selected private sources and otherwise exports settings only."""
    require(set(include) <= {s["sourceId"] for s in state["sources"]})
    items = []
    for source in state["sources"]:
        item = {
            k: source[k]
            for k in ("name", "sourceId", "usageDisplayUnit")
            if k in source
        }
        if source["sourceId"] in include:
            item.update(
                {
                    k: source[k]
                    for k in ("body", "url", "headers", "edits", "override")
                    if k in source
                }
            )
            if "usageApi" in source:
                item["usageApi"] = dict(
                    source["usageApi"], auto=False, review=True
                )
        items.append(item)
    return seal(
        key,
        b"clash-go/export/1",
        {
            "schemaVersion": 2,
            "mode": state["mode"],
            "sources": items,
            "usageDisplayUnit": state.get("usageDisplayUnit", "auto"),
        },
    )


def restore(blob: bytes, key: bytes, revision: int) -> dict:
    """Creates a disabled, local draft without inherited authority."""
    from . import transfer, usage

    doc = unseal(key, b"clash-go/export/1", blob)
    require(doc["schemaVersion"] in (1, 2) and len(doc["sources"]) <= 16)
    state = empty()
    state.update(revision=revision, mode=doc["mode"])
    state["usageDisplayUnit"] = doc.get("usageDisplayUnit", "auto")
    require(state["usageDisplayUnit"] in usage.UNITS)
    for item in doc["sources"]:
        source = {
            k: copy.deepcopy(item[k])
            for k in (
                "name",
                "sourceId",
                "body",
                "url",
                "headers",
                "usageApi",
                "usageDisplayUnit",
                "edits",
                "override",
            )
            if k in item
        }
        source.setdefault("body", "")
        require(
            type(source["name"]) is str
            and source["name"].isprintable()
            and 0 < len(source["name"]) <= 60
            and type(source["body"]) is str
        )
        if "url" in source:
            transfer.endpoint(source["url"])
            transfer.headers(source.get("headers", {}))
        source["revision"] = 1
        _disable(source)
        if "usageApi" in source:
            usage.validate(source["usageApi"])
        state["sources"].append(source)
    usage.check_sources(state["sources"])
    return state


def unpack(value: str) -> bytes:
    """Decodes a bounded, strict Base64 field."""
    require(isinstance(value, str) and len(value) <= 2 * MAX_BODY)
    return base64.b64decode(value, validate=True)
