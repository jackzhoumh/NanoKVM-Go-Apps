"""Private Unix clients, bounded controller reads and verified selections."""

import http.client
import socket
import stat
import subprocess
import sys
import threading
import time
from pathlib import Path
from urllib.parse import quote, urlencode

from . import network, release
from .codec import (
    LOCAL as LOCAL,
    rpc as rpc,
    MAX_BODY,
    MIB,
    Rejected,
    decode,
    encode,
    require,
)

ROOT = Path(__file__).resolve().parents[1]
CORE = ROOT / "cores/active/mihomo"
OPS = "/run/clash-go-ops/ops.sock"
CONTROL = "/run/clash-go-core/controller.sock"

# Enable only after the Go+ device matrix has qualified this implementation.
# This is a build decision, never a flag from profiles, HTTP or the environment.
PARALLEL_VERIFIED = False


def probe_profile() -> tuple[int, str]:
    """Returns independent delay capacity without changing other limits."""
    try:
        board = Path("/proc/device-tree/model").read_bytes().rstrip(b"\0")
        memory = next(
            int(row.split()[1])
            for row in Path("/proc/meminfo").read_text().splitlines()
            if row.startswith("MemTotal:")
        )
        if not board.startswith(b"NanoKVM-Go") or not 0 < memory <= 512 * 1024:
            return 1, "unknown"
        if memory <= 256 * 1024:
            return 1, "base"
        return (2, "") if PARALLEL_VERIFIED else (1, "unverified")
    except (OSError, IndexError, StopIteration, ValueError):
        return 1, "unknown"


class ProbeMeter:
    """Counts overlapping controller calls, independently of queue length."""

    def __init__(self):
        self.limit, self.reason = probe_profile()
        self.lock = threading.Lock()
        self.active = self.peak = 0
        self.paused = False

    def state(self) -> dict:
        """Returns current pressure, dispatch budget and measured concurrency."""
        with self.lock:
            return {
                "limit": 0 if self.paused else self.limit,
                "active": self.active,
                "peak": self.peak,
                "reason": "pressure" if self.paused else self.reason,
            }

    def measure(self, controller: object, node: str, target: str) -> int | None:
        """Executes one bounded delay query and returns no score on failure."""
        with self.lock:
            if self.active >= self.limit or self.paused:
                return None
            self.active += 1
            self.peak = max(self.peak, self.active)
        try:
            value = controller.delay(node, target)
            return value if type(value) is int and value > 0 else None
        except (OSError, ValueError, KeyError, http.client.HTTPException):
            return None
        finally:
            with self.lock:
                self.active -= 1


def pressure() -> bool:
    """Defers optional work if available memory falls below a recovery reserve."""
    try:
        info = Path("/proc/meminfo").read_text().splitlines()
        memory = next(
            int(x.split()[1]) for x in info if x.startswith("MemAvailable:")
        )
        return memory < 24576
    except (StopIteration, ValueError, OSError, IndexError):
        return True


def enhanced() -> bool:
    """Uses available device class only for bounded work, never to infer ABI."""
    try:
        return int(Path("/proc/meminfo").read_text().split()[1]) >= 384 * 1024
    except (OSError, ValueError, IndexError):
        return False


def compile_state(state: dict) -> dict:
    """Runs a memory/CPU-limited compiler and accepts one complete result."""
    keys = ("sources", "mode", "checks", "override", "manual", "fallback")
    doc = {k: state[k] for k in keys}
    for field in ("resources", "disabledRules", "geo", "ipv6", "profileClass"):
        if field in state:
            doc[field] = state[field]
    doc["profileClass"] = "plus" if enhanced() else "base"
    doc.setdefault("resources", [])
    doc["sources"] = [
        {
            k: value
            for k, value in s.items()
            if k in ("sourceId", "body", "edits", "override", "enabled")
        }
        for s in state["sources"]
    ]
    raw = encode(doc)
    require(len(raw) <= MAX_BODY, "输入过大")
    result = subprocess.run(
        [sys.executable, "-B", "-s", "-m", "modules.policy"],
        check=False,
        cwd=ROOT,
        env={"PATH": "/usr/bin:/bin"},
        timeout=15,
        input=raw,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
    )
    require(result.returncode == 0, "编译超时或超限")
    data = decode(result.stdout)
    if "error" in data:
        raise Rejected(data["error"])
    return data


