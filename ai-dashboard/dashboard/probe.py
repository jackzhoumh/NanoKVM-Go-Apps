"""Service-identity subprocess test, isolated from the touch import path."""

import importlib.util
import json
import re
import subprocess
import sys
import sysconfig
import tempfile
from contextlib import closing
from pathlib import Path

from shared import dependencies

PROVIDERS = {
    "tornado": ("tornado", "python3-tornado"),
    "cryptography": ("cryptography", "python3-cryptography"),
}
SYSTEM_PACKAGES = {
    "ip": "iproute2",
    "ca": "ca-certificates",
    "sqlite": "libsqlite3-0",
}
IP = Path("/usr/sbin/ip")
_LIB = Path("/usr/lib") / (sysconfig.get_config_var("MULTIARCH") or "")
STATIC_INPUTS = (
    Path(__file__).with_name("web.py").resolve(),
    IP,
    Path("/etc/ssl/certs"),
    Path("/etc/ssl/certs/ca-certificates.crt"),
    Path("/usr/lib/ssl/cert.pem"),
    _LIB / "libsqlite3.so.0",
    _LIB / "libssl.so.3",
    _LIB / "libcrypto.so.3",
)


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


def _ip() -> str:
    """Exercise the same JSON address query as the real HTTPS listener."""
    if not IP.exists():
        raise FileNotFoundError
    if IP.resolve() not in (
        Path("/usr/sbin/ip"),
        Path("/usr/bin/ip"),
        Path("/sbin/ip"),
        Path("/bin/ip"),
    ):
        raise ValueError

    def run(*args: str) -> bytes:
        return subprocess.run(
            [str(IP), *args],
            check=True,
            capture_output=True,
            timeout=3,
        ).stdout

    links = json.loads(run("-j", "-4", "addr", "show", "up"))
    if not isinstance(links, list) or any(
        not isinstance(item, dict)
        or not isinstance(item.get("ifname"), str)
        or not isinstance(item.get("addr_info"), list)
        for item in links
    ):
        raise ValueError
    # A device with no active address still has a usable tool.
    match = re.search(rb"iproute2-([0-9.]{1,32})", run("-Version"))
    return match[1].decode("ascii") if match else "unknown"


def _authorities() -> str:
    """Check local trust anchors without DNS or a network handshake."""
    import ssl

    context = ssl.create_default_context()
    if not context.check_hostname or context.verify_mode != ssl.CERT_REQUIRED:
        raise ValueError
    if not context.cert_store_stats()["x509_ca"]:
        paths = ssl.get_default_verify_paths()
        if not paths.cafile and not paths.capath:
            raise FileNotFoundError
        # OpenSSL normally loads a hashed CA directory lazily.
        if paths.capath:
            for path in Path(paths.capath).glob("????????.0"):
                if re.fullmatch(r"[a-f0-9]{8}\.0", path.name):
                    context.load_verify_locations(cafile=str(path))
                    if context.cert_store_stats()["x509_ca"]:
                        break
        if not context.cert_store_stats()["x509_ca"]:
            raise ValueError
    return "unknown"


def _sqlite() -> str:
    """Verify file commits, rollback and readback using an isolated database."""
    stdlib = Path(sysconfig.get_path("stdlib")).resolve()
    for name in ("sqlite3", "_sqlite3"):
        spec = importlib.util.find_spec(name)
        if spec is None:
            raise ModuleNotFoundError
        if spec.has_location and not Path(spec.origin).resolve().is_relative_to(
            stdlib
        ):
            raise ValueError

    import sqlite3

    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "probe.sqlite"
        with closing(sqlite3.connect(path, timeout=1)) as db:
            db.execute("PRAGMA trusted_schema=OFF")
            journal = db.execute("PRAGMA journal_mode=DELETE").fetchone()
            if journal != ("delete",):
                raise ValueError
            db.execute("PRAGMA synchronous=FULL")
            db.execute("BEGIN IMMEDIATE")
            db.execute("CREATE TABLE sample(value INTEGER PRIMARY KEY)")
            db.execute("INSERT INTO sample VALUES (1)")
            db.commit()
            db.execute("BEGIN IMMEDIATE")
            db.execute("DELETE FROM sample")
            db.rollback()
        with closing(
            sqlite3.connect(path.as_uri() + "?mode=ro", uri=True, timeout=1)
        ) as db:
            db.execute("PRAGMA trusted_schema=OFF")
            value = db.execute(
                "SELECT value,unixepoch(0,'unixepoch') FROM sample"
            ).fetchall()
            integrity = db.execute("PRAGMA quick_check").fetchall()
            if value != [(1, 0)] or integrity != [("ok",)]:
                raise ValueError
    return sqlite3.sqlite_version


def _system(installed: dict) -> dict:
    """Report system capabilities separately from approved APT additions."""
    result = {}
    for name, check in (("ip", _ip), ("ca", _authorities), ("sqlite", _sqlite)):
        try:
            installed[name] = {"origin": "system", "version": check()}
            result[name] = "verified"
        except (FileNotFoundError, ModuleNotFoundError):
            result[name] = "missing"
        except Exception:  # noqa: BLE001 - never emit tool or library output
            result[name] = "broken"
    return result


