"""Device-local browser registrations. Only public keys leave the browser."""

import base64
import binascii
import os
from pathlib import Path
import re
import secrets
import time

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import ec, utils

from shared import cleanup, home, storage

from . import store
from .codec import Rejected, require


def identifier(value: str) -> str:
    """Accepts only opaque browser identifiers, never a supplied path."""
    require(isinstance(value, str) and re.fullmatch("[a-f0-9]{32}", value))
    return value


def label(value: str) -> str:
    """Validates browser labels before rendering in either approval UI."""
    require(isinstance(value, str) and 1 <= len(value.strip()) <= 32)
    require(value.isprintable(), "浏览器名称含控制字符")
    return value.strip()


def binary(value: str, size: int) -> bytes:
    require(isinstance(value, str) and len(value) <= 128)
    try:
        raw = base64.b64decode(value, validate=True)
    except (ValueError, binascii.Error):
        raise Rejected("凭据格式无效") from None
    require(len(raw) == size)
    return raw


def public_key(value: str) -> ec.EllipticCurvePublicKey:
    raw = binary(value, 65)
    require(raw[0] == 4)
    return ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), raw)


def verify(key: str, nonce: str, signature: str) -> None:
    """Verifies Web Crypto's fixed-width P-256 signature on one challenge."""
    raw = binary(signature, 64)
    der = utils.encode_dss_signature(
        int.from_bytes(raw[:32], "big"), int.from_bytes(raw[32:], "big")
    )
    try:
        public_key(key).verify(der, nonce.encode(), ec.ECDSA(hashes.SHA256()))
    except InvalidSignature:
        raise Rejected("重新登录验证失败") from None


class Registry:
    """Encrypted, individually removable registrations under program quota."""

    def __init__(self, vault: store.Store):
        self.vault = vault
        self.root = vault.budget.data / "pairings"
        self.policy = vault.budget.data / "login.enc"
        self.version = secrets.token_hex(12)

    def _directory(self) -> bool:
        if not os.path.lexists(self.root):
            return False
        home.check_data(self.root)
        return True

    def _read(self, path: Path) -> dict:
        cleanup.private_file(path, 4096)
        with os.fdopen(os.open(path, os.O_RDONLY | os.O_NOFOLLOW), "rb") as f:
            buf = f.read(4097)
        require(len(buf) <= 4096)
        return store.unseal(
            self.vault.key, ("login/1/" + path.name).encode(), buf
        )

    def _write(self, path: Path, record: dict) -> None:
        raw = store.seal(
            self.vault.key, ("login/1/" + path.name).encode(), record
        )
        with self.vault.budget.write(len(raw) + 4096):
            if path.parent == self.root and not self._directory():
                self.root.mkdir(mode=0o700)
            store.atomic(path, raw)
            require(self._read(path) == record)
        self.version = secrets.token_hex(12)

    def hours(self, value: int | None = None) -> int:
        """Loads or updates the device default. Existing sessions keep theirs."""
        if value is not None:
            require(type(value) is int and 1 <= value <= 48)
            self._write(self.policy, {"hours": value})
        if not os.path.lexists(self.policy):
            return 1
        hours = self._read(self.policy)["hours"]
        require(type(hours) is int and 1 <= hours <= 48)
        return hours

    def create(self, ident: str, key: str, name: str) -> dict:
        path = self.root / (identifier(ident) + ".enc")
        require(
            not self._directory() or not os.path.lexists(path), "浏览器已登记"
        )
        public_key(key)
        now = int(time.time())
        record = dict(
            id=ident, name=label(name), key=key, created=now, last=now
        )
        try:
            self._write(path, record)
        except (OSError, ValueError):
            if self._directory() and path.is_file() and not path.is_symlink():
                path.unlink()
                storage.sync(self.root)
            raise
        return record

    def get(self, ident: str) -> dict:
        path = self.root / (identifier(ident) + ".enc")
        require(self._directory() and os.path.lexists(path), "配对已撤销")
        record = self._read(path)
        require(
            record["id"] == ident and label(record["name"]) == record["name"]
        )
        return record

    def login(self, ident: str, nonce: str, signature: str) -> dict:
        record = self.get(ident)
        verify(record["key"], nonce, signature)
        record["last"] = int(time.time())
        # An exhausted quota must not lock out an existing registration.
        try:
            self._write(self.root / (ident + ".enc"), record)
        except OSError:
            require(self.get(ident)["key"] == record["key"])
        return record

    def rename(self, ident: str, name: str) -> None:
        record = self.get(ident)
        self._write(
            self.root / (ident + ".enc"), record | {"name": label(name)}
        )

    def _ids(self):
        if self._directory():
            for path in self.root.iterdir():
                if re.fullmatch("[a-f0-9]{32}[.]enc", path.name):
                    yield path.stem

    def page(self, offset: int) -> dict:
        """Reads only one page of records. No long-lived key in the response."""
        require(type(offset) is int and 0 <= offset <= 2**31)
        ids = sorted(self._ids())
        items = []
        for ident in ids[offset : offset + 8]:
            try:
                record = self.get(ident)
                items.append(
                    {k: record[k] for k in ("id", "name", "created", "last")}
                )
            except (OSError, KeyError, ValueError):
                items.append(dict(id=ident, name="记录损坏", damaged=True))
        return dict(
            items=items, total=len(ids), offset=offset, version=self.version
        )

    def remove(self, ident: str) -> None:
        """Deletes without allocating a replacement file, even at the quota."""
        targets = list(self._ids()) if ident == "all" else [identifier(ident)]
        if targets:
            require(self._directory())
            for item in targets:
                path = self.root / (item + ".enc")
                if os.path.lexists(path):
                    cleanup.private_file(path, 4096)
                    path.unlink()
            storage.sync(self.root)
        self.version = secrets.token_hex(12)
