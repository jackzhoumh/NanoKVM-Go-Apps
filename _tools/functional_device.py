"""Check Dice, Voice Record or Pet in a disposable device namespace."""

import argparse
import ast
import hashlib
import io
import json
import subprocess
import threading
import zipfile
from pathlib import Path

from _tools import build_dice, build_pet, build_voice_record, pair_device

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
CASES = {
    "dice-go": (build_dice, "test_dice.py"),
    "voice-record": (build_voice_record, "test_recording.py"),
    "pet-go": (build_pet, "test_family.py"),
}


def digest(data: bytes) -> str:
    """Return the digest used by the device receiver."""
    return hashlib.sha256(data).hexdigest()


def _package(app: str) -> tuple[dict, str]:
    """Load the exact runtime files shared by the isolated test drivers."""
    builder, _ = CASES[app]
    name, raw = builder.build()[:2]
    if (ROOT / "dist" / name).read_bytes() != raw:
        raise ValueError("候选包与源码不一致")
    archive = digest(raw)
    with zipfile.ZipFile(io.BytesIO(raw)) as package:
        files = {
            "app/"
            + item.filename: (
                (item.external_attr >> 16) & 0o777,
                package.read(item),
            )
            for item in package.infolist()
        }
    return files, archive


def payload(app: str) -> tuple[bytes, str, str | None]:
    """Check release bytes and retain the archive identity in memory."""
    files, archive = _package(app)
    _, test = CASES[app]
    files["lab/test_feature.py"] = (
        0o644,
        (ROOT / app / "tests" / test).read_bytes(),
    )
    files["lab/cases.py"] = (0o644, (HERE / "functional_cases.py").read_bytes())
    return pack(files, archive)


def _preview_payload() -> tuple[bytes, str, str | None]:
    files, archive = _package("dice-go")
    script = ROOT / "dice-go/tests/preview_timing.py"
    files["lab/cases.py"] = (0o644, script.read_bytes())
    return pack(files, archive)


def dice_previews(args: argparse.Namespace) -> dict:
    """Time ten fixed previews independently of the complete Dice suite."""
    if args.app != "dice-go":
        raise ValueError("需要 Dice 候选包")
    report = collect(args, _preview_payload())
    report["scope"] = "previewTiming"
    return report


def previews_passed(report: dict) -> bool:
    """Reject partial or timed-out preview runs even after later successes."""
    try:
        sample = report["sample"]
        result = sample["result"]
        trials = result["trials"]
        isolation = report["isolation"]
        if not (
            report["scope"] == "previewTiming"
            and report["app"] == "dice-go"
            and report["tier"] == "Go+"
            and report["environment"] == "isolated"
            and type(report["exit"]) is int
            and report["exit"] == 0
            and not report.get("aborted")
            and report["changed"] == []
            and isolation["loopback"] is True
            and sorted(isolation["private"])
            == ["ipc", "mnt", "net", "pid", "uts"]
            and sample["minFreeKiB"] >= 65536
            and sample["resourceSamples"] > 0
            and result["outcomes"] == 1296
            and result["bins"] == 16
            and len(trials) == 10
            and all(
                t["result"] == "exact"
                and type(t["wallMs"]) in (int, float)
                and 0 < t["wallMs"] <= 4000
                for t in trials
            )
        ):
            return False
        data, pin, archive = _preview_payload()
        return (
            report["runtime"] == pin
            and report["archive"] == archive
            and report["payload"] == digest(data)
        )
    except (KeyError, OSError, TypeError, ValueError, zipfile.BadZipFile):
        return False


def pack(files: dict, archive: str | None) -> tuple[bytes, str, str | None]:
    """Frame a checked runtime separately from the development tests."""
    rows, blocks, tree = [], [], []
    for name, (mode, data) in sorted(files.items()):
        rows.append([name, mode, len(data), digest(data)])
        blocks.append(data)
        if name.startswith("app/"):
            tree.append([name[4:], *rows[-1][1:]])
    pin = digest(json.dumps(tree, separators=(",", ":")).encode())
    return json.dumps(rows).encode() + b"\n" + b"".join(blocks), pin, archive


