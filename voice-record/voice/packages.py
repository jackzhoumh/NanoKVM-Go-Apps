"""Fixed system dependency plans without user-supplied package names."""

from __future__ import annotations

import hashlib
import importlib.metadata
import importlib.util
import json
import re
import shutil
import sysconfig
import tempfile
import zipfile
from pathlib import Path
from urllib.parse import urlsplit

from shared import apt
from shared.apt import SHA, Blocked, fingerprint, run

from .bootstrap import PROVIDERS
from .install import PACKAGE

POLICY = ("--no-install-recommends", "--no-remove", "--no-upgrade")
PIP = (
    "/usr/bin/python3",
    "-I",
    "-B",
    "-m",
    "pip",
    "--isolated",
    "--disable-pip-version-check",
    "--no-input",
    "--no-cache-dir",
)
INDEX = "https://pypi.org/simple"
# Missing distributions only. The resolver still needs a compatible binary
# for the actual interpreter. Firmware packages are never replaced here.
VERSIONS = {
    "audioop-lts": "0.3.1",
    "av": "19.1.0",
    "aiortc": "1.18.0",
    "tornado": "6.6.2",
    "cryptography": "51.0.1",
    "aioice": "0.15.1",
    "cffi": "2.1.1",
    "dnspython": "2.9.2",
    "ifaddr": "0.2.0",
    "google-crc32c": "1.9.1",
    "pycparser": "3.12",
    "pyee": "16.1.2",
    "pylibsrtp": "1.2.0",
    "pyopenssl": "26.5.1",
    "typing-extensions": "4.16.0",
}
RESERVE = 257 << 20


def _parts(value: str) -> tuple[int, ...]:
    return tuple(int(s) for s in re.findall(r"\d+", value.split(":")[-1])[:3])


def _wheel_versions(snapshot: dict) -> dict[str, str]:
    """Select old ABI constraints only when required by existing providers."""
    pins = VERSIONS.copy()
    installed = {
        k: _parts(v["version"]) for k, v in snapshot["installed"].items()
    }
    if installed.get("OpenSSL") == (26, 3, 0):
        pins["cryptography"] = "49.0.0"
    # The firmware's RTC release excludes PyAV 18. Do not try to upgrade
    # existing ICE, SRTP or other distributions to enable a newer RTC stack.
    if installed.get("aiortc") == (1, 15, 0):
        pins["av"] = "17.1.0"
    if "aiortc" not in installed and (
        installed.get("aioice", (1,)) < (0, 15, 1)
        or installed.get("pylibsrtp", (1,)) < (1,)
    ):
        pins["aiortc"] = "1.15.0"
        pins["av"] = "17.1.0"
    return pins


def _compatible(snapshot: dict, rows: list[dict]) -> bool:
    versions = {
        name: details["version"]
        for name, details in snapshot["installed"].items()
    }
    for row in rows:
        for module, (dist, package) in PROVIDERS.items():
            if row["name"].split(":")[0] in (package, dist.lower()):
                versions[module] = row["version"]

    def permits(module, lower, upper=None):
        if module not in versions:
            # Only check providers involved in this preview. pip/APT also
            # resolve the full dependency closure before approval.
            return True
        v = _parts(versions[module])
        return v >= lower and (upper is None or v < upper)

    rtc = _parts(versions.get("aiortc", ""))
    openssl = _parts(versions.get("OpenSSL", ""))
    if rtc >= (1, 15) and not permits("cryptography", (44,)):
        return False
    if rtc == (1, 15, 0) and not permits("av", (14,), (18,)):
        return False
    if rtc == (1, 18, 0) and not all(
        (
            permits("av", (14,), (20,)),
            permits("aioice", (0, 15, 1), (1,)),
            permits("pyee", (13,)),
            permits("pylibsrtp", (1,)),
            permits("google_crc32c", (1, 1)),
            permits("OpenSSL", (25,)),
        )
    ):
        return False
    if openssl == (26, 3, 0) and not permits("cryptography", (49,), (50,)):
        return False
    if openssl == (26, 5, 1) and not permits("cryptography", (49,), (52,)):
        return False
    if _parts(versions.get("cryptography", "")) >= (51,):
        minimum = (
            (2, 1, 1) if _parts(snapshot.get("python", "")) >= (3, 15) else (2,)
        )
        if not permits("cffi", minimum):
            return False
    return True


def _missing(snap: dict) -> list[str]:
    names = snap["missing"]
    if (
        snap["problem"] != "missing"
        or not names
        or any(m not in PROVIDERS or m in snap["installed"] for m in names)
    ):
        raise Blocked("broken")
    return sorted(set(names))


def apt_plan(snap: dict) -> dict:
    """Simulates only required additions; raises Blocked on conflicts."""
    result = apt.plan(snap, _missing(snap), PROVIDERS, POLICY, run, PACKAGE)
    if not _compatible(snap, result["packages"]):
        raise Blocked("incompatible")
    return result


def _space(plan: dict, destination: Path) -> None:
    if (
        shutil.disk_usage(destination).free
        < RESERVE + plan["download"] + plan["expanded"]
    ):
        raise Blocked("space")


def refresh() -> None:
    """Refreshes configured sources only after a separate touch confirmation."""
    apt.refresh(run)


