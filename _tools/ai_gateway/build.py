"""Fixed, unmodified CLIProxyAPI v8.1.32 sources and no-plugin builds."""

from __future__ import annotations

import hashlib
import os
import struct
import subprocess
import tarfile
from pathlib import Path

VERSION = "8.1.32"
COMMIT = "bdfbde680ea9ab11d8d8565cf4dc451234caea05"
TOOLCHAIN = "1.26.10"
SOURCE_TREE = "02c30db169088283592c323f47f96b47c28253acff1e6c0c31a6454267eec2b5"
RELEASE = "https://github.com/router-for-me/CLIProxyAPI/releases/download"
PACKAGES = {
    "source.tgz": (
        "https://codeload.github.com/router-for-me/CLIProxyAPI/tar.gz/"
        + COMMIT,
        "3a838746fd168adeb84e8a9656848db1eed6ef1a27c365b56d184285ed7201bf",
    ),
    "official.tgz": (
        f"{RELEASE}/v{VERSION}/CLIProxyAPI_{VERSION}_linux_amd64_no-plugin.tar.gz",
        "92f115426af608265a6cd6d6237c4e873977f95944eb4c71cb2b9eabc57a1ba9",
    ),
    "go.tgz": (
        f"https://go.dev/dl/go{TOOLCHAIN}.linux-amd64.tar.gz",
        "ccfe7ae822d2c2f41f4fe7c956199967a4dac22d0ee0d2b2bfdb440aab3b20c5",
    ),
    "qemu.deb": (
        "https://archive.ubuntu.com/ubuntu/pool/universe/q/qemu/"
        "qemu-user-static_8.2.2+ds-0ubuntu1.20_amd64.deb",
        "e94a0792dcb65442162635e5c59edde797de30e883e3b6f41927cb9fcdd1dcb2",
    ),
}
QEMU = "usr/bin/qemu-arm-static"
ARTIFACTS = {
    "cli-proxy-api": (
        "636b9ec5fe2c79e544fcf10ef19e0afe4283836c7b693b32f1a4fc0966e80019"
    ),
    "armv7": "d3f317896fa2d426c624955409a6c8a55a21a62661d59defcd9455d52adee7a0",
    QEMU: "3e9b54467ec0bce360fc7faa11ab8fc40fa99c2fc6be3e6a1cc6bf5502d4a636",
    "go/bin/go": (
        "9c2a37ae5b21ba1d5a004bb9ab4d0c64de6fc5778e9d30487adccea62678b8b5"
    ),
}
LICENSE = "879792e89cf1bdd6a8d446033ec87e30496f97dcafc4656dc53f641509b346a6"
FLAGS = (
    "-s -w -X main.Version="
    + VERSION
    + " -X main.Commit="
    + COMMIT[:10]
    + " -X main.BuildDate=unspecified"
)


def digest(path: Path) -> str:
    """Hashes a regular file without following substituted paths."""
    if path.absolute() != path.resolve() or not path.is_file():
        raise ValueError("invalid input file")
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def verify(path: Path, expected: str) -> None:
    """Rejects changed downloads and executables before using them."""
    if digest(path) != expected:
        raise ValueError("digest mismatch")


def tree(root: Path) -> int:
    """Checks every regular source file in bytewise pathname order."""
    total = hashlib.sha256()
    count = 0
    for path in sorted(root.rglob("*"), key=lambda p: p.as_posix().encode()):
        if path.is_symlink():
            raise ValueError("source symlink")
        if path.is_dir():
            continue
        relative = path.relative_to(root).as_posix()
        total.update(f"{digest(path)}  ./{relative}\n".encode())
        count += 1
    if total.hexdigest() != SOURCE_TREE:
        raise ValueError("changed source tree")
    return count


def elf(path: Path, arch: str) -> None:
    """Checks ELF class, byte order, processor, ABI and program headers."""
    with path.open("rb") as file:
        head = file.read(64)
        arm = arch == "armv7"
        ident = b"\x7fELF" + bytes((1 if arm else 2, 1, 1))
        if (
            not head.startswith(ident)
            or struct.unpack_from("<H", head, 18)[0] != (40 if arm else 62)
            or (arm and head[39] != 5)
        ):
            raise ValueError("wrong ELF target")
        offset = struct.unpack_from(
            "<I" if arm else "<Q", head, 28 if arm else 32
        )[0]
        size, count = struct.unpack_from("<HH", head, 42 if arm else 54)
        if not 0 < count <= 128 or size != (32 if arm else 56):
            raise ValueError("invalid ELF headers")
        for i in range(count):
            file.seek(offset + size * i)
            if struct.unpack("<I", file.read(4))[0] in {2, 3}:
                raise ValueError("dynamic or interpreted executable")