def collect(args: argparse.Namespace, prepared: tuple | None = None) -> dict:
    """Collect a guarded trial using a previously verified SSH connection."""
    data, pin, archive = prepared or payload(args.app)
    before = pair_device.snapshot(args)
    if before["tier"] != "Go+" or before["workers"] or not all(before["video"]):
        raise RuntimeError("测试身份或视频未就绪")
    cmd, source = pair_device._command(
        args, "functional", pin, extra=[args.app]
    )
    result = dict(
        app=args.app,
        tier=before["tier"],
        runtime=pin,
        archive=archive,
        payload=digest(data),
        environment="isolated",
    )
    try:
        with subprocess.Popen(
            cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE
        ) as proc:
            timer = threading.Timer(240, proc.terminate)
            timer.start()
            try:
                proc.stdin.write(source + data)
                proc.stdin.flush()
                for line in proc.stdout:
                    row = json.loads(line)
                    if row.get("app") == args.app and "sample" not in result:
                        result["sample"] = row["sample"]
                    elif "isolation" in row and "isolation" not in result:
                        result["isolation"] = row["isolation"]
                    else:
                        result["aborted"] = True
                result["exit"] = proc.wait(timeout=8)
            finally:
                timer.cancel()
                proc.stdin.close()
                if proc.poll() is None:
                    proc.terminate()
    finally:
        after = pair_device.snapshot(args)
        result["changed"] = [k for k in before if before[k] != after.get(k)]
    return result


def expected_methods(app: str) -> list[str]:
    """Read declared test identities without executing any test code."""
    builder, test = CASES[app]
    suite = ast.parse((builder.APP / "tests" / test).read_bytes())
    return sorted(
        f"{cls.name}.{node.name}"
        for cls in suite.body
        if isinstance(cls, ast.ClassDef)
        for node in cls.body
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
        and node.name.startswith("test_")
    )


def complete(result: dict) -> bool:
    """Verify the current archive, runtime, lab workload and executed cases."""
    if not isinstance(result, dict):
        return False
    app = result.get("app")
    if (
        not isinstance(app, str)
        or app not in CASES
        or result.get("tier") != "Go+"
        or result.get("environment") != "isolated"
        or result.get("exit") != 0
        or type(result.get("exit")) is not int
        or result.get("aborted")
        or result.get("changed") != []
    ):
        return False
    try:
        isolation = result["isolation"]
        sample = result["sample"]
        values = sample["result"]
        cases = expected_methods(app)
        if not (
            isolation["loopback"] is True
            and sorted(isolation["private"])
            == ["ipc", "mnt", "net", "pid", "uts"]
            and sample["minFreeKiB"] >= 65536
            and sample["resourceSamples"] > 0
            and sample["peakPssKiB"] > 0
            and values["tests"] == len(cases) > 0
            and len(set(cases)) == len(cases)
            and sorted(values["methods"]) == cases
            and values["successful"] is True
            and values["checks"] == []
            and values["failures"] == []
            and values["skipped"] == 0
        ):
            return False
        data, runtime, archive = payload(app)
        return (
            result["archive"] == archive
            and result["runtime"] == runtime
            and result["payload"] == digest(data)
        )
    except (OSError, KeyError, ValueError, TypeError, zipfile.BadZipFile):
        return False


def main() -> None:
    """Run one application. Print only the redacted summary."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--target", required=True)
    parser.add_argument("--socket", type=Path, required=True)
    parser.add_argument("--app", choices=CASES, required=True)
    parser.add_argument("--dice-previews", action="store_true")
    args = parser.parse_args()
    if args.dice_previews and args.app != "dice-go":
        parser.error("--dice-previews requires dice-go")
    result = dice_previews(args) if args.dice_previews else collect(args)
    print(json.dumps(result, allow_nan=False))
    judge = previews_passed if args.dice_previews else complete
    if not judge(result):
        raise SystemExit(1)


if __name__ == "__main__":
    main()