def _paced_relay(binary: Path) -> None:
    """Check the relay inside startup.run_child's supervised process group.

    The group is regularly stopped, including this waiting interpreter.
    Bound CPU use in the relay itself. The supervisor separately kills an
    unresponsive group after 45 seconds of admitted execution.
    """
    import resource

    with subprocess.Popen(
        [binary, "--check"],
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    ) as child:
        try:
            limits = resource.prlimit(child.pid, resource.RLIMIT_CPU)
            bounded = tuple(
                8 if n == resource.RLIM_INFINITY else min(8, n) for n in limits
            )
            resource.prlimit(child.pid, resource.RLIMIT_CPU, bounded)
            if child.wait():
                raise ValueError("relay check failed")
        except BaseException:
            if child.poll() is None:
                child.kill()
            raise


def _crypto_check() -> None:
    """Exercise the exact cryptographic bindings with disposable material."""
    import secrets

    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    from cryptography.hazmat.primitives.hashes import SHA1
    from cryptography.hazmat.primitives.twofactor.totp import TOTP

    key = secrets.token_bytes(32)
    cipher = AESGCM(key)
    nonce = secrets.token_bytes(12)
    cipher.decrypt(nonce, cipher.encrypt(nonce, b"ok", b""), b"")
    otp = TOTP(key, 6, SHA1(), 30)
    otp.verify(otp.generate(1), 1)


async def required(control, root: Path, session) -> None:
    """Check providers once in the service and observe the actual Go child.

    The normal listener creates the TLS identity and Tornado application.
    A manual full check still runs in a separately supervised interpreter.
    """
    import asyncio

    from shared import selftest, startup

    checks = selftest.Checks(session, control.board.budget, "dashboard", root)
    installed = await asyncio.to_thread(dependencies.inventory, PROVIDERS)
    missing = sorted(PROVIDERS.keys() - installed.keys())
    problem = "missing" if missing else ""
    if any("problem" in entry for entry in installed.values()):
        problem = "shadow"
    session.items.update(web="checking", relay="checking")
    session.web_ok = not problem
    session.mark("providers")
    session.web_checked.set()
    report = dependencies.runtime() | dict(
        installed=installed, missing=missing, problem=problem, system={}
    )
    if problem:
        session.items.update(web="failed", relay="failed")
    else:

        def signature():
            return selftest.identity(
                root,
                "dashboard",
                ("network.py", "probe.py", "info.py", *STATIC_INPUTS),
                (*PROVIDERS, "sqlite3", "_sqlite3", "_ssl"),
            )

        await asyncio.to_thread(checks.load)
        stamp = await asyncio.to_thread(signature)
        row = checks.old.get("web")
        cached = row.get("value") if isinstance(row, dict) else None
        hit = (
            isinstance(cached, dict)
            and row.get("identity") == stamp
            and cached.get("problem") == ""
            and cached.get("system")
            == dict.fromkeys(SYSTEM_PACKAGES, "verified")
            and isinstance(cached.get("installed"), dict)
        )
        session.mark("inventory")
        await session.wait_for(session.web_imported)
        if session.items.get("relay") != "verified":
            report["problem"] = "broken"
        elif hit:
            report = cached
            checks.rows["web"] = row
        else:

            def exercise():
                _crypto_check()
                return _system(installed)

            session.reasons["web"] = "changed" if row else "new"
            try:
                report["system"] = await startup.paced(session, exercise)
                if stamp != await asyncio.to_thread(signature):
                    report["problem"] = "changed"
                elif all(v == "verified" for v in report["system"].values()):
                    checks.rows["web"] = {"identity": stamp, "value": report}
                else:
                    report["problem"] = "system"
            except Exception:
                report["problem"] = "broken"
        session.items["web"] = (
            "failed" if report["problem"] else "cached" if hit else "verified"
        )
        await asyncio.to_thread(checks.commit)
    session.report = control.report = report
    control.diagnostic("setup", report["problem"])


def _snapshot(part: str = "all") -> dict:
    if part == "relay":
        from .components import binaries

        _paced_relay(binaries()[part])
        return {"problem": ""}
    snap = dependencies.runtime()
    installed = dependencies.inventory(PROVIDERS)
    missing = sorted(set(PROVIDERS) - installed.keys())
    system = _system(installed)
    problem = "missing" if missing else ""
    if any("problem" in entry for entry in installed.values()):
        problem = "shadow"
    try:
        if not problem:
            import tornado.web
            import tornado.websocket

            from . import info, network

            with tempfile.TemporaryDirectory() as tmp:
                network.tls(Path(tmp), [info.LOOPBACK])
            tornado.web.Application([])
            _crypto_check()
            from .components import binaries

            for exe in binaries().values() if part == "all" else ():
                subprocess.run(
                    [exe, "--check"], check=True, timeout=8, capture_output=True
                )
    except Exception:  # noqa: BLE001 - sanitize failures at the process boundary
        problem = "broken"
    if not problem and any(v != "verified" for v in system.values()):
        problem = "system"
    return snap | {
        "problem": problem,
        "installed": installed,
        "missing": missing,
        "system": system,
    }


if __name__ == "__main__":
    print(json.dumps(_snapshot()))
