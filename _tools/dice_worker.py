"""Fixed NanoKVM Dice probes, loaded in memory by dice_device."""

from __future__ import annotations

import hashlib
import json
import os
import platform
import select
import socket
import sqlite3
import stat
import subprocess
import sys
import time
import traceback
from pathlib import Path

if __package__:
    from _tools import ai_dashboard_device as lab
    from _tools import clash_acceptance as checks
    from _tools import dice_load as load
    from _tools import phase_two_device as field
    from _tools import uninstall_audit
else:
    import ai_dashboard_device as lab
    import clash_acceptance as checks
    import dice_load as load
    import phase_two_device as field
    import uninstall_audit

APP = "dice-go"
INSTALL = Path("/kvmcomm/apps/dice-go")
HOME = Path("/home/dice-go")
SHORTCUT = Path("/kvmapp/server/web/dice")
PANEL = Path("/run/dice-go/panel.sock")
SERVICES = ("dice-go.service", "dice-go-info.service")
MOUNTS = (
    r"var-lib-private-dice\x2dgo.mount",
    r"var-lib-private-dice\x2dgo\x2dhistory.mount",
)
UNITS = (
    *SERVICES,
    *MOUNTS,
    "dice-go-watch.path",
    "dice-go-check.service",
    "dice-go-boot.service",
    "dice-go-web-port.socket",
    "dice-go-web-port@.service",
    "dice-go-setup.service",
    "dice-go-reload.service",
)
UNIT_DIR = Path("/etc/systemd/system")
PATHS = (
    INSTALL,
    SHORTCUT,
    Path("/etc/dice-go"),
    Path("/etc/dice-go-deployment.json"),
    # Match the sibling created by shared.relocate._backup.
    *(p.with_name("." + p.name + ".retiring") for p in (HOME, SHORTCUT)),
    HOME,
    HOME / "admin",
    HOME / "data",
    HOME / "history",
    HOME / "data/settings.json",
    HOME / "admin/web-port.json",
    HOME / "admin/owner.json",
    HOME / "history/rolls.sqlite",
    HOME / "data/logs",
    HOME / "data/web.pem",
    PANEL.parent,
    PANEL,
    Path("/run/dice-go-info"),
    Path("/run/dice-go-boot"),
    Path("/var/lib/dice-go"),
    Path("/var/lib/dice-go-history"),
    Path("/var/lib/private/dice-go"),
    Path("/var/lib/private/dice-go-history"),
    *(UNIT_DIR / k for k in UNITS),
    *(
        UNIT_DIR / "multi-user.target.wants" / k
        for k in (
            SERVICES[0],
            "dice-go-watch.path",
            "dice-go-check.service",
            "dice-go-boot.service",
        )
    ),
)


def _paths():
    result = {}
    for path in PATHS:
        if not os.path.lexists(path):
            continue
        info = path.lstat()
        result[str(path)] = {
            "mode": oct(stat.S_IMODE(info.st_mode)),
            "root": info.st_uid == 0,
            "blocksBytes": info.st_blocks * 512,
            "link": stat.S_ISLNK(info.st_mode),
        }
    return result


def _clean_machine():
    total = lab._mem()["MemTotal"]
    if (
        not lab._text("/proc/device-tree/model").startswith("NanoKVM-Go")
        or platform.machine() != "armv7l"
        or not 96 * 1024 < total <= 512 * 1024
        or sys.maxsize > 2**32
    ):
        raise RuntimeError("device")
    lab._guard_memory(lab._mem()["MemAvailable"])
    return total


