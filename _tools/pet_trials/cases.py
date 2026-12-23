"""Isolated, synthetic state and save comparisons for three pinned cores."""

import contextlib
import datetime
import io
import json
import os
import statistics
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from unittest.mock import patch


class Clock(datetime.datetime):
    moment = 0

    @classmethod
    def now(cls):
        return cls.fromtimestamp(86400 + cls.moment, datetime.timezone.utc)


def library_trial() -> dict:
    """Compare two file-backed instances under an injected clock."""
    from libvpet import libvpet

    with tempfile.TemporaryDirectory() as td, patch.object(
        libvpet, "datetime", Clock
    ):
        a, b = Path(td) / "one", Path(td) / "two"
        Clock.moment = 0
        x = libvpet.VirtualPet(a, "A")
        y = libvpet.VirtualPet(b, "B")
        before = x.data.copy()
        x.feed()
        initial = x.data != before
        for i in range(6):
            Clock.moment = i + 1
            x.status()
        y.status()
        ages = [x.data["age"], y.data["age"]]
        x.age_pet()
        Clock.moment = 7200
        x.feed()
        saved = libvpet.VirtualPet(a).data == x.data
        isolated = libvpet.VirtualPet(b).data["age"] == 0
        size = a.stat().st_size
        a.write_text("{")
        broken = libvpet.VirtualPet(a, "A")
        return dict(
            firstAction=initial,
            age=ages,
            roundTrip=saved,
            bytes=size,
            isolated=isolated,
            corruptReset=broken.data["age"] == 0,
        )


def python_trial() -> dict:
    """Measure rounding, clock rollback and an external state round trip."""
    from pymagotchi import pet

    with patch.object(pet, "time", lambda: Clock.moment):

        def compare(period):
            Clock.moment = 0
            a, b = pet.Pet("A", period), pet.Pet("B", period)
            for i in range(6):
                Clock.moment = i + 1
                a.update_stats()
            b.update_stats()
            return [a.stats["food"], b.stats["food"]], b

        default, _ = compare(2)
        slow, b = compare(10)
        keys = [
            k for k in ("load", "save", "load_pet", "save_pet") if hasattr(b, k)
        ]
        data = json.dumps(vars(b))
        c = pet.Pet("C", 10)
        vars(c).update(json.loads(data))
        restored = vars(c) == vars(b)
        b.feed(1)
        isolated = c.stats["food"] != b.stats["food"]
        Clock.moment = -6
        c.update_stats()
        return dict(
            default=default,
            slow=slow,
            persistence=keys,
            fixtureRoundTrip=restored,
            isolated=isolated,
            rollbackFood=c.stats["food"],
        )


def native_trial() -> dict:
    """Run the unmodified state and persistence code with synthetic callbacks."""
    return json.loads(subprocess.check_output(["/app/pet-go/epet"], timeout=4))


PYTHON_SAMPLE = """
import contextlib,io,sys,os,json
from pathlib import Path
p=Path("record")
if p.exists():p.unlink()
with contextlib.redirect_stdout(io.StringIO()):
    if sys.argv[1]=='libvpet':
        from libvpet.libvpet import VirtualPet
        a=VirtualPet(str(p),'A')
        a.status()
        a.feed()
        b=VirtualPet(str(p))
        assert b.data==a.data
    else:
        from pymagotchi import pet
        t=0
        pet.time=lambda:t
        a=pet.Pet('A')
        t+=6
        a.update_stats()
        a.feed(1)
        p.write_text(json.dumps(vars(a)))
        b=pet.Pet('B')
        vars(b).update(json.loads(p.read_text()))
        assert vars(a)==vars(b)
status=Path('/proc/self/status').read_text().splitlines()
peak=next(int(row.split()[1]) for row in status if row.startswith('VmHWM:'))
print(p.stat().st_size,peak)
"""


def main() -> None:
    """Compare thirty runs per fixture, then alternate new process launches."""
    if os.getuid() != 61091 or not Path("/job").is_dir():
        raise RuntimeError("wrong lab identity")
    os.chdir("/job")
    results = {}
    with contextlib.redirect_stdout(io.StringIO()):
        for n, f in [
            ("epet", native_trial),
            ("libvpet", library_trial),
            ("pymagotchi", python_trial),
        ]:
            data = []
            for _ in range(30):
                begin = time.monotonic_ns()
                r = f()
                data.append((time.monotonic_ns() - begin) // 1000)
            results[n] = dict(
                result=r,
                minimumUs=min(data),
                medianUs=statistics.median(data),
                maxUs=max(data),
            )
    trials = {k: [] for k in results}
    for i in range(30):
        for name in list(trials)[i % 3 :] + list(trials)[: i % 3]:
            cmd = (
                ["/app/pet-go/epet", "sample"]
                if name == "epet"
                else [sys.executable, "-s", "-B", "-c", PYTHON_SAMPLE, name]
            )
            t = time.monotonic_ns()
            p = subprocess.Popen(
                cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL
            )
            pid, status, usage = os.wait4(p.pid, 0)
            p.returncode = os.waitstatus_to_exitcode(status)
            size, peak = map(int, p.stdout.read().split())
            p.stdout.close()
            if p.returncode:
                raise RuntimeError("candidate failed")
            trials[name].append(
                [
                    (time.monotonic_ns() - t) // 1000,
                    round((usage.ru_utime + usage.ru_stime) * 1000000),
                    peak,
                    size,
                ]
            )
    for n, values in trials.items():
        results[n]["start"] = {
            k: [statistics.median(v), sorted(v)[28], max(v)]
            for k, v in zip(
                ["wallUs", "cpuUs", "rssKiB", "bytes"], zip(*values)
            )
        }
        results[n]["raw"] = values

    print(json.dumps(results))


if __name__ == "__main__":
    main()
