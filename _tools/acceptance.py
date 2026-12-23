"""Run separate local, functional and read-only Go+ acceptance stages.

Device modes require a preauthenticated SSH master. Nothing here installs
packages, changes network policy, reads history or starts a long campaign.
"""

import argparse
import hashlib
import io
import json
import os
import re
import subprocess
import sys
import zipfile
from pathlib import Path

from _tools import (
    ai_dashboard_benchmark,
    ai_dashboard_device,
    build_ai_dashboard,
    build_clash,
    build_monitor,
    functional_device,
    pair_device,
    phase_two_device,
)

ROOT = Path(__file__).resolve().parents[1]
BUILDERS = {
    "clash-go": build_clash,
    "monitor-go": build_monitor,
    **{k: b for k, (b, _) in functional_device.CASES.items()},
}
CANDIDATES = {**BUILDERS, "ai-dashboard": build_ai_dashboard}
APPS = tuple(CANDIDATES)


def _read(args, module, code: str) -> dict:
    src = Path(module.__file__).read_bytes()
    script = (
        'import json,types\nm=types.ModuleType("checks")\n'
        f"exec({src!r},m.__dict__)\nprint(json.dumps({code},allow_nan=False))"
    )
    raw = subprocess.run(
        ai_dashboard_benchmark._ssh(args, ["python3", "-I", "-B", "-"]),
        input=script.encode(),
        capture_output=True,
        timeout=45,
        check=True,
    )
    return json.loads(raw.stdout)


def preflight(args: argparse.Namespace, *, startup_off=False) -> dict:
    """Require a free lab, the Go+ resource tier and five live intervals."""
    before = pair_device.snapshot(args)
    if before["tier"] != "Go+" or before["workers"] or not all(before["video"]):
        raise RuntimeError("设备档、视频或隔离资源不满足条件")
    if startup_off:
        delta = _read(args, ai_dashboard_device, "m.stopped_window()")
        if (
            delta.get("active") is not False
            or type(delta.get("vinFrames")) is not int
            or delta["vinFrames"] <= 0
            or type(delta.get("encodedFrames")) is not int
            or delta["encodedFrames"] != 0
        ):
            raise RuntimeError("未确认输入推进及编码关闭")
        return {"device": "Go+", "source": before["video"], **delta}
    delta = _read(args, ai_dashboard_device, "m.encoding_window()")
    if not all(
        type(delta.get(key)) is int and delta[key] > 0
        for key in ("vinFrames", "encodedFrames")
    ):
        raise RuntimeError("输入或编码计数未增加")
    return {"device": "Go+", "source": before["video"], **delta}


def inspect(args: argparse.Namespace) -> dict:
    """Verify each installed member against the locally reproducible ZIP."""
    app = args.app
    name, raw = CANDIDATES[app].build()[:2]
    if (ROOT / "dist" / name).read_bytes() != raw:
        raise ValueError("当前源码和候选包不一致")
    return inspect_members(args, app, raw)


def inspect_members(args: argparse.Namespace, app: str, raw: bytes) -> dict:
    """Compare an authenticated installation with a verified archive."""
    if app not in APPS:
        raise ValueError("未知应用")
    with zipfile.ZipFile(io.BytesIO(raw)) as package:
        rows = [
            [
                "app/" + item.filename,
                (item.external_attr >> 16) & 0o777,
                item.file_size,
                hashlib.sha256(package.read(item)).hexdigest(),
            ]
            for item in package.infolist()
        ]
        manifest = json.loads(package.read(app + "/app.json"))
    sdk = hashlib.sha256((ROOT / "_sdk/appbase.py").read_bytes()).hexdigest()
    receipt = "install.json" if app == "clash-go" else "owner.json"
    result = _read(
        args,
        phase_two_device,
        f"m.installed({rows!r},{sdk!r},manifests={ {app: manifest}!r},"
        f"applications={[(app, receipt)]!r})",
    )
    row = result[app]
    result["archive"] = hashlib.sha256(raw).hexdigest()
    result["complete"] = (
        all(
            value is True
            for value in (
                result["sdkMatch"],
                row["present"],
                row["receipt"],
                row["manifestEquivalent"],
            )
        )
        and row["expected"] == len(rows) > 0
        and row["expected"] == row["matched"] + row["reorderedManifest"]
        and not any(row[key] for key in ("modeChanges", "unsafe", "missing"))
    )
    return result


def _run(folder, name, command, env=None):
    with (folder / (name + ".log")).open("xb") as output:
        rc = subprocess.run(
            command, cwd=ROOT, stdout=output, stderr=subprocess.STDOUT, env=env
        ).returncode
    print(name, "failed" if rc else "passed", flush=True)
    if rc:
        raise RuntimeError("检查失败，请查看私有目录中的阶段日志")


