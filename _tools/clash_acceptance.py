"""Read-only NanoKVM preflight and acceptance for Clash and Monitor."""

import argparse
import hashlib
import importlib.util
import json
import os
import platform
import re
import statistics
import struct
import subprocess
import sys
import time
from pathlib import Path

APP = Path("/kvmcomm/apps/clash-go")
SERVICE = "clash-go.service"
MONITOR = "monitor-go.service"
MONITOR_INFO = "monitor-go-info.service"
FOLDERS = (
    APP,
    Path("/kvmapp/server/web/clash"),
    Path("/kvmapp/server/web/record"),
    Path("/usr/local/libexec/clash-go"),
    Path("/etc/clash-go"),
    Path("/var/lib/clash-go"),
    Path("/var/lib/private/clash-go"),
    Path("/var/lib/clash-go-recovery"),
    Path("/run/clash-go"),
    Path("/run/clash-go-boot"),
    Path("/run/voice-record-boot"),
    Path("/run/clash-go-core"),
    Path("/run/clash-go-ops"),
    Path("/run/clash-go-core-verify"),
    Path("/var/lib/clash-go-deployment.json"),
    Path("/kvmcomm/apps/voice-record"),
    Path("/etc/voice-record"),
    Path("/etc/voice-record-deployment.json"),
    Path("/var/lib/voice-record"),
    Path("/var/lib/private/voice-record"),
    Path("/var/cache/voice-record"),
    Path("/run/voice-record"),
    Path("/run/voice-record-mcp"),
    Path("/home/clash-go"),
    Path("/home/clash-go/admin"),
    Path("/home/clash-go/data"),
    Path("/home/clash-go/recovery"),
    Path("/home/voice-record"),
    Path("/home/voice-record/admin"),
    Path("/home/voice-record/data"),
    Path("/home/voice-record/recordings"),
    Path("/var/lib/voice-record-recordings"),
    Path("/var/lib/private/voice-record-recordings"),
    Path("/kvmcomm/apps/monitor-go"),
    Path("/kvmapp/server/web/monitor"),
    Path("/etc/monitor-go"),
    Path("/etc/monitor-go-deployment.json"),
    Path("/var/lib/monitor-go"),
    Path("/var/lib/private/monitor-go"),
    Path("/var/lib/monitor-go-history"),
    Path("/var/lib/private/monitor-go-history"),
    Path("/home/monitor-go"),
    Path("/home/monitor-go/admin"),
    Path("/home/monitor-go/data"),
    Path("/home/monitor-go/history"),
    Path("/run/monitor-go"),
    Path("/run/monitor-go-info"),
    Path("/run/monitor-go-boot"),
)
UNITS = (
    SERVICE,
    "clash-go-recover.service",
    "clash-go-boot.service",
    "voice-record-boot.service",
    "clash-go-ops.socket",
    "clash-go-ops@.service",
    "clash-go-core@.service",
    "clash-go-core@" + "tun.service",
    "clash-go-watch.path",
    "clash-go-check.service",
    "clash-go-setup.service",
    "clash-go-setup-probe.service",
    "clash-go-wifi-rollback.timer",
    "clash-go-wifi-rollback.service",
    "clash-go-core-verify.service",
    "clash-go-core@" + "port.service",
    "voice-record.service",
    "voice-record-mcp.service",
    "voice-record-setup.service",
    "voice-record-check.service",
    "voice-record-watch.path",
    "clash-go-release-check.service",
    r"var-lib-private-clash\x2dgo.mount",
    r"var-lib-private-voice\x2drecord.mount",
    r"var-lib-private-voice\x2drecord\x2drecordings.mount",
    MONITOR,
    MONITOR_INFO,
    "monitor-go-boot.service",
    "monitor-go-check.service",
    "monitor-go-watch.path",
    "monitor-go-setup.service",
    "monitor-go-web-port.socket",
    "monitor-go-web-port@.service",
    r"var-lib-private-monitor\x2dgo.mount",
    r"var-lib-private-monitor\x2dgo\x2dhistory.mount",
)
CONTROLS = (
    "/proc/sys/net/ipv4/ip_forward",
    "/etc/resolv.conf",
    "/etc/hosts",
    "/opt/scripts/wifi.sh",
    "/kvmcomm/apps/appbase.py",
    "/kvmapp/server/web/index.html",
)


