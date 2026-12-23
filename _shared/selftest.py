"""Dependency-scoped, private startup cache and isolated probe dispatch."""

from __future__ import annotations

import asyncio
import hashlib
import importlib.util
import json
import os
import stat
import sys
from pathlib import Path

from . import dependencies, startup, storage

MAX_CACHE = 65536
WEB = ("tornado", "cryptography")
TOOLS = {"ssh", "adb", "fastfetch", "curl", "jq"}


def _stamp(path: Path | str) -> tuple:
    try:
        name = os.fspath(path)
        meta = os.lstat(name)
        if stat.S_ISLNK(meta.st_mode):
            path = Path(path)
            meta = path.stat()
            name = str(path.resolve())
        return (
            name,
            meta.st_dev,
            meta.st_ino,
            meta.st_mode,
            meta.st_size,
            meta.st_ctime_ns,
            meta.st_mtime_ns,
        )
    except FileNotFoundError:
        return (str(path), None)


def identity(root: Path, module: str, sources: tuple, providers: tuple) -> str:
    """Bind a probe to its code, interpreter and resolved provider files."""
    import importlib.metadata

    files = [
        Path(sys.executable),
        Path(__file__),
        Path(dependencies.__file__),
        Path(startup.__file__),
        Path("/etc/ld.so.cache"),
    ]
    files.extend(root / module / name for name in sources)
    versions = []
    for name in providers:
        if name in TOOLS:
            files.append(Path("/usr/bin") / name)
            if name not in ("curl", "jq"):
                continue
        key = "pycurl" if name == "curl" else name
        dist = {
            "yaml": "PyYAML",
            "audioop": "audioop-lts",
            "OpenSSL": "pyOpenSSL",
            "dns": "dnspython",
            "freetype": "freetype-py",
        }.get(key, key)
        try:
            meta = importlib.metadata.distribution(dist)
            versions.append((key, meta.version, str(meta.locate_file(""))))
        except importlib.metadata.PackageNotFoundError:
            versions.append((key, None))
        spec = importlib.util.find_spec(key)
        if spec and spec.origin and spec.has_location:
            source = Path(spec.origin)
            files.append(source)
            if spec.submodule_search_locations:
                for folder, dirs, leaves in os.walk(source.parent):
                    dirs[:] = sorted(d for d in dirs if d != "__pycache__")
                    files.extend(
                        os.path.join(folder, leaf)
                        for leaf in sorted(leaves)
                        if leaf.endswith((".py", ".so"))
                    )
            if name == "av":
                for folder in (
                    source.parent.parent / "av.libs",
                    Path("/usr/lib") / sys.implementation._multiarch,
                ):
                    prefixes = (
                        "libav", "libswresample", "libopus", "libmp3lame",
                        "libwavpack",
                    )
                    try:
                        libraries = os.listdir(folder)
                    except FileNotFoundError:
                        continue
                    files.extend(
                        folder / filename
                        for filename in sorted(libraries)
                        if filename.startswith(prefixes) and ".so" in filename
                    )
    # Inventory detects package changes even when a distributor leaves a
    # module's version unchanged. Only the digest is written to private data.
    h = hashlib.sha256()
    h.update(storage.encode(dependencies.runtime()))
    h.update(repr(versions).encode())
    for path in files:
        h.update(repr(_stamp(path)).encode())
    return h.hexdigest()


def _read(path: Path) -> dict:
    """Reject links, untrusted owners, oversize or partial snapshots."""
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    except FileNotFoundError:
        return {}
    with os.fdopen(fd, "rb") as stream:
        meta = os.fstat(fd)
        if (
            not stat.S_ISREG(meta.st_mode)
            or meta.st_nlink != 1
            or meta.st_uid != os.geteuid()
            or stat.S_IMODE(meta.st_mode) != 0o600
            or meta.st_size > MAX_CACHE
        ):
            raise OSError("untrusted cache")
        try:
            doc = json.loads(stream.read(MAX_CACHE + 1))
            if (
                isinstance(doc, dict)
                and doc.get("schema") == 1
                and isinstance(doc.get("items"), dict)
                and doc.get("digest") == _digest(doc["items"])
            ):
                return doc["items"]
        except (ValueError, RecursionError, TypeError):
            pass
    return {}


def _digest(items: dict) -> str:
    return hashlib.sha256(storage.encode(items)).hexdigest()


