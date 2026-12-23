"""Independent RelayKit process measurements, not NanoKVM acceptance."""

from __future__ import annotations

import hashlib
import json
import socket
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from types import SimpleNamespace

from . import host_lab, runtime, traffic


def run(arch, mode):
    runtime.check_isolation()
    cmd = ["/relay", "/job/relay.sock"]
    if arch == "armv7":
        cmd[:0] = ["/qemu-arm", "-cpu", "cortex-a15"]
    fleet = SimpleNamespace(
        keys=[runtime.key() for _ in range(8)], clients=[], previous=[]
    )
    with traffic.Lab(fleet) as lab:
        for i in range({"start": 10, "idle": 3, "load": 1}[mode]):
            start = time.monotonic()
            proc = subprocess.Popen(
                cmd,
                env={
                    "GOMAXPROCS": "2",
                    "GOMEMLIMIT": "48MiB",
                    "SSL_CERT_FILE": "/job/ca.crt",
                    "SSL_CERT_DIR": "/job",
                },
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            try:
                for _ in range(1000):
                    if Path("/job/relay.sock").is_socket():
                        break
                    if proc.poll() is not None:
                        raise RuntimeError("start")
                    time.sleep(0.005)
                with socket.socket(socket.AF_UNIX) as s:
                    s.connect("/job/relay.sock")
                ready = round(1000 * (time.monotonic() - start), 3)
                runtime.check_process(proc.pid)
                print(json.dumps({"readyMs": ready}), flush=True)
                if mode == "idle":
                    measure(proc, lab, 0, 600)
                if mode == "load":
                    for width in (1, 2, 4):
                        for _ in range(3):
                            measure(proc, lab, width, 60)
            finally:
                proc.terminate()
                proc.wait(10)
            if (
                proc.returncode
                or lab.errors
                or Path("/job/relay.sock").exists()
            ):
                raise RuntimeError(
                    (
                        "unclean exit",
                        proc.returncode,
                        bool(lab.errors),
                        Path("/job/relay.sock").exists(),
                    )
                )


def measure(proc, lab, width, duration):
    start = time.monotonic()
    rows = []

    def drive(i):
        completed = []
        while time.monotonic() - start < duration:
            row = host_lab.run_case(lab, "gemini", "messages", True, i, "load")
            if row["issues"]:
                raise ValueError("bad stream")
            completed.append(row["firstMs"])
        return completed

    interval = 0.5 if width else 1
    initial = runtime.usage([proc.pid])
    with ThreadPoolExecutor(max_workers=max(1, width)) as pool:
        jobs = [pool.submit(drive, i) for i in range(width)]
        for i in range(int(duration / interval) + 1):
            time.sleep(max(0, start + i * interval - time.monotonic()))
            row = runtime.usage([proc.pid])
            row[0] -= initial[0]
            row[1] -= initial[1]
            rows.append(row)
        calls = [ms for job in jobs for ms in job.result()]
    print(
        json.dumps(
            dict(
                width=width,
                seconds=duration,
                samples=rows,
                firstMs=calls,
                tickHz=runtime.TICKS,
            )
        ),
        flush=True,
    )


def main():
    import argparse

    from . import host_check

    parser = argparse.ArgumentParser()
    parser.add_argument("host", type=Path)
    parser.add_argument("--emulator", type=Path)
    parser.add_argument(
        "--mode", choices=["start", "idle", "load"], required=True
    )
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    cmd = host_check.command(args.host.resolve(), args.emulator, 1)
    cmd[-3] = "ai_gateway.host_resources"
    cmd[-1] = args.mode
    with args.output.open("x") as out:
        digest = hashlib.sha256(args.host.read_bytes()).hexdigest()
        print(json.dumps({"sha256": digest}), file=out, flush=True)
        subprocess.run(cmd, stdout=out, timeout=2100, check=True)


if __name__ == "__main__":
    if len(sys.argv) == 3 and sys.argv[1] in ("amd64", "armv7"):
        run(*sys.argv[1:])
    else:
        main()
