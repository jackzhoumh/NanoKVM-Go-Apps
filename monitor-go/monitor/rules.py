"""Validated configuration used by both Monitor and its standalone boot check."""

import base64
import hashlib
import ipaddress
import json
import math
import re

SOURCES = {
    "linux": ("ssh", "prometheus"),
    "windows": ("ssh", "prometheus"),
    "macos": ("ssh", "prometheus"),
    "android": ("adb",),
    "ios": ("ios",),
    "local": ("local",),
}
DEFAULT = {
    "name": "NanoKVM",
    "platform": "local",
    "mode": "local",
    "intervalMs": 1000,
    "processSeconds": 30,
    "processes": False,
}
INITIAL = {
    "devices": {"local": DEFAULT},
    "revision": 0,
    "backgroundEnabled": True,
    "autoStartEnabled": False,
    "storeDataEnabled": False,
    "storeUntilMs": 0,
    "storageReview": False,
    "physical": "",
    "vault": {},
}
TOP = (
    "cpuPct",
    "ramPct",
    "diskPct",
    "gpuPct",
    "npuPct",
    "tempC",
    "rxBps",
    "txBps",
    "readBps",
    "writeBps",
)


class Invalid(ValueError):
    """A safe message that can be displayed on either surface."""


def require(ok: object, text: str = "参数无效") -> None:
    if not ok:
        raise Invalid(text)


def integer(value: int, low: int, high: int) -> int:
    require(type(value) is int and low <= value <= high)
    return value


def label(value: str, limit: int = 60) -> str:
    require(
        isinstance(value, str)
        and 0 < len(value) <= limit
        and value.isprintable()
    )
    return value


def address(host: str) -> str:
    """Limits active probes to an explicitly entered private address."""
    try:
        ip = ipaddress.IPv4Address(label(host))
    except ValueError:
        raise Invalid("需填写局域网地址") from None
    require(
        any(
            ip in ipaddress.ip_network((n, k))
            for n, k in (
                (0x0A000000, 8),
                (0xAC100000, 12),
                (0xC0A80000, 16),
                (0x64400000, 10),
            )
        ),
        "仅支持内网地址",
    )
    return str(ip)


def fingerprint(public: str) -> str:
    parts = public.split()
    require(
        len(parts) >= 2
        and parts[0] in ("ssh-ed25519", "ecdsa-sha2-nistp256", "ssh-rsa")
    )
    try:
        blob = base64.b64decode(parts[1], validate=True)
    except ValueError:
        raise Invalid("主机公钥格式错误") from None
    require(
        32 < len(blob) < 4096
        and blob[4 : 4 + len(parts[0])] == parts[0].encode()
    )
    return "SHA256:" + base64.b64encode(
        hashlib.sha256(blob).digest()
    ).decode().rstrip("=")


def device(raw: dict, local: bool = False) -> dict:
    """Normalizes a device without retaining request credentials."""
    require(type(raw) is dict)
    platform = raw["platform"]
    require(platform in SOURCES and local == (platform == "local"))
    mode = raw.get("mode", "auto")
    choices = SOURCES[platform]
    require(mode == "local" if local else mode in ("auto", "browser", *choices))
    value = {
        "name": label(raw["name"]),
        "platform": platform,
        "mode": mode,
        "intervalMs": integer(
            raw.get("intervalMs", 5000), 200 if local else 1000, 3600000
        ),
        "processSeconds": integer(raw.get("processSeconds", 30), 5, 3600),
        "processes": raw.get("processes", False),
    }
    require(type(value["processes"]) is bool)
    if local or mode == "browser":
        return value
    kind = choices[0] if mode == "auto" else mode
    value["host"] = address(raw["host"])
    if kind != "ios":
        value["port"] = integer(raw.get("port"), 1, 65535)
    if kind == "ssh":
        user = raw.get("user", "")
        require(
            re.fullmatch(r"[A-Za-z0-9_][A-Za-z0-9_.@\\-]{0,95}", user),
            "登录名无效",
        )
        pub = " ".join(label(raw.get("hostKey", ""), 8192).split()[:2])
        value["user"] = user
        value.update(hostKey=pub, fingerprint=fingerprint(pub))
    if kind == "prometheus":
        path = raw.get("path", "/metrics")
        require(
            re.fullmatch(r"/[A-Za-z0-9_./-]{0,255}", path) and ".." not in path
        )
        mapping = raw.get("mapping", {})
        require(
            type(mapping) is dict
            and all(
                k in TOP and re.fullmatch("[a-zA-Z_:][a-zA-Z0-9_:]{0,120}", v)
                for k, v in mapping.items()
            )
        )
        value.update(path=path, mapping=mapping, tls=raw.get("tls", True))
        require(type(value["tls"]) is bool)
    return value


def preferences(raw: bytes) -> dict:
    """Fails closed on unknown, malformed or foreign persisted settings."""
    d = json.loads(raw)
    require(isinstance(d, dict))
    flags = {
        "autoStartEnabled",
        "storeDataEnabled",
        "storageReview",
        "storeUntilMs",
    }
    if set(d) == (set(INITIAL) - flags) | {"bootRecord"}:
        # A grant to record at boot cannot authorize all future sessions.
        require(not d["bootRecord"] or d["backgroundEnabled"])
        d.update(
            autoStartEnabled=d["backgroundEnabled"],
            storageReview=d.pop("bootRecord"),
            storeDataEnabled=False,
            storeUntilMs=0,
        )
    require(set(d) == set(INITIAL))
    integer(d["revision"], 0, 2**53 - 1)
    for field in (
        "backgroundEnabled",
        "autoStartEnabled",
        "storeDataEnabled",
        "storageReview",
    ):
        require(type(d[field]) is bool)
    integer(d["storeUntilMs"], 0, 2**53 - 1)
    require(not d["storeUntilMs"] or d["storeDataEnabled"])
    require(not d["storageReview"] or not d["storeDataEnabled"])
    devices = d["devices"]
    require("local" in devices and len(devices) <= 11)
    require(not d["physical"] or d["physical"] in devices.keys() - {"local"})
    for key, val in devices.items():
        require(key == "local" or re.fullmatch("[a-f0-9]{12}", key))
        require(device(val, key == "local") == val)
    require(set(d["vault"]) <= set(devices))
    for val in d["vault"].values():
        require(
            isinstance(val, str)
            and len(base64.b64decode(val, validate=True)) >= 28
        )
    return d


def clean(value):
    """Removes nonfinite provider values before canonical JSON encoding."""
    if isinstance(value, dict):
        return {k: clean(v) for k, v in value.items()}
    if isinstance(value, (tuple, list)):
        return [clean(v) for v in value]
    if isinstance(value, float) and not math.isfinite(value):
        return None
    return value
