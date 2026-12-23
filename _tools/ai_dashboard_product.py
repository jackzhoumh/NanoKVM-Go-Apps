"""Collect independent Go+ evidence over an explicitly selected SSH master."""

from __future__ import annotations

import argparse
import json
import os
import secrets
import subprocess
import threading
from pathlib import Path

from _tools import dashboard_evidence as evidence
from _tools import ai_dashboard_benchmark as legacy
from _tools import build_ai_dashboard as build

HERE = Path(__file__).resolve().parent
TESTS = (
    "__init__",
    "runtime",
    "contracts",
    "features",
    "traffic",
    "product_lab",
    "device_load",
    "device_client",
    "entry_probe",
)


def inputs(files: dict[str, bytes]) -> tuple[list, list]:
    """Return separately hashed application and dev-only harness entries."""
    payload = {"app/" + k: (build.mode(k), v) for k, v in files.items()}
    for stem in TESTS:
        path = HERE / "ai_gateway" / (stem + ".py")
        payload["lab/ai_gateway/" + path.name] = (0o644, path.read_bytes())
    manifest = []
    blocks = []
    for name, (mode, raw) in sorted(payload.items()):
        manifest.append([name, mode, len(raw), build.sha(raw)])
        blocks.append(raw)
    return manifest, blocks


def _command(args, stage, pin):
    shared = legacy.AGENT.read_bytes()
    worker = (HERE / "ai_dashboard_product_worker.py").read_bytes()
    code = (
        "import sys,types,hashlib;"
        "module=types.ModuleType('ai_dashboard_device');"
        "sys.modules[module.__name__]=module;"
        f"raw=sys.stdin.buffer.read({len(shared)});"
        f"assert hashlib.sha256(raw).hexdigest()=='{build.sha(shared)}';"
        "exec(raw,module.__dict__);"
        f"raw=sys.stdin.buffer.read({len(worker)});"
        f"assert hashlib.sha256(raw).hexdigest()=='{build.sha(worker)}';"
        "exec(raw)"
    )
    command = ["python3", "-I", "-B", "-u", "-c", code, stage, pin]
    if stage in (*evidence.SECTIONS, "functional"):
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
            *command,
        ]
    return legacy._ssh(args, command), shared + worker


def _probe(args):
    command, source = _command(args, "probe", "-")
    data = subprocess.check_output(command, input=source, timeout=45)
    record = json.loads(data)["preflight"]
    if (
        record["device"] != args.device
        or not record["encoding"]
        or not record.get("codec")
        or record["codec"][0] != "h264"
        or not all(record["video"])
        or record["mounts"]
        or record["workers"]
    ):
        raise RuntimeError("设备档、视频负载或临时资源核验失败")
    return record


def collect(args, files: dict[str, bytes]) -> dict:
    """Return the verified receipt after durably saving a successful run."""
    if args.output.exists() or args.output.resolve().is_relative_to(build.ROOT):
        raise ValueError("使用工程外独立的新记录文件")
    scope = "functional" if args.functional_only else args.section
    if scope not in (*evidence.SECTIONS, "functional") or args.device != "Go+":
        raise ValueError("请选择 Go+ 验收项目")
    archive = build.sha(build.checked_archive(files))
    before = _probe(args)
    pin = build.fingerprint(files)
    command, source = _command(args, scope, pin)
    manifest, blocks = inputs(files)
    receipt = dict(
        run=secrets.token_hex(12),
        environment="device",
        scope=scope,
        archive=archive,
        device=args.device,
        arch=before["arch"],
        codec=before["codec"][0],
        videoActive=True,
        failures=[],
        windows={},
        cases={},
        recovered=False,
    )
    complete = False
    log = args.output.with_suffix(".jsonl")
    with log.open("x", encoding="utf-8") as journal:
        try:
            with subprocess.Popen(
                command, stdin=subprocess.PIPE, stdout=subprocess.PIPE
            ) as proc:
                watchdog = threading.Timer(
                    (
                        900
                        if args.functional_only
                        else 5400
                    ),
                    proc.terminate,
                )
                watchdog.start()
                try:
                    proc.stdin.write(source)
                    proc.stdin.write(json.dumps(manifest).encode() + b"\n")
                    for blob in blocks:
                        proc.stdin.write(blob)
                    proc.stdin.flush()
                    for line in proc.stdout:
                        event = json.loads(line)
                        journal.write(
                            json.dumps(event, separators=(",", ":")) + "\n"
                        )
                        journal.flush()
                        if "videoPreflight" in event:
                            receipt["videoPreflight"] = event["videoPreflight"]
                        if "aborted" in event:
                            raise RuntimeError("隔离测试中止")
                        if "progress" in event:
                            print(
                                event["progress"],
                                event["minutes"],
                                "min",
                                "最低可用 KiB",
                                event["minFreeKiB"],
                                flush=True,
                            )
                        if "window" in event:
                            name = event["window"]
                            receipt["windows"].setdefault(name, []).append(
                                event["metrics"]
                            )
                            print(name, "完成", flush=True)
                        if "cases" in event:
                            receipt["entryVerified"] = event.get(
                                "entryVerified", False
                            )
                            receipt["schema"] = event.get("schema")
                            receipt["cases"] = event["cases"]
                            receipt["timings"] = event["timings"]
                        if "idleCloses" in event:
                            receipt["idleCloses"] = event["idleCloses"]
                        if event.get("finished"):
                            complete = event["manifest"] == pin
                    if proc.wait() != 0 or not complete:
                        raise RuntimeError("实机验证未完成")
                finally:
                    watchdog.cancel()
                    proc.stdin.close()
        finally:
            try:
                after = _probe(args)
            except (
                OSError,
                ValueError,
                RuntimeError,
                subprocess.SubprocessError,
            ):
                journal.write('{"recovery":"unverified"}\n')
                raise RuntimeError("未能回读设备，恢复状态待复核") from None
            if before != after:
                # Record only public categories. Never export the raw
                # snapshots, service PIDs, addresses or listener identities.
                changed = [
                    key for key in (
                        "device", "arch", "units", "dirs", "video", "codec",
                        "encoding", "mounts", "listeners", "workers",
                    )
                    if before.get(key) != after.get(key)
                ]
                journal.write(
                    json.dumps({"recovery": "changed", "fields": changed})
                    + "\n"
                )
                raise RuntimeError("设备前后快照不一致，需核对现场")
    progress = receipt.get("videoPreflight", {})
    if not all(progress.get(k, 0) > 0 for k in ("vinFrames", "encodedFrames")):
        raise RuntimeError("缺少视频负载预检")
    receipt.update(recovered=True, manifest=pin)
    if args.functional_only:
        evidence.verify_functional(files, receipt)
    else:
        evidence.verify_section(files, receipt, scope)
    with args.output.open("x") as f:
        json.dump(receipt, f, separators=(",", ":"))
        f.flush()
        os.fsync(f.fileno())
    return receipt


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--device", choices=("Go+",), default="Go+")
    parser.add_argument("--target", required=True)
    parser.add_argument("--socket", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    modes = parser.add_mutually_exclusive_group(required=True)
    modes.add_argument("--section", choices=evidence.SECTIONS)
    modes.add_argument(
        "--functional-only",
        action="store_true",
        help="仅执行合成短测，不能计为独立长测",
    )
    args = parser.parse_args()
    collect(args, build.candidate())


if __name__ == "__main__":
    main()