def _install(meta, rows):
    result = field.installed(
        rows,
        meta["sdk"],
        manifests={APP: meta["manifest"]},
        applications=((APP, "owner.json"),),
    )
    row = result[APP]
    expected = {leaf[4:] for leaf, *_ in rows}
    row["unexpected"] = (
        sum(
            not p.is_dir()
            and str(p.relative_to(INSTALL.parent)) not in expected
            for p in INSTALL.rglob("*")
        )
        if row["present"] and INSTALL.resolve() == INSTALL
        else 0
    )
    row["sdkMatch"] = result["sdkMatch"]
    manifest = INSTALL / "app.json"
    row["reserialized"] = row["manifestEquivalent"] and (
        hashlib.sha256(manifest.read_bytes()).hexdigest()
        != next(r[3] for r in rows if r[0] == "app/dice-go/app.json")
    )
    row["verified"] = bool(
        row["sdkMatch"]
        and row["receipt"]
        and row["manifestEquivalent"]
        and row["expected"] == row["matched"] + int(row["reserialized"])
        and not any(
            row[k]
            for k in (
                "modeChanges",
                "unsafe",
                "missing",
                "unexpected",
            )
        )
    )
    return row


def _stats(unit):
    result = lab._command(
        "systemctl",
        "show",
        unit,
        "-p",
        "ActiveState",
        "-p",
        "Result",
        "-p",
        "NRestarts",
        "-p",
        "TimeoutStartUSec",
        "-p",
        "LoadState",
    )
    return dict(
        line.split("=", 1) for line in result.stdout.splitlines() if "=" in line
    )


def _observe(meta, rows):
    import importlib.metadata
    import pwd

    versions = {}
    for key in ("tornado", "cryptography"):
        try:
            versions[key] = importlib.metadata.version(key)
        except importlib.metadata.PackageNotFoundError:
            versions[key] = None
    available = _clean_machine()
    original = lab._units()
    snap = checks.baseline(policy=True)
    mounted = lab._text("/proc/self/mountinfo")
    resources = {
        "testMounts": mounted.count("nkg-ai") + mounted.count("nkg-pair"),
        "appMounts": sum(
            any(
                p in s
                for p in ("/private/dice-go ", "/private/dice-go-history ")
            )
            for s in mounted.splitlines()
        ),
        "testWorkers": sum(
            any(
                line.startswith("Uid:") and line.split()[1] == "61091"
                for line in lab._text(f).splitlines()
            )
            for f in Path("/proc").glob("[0-9]*/status")
        ),
    }
    installed = _install(meta, rows)
    status = {}
    if installed["verified"] and PANEL.is_socket():
        try:
            state = load.call("state")
            owner = PANEL.parent.lstat()
            pid = int(checks._sys(SERVICES[0], "MainPID"))
            status["privateOwner"] = (
                owner.st_uid > 0
                and stat.S_IMODE(owner.st_mode) == 0o700
                and PANEL.parent.resolve() == PANEL.parent
                and pid > 1
                and (Path("/proc") / str(pid)).stat().st_uid == owner.st_uid
            )
            try:
                status["nssMatch"] = pwd.getpwnam(APP).pw_uid == owner.st_uid
            except KeyError:
                status["nssMatch"] = False
            status["helperReady"] = Path(
                "/run/dice-go-info/control.sock"
            ).is_socket()
            for key in (
                "backgroundEnabled",
                "autoStartEnabled",
                "panelOpen",
                "webClients",
                "webAccess",
                "webError",
                "setup",
            ):
                status[key] = state.get(key)
            status["ruleReady"] = state["config"]["rule"] == load.RULE
            status["storageKnown"] = not state["storage"]["unknown"]
        except (OSError, KeyError, ValueError):
            status = {"unavailable": True}
    lab._emit(
        observation={
            "model": "NanoKVM-Go",
            "tier": "Go+" if available > 256 * 1024 else "Go",
            "totalKiB": available,
            "freeKiB": lab._mem()["MemAvailable"],
            "machine": platform.machine(),
            "cpuCount": os.cpu_count(),
            "python": platform.python_version(),
            "bits": 32,
            "kernel": platform.release(),
            "debian": lab._text("/etc/debian_version"),
            "sqlite": sqlite3.sqlite_version,
            "packages": versions,
            "serialize": hasattr(sqlite3.Connection, "serialize"),
            "volumesKiB": lab._disk(),
            "video": lab._video(),
            "codec": lab._codec(),
            "encoderState": lab._encoder()[0],
            "oemActive": all(v[1] == "active" for v in original.values()),
            "paths": _paths(),
            "resources": resources,
            "runtime": _runtime(),
            "units": {name: _stats(name) for name in UNITS},
            "installed": installed,
            "status": status,
        },
        comparison=snap,
    )


