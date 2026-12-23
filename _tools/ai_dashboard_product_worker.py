"""Read a checked application tree on stdin in a new device namespace."""

from __future__ import annotations

import hashlib
import json
import os
import platform
import re
import socket
import stat
import subprocess
import sys
import threading
import time
from pathlib import Path, PurePosixPath

# Sent as a separate in-memory module by the SSH collector.
import ai_dashboard_device as lab


def baseline():
    """Inspect public health categories only, outside the test namespace."""
    paths = (
        "/home/ai-dashboard",
        "/etc/ai-dashboard",
        "/run/ai-dashboard",
        "/kvmcomm/apps/ai-dashboard",
    )
    model = Path("/proc/device-tree/model").read_bytes().strip(b"\0")
    if not model.startswith(b"NanoKVM-Go") or platform.machine() != "armv7l":
        raise RuntimeError("unsupported hardware")
    mem = lab._mem()["MemTotal"]
    if not 96 * 1024 < mem <= 512 * 1024 or sys.maxsize > 2**32:
        raise RuntimeError("unverified ABI")
    services = lab._units()
    if any(row[1] != "active" for row in services.values()):
        raise RuntimeError("inactive original service")
    # Compare listener identities without emitting any host addresses.
    listeners = []
    for leaf in ("tcp", "tcp6"):
        lines = lab._text("/proc/net/" + leaf).splitlines()[1:]
        listeners.extend(
            line.split()[1] for line in lines if line.split()[3] == "0A"
        )
    return dict(
        device="Go+" if mem > 256 * 1024 else "Go",
        arch="armv7l",
        units=services,
        dirs=[os.path.lexists(p) for p in paths],
        video=lab._video(),
        codec=lab._codec(),
        encoding=bool(lab._encoder()[2]),
        mounts=lab._text("/proc/self/mountinfo").count("nkg-ai"),
        listeners=hashlib.sha256(repr(sorted(listeners)).encode()).hexdigest(),
        workers=sum(
            lab._text(p) in {"relay-armv7", "relay"}
            for p in Path("/proc").glob("[0-9]*/comm")
        ),
    )


def receive(expected):
    """No archive extraction and no writes outside the private tmpfs."""
    serial = []
    size = 0
    for leaf, mode, length, pin in expected:
        path = PurePosixPath(leaf)
        if (
            path.is_absolute()
            or ".." in path.parts
            or path.parts[0] not in ("app", "lab")
            or not re.fullmatch(r"[A-Za-z0-9_./-]+", leaf)
            or mode not in (0o755, 0o644)
            or not 0 <= length <= 38_000_000
        ):
            raise ValueError("unsafe entry")
        size += length
        if size > 48 << 20:
            raise ValueError("staging limit")
        target = lab.JAIL / path
        target.parent.mkdir(parents=True, exist_ok=True)
        hasher = hashlib.sha256()
        with target.open("xb") as dest:
            left = length
            while left:
                chunk = sys.stdin.buffer.read(min(left, 65536))
                if not chunk:
                    raise EOFError()
                dest.write(chunk)
                hasher.update(chunk)
                left -= len(chunk)
                lab._guard_memory(lab._mem()["MemAvailable"])
        if hasher.hexdigest() != pin:
            raise ValueError("input mismatch")
        target.chmod(mode)
        if path.parts[0] == "app":
            serial.append([leaf[4:], mode, length, pin])
    return hashlib.sha256(
        json.dumps(sorted(serial), separators=(",", ":")).encode()
    ).hexdigest()


def mount(*args):
    """Limit all mounts to the previously isolated, private namespace."""
    lab._command("mount", *map(str, args)).check_returncode()


def mount_loader_index(root: Path) -> None:
    """Expose the loader's public cache for ctypes inside a private root."""
    cache = Path("/etc/ld.so.cache")
    try:
        info = cache.lstat()
    except FileNotFoundError:
        return
    if (
        not stat.S_ISREG(info.st_mode)
        or info.st_uid
        or info.st_mode & 0o022
        or cache.resolve() != cache
    ):
        raise RuntimeError("loader index")
    target = root / "etc/ld.so.cache"
    target.touch(exist_ok=False)
    mount("--bind", cache, target)
    mount("-o", "remount,bind,ro,nosuid,nodev,noexec", target)