class Checks:
    """Build one new generation. Never publish a partly tested generation."""

    def __init__(self, session, budget, module: str, root: Path):
        self.session = session
        self.budget = budget
        self.module = module
        self.root = root
        self.path = budget.data / startup.CACHE
        self.rows = {}
        self.old = {}

    def load(self) -> None:
        """Load private static results, with no authority over live checks."""
        try:
            prior = _read(self.path)
            if not self.session.forced:
                self.old = prior
            elif prior:
                # Fail closed if a manual test is interrupted after invalidation.
                self.commit()
        except OSError:
            self.session.write_failed = True

    async def probe(self, key: str, sources: tuple, providers: tuple) -> dict:
        """Run a single static check or reuse a verified result."""
        return (await self.batch({key: (sources, providers)}))[key]

    async def batch(self, specs: dict, dynamic=()) -> dict:
        """Run the misses with one interpreter. Verify inputs before and after."""
        session = self.session
        if session.stop.is_set():
            raise InterruptedError("stopping")
        results = {}
        pending = {}
        signatures = {}

        def fingerprint(keys):
            for key in keys:
                if session.stop.is_set():
                    raise InterruptedError("stopping")
                spec = specs[key]
                if spec not in signatures:
                    signatures[spec] = identity(self.root, self.module, *spec)

        # One executor round trip per pass. Discard every stamp before
        # checking the inputs again after a probe has run.
        await asyncio.to_thread(fingerprint, specs)

        for key, spec in specs.items():
            session.items[key] = "checking"
            signature = signatures[spec]
            item = self.old.get(key)
            if (
                key not in dynamic
                and isinstance(item, dict)
                and item.get("identity") == signature
                and isinstance(item.get("value"), dict)
                and not item["value"].get("problem")
            ):
                self.rows[key] = item
                session.items[key] = "cached"
                results[key] = item["value"]
            else:
                pending[key] = signature
                session.reasons[key] = (
                    "manual"
                    if session.forced
                    else (
                        "live"
                        if key in dynamic
                        else "changed"
                        if item
                        else "new"
                    )
                )
        if not pending:
            return results
        command = [
            sys.executable,
            "-B",
            "-s",
            "-m",
            "shared.selftest",
            self.module,
            *pending,
        ]
        try:
            batch = await asyncio.to_thread(
                startup.run_child,
                command,
                self.root,
                session.stop,
                startup.unlimited,
                session.meter,
            )
            if batch.keys() != pending.keys():
                raise ValueError("incomplete check")
        except TimeoutError:
            session.items.update(dict.fromkeys(pending, "timeout"))
            raise
        except (OSError, ValueError, RuntimeError):
            batch = {}
        signatures.clear()
        if batch:
            await asyncio.to_thread(fingerprint, pending)
        for key, signature in pending.items():
            result = batch.get(key)
            if (
                not isinstance(result, dict)
                or "problem" not in result
                or signature != signatures[specs[key]]
            ):
                result = {"problem": "broken", "installed": {}, "missing": []}
            if result.get("problem"):
                optional = (
                    (self.module == "monitor" and key != "web")
                    or self.module == "modules"
                    and key in ("orjson", "ijson", "uvloop")
                )
                session.items[key] = (
                    "missing"
                    if optional and result["problem"] == "missing"
                    else "failed"
                )
            else:
                session.items[key] = "verified"
                if key not in dynamic:
                    self.rows[key] = {"identity": signature, "value": result}
            results[key] = result
        return results

    def commit(self) -> None:
        """Write only completed, bounded results and charge the temporary file."""
        if self.session.stop.is_set():
            return
        try:
            # Unselected capabilities keep their previous fingerprint. A
            # failed retest must never reinstate the old successful value.
            keep = {
                key: self.old[key]
                for key, status in self.session.items.items()
                if status == "deferred" and key in self.old
            }
            rows = keep | self.rows
            if _read(self.path) == rows:
                return
            raw = storage.encode(
                dict(schema=1, items=rows, digest=_digest(rows))
            )
            if len(raw) > MAX_CACHE:
                raise ValueError("cache limit")
            with self.budget.write(len(raw)):
                if self.session.stop.is_set():
                    return
                storage.write(self.path, raw)
        except (ValueError, OSError, RuntimeError):
            self.session.write_failed = True