def _connected():
    if select.select([sys.stdin], [], [], 0)[0]:
        raise RuntimeError("disconnected")


def _hold_stop():
    """Bound the artificial panel hold and release it before any kill timer."""
    with socket.socket(socket.AF_UNIX) as panel:
        panel.settimeout(4)
        panel.connect(str(PANEL))
        initial = load.call("state")
        if initial["panelOpen"] or initial["webClients"]:
            raise RuntimeError("in use")
        panel.sendall(b'{"op":"hold","kind":"panel"}\n')
        with panel.makefile("rb") as stream:
            if stream.readline(16) != b"OK\n":
                raise RuntimeError("attach")
        start = time.monotonic()
        with subprocess.Popen(
            ["/usr/bin/systemctl", "stop", SERVICES[0]],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        ) as proc:
            closed = bool(select.select([panel], [], [], 3)[0])
            elapsed = time.monotonic() - start
            result = _stats(SERVICES[0])
            eof = closed and not panel.recv(1)
            panel.close()
            code = proc.wait(timeout=60)
        return {
            "serverClosedHold": eof,
            "holdMs": round(1000 * elapsed, 3),
            "stateBeforeRelease": result.get("ActiveState"),
            "exit": code,
            "stopMs": round(1000 * (time.monotonic() - start), 3),
            "result": _stats(SERVICES[0]).get("Result"),
        }


def _wait(video, deadline):
    while (remaining := deadline - time.monotonic()) > 0:
        _connected()
        video.wait(min(remaining, 1))


def _baseline():
    if _paths():
        raise RuntimeError("already installed")
    video = field.Video(lab)
    lab._emit(warmup=120, video=video.source, codec=video.codec)
    _wait(video, time.monotonic() + 120)
    start = time.monotonic()
    first = video.check()
    cpu = lab._absolute()
    for sec in range(0, 601, 5):
        _wait(video, start + sec)
        frames = video.check()
        now = lab._absolute()
        lab._emit(
            sample={
                "sec": sec,
                "elapsed": round(time.monotonic() - start, 3),
                "availableKiB": now[2],
                "swapFreeKiB": now[3],
                "totalTicks": now[0] - cpu[0],
                "idleTicks": now[1] - cpu[1],
                "vin": frames[0] - first[0],
                "dropped": frames[1] - first[1],
                "encoded": frames[2] - first[2],
                "fps": frames[3],
            }
        )
    if video.units != lab._units():
        raise RuntimeError("service")


def main() -> None:
    """Execute a bounded operation, returning no raw exception messages."""
    try:
        stage = sys.argv[1]
        meta, rows = json.loads(sys.stdin.buffer.readline(131072))
        _clean_machine()
        if stage in ("preflight", "recheck", "inspect"):
            _observe(meta, rows)
        elif stage == "retention":
            _observe(meta, rows)
            _retention(meta)
        elif stage == "exercise":
            if not _install(meta, rows)["verified"]:
                raise RuntimeError("installed")
            lab._emit(exercise=load.exercise())
        elif stage == "readback":
            if not _install(meta, rows)["verified"]:
                raise RuntimeError("installed")
            lab._emit(readback=load.readback())
        elif stage == "audit":
            if not _install(meta, rows)["verified"]:
                raise RuntimeError("installed")
            lab._emit(historyAudit=load.audit_history())
        elif stage == "stop-probe":
            if not _install(meta, rows)["verified"]:
                raise RuntimeError("installed")
            lab._emit(stopProbe=_hold_stop())
        elif stage == "baseline":
            _baseline()
        elif stage == "isolated":
            _isolated(meta, rows)
        elif stage in ("coexist", "soak"):
            _live(stage, meta, rows)
        else:
            raise ValueError("stage")
        lab._emit(complete=True)
    except Exception as exc:
        frames = traceback.extract_tb(exc.__traceback__)
        lab._emit(
            aborted=type(exc).__name__,
            lines=[[p.name, p.lineno] for p in frames[-4:]],
        )
        sys.exit(1)


