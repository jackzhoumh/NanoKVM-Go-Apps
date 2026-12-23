"""Go+ only. Run an unprivileged candidate and a pinned core on loopback."""

import hashlib
import json
import os
import re
import select
import statistics
import subprocess
import sys
import threading
import time
from pathlib import Path

import ai_dashboard_device as lab
import ai_dashboard_product_worker as sandbox
import pair_worker
import phase_two_device
import release


def _core(stream):
    destination = lab.JAIL / "mihomo"
    arch = release.architecture()
    if arch != "armhf":
        raise ValueError("ABI")
    pin = release.baseline(arch)
    if stream:
        # A separate memory-backed mount leaves the original app tree intact.
        root = lab.JAIL / "core"
        root.mkdir()
        limit = phase_two_device.core_mount_mib(
            pin["expandedBytes"], release.MAX_ELF
        )
        sandbox.mount(
            "-t",
            "tmpfs",
            "-o",
            f"size={limit}m,nosuid,nodev,mode=0755",
            "nkg-pair",
            root,
        )
        lab._guard_memory(
            lab._mem()["MemAvailable"]
            - (pin["bytes"] + pin["expandedBytes"]) // 1024
        )
        data = sys.stdin.buffer.read(pin["bytes"])
        source = root / "source"
        release.expand(data, source, arch, pin)
        source.chmod(0o555)
    else:
        source = Path("/kvmcomm/apps/clash-go/cores/active/mihomo")
        release._regular(source, release.MAX_ELF)
    destination.touch()
    sandbox.mount("--bind", source, destination)
    sandbox.mount("-o", "remount,bind,ro,nosuid,nodev", destination)
    # Check the mounted object, including the case of an installation update.
    with destination.open("rb") as file:
        release.check_elf(file.read(64), arch)
        file.seek(0)
        if (
            os.fstat(file.fileno()).st_size != pin["expandedBytes"]
            or hashlib.file_digest(file, "sha256").hexdigest()
            != pin["expandedSha256"]
        ):
            raise ValueError("core")
    return pin["expandedSha256"]


def _services(required, monitor_pids):
    ids = {}
    for root in Path("/proc").glob("[0-9]*"):
        if lab._text(root / "comm") in lab.OEM_TASKS:
            ids[root] = lab._text(root / "stat").rsplit(")", 1)[-1].split()[19]
    if {lab._text(p / "comm") for p in ids} != lab.OEM_TASKS:
        raise ValueError("services")
    monitor = []
    if required:
        for unit, pid in zip(
            ("monitor-go.service", "monitor-go-info.service"),
            monitor_pids,
            strict=True,
        ):
            root = Path("/proc") / str(pid)
            if pid <= 1 or not any(
                unit in row.split("/")
                for row in lab._text(root / "cgroup").splitlines()
            ):
                raise ValueError("monitor")
            ids[root] = lab._text(root / "stat").rsplit(")", 1)[-1].split()[19]
            monitor.append(root)
    return ids, monitor


def _workers(pid, core_pid):
    # Kernel builds without task/children still expose parent and start time.
    parent = lab.LOCAL / str(pid)
    child = lab.LOCAL / str(core_pid)
    fields = lab._text(child / "stat").rsplit(")", 1)[-1].split()
    if (
        len(fields) < 20
        or int(fields[1]) != pid
        or not (child / "exe").samefile(lab.JAIL / "mihomo")
    ):
        raise RuntimeError("worker identity")
    return [parent, child], fields[19]


def _stats(proc, core_pid, video, monitor, warm, duration):
    children, identity = _workers(proc.pid, core_pid)
    video.wait(warm)
    video.minimum = lab._mem()["MemAvailable"]
    start = time.monotonic()
    first = video.check()
    cpu = lab._absolute()
    rows = []
    while True:
        if (
            proc.poll() is not None
            or _workers(proc.pid, core_pid)[1] != identity
        ):
            raise RuntimeError("process changed")
        disk = os.statvfs(lab.JAIL / "job")
        if (disk.f_blocks - disk.f_bfree) * disk.f_frsize > 16 << 20:
            raise RuntimeError("scratch")
        last = video.check()
        rows.append(
            (
                *lab._sum_group(children),
                *lab._sum_group(monitor),
                sum(len(list((p / "fd").iterdir())) for p in children),
                last[3],
            )
        )
        elapsed = time.monotonic() - start
        if elapsed >= duration:
            break
        video.wait(min(5 if duration >= 600 else 0.5, duration - elapsed))
    final = lab._absolute()
    if last[0] <= first[0] or last[2] <= first[2] or final[0] <= cpu[0]:
        raise ValueError("invalid counters")

    def percent(i):
        delta = rows[-1][i] - rows[0][i]
        if delta < 0:
            raise ValueError("cpu counters")
        return round(100 * delta / os.sysconf("SC_CLK_TCK") / elapsed, 3)

    return {
        "warmSeconds": warm,
        "durationSeconds": round(elapsed, 3),
        "sampleCount": len(rows),
        "cpuPercent": percent(0),
        "rssKiBMax": max(r[1] for r in rows),
        "pssKiBMax": max(r[2] for r in rows),
        "pssKiBMedian": statistics.median(r[2] for r in rows),
        "monitorCpuPercent": percent(3) if monitor else None,
        "monitorPeakPssKiB": max(r[5] for r in rows) if monitor else None,
        "fdsDelta": rows[-1][6] - rows[0][6],
        "minAvailableKiB": video.minimum,
        "hostCpuPercent": round(
            100 * (1 - (final[1] - cpu[1]) / (final[0] - cpu[0])), 3
        ),
        "video": video.source,
        "codec": video.codec,
        "vinFrames": last[0] - first[0],
        "droppedInputFrames": last[1] - first[1],
        "encodedFrames": last[2] - first[2],
        "medianEncoderFps": statistics.median(r[7] for r in rows),
    }