async def inspect(control, module: str, root: Path, session) -> None:
    """Start web checks independently of the supplemental local inventory."""
    checks = Checks(session, control.board.budget, module, root)
    await asyncio.to_thread(checks.load)
    # Validate provider origin before attempting any imports. The normal
    # server must still build its own Tornado application and TLS identity.
    # Forced checks still exercise every provider in isolation.
    required = {
        "tornado": ("tornado", "python3-tornado"),
        "cryptography": ("cryptography", "python3-cryptography"),
    }
    inventory = await asyncio.to_thread(dependencies.inventory, required)
    ready = all(
        k in inventory and not inventory[k].get("problem") for k in required
    )
    if not session.forced:
        session.web_ok = ready
        session.web_checked.set()
    common = ("network.py", "probe.py", "info.py")
    specs = {}
    if session.forced or module == "dashboard":
        specs["web"] = (common, WEB)
    elif ready:
        # The real import and TLS binding exercise the production providers.
        # No temporary TLS application or certificate on routine launches.
        session.items["web"] = "checking"
    else:
        session.items["web"] = "failed"
    dynamic = ()
    if module == "monitor":
        from monitor import probe

        active = {agent.mode for agent in control.agents.values()}
        needed = {"ssh", "adb"} & active
        if "prometheus" in active:
            needed.add("prometheus_client")
        if (
            control.board.config["storeDataEnabled"]
            or control.board.archive.session
        ):
            needed.update(("orjson", "zstandard"))
        for name in (*probe.MODULES, *probe.TOOLS):
            if name in WEB:
                continue
            if session.forced or name in needed:
                specs[name] = (("probe.py",), (name,))
            else:
                session.items[name] = "deferred"
        dynamic = ("ssh",)
    elif module == "dashboard":
        from dashboard import components, probe

        specs["web"] = (
            common + getattr(probe, "STATIC_INPUTS", ()),
            (*WEB, "sqlite3", "_sqlite3", "_ssl"),
        )
        if session.forced:
            for key, binary in components.binaries().items():
                specs[key] = (("probe.py", "components.py", binary), ())
        else:
            session.items["relay"] = "checking"
    elif module == "dice":
        specs["dice"] = (("engine.py", "probe.py"), ("icepool",))
    elif module == "pet" and not session.forced:
        # Board has already loaded and validated the selected native library.
        session.items["care"] = (
            "verified" if control.board.provider else "failed"
        )
        session.reasons["care"] = "live"
    elif module == "pet":
        specs["care"] = (
            (
                "core.py",
                root / "assets/bin/epet-armv7.so",
                root / "native/epet-x86_64.so",
            ),
            (),
        )
    parts = await checks.batch(specs, dynamic=dynamic)
    if "web" not in specs:
        missing = sorted(required.keys() - inventory.keys())
        report = dict(
            installed=inventory,
            missing=missing,
            problem="" if ready else "missing" if missing else "shadow",
        )
        if ready:
            await session.wait_for(session.web_imported)
            if session.items["web"] != "verified":
                report["problem"] = "broken"
    else:
        report = dict(parts.pop("web"))
    if module == "dashboard" and not session.forced:
        if ready:
            await session.wait_for(session.web_imported)
        if session.items["relay"] == "checking":
            session.items["relay"] = "failed"
    session.web_ok = ready and not report["problem"]
    if not session.web_ok:
        control.reloaded.set()
    if module == "monitor":
        report["webReady"] = session.web_ok
        for part in parts.values():
            report["installed"] = report["installed"] | part["installed"]
            report["missing"] = sorted(report["missing"] + part["missing"])
            if part["problem"] and report["problem"] in ("", "missing"):
                report["problem"] = part["problem"]
        if control.running and "local" in control.agents:
            if session.forced:
                control.inventory_checked.clear()
                control.agents["local"].refresh.set()
            await session.wait_for(control.inventory_checked)
            observed = control.board.inventory.get("local", {})
            session.items["hardware"] = (
                "verified" if observed.get("hardware") else "failed"
            )
            session.reasons["hardware"] = "live"
    elif any(part["problem"] for part in parts.values()):
        report["problem"] = "broken"
    session.report = control.report = report
    control.diagnostic("setup", report["problem"])
    await asyncio.to_thread(checks.commit)


async def serve_web(control, package: str, before_listen=None) -> None:
    """Publish HTTPS as soon as its prerequisites pass, independent of extras."""
    import importlib

    session = control.startup
    control.access.launch = session
    session.notify = lambda: control.notify()
    session.launch()
    await session.web_checked.wait()
    while not control.life.closing:
        control.reloaded.clear()
        if not session.web_ok:
            control.web_error = "setup"
            await control.reloaded.wait()
            continue
        try:
            web = await startup.paced(
                session, importlib.import_module, package + ".web"
            )
            if before_listen:
                await before_listen()
                if not session.forced:
                    session.items["relay"] = "verified"
                    session.reasons["relay"] = "live"
            elif not session.forced:
                session.items["web"] = "verified"
                session.reasons["web"] = "live"
            session.web_imported.set()
            await control.access.load()
            await web.listen(control)
        except Exception:  # Only expose a sanitized category to a panel.
            if not session.web_imported.is_set():
                key = "relay" if before_listen else "web"
                session.items[key] = "failed"
                session.web_imported.set()
            control.web_error = "unavailable"
            await asyncio.sleep(1 if not control.urls else 10)


def _worker(module: str, key: str) -> dict:
    """Run only fixed, package-selected tests. No shell or user input."""
    if module == "voice":
        if key == "transport":
            from voice import bootstrap

            return bootstrap.inspect_runtime(codecs=False)
        from voice import probe

        return probe.startup_test(key)
    if module == "modules":
        from modules import packages

        return packages.startup_test(key)
    if module == "monitor":
        from monitor import probe

        return probe._snapshot(WEB if key == "web" else (key,))
    if module == "dashboard":
        from dashboard import probe

        return probe._snapshot(key)
    if module == "dice":
        from dice import probe

        return probe._snapshot(key)
    if module == "pet":
        from pet import probe

        if key == "care":
            from pet import core

            return {"problem": "" if core.selected() else "broken"}
        return probe._snapshot()
    raise ValueError("unknown application")


if __name__ == "__main__":
    os.nice(10)
    if hasattr(os, "sched_setaffinity"):
        os.sched_setaffinity(0, {max(os.sched_getaffinity(0))})
    results = {}
    for name in sys.argv[2:]:
        try:
            results[name] = _worker(sys.argv[1], name)
        except Exception:
            results[name] = {
                "problem": "broken",
                "installed": {},
                "missing": [],
            }
    print(json.dumps(results))