def _watch_roots(video, proc=Path("/proc")):
    # Video reads stat files. The namespace watchdog expects their parents.
    services = {path.parent: key for path, key in video.services.items()}
    for root in proc.glob("[0-9]*"):
        if lab._text(root / "comm") in lab.OEM_TASKS:
            services[root] = video._identity(root / "stat")
        if any(
            line.startswith("Uid:") and line.split()[1] == "61091"
            for line in lab._text(root / "status").splitlines()
        ):
            raise RuntimeError("worker occupied")
    if not all(services.values()) or not lab.OEM_TASKS <= {
        lab._text(p / "comm") for p in services
    }:
        raise RuntimeError("workers")
    return services


def _isolated(meta, rows):
    import re
    import threading

    import ai_dashboard_product_worker as sandbox
    import pair_worker

    if os.getpid() != 1:
        raise RuntimeError("namespace")
    units = json.loads(sys.argv[2])
    if set(units) != set(lab.UNITS):
        raise RuntimeError("units")
    video = field.Video(lab, units)
    services = _watch_roots(video)
    lab._isolate()
    if sandbox.receive(rows) != meta["tree"]:
        raise RuntimeError("manifest")
    pair_worker.prepare()
    command, env = pair_worker.sandbox_command(APP, "device_lab")
    env["PYTHONUNBUFFERED"] = "1"
    done = threading.Event()
    threading.Thread(
        target=lab._watch, args=(services, video.source, done), daemon=True
    ).start()
    first = video.check()
    start = time.monotonic()
    peak = count = disk_peak = 0
    try:
        with subprocess.Popen(
            command,
            env=env,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            bufsize=0,
        ) as proc:
            try:
                while True:
                    video.check()
                    disk = os.statvfs(lab.JAIL / "job")
                    used = (disk.f_blocks - disk.f_bfree) * disk.f_frsize
                    disk_peak = max(disk_peak, used)
                    if used > 16 << 20 or time.monotonic() - start > 1100:
                        raise RuntimeError("limit")
                    try:
                        roots = list(lab.LOCAL.glob("[0-9]*"))
                        sample = lab._sum_group(
                            p for p in roots if p.name != "1"
                        )
                        peak = max(peak, sample[2])
                        count += 1
                    except (RuntimeError, OSError, KeyError, IndexError):
                        pass
                    if not select.select([proc.stdout], [], [], 0.2)[0]:
                        continue
                    line = proc.stdout.readline(65536)
                    if not line:
                        break
                    lab._emit(work=json.loads(line))
                if proc.wait(timeout=5):
                    trace = re.findall(rb"line (\d+)", proc.stderr.read(8192))
                    lab._emit(workerLines=list(map(int, trace[-5:])))
                    raise RuntimeError("isolated")
            finally:
                if proc.poll() is None:
                    proc.kill()
        final = video.check()
        lab._emit(
            isolated={
                "durationSec": round(time.monotonic() - start, 3),
                "samples": count,
                "peakPssKiB": peak,
                "diskPeakBytes": disk_peak,
                "minFreeKiB": video.minimum,
                "vin": final[0] - first[0],
                "dropped": final[1] - first[1],
                "encoded": final[2] - first[2],
            }
        )
    finally:
        done.set()


