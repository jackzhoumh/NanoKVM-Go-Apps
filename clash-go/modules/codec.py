"""Bounded policy input, strict JSON and deterministic jq layers."""

import base64
import json
import math
import socket
import subprocess
import urllib.parse
from typing import Any

MIB = 1 << 20
MAX_BODY = 12 * MIB
LOCAL = "/run/clash-go/control.sock"


class Rejected(ValueError):
    """An error safe for display. Never include raw input in the message."""


def require(condition: object, message: str = "输入无效") -> None:
    """Raises Rejected with a fixed message if a check failed."""
    if not condition:
        raise Rejected(message)


def encode(value: Any) -> bytes:
    """Encodes JSON for storage or IPC, rejecting non-finite numbers."""
    return json.dumps(
        value,
        ensure_ascii=False,
        allow_nan=False,
        separators=(",", ":"),
        sort_keys=True,
    ).encode()


def _unique(entries):
    result = {}
    for key, value in entries:
        require(type(key) is str and key not in result, "键重复或类型错误")
        result[key] = value
    return result


def _check(obj, depth=0):
    require(depth < 32, "层数超限")
    if type(obj) is dict:
        for key, value in obj.items():
            require(type(key) is str and len(key) < 1024)
            _check(value, depth + 1)
    elif type(obj) is list:
        for value in obj:
            _check(value, depth + 1)
    elif type(obj) in (int, float):
        require(math.isfinite(obj) and abs(obj) < 2**53, "数值超限")
    elif type(obj) is str:
        require("\0" not in obj)
        obj.encode()
    else:
        require(obj is None or type(obj) is bool, "类型不受支持")


def decode(raw: bytes, limit: int = MAX_BODY) -> Any:
    """Returns strict UTF-8 JSON or raises Rejected on ambiguous values."""
    require(len(raw) <= limit, "输入过大")
    try:
        result = json.loads(raw.decode(), object_pairs_hook=_unique)
        _check(result)
        return result
    except (ValueError, OverflowError, RecursionError):
        raise Rejected("JSON 不合法或超限") from None


def mapping(raw: str, loader: type | None = None) -> dict:
    """Parses one YAML mapping. Rejects tags, cycles, unbounded alias expansion and duplicate keys."""
    import yaml

    base = loader or getattr(yaml, "CSafeLoader", yaml.SafeLoader)

    class Strict(base):
        def construct_mapping(self, node, deep=False):
            require(isinstance(node, yaml.MappingNode))
            return _unique(self.construct_pairs(node, deep=True))

    require(len(raw.encode()) <= 2 * MIB, "输入过大")
    # Charge aliases for the fully expanded size, before constructing nodes.
    stack = []
    closed = {}
    seen = set()
    aliases = total = volume = 0
    try:
        for count, event in enumerate(yaml.parse(raw, Loader=base)):
            require(
                count < 120000 and not getattr(event, "tag", None),
                "禁用标签或超限",
            )
            anchor = getattr(event, "anchor", None)
            total += 1
            if isinstance(event, yaml.events.AliasEvent):
                aliases += 1
                require(
                    anchor in closed and aliases <= 256,
                    "别名递归、前向引用或超限",
                )
                nodes, cost = closed[anchor]
                total += nodes
                volume += cost
            else:
                if anchor:
                    require(
                        anchor not in seen and len(seen) < 256, "锚点重复或超限"
                    )
                    seen.add(anchor)
                if isinstance(event, yaml.events.CollectionStartEvent):
                    stack.append((anchor, total - 1, volume))
                    require(len(stack) < 32, "层数超限")
                elif isinstance(event, yaml.events.CollectionEndEvent):
                    anchor, previous, size = stack.pop()
                    if anchor:
                        closed[anchor] = (total - previous, volume - size)
                elif isinstance(event, yaml.events.ScalarEvent):
                    require(len(event.value) <= 65536, "标量过长")
                    size = len(event.value.encode())
                    volume += size
                    if anchor:
                        closed[anchor] = (1, size)
            require(total <= 120000 and volume <= 4 * MIB, "别名展开超限")
        result = yaml.load(raw, Loader=Strict)
        require(type(result) is dict, "需要单个配置对象")
        _check(result)
        return decode(encode(result)) if aliases else result
    except (yaml.YAMLError, OverflowError, RecursionError, ValueError) as exc:
        if isinstance(exc, Rejected):
            raise
        raise Rejected("YAML 无效或有歧义") from None


_FOLD = """
as $layer ({};
  . as $prev
  | (. * ($layer | del(.dns, .hosts)))
  | if ($layer | has("dns"))
    then .dns = (($prev.dns // {}) + $layer.dns) else . end
  | if ($layer | has("hosts"))
    then .hosts = $layer.hosts else . end
)
"""


class Merge:
    """One tested jq backend per compilation, without data-dependent retries."""

    def __init__(self, command: bool = False):
        self.binding = None
        if not command:
            try:
                import jq

                self.binding = jq.compile("reduce .[] " + _FOLD)
                require(self([{"x": [1]}, {"x": []}]) == {"x": []})
            except (ImportError, AttributeError, RuntimeError, ValueError):
                self.binding = None

    def __call__(self, layers: list[dict], *, paced: bool = False) -> dict:
        """Merges ordered layers or rejects malformed jq output."""
        require(layers and all(type(item) is dict for item in layers))
        for item in layers:
            _check(item)
            require(
                all(type(item.get(k, {})) is dict for k in ("dns", "hosts"))
            )
        raw = encode(layers)
        require(len(raw) <= MAX_BODY, "合并输入过大")
        if self.binding:
            (out,) = self.binding.input_value(layers).all()
            require(len(encode(out)) <= MAX_BODY)
            _check(out)
        else:
            result = subprocess.run(
                ["/usr/bin/jq", "-nce", "reduce inputs " + _FOLD],
                input=b"\n".join(map(encode, layers)),
                timeout=None if paced else 8,
                cwd="/",
                env={"HOME": "/nonexistent"},
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
                check=True,
            )
            out = decode(result.stdout)
        require(
            type(out) is dict and out.keys() == set().union(*layers),
            "合并结果不完整",
        )
        return out


