"""Check Monitor's RSA dependency or stage a verified offline native rebuild.

Use --stage for an isolated double build or --verify to additionally check
both shipped binaries and the target license inventory. Never fetch packages.
"""

from __future__ import annotations

import argparse
import hashlib
import io
import json
import os
import re
import shutil
import subprocess
import tarfile
import tempfile
import tomllib
from pathlib import Path, PurePosixPath

ROOT = Path(__file__).resolve().parents[1]
NATIVE = ROOT / "monitor-go/native"
TARGETS = ("armv7-unknown-linux-musleabihf", "aarch64-unknown-linux-musl")
CRATES = {
    "idevice-0.1.69.crate": (
        "68b0583db774e64dc2395a5a701ca001937ce43581f46c83de1d62a61d3da156"
    ),
    "rsa-0.10.0.crate": (
        "23e77fd77e0dea28b3011fd62d15445b7de7959333b0276d930e03be0f755699"
    ),
}
TOOLCHAINS = {"rustc": "1.100.1", "cargo": "1.100.1", "zig": "0.13.0"}
PATCH_DIR = "idevice-0.1.69"


def fixed(version: str) -> bool:
    """Only stable releases at or above the advisory floor qualify."""
    if not re.fullmatch(r"(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)", version):
        return False
    return tuple(map(int, version.split("."))) >= (0, 10, 0)


def check_lock(path: Path) -> list[str]:
    """Reject stale, absent or unverified RSA versions, including duplicates."""
    packages = tomllib.loads(path.read_text())["package"]
    versions = [p["version"] for p in packages if p["name"] == "rsa"]
    if len(versions) != 1 or not fixed(versions[0]):
        raise ValueError("rsa 版本未通过安全下限检查")
    for package in packages:
        if package["name"] == "rsa" and (
            package.get("source")
            != "registry+https://github.com/rust-lang/crates.io-index"
            or not re.fullmatch("[a-f0-9]{64}", package.get("checksum", ""))
            or (
                package["version"] == "0.10.0"
                and package["checksum"] != CRATES["rsa-0.10.0.crate"]
            )
        ):
            raise ValueError("rsa 来源或摘要不符")
    return versions


def verify_manifest(original: bytes, local: bytes) -> None:
    """Compare the local compatibility manifest with the registry original."""
    expected = tomllib.loads(original.decode())
    package = expected["package"]
    if (package["name"], package["version"]) != ("idevice", "0.1.69"):
        raise ValueError("idevice 版本不符")
    dep = expected["dependencies"]["rsa"]
    if dep != {"version": "0.9", "optional": True, "features": ["sha2"]}:
        raise ValueError("上游声明已变化，需复核")
    for feature in ("pair", "remote_pairing"):
        if "dep:rsa" not in expected["features"][feature]:
            raise ValueError("上游功能依赖已变化")
    # The 0.10 package no longer exposes a feature named sha2.
    dep.pop("features")
    dep["version"] = "0.10.0"
    # Store only the manifest in Git. Keep attribution in assets/NOTICES.
    package.pop("authors", None)
    base = "../../build/" + PATCH_DIR + "/"
    package["readme"] = base + package["readme"]
    expected["lib"]["path"] = base + expected["lib"]["path"]
    if tomllib.loads(local.decode()) != expected:
        raise ValueError("idevice 清单超出已审查的补丁范围")


def _archive(cache: Path, leaf: str) -> bytes:
    if not cache.is_dir():
        raise ValueError("缺少 Cargo 离线缓存 " + leaf)
    for path in sorted(cache.glob("index.crates.io-*/" + leaf)):
        if (
            path.is_symlink()
            or not path.is_file()
            or path.stat().st_size > 8 << 20
        ):
            continue
        raw = path.read_bytes()
        if hashlib.sha256(raw).hexdigest() == CRATES[leaf]:
            return raw
    raise ValueError("缓存缺失或摘要不符 " + leaf)


def _sources(raw: bytes, manifest: bytes) -> dict[Path, bytes]:
    """Read only the sources and README referenced by the checked manifest."""
    files = {}
    total = 0
    with tarfile.open(fileobj=io.BytesIO(raw), mode="r:gz") as archive:
        for item in archive:
            name = PurePosixPath(item.name)
            if (
                name.is_absolute()
                or ".." in name.parts
                or not name.parts
                or name.parts[0] != PATCH_DIR
            ):
                raise ValueError("归档路径异常")
            if item.isdir():
                continue
            total += item.size
            if not item.isfile() or total > 32 << 20 or len(name.parts) < 2:
                raise ValueError("归档类型或大小异常")
            leaf = Path(*name.parts[1:])
            if leaf in files:
                raise ValueError("归档路径重复")
            if leaf.parts[0] in ("src", "Cargo.toml", "README.md"):
                files[leaf] = archive.extractfile(item).read()
    if (
        not {Path("Cargo.toml"), Path("src/lib.rs"), Path("README.md")}
        <= files.keys()
    ):
        raise ValueError("归档缺少必要文件")
    verify_manifest(files.pop(Path("Cargo.toml")), manifest)
    return files