class Services:
    """Follow stable main and helper PIDs, counting child CPU after wait()."""

    def __init__(self):
        self.procs = {}
        self.restarts = {}
        self.ticks = os.sysconf("SC_CLK_TCK")
        for name in SERVICES:
            pid = int(checks._sys(name, "MainPID"))
            if pid <= 1:
                raise RuntimeError("no process")
            root = Path("/proc") / str(pid)
            if not any(
                name in row.split("/")
                for row in lab._text(root / "cgroup").splitlines()
            ):
                raise RuntimeError("cgroup")
            self.procs[name] = (root, self._fields(root))
            self.restarts[name] = int(checks._sys(name, "NRestarts"))
        self.child = dict(samples=0, peakPssKiB=0, peakRssKiB=0, peakFds=0)

    @staticmethod
    def _fields(root):
        fields = lab._text(root / "stat").rsplit(")", 1)[-1].split()
        if len(fields) < 20 or fields[0] == "Z":
            raise RuntimeError("service ended")
        return (
            fields[19],
            sum(map(int, fields[11:13])),
            sum(map(int, fields[13:15])),
        )

    def sample(self):
        report = {}
        for name, (root, initial) in self.procs.items():
            _, rss, pss = lab._process(root)
            identity, cpu, children = self._fields(root)
            if identity != initial[0]:
                raise RuntimeError("identity")
            report[name] = {
                "cpuSec": round((cpu - initial[1]) / self.ticks, 3),
                "childrenCpuSec": round(
                    (children - initial[2]) / self.ticks, 3
                ),
                "pssKiB": pss,
                "rssKiB": rss,
                "fds": len(list((root / "fd").iterdir())),
            }
        return report

    def child_sample(self):
        parent = self.procs[SERVICES[0]][0]
        for path in Path("/proc").glob("[0-9]*/stat"):
            fields = lab._text(path).rsplit(")", 1)[-1].split()
            if len(fields) < 20 or fields[1] != parent.name:
                continue
            child = path.parent
            if "dice.engine" not in lab._text(child / "cmdline").split("\0"):
                continue
            try:
                _, rss, pss = lab._process(child)
                fds = len(list((child / "fd").iterdir()))
            except (OSError, KeyError, RuntimeError, IndexError):
                continue
            row = self.child
            row["samples"] += 1
            for key, value in zip(
                ("peakPssKiB", "peakRssKiB", "peakFds"),
                (pss, rss, fds),
                strict=True,
            ):
                row[key] = max(row[key], value)

    def final(self):
        for name, (root, _) in self.procs.items():
            if (
                int(checks._sys(name, "NRestarts")) != self.restarts[name]
                or checks._sys(name, "MainPID") != root.name
            ):
                raise RuntimeError("restarted")
        return {"restartsAtStart": self.restarts, "analysis": self.child}


def _live(stage, meta, rows):
    if not _install(meta, rows)["verified"]:
        raise RuntimeError("installed")
    video = field.Video(lab)
    service = Services()
    load.state()
    warm = 120 if stage == "coexist" else 0
    duration = 600 if warm else load.DURATION
    lab._emit(warmup=warm, video=video.source, codec=video.codec)
    _wait(video, time.monotonic() + warm)
    campaign = None if warm else load.Campaign()
    first = video.check()
    cpu = lab._absolute()
    service = Services()
    sent = {"probability": 0, "roll": 0}

    def flush():
        if campaign is None:
            return
        for name, events in campaign.events.items():
            subset = events[sent[name] :]
            if subset:
                lab._emit(requests=name, rows=subset)
                sent[name] += len(subset)

    start = time.monotonic()
    try:
        if campaign:
            campaign.launch(start)
        for sec in range(0, duration + 1, 5):
            while (left := start + sec - time.monotonic()) > 0:
                _connected()
                if campaign and campaign.errors:
                    raise RuntimeError("request")
                if campaign and campaign.analyzing.is_set():
                    service.child_sample()
                time.sleep(min(left, 0.2 if campaign else 1))
                video.check()
            frames = video.check()
            now = lab._absolute()
            state = load.state()
            flush()
            lab._emit(
                sample={
                    "sec": sec,
                    "elapsed": round(time.monotonic() - start, 3),
                    "availableKiB": now[2],
                    "swapFreeKiB": now[3],
                    "totalTicks": now[0] - cpu[0],
                    "idleTicks": now[1] - cpu[1],
                    "vin": frames[0] - first[0],
                    "dropped": frames[1] - first[1],
                    "encoded": frames[2] - first[2],
                    "fps": frames[3],
                    "service": service.sample(),
                    "webClients": state["webClients"],
                    "panelOpen": state["panelOpen"],
                    "programBytes": state["storage"]["programBytes"],
                    **load.usage(),
                }
            )
    finally:
        if campaign:
            campaign.close()
            flush()
    if video.units != lab._units():
        raise RuntimeError("service")
    lab._emit(services=service.final(), minFreeKiB=video.minimum)
    if campaign:
        lab._emit(historyCheck=campaign.verify())


