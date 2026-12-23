"""Compare pinned dependencies with local artifacts and an offline snapshot."""

from __future__ import annotations

import argparse
import ast
import hashlib
import importlib.util
import json
import os
import re
import subprocess
import tempfile
import tomllib
from pathlib import Path

from _tools import build_monitor, monitor_rsa

ROOT = Path(__file__).resolve().parents[1]
TARGETS = json.loads(
    Path(__file__).with_name("dependency_targets.json").read_bytes()
)
LOCK_NAMES = {
    "ai-dashboard": "ai_dashboard",
    "clash-go": "clash",
    "dice-go": "dice",
    "monitor-go": "monitor",
    "pet-go": "pet",
}
PROBES = {
    "ai-dashboard": "dashboard/probe.py",
    "clash-go": "modules/packages.py",
    "dice-go": "dice/probe.py",
    "monitor-go": "monitor/probe.py",
    "pet-go": "pet/probe.py",
    "voice-record": "voice/bootstrap.py",
}


def _literal(path: Path, field: str):
    for node in ast.parse(path.read_text()).body:
        if (
            isinstance(node, ast.Assign)
            and len(node.targets) == 1
            and getattr(node.targets[0], "id", None) == field
        ):
            return ast.literal_eval(node.value)
    raise ValueError("missing constant: " + field)


def _verify(path: Path, expected: str) -> None:
    if path.resolve() != path or not path.is_file():
        raise ValueError("缺少普通文件 " + path.name)
    with path.open("rb") as f:
        if hashlib.file_digest(f, "sha256").hexdigest() != expected:
            raise ValueError("摘要变化 " + path.name)


def _rust() -> list[dict]:
    native = ROOT / "monitor-go/native"
    pkgs = tomllib.loads((native / "Cargo.lock").read_text())["package"]
    direct = next(p["dependencies"] for p in pkgs if p["name"] == "monitor-ios")
    manifest = tomllib.loads((native / "Cargo.toml").read_text())
    if {x.split()[0] for x in direct} != set(manifest["dependencies"]):
        raise ValueError("Cargo 声明与解析结果不符")
    notices = {}
    for line in (native.parent / "assets/NOTICES").read_text().splitlines():
        match = re.fullmatch(r"([\w-]+) (\d+\.\d+\.\S+)  (.+)", line)
        if match:
            notices[match[1], match[2]] = match[3]
    resolution = TARGETS["monitorResolution"]
    if set(resolution) != {
        p["name"] + " " + p["version"]
        for p in pkgs
        if p["name"] != "monitor-ios"
    }:
        raise ValueError("Rust 解析清单和锁文件不一致")
    rows = []
    for p in pkgs:
        k, v = p["name"], p["version"]
        if k == "monitor-ios":
            continue
        first = k in direct or (k + " " + v) in direct
        evidence = resolution[k + " " + v]
        targets = evidence["targets"]
        if (
            bool(targets) != ((k, v) in notices)
            or not set(targets) <= {"armv7", "aarch64"}
            or (k == "uuid-rng-internal" and targets)
        ):
            raise ValueError("Rust 目标架构与许可声明不符")
        if evidence["latest"] != v:
            parent, version, _ = evidence["constraint"].split(" ", 2)
            if not any(
                dep["name"] == parent
                and dep["version"] == version
                and any(
                    edge in (k, k + " " + v)
                    for edge in dep.get("dependencies", [])
                )
                for dep in pkgs
            ):
                raise ValueError("Rust 兼容约束缺少对应依赖边")
        target = (
            TARGETS["monitorNative"].get(k) if first or k == "rsa" else None
        )
        rows.append(
            dict(
                name=k,
                version=v,
                direct=first,
                target=target,
                latest=evidence["latest"],
                compatible=target or v,
                architectures=targets,
                constraint=evidence.get("constraint"),
                registryLicense=notices.get((k, v), evidence.get("license")),
                sha256=p.get("checksum"),
                license=notices.get((k, v)),
                source=p.get("source", "local"),
                dependencies=p.get("dependencies", []),
            )
        )
    return rows