def check_project(original: str) -> None:
    """Require the audited wireless pairing configuration and local patch."""
    project = tomllib.loads(original)
    dep = project["dependencies"]["idevice"]
    if (
        dep["version"] != "=0.1.69"
        or dep["default-features"]
        or "remote_pairing" not in dep["features"]
        or "pair" in dep["features"]
        or project.get("patch", {}).get("crates-io")
        != {"idevice": {"path": "idevice"}}
    ):
        raise ValueError("监控助手已变化，请优先复核上游修复")


def prepare(native: Path, cache: Path) -> None:
    """Materialize verified sources once. Reject changes and symbolic links."""
    check_project((native / "Cargo.toml").read_text())
    check_lock(native / "Cargo.lock")
    files = _sources(
        _archive(cache, PATCH_DIR + ".crate"),
        (native / "idevice/Cargo.toml").read_bytes(),
    )
    folder = native.parent / "build" / PATCH_DIR
    if folder.resolve() != folder or folder.is_symlink():
        raise ValueError("原生依赖目录包含链接")
    folder.mkdir(parents=True, exist_ok=False)
    for leaf, data in files.items():
        path = folder / leaf
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("xb") as output:
            output.write(data)


def _run(args: list[str], cwd: Path) -> str:
    return subprocess.check_output(
        args,
        cwd=cwd,
        text=True,
        timeout=120,
        env=os.environ
        | {"CARGO_NET_OFFLINE": "true", "RUSTUP_AUTO_INSTALL": "0"},
    )


def prerequisites(cache: Path) -> list[str]:
    """List missing or incompatible build inputs without fetching anything."""
    issues = []
    for leaf in CRATES:
        try:
            _archive(cache, leaf)
        except ValueError as exc:
            issues.append(str(exc))
    for name, version in TOOLCHAINS.items():
        try:
            found = _run(
                [name, "version" if name == "zig" else "--version"], ROOT
            )
            if not re.search(
                r"(?<![\d.])" + re.escape(version) + r"(?:\s|$)", found
            ):
                issues.append(name + " 版本不符 " + version)
        except (OSError, subprocess.SubprocessError):
            issues.append("缺少 " + name + " " + version)
    if shutil.which("rustc") and not any("rustc" in issue for issue in issues):
        for target in TARGETS:
            lib = _run(
                ["rustc", "--print", "target-libdir", "--target", target], ROOT
            )
            if not any(Path(lib.strip()).glob("libstd-*.rlib")):
                issues.append("缺少 " + target)
        lib = Path(_run(["rustc", "--print", "target-libdir"], ROOT).strip())
        if not (lib.parent / "bin/llvm-objcopy").is_file():
            issues.append("缺少 llvm-tools-preview")
    for name in ("qemu-arm-static", "qemu-aarch64-static"):
        if not shutil.which(name):
            issues.append("缺少 " + name)
    return issues


def _tree(project: Path, target: str) -> set[tuple[str, str]]:
    rows = _run(
        [
            "cargo",
            "tree",
            "--frozen",
            "--target",
            target,
            "--edges",
            "normal,build",
            "--prefix",
            "none",
            "--format",
            "{p}",
        ],
        project,
    )
    versions = re.findall(r"^rsa v(\S+)", rows, re.M)
    if set(versions) != {"0.10.0"}:
        raise ValueError("实际依赖树未修复 " + target)
    return set(re.findall(r"^([\w-]+) v(\S+)", rows, re.M))


