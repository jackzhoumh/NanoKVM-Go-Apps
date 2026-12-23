"""Strict APT planning shared by independently installed applications."""

import hashlib
import json
import os
import re
import subprocess
from collections.abc import Callable
from pathlib import Path

APT = "/usr/bin/apt-get"
CACHE = "/usr/bin/apt-cache"
READ_ONLY = ("-o", "Dir::Cache::pkgcache=", "-o", "Dir::Cache::srcpkgcache=")
NAME = re.compile(r"[a-z0-9][a-z0-9+.-]*(?::[a-z0-9-]+)?")
VERSION = re.compile(r"[0-9][0-9a-zA-Z.:+~_-]*")
SHA = re.compile(r"[a-f0-9]{64}")


class Blocked(Exception):
    """A safe public reason without command output or repository URLs."""


def fingerprint(value: dict) -> str:
    """Hashes the exact dependency snapshot or plan including all versions."""
    data = json.dumps(value, sort_keys=True, separators=(",", ":")).encode()
    return hashlib.sha256(data).hexdigest()


def run(*args: str, temporary: Path | None = None, write: bool = False) -> str:
    """Runs a fixed package command with no interactive prompts or raw logs."""
    env = {
        "PATH": "/usr/sbin:/usr/bin:/sbin:/bin",
        "LC_ALL": "C",
        "DEBIAN_FRONTEND": "noninteractive",
        "PIP_CONFIG_FILE": os.devnull,
        "HOME": "/nonexistent",
    }
    if temporary:
        env["TMPDIR"] = str(temporary)
    try:
        result = subprocess.run(
            args,
            env=env,
            stdin=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL if write else subprocess.PIPE,
            text=True,
            check=True,
            timeout=None if write else 120,
        )
    except (OSError, subprocess.SubprocessError, UnicodeError):
        raise Blocked("command") from None
    return result.stdout or ""


def audit(execute: Callable) -> None:
    """Rejects incomplete dpkg transactions before invoking APT."""
    if execute("/usr/bin/dpkg", "--audit").strip():
        raise Blocked("audit")


def _candidate(policy: str) -> str:
    candidates = re.findall(
        r"^[ \t]*Candidate:[ \t]*(\S+)[ \t]*$", policy, re.MULTILINE
    )
    if not candidates or candidates == ["(none)"]:
        raise Blocked("noCandidate")
    if len(candidates) != 1 or not VERSION.fullmatch(candidates[0]):
        raise Blocked("unknown")
    return candidates[0]


def _metadata(body: str, arch: str, version: str) -> dict:
    fields = {}
    required = {"Version", "Architecture", "Size", "Installed-Size", "SHA256"}
    for line in body.splitlines():
        key, _, value = line.partition(":")
        if key in required:
            if key in fields:
                raise Blocked("unknown")
            fields[key] = value.strip()
    if (
        fields.keys() != required
        or fields["Version"] != version
        or fields["Architecture"] not in (arch, "all")
        or not SHA.fullmatch(fields["SHA256"])
        or not all(
            re.fullmatch(r"[0-9]{1,20}", fields[key])
            for key in ("Size", "Installed-Size")
        )
    ):
        raise Blocked("unknown")
    return {
        "arch": fields["Architecture"],
        "sha256": fields["SHA256"],
        "download": int(fields["Size"]),
        "expanded": int(fields["Installed-Size"]) * 1024,
    }


def _additions(text: str):
    for line in text.splitlines():
        if line.startswith(("Remv ", "Purg ", "ReInst ")):
            raise Blocked("changes")
        if not line.startswith("Inst "):
            continue
        # An existing version in brackets is a change, never an addition.
        parsed = re.fullmatch(r"Inst (\S+) \((\S+) ([^)]*)\)", line)
        if not parsed:
            raise Blocked("changes")
        name, version, repository = parsed.groups()
        if (
            not NAME.fullmatch(name)
            or not VERSION.fullmatch(version)
            or not repository.strip()
            or repository.lstrip().startswith("[")
        ):
            raise Blocked("unknown")
        yield name, version, repository