def _go() -> list[dict]:
    native = ROOT / "ai-dashboard/native"
    verified = {}
    for line in (native / "go.sum").read_text().splitlines():
        module, version, digest = line.split()
        if not version.endswith("/go.mod"):
            verified[module, version] = digest
    manifest = (native / "go.mod").read_text()
    if re.search(r"(?m)^\s*(replace|exclude)\b", manifest):
        raise ValueError("Go 模块来源改变，需复核")
    rows = []
    for name, version, indirect in re.findall(
        r"(?m)^[ \t]*(?:require )?([\w./-]+) (v\S+)( // indirect)?$", manifest
    ):
        rows.append(
            dict(
                name=name,
                version=version,
                direct=not indirect,
                target=TARGETS["dashboardNative"].get(name),
                checksum=verified[name, version],
                source="https://pkg.go.dev/" + name + "@" + version,
            )
        )
    if set(TARGETS["dashboardNative"]) != {r["name"] for r in rows}:
        raise ValueError("Go 模块清单有缺项")
    return rows


def verify_go(rows: list[dict]) -> None:
    """Read build info only. Do not invoke a toolchain installer or the relay."""
    lines = subprocess.check_output(
        [
            "go",
            "version",
            "-m",
            str(ROOT / "ai-dashboard/assets/bin/relay-armv7"),
        ],
        text=True,
        timeout=20,
        env=os.environ
        | {
            "GOWORK": "off",
            "GOENV": "off",
            "GOPROXY": "off",
            "GOTOOLCHAIN": "local",
        },
    ).splitlines()
    pins = sorted(
        [row["name"], row["version"], row["checksum"]] for row in rows
    )
    actual = sorted(
        line.split()[1:] for line in lines if line.startswith("\tdep\t")
    )
    flags = {
        line.split("\t")[-1] for line in lines if line.startswith("\tbuild\t")
    }
    if (
        not lines
        or not lines[0].endswith(": go" + TARGETS["toolchains"]["go"])
        or pins != actual
        or any(line.strip().startswith("=>") for line in lines)
        or not {
            "CGO_ENABLED=0",
            "GOARCH=arm",
            "GOARM=7",
            "GOOS=linux",
            "-trimpath=true",
        }
        <= flags
    ):
        raise ValueError("Go 宿主与锁文件或目标架构不一致")


def mihomo_candidate(folder: Path) -> dict:
    """Cross-check two local gzip files against previously reviewed metadata."""
    spec = importlib.util.spec_from_file_location(
        "release", ROOT / "clash-go/modules/release.py"
    )
    release = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(release)
    leaf = folder / "release.json"
    if leaf.is_symlink() or leaf.stat().st_size > 1 << 20:
        raise ValueError("版本元数据异常")
    data = json.loads(leaf.read_bytes(), object_pairs_hook=release._unique)
    if data["tag_name"] != TARGETS["mihomo"]:
        raise ValueError("候选版本不符")
    result = {}
    with tempfile.TemporaryDirectory() as tmp:
        for arch in ("armhf", "arm64"):
            doc = release.asset(data, arch)
            filename = release.official(arch, doc["version"]).rsplit("/", 1)[1]
            compressed = folder / filename
            if (
                compressed.is_symlink()
                or not compressed.is_file()
                or compressed.stat().st_size != doc["bytes"]
            ):
                raise ValueError("缺少匹配的压缩文件")
            result[arch] = release.expand(
                compressed.read_bytes(), Path(tmp) / arch, arch, doc
            )
    return result