def mount_authorities(root: Path) -> None:
    """Make the system's public CA bundle available to startup probes."""
    source = Path("/etc/ssl/certs/ca-certificates.crt")
    info = source.lstat()
    if (
        source.resolve() != source
        or info.st_uid != 0
        or info.st_mode & 0o022
        or not stat.S_ISREG(info.st_mode)
        or not 0 < info.st_size <= 4 << 20
    ):
        raise RuntimeError("CA bundle")
    target = root / source.relative_to("/")
    target.parent.mkdir(parents=True)
    target.touch(exist_ok=False)
    mount("--bind", source, target)
    mount("-o", "remount,bind,ro,nosuid,nodev,noexec", target)


def prepare():
    """Read-only interpreter, libraries and a synthetic hosts file only."""
    root = lab.JAIL
    for k in ("usr", "proc", "job", "etc", "dev", "tmp"):
        (root / k).mkdir()
    mount("--bind", "/usr", root / "usr")
    mount("-o", "remount,bind,ro,nosuid,nodev", root / "usr")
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
    # Sparse private filesystem. The quota module requires 256 MiB virtual
    # headroom. Cap actual writes at 16 MiB in the supervisor, independent
    # of the host memory guard and the existing 56 MiB staging mount.
    mount(
        "-t",
        "tmpfs",
        "-o",
        "size=272m,nosuid,nodev,noexec,mode=700,uid=61091,gid=61091",
        "nkg-ai",
        root / "job",
    )
    (root / "tmp").chmod(0o1777)
    (root / "dev/null").touch()
    mount("--bind", "/dev/null", root / "dev/null")
    (root / "relay").symlink_to("app/assets/bin/relay-armv7")
    sockets = []
    records = []
    for i, host in enumerate(
        (
            "api.openai.com",
            "api.anthropic.com",
            "generativelanguage.googleapis.com",
            "api.x.ai",
        )
    ):
        ip = socket.inet_ntoa(bytes([127, 0, 0, i + 2]))
        records.append(ip + " " + host)
        sock = socket.socket()
        sock.bind((ip, 443))
        sock.listen()
        sockets.append(sock)
    (root / "etc/hosts").write_text("\n".join(records) + "\n")
    return sockets


