"""Short, isolated Clash and Monitor checks. Streamed over an approved SSH session."""

import hashlib
import json
import os
import stat
import subprocess
import sys
import threading
import time
from pathlib import Path

import ai_dashboard_device as lab
import ai_dashboard_product_worker as sandbox


def snapshot() -> dict:
    """Returns comparable, redacted system evidence outside the namespaces."""
    board = Path("/proc/device-tree/model").read_bytes().strip(b"\0")
    if not board.startswith(b"NanoKVM-Go"):
        raise ValueError("device")
    lab._guard_memory(lab._mem()["MemAvailable"])
    units = lab._units()
    if not units or any(u[1] != "active" or not u[2] for u in units.values()):
        raise RuntimeError("service")
    listeners = []
    for table in ("tcp", "tcp6", "udp", "udp6"):
        for line in lab._text("/proc/net/" + table).splitlines()[1:]:
            if line.split()[3] in ("0A", "07"):
                listeners.append((table, line.split()[1]))
    paths = [
        Path(root) / name
        for root in ("/kvmcomm/apps", "/home", "/etc", "/run")
        for name in ("clash-go", "monitor-go")
    ]
    paths.extend(
        Path("/kvmapp/server/web") / leaf for leaf in ("clash", "monitor")
    )
    mounts = lab._text("/proc/self/mountinfo")
    if not mounts or "nkg-ai" in mounts or "nkg-pair" in mounts:
        raise RuntimeError("mount")
    return dict(
        tier="Go+" if lab._mem()["MemTotal"] > 256 * 1024 else "Go",
        video=lab._video(),
        services=units,
        monitorPids=[
            int(
                lab._command(
                    "systemctl", "show", name, "-p", "MainPID", "--value"
                ).stdout.strip()
                or "0"
            )
            for name in ("monitor-go.service", "monitor-go-info.service")
        ],
        paths=[os.path.lexists(p) for p in paths],
        listeners=hashlib.sha256(repr(sorted(listeners)).encode()).hexdigest(),
        workers=sum(
            any(
                row.startswith("Uid:") and row.split()[1] == "61091"
                for row in lab._text(p).splitlines()
            )
            for p in Path("/proc").glob("[0-9]*/status")
        ),
    )


def prepare() -> None:
    """Exposes only read-only runtime files, private procfs and scratch space."""
    root = lab.JAIL
    for name in ("usr", "proc", "job", "tmp", "dev", "etc"):
        (root / name).mkdir()
    mount = sandbox.mount
    mount("--bind", "/usr", root / "usr")
    mount("-o", "remount,bind,ro,nosuid,nodev", root / "usr")
    # ctypes uses the system loader index to resolve versioned FreeType.
    # Expose this single root-owned public file, never the host etc tree.
    cache = Path("/etc/ld.so.cache")
    if cache.is_file():
        info = cache.lstat()
        if cache.resolve() != cache or info.st_uid or info.st_mode & 0o022:
            raise RuntimeError("loader index")
        target = root / "etc/ld.so.cache"
        target.touch()
        mount("--bind", cache, target)
        mount("-o", "remount,bind,ro,nosuid,nodev,noexec", target)
    for name in ("lib", "bin", "sbin"):
        (root / name).symlink_to("usr/" + name)
    mount(
        "-t",
        "proc",
        "-o",
        "nosuid,nodev,noexec,hidepid=2",
        "proc",
        root / "proc",
    )
    mount(
        "-t",
        "tmpfs",
        "-o",
        "size=272m,nosuid,nodev,noexec,mode=700,uid=61091,gid=61091",
        "nkg-pair",
        root / "job",
    )
    (root / "dev/null").touch()
    mount("--bind", "/dev/null", root / "dev/null")


def sandbox_command(name: str, script: str) -> tuple[list, dict]:
    """Build an unprivileged command inside the private test root."""
    command = [
        "/usr/bin/prlimit",
        "--core=0",
        "--nofile=256",
        "--nproc=96",
        "--",
        "/usr/sbin/chroot",
        str(lab.JAIL),
        "/usr/bin/setpriv",
        "--no-new-privs",
        "--bounding-set=-all",
        "--reuid=61091",
        "--regid=61091",
        "--clear-groups",
        "--",
        "/usr/bin/python3",
        "-B",
        "-s",
        "-m",
        script,
    ]
    env = {
        "PATH": "/usr/bin:/bin",
        "LANG": "C.UTF-8",
        "HOME": "/job",
        "TMPDIR": "/job",
        "PYTHONPATH": "/app/" + name + ":/lab",
    }
    return command, env