def _read(*args):
    command = subprocess.run(
        args,
        env={"LC_ALL": "C", "PATH": "/usr/bin:/usr/sbin"},
        timeout=10,
        capture_output=True,
        check=True,
    )
    return command.stdout.decode()


def _fingerprint(raw):
    return hashlib.sha256(raw.encode()).hexdigest()


def _sys(unit, field):
    return _read(
        "/usr/bin/systemctl", "show", unit, "-p", field, "--value"
    ).strip()


def _memory():
    return {
        row.split()[0][:-1]: int(row.split()[1])
        for row in Path("/proc/meminfo").read_text().splitlines()
        if row.startswith(("MemTotal:", "MemAvailable:"))
    }


def preflight() -> dict:
    """Reports capabilities, not installation approval or a hardware pass."""
    try:
        model = Path("/proc/device-tree/model").read_bytes().rstrip(b"\0")
    except OSError:
        model = b""
    mem = _memory()
    total = mem.get("MemTotal", 0)
    tier = "unknown"
    if model.startswith(b"NanoKVM-Go") and 0 < total <= 512 * 1024:
        tier = "Go+" if total > 256 * 1024 else "Go"
    modules = (
        "tornado",
        "cryptography",
        "yaml",
        "freetype",
        "pycurl",
        "jq",
        "orjson",
        "uvloop",
        "ijson",
        "psutil",
        "prometheus_client",
        "zstandard",
    )
    services = {}
    for unit in (SERVICE, MONITOR, MONITOR_INFO):
        try:
            state = _sys(unit, "ActiveState")
        except (OSError, subprocess.SubprocessError):
            state = "unknown"
        services[unit] = (
            state
            if state
            in ("active", "activating", "failed", "inactive", "deactivating")
            else "unknown"
        )
    return {
        "resourceTier": tier,
        "architecture": platform.machine(),
        "pythonBits": struct.calcsize("P") * 8,
        "python": list(sys.version_info[:3]),
        "totalKiB": total,
        "freeKiB": mem.get("MemAvailable"),
        "moduleVisible": {
            k: importlib.util.find_spec(k) is not None for k in modules
        },
        "toolVisible": {
            name: any(
                os.access(Path(folder) / name, os.X_OK)
                for folder in ("/usr/bin", "/usr/sbin")
            )
            for name in (
                "ip",
                "iptables",
                "ip6tables",
                "curl",
                "jq",
                "ssh",
                "fastfetch",
                "adb",
                "systemctl",
            )
        },
        "tunPresent": Path("/dev/net/tun").exists(),
        "wifiScript": os.access("/opt/scripts/wifi.sh", os.X_OK),
        "sdkPresent": Path("/kvmcomm/apps/appbase.py").is_file(),
        "services": services,
    }


def _policy_line(line):
    """Omit only a chain declaration's packet/byte pair. Keep rule order."""
    return re.sub(r"^(:\S+ \S+) \[\d+:\d+\]$", r"\1", line)


def _observations(policy=False):
    for service in ("nanokvm-go.service", "kvmcomm.service"):
        yield (
            service,
            lambda k=service: _read(
                "/usr/bin/systemctl",
                "show",
                k,
                "-p",
                "ActiveState",
                "-p",
                "MainPID",
                "-p",
                "NRestarts",
            ),
        )
    for table in ("tcp", "tcp6", "udp", "udp6"):
        yield (
            "listeners-" + table,
            lambda key=table: repr(
                sorted(
                    row.split()[1]
                    for row in Path("/proc/net", key)
                    .read_text()
                    .splitlines()[1:]
                    if row.split()[3] in ("0A", "07")
                )
            ),
        )
    yield "packages", lambda: Path("/var/lib/dpkg/status").read_bytes().hex()
    yield "routes", lambda: _network("route", "show", "table", "all")
    yield "rules", lambda: _network("rule", "show")
    yield "addresses", lambda: _network("addr", "show")
    for kind in ("iptables", "ip6tables"):
        yield (
            kind,
            lambda key=kind: "\n".join(
                _policy_line(row) if policy else row
                for row in _read("/usr/sbin/" + key + "-save").splitlines()
                if not row.startswith("#")
            ),
        )
    for index, name in enumerate(CONTROLS):
        yield (
            "systemFile" + str(index),
            lambda p=name: Path(p).read_bytes().hex(),
        )


