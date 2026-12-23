"""Measure real services in new host processes, with synthetic device I/O.

Only a loopback listener and private temporary state are used. This test
excludes the OEM launcher, systemd and hardware. No device report is issued.
"""

from __future__ import annotations

import argparse
import http.client
import json
import os
import resource
import secrets
import socket
import ssl
import subprocess
import sys
import tempfile
import time
from pathlib import Path

LOOPBACK = socket.inet_ntoa(socket.INADDR_LOOPBACK.to_bytes(4, "big"))
ROOT = Path(__file__).resolve().parents[1]
MODULES = {
    "dice-go": "dice",
    "pet-go": "pet",
    "monitor-go": "monitor",
    "voice-record": "voice",
    "clash-go": "modules",
    "ai-dashboard": "dashboard",
}

# Reuse these adapters in the service after exec and in isolated probes.
FIXTURE = """
import os
from pathlib import Path
from shared import home, webport
root = Path(os.environ["CREDENTIALS_DIRECTORY"])
name = os.environ["LAB_MODULE"]
host = os.environ["LAB_LOOPBACK"]
def service_path(self):
    return root / ("output-link" if self.output else "data-link")
home.Layout.service_path = service_path
def ports(name, cmd):
    return dict(preferredPort=int(os.environ["LAB_PORT"]), revision=0, reserved=[])
webport.call = ports
if name == "dashboard":
    from dashboard import components
    def offline():
        raise OSError("isolated startup lab")
    components.download = offline
    if "DASHBOARD_NATIVE" in os.environ:
        components.binaries = lambda: {
            "relay": Path(os.environ["DASHBOARD_NATIVE"]) / "host"
        }
"""

# Only inject interfaces in the service, never into a command from the user.
ENTRY = """
import asyncio, json, os
import importlib
from pathlib import Path
from shared import webport
root = Path(os.environ["CREDENTIALS_DIRECTORY"])
name = os.environ["LAB_MODULE"]
host = os.environ["LAB_LOOPBACK"]
sock = str(root / "panel.sock")
if name == "modules":
    from modules import core, network, server
    core.LOCAL = sock
    def ops(path, msg, *args, **kwargs):
        if msg["action"] == "webport":
            return webport.call("clash-go", msg["request"])
        if msg["action"] == "storage":
            return {"bytes": 0}
        raise ValueError("unavailable")
    core.rpc = ops
    network.valid_management = lambda link: link["address"] == host
    # The production socket accepts the root launcher only. This test
    # adapter projects the isolated manager's state without any mutations.
    async def snapshot(self, reader, writer):
        cmd = json.loads(await reader.readline())
        if cmd == {"action":"startupRecheck"}:
            self.startup.launch(force=True)
        reply = dict(self.snapshot)
        if hasattr(self, "startup"):
            reply.update(startup=self.startup.state())
        writer.write(json.dumps(reply).encode() + b"\\n")
        await writer.drain()
        writer.close()
    server.Manager.screen = snapshot
    server.main()
else:
    if name == "voice":
        from voice import bootstrap
        initial = bootstrap.check() if "LAB_BASELINE" in os.environ else bootstrap.check(minimum=True)
        if initial["problem"]:
            raise RuntimeError("minimum voice dependencies")
    service = importlib.import_module(name + ".server")
    if name == "voice":
        helper = service.firmware
        service.addresses = lambda: [host]
    else:
        helper = service.info
        importlib.import_module(name + ".network").addresses = lambda: [host]
    helper.PANEL = sock
    def dispatch(path, cmd, *args, **kwargs):
        if path != helper.HELPER:
            raise ValueError("unexpected device path")
        if cmd["op"] == "storage":
            return {"bytes": 0}
        if cmd["op"] == "endpoint":
            return dict(cert=(root/"ca.pem").read_text(), port=443)
        if cmd["op"] in ("events", "state"):
            return dict(changed=False, state="ready")
        raise ValueError("unsupported")
    helper.dispatch = dispatch
    asyncio.run(service.serve())
"""


def _read(path: Path, cmd: dict) -> dict:
    with socket.socket(socket.AF_UNIX) as client:
        client.settimeout(3)
        client.connect(str(path))
        client.sendall(json.dumps(cmd).encode() + b"\n")
        with client.makefile("rb") as reply:
            return json.loads(reply.readline(1 << 20))