def install_apt(snap: dict, digest: str) -> None:
    """Rechecks approved versions immediately before applying the plan."""
    apt.apply(apt_plan(snap), digest, run, _space)


def _pip_allowed() -> None:
    if (Path(sysconfig.get_path("stdlib")) / "EXTERNALLY-MANAGED").exists():
        raise Blocked("protected")
    if not (
        Path("/usr/bin/python3").is_file() and importlib.util.find_spec("pip")
    ):
        raise Blocked("pipUnavailable")


def _pip_rows(report: dict, direct: set[str], snap: dict) -> list[dict]:
    pins = _wheel_versions(snap)
    rows = []
    seen = set()
    for item in report["install"]:
        meta = item["metadata"]
        name = re.sub("[-_.]+", "-", meta["name"]).lower()
        version = meta["version"]
        info = item["download_info"]
        url = urlsplit(info["url"])
        digest = info["archive_info"]["hashes"]["sha256"]
        leaf = url.path.split("/")[-1]
        if (
            url.scheme != "https"
            or url.netloc != "files.pythonhosted.org"
            or url.query
            or url.fragment
            or not re.fullmatch(r"[a-zA-Z0-9_.+-]+\.whl", leaf)
            or not SHA.fullmatch(digest)
            or name in seen
            or pins.get(name) != version
            or not leaf.lower().startswith(
                name.replace("-", "_") + "-" + version + "-"
            )
        ):
            raise Blocked("wheel")
        if any(
            dist.lower() == name and mod in snap["installed"]
            for mod, (dist, _) in PROVIDERS.items()
        ):
            raise Blocked("shadow")
        try:
            importlib.metadata.version(name)
        except importlib.metadata.PackageNotFoundError:
            pass
        else:
            raise Blocked("shadow")
        seen.add(name)
        rows.append(
            {
                "name": name,
                "version": version,
                "arch": leaf[:-4].rsplit("-", 1)[-1],
                "wheel": leaf,
                "direct": name in direct,
                "sha256": digest,
            }
        )
    if not direct <= seen or not _compatible(snap, rows):
        raise Blocked("incompatible")
    return rows


def _resolve(snap: dict, folder: Path) -> dict:
    _pip_allowed()
    direct = {PROVIDERS[m][0].lower() for m in _missing(snap)}
    versions = _wheel_versions(snap)
    pins = [name + "==" + versions[name] for name in sorted(direct)]
    policy = folder / "constraints.txt"
    # Do not constrain installed providers to a different version.
    policy.write_text(
        "".join(
            name + "==" + version + "\n"
            for name, version in versions.items()
            if not any(
                dist.lower() == name and module in snap["installed"]
                for module, (dist, _) in PROVIDERS.items()
            )
        )
    )
    flags = ("--only-binary=:all:", "--index-url", INDEX)
    raw = run(
        *PIP,
        "install",
        "--dry-run",
        "--report",
        "-",
        "-q",
        *flags,
        "-c",
        str(policy),
        *pins,
        temporary=folder,
    )
    rows = _pip_rows(json.loads(raw), direct, snap)
    lock = folder / "wheels.txt"
    lock.write_text(
        "".join(
            r["name"]
            + "=="
            + r["version"]
            + " --hash=sha256:"
            + r["sha256"]
            + "\n"
            for r in rows
        )
    )
    run(
        *PIP,
        "download",
        *flags,
        "--no-deps",
        "--require-hashes",
        "-d",
        str(folder),
        "-r",
        str(lock),
        temporary=folder,
    )
    for row in rows:
        path = folder / row["wheel"]
        if path.is_symlink() or not path.is_file():
            raise Blocked("wheel")
        with path.open("rb") as stream:
            signed = hashlib.file_digest(stream, "sha256").hexdigest()
        if signed != row["sha256"]:
            raise Blocked("wheel")
        with zipfile.ZipFile(path) as archive:
            row["expanded"] = sum(item.file_size for item in archive.infolist())
        row["download"] = path.stat().st_size
    return apt.summary("pip", snap, rows) | {"appId": PACKAGE}


def wheels(snap: dict, cache: Path, approved: str | None = None) -> dict:
    """Resolves a pinned wheel plan or applies its approved offline files."""
    try:
        apt_plan(snap)
    except Blocked as reason:
        if str(reason) not in ("noCandidate", "incompatible"):
            raise
    else:
        raise Blocked("aptAvailable")
    _pip_allowed()
    with tempfile.TemporaryDirectory(dir=cache) as tmp:
        folder = Path(tmp)
        try:
            plan = _resolve(snap, folder)
        except Blocked as error:
            if str(error) == "command":
                raise Blocked("wheel") from None
            raise
        if approved is not None:
            if fingerprint(plan) != approved:
                raise Blocked("changed")
            _space(plan, Path("/usr/local"))
            _pip_allowed()
            run(
                *PIP,
                "install",
                "--no-index",
                "--find-links",
                tmp,
                "--no-deps",
                "--only-binary=:all:",
                "--require-hashes",
                "-r",
                str(folder / "wheels.txt"),
                temporary=folder,
                write=True,
            )
            run(*PIP, "check", temporary=folder)
        return plan