def _network(*args):
    def stable(obj):
        if isinstance(obj, list):
            return [stable(v) for v in obj]
        if type(obj) is not dict:
            return obj
        return {
            k: stable(v)
            for k, v in obj.items()
            if k
            not in (
                "expires",
                "valid_life_time",
                "preferred_life_time",
                "cache",
                "ifindex",
                "broadcast",
            )
        }

    return json.dumps(
        [
            stable(json.loads(_read("/usr/sbin/ip", "-j", family, *args)))
            for family in ("-4", "-6")
        ],
        sort_keys=True,
    )


def baseline(*, policy: bool = False) -> dict:
    """Records comparable digests and scoped presence without private samples."""
    facts = {}
    for name, read in _observations(policy):
        try:
            facts[name] = _fingerprint(read())
        except (OSError, ValueError, subprocess.SubprocessError):
            facts[name] = None
    folder = Path("/etc/systemd/system")
    paths = [
        *FOLDERS,
        *(folder / k for k in UNITS),
        *(
            folder / "multi-user.target.wants" / k
            for k in (
                *UNITS[:4],
                "clash-go-check.service",
                "clash-go-watch.path",
                "voice-record.service",
                "voice-record-check.service",
                "voice-record-watch.path",
                "monitor-go-boot.service",
                "monitor-go-check.service",
                "monitor-go-watch.path",
                MONITOR,
            )
        ),
    ]
    managed = []
    for path in paths:
        if not os.path.lexists(path):
            managed.append("absent")
            continue
        try:
            st = path.lstat()
            if path.is_symlink():
                payload = os.readlink(path)
            elif path.is_file():
                payload = path.read_bytes().hex()
            else:
                payload = sorted(p.name for p in path.iterdir())
            managed.append(
                _fingerprint(
                    json.dumps([st.st_mode, st.st_uid, st.st_gid, payload])
                )
            )
        except OSError:
            managed.append(None)
    facts["ownedPaths"] = managed
    return facts


def difference(before: dict, after: dict) -> dict:
    """Classifies each item separately. Unknown evidence prevents a pass."""
    changes = []
    unknown = []

    def compare(key, a, b):
        if a is None or b is None:
            unknown.append(key)
        elif a != b:
            changes.append(key)

    if not before or not after:
        unknown.append("baseline")
    for key in sorted(before.keys() | after.keys()):
        value = after.get(key)
        if key == "ownedPaths":
            prior = before.get(key)
            if (
                not isinstance(prior, list)
                or not prior
                or not isinstance(value, list)
                or len(prior) != len(value)
            ):
                unknown.append(key)
                continue
            for n, item in enumerate(value):
                compare(key + str(n), prior[n], item)
        else:
            compare(key, before.get(key), value)
    return {
        "changed": changes,
        "unverified": unknown,
        "equal": not changes and not unknown,
    }


def _process(unit, pid=None):
    if pid is None:
        if _sys(unit, "ActiveState") != "active":
            return None
        pid = int(_sys(unit, "MainPID"))
    if pid <= 1:
        raise ValueError()
    root = Path("/proc") / str(pid)

    def ticks():
        return (root / "stat").read_text().rsplit(")", 1)[1].split()

    fields = ticks()
    if not any(
        unit in row.split("/")
        for row in (root / "cgroup").read_text().splitlines()
    ):
        raise ValueError()
    value = next(
        line.split()[1]
        for line in (root / "smaps_rollup").read_text().splitlines()
        if line.startswith("Pss:")
    )
    if fields[19] != ticks()[19]:
        raise ValueError()
    return (
        pid,
        fields[19],
        int(fields[11]) + int(fields[12]),
        int(value),
        len(list((root / "fd").iterdir())),
    )