def _exercise(width, full, video, monitor):
    command, env = pair_worker.sandbox_command("clash-go", "field_lab")
    rounds, interval = (72, 10) if full else (3, 0)
    command.extend(["/mihomo", str(width), str(rounds), str(interval)])
    with subprocess.Popen(
        command,
        env=env,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    ) as proc:
        try:
            if not select.select([proc.stdout], [], [], 40)[0]:
                raise TimeoutError
            ready = json.loads(proc.stdout.readline(128))
            if not ready.get("ready") or type(ready.get("child")) is not int:
                raise RuntimeError("launch")
            lab._emit(ready=True)
            report = _stats(
                proc,
                ready["child"],
                video,
                monitor,
                120 if full else 0,
                600 if full else 1,
            )
            out, _ = proc.communicate(timeout=20 if full else 45)
            if proc.returncode or len(out) > 8192:
                raise RuntimeError("probe")
            result = json.loads(out)
            if (
                result["limit"] != width
                or result["peerPeak"] != width
                or result["requests"] != rounds * 8
                or result["mixed"] != rounds
                or len(result["roundMs"]) != rounds
            ):
                raise RuntimeError("counts")
            if full:
                steady = result["roundMs"][12:]
                result["steadyRoundMedianMs"] = statistics.median(steady)
                result["steadyRoundMaxMs"] = max(steady)
            lab._emit(result=result, sample=report)
        except BaseException:
            if proc.poll() is None:
                proc.kill()
            _, err = proc.communicate(timeout=4)
            frames = re.findall(rb'File "[^"]+", line (\d+)', err)
            lab._emit(childLines=list(map(int, frames[-4:])))
            raise


def _coexist(width, full, video):
    command, env = pair_worker.sandbox_command("monitor-go", "device_lab")
    with subprocess.Popen(
        [*command, "coexist"],
        env=env,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    ) as proc:
        try:
            if not select.select([proc.stdout], [], [], 40)[0]:
                raise TimeoutError
            if proc.stdout.readline(128) != b'{"ready": true}\n':
                raise RuntimeError("monitor not ready")
            _exercise(width, full, video, [lab.LOCAL / str(proc.pid)])
            out, err = proc.communicate(b"seal\n", timeout=50)
            if proc.returncode or len(out) > 8192:
                frames = re.findall(rb'File "[^"]+", line (\d+)', err)
                lab._emit(monitorLines=list(map(int, frames[-4:])))
                raise RuntimeError("monitor seal")
            lab._emit(syntheticMonitor=json.loads(out))
        finally:
            if proc.poll() is None:
                proc.kill()


def run() -> None:
    """A disconnected SSH master or lost original service ends the namespace."""
    stage, manifest, requested, source, identity = sys.argv[1:]
    width = int(requested)
    full = stage == "field"
    if (
        os.getpid() != 1
        or stage not in ("smoke", "field")
        or width not in (1, 2)
        or source not in ("stream", "installed")
        or not 256 * 1024 < lab._mem()["MemTotal"] <= 512 * 1024
        or not Path("/proc/device-tree/model")
        .read_bytes()
        .startswith(b"NanoKVM-Go")
    ):
        raise ValueError("Go+ required")
    # systemd reports host PIDs outside the isolated PID namespace. Verify
    # their identities against the supervisor's original procfs before use.
    units, monitor_pids, synthetic = json.loads(identity)
    if set(units) != set(lab.UNITS):
        raise ValueError("original units")
    lab._emit(videoPreflight=lab.encoding_window())
    video = phase_two_device.Video(lab, units)
    services, monitor = _services(full and not synthetic, monitor_pids)
    lab._isolate()
    entries = json.loads(sys.stdin.buffer.readline(131072))
    if sandbox.receive(entries) != manifest:
        raise ValueError("manifest")
    pair_worker.prepare()
    digest = _core(source == "stream")
    video.check()
    lab._emit(binarySha256=digest)
    done = threading.Event()
    threading.Thread(
        target=lab._watch, args=(services, video.source, done), daemon=True
    ).start()
    try:
        if synthetic:
            _coexist(width, full, video)
        else:
            _exercise(width, full, video, monitor)
    finally:
        done.set()


if __name__ == "__main__":
    try:
        run()
    except BaseException as error:
        tb = error.__traceback__
        lines = []
        while tb:
            lines.append(tb.tb_lineno)
            tb = tb.tb_next
        lab._emit(aborted=type(error).__name__, lines=lines[-6:])
        sys.exit(1)