class Monitor:
    """Collect process-tree costs and enforce OEM video and memory protection."""

    def __init__(self):
        self.kind = None
        self.windows = {}
        self.proc = None
        self.lock = threading.Lock()
        self.frames = lab._encoder()[1]
        self.codec = lab._codec()
        if not self.codec or self.codec[0] != "h264":
            raise RuntimeError("H.264 required")
        self.capture = lab._capture()[0]
        self.advanced = time.monotonic()

    def tick(self):
        now = time.monotonic()
        mem = lab._mem()["MemAvailable"]
        lab._guard_memory(mem)
        _, frames, fps = lab._encoder()
        if lab._codec() != self.codec:
            raise RuntimeError("encoder changed")
        capture = lab._capture()[0]
        if frames > self.frames and capture > self.capture and fps:
            self.frames, self.capture, self.advanced = frames, capture, now
        if now - self.advanced > 3:
            raise RuntimeError("video stopped")
        if self.proc and (lab.JAIL / "job").exists():
            fs = os.statvfs(lab.JAIL / "job")
            if (fs.f_blocks - fs.f_bfree) * fs.f_frsize > 16 << 20:
                raise RuntimeError("scratch limit")
        with self.lock:
            if not self.kind:
                return
            pid = self.proc.pid if self.proc else os.getpid()
            roots = list(lab._descendants(pid))
            cpu, rss, pss = lab._sum_group(roots)
            if not self.count:
                self.min_processes = len(roots)
                self.started = now
                self.cpu0 = cpu
                self.rss = self.pss = 0
                self.free = mem
                self.trend = []
                self.max_gap = 0
            else:
                self.max_gap = max(self.max_gap, now - self.last)
            self.last, self.cpu = now, cpu
            self.min_processes = min(self.min_processes, len(roots))
            self.rss = max(self.rss, rss)
            self.pss = max(self.pss, pss)
            self.free = min(mem, self.free)
            self.count += 1
            minute = int((now - self.started) // 60)
            if len(self.trend) <= minute:
                self.trend.append([round(now - self.started, 3), rss, pss, mem])
                if minute % 5 == 0:
                    lab._emit(
                        progress=self.kind,
                        minutes=minute,
                        samples=self.count,
                        minFreeKiB=self.free,
                        peakPssKiB=self.pss,
                    )

    def begin(self, kind):
        with self.lock:
            if self.kind:
                raise ValueError("overlap")
            self.kind = kind
            self.count = 0
        self.tick()

    def end(self, msg):
        self.tick()
        with self.lock:
            if msg["end"] != self.kind:
                raise ValueError("window mismatch")
            row = dict(
                duration=round(self.last - self.started, 3),
                samples=self.count,
                minProcesses=self.min_processes,
                trend=self.trend,
                maxGap=round(self.max_gap, 3),
                minFreeKiB=self.free,
                peakRssKiB=self.rss,
                peakPssKiB=self.pss,
                cpuSeconds=(self.cpu - self.cpu0) / os.sysconf("SC_CLK_TCK"),
                video=True,
                errors=0,
                completed=msg["completed"],
                concurrency=msg["concurrency"],
                batches=msg.get("batches", []),
                observations=msg.get("observations", 0),
                closest=msg.get("closest", []),
            )
            self.windows.setdefault(self.kind, []).append(row)
            lab._emit(window=self.kind, metrics=row)
            self.kind = None


def campaign():
    """Run as PID 1 so loss of the supervisor tears down all owned processes."""
    if sys.argv[1] == "probe":
        lab._emit(preflight=baseline())
        return
    section = sys.argv[1]
    if section not in (
        "functional", "protocol", "baseline", "disabled", "idle",
        "load1", "load2", "load4", "overlap4", "soak",
    ) or os.getpid() != 1:
        raise ValueError("isolation")
    video = lab._video()
    if not all(video) or not lab._encoder()[2]:
        raise ValueError("active video required")
    progress = lab.encoding_window()
    lab._emit(videoPreflight=progress)
    services = {}
    roles = {}
    for comm in Path("/proc").glob("[0-9]*/comm"):
        role = lab._text(comm)
        if role in lab.OEM_TASKS:
            group = lab._text(comm.parent / "cgroup")
            if not any(
                line.endswith("/" + unit)
                for unit in lab.UNITS
                for line in group.splitlines()
            ):
                raise ValueError("unverified worker")
            services[comm.parent] = (
                lab._text(comm.parent / "stat").rsplit(")", 1)[1].split()[19]
            )
            roles[comm.parent] = role
    if set(roles.values()) != lab.OEM_TASKS or any(
        lab._text(p / "comm") != role for p, role in roles.items()
    ):
        raise ValueError("workers missing")
    lab._isolate()
    rows = json.loads(sys.stdin.buffer.readline(131072))
    pin = receive(rows)
    if pin != sys.argv[2]:
        raise ValueError("manifest mismatch")
    finished = threading.Event()
    threading.Thread(
        target=lab._watch, args=(services, video, finished, roles), daemon=True
    ).start()
    monitor = Monitor()

    def sample():
        try:
            while not finished.wait(0.5):
                monitor.tick()
        except BaseException:
            lab._emit(aborted="resource guard")
            os._exit(75)

    threading.Thread(target=sample, daemon=True).start()
    lab._emit(verified=pin)
    if section == "baseline":
        monitor.begin("baseline")
        time.sleep(600.02)
        monitor.end(dict(end="baseline", completed=0, concurrency=0))
    sockets = prepare()
    mount_authorities(lab.JAIL)
    fds = [s.fileno() for s in sockets]
    args = [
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
        "ai_gateway.device_load",
        *map(str, fds),
    ]
    env = {
        "PATH": "/usr/bin:/bin",
        "LANG": "C.UTF-8",
        "PYTHONPATH": "/lab",
        "HOME": "/job",
        "NKG_SECTION": section,
    }
    completed = False
    with subprocess.Popen(
        args,
        env=env,
        pass_fds=fds,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
    ) as proc:
        monitor.proc = proc
        for line in proc.stdout:
            msg = json.loads(line)
            if "begin" in msg:
                monitor.begin(msg["begin"])
            elif "end" in msg:
                monitor.end(msg)
            elif "cases" in msg:
                lab._emit(**msg)
            elif set(msg) == {"idleCloses"}:
                lab._emit(idleCloses=msg["idleCloses"])
            elif set(msg) == {"failed"}:
                lab._emit(failed=msg["failed"], phase=monitor.kind)
            elif msg == {"complete": True}:
                completed = True
            else:
                raise ValueError("unexpected protocol")
        if proc.wait() != 0 or not completed:
            raise ValueError("incomplete")
    finished.set()
    lab._emit(manifest=pin, finished=True)


if __name__ == "__main__":
    try:
        campaign()
    except Exception as error:
        lab._emit(aborted=type(error).__name__)
        sys.exit(1)