def _runtime():
    """Count only fixed Dice paths, cgroups and sockets, without acting on them."""
    counters, _, _ = uninstall_audit.processes(APP)
    sockets = {
        "/run/dice-go/panel.sock",
        "/run/dice-go-info/control.sock",
        "@dice-go-web-port",
        "@io.github.jackzhoumh.dice_go.deployment",
    }
    return {
        "diceProcesses": counters["appProcesses"],
        "diceSockets": sum(
            row.split()[-1] in sockets
            for row in lab._text("/proc/net/unix").splitlines()
            if row
        ),
        "defaultListeners": sum(
            row.split()[3] == "0A"
            and int(row.split()[1].rsplit(":", 1)[1], 16) == 19377
            for kind in ("tcp", "tcp6")
            for row in lab._text("/proc/net/" + kind).splitlines()[1:]
        ),
    }


def _retention(meta):
    """Audit a stopped test installation. Private file hashes stay off-report."""
    if any(_stats(k).get("ActiveState") != "inactive" for k in SERVICES):
        raise RuntimeError("service running")
    permitted = {
        "data/settings.json",
        "history/rolls.sqlite",
        "admin/web-port.json",
    }
    hashes = {}
    count = None
    verified = False
    unknown = 0
    if os.path.lexists(HOME):
        if HOME.resolve() != HOME or not HOME.is_dir():
            raise RuntimeError("home")
        try:
            verified = (
                os.getxattr(HOME, "user.nanokvm.appId", follow_symlinks=False)
                == meta["manifest"]["app_id"].encode()
            )
        except OSError:
            pass
        for obj in HOME.rglob("*"):
            rel = str(obj.relative_to(HOME))
            if obj.is_symlink():
                unknown += 1
                continue
            if obj.is_dir() and rel in ("data", "admin", "history"):
                continue
            st = obj.lstat()
            if (
                rel not in permitted
                or not stat.S_ISREG(st.st_mode)
                or obj.resolve() != obj
                or st.st_nlink != 1
                or stat.S_IMODE(st.st_mode) != 0o600
            ):
                unknown += 1
                continue
            with obj.open("rb") as stream:
                hashes[rel] = hashlib.file_digest(stream, "sha256").hexdigest()
            if rel == "history/rolls.sqlite":
                with sqlite3.connect(
                    obj.as_uri() + "?mode=ro&immutable=1", uri=True
                ) as db:
                    db.execute("PRAGMA trusted_schema=OFF")
                    if db.execute("PRAGMA quick_check").fetchall() != [("ok",)]:
                        raise RuntimeError("history")
                    count = db.execute("SELECT COUNT(*) FROM rolls").fetchone()[
                        0
                    ]
                db.close()
    lab._emit(
        retention={
            "mark": verified,
            "records": count,
            "otherObjects": unknown,
            "files": sorted(hashes),
        },
        privateComparison=hashes,
    )