def _bundled() -> dict:
    locks = {}
    for app, name in LOCK_NAMES.items():
        lock = json.loads((ROOT / f"_tools/{name}_checksums.json").read_bytes())
        for leaf, digest in lock.items():
            _verify(ROOT / app / leaf, digest)
        locks[app] = lock
    for k, digest in TARGETS["sdk"].items():
        if k != "revision":
            _verify(ROOT / "_sdk" / k, digest)
    upstream = json.loads((ROOT / "_tools/pet_trials/inputs.json").read_bytes())
    for path in (ROOT / "pet-go/native/epet").iterdir():
        _verify(path, upstream[path.name])
    entries = {}
    for name, spec in TARGETS["bundled"].items():
        checks = {}
        for app in spec["apps"]:
            for leaf in spec["assets"]:
                if name == "uplot":
                    leaf = (
                        "assets/web/vendor/"
                        if app == "clash-go"
                        else "assets/web/"
                    ) + leaf
                if "sha256" in spec:
                    _verify(ROOT / app / leaf, spec["sha256"])
                    digest = spec["sha256"]
                else:
                    digest = locks[app][leaf]
                previous = checks.setdefault(Path(leaf).name, digest)
                if previous != digest:
                    raise ValueError("跨应用静态库版本不一致 " + name)
        entries[name] = spec | {"checksums": checks}
    if entries["icepool"]["version"] != _literal(
        ROOT / "dice-go/icepool/__init__.py", "__version__"
    ):
        raise ValueError("Icepool 版本不一致")
    for app in ("dice-go", "pet-go"):
        web = ROOT / app / "assets/web"
        if (
            any(web.glob("three.*.min.js"))
            or "./three.core.js" not in (web / "three.module.js").read_text()
        ):
            raise ValueError("Three.js 模块不完整或混入旧版本")
    return entries


def system_packages() -> dict[str, list[str]]:
    """Read package declarations as data without importing application code."""
    result = {}
    for app, probe in PROBES.items():
        path = ROOT / app / probe
        packages = set(
            TARGETS["commonPackages"] + TARGETS["systemPackages"][app]
        )
        if app == "clash-go":
            packages.update(_literal(path, "PACKAGES").values())
            packages.update("python3-" + k for k in _literal(path, "OPTIONAL"))
        elif app == "monitor-go":
            packages.update(v[1] for v in _literal(path, "MODULES").values())
            packages.update(v[0] for v in _literal(path, "TOOLS").values())
        else:
            packages.update(v[1] for v in _literal(path, "PROVIDERS").values())
        if app == "ai-dashboard":
            packages.update(_literal(path, "SYSTEM_PACKAGES").values())
        result[app] = sorted(packages)
    return result


def compare_system(snapshot: dict, configured: dict) -> dict:
    """Compare a supplied device inventory offline. Never install packages."""
    if not isinstance(snapshot["packages"], dict) or snapshot["arch"] not in (
        "armhf",
        "arm64",
    ):
        raise ValueError("设备架构不支持")
    result = {}
    for package in sorted(set().union(*configured.values())):
        row = snapshot["packages"].get(package, {})
        if type(row) is not dict:
            raise ValueError("系统包记录必须为对象")
        installed, candidate = row.get("installed"), row.get("candidate")
        for v in (installed, candidate):
            if v is not None and (
                not isinstance(v, str)
                or not re.fullmatch("[0-9][a-zA-Z0-9.:+~_-]{0,126}", v)
            ):
                raise ValueError("设备包版本格式错误")
        if not candidate:
            state = "unknown"
        elif not installed:
            state = "missing"
        elif installed == candidate:
            state = "same"
        else:
            check = subprocess.run(
                ["dpkg", "--compare-versions", installed, "lt", candidate],
                capture_output=True,
                timeout=5,
            )
            if check.returncode not in (0, 1):
                raise ValueError("无法比较 Debian 版本")
            state = "upgrade" if check.returncode == 0 else "keep"
        result[package] = dict(
            installed=installed, candidate=candidate, state=state
        )
    return dict(arch=snapshot["arch"], packages=result)