def local(args: argparse.Namespace) -> None:
    """Run the complete suites, independent browser checks and privacy audit."""
    counts = {}
    for name in ("_shared", "_tools", *APPS):
        voice = name == "voice-record"
        env = os.environ.copy()
        paths = [
            ".",
            "_sdk",
            name,
            name + "/tests",
            args.voice_path if voice else env.get("PYTHONPATH", ""),
        ]
        env["PYTHONPATH"] = os.pathsep.join(filter(None, paths))
        _run(
            args.output,
            name,
            [
                args.voice_python if voice else sys.executable,
                "-B",
                "-m",
                "unittest",
                "discover",
                "-s",
                name + "/tests",
                "-v",
            ],
            env,
        )
        log = (args.output / (name + ".log")).read_bytes()
        match = re.search(rb"^Ran ([1-9][0-9]*) tests? in .+?$", log, re.M)
        if not match or log.strip().splitlines()[-1] != b"OK":
            raise RuntimeError("没有运行完整测试或存在跳过项")
        counts[name] = int(match[1])
    _save(args.output, "suites", counts)
    host = [sys.executable, "-B"]
    _run(
        args.output,
        "archives",
        [
            *host,
            "-m",
            "_tools.verify_candidates",
            "--browser",
            "--voice-python",
            args.voice_python,
            "--voice-path",
            args.voice_path,
        ],
    )
    env = os.environ.copy()
    env["PYTHONPATH"] = os.pathsep.join(
        filter(
            None,
            [
                ".",
                "_sdk",
                "ai-dashboard",
                "ai-dashboard/tests",
                env.get("PYTHONPATH"),
            ],
        )
    )
    _run(
        args.output,
        "dashboard-browser",
        [*host, "ai-dashboard/tests/browser.py"],
        env,
    )
    _run(args.output, "design", [*host, "_tools/check_design.py"])
    _run(args.output, "privacy", [*host, "_tools/check_privacy.py"])


def _save(folder, key, result):
    with (folder / (key + ".json")).open("x") as stream:
        json.dump(result, stream, allow_nan=False, sort_keys=True)


def functional(args: argparse.Namespace) -> None:
    """Keep each experiment separate and stop on a failed precondition."""
    ssh = ["--target", args.target, "--socket", str(args.socket)]
    host = [sys.executable, "-B", "-m"]
    pair = [*host, "_tools.phase_two"]
    output = args.output
    session = output / "pair"

    def run(key, cmd):
        _save(output, key + "-video", preflight(args))
        _run(output, key, [*cmd, *ssh])

    if args.app in ("all", "pair"):
        session.mkdir(mode=0o700)
        location = ["--session", str(session)]
        _run(output, "start", [*pair, "start", *location])
        try:
            for width in ("1", "2"):
                run(
                    "pair-" + width,
                    [
                        *pair,
                        "smoke",
                        *location,
                        "--width",
                        width,
                        "--synthetic-monitor",
                        "--archive",
                        str(args.archive),
                    ],
                )
            run("report", [*pair, "report", *location])
        finally:
            _run(output, "finish", [*pair, "finish", *location])
    for app in functional_device.CASES:
        if args.app in ("all", app):
            run(app, [*host, "_tools.functional_device", "--app", app])
    if args.app in ("all", "ai-dashboard"):
        run(
            "dashboard",
            [
                *host,
                "_tools.ai_dashboard_product",
                "--device",
                "Go+",
                "--functional-only",
                "--output",
                str(output / "dashboard.json"),
            ],
        )


def main() -> None:
    """Select a stage explicitly. Never overwrite earlier evidence."""
    parser = argparse.ArgumentParser(description=__doc__)
    modes = parser.add_subparsers(dest="mode", required=True)
    host = modes.add_parser("local")
    host.add_argument("--voice-python", required=True)
    host.add_argument("--voice-path", default="")
    probe = modes.add_parser("preflight")
    probe.add_argument(
        "--startup-off", action="store_true", help="仅预检未开流启动环境"
    )
    tree = modes.add_parser("inspect")
    tree.add_argument("--app", required=True, choices=CANDIDATES)
    short = modes.add_parser("functional")
    short.add_argument(
        "--app",
        required=True,
        choices=("pair", *functional_device.CASES, "ai-dashboard", "all"),
    )
    short.add_argument("--archive", type=Path)
    for stage in (short, probe, tree):
        stage.add_argument("--socket", required=True, type=Path)
        stage.add_argument("--target", required=True)
    for stage in (host, short):
        stage.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    os.umask(0o077)
    if args.mode in ("inspect", "preflight"):
        result = (
            inspect(args) if args.mode == "inspect"
            else preflight(args, startup_off=args.startup_off)
        )
        print(json.dumps(result, allow_nan=False))
        if result.get("complete") is False:
            raise SystemExit(1)
        return
    if (
        args.mode == "functional"
        and args.app in ("all", "pair")
        and (not args.archive or not args.archive.is_file())
    ):
        parser.error("联测需要已核验的 ARMv7 压缩包")
    if args.output.resolve().is_relative_to(ROOT):
        parser.error("结果仅可存入工程外的新目录")
    args.output = args.output.resolve()
    args.output.mkdir(mode=0o700)
    if args.mode == "local":
        local(args)
    else:
        functional(args)


if __name__ == "__main__":
    main()
