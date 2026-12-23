"""Service-identity subprocess test, isolated from the touch import path."""

import json
import os
import pwd
import subprocess
import sys
import tempfile
from pathlib import Path

from shared import dependencies

TOOLS = {
    "ssh": ("openssh-client", "-V"),
    "adb": ("adb", "version"),
    "fastfetch": ("fastfetch", "--version"),
}
MODULES = {
    "psutil": ("psutil", "python3-psutil"),
    "orjson": ("orjson", "python3-orjson"),
    "zstandard": ("zstandard", "python3-zstandard"),
    "prometheus_client": ("prometheus-client", "python3-prometheus-client"),
    "tornado": ("tornado", "python3-tornado"),
    "cryptography": ("cryptography", "python3-cryptography"),
}


PROVIDERS = MODULES | {k: (k, pkg) for k, (pkg, _) in TOOLS.items()}


def inspect() -> dict:
    """Runs a fresh probe. Unloadable code must not be treated as absence."""
    try:
        raw = subprocess.run(
            [sys.executable, "-B", "-s", "-m", "monitor.probe"],
            cwd=Path(__file__).resolve().parents[1],
            check=True,
            capture_output=True,
            timeout=20,
        )
        return json.loads(raw.stdout)
    except (OSError, subprocess.SubprocessError, ValueError):
        return {"problem": "broken", "missing": [], "installed": {}}


def _tool(path: Path, flag: str) -> dict:
    """Probe the exact command as the service, without exposing its stderr."""
    try:
        raw = subprocess.check_output(
            [str(path), flag], stderr=subprocess.STDOUT, text=True, timeout=3
        )
        return {"origin": "debian", "version": raw.splitlines()[0][:80]}
    except subprocess.CalledProcessError as error:
        if (
            path.name == "ssh"
            and error.returncode == 255
            and "No user exists for uid" in (error.output or "")
        ):
            try:
                pwd.getpwuid(os.getuid())
            except KeyError:
                return {"problem": "unresolvedIdentity"}
    except (OSError, IndexError, ValueError, subprocess.SubprocessError):
        pass
    return {"problem": "broken"}


def _snapshot(names=PROVIDERS) -> dict:
    snap = dependencies.runtime()
    installed = dependencies.inventory(
        {k: MODULES[k] for k in names if k in MODULES}
    )
    for name, (_, flag) in TOOLS.items():
        if name not in names:
            continue
        path = Path("/usr/bin") / name
        if not path.exists():
            continue
        installed[name] = _tool(path, flag)
    missing = sorted(set(names) - installed.keys())
    problem = "missing" if missing else ""
    web_ready = False
    try:
        if "psutil" in installed:
            import psutil

            psutil.virtual_memory()
        if "orjson" in installed:
            import orjson

            orjson.loads(orjson.dumps([0]))
        if "zstandard" in installed:
            import zstandard as zs

            zs.ZstdDecompressor().decompress(
                zs.ZstdCompressor().compress(b"sample")
            )
        if "prometheus_client" in installed:
            from prometheus_client.parser import text_string_to_metric_families

            next(text_string_to_metric_families("sample 1"))
    except (
        Exception
    ):  # noqa: BLE001 - isolate provider faults and redact output
        problem = "broken"
    if all(
        k in installed and "problem" not in installed[k]
        for k in ("tornado", "cryptography")
    ):
        try:
            import tornado.web
            import tornado.websocket

            from . import info, network

            with tempfile.TemporaryDirectory() as tmp:
                network.tls(Path(tmp), [info.LOOPBACK])
            tornado.web.Application([])
            web_ready = True
        except (
            Exception
        ):  # noqa: BLE001 - isolate provider faults and redact output
            problem = "broken"
    faults = {item.get("problem") for item in installed.values()}
    if "shadow" in faults:
        problem = "shadow"
    elif "broken" in faults:
        problem = "broken"
    elif not problem and "unresolvedIdentity" in faults:
        problem = "unresolvedIdentity"
    return snap | {
        "webReady": web_ready,
        "problem": problem,
        "installed": installed,
        "missing": missing,
    }


if __name__ == "__main__":
    print(json.dumps(_snapshot()))
