"""Developer-only build, isolated collection, packaging and offline replay."""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
import uuid
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from _tools import privacy_rules

from . import build
from .replay import ARCHES, COLUMNS, MODES, PHASES, SAMPLES, summarize
from .runtime import DOMAINS, HOST, address

IMAGE = (
    "ubuntu@sha256:"
    "562111b88caa79c71391c0c4d3c2114a7d5c35915c20561fd893cb1e07929e6b"
)
TOOLS = Path(__file__).resolve().parent
LIB = Path("/usr/lib/x86_64-linux-gnu")
DEFAULT = TOOLS.parents[1] / "docs/ai-dashboard/gateway-results.json"


def command(
    work: Path, arch: str, mode: str, phase: str, name: str
) -> list[str]:
    """Returns one lab invocation without network, device or writable binds."""
    if arch not in ARCHES or mode not in MODES or phase not in PHASES:
        raise ValueError("unknown scenario")
    binary = "armv7" if arch == "armv7" else "cli-proxy-api"
    build.verify(work / binary, build.ARTIFACTS[binary])
    build.elf(work / binary, arch)
    args = [
        "docker",
        "run",
        "--name",
        name,
        "--rm",
        "--pull=never",
        "--network=none",
        "--read-only",
        "--cap-drop=ALL",
        "--security-opt",
        "no-new-privileges",
        "--user",
        "62000:62000",
        "--log-driver",
        "none",
        "--pids-limit",
        "320",
        "--memory=1536m",
        "--memory-swap=1536m",
        "--ulimit",
        "core=0",
        "--tmpfs",
        "/job:rw,nosuid,nodev,noexec,size=64m,mode=700,uid=62000,gid=62000",
    ]
    host_tools = [
        Path("/usr/lib/python3.12"),
        Path("/usr/bin/python3.12"),
        Path("/usr/bin/openssl"),
        LIB / "libexpat.so.1",
    ]
    if phase == "network":
        host_tools.extend(
            [
                Path("/usr/bin/strace"),
                LIB / "libunwind-ptrace.so.0",
                LIB / "libunwind-x86_64.so.8",
                LIB / "libunwind.so.8",
            ]
        )
        args.extend(["--dns", HOST, "--dns-search=."])
    mounts = [(p, str(p)) for p in host_tools]
    mounts.extend([(work / binary, "/gateway"), (TOOLS, "/lab/ai_gateway")])
    if arch == "armv7":
        build.verify(work / build.QEMU, build.ARTIFACTS[build.QEMU])
        mounts.append((work / build.QEMU, "/qemu-arm"))
    for source, target in mounts:
        if "," in str(source):
            raise ValueError("ambiguous bind path")
        args.extend(
            ["--mount", f"type=bind,src={source},dst={target},readonly"]
        )
    measure = phase in {"startup", "idle"}
    if not measure:
        for i, domain in enumerate(DOMAINS):
            args.extend(["--add-host", domain + ":" + address(i)])
    script = "ai_gateway.measure" if measure else "ai_gateway.suite"
    args.extend(
        [
            "-w",
            "/lab",
            IMAGE,
            "python3.12",
            "-B",
            "-s",
            "-m",
            script,
            arch,
            mode,
            phase,
        ]
    )
    return args


def collect(work: Path, arch: str, mode: str, phase: str) -> None:
    """Keeps interrupted output separate from complete runs."""
    tag = "-".join((arch, mode, phase))
    scratch = work / "results"
    scratch.mkdir(mode=0o700, exist_ok=True)
    target = scratch / (tag + ".jsonl")
    if target.exists():
        raise FileExistsError("select an empty results directory")
    name = "ai-dashboard-lab-" + uuid.uuid4().hex
    args = command(work, arch, mode, phase, name)
    partial = target.with_suffix(".part")
    with partial.open("x") as stream:
        try:
            subprocess.run(
                args,
                check=True,
                stdout=stream,
                timeout=2200,
                stdin=subprocess.DEVNULL,
            )
        finally:
            # --rm handles ordinary exits. On interruption stop this run only.
            active = subprocess.check_output(
                [
                    "docker",
                    "ps",
                    "--filter",
                    "name=^/" + name + "$",
                    "--format",
                    "{{.Names}}",
                ],
                text=True,
                timeout=15,
            )
            if name in active.splitlines():
                subprocess.run(["docker", "stop", name], check=True, timeout=30)
    partial.rename(target)
    print(tag, "complete", file=sys.stderr, flush=True)


def suite(work: Path) -> None:
    """Runs the four idle series concurrently with the isolated traffic jobs."""
    build.inventory(work)
    with ThreadPoolExecutor(8) as pool:

        def batch(phase, modes=MODES):
            return [
                pool.submit(collect, work, arch, mode, phase)
                for arch in ARCHES
                for mode in modes
            ]

        idle = batch("idle")
        for task in batch("matrix"):
            task.result()
        for mode in MODES:
            load = batch("load", [mode])
            if mode == "pool":
                for phase in PHASES:
                    if phase not in {"idle", "matrix", "load"}:
                        for task in batch(phase):
                            task.result()
            for task in load:
                task.result()
        for task in idle:
            task.result()


def pack(work: Path, output: Path) -> None:
    """Checks all rows before archiving one anonymous evidence document."""
    result = {
        "schemaVersion": 1,
        "artifacts": build.inventory(work),
        "columns": COLUMNS,
        "samples": SAMPLES,
        "groups": {},
        "supplement": [],
    }
    folder = work / "results"
    for arch in ARCHES:
        for mode in MODES:
            group = arch + "-" + mode
            records = result["groups"][group] = {}
            for phase in PHASES:
                path = folder / f"{group}-{phase}.jsonl"
                records[phase] = [
                    json.loads(s)
                    for s in path.read_text(encoding="utf-8").splitlines()
                ]
    extra = folder / "supplement.json"
    if extra.exists():
        result["supplement"] = json.loads(extra.read_bytes())
    summarize(result)
    document = json.dumps(
        result, ensure_ascii=False, separators=(",", ":"), allow_nan=False
    )
    if privacy_rules.text_issues(document):
        raise ValueError("unsafe evidence document")
    with output.open("x", encoding="utf-8") as stream:
        stream.write(document + "\n")


def main() -> None:
    """Runs one explicit stage. Replay never downloads or invokes a binary."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "action",
        choices=[
            "prepare",
            "verify",
            "collect",
            "suite",
            "pack",
            "replay",
        ],
    )
    parser.add_argument("--work", type=Path)
    parser.add_argument("--arch", choices=ARCHES)
    parser.add_argument("--mode", choices=MODES)
    parser.add_argument("--phase", choices=PHASES)
    parser.add_argument("--report", type=Path, default=DEFAULT)
    args = parser.parse_args()
    if args.action == "replay":
        report = json.loads(args.report.read_bytes())
        print(json.dumps(summarize(report), indent=2, ensure_ascii=False))
        return
    if not args.work:
        parser.error("--work is required outside replay")
    work = args.work.resolve()
    if work.is_relative_to(TOOLS.parents[1]):
        parser.error("use a scratch directory outside the repository")
    if args.action == "prepare":
        build.fetch(work)
        build.build(work)
    if args.action in {"verify", "prepare"}:
        print(json.dumps(build.inventory(work), indent=2))
    elif args.action == "collect":
        if not (args.arch and args.mode and args.phase):
            parser.error("specify --arch, --mode and --phase")
        collect(work, args.arch, args.mode, args.phase)
    elif args.action == "suite":
        suite(work)
    elif args.action == "pack":
        pack(work, args.report)


if __name__ == "__main__":
    main()
