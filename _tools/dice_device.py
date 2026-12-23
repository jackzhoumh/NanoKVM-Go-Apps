"""Collect redacted Dice evidence via an existing private SSH master."""

from __future__ import annotations

import argparse
import hashlib
import io
import json
import os
import stat
import subprocess
import threading
import zipfile
from pathlib import Path
from types import SimpleNamespace

from _tools import ai_dashboard_benchmark, build_dice

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
LIMITS = {
    "preflight": 90,
    "inspect": 90,
    "exercise": 120,
    "audit": 90,
    "readback": 180,
    "stop-probe": 100,
    "baseline": 900,
    "isolated": 1200,
    "coexist": 900,
    "soak": 1980,
    "recheck": 90,
    "retention": 90,
}


def digest(blob: bytes) -> str:
    """Return the lowercase SHA-256 of a byte string."""
    return hashlib.sha256(blob).hexdigest()


def package() -> tuple[dict, list, list]:
    """Pin the current ZIP byte for byte and hash each runtime member."""
    name, raw = build_dice.build()
    if (ROOT / "dist" / name).read_bytes() != raw:
        raise ValueError("当前源码与本地 Dice 包不符")
    rows, blocks = [], []
    with zipfile.ZipFile(io.BytesIO(raw)) as archive:
        for item in archive.infolist():
            data = archive.read(item)
            mode = item.external_attr >> 16 & 0o777
            rows.append(["app/" + item.filename, mode, len(data), digest(data)])
            blocks.append(data)
        manifest = json.loads(archive.read("dice-go/app.json"))
    pin = digest(
        json.dumps(
            [[name[4:], *rest] for name, *rest in rows], separators=(",", ":")
        ).encode()
    )
    return (
        {
            "sha256": digest(raw),
            "zipBytes": len(raw),
            "expandedBytes": sum(map(len, blocks)),
            "entries": len(rows),
            "tree": pin,
            "manifest": manifest,
            "sdk": digest((ROOT / "_sdk/appbase.py").read_bytes()),
        },
        rows,
        blocks,
    )


def _transport(session, stage, meta, rows, blocks):
    args = SimpleNamespace(
        target=(session / "target").read_text().strip(), socket=session / "ssh"
    )
    code = ["import sys,types,hashlib"]
    source = []
    for stem in (
        "ai_dashboard_device",
        "ai_dashboard_product_worker",
        "pair_worker",
        "phase_two_device",
        "clash_acceptance",
        "dice_load",
        "uninstall_audit",
        "dice_worker",
    ):
        blob = (HERE / (stem + ".py")).read_bytes()
        source.append(blob)
        code.extend(
            [
                f"m=types.ModuleType({stem!r})",
                f"sys.modules[{stem!r}]=m",
                f"raw=sys.stdin.buffer.read({len(blob)})",
                f"assert hashlib.sha256(raw).hexdigest()=={digest(blob)!r}",
                f"exec(compile(raw,{stem!r},'exec'),m.__dict__)",
            ]
        )
    code.append("m.main()")
    command = ["python3", "-I", "-B", "-u", "-c", ";".join(code), stage]
    if stage == "isolated":
        # Query on the host side of the PID namespace, before unshare.
        probe = (HERE / "ai_dashboard_device.py").read_bytes()
        check = ai_dashboard_benchmark._ssh(
            args,
            [
                "python3",
                "-I",
                "-B",
                "-c",
                "import sys;exec(sys.stdin.buffer.read(),ctx:={"
                "'__name__':'lab'});ctx['_emit'](units=ctx['_units']())",
            ],
        )
        units = subprocess.check_output(
            check, input=probe, timeout=30, stderr=subprocess.DEVNULL
        )
        command.append(json.dumps(json.loads(units)["units"]))
        command = [
            "unshare",
            "--mount",
            "--pid",
            "--net",
            "--ipc",
            "--uts",
            "--fork",
            "--propagation",
            "private",
            *command,
        ]
        for script in ("profile_local.py", "device_lab.py", "test_dice.py"):
            data = (ROOT / "dice-go/tests" / script).read_bytes()
            rows.append(["lab/" + script, 0o644, len(data), digest(data)])
            blocks.append(data)
    else:
        blocks = []
    header = json.dumps([meta, rows], separators=(",", ":")).encode() + b"\n"
    return (
        ai_dashboard_benchmark._ssh(args, command),
        b"".join([*source, header, *blocks]),
    )


def collect(session: Path, stage: str, output: Path) -> None:
    """Stream one run to a new private file, preserving partial samples."""
    if (
        session.resolve() != session
        or session.is_relative_to(ROOT)
        or session.stat().st_uid != os.getuid()
        or session.stat().st_mode & 0o077
        or not stat.S_ISSOCK((session / "ssh").lstat().st_mode)
        or output.resolve().parent != session
    ):
        raise ValueError("请使用工程外本用户独占的临时会话目录")
    meta, rows, blocks = package()
    command, data = _transport(session, stage, meta, rows, blocks)
    complete = False
    with output.open("x", encoding="utf-8") as journal:

        def record(event):
            journal.write(json.dumps(event, separators=(",", ":")) + "\n")
            journal.flush()

        record({"stage": stage, "archive": meta})
        with subprocess.Popen(
            command,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
        ) as proc:
            timer = threading.Timer(LIMITS[stage], proc.terminate)
            timer.start()
            try:
                proc.stdin.write(data)
                proc.stdin.flush()
                for line in proc.stdout:
                    event = json.loads(line)
                    record(event)
                    if "sample" in event:
                        sec = int(event["sample"]["sec"])
                        if sec % 60 == 0:
                            print(stage, sec, "s", flush=True)
                    elif "observation" in event:
                        print("设备核对完成", flush=True)
                    elif "work" not in event:
                        print(stage, next(iter(event)), flush=True)
                    if "aborted" in event:
                        print(event, flush=True)
                    complete = event.get("complete") is True
                if proc.wait(timeout=10) or not complete:
                    raise RuntimeError("设备任务未完成，请核对已保留记录")
            finally:
                timer.cancel()
                proc.stdin.close()
                if proc.poll() is None:
                    proc.terminate()


def main() -> None:
    """Collect a single stage with no stored login details in the report."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("stage", choices=LIMITS)
    parser.add_argument("--session", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    collect(args.session, args.stage, args.output)


if __name__ == "__main__":
    main()
