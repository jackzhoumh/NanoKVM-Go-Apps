"""Prepare the relay's matching source bundle outside the application tree."""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import tempfile
import zipfile
from pathlib import Path

from _tools import build_ai_dashboard as build

INSTRUCTIONS = """# AI Dashboard 转发宿主对应源码

宿主与 RelayKit 的组合遵循 AGPL-3.0。许可原文见 licenses/relaykit。
modules 中保留原始模块包及版本清单，锁定摘要见 native/go.sum。
使用 Linux 和 Go 1.27.5，在本目录执行下列命令，输出摘要见 SHA256。
设备启动由应用管理，宿主不单独安装。不要向设备复制开发工具或依赖缓存。

```sh
export GOWORK=off GOTOOLCHAIN=local
export GOPROXY="$(python3 -c 'from pathlib import Path; print(Path("modules").resolve().as_uri())')"
export GOOS=linux GOARCH=arm GOARM=7 CGO_ENABLED=0
cd native
go mod download
go mod verify
go build -mod=readonly -trimpath -buildvcs=false -ldflags='-s -w' -o ../relay-armv7 .
cd ..
sha256sum -c SHA256
```
"""


def sources() -> dict[str, bytes]:
    """Collect only the pinned module inputs, original licenses and Go files."""
    root = build.APP / "native"
    payload = {
        "BUILD.md": INSTRUCTIONS.encode(),
        "SHA256": (build.LOCK[build.NATIVE[0]] + "  relay-armv7\n").encode(),
    }
    for path in [*root.glob("*.go"), root / "go.mod", root / "go.sum",
                 *(build.APP / "assets/licenses").iterdir()]:
        if path.resolve() != path or not path.is_file():
            raise ValueError("源码或声明包含非普通文件")
        payload[path.parent.name + "/" + path.name] = path.read_bytes()
    env = os.environ | dict(GOWORK="off", GOTOOLCHAIN="local", GOFLAGS="",
                            GOPROXY="off")
    cache = Path(subprocess.check_output(
        ["go", "env", "GOMODCACHE"], cwd=root, env=env, text=True
    ).strip()) / "cache/download"
    data = subprocess.check_output(
        ["go", "mod", "download", "-json"], cwd=root, env=env, text=True
    ).strip()
    decoder = json.JSONDecoder()
    while data:
        mod, end = decoder.raw_decode(data)
        data = data[end:].lstrip()
        for field, suffix in (("Zip", ".zip"), ("GoMod", ".mod")):
            path = Path(mod[field])
            if (
                path.resolve() != path or path.suffix != suffix
                or not path.is_file() or path.parent.name != "@v"
            ):
                raise ValueError("模块缓存结构不匹配")
            key = "modules/" + path.relative_to(cache).as_posix()
            payload[key] = path.read_bytes()
        payload[key[:-4] + ".info"] = json.dumps(
            {"Version": mod["Version"]}, separators=(",", ":")
        ).encode()
    return payload


def prepare(destination: Path) -> None:
    """Verify offline reproduction using an empty private Go module cache."""
    destination = destination.absolute()
    if (destination.resolve() != destination or destination.exists()
            or destination.is_relative_to(build.ROOT)):
        raise ValueError("使用工程外的新文件")
    expected = build.candidate()[build.NATIVE[0]]
    payload = sources()
    with tempfile.TemporaryDirectory() as work:
        root = Path(work)
        for name, data in payload.items():
            path = root / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(data)
        env = os.environ | dict(
            GOWORK="off", GOTOOLCHAIN="local", GOFLAGS="", GOOS="linux",
            GOARCH="arm", GOARM="7", CGO_ENABLED="0",
            GOMODCACHE=str(root / "cache"), GOCACHE=str(root / "build"),
            GOPROXY=(root / "modules").as_uri(), GONOPROXY="none",
        )
        for argv in (["mod", "download"], ["mod", "verify"], [
            "build", "-mod=readonly", "-trimpath", "-buildvcs=false",
            "-ldflags=-s -w", "-o", "../relay-armv7", ".",
        ]):
            subprocess.run(["go", *argv], cwd=root / "native", env=env, check=True)
        if (root / "relay-armv7").read_bytes() != expected:
            raise ValueError("对应源码离线重建不一致")
        with destination.open("xb") as stream, zipfile.ZipFile(stream, "w") as z:
            for key, blob in sorted(payload.items()):
                info = zipfile.ZipInfo("relay-source/" + key)
                info.external_attr = 0o100644 << 16
                z.writestr(info, blob, compress_type=zipfile.ZIP_DEFLATED)
    print("对应源码离线重建一致", len(payload), build.sha(destination.read_bytes()))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    prepare(parser.parse_args().output)