def _usable(name: str, status: dict) -> bool:
    if name == "voice":
        return (
            status.get("mcp") == "ready"
            and status.get("spaceReady")
            and not status["plan"]["unavailable"]
            and not status["ratePending"]
        )
    if name == "modules":
        return status.get("serviceState") == "running"
    if name == "monitor":
        return any(
            d["id"] == "local"
            and d["timeMs"]
            and any(v is not None for v in d["metrics"].values())
            for d in status.get("devices", ())
        )
    if name == "dashboard":
        return "accounts" in status
    return "generation" in status


def business_ready(name: str, state: dict) -> bool:
    """Check the live read-only business view after basic service startup."""
    if not _usable(name, state):
        return False
    if name == "modules":
        return state.get("recoveryState") == "clear" and not state.get(
            "remainingChanges"
        )
    if name == "voice":
        return bool(state["plan"].get("outputs")) and not state.get("error")
    if name == "monitor":
        return state.get("running") is True and not state.get("recordError")
    if name == "pet":
        return (
            bool(state.get("core"))
            and not state.get("dataError")
            and "pets" in state
        )
    if name == "dice":
        return bool(state.get("config", {}).get("rule")) and not state.get(
            "storage", {}
        ).get("unknown", True)
    return "priceVersion" in state and state["startup"]["items"].get(
        "relay"
    ) in ("verified", "cached")


def selected_checks(name: str, state: dict) -> list[str]:
    """Identify the selected capabilities independently of their test result."""
    if name == "voice":
        config = state["settings"]
        hz = config.get("sampleRateHz") or 48000
        return [
            f"{fmt}-{hz}"
            for fmt in (config["format"], config["secondary"])
            if fmt
        ]
    if name == "monitor":
        automatic = {
            "windows": "ssh",
            "linux": "ssh",
            "macos": "ssh",
            "android": "adb",
        }
        modes = {
            automatic.get(d["platform"], d["platform"])
            if d["mode"] == "auto"
            else d["mode"]
            for d in state["devices"]
        }
        result = list(modes & {"ssh", "adb"})
        if "prometheus" in modes:
            result.append("prometheus_client")
        return sorted(result)
    return []


def _https(root: Path, module: str, port: int):
    cert = root / ("tls.crt" if module == "modules" else "data/web.pem")
    context = ssl.create_default_context(cafile=str(cert))
    context.verify_flags |= ssl.VERIFY_X509_PARTIAL_CHAIN
    url = "/api/v1/state"
    if module == "modules":
        url = "/api/v1/status"
    elif module == "voice":
        url = "/api/status"
    conn = http.client.HTTPSConnection(
        LOOPBACK, port, context=context, timeout=2
    )
    try:
        conn.request("GET", url)
        status = conn.getresponse().status
        if status != (403 if module == "modules" else 401):
            raise ValueError(f"unexpected anonymous status {status}")
    finally:
        conn.close()


def _child_index(root: Path) -> dict[int, list[int]]:
    """Index parents on kernels without per-thread children files."""
    families = {}
    for entry in root.glob("[0-9]*/stat"):
        try:
            fields = entry.read_text().rsplit(")", 1)[1].split()
            if fields[0] != "Z":
                families.setdefault(int(fields[1]), []).append(
                    int(entry.parent.name)
                )
        except (OSError, IndexError, ValueError):
            continue
    return families


def _pss(*pids: int, root: Path = Path("/proc")) -> int:
    """Sample proportional memory for the two owned process trees in KiB."""
    todo = list(pids)
    seen = set()
    used = 0
    children = root / "self/task" / str(os.getpid()) / "children"
    index = None if children.is_file() else _child_index(root)
    while todo:
        pid = todo.pop()
        if pid in seen:
            continue
        seen.add(pid)
        proc = root / str(pid)
        if index is not None:
            todo.extend(index.get(pid, ()))
        else:
            for child in proc.glob("task/*/children"):
                try:
                    todo.extend(map(int, child.read_text().split()))
                except (OSError, ValueError):
                    continue
        try:
            with (proc / "smaps_rollup").open(encoding="ascii") as stream:
                for line in stream:
                    if line.startswith("Pss:"):
                        used += int(line.split()[1])
                        break
        except (OSError, ValueError):
            # A helper may exit during the sample.
            continue
    return used


