"""One Go+ OEM installation trial. No release, saved input or long run."""

from __future__ import annotations

import argparse
import json
import os
import signal
import stat
import subprocess
import sys
import tempfile
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator

from _tools import dashboard_evidence as evidence
from _tools import acceptance
from _tools import ai_dashboard_benchmark as transport
from _tools import ai_dashboard_product as product
from _tools import build_ai_dashboard as build
from _tools import phase_two_device as device


def _connection(args: argparse.Namespace) -> tuple:
    """Bind the two short tests to the same private control socket."""
    info = args.socket.lstat()
    if not stat.S_ISSOCK(info.st_mode) or info.st_uid != os.getuid():
        raise ValueError("缺少本轮 SSH 主连接")
    return args.target, info.st_dev, info.st_ino, info.st_ctime_ns


def _short(args, files, path):
    trial = argparse.Namespace(
        target=args.target,
        socket=args.socket,
        device=build.TARGET_DEVICE,
        functional_only=True,
        output=path,
    )
    acceptance.preflight(trial)
    report = product.collect(trial, files)
    if report["device"] != build.TARGET_DEVICE:
        raise ValueError("临装仅限当前 Go+")
    evidence.verify_functional(files, report)
    return report["run"]


def _readback(args, files):
    rows = [
        [leaf, build.mode(leaf), len(blob), build.sha(blob)]
        for leaf, blob in sorted(files.items())
    ]
    manifest = json.loads(files["app.json"])
    script = Path(device.__file__).read_bytes()
    script += f"\ndashboard_readback({rows!r}, {manifest!r})\n".encode()
    cmd = transport._ssh(args, ["python3", "-I", "-B", "-"])
    data = subprocess.check_output(
        cmd, input=script, stderr=subprocess.PIPE, timeout=120
    )
    # Only app.json may be reserialized by Apps. The device checked its
    # complete object. Use the original byte representation for the digest.
    actual = {"app.json": files["app.json"]}
    offset = 0
    for leaf, _, size, digest in rows:
        if leaf == "app.json":
            continue
        blob = data[offset : offset + size]
        if len(blob) != size or build.sha(blob) != digest:
            raise ValueError("实装回读内容不匹配")
        actual[leaf] = blob
        offset += size
    if offset != len(data) or actual != files:
        raise ValueError("实装回读大小或成员异常")
    return actual


@contextmanager
def temporary_install(
    args: argparse.Namespace,
) -> Iterator[tuple[Path, str]]:
    """Yield a private copy of the existing ZIP and its hash only after a live Go+ short run.

    The caller installs the archive with Apps, checks the installed service
    and stops it before returning. Readback and replay require that the app
    remain installed until this context has exited.
    """
    folder = args.output.absolute()
    if folder != folder.resolve() or folder.is_relative_to(build.ROOT):
        raise ValueError("临装证据必须使用工程外无链接的新目录")
    folder.mkdir(mode=0o700)
    connection = _connection(args)
    files = build.candidate()
    run = _short(args, files, folder / "before.json")
    if connection != _connection(args) or files != build.runtime():
        raise ValueError("短测后连接或程序已变化")
    raw = build.checked_archive(files)
    digest = build.sha(raw)
    record = dict(
        scope="temporaryOem",
        release=False,
        manifest=build.fingerprint(files),
        archive=digest,
        beforeRun=run,
        entries=len(files),
    )
    acceptance._save(folder, "temporary", record)
    with tempfile.TemporaryDirectory(dir=folder, prefix="trial-") as tmp:
        path = Path(tmp) / build.NAME
        with path.open("xb") as stream:
            os.fchmod(stream.fileno(), 0o600)
            stream.write(raw)
        yield path, digest
        if path.is_symlink() or path.read_bytes() != raw:
            raise ValueError("临装包已变化")
    if connection != _connection(args) or files != build.runtime():
        raise ValueError("原厂安装后连接或程序已变化")
    checked = acceptance.inspect_members(args, build.APP.name, raw)
    acceptance._save(folder, "installed", checked)
    if not checked["complete"] or checked["archive"] != digest:
        raise ValueError("原厂安装核验失败")
    actual = _readback(args, files)
    after = _short(args, actual, folder / "after.json")
    if after == run or connection != _connection(args):
        raise ValueError("缺少同一连接下的独立复测记录")
    if files != build.runtime() or not acceptance.inspect_members(
        args, build.APP.name, raw
    )["complete"]:
        raise ValueError("复测后运行文件不一致")
    acceptance._save(folder, "replay", record | {"afterRun": after})


def _interrupt(signum, frame):
    raise KeyboardInterrupt


def main() -> int:
    """Wait for an explicit installation handoff. EOF cancels the trial."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--socket", type=Path, required=True)
    parser.add_argument("--target", required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    os.umask(0o077)
    signal.signal(signal.SIGTERM, _interrupt)
    signal.signal(signal.SIGHUP, _interrupt)
    try:
        with temporary_install(args) as (path, digest):
            print("临装专用", path.relative_to(args.output.absolute()), digest)
            print("原厂安装并验收后，停服保留安装目录，输入 replay", flush=True)
            if sys.stdin.readline().strip() != "replay":
                raise KeyboardInterrupt
    except (
        KeyboardInterrupt,
        OSError,
        RuntimeError,
        ValueError,
        KeyError,
        subprocess.SubprocessError,
    ) as exc:
        print("临装未完成，请复核设备和私有记录", type(exc).__name__)
        return 1
    print("同版回读与隔离复测通过，仍须原厂卸载和设备复核")
    return 0


if __name__ == "__main__":
    sys.exit(main())