def _apt_rows(
    text: str,
    direct: dict,
    arch: str,
    snap: dict,
    providers: dict,
    execute: Callable,
) -> list[dict]:
    installed = {
        pkg for k, (_, pkg) in providers.items() if k in snap["installed"]
    }
    rows = []
    seen = set()
    for name, version, repository in _additions(text):
        plain, _, suffix = name.partition(":")
        if plain in seen or suffix and suffix != arch:
            raise Blocked("unknown")
        seen.add(plain)
        if plain in direct and direct[plain] != version:
            raise Blocked("changed")
        if plain in installed:
            raise Blocked("shadow")
        body = execute(
            CACHE, *READ_ONLY, "show", "--no-all-versions", name + "=" + version
        )
        label = repository.split()[0]
        rows.append(
            {
                **_metadata(body, arch, version),
                "name": name,
                "version": version,
                "direct": plain in direct,
                "current": None,
                "origin": label[:64]
                if re.fullmatch(r"[a-zA-Z0-9_.:+/-]+", label)
                and "://" not in repository
                else "APT",
                "originDigest": hashlib.sha256(repository.encode()).hexdigest(),
            }
        )
    if not rows or not direct.keys() <= seen:
        raise Blocked("broken")
    return rows


def summary(source: str, snap: dict, rows: list[dict]) -> dict:
    """Returns a deterministic plan from strictly positive per-file sizes."""
    if not rows or any(r["download"] <= 0 or r["expanded"] <= 0 for r in rows):
        raise Blocked("unknown")
    return {
        "source": source,
        "snapshot": fingerprint(snap),
        "abi": snap["abi"],
        "packages": sorted(rows, key=lambda r: (not r["direct"], r["name"])),
        "download": sum(r["download"] for r in rows),
        "expanded": sum(r["expanded"] for r in rows),
    }


def plan(
    snap: dict,
    names: list[str],
    providers: dict,
    policy: tuple,
    execute: Callable,
    app_id: str,
) -> dict:
    """Simulates exact additions, refusing ambiguous packages or sources."""
    if not names or not set(names) <= set(providers):
        raise Blocked("unknown")
    audit(execute)
    arch = execute("/usr/bin/dpkg", "--print-architecture").strip()
    if not re.fullmatch("[a-z0-9-]+", arch):
        raise Blocked("unknown")
    if not any(Path("/var/lib/apt/lists").glob("*_Packages*")):
        raise Blocked("index")
    # Reuse an exact query only within this simulation.
    policies = {}

    def policy_for(name: str) -> str:
        if name not in policies:
            policies[name] = execute(CACHE, *READ_ONLY, "policy", name)
        return policies[name]

    direct = {
        pkg: _candidate(policy_for(pkg))
        for pkg in sorted({providers[name][1] for name in names})
    }
    pins = [f"{k}={v}" for k, v in sorted(direct.items())]
    text = execute(APT, *READ_ONLY, "-s", *policy, "install", *pins)
    rows = _apt_rows(text, direct, arch, snap, providers, execute)
    for row in rows:
        # Bind the complete candidate origin (excluding any raw source URL).
        policy_text = policy_for(row["name"])
        if not policy_text.strip():
            raise Blocked("unknown")
        row["sourceDigest"] = hashlib.sha256(policy_text.encode()).hexdigest()
    result = summary("apt", snap, rows)
    result.update(
        appId=app_id,
        policy=list(policy),
        architecture=arch,
        simulation=hashlib.sha256(text.encode()).hexdigest(),
        pinned=pins,
        peakBytes=result["download"] + result["expanded"],
    )
    return result


def apply(
    reviewed: dict, digest: str, execute: Callable, space: Callable
) -> None:
    """Applies a newly recomputed, approved plan and verifies every version."""
    if fingerprint(reviewed) != digest:
        raise Blocked("changed")
    space(reviewed, Path("/usr"))
    space(reviewed, Path("/var/cache/apt"))
    execute(
        APT,
        "-y",
        *reviewed["policy"],
        "install",
        *reviewed["pinned"],
        write=True,
    )
    audit(execute)
    for row in reviewed["packages"]:
        current = execute(
            "/usr/bin/dpkg-query",
            "-W",
            "-f=${db:Status-Status} ${Version}",
            row["name"],
        ).strip()
        if current != "installed " + row["version"]:
            raise Blocked("audit")


def refresh(execute: Callable) -> None:
    """Refreshes configured sources on separate approval only."""
    audit(execute)
    execute(APT, "-o", "APT::Update::Error-Mode=any", "update", write=True)
