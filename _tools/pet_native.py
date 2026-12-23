"""Rebuild the pinned Pet kernel for armhf and the development interpreter."""

import argparse
import hashlib
import json
import subprocess
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
APP = HERE.parent / "pet-go"
SOURCE = APP / "native"
TARGETS = {
    "arm-linux-gnueabihf": APP / "assets/bin/epet-armv7.so",
    "x86_64-linux-gnu": SOURCE / "epet-x86_64.so",
}


def compile_library(target: str) -> bytes:
    """Build a single platform library with no third-party graphics."""
    if subprocess.check_output(["zig", "version"]).strip() != b"0.13.0":
        raise ValueError("需要 Zig 0.13.0")
    lock = json.loads((HERE / "pet_trials/inputs.json").read_bytes())
    if target not in TARGETS:
        raise ValueError("不支持的构建架构")
    with tempfile.TemporaryDirectory() as directory:
        root = Path(directory)
        for name, digest in lock.items():
            path = SOURCE / "epet" / name
            if not path.exists():
                continue
            if path.resolve() != path or not path.is_file():
                raise ValueError("核心源码路径异常")
            data = path.read_bytes()
            if hashlib.sha256(data).hexdigest() != digest:
                raise ValueError("epet_core 源码与锁定版本不符")
            (root / name).write_bytes(data)
        (root / "care.c").write_bytes((SOURCE / "care.c").read_bytes())
        inputs = ("care.c", "epet_state.c", "epet_event.c")
        for name in inputs:
            subprocess.run(
                [
                    "zig",
                    "cc",
                    "-target",
                    target,
                    "-c",
                    "-fPIC",
                    "-fvisibility=hidden",
                    "-fno-stack-protector",
                    "-ffunction-sections",
                    "-fdata-sections",
                    "-O2",
                    "-fno-unwind-tables",
                    "-fno-asynchronous-unwind-tables",
                    *(["-mcpu=cortex_a53"] if target.startswith("arm") else []),
                    "-o",
                    name[:-2] + ".o",
                    name,
                ],
                cwd=root,
                check=True,
            )
        subprocess.run(
            [
                "zig",
                "ld.lld",
                "-shared",
                "--gc-sections",
                "-z",
                "relro",
                "-z",
                "now",
                "-s",
                "-o",
                "epet.so",
                *(name[:-2] + ".o" for name in inputs),
            ],
            cwd=root,
            check=True,
        )
        return (root / "epet.so").read_bytes()


def main() -> None:
    """Verify both artifacts, or stage a reviewed replacement explicitly."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--stage", type=Path)
    args = parser.parse_args()
    for target, path in TARGETS.items():
        data = compile_library(target)
        if args.stage:
            with (args.stage / path.name).open("xb") as out:
                out.write(data)
        elif path.read_bytes() != data:
            raise ValueError("原生核心需重新审核")
        print(target, len(data), hashlib.sha256(data).hexdigest())


if __name__ == "__main__":
    main()