def trial(name: str, script: str, video: list) -> dict:
    """Reports only aggregate sample counts and relative timing."""
    command, env = sandbox_command(name, script)
    minimum = lab._mem()["MemAvailable"]
    peak = 0
    count = 0
    start = time.monotonic()
    with subprocess.Popen(
        command,
        env=env,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    ) as proc:
        try:
            while proc.poll() is None:
                free = lab._mem()["MemAvailable"]
                minimum = min(free, minimum)
                lab._guard_memory(free)
                lab._check_source(video)
                disk = os.statvfs(lab.JAIL / "job")
                if (disk.f_blocks - disk.f_bfree) * disk.f_frsize > 16 << 20:
                    raise RuntimeError("scratch")
                if time.monotonic() - start > (180 if script == "cases" else 60):
                    raise TimeoutError
                try:
                    peak = max(
                        peak, lab._sum_group(lab._descendants(proc.pid))[2]
                    )
                    count += 1
                except (
                    OSError,
                    ValueError,
                    RuntimeError,
                    KeyError,
                    IndexError,
                ):
                    pass
                time.sleep(0.2)
            out, err = proc.communicate(timeout=2)
        except BaseException:
            if proc.poll() is None:
                proc.kill()
            raise
    if proc.returncode or len(out) > 8192:
        # A category and source line numbers help diagnose missing features.
        # Never forward stderr or the contents of requests or credentials.
        import re

        frames = re.findall(rb'File "[^"]+", line (\d+)', err)
        kind = err.splitlines()[-1].split(b":")[0] if err.strip() else b""
        return {
            "error": kind.decode()
            if kind
            in (
                b"PermissionError",
                b"ValueError",
                b"OSError",
                b"RuntimeError",
                b"ImportError",
                b"ModuleNotFoundError",
                b"FileNotFoundError",
                b"TimeoutError",
                b"ConnectionError",
                b"AssertionError",
            )
            else "failed",
            "lines": list(map(int, frames[-4:])),
        }
    return dict(
        result=json.loads(out),
        seconds=round(time.monotonic() - start, 3),
        minFreeKiB=minimum,
        peakPssKiB=peak,
        resourceSamples=count,
    )


def _reporter(services, video, port, mode):
    if mode not in ("synthetic", "browser"):
        raise ValueError("browser mode")
    if not port.isdecimal() or not 1024 <= int(port) <= 65535:
        raise ValueError("port")
    command, env = sandbox_command("monitor-go", "field_report")
    start = time.monotonic()
    with subprocess.Popen(
        [*command, port, mode], env=env, stderr=subprocess.DEVNULL
    ) as proc:
        try:
            while proc.poll() is None:
                lab._guard_memory(lab._mem()["MemAvailable"])
                lab._check_source(video)
                disk = os.statvfs(lab.JAIL / "job")
                if (disk.f_blocks - disk.f_bfree) * disk.f_frsize > 16 << 20:
                    raise RuntimeError("scratch")
                for root, identity in services.items():
                    parts = lab._text(root / "stat").rsplit(")", 1)[-1].split()
                    if (
                        len(parts) < 20
                        or parts[19] != identity
                        or parts[0] == "Z"
                    ):
                        raise RuntimeError("service")
                if time.monotonic() - start > 125:
                    raise TimeoutError
                time.sleep(0.2)
            if proc.returncode:
                raise RuntimeError("reporter")
        finally:
            if proc.poll() is None:
                proc.kill()


def run() -> None:
    """PID 1 owns the test processes. Exit releases all private mounts."""
    if sys.argv[1] == "snapshot":
        lab._emit(snapshot=snapshot())
        return
    if sys.argv[1] not in ("trial", "report", "functional") or os.getpid() != 1:
        raise ValueError("isolation")
    video = lab._video()
    lab._guard_memory(lab._mem()["MemAvailable"])
    lab._isolate()
    rows = json.loads(sys.stdin.buffer.readline(131072))
    if sandbox.receive(rows) != sys.argv[2]:
        raise ValueError("digest")
    prepare()
    if sys.argv[1] == "functional" and sys.argv[3] == "voice-record":
        # The Ogg muxer needs the system random source when opening a stream.
        # Expose only this verified character device to the recording lab.
        source = Path("/dev/urandom")
        info = source.lstat()
        if not stat.S_ISCHR(info.st_mode) or info.st_rdev != os.makedev(1, 9):
            raise RuntimeError("random source")
        dest = lab.JAIL / "dev/urandom"
        dest.touch(exist_ok=False)
        sandbox.mount("--bind", source, dest)
        sandbox.mount("-o", "remount,bind,ro,nosuid,noexec", dest)
    done = threading.Event()
    services = {}
    for pid in Path("/proc").glob("[0-9]*"):
        if lab._text(pid / "comm") in lab.OEM_TASKS:
            services[pid] = (
                lab._text(pid / "stat").rsplit(")", 1)[-1].split()[19]
            )
    if {lab._text(p / "comm") for p in services} != lab.OEM_TASKS:
        raise ValueError("services")
    if sys.argv[1] == "report":
        _reporter(services, video, *sys.argv[3:])
        return
    threading.Thread(
        target=lab._watch, args=(services, video, done), daemon=True
    ).start()
    try:
        if sys.argv[1] == "functional":
            name = sys.argv[3]
            if name not in ("pet-go", "dice-go", "voice-record"):
                raise ValueError("unknown application")
            lab._emit(app=name, sample=trial(name, "cases", video))
            return
        for name, script in (
            ("clash-go", "probe_lab"),
            ("monitor-go", "device_lab"),
        ):
            lab._emit(app=name, sample=trial(name, script, video))
    finally:
        done.set()


if __name__ == "__main__":
    try:
        run()
    except BaseException as error:
        lab._emit(aborted=type(error).__name__)
        sys.exit(1)