def _unpack(text):
    compact = "".join(text.split())
    return base64.b64decode(
        compact + "=" * (-len(compact) % 4), altchars=b"-_", validate=True
    ).decode()


def _link(line, index):
    uri = urllib.parse.urlsplit(line)
    kind = uri.scheme
    if kind == "vmess":
        data = decode(_unpack(line.split("://", 1)[1]).encode(), 65536)
        require(
            set(data)
            <= {
                "v",
                "ps",
                "add",
                "port",
                "id",
                "aid",
                "scy",
                "net",
                "type",
                "host",
                "path",
                "tls",
                "sni",
                "alpn",
                "fp",
            }
        )
        mode = data.get("net", "tcp")
        require(
            mode in ("tcp", "ws", "grpc")
            and data.get("type", "none") in ("none", "")
        )
        node = {
            "name": data.get("ps") or f"节点 {index}",
            "type": kind,
            "server": data["add"],
            "port": int(data["port"]),
            "uuid": data["id"],
            "alterId": int(data.get("aid") or 0),
            "cipher": data.get("scy") or "auto",
            "network": mode,
            "tls": data.get("tls") == "tls",
        }
        if data.get("sni"):
            node["servername"] = data["sni"]
        if mode == "ws":
            node["ws-opts"] = {
                "path": data.get("path", "/"),
                "headers": {"Host": data.get("host") or data["add"]},
            }
        if mode == "grpc":
            node["grpc-opts"] = {"grpc-service-name": data.get("path", "")}
        return node
    if kind == "ss" and not uri.hostname is None and "@" not in uri.netloc:
        target = _unpack(line.split("://", 1)[1].split("#")[0])
        require("@" in target)
        return _link("ss://" + target + "#" + uri.fragment, index)
    require(
        kind in ("ss", "trojan", "vless", "hysteria2", "socks5", "http"),
        "链接协议不支持",
    )
    query = urllib.parse.parse_qs(
        uri.query, strict_parsing=True, max_num_fields=16
    )
    require(
        uri.path in ("", "/")
        and set(query)
        <= {"security", "sni", "type", "encryption", "flow", "fp"}
    )
    require(all(len(v) == 1 for v in query.values()))
    options = {k: v[0] for k, v in query.items()}
    require(
        options.get("type", "tcp") == "tcp"
        and options.get("encryption", "none") == "none"
        and options.get("security", "tls") in ("tls", "none")
    )
    require(uri.hostname and uri.port and uri.username)
    name = urllib.parse.unquote(uri.fragment) or f"节点 {index}"
    node = {
        "name": name,
        "type": kind,
        "server": uri.hostname,
        "port": uri.port,
    }
    auth = urllib.parse.unquote(uri.username)
    if kind in ("http", "socks5"):
        require(not query and uri.password)
        node["username"] = auth
        node["password"] = urllib.parse.unquote(uri.password)
        return node
    if kind == "ss":
        require(not query)
        if uri.password is None:
            cipher, auth = _unpack(auth).split(":", 1)
        else:
            cipher, auth = auth, urllib.parse.unquote(uri.password)
        node["cipher"] = cipher
    else:
        require(uri.password is None)
        if kind == "vless":
            node["tls"] = options.get("security") == "tls"
        for k, v in (
            ("sni", "servername" if kind == "vless" else "sni"),
            ("fp", "client-fingerprint"),
            ("flow", "flow"),
        ):
            if k in options:
                node[v] = options[k]
    node["uuid" if kind == "vless" else "password"] = auth
    return node


def subscription(raw: str) -> dict:
    """Accepts YAML, Base64 or a fully supported list of node URLs."""
    raw = raw.strip()
    require(raw and len(raw.encode()) <= 2 * MIB, "订阅为空或过大")
    if ":" not in raw:
        raw = _unpack(raw).strip()
    if (
        "://" in raw.splitlines()[0]
        and raw.split(":", 1)[0].isalnum()
        and (raw.split(":", 1)[1].startswith("//"))
    ):
        return {
            "proxies": [
                _link(line.strip(), n)
                for n, line in enumerate(raw.splitlines(), 1)
                if line.strip()
            ]
        }
    return mapping(raw)


def rpc(
    path: str, message: dict, binary: bytes = b"", timeout: int = 85
) -> dict:
    """Sends one framed request to a fixed, protected Unix socket."""
    with socket.socket(socket.AF_UNIX) as peer:
        peer.settimeout(timeout)
        peer.connect(path)
        peer.sendall(encode(message) + b"\n")
        if binary:
            peer.sendall(binary)
        peer.shutdown(socket.SHUT_WR)
        with peer.makefile("rb") as stream:
            result = decode(stream.readline(MAX_BODY + 1))
        if "error" in result:
            raise Rejected(result["error"])
        return result