def _assessment(family: str, item: dict) -> dict:
    """Separate the upstream release from the approved compatibility pin."""
    name, current = item["name"], item["version"]
    latest = item["target"]
    goal = item.get("compatible", latest)
    reason = item.get("reason", "")
    if not latest or not goal or current != goal:
        status = "pending"
    elif goal != latest:
        retained = (
            family == "assets"
            and name == "@tanstack/table-core"
            and goal == "8.21.3"
            and latest == "9.3.8"
            and bool(reason.strip())
        )
        status = "retained" if retained else "pending"
    elif "-alpha." in current:
        status = "prerelease"
    else:
        status = "current"
    previous = TARGETS["previousVersions"].get(name, current)
    return dict(
        family=family,
        name=name,
        previous=previous,
        updated=previous != current,
        version=current,
        latest=latest,
        compatible=goal,
        status=status,
        reason=reason,
    )


def _check_prices(rows: list[dict]) -> None:
    """Keep the meter, budget projection and both version displays aligned."""
    app = ROOT / "ai-dashboard"
    pin = next(
        r["version"] for r in rows if "/genai-prices/" in r["name"]
    )
    if _literal(app / "dashboard/fees.py", "VERSION") != pin:
        raise ValueError("预算版本与 Go 模块不符")
    for path, text in (
        ("native/meter.go", f'var priceVersion = "{pin}"'),
        ("dashboard/screen.py", "GenAI Prices Go " + pin),
        ("assets/web/app.js", "GenAI Prices Go " + pin),
    ):
        if text not in (app / path).read_text():
            raise ValueError("计量或双端版本不一致")


def inventory() -> dict:
    """Compare effective pins with the reviewed snapshot, without any network."""
    versions = _literal(ROOT / "voice-record/voice/packages.py", "VERSIONS")
    if set(versions) != set(TARGETS["voiceWheels"]):
        raise ValueError("录音依赖清单有变化")
    voice = [
        dict(
            name=k,
            version=v,
            target=TARGETS["voiceWheels"][k],
            source=f"https://pypi.org/project/{k}/{v}/",
            armhfWheel=k not in TARGETS["voiceWheelsWithoutArmhf"],
        )
        for k, v in versions.items()
    ]
    native_hash = build_monitor.native_fingerprint(build_monitor.APP)
    if native_hash != build_monitor.NATIVE_REVIEW:
        raise ValueError("iOS 原生构建输入和产物未同步")
    rust, go, bundled = _rust(), _go(), _bundled()
    _check_prices(go)
    if {r["name"] for r in rust if r["direct"] or r["name"] == "rsa"} != set(
        TARGETS["monitorNative"]
    ):
        raise ValueError("Rust 目标清单不完整")
    release = ROOT / "clash-go/modules/release.py"
    clash = _literal(release, "VERSION")
    assets = _literal(release, "ASSETS")
    if {arch: list(data) for arch, data in assets.items()} != TARGETS[
        "mihomoAssets"
    ]:
        raise ValueError("Mihomo 静态基线与双架构审核记录不一致")
    if TARGETS["toolchains"] != {
        "go": "1.27.5",
        **monitor_rsa.TOOLCHAINS,
    }:
        raise ValueError("构建工具版本未同步")
    try:
        monitor_rsa.check_lock(monitor_rsa.NATIVE / "Cargo.lock")
        rsa_ok = True
    except ValueError:
        rsa_ok = False
    pending = {}
    components = []
    for family, rows in (
        ("rust", [r for r in rust if r["direct"] or r["name"] == "rsa"]),
        ("go", go),
        ("python", voice),
        ("assets", [dict(name=k, **v) for k, v in bundled.items()]),
        (
            "program",
            [dict(name="mihomo", version=clash, target=TARGETS["mihomo"])],
        ),
    ):
        components.extend(_assessment(family, r) for r in rows)
        pending[family] = [
            r["name"]
            for r in rows
            if r["target"] and r["target"] != r["version"]
        ]
    sdk = TARGETS["sdk"]["revision"]
    components.append(
        _assessment("sdk", dict(name="appbase", version=sdk, target=sdk))
    )
    if not TARGETS["previousVersions"].keys() <= {
        r["name"] for r in components
    }:
        raise ValueError("升级清单有组件缺失")
    return dict(
        rsaLockFixed=rsa_ok,
        pending=pending,
        components=components,
        incompatible=[
            r["name"] for r in components if r["status"] == "pending"
        ],
        toolchains=TARGETS["toolchains"],
        deviceStatus="unverified",
        monitorNativeFingerprint=native_hash,
        monitorRust=rust,
        dashboardGo=go,
        voiceWheelPins=voice,
        bundled=bundled,
        sdk=TARGETS["sdk"],
        mihomo=dict(
            version=clash,
            target=TARGETS["mihomo"],
            source="https://github.com/MetaCubeX/mihomo/releases/tag/" + clash,
            assets=assets,
        ),
        systemPackages=system_packages(),
    )


