"""Short synthetic cold starts without installing a package or starting a campaign."""

from __future__ import annotations

import argparse
import io
import json
import subprocess
import zipfile
from pathlib import Path

from _tools import ai_dashboard_benchmark as legacy
from _tools import build_ai_dashboard as dashboard
from _tools import build_clash, build_dice, build_monitor, build_pet
from _tools import build_voice_record as voice
from _tools import functional_device, startup_lab

HERE = Path(__file__).resolve().parent


BUILDERS = {
    "clash-go": build_clash,
    "monitor-go": build_monitor,
    "dice-go": build_dice,
    "pet-go": build_pet,
    "voice-record": voice,
}


def payload(app: str, *, runtime: bool = False) -> tuple[str, bytes]:
    """Build the checked application and lab manifest for a private tmpfs."""
    if app == "ai-dashboard":
        files = {
            "app/" + key: (dashboard.mode(key), raw)
            for key, raw in dashboard.candidate().items()
        }
    elif app == "voice-record" or runtime and app in BUILDERS:
        name, raw = BUILDERS[app].build()[:2]
        if raw != (HERE.parent / "dist" / name).read_bytes():
            raise ValueError("archive mismatch")
        with zipfile.ZipFile(io.BytesIO(raw)) as archive:
            files = {
                "app/" + item.filename.removeprefix(app + "/"): (
                    item.external_attr >> 16 & 0o777,
                    archive.read(item),
                )
                for item in archive.infolist()
            }
    else:
        raise ValueError("unsupported application")
    if runtime:
        helper = {
            "clash-go": "lab.py",
            "ai-dashboard": "test_dashboard.py",
        }.get(app)
        if helper:
            files["lab/" + helper] = (
                0o644,
                (HERE.parent / app / "tests" / helper).read_bytes(),
            )
    for leaf in (
        ("runtime_profile.py",)
        if runtime
        else ("startup_lab.py", "startup_panel.py")
    ):
        files["lab/" + leaf] = (0o644, (HERE / leaf).read_bytes())
    data, pin, _ = functional_device.pack(files, None)
    return pin, data


def collect(args: argparse.Namespace) -> list[dict]:
    """Run only the fixed isolated worker over an existing verified master."""
    runtime = getattr(args, "runtime", False)
    pin, body = payload(args.app, runtime=runtime)
    sdk = dashboard.sha((HERE.parent / "_sdk/appbase.py").read_bytes())
    setup = "import sys,types,hashlib;"
    chunks = []
    for key in (
        "ai_dashboard_device",
        "ai_dashboard_product_worker",
        "startup_isolated_worker",
    ):
        data = (HERE / (key + ".py")).read_bytes()
        setup += (
            f"src=sys.stdin.buffer.read({len(data)});"
            f"assert hashlib.sha256(src).hexdigest()=='{dashboard.sha(data)}';"
        )
        if key == "startup_isolated_worker":
            setup += "exec(src)"
        else:
            setup += (
                f"m=types.ModuleType('{key}');sys.modules[m.__name__]=m;"
                "exec(src,m.__dict__);"
            )
        chunks.append(data)
    command = [
        "unshare",
        "--mount",
        "--pid",
        "--ipc",
        "--net",
        "--uts",
        "--fork",
        "--propagation",
        "private",
        "python3",
        "-I",
        "-B",
        "-u",
        "-c",
        setup,
        args.app,
        pin,
        sdk,
        args.video,
        "runtime" if runtime else "startup",
    ]
    proc = subprocess.run(
        legacy._ssh(args, command),
        input=b"".join(chunks) + body,
        capture_output=True,
        timeout=550,
    )
    rows = [json.loads(line) for line in proc.stdout.splitlines()]
    if (
        proc.returncode
        or not rows
        or rows[-1].get("manifest") != pin
        or len(rows[-1].get("trials", []))
        != (3 if runtime else 4 if args.app == "ai-dashboard" else 2)
    ):
        rows.append({"incomplete": True})
    return rows


def _valid_runtime(app, trials):
    return (
        app in (*BUILDERS, "ai-dashboard")
        and len(trials) == 3
        and all(
            t.get("app") == app
            and t.get("count") == 600
            and t.get("seconds", 0) >= 60
            and all(
                type(t.get(k)) in (int, float) and t[k] > 0
                for k in ("cpuUs", "p95Us", "peakPssKiB", "peakRssKiB")
            )
            for t in trials
        )
    )


def passed(rows: list[dict], *, runtime: bool = False) -> bool:
    """Judge only the isolated smoke test, never authorize a package."""
    if not rows or any("incomplete" in r or "aborted" in r for r in rows):
        return False
    last = rows[-1]
    resources = last.get("resources", {})
    active = last.get("group")
    trials = last.get("trials", [])
    return (
        last.get("exit") == 0
        and active in ("on", "off")
        and resources.get("samples", 0) > 0
        and resources.get("minFreeKiB", 0) >= 65536
        and resources.get("vin", 0) > 0
        and resources.get("lost") == 0
        and (
            resources.get("encoded", 0) > 0
            if active == "on"
            else resources.get("encoded") == 0
        )
        and (
            _valid_runtime(last.get("application"), trials)
            if runtime
            else (
                last.get("application") in ("ai-dashboard", "voice-record")
                and [trial.get("mode") for trial in trials]
                == (
                    ["first", "restart", "boot", "hot"]
                    if last["application"] == "ai-dashboard"
                    else ["first", "restart"]
                )
                and all(
                    trial.get("app") == last["application"]
                    and startup_lab.passed(trial)
                    for trial in trials
                )
            )
        )
    )


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("app", choices=(*BUILDERS, "ai-dashboard"))
    cli.add_argument(
        "--runtime", action="store_true", help="three isolated 60 s samples"
    )
    cli.add_argument("--target", required=True)
    cli.add_argument("--socket", type=Path, required=True)
    cli.add_argument("--video", choices=("on", "off"), required=True)
    args = cli.parse_args()
    if not args.runtime and args.app not in ("voice-record", "ai-dashboard"):
        cli.error("use --runtime for this application")
    rows = collect(args)
    print(json.dumps(rows, ensure_ascii=False))
    if not passed(rows, runtime=args.runtime):
        raise SystemExit(1)
