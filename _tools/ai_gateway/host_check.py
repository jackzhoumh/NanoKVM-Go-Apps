"""Run a pinned host in an offline Docker environment. Never install it."""

from __future__ import annotations

import argparse
import hashlib
import json
import subprocess
import tempfile
from pathlib import Path

from _tools import dashboard_evidence as evidence
from . import build, driver, runtime

LOADS = ("load1", "load2", "load4", "overlap4")


def command(host: Path, emulator: Path | None, rounds: int) -> list[str]:
    """Build the non-privileged invocation, with no writable host binds."""
    arch = "armv7" if emulator else "amd64"
    build.elf(host, arch)
    args = [
        "docker",
        "run",
        "--rm",
        "--pull=never",
        "--network=none",
        "--read-only",
        "--cap-drop=ALL",
        "--security-opt",
        "no-new-privileges",
        "--user",
        "62000:62000",
        "--log-driver",
        "none",
        "--pids-limit",
        "120",
        "--memory=768m",
        "--memory-swap=768m",
        "--ulimit",
        "core=0",
        "--tmpfs",
        "/job:rw,nosuid,nodev,noexec,size=56m,mode=700,uid=62000,gid=62000",
    ]
    for i, name in enumerate(runtime.DOMAINS):
        args.extend(["--add-host", name + ":" + runtime.address(i)])
    mounts = [(host, "/relay"), (driver.TOOLS, "/lab/ai_gateway")]
    if emulator:
        build.verify(emulator, build.ARTIFACTS[build.QEMU])
        mounts.append((emulator, "/qemu-arm"))
    for path in (
        Path("/usr/lib/python3.12"),
        Path("/usr/bin/python3.12"),
        Path("/usr/bin/openssl"),
        driver.LIB / "libexpat.so.1",
    ):
        mounts.append((path, str(path)))
    for src, dst in mounts:
        if "," in str(src):
            raise ValueError("ambiguous mount")
        args.extend(["--mount", f"type=bind,src={src},dst={dst},readonly"])
    return args + [
        "-w",
        "/lab",
        driver.IMAGE,
        "python3.12",
        "-B",
        "-s",
        "-m",
        "ai_gateway.host_lab",
        arch,
        str(rounds),
    ]


def product_command(host, emulator, rounds, app, site):
    """Adds only required Python runtime mounts to the isolated host lab."""
    import tornado

    args = command(host, emulator, rounds)
    args[args.index("ai_gateway.host_lab")] = "ai_gateway.product_lab"
    # Sparse capacity covers the unallocated 256 MiB system reserve.
    args = [a.replace("size=56m", "size=312m") for a in args]
    mounts = [
        (app, "/app"),
        (Path(tornado.__file__).parent, "/lab/tornado"),
        (site / "cryptography", "/lab/cryptography"),
    ]
    for path in (driver.LIB / "libsqlite3.so.0", driver.LIB / "libffi.so.8"):
        mounts.append((path.resolve(), str(path)))
    for path in site.glob("_cffi_backend*.so"):
        mounts.append((path, "/lab/" + path.name))
    for path, dst in mounts:
        if not path.exists() or "," in str(path):
            raise ValueError("invalid Python library")
        args[2:2] = ["--mount", f"type=bind,src={path},dst={dst},readonly"]
    return args


