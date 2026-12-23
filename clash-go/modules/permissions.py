"""Device-bound external controller grants, isolated from profile backups."""

import hashlib
import hmac
import ipaddress
import math
import re
import secrets
import time
from urllib.parse import urlsplit

from shared import cleanup, storage, webport

from . import core, store
from .codec import require

PORT = 9090
ORIGIN = "https://metacubex.github.io"
LIFETIMES = {"session": 0, "day": 86400, "month": 2592000, "forever": 0}
READ = {
    "names": "节点及组原名",
    "providers": "集合摘要",
    "rules": "规则列表",
    "payload": "规则匹配内容",
    "hits": "规则命中统计",
    "connections": "连接摘要",
    "host": "连接域名",
    "sourceIP": "来源 IP",
    "sourcePort": "来源端口",
    "destinationIP": "目标 IP",
    "destinationPort": "目标端口",
    "rulePayload": "命中内容",
    "traffic": "内核流量",
    "memory": "内核内存",
    "logs": "脱敏事件",
    "package": "套餐用量及到期",
}
WRITE = {
    "select": "手动选节点",
    "delay": "授权目标测速",
    "mode": "切换代理模式",
    "rule": "规则启停",
    "disconnect": "断开单条",
    "disconnectAll": "全部断开",
}
DEFAULT_READ = [
    "names",
    "providers",
    "rules",
    "connections",
    "traffic",
    "memory",
]
PURPOSE = b"external-control/1"


def defaults() -> dict:
    """Returns new, unapproved settings. The listener is initially absent."""
    return {
        "port": PORT,
        "origins": [ORIGIN],
        "clients": [],
        "private": False,
        "duration": "session",
        "read": list(DEFAULT_READ),
        "write": [],
    }


