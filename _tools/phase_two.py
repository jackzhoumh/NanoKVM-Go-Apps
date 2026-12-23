"""Host-side time budget and evidence for a bounded two-application field run."""

from __future__ import annotations

import argparse
import fcntl
import hashlib
import json
import math
import os
import runpy
import subprocess
import sys
import threading
import time
from contextlib import contextmanager
from pathlib import Path

from _tools import (
    ai_dashboard_benchmark,
    ai_dashboard_device,
    clash_acceptance,
    pair_device,
    phase_two_device,
)

ROOT = Path(__file__).resolve().parents[1]
WORK_LIMIT = 100 * 60
HARD_LIMIT = 120 * 60
STAGES = (
    (480, "preflight"),
    (1200, "idle"),
    (2220, "deployment"),
    (3300, "monitor"),
    (4020, "single"),
    (4740, "dual"),
    (5640, "network"),
    (WORK_LIMIT, "recovery"),
    (6900, "cleanup"),
    (HARD_LIMIT, "comparison"),
)


def _clock():
    # CLOCK_BOOTTIME includes host suspend and ignores wall-clock corrections.
    return time.clock_gettime(time.CLOCK_BOOTTIME)


def _boot():
    return hashlib.sha256(
        Path("/proc/sys/kernel/random/boot_id").read_bytes()
    ).hexdigest()


def _save(path, obj):
    with path.open("x", encoding="utf-8") as f:
        json.dump(obj, f, sort_keys=True, allow_nan=False)
        f.flush()
        os.fsync(f.fileno())


def _passed(result):
    return all(
        result.get(key) is not False
        for key in ("equal", "inBudget", "complete")
    )


