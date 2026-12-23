"""Service-identity subprocess test, isolated from the touch import path."""

import json
import subprocess
import sys
import tempfile
from pathlib import Path

from shared import dependencies

PROVIDERS = {
    "tornado": ("tornado", "python3-tornado"),
    "cryptography": ("cryptography", "python3-cryptography"),
}


def inspect() -> dict:
    """Runs a fresh probe. Unloadable code must not be treated as absence."""
    try:
        raw = subprocess.run(
            [sys.executable, "-B", "-s", "-m", "dashboard.probe"],
            cwd=Path(__file__).resolve().parents[1],
            check=True,
            capture_output=True,
            timeout=20,
        )
        return json.loads(raw.stdout)
    except (OSError, subprocess.SubprocessError, ValueError):
        return {"problem": "broken", "missing": [], "installed": {}}


def _snapshot(part="all") -> dict:
    if part == "relay":
        from .components import binaries

        subprocess.run(
            [binaries()[part], "--check"],
            check=True,
            timeout=8,
            capture_output=True,
        )
        return {"problem": ""}
    snap = dependencies.runtime()
    installed = dependencies.inventory(PROVIDERS)
    missing = sorted(set(PROVIDERS) - installed.keys())
    problem = "missing" if missing else ""
    if any("problem" in entry for entry in installed.values()):
        problem = "shadow"
    try:
        if not problem:
            import secrets
            import sqlite3

            import tornado.web
            import tornado.websocket
            from cryptography.hazmat.primitives.ciphers.aead import AESGCM
            from cryptography.hazmat.primitives.hashes import SHA1
            from cryptography.hazmat.primitives.twofactor.totp import TOTP

            from . import info, network

            with tempfile.TemporaryDirectory() as tmp:
                network.tls(Path(tmp), [info.LOOPBACK])
            tornado.web.Application([])
            key = secrets.token_bytes(32)
            cipher = AESGCM(key)
            nonce = secrets.token_bytes(12)
            cipher.decrypt(nonce, cipher.encrypt(nonce, b"ok", b""), b"")
            otp = TOTP(key, 6, SHA1(), 30)
            otp.verify(otp.generate(1), 1)
            db = sqlite3.connect(":memory:")
            db.execute("SELECT 1").fetchone()
            db.close()
            from .components import binaries

            for exe in binaries().values() if part == "all" else ():
                subprocess.run(
                    [exe, "--check"], check=True, timeout=8, capture_output=True
                )
    except Exception:  # noqa: BLE001 - sanitize failures at the process boundary
        problem = "broken"
    return snap | {
        "problem": problem,
        "installed": installed,
        "missing": missing,
    }


if __name__ == "__main__":
    print(json.dumps(_snapshot()))