def operations(action: str, binary: bytes = b"", **params) -> dict:
    """Calls a single fixed operation with typed arguments."""
    return rpc(OPS, {"action": action, **params}, binary)


class Controller:
    """Closed surface over a private controller. No URL forwarding API."""

    def __init__(self, path: str = CONTROL):
        self.path = path
        self.expected_version = release.VERSION

    def _call(
        self,
        resource,
        body=None,
        timeout=3,
        stream=False,
        method=None,
        fields=(),
    ):
        conn = http.client.HTTPConnection("localhost", timeout=timeout)
        conn.sock = socket.socket(socket.AF_UNIX)
        conn.sock.settimeout(timeout)
        try:
            conn.sock.connect(self.path)
            conn.request(
                method or ("PUT" if body else "GET"),
                resource,
                encode(body) if body else None,
                {"Content-Type": "application/json"},
            )
            response = conn.getresponse()
            require(response.status in (200, 204), "内核请求失败")
            if response.status == 204:
                return {}
            if stream:
                import ijson

                reader = ijson.get_backend("yajl2_c")
                result = {"rows": [], "count": 0}
                builder = None
                for prefix, event, value in reader.parse(_Limited(response)):
                    require(prefix.count(".") < 32)
                    if (
                        prefix in ("uploadTotal", "downloadTotal")
                        and event == "number"
                    ):
                        result[prefix] = int(value)
                    if prefix == "connections.item" and event == "start_map":
                        require(result["count"] < 5000, "连接过多，仅显示摘要")
                        builder = ijson.ObjectBuilder()
                    if builder is not None:
                        builder.event(event, value)
                        if prefix == "connections.item" and event == "end_map":
                            result["count"] += 1
                            if len(result["rows"]) < 100:
                                result["rows"].append(
                                    _public_row(builder.value, fields)
                                )
                            builder = None
                require(
                    builder is None
                    and "uploadTotal" in result
                    and "downloadTotal" in result
                )
                return result
            return decode(response.read(2 * MIB + 1), 2 * MIB)
        finally:
            conn.close()

    def disconnect(self, ident: str) -> None:
        """Closes a single verified connection ID or all managed connections."""
        import uuid

        path = "/connections"
        if ident != "all":
            path += "/" + str(uuid.UUID(ident))
        self._call(path, method="DELETE")

    def rules(self) -> list:
        """Reads rule statistics from the bounded private controller."""
        return self._call("/rules")["rules"]

    def groups(self) -> dict:
        """Returns live group membership and actual selections only."""
        proxies = self._call("/proxies")["proxies"]
        return {
            k: {"now": row.get("now"), "members": row["all"]}
            for k, row in proxies.items()
            if "all" in row
        }

    def current(self, group: str) -> str:
        """Reads the current member of one explicitly addressed selector."""
        return self._call("/proxies/" + quote(group, safe=""))["now"]

    def select(self, group: str, member: str) -> None:
        """PUTs and verifies a member. A timeout leaves the result uncertain."""
        self._call("/proxies/" + quote(group, safe=""), {"name": member})
        require(self.current(group) == member, "选择回读不符")

    def delay(self, node: str, dest: str) -> int:
        """Tests only the approved URL and member, returning milliseconds."""
        query = urlencode({"url": dest, "timeout": 5000})
        return self._call(
            "/proxies/" + quote(node, safe="") + "/delay?" + query, timeout=7
        )["delay"]

    def verify(self, config: dict, layout: dict, selections: dict) -> dict:
        """Checks actual mode, groups, requested listeners and TUN state."""
        deadline = time.monotonic() + 8
        while True:
            try:
                require(
                    self.expected_version == self._call("/version")["version"],
                    "内核版本不符",
                )
                live = self._call("/configs")
                require(live["mode"].lower() == config["mode"], "模式不符")
                groups = self.groups()
                for g in config["proxy-groups"]:
                    require(
                        groups[g["name"]]["members"] == g["proxies"],
                        "组成员不一致",
                    )
                for item in layout["listeners"]:
                    host = socket.inet_aton(item["listen"])[::-1].hex().upper()
                    address = f"{host}:{item['port']:04X}"
                    require(
                        any(
                            row.split()[1] == address and row.split()[3] == "0A"
                            for row in Path("/proc/net/tcp")
                            .read_text()
                            .splitlines()[1:]
                        ),
                        "监听地址未就绪",
                    )
                if layout["tun"]:
                    require(Path("/sys/class/net", network.TUN).is_dir())
                    require(live.get("tun", {}).get("enable"))
                break
            except (OSError, KeyError, ValueError, http.client.HTTPException):
                if time.monotonic() >= deadline:
                    raise Rejected("内核、组或监听核验失败") from None
                time.sleep(0.1)
        for name, member in selections.items():
            require(member in groups[name]["members"], "原成员已消失")
            if groups[name]["now"] != member:
                self.select(name, member)
                groups[name]["now"] = member
        return groups

    def connections(self, stream: bool = False, fields: tuple = ()) -> dict:
        """Bounds the connection table and projects only requested fields."""
        try:
            if stream:
                try:
                    import ijson

                    ijson.get_backend("yajl2_c")
                except (ImportError, AttributeError):
                    stream = False
            data = self._call("/connections", stream=stream, fields=fields)
            if stream:
                rows = data["rows"]
            else:
                rows = [
                    _public_row(row, fields)
                    for row in (data["connections"] or [])[:100]
                ]
                data["count"] = len(data["connections"] or [])
            return {
                "count": data.get("count", len(rows)),
                "rows": rows[:100],
                "download": data.get("downloadTotal"),
                "upload": data.get("uploadTotal"),
                "limited": data.get("count", len(rows)) > 100,
            }
        except Exception:  # noqa: BLE001 - keep partial data private
            return {"count": None, "limited": True, "rows": []}