class Budget:
    """One local, non-renewable budget shared by all devices and retries."""

    def __init__(self, root: Path):
        self.root = root.resolve()
        if self.root.is_relative_to(ROOT) or self.root.stat().st_mode & 0o077:
            raise ValueError("使用工程外专用私有目录")
        self.start = self.root / "start.json"
        self.log = self.root / "events.jsonl"

    def begin(self) -> None:
        """Reserve the sole start marker before the first device action."""
        _save(self.start, {"boot": _boot(), "begin": _clock()})

    def elapsed(self) -> float:
        """Return elapsed seconds. Refuse resumed sessions across host boots."""
        marker = json.loads(self.start.read_bytes())
        delta = _clock() - marker["begin"]
        if marker["boot"] != _boot() or not math.isfinite(delta) or delta < 0:
            raise ValueError("单调时钟基准失效")
        return delta

    def status(self) -> dict:
        """Show only relative times and gates, never login or host information."""
        finished = self.root / "finished.json"
        if finished.exists():
            return json.loads(finished.read_bytes())
        age = self.elapsed()
        return {
            "elapsedSec": round(age, 3),
            "workRemainingSec": max(0, int(WORK_LIMIT - age)),
            "remainingSec": max(0, int(HARD_LIMIT - age)),
            "stage": next(
                (name for end, name in STAGES if age < end), "expired"
            ),
            "closed": False,
        }

    def reserve(self, seconds: int, cleanup: bool = False) -> float:
        """Reject work which would borrow cleanup time, including timeouts."""
        state = self.status()
        limit = state["remainingSec" if cleanup else "workRemainingSec"]
        if state["closed"] or seconds <= 0 or seconds > limit:
            raise TimeoutError("余额不足，禁止启动该任务")
        return min(seconds, limit)

    def _event(self, action, outcome):
        item = {
            "stage": action,
            "outcome": outcome,
            "elapsedSec": round(self.elapsed(), 3),
        }
        with self.log.open("a", encoding="utf-8") as f:
            f.write(json.dumps(item, sort_keys=True) + "\n")
            f.flush()
            os.fsync(f.fileno())

    @contextmanager
    def step(self, action: str, seconds: int, *, cleanup: bool = False):
        """Time one operation. No connection or retry can reset the budget."""
        with (self.root / "lock").open("a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            limit = self.reserve(seconds, cleanup)
            self._event(action, "start")
            deadline = _clock() + limit
            try:
                yield limit
                if _clock() > deadline:
                    raise TimeoutError("操作已超时")
            except BaseException as exc:
                self._event(action, type(exc).__name__)
                raise
            self._event(action, "complete")

    def finish(self) -> dict:
        """Freeze the field window after closing the temporary connection."""
        with (self.root / "lock").open("a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            state = self.status()
            if state["closed"]:
                return state
            state["closed"] = True
            state["workRemainingSec"] = state["remainingSec"] = 0
            state["inBudget"] = self.elapsed() <= HARD_LIMIT
            _save(self.root / "finished.json", state)
            return state


def read_remote(args, mode: str, timeout: float) -> dict:
    """Stream only the fixed read-only collector through an authenticated master."""
    src = b"import types,json,sys\n"
    for name, module in (
        ("checks", clash_acceptance),
        ("lab", ai_dashboard_device),
        ("field", phase_two_device),
    ):
        content = Path(module.__file__).read_bytes()
        src += f"{name}=types.ModuleType('{name}')\n".encode()
        src += f"exec({content!r},{name}.__dict__)\n".encode()
    if mode == "inspect":
        raw, _, hashes = pair_device.payload(ROOT / "dist")
        headers = json.loads(raw.split(b"\n", 1)[0])
        manifests = {
            name: json.loads((ROOT / name / "app.json").read_bytes())
            for name in ("clash-go", "monitor-go")
        }
        sdk = hashlib.sha256(
            (ROOT / "_sdk/appbase.py").read_bytes()
        ).hexdigest()
        src += (
            f"rows={headers!r}\nsdk={sdk!r}\nmanifest={manifests!r}\n".encode()
        )
    task = {
        "preflight": "checks.preflight() | field.readiness(lab)",
        "inspect": "field.installed(rows,sdk,manifests=manifest)",
        "mixed": "field.mixed(checks)",
        "baseline": "checks.baseline()",
        "checkpoint": "checks.baseline(policy=True)",
        "sample": "field.Video(lab).measure(checks,sys.argv[1],120,600)",
    }[mode]
    src += f"print(json.dumps({task},allow_nan=False))\n".encode()
    command = ["python3", "-I", "-B", "-u", "-", args.app]
    proc = subprocess.run(
        ai_dashboard_benchmark._ssh(args, command),
        input=src,
        capture_output=True,
        timeout=timeout,
        check=False,
    )
    if proc.returncode or len(proc.stdout) > 131072:
        raise RuntimeError("设备采集未完成")
    result = json.loads(proc.stdout)
    if mode == "inspect":
        result["archives"] = hashes
    return result


def probe_complete(report: dict) -> bool:
    """Require independent counters, video, timing and unchanged snapshots."""
    progress = report.get("videoPreflight")
    if (
        report.get("stage") not in ("field", "smoke")
        or not isinstance(progress, dict)
        or not all(
            type(progress.get(key)) is int and progress[key] > 0
            for key in ("vinFrames", "encodedFrames")
        )
    ):
        return False
    full = report["stage"] == "field"
    rounds = 72 if full else 3
    result = report.get("result", {})
    sample = report.get("sample", {})
    if report.get("synthetic"):
        monitor = report.get("syntheticMonitor", {})
        if (
            monitor.get("devices") != 11
            or not monitor.get("monitorOnly")
            or not monitor.get("paired")
            or not monitor.get("samples")
            or monitor.get("recordMs", 0) < (720000 if full else 1)
            or monitor.get("exports")
            != dict.fromkeys(("jsonl", "csv", "sqlite"), "ok")
        ):
            return False
    return (
        report.get("exit") == 0
        and "aborted" not in report
        and report.get("changed") == []
        and report.get("binarySha256") == report["expected"]
        and report.get("isolation", {}).get("loopback") is True
        and report.get("ready") is True
        and result.get("limit") == result.get("peerPeak") == report["width"]
        and result.get("mixed") == result.get("rounds") == rounds
        and result.get("requests") == 8 * rounds
        and len(result.get("roundMs", [])) == rounds
        and sample.get("minAvailableKiB", 0) >= 65536
        and sample.get("encodedFrames", 0) > 0
        and sample.get("vinFrames", 0) > 0
        and (
            not full
            or (
                sample.get("warmSeconds") == 120
                and sample.get("durationSeconds", 0) >= 600
                and sample.get("monitorPeakPssKiB", 0) > 0
            )
        )
    )


def probe(args, limit: int) -> dict:
    """Start one bounded namespace and recheck the host on every exit."""
    data, pin, hashes = pair_device.payload(ROOT / "dist", field=True)
    release = runpy.run_path(str(ROOT / "clash-go/modules/release.py"))
    ref = release["baseline"]("armhf")
    if args.archive:
        if args.archive.stat().st_size != ref["bytes"]:
            raise ValueError("内核包长度不符")
        archive = args.archive.read_bytes()
        if not release["matches"](archive, ref):
            raise ValueError("内核包校验失败")
        data += archive
    source = "stream" if args.archive else "installed"
    before = pair_device.snapshot(args)
    if before["tier"] != "Go+" or before["workers"]:
        raise RuntimeError("设备档位或隔离身份不符")
    identity = json.dumps(
        [before["services"], before["monitorPids"], args.synthetic_monitor]
    )
    cmd, script = pair_device._command(
        args, args.mode, pin, extra=[str(args.width), source, identity]
    )
    report = dict(
        stage=args.mode,
        synthetic=args.synthetic_monitor,
        width=args.width,
        source=source,
        archives=hashes,
        manifest=pin,
        expected=ref["expandedSha256"],
    )
    try:
        with subprocess.Popen(
            cmd,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
        ) as proc:
            timer = threading.Timer(limit - 90, proc.terminate)
            timer.start()
            try:
                try:
                    proc.stdin.write(script + data)
                    proc.stdin.flush()
                except BrokenPipeError:
                    # The supervisor can refuse isolation before the archive.
                    report["aborted"] = "earlyDisconnect"
                for line in proc.stdout:
                    if len(line) > 8192:
                        raise ValueError("未识别采样结果")
                    report.update(json.loads(line))
                report["exit"] = proc.wait(timeout=5)
            except (OSError, ValueError, subprocess.TimeoutExpired) as exc:
                report["aborted"] = type(exc).__name__
            finally:
                timer.cancel()
                if proc.poll() is None:
                    proc.kill()
    finally:
        after = pair_device.snapshot(args)
        report["changed"] = [k for k in before if before[k] != after.get(k)]
    report["complete"] = probe_complete(report)
    return report


def main() -> None:
    """CLI for the local clock, bounded device checks and final comparison."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "mode",
        choices=(
            "start",
            "status",
            "preflight",
            "inspect",
            "mixed",
            "report",
            "baseline",
            "checkpoint",
            "recheck",
            "compare",
            "sample",
            "smoke",
            "field",
            "finish",
        ),
    )
    parser.add_argument("--session", type=Path, required=True)
    parser.add_argument("--target")
    parser.add_argument("--socket", type=Path)
    parser.add_argument("--width", choices=(1, 2), type=int, default=1)
    parser.add_argument("--archive", type=Path)
    parser.add_argument("--synthetic-monitor", action="store_true")
    parser.add_argument("--real-browser", action="store_true")
    parser.add_argument(
        "--app",
        choices=("idle", "clash-go", "monitor-go", "both"),
        default="both",
    )
    args = parser.parse_args()
    os.umask(0o077)
    budget = Budget(args.session)
    if args.mode == "start":
        budget.begin()
    if args.mode in ("start", "status"):
        result = budget.status()
    elif args.mode == "finish":
        result = budget.finish()
    else:
        if not args.socket or not args.target:
            parser.error("缺少已核验的 SSH 复用连接")
        cleanup = args.mode in ("compare", "recheck")
        mode = {"compare": "baseline", "recheck": "checkpoint"}.get(
            args.mode, args.mode
        )
        seconds = {
            "sample": 780,
            "field": 930,
            "smoke": 250,
            "report": 250,
        }.get(mode, 60)
        with budget.step(args.mode, seconds, cleanup=cleanup) as limit:
            base = budget.root / f"{mode}.json"
            take = args.mode in ("baseline", "checkpoint")
            if take and base.exists():
                raise ValueError("不覆盖先前基线")
            if cleanup and not base.is_file():
                raise ValueError("缺少对应基线")
            if mode == "report":
                from _tools import phase_two_browser

                result = phase_two_browser.collect(args)
            elif mode in ("field", "smoke"):
                result = probe(args, limit)
            else:
                result = read_remote(args, mode, limit)
            if cleanup:
                result = clash_acceptance.difference(
                    json.loads(base.read_bytes()), result
                )
            if take:
                _save(base, result)
                result = clash_acceptance.difference(result, result)
                result["complete"] = result.pop("equal")
            else:
                _save(
                    budget.root / f"{args.mode}-{time.monotonic_ns()}.json",
                    result,
                )
            if not _passed(result):
                print(json.dumps(result, sort_keys=True, allow_nan=False))
                sys.exit(1)
    print(json.dumps(result, sort_keys=True, allow_nan=False))
    if not _passed(result):
        sys.exit(1)


if __name__ == "__main__":
    main()
