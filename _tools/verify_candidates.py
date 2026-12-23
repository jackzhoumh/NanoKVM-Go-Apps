"""Test the six current install ZIPs in disposable, self-contained trees.

Run with python3 -B -m _tools.verify_candidates. Use --stage for an empty
candidate directory; otherwise the existing dist directory is read only.
No installation scripts or hardware services are started.
"""

import argparse
import asyncio
import hashlib
import importlib
import json
import os
import secrets
import subprocess
import sys
import tempfile
import zipfile
from contextlib import ExitStack
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
APPS = {
    "clash-go": "modules",
    "monitor-go": "monitor",
    "voice-record": "voice",
    "dice-go": "dice",
    "pet-go": "pet",
    "ai-dashboard": "dashboard",
}


class _ReachedPanel(BaseException):
    """Stop before opening any listener or interacting with the device."""


async def _listen(callback, path, **kwargs):
    if not callable(callback) or not path:
        raise ValueError("缺少本机面板入口")
    raise _ReachedPanel


def _service(app: str) -> None:
    """Runs real module initialization with disposable storage and credentials."""
    from shared import home, storage, web_access, webport

    namespace = APPS[app]
    for name in (
        "main",
        "shared",
        namespace + ".screen",
        namespace + ".server",
    ):
        module = importlib.import_module(name)
        if not Path(module.__file__).resolve().is_relative_to(Path.cwd()):
            raise ValueError("运行文件引用了解包目录外的应用模块")
    with tempfile.TemporaryDirectory() as tmp, ExitStack() as stack:
        root = Path(tmp)
        layout = home.Layout(app, root)
        if webport.reservations(layout):
            raise ValueError("未安装应用被错误预留")
        neighbor, reserved = (
            ("monitor-go", 19374) if app == "ai-dashboard"
            else ("ai-dashboard", 19373)
        )
        peer = home.Layout(neighbor, root)
        peer.admin.mkdir(mode=0o700, parents=True)
        peer.base.chmod(0o700)
        storage.write(
            peer.admin / "owner.json",
            {"appId": webport.identity(peer.name), "storage": peer.record()},
        )
        if webport.reservations(layout) != {reserved: peer.name}:
            raise ValueError("未保护已安装但停服的相邻应用端口")
        for leaf in ("data", "outputs"):
            (root / leaf).mkdir(mode=0o700)
        for leaf in ("device.key", "monitor.key", "memory.key"):
            (root / leaf).write_bytes(secrets.token_bytes(32))
        os.environ["CREDENTIALS_DIRECTORY"] = tmp
        stack.enter_context(
            mock.patch.object(
                home.Layout,
                "service_path",
                side_effect=[root / "data", root / "outputs"],
            )
        )
        stack.enter_context(
            mock.patch.object(asyncio, "start_unix_server", _listen)
        )
        if app == "clash-go":
            import lab
            from modules import core, network

            lab.certificate(root)
            (root / "tls").rename(root / "tls.crt")
            (root / "material").rename(root / "tls.key")
            (root / "policy.json").write_text(
                json.dumps(
                    {"address": network.LOCAL, "network": network.LOCAL + "/32"}
                )
            )
            stack.enter_context(
                mock.patch.object(
                    network, "valid_management", return_value=True
                )
            )
            stack.enter_context(
                mock.patch.object(core, "rpc", return_value={"bytes": 0})
            )
            stack.enter_context(
                mock.patch.object(
                    web_access.Access,
                    "listen",
                    new=mock.AsyncMock(return_value={}),
                )
            )
        else:
            helper = importlib.import_module(
                namespace + (".firmware" if app == "voice-record" else ".info")
            )
            stack.enter_context(
                mock.patch.object(helper, "dispatch", return_value={"bytes": 0})
            )
        try:
            # Execute the same entry function used by python -m without
            # launching any systemd helper.
            if app == "clash-go":
                module.main()
            else:
                asyncio.run(module.serve())
        except _ReachedPanel:
            return
        raise RuntimeError("未到达面板启动入口")