class _Limited:
    def __init__(self, source):
        self.source = source
        self.remaining = 8 * MIB

    def read(self, size=-1):
        data = self.source.read(
            min(self.remaining + 1, size if size >= 0 else 65536)
        )
        self.remaining -= len(data)
        require(self.remaining >= 0)
        return data


DETAIL_FIELDS = (
    "host",
    "sourceIP",
    "destinationIP",
    "sourcePort",
    "destinationPort",
    "rulePayload",
)


def _public_row(row, fields=()):
    proto = row["metadata"]["network"]
    details = {}
    for key in fields:
        if key in DETAIL_FIELDS:
            source = row if key == "rulePayload" else row["metadata"]
            details[key] = str(source.get(key) or "")[:512]
    return {
        **details,
        "network": proto if proto in ("tcp", "udp") else None,
        "id": str(row.get("id", ""))[:36],
        "chains": row.get("chains", [])[:32],
        "start": row.get("start"),
        "inbound": str(row["metadata"].get("type", ""))[:32],
        "rule": str(row["rule"])[:32],
        "upload": row["upload"],
        "download": row["download"],
    }


def export_usage() -> dict:
    """Estimates the OEM export limit without following symbolic links."""
    entries = size = 0
    for path in ROOT.rglob("*"):
        item = path.lstat()
        if stat.S_ISREG(item.st_mode):
            entries += 1
            size += item.st_size
    return {
        "entries": entries,
        "bytes": size,
        "risk": entries > 2048 or size > 64 * MIB,
    }
