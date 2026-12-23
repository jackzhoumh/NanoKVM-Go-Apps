"""Fixed account, protocol and load scenarios for the private test lab."""

from __future__ import annotations

import json
import os
import sys
import time
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor

from .checks import (
    faults,
    followup,
    identity,
    network,
    sizes,
    stability,
    switching,
)
from .contracts import FORMATS, kind
from .features import features
from .measure import Window
from .runtime import CLOCK, PROVIDERS, TICKS, Fleet, check_isolation
from .traffic import Lab


def matrix(lab: Lab) -> Iterator[dict]:
    """Collects twelve directed conversions plus four native and xAI calls."""
    for dst in PROVIDERS:
        for src in FORMATS if dst != "xai" else ("responses",):
            for stream in (False, True):
                rows = [lab.request(src, dst, stream, i % 2) for i in range(30)]
                yield dict(src=src, dst=dst, stream=stream, rows=rows)
    yield dict(
        src="gemini",
        dst="messages",
        stream=True,
        variant="fullDelta",
        rows=[
            lab.request("gemini", "messages", True, i % 2, "fullDelta")
            for i in range(30)
        ],
    )


def load(lab: Lab) -> Iterator[dict]:
    """Measures traffic from independent callers at a fixed fragment cadence."""
    for width in (1, 2, 4):
        for number in range(3):
            lab.peak = 0
            win = Window(lab.fleet)
            deadline = win.start + 60

            def drive(lane):
                dst = ("chat", "messages", "gemini", "xai")[lane]
                results = []
                while CLOCK() < deadline:
                    entry = lab.request(
                        kind(dst), dst, True, len(results) % 2, "load", 4096
                    )
                    results.append(entry)
                    if entry[6]:
                        time.sleep(0.05)
                return results

            with ThreadPoolExecutor(width) as pool:
                futures = [pool.submit(drive, i) for i in range(width)]
                for tick in range(1, 121):
                    time.sleep(max(0, win.start + tick * 0.5 - CLOCK()))
                    win.sample()
                rows = [f.result() for f in futures]
            win.sample()
            yield dict(
                width=width,
                round=number + 1,
                ticks=TICKS,
                samples=win.rows,
                rows=rows,
                upstreamPeak=lab.peak,
            )


def run(arch: str, mode: str, phase: str) -> None:
    """Outputs only sanitized observations and the final cleanup receipt."""
    os.umask(0o077)
    check_isolation()
    stages = dict(
        faults=faults,
        followup=followup,
        network=network,
        stability=stability,
        switching=switching,
    )
    if phase in stages:
        worker = stages[phase]
        for row in worker(arch, mode):
            print(json.dumps(row, separators=(",", ":")), flush=True)
        return
    fleet = Fleet(arch, mode)
    with Lab(fleet) as lab:
        try:
            fleet.start()
            tasks = dict(
                matrix=matrix,
                load=load,
                identity=identity,
                features=features,
                sizes=sizes,
            )
            for row in tasks[phase](lab):
                print(json.dumps(row, separators=(",", ":")), flush=True)
                fleet.audit()
            fleet.check_ports()
        finally:
            stopped = fleet.stop()
        print(json.dumps(dict(stop=stopped, errors=dict(lab.errors))))


if __name__ == "__main__":
    run(*sys.argv[1:])