def _group(units):
    result = []
    for unit in units:
        group = _sys(unit, "ControlGroup")
        if (
            not group.startswith("/")
            or ".." in group.split("/")
            or Path(group).name != unit
        ):
            raise RuntimeError("未核实应用进程组")
        members = Path("/sys/fs/cgroup") / group.lstrip("/") / "cgroup.procs"
        pids = sorted(set(map(int, members.read_text().split())))
        if not pids:
            raise RuntimeError("未找到应用服务进程")
        result.extend(_process(unit, pid) for pid in pids)
    return result


def sample(
    warm: int,
    duration: int,
    include_voice: bool = False,
    app: str = "clash-go",
    *,
    wait=None,
) -> dict:
    """Samples CPU time and real PSS. Refuses missing or replaced PIDs."""
    services = [
        SERVICE,
        *("clash-go-core@" + kind + ".service" for kind in ("port", "tun")),
    ]
    if app == "idle":
        services = ["nanokvm-go.service", "kvmcomm.service"]
    if app == "monitor-go":
        services = []
    wait = wait or time.sleep
    wait(warm)
    start = time.monotonic()
    points = []
    voice_peaks = []
    free = []
    monitor_peaks = []
    while True:
        values = [row for row in map(_process, services) if row]
        if services and (not values or app == "idle" and len(values) != 2):
            raise RuntimeError("服务未启动")
        if app in ("monitor-go", "both"):
            group = _group((MONITOR, MONITOR_INFO))
            monitor_peaks.append(sum(row[3] for row in group))
            values.extend(group)
        free.append(_memory()["MemAvailable"])
        if include_voice:
            if not values:
                raise RuntimeError("Clash 尚未启动")
            voice = _group(("voice-record.service", "voice-record-mcp.service"))
            voice_peaks.append(sum(row[3] for row in voice))
            values.extend(voice)
        if not values or (points and [r[:2] for r in values] != points[0][0]):
            raise RuntimeError("服务集合发生变化")
        elapsed = time.monotonic() - start
        points.append(
            (
                [r[:2] for r in values],
                sum(r[2] for r in values),
                sum(r[3] for r in values),
                sum(r[4] for r in values),
            )
        )
        if elapsed >= duration:
            break
        wait(min(5, duration - elapsed))
    cpu = (
        (points[-1][1] - points[0][1])
        * 100
        / os.sysconf("SC_CLK_TCK")
        / elapsed
    )
    pss = [p[2] for p in points]
    return {
        "app": app,
        "minAvailableKiB": min(free),
        "monitorPeakPssKiB": max(monitor_peaks, default=None),
        "sampleCount": len(points),
        "includesVoice": include_voice,
        "processCount": len(points[0][0]),
        "voicePeakPssKiB": max(voice_peaks, default=None),
        "warmSeconds": warm,
        "durationSeconds": round(elapsed),
        "cpuPercent": round(cpu, 3),
        "pssKiBMedian": statistics.median(pss),
        "pssKiBMax": max(pss),
        "fdsDelta": points[-1][3] - points[0][3],
        "fullDuration": warm >= 120 and duration >= 600,
    }


def main() -> None:
    """Prints a local summary and never changes the device."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "mode", choices=("preflight", "baseline", "compare", "sample")
    )
    parser.add_argument(
        "--app", choices=("clash-go", "monitor-go", "both"), default="clash-go"
    )
    parser.add_argument("--before", type=Path)
    parser.add_argument("--warm", type=int, default=120)
    parser.add_argument("--duration", type=int, default=600)
    parser.add_argument("--include-voice", action="store_true")
    args = parser.parse_args()
    if args.mode == "preflight":
        result = preflight()
    elif args.mode == "sample":
        if args.warm < 0 or args.duration < 1:
            parser.error("采样时间无效")
        result = sample(args.warm, args.duration, args.include_voice, args.app)
    elif args.mode == "compare":
        if not args.before:
            parser.error("缺少基线")
        result = difference(json.loads(args.before.read_bytes()), baseline())
    else:
        result = baseline()
    print(json.dumps(result, sort_keys=True))
    if result.get("equal") is False:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