def _recheck(path, name, cmd):
    """Exercise the same private job as a confirmed management action."""
    started = time.monotonic()
    key = "action" if name == "modules" else "op"
    _read(path, {key: "startupRecheck"})
    while time.monotonic() - started < 90:
        state = _read(path, cmd).get("startup", {})
        if state.get("forced") and state.get("phase") == "done":
            if "cached" in state["items"].values():
                raise ValueError("force reused old results")
            return round((time.monotonic() - started) * 1000, 1)
        if state.get("phase") in ("timeout", "failed"):
            break
        time.sleep(0.05)
    raise RuntimeError("forced check failed")


def _panel(source, app, name, env):
    # sitecustomize in the private directory is the *service* fixture.
    # Loading it in the SDK process starts a second import of the backend.
    paths = env["PYTHONPATH"].split(os.pathsep)
    if name == "dashboard":
        paths = [p for p in paths if p != env["CREDENTIALS_DIRECTORY"]]
    return subprocess.Popen(
        [
            sys.executable,
            "-B",
            "-s",
            str(ROOT / "_tools/startup_panel.py"),
            name,
        ],
        cwd=source / app,
        env=env | {"PYTHONPATH": os.pathsep.join([str(ROOT / "_sdk"), *paths])},
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
    )


def _hot(root, app, source, env, path, cmd, proc):
    """Open a fresh SDK client against the same isolated service process."""
    name = MODULES[app]
    start = time.monotonic()
    panel = _panel(source, app, name, env)
    try:
        if proc.poll() is not None:
            raise RuntimeError("lost backend")
        with socket.socket(socket.AF_UNIX) as hold:
            hold.settimeout(5)
            hold.connect(str(path))
            hold.sendall(b'{"op":"hold","kind":"panel"}\n')
            with hold.makefile("rb") as stream:
                if stream.readline(64) != b"OK\n":
                    raise RuntimeError("panel refused")
            data = _read(path, cmd)
            if (
                not _usable(name, data)
                or data.get("waitingForFirstUse") is not False
                or not data.get("panelOpen")
            ):
                raise RuntimeError("no live panel")

            def elapsed():
                return round((time.monotonic() - start) * 1000, 3)

            marks = {"checks": elapsed()}
            _https(root, name, data["webAccess"]["activePort"])
            marks["web"] = elapsed()
            raw, _ = panel.communicate(json.dumps(data).encode(), timeout=30)
            if panel.returncode:
                raise RuntimeError("panel failed")
            marks["core"] = elapsed()
            if (
                not business_ready(name, _read(path, cmd))
                or proc.poll() is not None
            ):
                raise RuntimeError("service changed")
            marks["business"] = elapsed()
            return dict(
                mode="hot",
                ms=marks,
                tapMs=float(raw),
                checks=data["startup"],
                selectedChecks=selected_checks(name, data),
                sameService=True,
            )
    finally:
        if panel is not None and panel.poll() is None:
            panel.terminate()
            panel.communicate(timeout=3)


