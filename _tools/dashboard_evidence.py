"""Replay field observations independently from Dashboard packaging."""

import math

from _tools import build_ai_dashboard as build
from _tools.ai_gateway import PRODUCT_SCHEMA, PRODUCT_SOAK_SECONDS

WINDOWS = {
    "baseline": 600,
    "disabled": 600,
    "idle": 600,
    "load1": 60,
    "load2": 60,
    "load4": 60,
    "overlap4": 60,
    "soak": PRODUCT_SOAK_SECONDS,
}
# Never reinterpret two-hour historical campaigns as new, independent tests.
LEGACY_WINDOWS = WINDOWS | {"soak": 7200}
SECTIONS = ("protocol", *WINDOWS)


def required_cases() -> set[str]:
    """Return the exact protocol, accounting and fault matrix for a run."""
    formats = ("chat", "responses", "messages", "gemini")
    paths = ["xai", *(a + "-" + b for a in formats for b in formats)]
    required = {
        "refresh4",
        "refresh12",
        "refresh33",
        "refresh64",
        "direct4096",
        "direct65536",
        "relay4096",
        "relay65536",
        "reject",
        "cut",
        "denied",
        "unknown",
        "timeout",
        "cancel",
    }
    required.update(
        f"{pair}-{mode}{suffix}"
        for pair in paths
        for mode in ("plain", "stream")
        for suffix in ("", "-tools", "-image")
    )
    return required


def verify_case_timings(timings: dict, count: int) -> None:
    """Check the observation matrix independently of device admission."""
    if not isinstance(timings, dict) or set(timings) != required_cases():
        raise ValueError("缺少逐次观测")
    for case, items in timings.items():
        if not isinstance(items, list) or len(items) != count:
            raise ValueError("样本数量错误")
        for item in items:
            parts = [item] if case.startswith("refresh") else item
            if not isinstance(parts, list) or len(parts) != (
                1 if case.startswith("refresh") else 2
            ):
                raise ValueError("样本结构无效")
            if (
                not parts
                or parts[0] is None
                or any(
                    v is not None
                    and (
                        type(v) not in (int, float)
                        or not math.isfinite(v)
                        or v < 0
                    )
                    for v in parts
                )
            ):
                raise ValueError("样本无效")
            if "-stream" in case and (parts[1] is None or parts[1] > parts[0]):
                raise ValueError("缺少首段计时")


def verify_device(files: dict[str, bytes], report: dict) -> None:
    """Check only a full physical campaign without authorizing an archive."""
    _verify(files, report, "campaign")


def verify_functional(files: dict[str, bytes], report: dict) -> None:
    """Check the short functional run separately from the release gate."""
    _verify(files, report, "functional")


def verify_section(files: dict[str, bytes], report: dict, section: str) -> None:
    """Validate one independent test against the exact local candidate."""
    if section not in SECTIONS or report.get("device") != build.TARGET_DEVICE:
        raise ValueError("未知测试项或机型")
    if report.get("archive") != build.sha(build.checked_archive(files)):
        raise ValueError("分项报告与当前安装包不匹配")
    _verify(files, report, section)


