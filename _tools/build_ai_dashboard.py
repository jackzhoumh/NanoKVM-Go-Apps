"""Reproducible AI Dashboard runtime with a single-model archive gate."""

from __future__ import annotations

import argparse
import hashlib
import io
import json
import math
import os
import shutil
import subprocess
import tempfile
import zipfile
from pathlib import Path

if __package__:
    from _tools import app_archive, privacy_rules, shared_archive
    from _tools.ai_gateway import PRODUCT_SOAK_SECONDS
else:
    import app_archive
    import privacy_rules
    import shared_archive
    from ai_gateway import PRODUCT_SOAK_SECONDS

ROOT = Path(__file__).resolve().parents[1]
APP = ROOT / "ai-dashboard"
SCRIPT = "scripts/install.sh"
NAME = "ai-dashboard-1.0.0.zip"
LOCK = json.loads(
    Path(__file__).with_name("ai_dashboard_checksums.json").read_bytes()
)
SOURCES = (
    "main.py",
    "app.json",
    SCRIPT,
    "assets/web/app.js",
    "assets/web/index.html",
    "assets/web/style.css",
    *LOCK,
    *(
        f"dashboard/{k}.py"
        for k in (
            "__init__",
            "components",
            "fees",
            "history",
            "identity",
            "info",
            "install",
            "network",
            "probe",
            "relay",
            "rules",
            "screen",
            "server",
            "setup",
            "store",
            "web",
        )
    ),
    *shared_archive.FILES,
)
NATIVE = ("assets/bin/relay-armv7",)
TARGET_DEVICE = "Go+"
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


def sha(data: bytes) -> str:
    """Returns a lowercase SHA-256 for opaque bytes."""
    return hashlib.sha256(data).hexdigest()


def runtime() -> dict[str, bytes]:
    """Loads the device Python and web allowlist, without generating a ZIP."""
    result = {}
    for leaf in SOURCES:
        path = shared_archive.source(APP, leaf)
        if path.resolve() != path or not path.is_file():
            raise ValueError("运行文件缺失或不是普通文件")
        data = path.read_bytes()
        if leaf in LOCK and sha(data) != LOCK[leaf]:
            raise ValueError("开源资源校验失败")
        result[leaf] = data
    manifest, issues = privacy_rules.manifest_issues(
        result["app.json"], APP.name
    )
    if (
        issues
        or manifest.get("post_script") != SCRIPT
        or manifest.get("name") != "AI Dashboard"
        or manifest.get("version") != "1.0.0"
    ):
        raise ValueError("应用清单不匹配")
    return result


def native(folder: Path) -> dict[str, bytes]:
    """Rebuild only the pinned relay with its embedded prices."""
    if (
        subprocess.check_output(["go", "env", "GOVERSION"], text=True).strip()
        != "go1.27.5"
    ):
        raise ValueError("需要已核验的 Go 1.27.5")
    env = os.environ | dict(
        GOWORK="off",
        GOOS="linux",
        GOARCH="arm",
        GOARM="7",
        CGO_ENABLED="0",
        GOTOOLCHAIN="local",
        GOFLAGS="",
    )
    base = APP / "native"
    target = NATIVE[0]
    output = folder / Path(target).name
    subprocess.run(["go", "mod", "verify"], cwd=base, env=env, check=True)
    subprocess.run(
        [
            "go",
            "build",
            "-mod=readonly",
            "-trimpath",
            "-buildvcs=false",
            "-ldflags=-s -w",
            "-o",
            output,
            ".",
        ],
        cwd=base,
        env=env,
        check=True,
    )
    return {target: output.read_bytes()}


def candidate(*, rebuild: bool = True) -> dict[str, bytes]:
    """Only packaged programs and immutable assets enter the candidate."""
    files = runtime()
    if rebuild:
        if not shutil.which("go"):
            raise ValueError("实机验收和构建需要 Go 1.27.5")
        with tempfile.TemporaryDirectory() as tmp:
            recompiled = native(Path(tmp))
            if any(files[k] != v for k, v in recompiled.items()):
                raise ValueError("原生组件和锁定源码重建结果不同")
    if len(files) > 2048 or sum(map(len, files.values())) > 56 << 20:
        raise ValueError("超出实机隔离环境预算")
    return files


def mode(leaf: str) -> int:
    """Returns exact permissions for staging and distribution."""
    return 0o755 if leaf == SCRIPT or leaf in NATIVE else 0o644