def _once(root, app, env, mode, source, recheck):
    name = MODULES[app]
    cmd = {"op": "status" if name == "voice" else "state"}
    if name == "modules":
        cmd = {"action": "status"}
    path = root / "panel.sock"
    path.unlink(missing_ok=True)
    with socket.socket() as tcp:
        tcp.bind((LOOPBACK, 0))
        env["LAB_PORT"] = str(tcp.getsockname()[1])
    stamps = {}
    samples = []
    sample_at = 0
    connection_retries = 0
    state = {}
    start = time.monotonic()
    panel = None if mode == "boot" else _panel(source, app, name, env)
    tap = None
    proc = subprocess.Popen(
        [sys.executable, "-B", "-s", "-c", ENTRY], cwd=source / app, env=env
    )
    try:
        # Continue observing a late but otherwise healthy service. This guard
        # bounds the laboratory process, not the performance result.
        while time.monotonic() - start < 120:
            if proc.poll() is not None:
                raise RuntimeError("early service exit")
            time.sleep(0.04)
            if time.monotonic() >= sample_at:
                samples.append(
                    _pss(panel.pid, proc.pid) if panel else _pss(proc.pid)
                )
                sample_at = time.monotonic() + 0.2
            if not path.is_socket():
                continue
            # bind() can make a socket visible just before listen(). Only
            # retry this pre-connection race and never restart the clock.
            try:
                data = _read(path, cmd)
            except (FileNotFoundError, ConnectionRefusedError):
                if stamps or proc.poll() is not None:
                    raise
                connection_retries += 1
                continue
            if "core" not in stamps and _usable(name, data):
                if panel:
                    raw, _ = panel.communicate(
                        json.dumps(data).encode(), timeout=30
                    )
                    if panel.returncode:
                        raise RuntimeError("panel did not respond")
                    tap = float(raw)
                elif not data.get("waitingForFirstUse") or data.get(
                    "panelOpen"
                ):
                    raise RuntimeError("invalid first-use state")
                stamps["core"] = time.monotonic()
            port = data.get("webAccess", {}).get("activePort")
            if port and "web" not in stamps:
                _https(root, name, port)
                stamps["web"] = time.monotonic()
            state = data.get("startup", {})
            if state.get("phase") in ("timeout", "done", "failed"):
                stamps.setdefault("checks", time.monotonic())
            if "LAB_BASELINE" in env and "web" in stamps and "core" in stamps:
                break
            if state.get("phase") in ("timeout", "failed"):
                break
            if len(stamps) == 3:
                current = _read(path, cmd)
                if business_ready(name, current):
                    stamps["business"] = time.monotonic()
                    break
        else:
            raise RuntimeError(f"incomplete {app} {sorted(stamps)} {state}")
        if stamps:
            if recheck:
                if state.get("phase") != "done":
                    raise ValueError("initial checks not successful")
                force_ms = _recheck(path, name, cmd)
            return dict(
                **({"forceMs": force_ms} if recheck else {}),
                **(
                    {
                        "serviceMs": _read(path, {"op": "startup"}).get(
                            "startupMs", {}
                        )
                    }
                    if name == "dashboard" and "LAB_BASELINE" not in env
                    else {}
                ),
                **(
                    dict(
                        waiting=data.get("waitingForFirstUse"),
                        hot=_hot(root, app, source, env, path, cmd, proc),
                    )
                    if mode == "boot"
                    else {}
                ),
                mode=mode,
                tapMs=tap,
                peakPssKiB=max(samples, default=0) or None,
                samples=len(samples),
                connectionRetries=connection_retries,
                ms={k: round((v - start) * 1000, 1) for k, v in stamps.items()},
                checks=state,
                selectedChecks=selected_checks(name, data),
            )
        raise RuntimeError("no results")
    finally:
        if panel is not None and panel.poll() is None:
            panel.terminate()
            panel.communicate(timeout=3)
        if proc.poll() is None:
            proc.terminate()
        if proc.wait(timeout=15):
            raise RuntimeError("unclean shutdown")