def _exercise(app, folder, browser, voice_python, voice_path):
    tests = ROOT / app / "tests"
    common = [folder, tests, ROOT / "_sdk", ROOT]

    def execute(args, *, voice=False):
        search = [str(p) for p in common]
        inherited = (
            voice_path
            if voice and voice_path
            else os.environ.get("PYTHONPATH", "")
        )
        for path in inherited.split(os.pathsep):
            if path and not Path(path).resolve().is_relative_to(ROOT):
                search.append(str(Path(path).resolve()))
        env = os.environ | {"PYTHONPATH": os.pathsep.join(search)}
        exe = voice_python if voice else sys.executable
        subprocess.run(
            [exe, "-B", *args], cwd=folder, env=env, check=True, timeout=180
        )

    if app == "pet-go" and os.uname().machine == "x86_64":
        # Keep the packaged ARM library intact. The PC loader independently
        # checks the host build against the digest pinned in the extracted app.
        if not (folder / "assets/bin/epet-armv7.so").is_file():
            raise ValueError("Pet 缺少 ARM 养成库")
        (folder / "native").mkdir()
        leaf = "native/epet-x86_64.so"
        (folder / leaf).write_bytes((ROOT / app / leaf).read_bytes())
        print("Pet 本机回环仅加载开发机版 epet_core，ARM 另验", flush=True)
    if app == "voice-record":
        execute(
            [
                "-s",
                "-c",
                "from voice import bootstrap; r=bootstrap.check(); "
                "assert not r['problem'], '录音服务依赖自检失败'",
            ],
            voice=True,
        )
    execute(
        ["-s", str(Path(__file__).resolve()), "--service", app],
        voice=app == "voice-record",
    )
    execute(
        [ROOT / "_tools/verify_panel_exit.py", app], voice=app == "voice-record"
    )
    if not browser:
        return
    if app == "ai-dashboard":
        # This app has its own OEM session and TOTP contract.
        execute([tests / "browser.py", "--smoke"])
        return
    # Browser fixtures also import the real Voice WebRTC and audio stack.
    voice = app == "voice-record"
    execute([ROOT / "_shared/tests/webport_browser.py", app], voice=voice)
    if app in ("clash-go", "voice-record"):
        execute([ROOT / "_shared/tests/shortcut_browser.py", app], voice=voice)
    if app == "clash-go":
        execute([tests / "usage_browser.py"])
        execute([tests / "browser_lab.py"])
        execute([tests / "session_browser.py"])
    elif app == "monitor-go":
        execute([tests / "ssh_lab.py"])
        execute([tests / "browser.py"])
    else:
        path = os.environ.get("CHROMIUM")
        execute(
            [tests / "browser.py", *(["--browser", path] if path else [])],
            voice=voice,
        )


def main() -> None:
    """Checks reproducibility, archive contents and isolated application flows."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--stage", type=Path)
    parser.add_argument("--browser", action="store_true")
    parser.add_argument("--voice-python", default=sys.executable)
    parser.add_argument("--voice-path", default="")
    parser.add_argument("--service", choices=APPS, help=argparse.SUPPRESS)
    args = parser.parse_args()
    if args.service:
        _service(args.service)
        return
    from _tools import (
        build_ai_dashboard,
        build_clash,
        build_dice,
        build_monitor,
        build_pet,
        build_voice_record,
    )

    if args.stage:
        args.stage.mkdir(mode=0o700, parents=True, exist_ok=True)
        if args.stage.is_symlink() or any(args.stage.iterdir()):
            parser.error("候选目录必须为空且不能为链接")
    for builder in (
        build_ai_dashboard,
        build_monitor,
        build_clash,
        build_dice,
        build_voice_record,
        build_pet,
    ):
        app = builder.APP.name
        name, data = builder.build()[:2]
        path = (args.stage or ROOT / "dist") / name
        if args.stage:
            with path.open("xb") as output:
                output.write(data)
            expected = builder.build()[1]
        else:
            expected = data
        if path.is_symlink() or path.read_bytes() != expected:
            raise ValueError(app + " 安装包与当前源码重建不一致")
        with (
            tempfile.TemporaryDirectory() as tmp,
            zipfile.ZipFile(path) as package,
        ):
            for entry in package.infolist():
                leaf = Path(package.extract(entry, tmp))
                leaf.chmod(entry.external_attr >> 16 & 0o777)
            folder = Path(tmp) / app
            _exercise(
                app, folder, args.browser, args.voice_python, args.voice_path
            )
            print(
                name,
                len(package.infolist()),
                len(data),
                sum(i.file_size for i in package.infolist()),
                hashlib.sha256(data).hexdigest(),
                flush=True,
            )


if __name__ == "__main__":
    main()