def fingerprint(files: dict[str, bytes]) -> str:
    """Binds path, file mode and bytes for every installed file."""
    rows = [
        [k, mode(k), len(data), sha(data)] for k, data in sorted(files.items())
    ]
    return sha(json.dumps(rows, separators=(",", ":")).encode())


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


def verify_device(files: dict[str, bytes], report: dict) -> None:
    """Check a single physical result without authorizing an archive."""
    if report.get("device") not in ("Go", "Go+") or not report.get("run"):
        raise ValueError("缺少独立机型与实测记录")
    pin = fingerprint(files)
    if (
        report.get("schema") != 2
        or report.get("scope") != "campaign"
        or report.get("entryVerified") is not True
        or report.get("manifest") != pin
        or report.get("environment") != "device"
        or report.get("recovered") is not True
        or report.get("failures") != []
        or report.get("arch") != "armv7l"
        or not report.get("videoActive")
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
    if set(cases) != required or any(
        type(v) is not int or v != 30 for v in cases.values()
    ):
        raise ValueError("实机短测未完成")
    timings = report.get("timings", {})
    if set(timings) != set(cases):
        raise ValueError("缺少逐次观测")
    for case, items in timings.items():
        if len(items) != cases[case]:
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
    windows = report.get("windows", {})
    if set(windows) != set(WINDOWS):
        raise ValueError("缺少实机负载记录")
    for key, seconds in WINDOWS.items():
        periods = windows[key]
        if len(periods) != (1 if key == "soak" else 3):
            raise ValueError("负载轮数不完整")
        for row in periods:
            duration = row["duration"]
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
                not seconds <= duration < seconds + 10
                or row["samples"] < seconds
                or not 0 <= row["maxGap"] <= 3
                or len(row["trend"]) < seconds // 60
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


def qualify(files: dict[str, bytes], reports: list[dict]) -> None:
    """Require one complete run for the supported physical model."""
    if len(reports) != 1 or reports[0].get("device") != TARGET_DEVICE:
        raise ValueError("只接受当前 Go+ 机型的一份完整实测记录")
    verify_device(files, reports[0])


def build(files: dict[str, bytes], reports: list[dict]) -> bytes:
    """Creates the first archive only after complete, content-matched evidence."""
    qualify(files, reports)
    expected = set(SOURCES) | set(NATIVE)
    if set(files) != expected:
        raise ValueError("运行白名单错误")
    raw = io.BytesIO()
    with zipfile.ZipFile(raw, "w") as archive:
        for leaf, data in sorted(files.items()):
            entry = zipfile.ZipInfo(f"{APP.name}/{leaf}")
            entry.create_system = 3
            entry.external_attr = (0o100000 | mode(leaf)) << 16
            archive.writestr(entry, data, zipfile.ZIP_DEFLATED, compresslevel=9)
    raw.seek(0)
    shared_archive.verify(raw, APP)
    failures = app_archive.check(raw, NAME)
    if failures or len(raw.getvalue()) > 64 << 20:
        raise ValueError(sorted(failures) or "ZIP 超限")
    return raw.getvalue()


def main() -> None:
    """Prints the runtime digest by default. Requires one full device report."""
    parser = argparse.ArgumentParser()
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--reports", type=Path, nargs=1, metavar="GO_PLUS")
    mode.add_argument("--verify-device", type=Path)
    args = parser.parse_args()
    has_go = bool(shutil.which("go"))
    if not has_go and not args.reports:
        print("当前未发现 Go，仅检查已锁定的运行文件，未重建原生程序")
    files = candidate(rebuild=has_go or bool(args.reports))
    print("运行文件", len(files), "字节", sum(map(len, files.values())))
    print("SHA-256", fingerprint(files))
    if args.verify_device:
        report = json.loads(args.verify_device.read_bytes())
        verify_device(files, report)
        print(report["device"], "单机数据核验通过，不创建安装 ZIP")
        return
    if not args.reports:
        print("仅核验运行文件，不创建安装 ZIP")
        return
    data = build(files, [json.loads(p.read_bytes()) for p in args.reports])
    out = ROOT / "dist"
    if out.resolve() != out:
        raise ValueError("发布目录禁止链接")
    out.mkdir(exist_ok=True)
    with (out / NAME).open("xb") as f:
        f.write(data)
        f.flush()
        os.fsync(f.fileno())
    print(NAME, sha(data))


if __name__ == "__main__":
    main()