def measure(
    app: str,
    count: int,
    baseline: Path | None = None,
    *,
    recheck=False,
    lifecycle=False,
) -> list:
    """Exercise a first launch, then restart with the same private data."""
    result = []
    source = baseline.resolve(strict=True) if baseline else ROOT
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        for folder in ("data", "history"):
            (root / folder).mkdir(mode=0o700)
        # The service receives systemd aliases, not the canonical mount paths.
        (root / "data-link").symlink_to("data", target_is_directory=True)
        (root / "output-link").symlink_to("history", target_is_directory=True)
        (root / "sitecustomize.py").write_text(FIXTURE)
        for key in ("device.key", "monitor.key", "memory.key"):
            (root / key).write_bytes(secrets.token_bytes(32))
        from cryptography import x509
        from cryptography.hazmat.primitives import hashes, serialization
        from cryptography.hazmat.primitives.asymmetric import ec
        import datetime as dt
        import ipaddress

        key = ec.generate_private_key(ec.SECP256R1())
        now = dt.datetime.now(dt.UTC)
        owner = x509.Name([x509.NameAttribute(x509.NameOID.COMMON_NAME, "lab")])
        host = LOOPBACK
        ca = (
            x509.CertificateBuilder()
            .subject_name(owner)
            .issuer_name(owner)
            .public_key(key.public_key())
            .serial_number(x509.random_serial_number())
            .not_valid_before(now - dt.timedelta(minutes=1))
            .not_valid_after(now + dt.timedelta(days=1))
            .add_extension(
                x509.SubjectAlternativeName(
                    [x509.IPAddress(ipaddress.ip_address(host))]
                ),
                critical=False,
            )
            .sign(key, hashes.SHA256())
        )
        pem = serialization.Encoding.PEM
        for name in ("tls.crt", "ca.pem"):
            (root / name).write_bytes(ca.public_bytes(pem))
        (root / "tls.key").write_bytes(
            key.private_bytes(
                pem,
                serialization.PrivateFormat.PKCS8,
                serialization.NoEncryption(),
            )
        )
        (root / "policy.json").write_text(
            json.dumps(dict(address=host, network=host + "/32"))
        )
        env = os.environ | dict(
            NANOKVM_BOOT="1",
            CREDENTIALS_DIRECTORY=tmp,
            LAB_LOOPBACK=LOOPBACK,
            LAB_MODULE=MODULES[app],
            PYTHONPATH=os.pathsep.join(
                [tmp, str(source / app), os.environ.get("PYTHONPATH", "")]
            ),
        )
        if baseline:
            env["LAB_BASELINE"] = "1"
        else:
            env.pop("LAB_BASELINE", None)
        modes = ["first"] + ["restart"] * (count - 1)
        if lifecycle:
            if app != "ai-dashboard" or baseline or recheck:
                raise ValueError("isolated dashboard only")
            modes.append("boot")
        for mode in modes:
            if lifecycle:
                env["NANOKVM_BOOT"] = "1" if mode == "boot" else "0"
            before = resource.getrusage(resource.RUSAGE_CHILDREN)
            row = _once(
                root,
                app,
                env,
                mode,
                source,
                recheck,
            )
            row["baseline"] = bool(baseline)
            after = resource.getrusage(resource.RUSAGE_CHILDREN)
            row["cpuMs"] = round(
                1000
                * (
                    after.ru_utime
                    - before.ru_utime
                    + after.ru_stime
                    - before.ru_stime
                ),
                2,
            )
            hot = row.pop("hot", None)
            if hot:
                row["combinedCpuMs"] = row.pop("cpuMs")
            for trial in [row, hot] if hot else [row]:
                print(json.dumps({"app": app, **trial}), flush=True)
                result.append(trial)
    return result


def assessment(row: dict, *, group: str = "off") -> dict:
    """Judge an isolated trial. Host simulations have no video stream."""
    from _tools import startup_timing

    state = row.get("checks", {})
    result = startup_timing.assess(row["mode"], row.get("ms", {}), group)
    functional = (
        not result["missing"]
        and state.get("phase") == "done"
        and (
            row.get("waiting") is True
            if row["mode"] == "boot"
            else type(row.get("tapMs")) in (int, float)
            and 0 <= row["tapMs"] <= 500
        )
        and (row["mode"] != "hot" or row.get("sameService") is True)
        and bool(state.get("items"))
        and set(state["items"].values())
        <= set(startup_timing.FINISHED) | {"deferred"}
        and (
            "app" not in row
            or startup_timing.checked(
                row["app"], state["items"], row.get("selectedChecks")
            )
        )
    )
    if not functional:
        result["timingStatus"] = "invalid"
    forced = row.get("forceMs", 1)
    recheck = type(forced) in (int, float) and 0 < forced <= 20000
    return dict(
        result, functionalPassed=functional, recheckPassed=recheck,
        passed=functional and recheck and not result["late"],
    )


def passed(row: dict, *, group: str = "off") -> bool:
    return assessment(row, group=group)["passed"]


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("app", choices=MODULES)
    parser.add_argument("--count", type=int, default=2)
    parser.add_argument(
        "--baseline",
        type=Path,
        help="trusted pre-change tree for the core and web comparison only",
    )
    parser.add_argument("--recheck", action="store_true")
    args = parser.parse_args()
    if args.baseline and args.recheck:
        parser.error("recheck requires the new interface")
    if not 1 <= args.count <= 30:
        parser.error("count must be in 1..30")
    rows = measure(args.app, args.count, args.baseline, recheck=args.recheck)
    if args.baseline is None and not all(
        passed(dict(row, app=args.app)) for row in rows
    ):
        raise SystemExit(1)
