"""Run only the checked Clash and Monitor ZIPs on a private device loopback."""

import argparse
import hashlib
import io
import json
import subprocess
import threading
import zipfile
from pathlib import Path

from _tools import ai_dashboard_benchmark, build_clash, build_monitor

HERE = Path(__file__).resolve().parent


def payload(
    directory: Path, *, field=False, reporter=False
) -> tuple[bytes, str, dict]:
    """Check both archives, then add only the selected fixed test programs."""
    entries = {}
    hashes = {}
    for builder, script in (
        (build_clash, "probe_lab"),
        (build_monitor, "device_lab"),
    ):
        name, data = builder.build()[:2]
        if (directory / name).read_bytes() != data:
            raise ValueError("候选包已变化")
        hashes[name] = hashlib.sha256(data).hexdigest()
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            for f in z.infolist():
                entries["app/" + f.filename] = (
                    f.external_attr >> 16 & 0o777,
                    z.read(f),
                )
        test = builder.APP / "tests" / (script + ".py")
        entries["lab/" + test.name] = (0o644, test.read_bytes())
    if field:
        for name in ("lab.py", "field_lab.py"):
            path = build_clash.APP / "tests" / name
            entries["lab/" + name] = (0o644, path.read_bytes())
    if reporter:
        for name in ("field_exports.py", "field_report.py"):
            path = build_monitor.APP / "tests" / name
            entries["lab/" + name] = (0o644, path.read_bytes())
    headers = []
    blocks = []
    for path, (mode, raw) in sorted(entries.items()):
        headers.append([path, mode, len(raw), hashlib.sha256(raw).hexdigest()])
        blocks.append(raw)
    items = [(n[4:], *row) for n, *row in headers if n.startswith("app/")]
    pin = hashlib.sha256(
        json.dumps(items, separators=(",", ":")).encode()
    ).hexdigest()
    return json.dumps(headers).encode() + b"\n" + b"".join(blocks), pin, hashes


def _command(args, phase, pin, *, extra=()):
    raw = []
    code = ["import sys,types,hashlib"]
    names = [
        "ai_dashboard_device",
        "ai_dashboard_product_worker",
        "pair_worker",
    ]
    if phase in ("field", "smoke"):
        names.extend(["phase_two_device", "release", "phase_two_worker"])
    for name in names:
        path = HERE / (name + ".py")
        if name == "release":
            path = build_clash.APP / "modules/release.py"
        block = path.read_bytes()
        ident = name if name != names[-1] else "__main__"
        code.extend(
            [
                f"m=types.ModuleType({ident!r})",
                f"sys.modules[{name!r}]=m",
                f"source=sys.stdin.buffer.read({len(block)})",
                f"assert hashlib.sha256(source).hexdigest()=={hashlib.sha256(block).hexdigest()!r}",
                "exec(source,m.__dict__)",
            ]
        )
        raw.append(block)
    command = [
        "python3",
        "-I",
        "-B",
        "-u",
        "-c",
        ";".join(code),
        phase,
        pin,
        *extra,
    ]
    if phase in ("trial", "field", "smoke", "report", "functional"):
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
    return ai_dashboard_benchmark._ssh(args, command), b"".join(raw)


def snapshot(args):
    cmd, script = _command(args, "snapshot", "-")
    out = subprocess.check_output(cmd, input=script, timeout=40)
    return json.loads(out)["snapshot"]


def collect(args) -> dict:
    """Compare evidence before and after. Only an existing SSH master is used."""
    data, pin, hashes = payload(args.directory)
    before = snapshot(args)
    if before["workers"]:
        raise RuntimeError("测试身份已被占用")
    cmd, script = _command(args, "trial", pin)
    report = {
        "archives": hashes,
        "manifest": pin,
        "tier": before["tier"],
        "environment": "isolated",
        "applications": {},
    }
    try:
        with subprocess.Popen(
            cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE
        ) as proc:
            timer = threading.Timer(165, proc.terminate)
            timer.start()
            try:
                proc.stdin.write(script + data)
                proc.stdin.flush()
                for line in proc.stdout:
                    row = json.loads(line)
                    if "app" in row:
                        report["applications"][row["app"]] = row["sample"]
                    elif "isolation" in row:
                        report["isolation"] = row["isolation"]
                    else:
                        report["aborted"] = row.get("aborted", "unknown")
                report["exit"] = proc.wait(timeout=8)
            finally:
                timer.cancel()
                proc.stdin.close()
    finally:
        after = snapshot(args)
        report["changed"] = [
            key for key in before if after.get(key) != before[key]
        ]
        print("前后差异类别", report["changed"], flush=True)
    return report


def main() -> None:
    """Emit sanitized aggregates only. A partial report cannot pass."""
    parser = argparse.ArgumentParser()
    parser.add_argument("--target", required=True)
    parser.add_argument("--socket", type=Path, required=True)
    parser.add_argument("--directory", type=Path, default=HERE.parent / "dist")
    args = parser.parse_args()
    report = collect(args)
    print(json.dumps(report, sort_keys=True))
    if not complete(report):
        raise SystemExit(1)


def complete(report: dict) -> bool:
    """Rejects missing evidence, untested formats or nominal concurrency."""
    apps = report["applications"]
    if (
        report["changed"]
        or report["exit"]
        or "aborted" in report
        or not report.get("isolation", {}).get("loopback")
        or set(apps) != {"clash-go", "monitor-go"}
        or any(
            "error" in item or not item.get("resourceSamples")
            for item in apps.values()
        )
    ):
        return False
    probes = apps["clash-go"]["result"]
    record = apps["monitor-go"]["result"]
    return (
        len(probes) == 2
        and all(
            row["limit"] == row["peerPeak"] == i
            and row["requests"] == 24
            and len(row["roundMs"]) == 3
            for i, row in enumerate(probes, 1)
        )
        and record["paired"]
        and record["monitorOnly"]
        and record["devices"] == 11
        and record["samples"] > 0
        and record["exports"] == dict.fromkeys(("csv", "jsonl", "sqlite"), "ok")
    )


if __name__ == "__main__":
    main()
