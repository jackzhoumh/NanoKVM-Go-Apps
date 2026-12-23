"""Narrow adapter for a reviewed factory script, without password handling."""

import hashlib
import json
import re
import secrets
import subprocess
from pathlib import Path

SCRIPT = Path("/opt/scripts/wifi.sh")
DIGEST = "e51d71d7ae8cab1a1735ce7e277bf77bd12424f265e9414a51c276c075dc8c59"


def _check(ok):
    if not ok:
        raise ValueError("无线状态无法安全回切")


def _call(verb, name=None):
    _check(
        not SCRIPT.is_symlink()
        and SCRIPT.stat().st_uid == 0
        and not SCRIPT.stat().st_mode & 0o022
    )
    _check(hashlib.sha256(SCRIPT.read_bytes()).hexdigest() == DIGEST)
    _check(
        verb
        in (
            "status",
            "boot_enabled",
            "saved",
            "scan",
            "connect",
            "remove",
            "on",
            "off",
        )
    )
    args = [str(SCRIPT), verb]
    if verb in ("connect", "remove"):
        _check(_safe(name))
        args.append(name)
    return (
        subprocess.check_output(
            args,
            timeout=45,
            stderr=subprocess.DEVNULL,
            env={"PATH": "/usr/sbin:/usr/bin:/sbin:/bin"},
        )
        .decode()
        .strip()
    )


def _safe(name):
    return bool(
        isinstance(name, str)
        and name
        and name.isprintable()
        and not name.startswith("-")
        and len(re.sub(r"^\[(2\.4G|5G)\] ", "", name).encode()) <= 32
        and name == name.strip()
        and "\\" not in name
    )


def status() -> dict:
    """Reads observed connection, saved labels and separate boot intent."""
    result = _call("status")
    current = result[10:] if result.startswith("CONNECTED ") else None
    intent = _call("boot_enabled")
    names = (
        [r["ssid"] for r in json.loads(_call("saved"))]
        if intent == "true" or current
        else []
    )
    _check(intent in ("true", "false"))
    return {"current": current, "saved": names, "enabled": intent == "true"}


def _safe_path():
    _check(Path("/proc/sys/net/ipv4/ip_forward").read_text().strip() == "0")
    _check(not Path("/etc/kvm/wifi_before_ap.conf").exists())
    for proc in Path("/proc").glob("[0-9]*/comm"):
        try:
            _check(proc.read_text().strip() not in ("hostapd", "udhcpd"))
        except FileNotFoundError:
            continue
    filters = subprocess.check_output(["/usr/sbin/iptables-save"], timeout=4)
    _check(
        not re.search(
            rb"^-A (FORWARD|POSTROUTING|PREROUTING) ", filters, re.MULTILINE
        )
    )


def scan() -> dict:
    """Requires an explicit scan. Does not infer security from saved names."""
    _safe_path()
    _check(status()["enabled"])
    rows = json.loads(_call("scan"))
    saved = status()["saved"]
    seen = [r["ssid"] for r in rows]
    result = []
    for row in rows[:64]:
        name = row["ssid"]
        allowed = (
            _safe(name)
            and seen.count(name) == 1
            and (name in saved or row["security"] == "OPEN")
        )
        result.append(
            {
                "name": name,
                "frequency": row["frequency"],
                "security": row["security"],
                "allowed": allowed,
            }
        )
    return {"targets": result}


def prepare(target: dict) -> dict:
    """Binds an exact result and the last confirmed, recoverable connection."""
    observed = status()
    previous = observed["current"]
    _check(
        observed["enabled"]
        and _safe(previous)
        and previous in observed["saved"]
    )
    _check(target["allowed"] and target in scan()["targets"])
    for selected in (previous, target["name"]):
        normalized = re.sub(r"^\[(2\.4G|5G)\] ", "", selected)
        _check(normalized and not normalized.startswith("-"))
        _check(
            all(
                old == selected
                or re.sub(r"^\[(2\.4G|5G)\] ", "", old) != normalized
                for old in observed["saved"]
            )
        )
    name = target["name"]
    _check(previous != name and status() == observed)
    return {
        "id": secrets.token_hex(12),
        "old": previous,
        "target": name,
        "saved": observed["saved"],
        "new": name not in observed["saved"],
    }


def verify(expected: str) -> dict:
    """Checks association, address, default route and resolver availability."""
    value = status()
    _check(value["current"] == expected and value["enabled"])
    routes = json.loads(
        subprocess.check_output(
            ["/usr/sbin/ip", "-j", "-4", "route", "show", "default"], timeout=3
        )
    )
    _check(len(routes) == 1)
    device = routes[0]["dev"]
    _check(Path("/sys/class/net", device, "wireless").is_dir())
    addr = json.loads(
        subprocess.check_output(
            ["/usr/sbin/ip", "-j", "-4", "addr", "show", "dev", device],
            timeout=3,
        )
    )
    _check(
        addr[0]["addr_info"]
        and re.search(
            r"^nameserver\s", Path("/etc/resolv.conf").read_text(), re.MULTILINE
        )
    )

    sources = [
        r["local"] for r in addr[0]["addr_info"] if r.get("scope") == "global"
    ]
    _check(len(sources) == 1)
    return {
        "device": device,
        "source": sources[0],
        "index": addr[0]["ifindex"],
        "gateway": routes[0].get("gateway"),
        "resolver": hashlib.sha256(
            Path("/etc/resolv.conf").read_bytes()
        ).hexdigest(),
    }


def connect(trial: dict) -> dict:
    """Invokes exactly one saved or explicitly open target, then verifies."""
    _safe_path()
    if "power" in trial:
        _call("on" if trial["power"] else "off")
        return verify_power(trial["power"])
    _check(status()["saved"] == trial["saved"])
    _call("connect", trial["target"])
    return verify(trial["target"])


def rollback(trial: dict) -> None:
    """Refuses to overwrite another actor's connection or network entries."""
    _safe_path()
    now = status()
    if "power" in trial:
        if not trial["wasEnabled"]:
            if now["enabled"]:
                _call("off")
            verify_power(False)
            return
        if not now["enabled"]:
            _call("on")
            now = status()
    _check(now["current"] in (None, trial["old"], trial["target"]))
    _check(trial["old"] in now["saved"])
    if now["current"] != trial["old"]:
        _call("connect", trial["old"])
    restored = verify(trial["old"])
    if trial.get("baseline"):
        _check(
            all(
                restored[k] == trial["baseline"][k]
                for k in ("device", "index", "gateway", "resolver")
            )
        )
    if trial["new"] and trial["target"] in status()["saved"]:
        _check(
            set(status()["saved"]) == set(trial["saved"]) | {trial["target"]}
        )
        _call("remove", trial["target"])
    _check(set(status()["saved"]) == set(trial["saved"]))


def prepare_power(enabled: bool) -> dict:
    """Captures a recoverable factory power transition without credential data."""
    _safe_path()
    observed = status()
    _check(type(enabled) is bool and enabled != observed["enabled"])
    current = observed["current"]
    _check(
        (enabled and current is None)
        or (not enabled and _safe(current) and current in observed["saved"])
    )
    return {
        "id": secrets.token_hex(12),
        "power": enabled,
        "wasEnabled": observed["enabled"],
        "old": current,
        "saved": observed["saved"],
        "target": None,
        "new": False,
    }


def verify_power(enabled: bool) -> dict:
    """Checks the boot intent and verifies association if enabled."""
    now = status()
    _check(now["enabled"] is enabled)
    if enabled:
        _check(_safe(now["current"]))
        return verify(now["current"])
    else:
        _check(now["current"] is None)
        return {}