def origin(value: str) -> str:
    """Rejects paths, wildcards and ambiguous authority spellings."""
    require(
        isinstance(value, str)
        and value.isascii()
        and value.isprintable()
        and len(value) <= 255
    )
    u = urlsplit(value)
    host = u.hostname or ""
    if ":" in host:
        host = "[" + str(ipaddress.IPv6Address(host)) + "]"
    else:
        require(
            all(
                re.fullmatch(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?", part)
                for part in host.split(".")
            )
        )
    standard = (
        "https://" + host + (f":{u.port}" if u.port not in (None, 443) else "")
    )
    require(
        value == standard and u.port != 0, "请填写精确 HTTPS 来源，不含路径"
    )
    return standard


def validate(config: dict, link: dict) -> dict:
    """Normalizes an explicit subset of the local management network."""
    require(type(config) is dict and config.keys() == defaults().keys())
    require(webport.valid(config["port"]) and type(config["private"]) is bool)
    require(config["duration"] in LIFETIMES)
    for key, choices in (("read", READ), ("write", WRITE)):
        data = config[key]
        require(
            type(data) is list
            and len(data) == len(set(data))
            and set(data) <= choices.keys()
        )
    for key in ("origins", "clients"):
        require(
            type(config[key]) is list and 0 < len(config[key]) <= 16,
            "请指定来源和客户端",
        )
    origins = [origin(v) for v in config["origins"]]
    require(len(set(origins)) == len(origins))
    parent = ipaddress.ip_network(link["network"])
    nets = []
    for v in config["clients"]:
        require(type(v) is str and len(v) <= 64 and "%" not in v)
        net = ipaddress.ip_network(v)
        require(
            net.version == parent.version and net.subnet_of(parent),
            "客户端超出管理范围",
        )
        nets.append(str(net))
    read, write = set(config["read"]), set(config["write"])
    require(
        "connections" in read
        or not (read.intersection(core.DETAIL_FIELDS) or "disconnect" in write),
        "连接字段和单条断开需要连接摘要",
    )
    require(
        "rules" in read or not (read & {"payload", "hits"} or "rule" in write),
        "请先开启规则列表",
    )
    require("package" not in read or "providers" in read, "套餐需要集合摘要")
    return dict(config, clients=sorted(set(nets)), origins=sorted(origins))


def check_port(app: object, port: int) -> None:
    """Exempts only this API's default from the common service registry."""
    blocked = app.business_ports() - {app.external_port}
    reserved = app.web.reserved
    if app.web.ready:
        reserved = dict.fromkeys(app.web.rpc({"op": "load"})["reserved"], "")
    selection = webport.Selection(reserved, blocked | app.web.protected)
    reason = selection.reason(port)
    if reason and not (port == PORT and reason in ("common", "registered")):
        candidate = selection.next_free(port + 1)
        require(
            False, "端口不可用" + (f"，建议 {candidate}" if candidate else "")
        )


def reduced(old: dict, new: dict) -> bool:
    """Checks if a live grant may be narrowed without a new approval."""
    return (
        old["port"] == new["port"]
        and old["duration"] == new["duration"]
        and (old["private"] or not new["private"])
        and all(
            set(new[k]) <= set(old[k]) for k in ("read", "write", "origins")
        )
        and all(
            any(
                ipaddress.ip_network(ip).subnet_of(ipaddress.ip_network(parent))
                for parent in old["clients"]
            )
            for ip in new["clients"]
        )
    )


def digest(key: str) -> str:
    """Derives the stored verifier for a random one-time-displayed key."""
    return hashlib.sha256(key.encode()).hexdigest()


class Grant:
    """Holds the active record and a short-lived, browser-owned review."""

    def __init__(self, manager):
        self.manager = manager
        self.vault = manager.app.vault
        self.path = self.vault.budget.data / "external.enc"
        self.config = defaults()
        self.record = {}
        self.pending = None
        self.delivery = None
        self.reason = "未启用"
        self.until = 0
        self.wall = 0
        self.generation = secrets.token_hex(12)

    def valid(self) -> bool:
        """Fails closed on expiry, clock rollback or changed device identity."""
        if (
            not self.record
            or self.record["link"] != self.manager.link
            or self.record["cert"] != self.manager.fingerprint
        ):
            return False
        now = time.time()
        if self.record["end"]:
            if (
                not math.isfinite(now)
                or now < self.wall - 2
                or now >= self.record["end"]
                or time.monotonic() >= self.until
            ):
                return False
            self.wall = max(now, self.wall)
        return True

    def accepts(self, key: str) -> bool:
        """Checks a high-entropy controller key without exposing its value."""
        return (
            self.valid()
            and len(key) == 43
            and key.isascii()
            and hmac.compare_digest(self.record["verifier"], digest(key))
        )

    def persist(self, record: dict) -> None:
        """Writes and verifies only persistent grants, never the plaintext."""
        if self.path.is_symlink():
            raise ValueError("授权记录路径无效")
        if self.path.exists():
            cleanup.private_file(self.path, 32768)
            store.unseal(self.vault.key, PURPOSE, self.path.read_bytes())
        if not record or record["config"]["duration"] == "session":
            self.path.unlink(missing_ok=True)
            storage.sync(self.path.parent)
            return
        blob = store.seal(self.vault.key, PURPOSE, record)
        with self.vault.budget.write(len(blob)):
            store.atomic(self.path, blob)
        require(self.path.read_bytes() == blob)

    def restore(self) -> None:
        """Restores an approved record only for the same interface and TLS."""
        if not self.path.exists() and not self.path.is_symlink():
            return
        cleanup.private_file(self.path, 32768)
        r = store.unseal(self.vault.key, PURPOSE, self.path.read_bytes())
        config = validate(r["config"], self.manager.link)
        require(config["duration"] != "session" and config == r["config"])
        require(
            r["link"] == self.manager.link
            and r["cert"] == self.manager.fingerprint
        )
        if r["end"]:
            now = time.time()
            require(r["start"] <= now < r["end"])
            self.wall = now
            self.until = time.monotonic() + r["end"] - now
        self.record, self.config = r, config
        self.reason = "已授权"

    def issue(
        self, config: dict, sid: str, *, retain=False, rotate=True
    ) -> None:
        """Activates the reviewed scope and optionally rotates the shared key."""
        now = time.time()
        seconds = LIFETIMES[config["duration"]]
        require(
            not seconds or math.isfinite(now) and now > 1600000000,
            "请核对设备时间",
        )
        key = secrets.token_urlsafe(32) if rotate else ""
        record = {
            "link": dict(self.manager.link),
            "cert": self.manager.fingerprint,
            "config": config,
            "verifier": digest(key) if rotate else self.record["verifier"],
            "start": self.record["start"] if retain else now,
            "end": (
                self.record["end"]
                if retain
                else now + seconds if seconds else 0
            ),
        }
        self.persist(record)
        if not retain:
            self.wall, self.until = now, time.monotonic() + seconds
        self.config, self.record = config, record
        self.generation = secrets.token_hex(12)
        self.delivery = (sid, key, time.monotonic() + 120) if key else None
        self.pending = None
        self.reason = "已开启"

    def view(self, sid: str = "") -> dict:
        """Provides the control settings without keys or their verifiers."""
        now = time.monotonic()
        if self.pending and now >= self.pending["until"]:
            self.pending = None
        if self.delivery and now >= self.delivery[2]:
            self.delivery = None
        return {
            "config": self.config,
            "enabled": self.valid(),
            "generation": self.generation,
            "status": self.reason,
            "expires": self.record.get("end"),
            "waiting": bool(self.pending),
            "claimable": bool(self.delivery and self.delivery[0] == sid),
            "readLabels": READ,
            "writeLabels": WRITE,
        }
