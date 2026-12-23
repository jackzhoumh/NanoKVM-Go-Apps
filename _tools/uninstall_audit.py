"""Read-only, two-sample removal audit. Only counts, flags and digests leave the device."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import stat
import subprocess
import sys
import time
from collections import Counter
from pathlib import Path

APPS = {
    "clash-go": "clash",
    "monitor-go": "monitor",
    "voice-record": "record",
    "dice-go": "dice",
    "pet-go": "pet",
    "ai-dashboard": None,
}
ERRORS = (OSError, ValueError, KeyError, IndexError, subprocess.SubprocessError)


def _product(app):
    if app == "clash-go":
        return None
    return "recordings" if app == "voice-record" else "history"


def _units(app):
    suffixes = [
        ".service",
        "-watch.path",
        "-boot.service",
        "-check.service",
        "-setup.service",
        "-reload.service",
    ]
    if app == "clash-go":
        suffixes.extend(
            (
                "-recover.service",
                "-ops.socket",
                "-ops@.service",
                "-core@.service",
                "-core-verify.service",
                "-wifi-rollback.service",
                "-wifi-rollback.timer",
                "-setup-probe.service",
                "-release-check.service",
            )
        )
    else:
        suffixes.extend(
            (
                "-web-port.socket",
                "-web-port@.service",
                "-mcp.service" if app == "voice-record" else "-info.service",
            )
        )
    names = {app + part for part in suffixes}
    # systemd can keep a template's implicit slice after its last instance
    # exits. Match the escaped unit exactly, never a prefix of another app.
    slices = {
        "system-"
        + unit.removesuffix("@.service").replace("-", r"\x2d")
        + ".slice"
        for unit in names
        if unit.endswith("@.service")
    }
    names.update(slices)
    for leaf in (app, app + "-" + (_product(app) or "")):
        if not leaf.endswith("-"):
            names.add(
                "var-lib-private-" + leaf.replace("-", r"\x2d") + ".mount"
            )
    return names


def _unit_match(unit, names):
    if "@" in unit and unit.endswith(".service"):
        unit = unit.split("@", 1)[0] + "@.service"
    return unit in names


def _paths(app):
    roots = [
        "/kvmcomm/apps/" + app,
        "/etc/" + app,
        "/var/cache/" + app,
        "/run/" + app,
        "/run/" + app + "-boot",
    ]
    if app == "clash-go":
        roots += [
            "/usr/local/libexec/clash-go",
            "/var/lib/clash-go-recovery",
            "/run/clash-go-ops",
            "/run/clash-go-core",
            "/run/clash-go-core-verify",
        ]
    else:
        roots.append(
            "/run/" + app + ("-mcp" if app == "voice-record" else "-info")
        )
    folder = "/var/lib/" if app == "clash-go" else "/etc/"
    roots.extend(folder + app + "-deployment." + ext for ext in ("json", "pyz"))
    if APPS[app]:
        roots.append("/kvmapp/server/web/" + APPS[app])
    for base in ("/var/lib/", "/var/lib/private/"):
        roots.append(base + app)
        if _product(app):
            roots.append(base + app + "-" + _product(app))
    return tuple(roots)


def _under(path, roots):
    path = path.removesuffix(" (deleted)")
    return any(path == root or path.startswith(root + "/") for root in roots)


def _readlink(path):
    try:
        return os.readlink(path)
    except (ProcessLookupError, FileNotFoundError):
        return ""


def _generation(folder):
    # comm may contain spaces or closing parentheses. Field 22 is starttime.
    return (folder / "stat").read_text().rsplit(")", 1)[1].split()[19]


def processes(app: str, proc: Path = Path("/proc")) -> tuple[dict, set, set]:
    """Collect exact process references, stable identities and owned sockets.

    Identity pairs and inode numbers are local only. Permission errors propagate.
    """
    roots = (*_paths(app), str(Path("/home") / app))
    names = _units(app)
    stats, identities, sockets = Counter(), set(), set()
    for folder in proc.glob("[0-9]*"):
        try:
            start = _generation(folder)
            refs = Counter()
            # An absolute entry point can outlive its cwd. Inspect only the
            # interpreter and its script position, never arbitrary arguments.
            with (folder / "cmdline").open("rb") as cmd:
                argv = cmd.read(4096).split(b"\0")
            if argv and _under(os.fsdecode(argv[0]), roots):
                refs["entry"] += 1
            elif argv and Path(os.fsdecode(argv[0])).name.startswith("python"):
                for arg in argv[1:]:
                    if arg in (b"-I", b"-B", b"-s", b"-u"):
                        continue
                    if os.fsdecode(arg) == "/kvmcomm/apps/" + app + "/main.py":
                        refs["entry"] += 1
                    break
            groups = (folder / "cgroup").read_text().splitlines()
            if any(_unit_match(u, names) for g in groups for u in g.split("/")):
                refs["cgroups"] += 1
            for label in ("cwd", "exe"):
                if _under(_readlink(folder / label), roots):
                    refs[label] += 1
            with (folder / "maps").open(errors="replace") as source:
                for row in source:
                    fields = row.rstrip().split(None, 5)
                    if len(fields) == 6 and _under(fields[5], roots):
                        refs["mappings"] += 1
            devices, opened = Counter(), set()
            for fd in (folder / "fd").iterdir():
                target = _readlink(fd)
                if _under(target, roots):
                    refs["openFiles"] += 1
                if target.startswith("socket:["):
                    opened.add(target[8:-1])
                if re.fullmatch("/dev/fb[0-9]+", target):
                    devices["framebuffer"] += 1
                for dev in ("input", "snd"):
                    if target.startswith("/dev/" + dev + "/"):
                        devices[dev] += 1
            if refs and _generation(folder) == start:
                identities.add((folder.name, start))
                sockets.update(opened)
                stats.update(refs)
                stats.update(devices)
        except (ProcessLookupError, FileNotFoundError):
            if folder.exists() and (folder / "stat").exists():
                raise
    stats["appProcesses"] = len(identities)
    return dict(stats), identities, sockets


def _network(app, proc, sockets):
    result = Counter()
    names = {
        "@" + app + "-web-port",
        "@io.github.jackzhoumh." + app.replace("-", "_") + ".deployment",
    }
    roots = _paths(app)
    for row in (proc / "net/unix").read_text().splitlines()[1:]:
        fields = row.split(None, 7)
        if (
            fields[6] in sockets
            or len(fields) > 7
            and (fields[7] in names or _under(fields[7], roots))
        ):
            result["unixSockets"] += 1
    for family in ("tcp", "udp", "tcp6", "udp6"):
        for row in (proc / "net" / family).read_text().splitlines()[1:]:
            fields = row.split()
            if fields[9] in sockets:
                result[family] += 1
    return result


def _files(app, root):
    result = Counter()
    paths = [root / p[1:] for p in _paths(app)]
    base = root / "home" / app
    parked = [p.with_name("." + p.name + ".retiring") for p in (*paths, base)]
    result["managedPaths"] = sum(os.path.lexists(p) for p in paths)
    if os.path.lexists(base) and not base.is_symlink():
        result["deploymentState"] = sum(
            os.path.lexists(base / leaf)
            for leaf in (
                "admin/owner.json",
                "admin/install.json",
                "admin/dependencies.json",
                "admin/pending",
                "admin/packages.json",
                "recovery",
                "data/logs",
                "data/web.pem",
                "admin/tls.key",
                "admin/tls.crt",
            )
        )
    result["parked"] = sum(os.path.lexists(p) for p in parked)
    if os.path.lexists(base) and not base.is_symlink():
        result["parked"] += sum(
            p.name.endswith(".retiring") for p in base.iterdir()
        )
    mounts = (root / "proc/self/mountinfo").read_text().splitlines()
    for row in mounts:
        if _under(row.split()[4], (*_paths(app), str(Path("/home") / app))):
            result["mounts"] += 1
    units = _units(app)
    for unit in units:
        if not unit.endswith(".slice"):
            continue
        group = root / "sys/fs/cgroup/system.slice" / unit
        try:
            group.lstat()
        except FileNotFoundError:
            continue
        result["sliceCgroups"] += 1
    for directory in (
        "etc/systemd/system",
        "run/systemd/system",
        "usr/lib/systemd/system",
        "run/systemd/transient",
    ):
        folder = root / directory
        if not folder.is_dir():
            continue
        for path in folder.rglob("*"):
            if _unit_match(path.name.removesuffix(".d"), units):
                result["unitFiles"] += 1
            elif path.is_symlink() and _unit_match(
                Path(os.readlink(path)).name, units
            ):
                result["aliases"] += 1
    return result


def _loaded(app, read):
    findings = Counter()
    units = _units(app)
    raw = read(
        "/usr/bin/systemctl",
        "list-units",
        "--no-legend",
        "--no-pager",
        "--all",
        "--plain",
    )
    for line in raw.splitlines():
        fields = line.split()
        if fields and _unit_match(fields[0], units):
            findings["loadedUnits"] += 1
            if fields[0].endswith(".slice"):
                findings["loadedSlices"] += 1
            if fields[2] == "failed":
                findings["failedUnits"] += 1
    return findings


def _instance_failures(app):
    """Count failed per-connection jobs even after systemd releases them."""
    prefix = app + ("-ops@" if app == "clash-go" else "-web-port@")
    category = "ops" if app == "clash-go" else "webPort"
    reasons = {
        "exit-code": "ExitCode",
        "signal": "Signal",
        "timeout": "Timeout",
        "oom-kill": "OomKill",
        "core-dump": "CoreDump",
        "resources": "Resources",
        "watchdog": "Watchdog",
        "start-limit-hit": "StartLimit",
    }
    records = subprocess.run(
        [
            "/usr/bin/journalctl",
            "-b",
            "-q",
            "--no-pager",
            "-o",
            "json",
            "--output-fields=UNIT,UNIT_RESULT",
            "_PID=1",
            *("UNIT_RESULT=" + reason for reason in reasons),
        ],
        timeout=12,
        capture_output=True,
        check=False,
    )
    if records.returncode not in (0, 1) or records.stderr:
        raise ValueError("unit history unavailable")
    counts = Counter()
    for line in records.stdout.splitlines():
        entry = json.loads(line)
        unit = entry.get("UNIT", "")
        if (
            isinstance(unit, str)
            and unit.startswith(prefix)
            and unit.endswith(".service")
            and unit != prefix + ".service"
        ):
            counts[category + reasons[entry["UNIT_RESULT"]]] += 1
    return counts


def _warning_counts(app):
    # Read only fixed sanitized warnings from this boot. Count deltas against
    # the preinstall sample to avoid attributing an old failure to this run.
    records = subprocess.run(
        [
            "/usr/bin/journalctl",
            "-b",
            "-q",
            "--no-pager",
            "-o",
            "cat",
            "--grep=^停服异常，须复核资源与数据 ",
        ],
        timeout=12,
        capture_output=True,
        check=False,
    )
    if records.returncode not in (0, 1) or records.stderr:
        raise ValueError("journal unavailable")
    counts = _instance_failures(app)
    for line in records.stdout.decode().splitlines():
        for unit, reason in re.findall(
            r"([a-z0-9@-]+\.service)/([a-z-]+)", line
        ):
            if _unit_match(unit, _units(app)):
                counts[reason] += 1
    return dict(counts)


def _valid_product(app, rel):
    if app == "voice-record":
        if len(rel.parts) == 2:
            return rel.name.endswith(".partial")
        return len(rel.parts) == 3 and bool(
            re.fullmatch("[0-9a-f]{16}", rel.parts[1])
            and re.fullmatch(
                r"index\.json|events-[0-9]{8}\.json|"
                r"[0-9]{6}-(?:mix|stereo|speaker|mic|ch01-0[3-8]|mic[123](?:-mic[123])?)"
                r"(?:-aac|-alac)?\.(?:wav|flac|mp3|opus|m4a|aac|aiff|wv|caf)(?:\.partial)?",
                rel.name,
            )
        )
    if len(rel.parts) != 2:
        return False
    if app == "monitor-go":
        return bool(
            re.fullmatch(
                r"[0-9a-f]{32}-(?:[0-9]{6}\.(?:jsonl\.(?:zst|gz)|idx)|export\.(?:sqlite(?:-journal)?|gz|zip))",
                rel.name,
            )
        )
    leaf = {
        "ai-dashboard": "history.sqlite",
        "dice-go": "rolls.sqlite",
        "pet-go": "home.sqlite",
    }[app]
    return rel.name in (leaf, leaf + "-journal")


def _products(app, base):
    product = _product(app)
    if not product or not os.path.lexists(base / product):
        return ""
    folder = base / product
    if folder.is_symlink() or not folder.is_dir():
        raise ValueError("invalid product folder")
    digest = hashlib.sha256()
    for path in sorted(folder.rglob("*")):
        info = path.lstat()
        if stat.S_ISDIR(info.st_mode):
            continue
        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
            raise ValueError("invalid product")
        digest.update(os.fsencode(path.relative_to(folder)))
        digest.update(b"\0" + str(info.st_size).encode() + b"\0")
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        with os.fdopen(fd, "rb") as stream:
            if not os.path.samestat(info, os.fstat(fd)):
                raise ValueError("product replaced")
            while chunk := stream.read(256 << 10):
                digest.update(chunk)
            if info.st_mtime_ns != os.fstat(fd).st_mtime_ns:
                raise ValueError("product changed")
    return digest.hexdigest() if any(folder.iterdir()) else ""


def _config_items(files):
    return sorted(
        label
        for leaf, label in (
            ("data/settings.json", "preferences"),
            ("data/schedule.json", "schedule"),
            ("admin/web-port.json", "port"),
            ("data/runtime.enc", "runtime"),
            ("data/current.json", "draft"),
        )
        if leaf in files
    )


def _retained(app, base, purge):
    if not os.path.lexists(base):
        return {
            "present": False,
            "allowed": True,
            "products": "",
            "config": False,
            "configItems": [],
        }
    if base.resolve() != base or not base.is_dir():
        raise ValueError("invalid retained root")
    products = _products(app, base)
    expected = set()
    if not purge:
        expected.add("admin/web-port.json")
        if app == "clash-go":
            expected.update(
                (
                    "admin/device.key",
                    "data/current.json",
                    "data/runtime.enc",
                    "data/revisions/1.enc",
                )
            )
        else:
            expected.add("data/settings.json")
        if app in ("monitor-go", "voice-record"):
            expected.add("data/schedule.json")
        if app in ("monitor-go", "ai-dashboard"):
            expected.add("admin/device.key")
    if app == "pet-go" and products:
        expected.add("admin/memory.key")
    tag = "io.github.jackzhoumh." + app.replace("-", "_")
    try:
        marked = (
            os.getxattr(base, "user.nanokvm.appId", follow_symlinks=False)
            == tag.encode()
        )
    except OSError:
        marked = False
    valid = (
        marked
        and stat.S_IMODE(base.stat().st_mode) == 0o700
        and base.stat().st_uid == os.geteuid()
    )
    files = set()
    for item in base.rglob("*"):
        rel = item.relative_to(base)
        info = item.lstat()
        if rel.parts[0] == "admin":
            valid &= info.st_uid == os.geteuid()
        else:
            valid &= (
                info.st_uid in (os.geteuid(), 65534)
                or 61184 <= info.st_uid <= 65519
            )
        if stat.S_ISDIR(info.st_mode):
            valid &= stat.S_IMODE(info.st_mode) == 0o700
            valid &= any(item.iterdir())
            if rel.parts[0] == _product(app) and len(rel.parts) > 1:
                valid &= (
                    app == "voice-record"
                    and len(rel.parts) == 2
                    and bool(re.fullmatch("[0-9a-f]{16}", rel.name))
                )
            if rel.parts[0] != _product(app):
                valid &= str(rel) in {"admin", "data"} or (
                    app == "clash-go"
                    and str(rel) in {"data/revisions", "data/objects"}
                )
            continue
        valid &= (
            stat.S_ISREG(info.st_mode)
            and info.st_nlink == 1
            and stat.S_IMODE(info.st_mode) == 0o600
        )
        if rel.parts[0] == _product(app):
            valid &= _valid_product(app, rel)
            continue
        files.add(str(rel))
        if (
            app == "clash-go"
            and not purge
            and re.fullmatch(r"data/objects/[0-9a-f]{64}\.enc", str(rel))
        ):
            continue
        valid &= str(rel) in expected
        if str(rel) in ("admin/device.key", "admin/memory.key"):
            valid &= info.st_size == 32
    config = bool(
        files
        & {
            "data/current.json",
            "data/runtime.enc",
            "data/settings.json",
            "data/schedule.json",
        }
    )
    if app in ("clash-go", "monitor-go", "ai-dashboard"):
        valid &= ("admin/device.key" in files) == config
    if app == "pet-go":
        valid &= ("admin/memory.key" in files) == bool(products)
    return {
        "present": True,
        "products": products,
        "allowed": bool(valid and (files or products)),
        "config": config,
        "configItems": _config_items(files),
    }


def _observations(checks):
    system = {}
    clash = Counter()
    for label, read in checks._observations(False):
        try:
            raw = read()
            if label in ("iptables", "ip6tables"):
                stable = "\n".join(
                    checks._policy_line(x) for x in raw.splitlines()
                )
                system[label + "Policy"] = checks._fingerprint(stable)
                clash["firewallRules"] += len(
                    re.findall(r"\bclash-go-[0-9a-f]{16}\b", raw)
                )
            if label in ("routes", "rules"):
                for family in json.loads(raw):
                    for row in family:
                        if row.get("dev") == "nkg-tun" or any(
                            str(row.get(k)) in {"17273", "17274", "17275"}
                            for k in ("table", "priority")
                        ):
                            clash[label] += 1
            system[label] = checks._fingerprint(raw)
        except ERRORS:
            system[label] = None
    clash["tunnel"] = int(os.path.lexists("/sys/class/net/nkg-tun"))
    return system, clash


def _sample(app, read, root=Path("/")):
    missing, refs, ids = [], Counter(), set()
    try:
        counts, ids, sockets = processes(app, root / "proc")
        refs.update(counts)
        refs.update(_network(app, root / "proc", sockets))
    except ERRORS:
        missing.append("processesAndSockets")
    for label, query in (
        ("paths", lambda: _files(app, root)),
        ("systemd", lambda: _loaded(app, read)),
    ):
        try:
            refs.update(query())
        except ERRORS:
            missing.append(label)
    return refs, ids, missing


def collect(apps: list[str], checks, purge: bool) -> dict:
    """Perform two observations at least two seconds apart, without writing."""
    first = {app: _sample(app, checks._read) for app in apps}
    time.sleep(2)
    system, clash = _observations(checks)
    result = {}
    for app in apps:
        previous, old, missed = first[app]
        refs, ids, missing = _sample(app, checks._read)
        missing.extend(missed)
        if refs != previous or old != ids:
            missing.append("unstable")
        if app == "clash-go":
            refs.update(clash)
            if any(
                system.get(key) is None
                for key in ("routes", "rules", "iptables", "ip6tables")
            ):
                missing.append("network")
        retained, warnings = None, {}
        try:
            retained = _retained(app, Path("/home") / app, purge)
        except ERRORS:
            missing.append("retention")
        try:
            warnings = _warning_counts(app)
        except ERRORS:
            missing.append("stopHistory")
        result[app] = {
            "remainingResources": +refs,
            "stableProcesses": len(ids & old),
            "unverified": sorted(set(missing)),
            "retained": retained,
            "warningCounts": warnings,
        }
    return {"apps": result, "system": system}


def policy_result(system: dict) -> dict:
    """Keep the raw comparison and separately classify counter-only deltas."""
    from _tools import clash_acceptance

    required = {key for key, _ in clash_acceptance._observations()}
    required.update(("iptablesPolicy", "ip6tablesPolicy"))
    unknown = sorted(
        name
        for name in required | set(system)
        if system.get(name) not in ("same", "changed")
    )
    changed = {key for key, value in system.items() if value == "changed"}
    counts = {
        key
        for key in ("iptables", "ip6tables")
        if key in changed and system.get(key + "Policy") == "same"
    }
    differences = sorted(changed - counts)
    return {
        "status": (
            "unverified" if unknown else "changed" if differences else "passed"
        ),
        "counterOnly": sorted(counts),
        "differences": differences,
        "unverified": unknown,
    }


def compare(snapshot: dict, baseline: dict, prior: dict, purge: bool) -> dict:
    """Separate live software, retained products, stop events and OEM changes."""
    before = baseline.get("system", {})
    system = {
        label: (
            "unverified"
            if not digest or not before.get(label)
            else "same" if before[label] == digest else "changed"
        )
        for label in before.keys() | snapshot["system"].keys()
        for digest in (snapshot["system"].get(label),)
    }
    reports = {}
    policy = policy_result(system)
    for app, row in snapshot["apps"].items():
        missing = set(row["unverified"])
        remaining = row["remainingResources"]
        removed = not remaining and not missing - {"retention", "stopHistory"}
        old = prior.get("apps", {}).get(app, {}).get("retained")
        new = row["retained"]
        retained = None
        if not new or not old:
            missing.add("retention")
        else:
            retained = (
                new["allowed"]
                and new["products"] == old["products"]
                and (purge or not old["config"] or new["config"])
                and (
                    purge
                    or set(old.get("configItems", ()))
                    <= set(new.get("configItems", ()))
                )
            )
        base = baseline.get("apps", {}).get(app, {})
        if "warningCounts" not in base or "stopHistory" in base.get(
            "unverified", []
        ):
            missing.add("stopHistory")
        history = Counter(base.get("warningCounts", {}))
        current = Counter(row["warningCounts"])
        if history - current:
            missing.add("stopHistory")
        warnings = current - history
        if not system or any(v == "unverified" for v in system.values()):
            missing.add("systemComparison")
        if any(v == "changed" for v in system.values()):
            missing.add("systemChanges")
        if remaining or retained is False:
            status = "residue" if remaining else "retentionConflict"
        elif missing:
            status = "unverified"
        elif warnings:
            status = "warning"
        else:
            status = "retained" if new["present"] else "clean"
        reports[app] = {
            "status": status,
            "cleanupStatus": (
                "residue"
                if remaining
                else (
                    "unverified"
                    if not removed or "stopHistory" in missing
                    else "warning" if warnings else "passed"
                )
            ),
            "retentionStatus": (
                "unverified"
                if retained is None or "retention" in missing
                else "passed" if retained else "conflict"
            ),
            "softwareRemoved": removed,
            "retentionVerified": retained,
            "stopWarnings": dict(warnings),
            "remainingResources": remaining,
            "stableProcesses": row["stableProcesses"],
            "unverified": sorted(missing),
        }
    return {"apps": reports, "systemComparison": system, "systemPolicy": policy}


def passed(report: dict) -> bool:
    """Require three independently verified outcomes for every selected app."""
    return (
        report["systemPolicy"]["status"] == "passed"
        and bool(report["apps"])
        and all(
            row["cleanupStatus"] == row["retentionStatus"] == "passed"
            and not set(row["unverified"]) - {"systemChanges"}
            for row in report["apps"].values()
        )
    )


def main() -> int:
    """Run a read-only collector using an existing, verified SSH master."""
    from _tools import ai_dashboard_benchmark, clash_acceptance

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--target", required=True)
    parser.add_argument("--socket", type=Path, required=True)
    parser.add_argument("--app", choices=(*APPS, "all"), default="all")
    parser.add_argument(
        "--baseline", type=Path, help="private preinstall snapshot"
    )
    parser.add_argument(
        "--before-removal", type=Path, help="stopped pre-removal snapshot"
    )
    parser.add_argument("--output", type=Path, help="new private snapshot file")
    parser.add_argument(
        "--purge-confirmed",
        action="store_true",
        help="expect no settings, never deletes files",
    )
    parser.add_argument(
        "--policy-result",
        action="store_true",
        help="仅在清理、保留和系统策略分别通过时返回成功，保留原始判定",
    )
    args = parser.parse_args()
    if args.policy_result and not (args.baseline and args.before_removal):
        parser.error("独立判定需要基线及移除前快照")
    apps = list(APPS) if args.app == "all" else [args.app]
    source = "import types,json\n"
    for name, path in (
        ("checks", Path(clash_acceptance.__file__)),
        ("audit", Path(__file__)),
    ):
        source += f"{name}=types.ModuleType('{name}')\n"
        source += f"exec({path.read_bytes()!r},{name}.__dict__)\n"
    source += f"print(json.dumps(audit.collect({apps!r},checks,{args.purge_confirmed!r})))\n"
    proc = subprocess.run(
        ai_dashboard_benchmark._ssh(args, ["python3", "-I", "-B", "-"]),
        input=source.encode(),
        capture_output=True,
        timeout=300,
        check=True,
    )
    snapshot = json.loads(proc.stdout)
    if set(snapshot["apps"]) != set(apps):
        raise ValueError("incomplete collection")
    if args.output:
        with os.fdopen(
            os.open(args.output, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600),
            "w",
        ) as stream:
            json.dump(snapshot, stream, sort_keys=True)
    report = compare(
        snapshot,
        json.loads(args.baseline.read_bytes()) if args.baseline else {},
        (
            json.loads(args.before_removal.read_bytes())
            if args.before_removal
            else {}
        ),
        args.purge_confirmed,
    )
    print(json.dumps(report, sort_keys=True))
    if args.policy_result:
        return int(not passed(report))
    if args.baseline or args.before_removal:
        return int(
            any(
                r["status"] not in ("clean", "retained")
                for r in report["apps"].values()
            )
        )
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except ERRORS:
        sys.exit("只读审计未完成，未核验项不能判定通过")