def main() -> int:
    """Return 2 for invalid evidence and 1 for requested gates not met."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--json", action="store_true")
    parser.add_argument(
        "--check-go-binary",
        action="store_true",
        help="compare local Go build metadata to go.mod and go.sum",
    )
    parser.add_argument(
        "--mihomo-cache",
        type=Path,
        help="directory with reviewed release.json and both gzip assets",
    )
    parser.add_argument(
        "--require-compatible",
        action="store_true",
        help="fail on unexplained drift from approved project versions",
    )
    parser.add_argument(
        "--require-fixed",
        action="store_true",
        help="require the reviewed RSA floor in Cargo.lock",
    )
    parser.add_argument(
        "--system-snapshot",
        type=Path,
        help="read a sanitized, previously collected ARM inventory",
    )
    args = parser.parse_args()
    try:
        report = inventory()
        if args.check_go_binary:
            verify_go(report["dashboardGo"])
            report["goBinaryMatches"] = True
        if args.mihomo_cache:
            report["mihomoCandidate"] = mihomo_candidate(args.mihomo_cache)
            assets = report["mihomo"]["assets"]
            for arch, item in report["mihomoCandidate"].items():
                if tuple(assets[arch][1:5]) != (
                    item["bytes"],
                    item["expandedBytes"],
                    item["sha256"],
                    item["expandedSha256"],
                ):
                    raise ValueError("Mihomo 双架构基线与归档不一致")
        if args.system_snapshot:
            report["systemReview"] = compare_system(
                json.loads(args.system_snapshot.read_bytes()),
                report["systemPackages"],
            )
            report["deviceStatus"] = "snapshotOnly"
    except (
        ValueError,
        KeyError,
        OSError,
        TypeError,
        subprocess.SubprocessError,
    ) as exc:
        print("依赖证据无效", type(exc).__name__)
        return 2
    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        print(
            "rsa 锁文件安全下限", "通过" if report["rsaLockFixed"] else "未通过"
        )
        print(
            "重点组件",
            len(report["components"]),
            "本轮升级",
            sum(row["updated"] for row in report["components"]),
            "Rust 传递约束",
            sum(bool(row["constraint"]) for row in report["monitorRust"]),
        )
        print(
            "Rust 锁记录",
            len(report["monitorRust"]),
            "Go 运行模块",
            len(report["dashboardGo"]),
            "录音候选",
            len(report["voiceWheelPins"]),
            "系统清单",
            len(set().union(*report["systemPackages"].values())),
        )
        for kind, groups in report["pending"].items():
            print(kind, "上游差异", ", ".join(groups) or "无")
        for row in report["components"]:
            if row["status"] == "retained":
                print("兼容保留", row["name"], row["reason"])
        print("未满足兼容目标", ", ".join(report["incompatible"]) or "无")
        print("设备状态", report["deviceStatus"])
        if "goBinaryMatches" in report:
            print("Go 构建记录与模块摘要相符，未执行原生重建")
        if "mihomoCandidate" in report:
            print("Mihomo 本地元数据与双架构文件一致，未执行或安装程序")
        if "systemReview" in report:
            for k, v in report["systemReview"]["packages"].items():
                print(k, v["state"], v["installed"], v["candidate"])
    return int(
        (
            (args.require_fixed or args.require_compatible)
            and not report["rsaLockFixed"]
        )
        or (args.require_compatible and bool(report["incompatible"]))
    )


if __name__ == "__main__":
    raise SystemExit(main())