def stage(output: Path, cache: Path) -> None:
    """Create an isolated, validated candidate. Never update active binaries."""
    if output.resolve().is_relative_to(ROOT) or output.exists():
        raise ValueError("需指定工程外的新目录")
    issues = prerequisites(cache)
    if issues:
        raise ValueError("、".join(issues))
    with tempfile.TemporaryDirectory(dir=output.parent) as temp:
        dest = Path(temp) / "candidate"
        app = dest / "monitor-go"
        native = app / "native"
        shutil.copytree(NATIVE / "src", native / "src")
        (native / "idevice").mkdir()
        for leaf in ("Cargo.toml", "Cargo.lock", "idevice/Cargo.toml"):
            shutil.copyfile(NATIVE / leaf, native / leaf)
        prepare(native, cache)
        meta = json.loads(
            _run(
                ["cargo", "metadata", "--frozen", "--format-version", "1"],
                native,
            )
        )
        active = set()
        for target in TARGETS:
            active.update(_tree(native, target))
        active = {p for p in active if p[0] != "monitor-ios"}
        for attempt in ("emit", "compare"):
            subprocess.run(
                [
                    str(ROOT / "_tools/verify_monitor_native.sh"),
                    "--" + attempt,
                    str(dest),
                ],
                env=os.environ
                | {
                    "CARGO_NET_OFFLINE": "true",
                    "RUSTUP_AUTO_INSTALL": "0",
                    "CARGO_TARGET_DIR": str(Path(temp) / attempt / "target"),
                },
                check=True,
                timeout=1800,
            )
        files = {}
        for arch, emu in (("armv7", "arm"), ("aarch64", "aarch64")):
            binary = app / "assets/bin" / ("ios-" + arch)
            files[binary.name] = hashlib.sha256(binary.read_bytes()).hexdigest()
            for cfg in (
                {},
                {"host": "invalid"},
                {"host": "10." + "0.0.1", "pair": "!"},
            ):
                test = subprocess.run(
                    ["qemu-" + emu + "-static", str(binary)],
                    input=json.dumps(cfg).encode() + b"\n",
                    capture_output=True,
                    timeout=10,
                )
                if test.returncode != 1 or test.stdout or test.stderr:
                    raise ValueError("模拟拒绝路径异常 " + arch)
        # Sanitized license inventory for manual notice review, no local paths.
        packages = sorted(
            [
                {
                    "name": p["name"],
                    "version": p["version"],
                    "license": p["license"],
                }
                for p in meta["packages"]
                if (p["name"], p["version"]) in active
            ],
            key=lambda p: (p["name"], p["version"]),
        )
        if len(packages) != len(active) or any(
            not p["license"] for p in packages
        ):
            raise ValueError("发现需人工复核的许可")
        (dest / "candidate.json").write_text(
            json.dumps({"sha256": files, "packages": packages}, indent=2) + "\n"
        )
        dest.rename(output)


def verify_candidate(candidate: Path, assets: Path) -> None:
    """Compare the rebuilt files and both targets' license list with the app."""
    for arch in ("armv7", "aarch64"):
        leaf = Path("bin") / ("ios-" + arch)
        rebuilt = candidate / "monitor-go/assets" / leaf
        if rebuilt.read_bytes() != (assets / leaf).read_bytes():
            raise ValueError("复建与随包助手不一致 " + arch)
    packages = json.loads((candidate / "candidate.json").read_text())[
        "packages"
    ]
    expected = "".join(
        f"{p['name']} {p['version']}  {p['license']}\n" for p in packages
    )
    sections = (assets / "NOTICES").read_text().split("\n\n", 2)
    if len(sections) != 3 or sections[1] != expected.rstrip():
        raise ValueError("目标依赖与随包许可清单不一致")


def main() -> int:
    """Report blockers or stage both architectures using only the local cache."""
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--stage", type=Path)
    mode.add_argument("--verify", action="store_true")
    args = parser.parse_args()
    cache = (
        Path(os.environ.get("CARGO_HOME", Path.home() / ".cargo"))
        / "registry/cache"
    )
    try:
        if args.verify:
            with tempfile.TemporaryDirectory() as folder:
                dest = Path(folder) / "candidate"
                stage(dest, cache)
                verify_candidate(dest, NATIVE.parent / "assets")
            print("两种架构均与随包助手及许可清单一致")
            return 0
        if args.stage:
            stage(args.stage.resolve(), cache)
            print("双架构离线候选通过，尚未替换工程原件或发布")
            return 0
        issues = prerequisites(cache)
        try:
            check_project((NATIVE / "Cargo.toml").read_text())
            check_lock(NATIVE / "Cargo.lock")
        except ValueError as exc:
            issues.insert(0, str(exc))
        for issue in issues:
            print(issue)
        return int(bool(issues))
    except (
        KeyError,
        ValueError,
        OSError,
        subprocess.SubprocessError,
        tarfile.TarError,
    ) as exc:
        print(
            "原生依赖核验未完成",
            str(exc) if isinstance(exc, ValueError) else type(exc).__name__,
        )
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
