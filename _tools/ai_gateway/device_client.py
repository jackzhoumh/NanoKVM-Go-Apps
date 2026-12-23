"""Separate, unprivileged HTTPS client for the loopback device workload."""

from __future__ import annotations

import json
import os
import socket
import ssl
import sys
import threading
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace

from . import product_lab, runtime


def main() -> None:
    """Only accept synthetic tasks on a private pipe, never log request data."""
    runtime.check_process(os.getpid())
    if os.geteuid() == 0 or any(
        name != "lo" and not name.startswith("sit")
        for _, name in socket.if_nameindex()
    ):
        raise RuntimeError("client isolation missing")
    for n, host in enumerate(runtime.DOMAINS):
        if socket.gethostbyname_ex(host)[2] != [runtime.address(n)]:
            raise RuntimeError("client destination not isolated")
    lab = SimpleNamespace(
        client_tls=ssl.create_default_context(
            cafile=runtime.ROOT / "data/web.pem"
        ),
        vendor_tls=ssl.create_default_context(cafile=runtime.ROOT / "ca.crt"),
    )
    lock = threading.Lock()

    def emit(msg):
        with lock:
            print(json.dumps(msg, allow_nan=False), flush=True)

    def measure(index, job, barrier):
        def signal():
            emit({"first": index})

        try:
            return product_lab.measure(lab, job, signal, barrier)
        except Exception as error:
            return {"error": type(error).__name__}

    with ThreadPoolExecutor(max_workers=4) as pool:
        emit({"ready": True})
        for line in sys.stdin.buffer:
            jobs = json.loads(line)
            if not 1 <= len(jobs) <= 4:
                raise ValueError("invalid width")
            barrier = threading.Barrier(len(jobs)) if len(jobs) > 1 else None
            futures = [
                pool.submit(measure, i, job, barrier)
                for i, job in enumerate(jobs)
            ]
            emit({"rows": [f.result() for f in futures]})


if __name__ == "__main__":
    main()