def fetch(folder: Path) -> None:
    """Prepares an empty private scratch directory without system installs."""
    folder.mkdir(mode=0o700)
    for name, (url, expected) in PACKAGES.items():
        subprocess.run(
            [
                "curl",
                "-q",
                "--fail",
                "--silent",
                "--show-error",
                "--location",
                "--proto",
                "=https",
                "--proto-redir",
                "=https",
                "--retry",
                "2",
                "--connect-timeout",
                "15",
                "--max-time",
                "300",
                "--output",
                str(folder / name),
                url,
            ],
            check=True,
        )
        verify(folder / name, expected)
    for name in ("source", "go", "official"):
        with tarfile.open(folder / (name + ".tgz")) as archive:
            if name == "official":
                with archive.extractfile("LICENSE") as stream:
                    if hashlib.sha256(stream.read()).hexdigest() != LICENSE:
                        raise ValueError("release license mismatch")
                archive.extract("cli-proxy-api", folder, filter="data")
            else:
                archive.extractall(folder, filter="data")
    (folder / ("CLIProxyAPI-" + COMMIT)).rename(folder / "src")
    with subprocess.Popen(
        ["dpkg-deb", "--fsys-tarfile", "qemu.deb"],
        cwd=folder,
        stdout=subprocess.PIPE,
    ) as proc:
        subprocess.run(
            ["tar", "-x", "./" + QEMU],
            cwd=folder,
            stdin=proc.stdout,
            check=True,
        )
        if proc.wait():
            raise RuntimeError("QEMU extraction failed")


def build(folder: Path) -> None:
    """Checks module integrity and builds twice offline with separate caches."""
    go = folder / "go/bin/go"
    verify(go, ARTIFACTS["go/bin/go"])
    source = folder / "src"
    tree(source)
    env = {
        k: v
        for k, v in os.environ.items()
        if k.lower() in {"https_proxy", "http_proxy", "no_proxy"}
    }
    env.update(
        HOME=str(folder),
        PATH="/usr/bin:/bin",
        GOENV="off",
        GOTOOLCHAIN="local",
        GOPATH=str(folder / "gopath"),
        GOOS="linux",
        GOARCH="arm",
        GOARM="7",
        CGO_ENABLED="0",
        GOWORK="off",
        GOPROXY="https://proxy.golang.org",
        GOSUMDB="sum.golang.org",
        GOMAXPROCS="5",
        GOCACHE=str(folder / "buildcache"),
    )

    def run(*args):
        subprocess.run(
            [str(go), *args],
            cwd=source,
            env=env,
            check=True,
            timeout=1200,
            stdout=subprocess.DEVNULL,
        )

    run("mod", "download")
    env["GOPROXY"] = "off"
    for target in ("armv7", "repeat"):
        tree(source)
        run("mod", "verify")
        run(
            "build",
            "-mod=readonly",
            "-trimpath",
            "-buildvcs=false",
            "-ldflags=" + FLAGS,
            "-o",
            str(folder / target),
            "./cmd/server/",
        )
        verify(folder / target, ARTIFACTS["armv7"])
        env["GOCACHE"] = str(folder / "repeat-cache")
    tree(source)


def inventory(folder: Path) -> dict:
    """Revalidates the local build and reports anonymous artifact metadata."""
    for name, (_, pin) in PACKAGES.items():
        verify(folder / name, pin)
    for name, pin in ARTIFACTS.items():
        verify(folder / name, pin)
    verify(folder / "repeat", ARTIFACTS["armv7"])
    verify(folder / "src/LICENSE", LICENSE)
    with tarfile.open(folder / "official.tgz") as archive:
        with archive.extractfile("LICENSE") as stream:
            if hashlib.sha256(stream.read()).hexdigest() != LICENSE:
                raise ValueError("license mismatch")
    programs = {}
    for arch, binary in (("amd64", "cli-proxy-api"), ("armv7", "armv7")):
        path = folder / binary
        elf(path, arch)
        metadata = subprocess.check_output(
            [folder / "go/bin/go", "version", "-m", path],
            text=True,
            env={"GOTOOLCHAIN": "local", "GOENV": "off"},
        )
        fields = [
            "go" + TOOLCHAIN,
            "CGO_ENABLED=0",
            "GOOS=linux",
            "GOARCH=" + ("amd64" if arch == "amd64" else "arm\n"),
        ]
        if arch == "armv7":
            fields.append("GOARM=7")
        if not all(f in metadata for f in fields):
            raise ValueError("build flags mismatch")
        programs[arch] = dict(
            bytes=path.stat().st_size,
            sha256=ARTIFACTS[binary],
            modules=metadata.count("\tdep\t"),
        )
    return dict(
        version=VERSION,
        commit=COMMIT,
        go=TOOLCHAIN,
        programs=programs,
        files=tree(folder / "src"),
        sourceTreeSha256=SOURCE_TREE,
        archives={k: v[1] for k, v in PACKAGES.items()},
        repeatSha256=digest(folder / "repeat"),
        licenseSha256=LICENSE,
        qemuSha256=ARTIFACTS[QEMU],
    )