def _verify(files: dict[str, bytes], report: dict, expected_scope: str) -> None:
    functional = expected_scope == "functional"
    independent = expected_scope in SECTIONS
    count = 1 if functional or expected_scope in WINDOWS else 30
    if report.get("device") not in ("Go", "Go+") or not report.get("run"):
        raise ValueError("缺少独立机型与实测记录")
    pin = build.fingerprint(files)
    if (
        report.get("schema") != PRODUCT_SCHEMA
        or report.get("scope") != expected_scope
        or report.get("entryVerified") is not True
        or report.get("manifest") != pin
        or report.get("environment") != "device"
        or report.get("recovered") is not True
        or report.get("failures") != []
        or report.get("arch") != "armv7l"
        or report.get("codec") != "h264"
        or report.get("videoActive") is not True
    ):
        raise ValueError("实机验证内容不完整或运行文件已变更")
    cases = report.get("cases", {})
    required = required_cases()
    progress = report.get("videoPreflight", {})
    if not all(
        type(progress.get(k)) is int and progress[k] > 0
        for k in ("vinFrames", "encodedFrames")
    ):
        raise ValueError("缺少视频负载预检")
    if expected_scope in WINDOWS:
        if cases or report.get("timings"):
            raise ValueError("分项不能混入其他协议结果")
    elif set(cases) != required or any(
        type(v) is not int or v != count for v in cases.values()
    ):
        raise ValueError("实机短测未完成")
    else:
        verify_case_timings(report.get("timings", {}), count)
    windows = report.get("windows", {})
    required_windows = set(WINDOWS)
    if independent:
        required_windows = set() if expected_scope == "protocol" else {expected_scope}
    elif functional:
        required_windows -= {"baseline", "soak"}
    if set(windows) != required_windows:
        raise ValueError("缺少实机负载记录")
    for key in required_windows:
        seconds = WINDOWS[key] if independent else LEGACY_WINDOWS[key]
        periods = windows[key]
        if len(periods) != (1 if independent or key == "soak" else 3):
            raise ValueError("负载轮数不完整")
        for row in periods:
            duration = row["duration"]
            # Baseline observer, then the worker and host, then a separate
            # HTTPS client throughout each load and endurance window.
            minimum = {"baseline": 1, "disabled": 2, "idle": 2}.get(key, 3)
            if (
                type(row.get("minProcesses")) is not int
                or row["minProcesses"] < minimum
            ):
                raise ValueError("缺少完整的进程树采样")
            if key.startswith(("load", "overlap")) or key == "soak":
                width = 1 if key == "soak" else int(key[-1])
                counts = row.get("batches", [])
                if (
                    len(counts) != 4
                    or any(type(n) is not int or n < 0 for n in counts)
                    or not sum(counts)
                    or sum(counts) * width != row["completed"]
                ):
                    raise ValueError("并发原始计数不完整")
                closest = row.get("closest", [])
                if (
                    row.get("observations") != row["completed"]
                    or len(closest) != min(4, row["completed"])
                    or any(
                        set(w)
                        != {
                            "start",
                            "writerStart",
                            "reserved",
                            "dispatch",
                            "upstream",
                            "read",
                            "flushed",
                            "client",
                            "last",
                        }
                        or not all(
                            type(v) in (int, float) and math.isfinite(v)
                            for v in w.values()
                        )
                        or w["upstream"] != 0
                        or not w["read"] <= w["client"] < w["last"]
                        or not w["start"]
                        <= w["writerStart"]
                        <= w["reserved"]
                        <= w["dispatch"]
                        <= 0
                        <= w["read"]
                        <= w["flushed"]
                        for w in closest
                    )
                ):
                    raise ValueError("缺少独立客户端的完整首段时序")
                observed = max(i for i, n in enumerate(counts, 1) if n)
                if (
                    observed != row["concurrency"]
                    or observed > width
                    or (key != "load4" and observed != width)
                ):
                    raise ValueError("未观测到要求的真实并发")
            if (
                not math.isfinite(duration)
                or duration <= 0
                or (not functional and not seconds <= duration < seconds + 10)
                or row["samples"] < (2 if functional else seconds)
                or not 0 <= row["maxGap"] <= 3
                or len(row["trend"]) < (1 if functional else seconds // 60)
                or not math.isfinite(row["cpuSeconds"])
                or row["minFreeKiB"] < 65536
                or row["video"] is not True
                or row["errors"] != 0
                or row["peakRssKiB"] <= 0
                or row["peakPssKiB"] <= 0
                or row["cpuSeconds"] < 0
                or (key == "soak" and row["completed"] < seconds // 10)
            ):
                raise ValueError("负载失败或监控样本缺失")


def verify_legacy(files: dict[str, bytes], reports: list[dict]) -> None:
    """Replay legacy two-hour receipts only. Never grants release status."""
    if len(reports) != 1 or reports[0].get("device") != build.TARGET_DEVICE:
        raise ValueError("只接受当前 Go+ 机型的一份完整实测记录")
    verify_device(files, reports[0])
