"""Bounded Go+ startup experiment inside a disposable private namespace."""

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


def _guard(
    ended: threading.Event,
    ready: threading.Event,
    proof: dict,
    video: bool,
    services: dict,
    initial: tuple,
    source: list,
) -> None:
    previous = time.monotonic()
    frames, encoded = initial[:2]
    counters = initial
    last = time.monotonic()
    try:
        while not ended.is_set():
            now = time.monotonic()
            free = lab._mem()["MemAvailable"]
            lab._guard_memory(free)
            proof["minFreeKiB"] = min(proof["minFreeKiB"], free)
            proof["samples"] += 1
            proof["maxGapMs"] = max(
                proof["maxGapMs"], round(1000 * (now - previous))
            )
            previous = now
            if any(
                lab._text(path).rsplit(")", 1)[-1].split()[19] != token
                for path, token in services.items()
            ):
                raise RuntimeError("OEM task changed")
            lab._check_source(source)
            # The stopped OEM still channel can generate periodic thumbnails.
            # Check its actual driver state, keeping its count separate.
            counters = lab.startup_counters(video, counters)
            if counters[0] > frames and (not video or counters[1] > encoded):
                frames, encoded = counters[:2]
                last = now
            if now - last > 3:
                raise RuntimeError("stream stalled")
            if ready.is_set():
                st = os.statvfs(lab.JAIL / "job")
                if (st.f_blocks - st.f_bfree) * st.f_frsize > 16 << 20:
                    raise RuntimeError("scratch limit")
            ended.wait(max(0.01, 0.2 - (time.monotonic() - now)))
        final = lab.startup_counters(video, counters)
        proof.update(
            active=video, vin=final[0] - initial[0], encoded=final[1] - initial[1],
            lost=final[2] - initial[2], jpeg=final[3] - initial[3],
        )
    except Exception as error:
        reason = str(error)
        if reason not in {
            "JPEG stream", "OEM task changed", "video signal changed",
            "unknown or changed encoder", "video counters changed",
            "stream stalled", "scratch limit",
        }:
            reason = type(error).__name__
        lab._emit(aborted="resource guard", reason=reason)
        os._exit(75)


def run() -> None:
    """Validate the device, mount only private files and run without privileges."""
    app, pin, sdk, group, mode = sys.argv[1:]
    runtime = mode == "runtime"
    apps = (
        "ai-dashboard",
        "voice-record",
        "clash-go",
        "dice-go",
        "pet-go",
        "monitor-go",
    )
    if (
        app not in apps
        or mode not in ("runtime", "startup")
        or os.getpid() != 1
        or group not in ("on", "off")
        or os.uname().machine != "armv7l"
        or not 256 * 1024 < lab._mem()["MemTotal"] <= 512 * 1024
        or not Path("/proc/device-tree/model")
        .read_bytes()
        .startswith(b"NanoKVM-Go")
    ):
        raise RuntimeError("target or isolation")
    source = Path("/kvmcomm/apps/appbase.py")
    if (
        source.resolve() != source
        or hashlib.sha256(source.read_bytes()).hexdigest() != sdk
    ):
        raise RuntimeError("SDK mismatch")
    services = {}
    for comm in Path("/proc").glob("[0-9]*/comm"):
        if lab._text(comm) in lab.OEM_TASKS:
            group_lines = lab._text(comm.parent / "cgroup").splitlines()
            if not any(
                line.endswith("/" + unit)
                for line in group_lines
                for unit in lab.UNITS
            ):
                raise RuntimeError("OEM group")
            path = comm.parent / "stat"
            services[path] = lab._text(path).rsplit(")", 1)[1].split()[19]
    if {lab._text(p.parent / "comm") for p in services} != lab.OEM_TASKS:
        raise RuntimeError("OEM service")
    lab._isolate()
    proof = dict(minFreeKiB=lab._mem()["MemAvailable"], samples=0, maxGapMs=0)
    lab._guard_memory(proof["minFreeKiB"] - 56 * 1024)
    ended = threading.Event()
    ready = threading.Event()
    source_video = lab._video()
    if not all(source_video):
        raise RuntimeError("invalid HDMI source")
    initial = lab.startup_counters(group == "on")
    thread = threading.Thread(
        target=_guard,
        args=(ended, ready, proof, group == "on", services, initial, source_video),
        daemon=True,
    )
    thread.start()
    rows = json.loads(sys.stdin.buffer.readline(131072))
    if sandbox.receive(rows) != pin:
        raise RuntimeError("payload mismatch")
    for sock in sandbox.prepare():
        sock.close()
    root = lab.JAIL
    if app == "clash-go":
        sandbox.mount_loader_index(root)
    if app == "ai-dashboard":
        sandbox.mount_authorities(root)
    (root / "_tools").symlink_to("lab")
    # PanelGuard pins the installation directory itself without following links.
    (root / "app").rename(root / app)
    (root / "_sdk").mkdir()
    stub = root / "_sdk/appbase.py"
    stub.touch()
    sandbox.mount("--bind", source, stub)
    sandbox.mount("-o", "remount,bind,ro,nosuid,nodev,noexec", stub)
    if app == "voice-record":
        source = Path("/dev/urandom")
        info = source.lstat()
        if not stat.S_ISCHR(info.st_mode) or info.st_rdev != os.makedev(1, 9):
            raise RuntimeError("random source")
        dest = root / "dev/urandom"
        dest.touch()
        sandbox.mount("--bind", source, dest)
        sandbox.mount("-o", "remount,bind,ro,nosuid,noexec", dest)
    ready.set()
    command = [
        "/usr/bin/prlimit",
        "--core=0",
        "--nofile=256",
        "--nproc=96",
        "--",
        "/usr/sbin/chroot",
        str(root),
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
        *(
            ["/lab/runtime_profile.py", app]
            if runtime
            else [
                "-c",
                "import sys,startup_lab;startup_lab.measure(sys.argv[1],2,"
                "lifecycle=sys.argv[1]=='ai-dashboard')",
                app,
            ]
        ),
    ]
    env = dict(
        PATH="/usr/bin:/bin",
        LANG="C.UTF-8",
        PYTHONPATH="/lab:/_sdk:/" + app,
        HOME="/job",
        TMPDIR="/job",
    )
    result = subprocess.run(
        command,
        capture_output=True,
        env=env,
        timeout=490,
        stdin=subprocess.DEVNULL,
    )
    ended.set()
    thread.join()
    trials = [json.loads(line) for line in result.stdout.splitlines()]
    lab._emit(
        application=app,
        group=group,
        manifest=pin,
        resources=proof,
        trials=trials,
        exit=result.returncode,
    )
    if result.returncode:
        # Report only locations in known test files, never raw service logs.
        import re

        where = re.findall(
            rb'File "[^"]*/(runtime_profile|startup_lab|startup_panel|server|probe|bootstrap|components|lifecycle|selftest|storage|quota)\.py", line ([0-9]+)',
            result.stderr,
        )
        lab._emit(failedAt=[[k.decode(), int(n)] for k, n in where[-10:]])
        sys.exit(1)


if __name__ == "__main__":
    try:
        run()
    except Exception as error:
        import traceback

        lab._emit(
            aborted=type(error).__name__,
            lines=[f.lineno for f in traceback.extract_tb(error.__traceback__)],
        )
        sys.exit(1)