def product(host, emulator, rounds, variant="current"):
    """Stages unarchived current sources and runs the full HTTPS service."""
    import cryptography

    from _tools import build_ai_dashboard as build_app

    with tempfile.TemporaryDirectory() as folder:
        root = Path(folder)
        files = build_app.runtime()
        for leaf, blob in files.items():
            path = root / leaf
            path.parent.mkdir(exist_ok=True, parents=True)
            path.write_bytes(blob)
            path.chmod(build_app.mode(leaf))
        # Only the temporary, allowlisted tree is mounted. A private host
        # umask must not hide packages from the non-root container process.
        for directory in root.rglob("*"):
            if directory.is_dir():
                directory.chmod(0o755)
        root.chmod(0o755)
        site = Path(cryptography.__file__).parents[1]
        args = product_command(host, emulator, rounds, root, site)
        if variant != "current":
            args.append(variant)
        raw = subprocess.check_output(args, timeout=1200)
    if files != build_app.runtime():
        raise ValueError("application changed during exercise")
    if variant in LOADS:
        events = [json.loads(s) for s in raw.splitlines()]
        windows = [item for item in events if "end" in item]
        if len(windows) != 1 or windows[0]["end"] != variant:
            raise ValueError("unexpected local load windows")
        row = windows[0]
        width = int(variant[-1])
        if (
            not row["closest"]
            or row["observations"] != row["completed"]
            or sum(row["batches"]) * width != row["completed"]
            or any(t["client"] >= t["last"] for t in row["closest"])
            or not 1 <= row["concurrency"] <= width
            or variant != "load4" and row["concurrency"] != width
        ):
            raise ValueError("incomplete local concurrency or first-content evidence")
        return {
            "environment": "simulation", "window": row,
            "seconds": evidence.WINDOWS[variant],
            "manifest": build_app.fingerprint(files),
        }
    if variant == "mixed":
        data = [json.loads(s) for s in raw.splitlines()]
        expected = [
            name
            for name in evidence.WINDOWS
            if name not in ("baseline", "soak")
            for _ in range(3)
        ]
        evidence.verify_case_timings(data[-1], 1)
        if [r["end"] for r in data[:-1] if "end" in r] != expected:
            raise ValueError("incomplete mixed smoke check")
        for window in data[:-1]:
            if window.get("end", "").startswith(("load", "overlap")):
                if (
                    not window["closest"]
                    or window["observations"] != window["completed"]
                    or any(t["client"] >= t["last"] for t in window["closest"])
                ):
                    raise ValueError("missing streaming timing samples")
        return data[-1]
    cases = json.loads(raw)
    if len(cases) != 106 or any(len(v) != rounds for v in cases.values()):
        raise ValueError("integration sample count")
    return cases


def main():
    """Verify complete groups, reporting all failing directions."""
    parser = argparse.ArgumentParser()
    parser.add_argument("host", type=Path)
    parser.add_argument("--emulator", type=Path)
    parser.add_argument("--product", action="store_true")
    parser.add_argument(
        "--variant", choices=("current", "standard", "mixed", *LOADS), default="current"
    )
    parser.add_argument("--smoke", action="store_true")
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    if args.variant in LOADS and (not args.product or args.smoke):
        parser.error("an independent load requires --product without --smoke")
    rounds = 1 if args.smoke else 30
    host = args.host.resolve()
    pin = hashlib.sha256(host.read_bytes()).hexdigest()
    if args.product:
        if args.variant == "mixed" and not args.smoke:
            parser.error("mixed is a local smoke run only")
        data = product(host, args.emulator, rounds, args.variant)
        if hashlib.sha256(host.read_bytes()).hexdigest() != pin:
            raise ValueError("input changed")
        if args.output:
            with args.output.open("x") as out:
                json.dump(data, out, separators=(",", ":"))
        if args.variant in LOADS:
            print("local load", args.variant, data["window"]["completed"])
        else:
            print("verified HTTP samples", sum(map(len, data.values())))
        return
    result = subprocess.run(
        command(host, args.emulator, rounds),
        stdout=subprocess.PIPE,
        timeout=900,
        check=True,
    )
    data = [json.loads(r) for r in result.stdout.splitlines()]
    if hashlib.sha256(host.read_bytes()).hexdigest() != pin:
        raise ValueError("input changed")
    fail = 0
    for group in data:
        rows = group["rows"]
        bad = [row for row in rows if row["issues"]]
        if bad:
            print(
                group.get("source"),
                group.get("target"),
                group.get("stream"),
                group.get("fault") or group.get("case"),
                len(bad),
                bad[0],
            )
            fail += len(bad)
    if args.output:
        with args.output.open("x") as out:
            json.dump(dict(sha256=pin, groups=data), out, separators=(",", ":"))
    print("groups", len(data), "failed", fail, "digest", pin)
    if fail or len(data) != (34 if args.smoke else 143):
        raise SystemExit(1)


if __name__ == "__main__":
    main()
