"""Compiles source-scoped policies in a short-lived, bounded process."""

import hashlib
import re
import resource
import sys
import urllib.parse

from . import dashboard, geodata, resources
from .codec import (
    MAX_BODY,
    MIB,
    Merge,
    Rejected,
    decode,
    encode,
    mapping,
    require,
    subscription,
)

ACTIONS = {"DIRECT", "REJECT", "REJECT-DROP", "PASS", "COMPATIBLE"}
LISTS = ("proxies", "proxy-groups", "rules")
MANAGED = {
    "mode",
    "port",
    "socks-port",
    "mixed-port",
    "redir-port",
    "tproxy-port",
    "authentication",
    "allow-lan",
    "bind-address",
    "ipv6",
    "external-controller",
    "external-controller-tls",
    "external-controller-unix",
    "external-ui",
    "external-ui-url",
    "secret",
    "profile",
    "tun",
    "listeners",
    "routing-mark",
    "interface-name",
    "log-level",
    "unified-delay",
    "tcp-concurrent",
    "find-process-mode",
    "geodata-mode",
    "geox-url",
    "geo-auto-update",
    "global-client-fingerprint",
    "keep-alive-interval",
}
NODE = {
    "name",
    "type",
    "server",
    "port",
    "udp",
    "username",
    "password",
    "uuid",
    "alterId",
    "cipher",
    "network",
    "tls",
    "servername",
    "sni",
    "alpn",
    "flow",
    "client-fingerprint",
    "fingerprint",
    "ws-opts",
    "grpc-opts",
    "reality-opts",
    "smux",
    "obfs",
    "obfs-password",
    "up",
    "down",
    "dialer-proxy",
    "packet-encoding",
    "packetaddr",
    "skip-cert-verify",
    "tfo",
    "ip-version",
    "udp-over-tcp",
    "xudp",
}
GROUP = {
    "name",
    "type",
    "proxies",
    "url",
    "interval",
    "tolerance",
    "lazy",
    "strategy",
    "hidden",
    "disable-udp",
    "max-failed-times",
    "expected-status",
    "timeout",
}
DNS = {
    "enable",
    "enhanced-mode",
    "default-nameserver",
    "nameserver",
    "proxy-server-nameserver",
    "nameserver-policy",
    "fallback",
    "fallback-filter",
    "fake-ip-filter",
    "fake-ip-range",
    "use-hosts",
    "use-system-hosts",
    "respect-rules",
    "direct-nameserver",
}
RULES = {
    "DOMAIN",
    "DOMAIN-SUFFIX",
    "DOMAIN-KEYWORD",
    "DOMAIN-REGEX",
    "IP-CIDR",
    "IP-CIDR6",
    "IP-SUFFIX",
    "SRC-IP-CIDR",
    "SRC-IP-SUFFIX",
    "SRC-PORT",
    "DST-PORT",
    "NETWORK",
    "PROCESS-NAME",
    "PROCESS-PATH",
    "IN-TYPE",
    "DSCP",
    "AND",
    "OR",
    "NOT",
    "RULE-SET",
    "SUB-RULE",
    "GEOIP",
    "GEOSITE",
    "MATCH",
}


def _name(value):
    require(
        type(value) is str
        and 0 < len(value) <= 160
        and value.isprintable()
        and value.strip() == value
        and not set(",()#").intersection(value),
        "名称无效",
    )
    return value


def _id(source, kind, name):
    return source + "-" + kind + hashlib.sha256(name.encode()).hexdigest()[:16]


def _edits(doc, edits):
    for key, change in edits.items():
        require(key in LISTS and set(change) <= {"prepend", "delete", "append"})
        original = doc.get(key, [])
        delete = set(change.get("delete", []))
        items = [r if key == "rules" else r["name"] for r in original]
        require(delete <= set(items), "编辑目标已消失")
        kept = [r for r, name in zip(original, items) if name not in delete]
        doc[key] = change.get("prepend", []) + kept + change.get("append", [])


def _lookup(names, value):
    require(value in names, "引用缺失或跨来源")
    return names[value]


def _acyclic(edges):
    done = set()

    def visit(item, path):
        require(item not in path and len(path) < 32, "循环引用或依赖过深")
        if item not in done:
            for child in edges.get(item, []):
                visit(child, path | {item})
            done.add(item)

    for item in edges:
        visit(item, set())


def _rule(raw, names, sets, subs, edges, parent, geo):
    require(type(raw) is str and raw.isprintable() and len(raw) < 4096)
    fields = [x.strip() for x in raw.split(",")]
    kind = fields[0]
    require(kind in RULES, "不支持的规则类型")
    end = len(fields)
    while end > 1 and fields[end - 1] in ("no-resolve", "src"):
        end -= 1
    require(end == 2 if kind == "MATCH" else end >= 3, "规则格式错误")
    if kind not in ("AND", "OR", "NOT", "SUB-RULE"):
        require(end == (2 if kind == "MATCH" else 3), "规则参数错误")
    else:
        require(fields[1].startswith("(") and fields[end - 2].endswith(")"))
    target = fields[end - 1]
    if kind == "SUB-RULE":
        fields[end - 1] = _lookup(subs, target)
        edges.setdefault(parent, []).append(fields[end - 1])
    else:
        fields[end - 1] = _lookup(names, target)
    rule = ",".join(fields)
    for geokind in ("GEOIP", "GEOSITE"):
        if re.search(r"(?:^|\()" + geokind + ",", rule):
            require(geokind in geo, "请先导入所需地理库")
    return re.sub(
        r"(^|\()RULE-SET,([^,()]+)(?=[,)])",
        lambda m: m[1] + "RULE-SET," + _lookup(sets, m[2]),
        rule,
    )


def _dns(dns, sets, geo=None):
    require(dns.keys() <= DNS, "未授权 DNS 字段")
    require(dns.get("enhanced-mode", "redir-host") in ("redir-host", "fake-ip"))
    require(
        "fallback-filter" not in dns
        or not (
            set(dns["fallback-filter"])
            - (
                {"ipcidr", "domain"}
                | ({"geoip", "geoip-code"} if geo and "GEOIP" in geo else set())
            )
        ),
        "地理库尚未审查",
    )
    if "nameserver-policy" in dns:
        policies = {}
        for match, dest in dns["nameserver-policy"].items():
            if match.startswith("rule-set:"):
                match = "rule-set:" + ",".join(
                    _lookup(sets, r) for r in match[9:].split(",")
                )
            require(
                not match.lower().startswith("geosite:")
                or geo
                and "GEOSITE" in geo
            )
            policies[match] = dest
        dns["nameserver-policy"] = policies
    for key, values in dns.items():
        if key == "nameserver-policy":
            values = [
                v
                for group in values.values()
                for v in (group if isinstance(group, list) else [group])
            ]
        elif key not in (
            "nameserver",
            "default-nameserver",
            "fallback",
            "proxy-server-nameserver",
            "direct-nameserver",
        ):
            continue
        require(isinstance(values, list))
        for address in values:
            require(
                type(address) is str
                and "#" not in address
                and address.isprintable()
                and not address.startswith(("/", "."))
                and not re.search(
                    r"(?:^|//)(?:localhost|127\.|\[(:){2}1\])",
                    address,
                    re.IGNORECASE,
                ),
                "DNS 回环或出口未经审查",
            )
            if "://" in address:
                require(
                    urllib.parse.urlsplit(address).scheme
                    in ("tcp", "tls", "https", "quic"),
                    "DNS 协议不支持",
                )


def _node(item):
    require(
        item.keys() <= NODE
        and item["type"]
        in (
            "ss",
            "http",
            "socks5",
            "vmess",
            "vless",
            "trojan",
            "hysteria2",
            "tuic",
            "anytls",
        ),
        "节点类型或参数不支持",
    )
    require(type(item["port"]) is int and 1 <= item["port"] <= 65535)
    require(
        type(item["server"]) is str
        and re.fullmatch(r"[\w.:-]{1,253}", item["server"]),
        "节点地址无效",
    )
    for key, value in item.items():
        if key == "alpn":
            require(type(value) is list and all(type(i) is str for i in value))
        elif key in ("ws-opts", "grpc-opts", "reality-opts", "smux"):
            allowed = {
                "ws-opts": {
                    "path",
                    "headers",
                    "max-early-data",
                    "early-data-header-name",
                },
                "grpc-opts": {"grpc-service-name"},
                "reality-opts": {"public-key", "short-id"},
                "smux": {
                    "enabled",
                    "protocol",
                    "max-connections",
                    "min-streams",
                    "max-streams",
                    "padding",
                },
            }
            require(value.keys() <= allowed[key])
            for k, v in value.items():
                if k == "headers":
                    require(set(v) <= {"Host"} and type(v.get("Host")) is str)
                else:
                    require(type(v) in (str, int, bool))
        else:
            require(type(value) in (str, int, bool))


def compile_policy(state: dict) -> dict:
    """Produces managed config, display names, rule order and override origins."""
    fold = Merge()
    config = {
        "proxies": [],
        "proxy-groups": [],
        "rules": [],
        "sub-rules": {},
        "rule-providers": {},
    }
    labels, edges, notes, origins, owners, layers = {}, {}, [], {}, [], []
    default = None
    schedules = {}
    total = 0
    sources = state["sources"]
    ids = [s["sourceId"] for s in sources]
    require(len(ids) == len(set(ids)) <= 16)
    geo = set(state.get("geo", []))
    for source in sources:
        sid = source["sourceId"]
        require(re.fullmatch("[a-f0-9]{12}", sid))
        total += len(source["body"].encode())
        require(
            total <= (8 if state.get("profileClass") == "plus" else 4) * MIB,
            "来源合计过大",
        )
        if not source["enabled"]:
            continue
        doc = subscription(source["body"])
        _edits(doc, source.get("edits", {}))
        sequence = [doc]
        for label, override in (
            ("全局", state.get("override")),
            ("订阅", source.get("override")),
        ):
            if override:
                changes = mapping(override)
                notes.append(
                    sid
                    + " "
                    + label
                    + "覆写 "
                    + " ".join(
                        k for k in changes if k in (*LISTS, "hosts", "dns")
                    )
                )
                sequence.append(changes)
        doc = fold(sequence)
        geodata.bind(doc, state.get("geo", {}))
        resources.localize(doc, state.get("resources", []), notes)
        for key in sorted(MANAGED & doc.keys()):
            notes.append(sid + " 系统接管 " + key)
            del doc[key]
        require(
            doc.keys()
            <= {*LISTS, "dns", "hosts", "rule-providers", "sub-rules"},
            "含未审字段或远程集合",
        )
        nodes, groups = doc.get("proxies", []), doc.get("proxy-groups", [])
        require(nodes or groups, "无节点或策略组")
        if not groups:
            groups = [
                {
                    "name": "手动选择",
                    "type": "select",
                    "proxies": [n["name"] for n in nodes],
                }
            ]
        names = {a: a for a in ACTIONS}
        for group, items in ((False, nodes), (True, groups)):
            for item in items:
                name = _name(item["name"])
                require(
                    name not in names and name != "GLOBAL", "名称重复或保留"
                )
                ident = _id(sid, "g" if group else "n", name)
                names[name] = ident
                labels[ident] = {"name": name, "sourceId": sid}
        for item in nodes:
            _node(item)
            item["name"] = names[item["name"]]
            if "dialer-proxy" in item:
                link = _lookup(names, item["dialer-proxy"])
                item["dialer-proxy"] = link
                edges[item["name"]] = [link]
        for item in groups:
            require(
                item.keys() <= GROUP
                and item["type"]
                in ("select", "url-test", "fallback", "load-balance"),
                "组参数不支持",
            )
            if item["type"] == "select":
                # Even a selector may start implicit health checks at interval > 0.
                if item.pop("interval", None) or item.get("url"):
                    notes.append(sid + " 已禁用手选组的内置检查")
                item.pop("url", None)
            elif item["type"] == "load-balance":
                require(
                    item.get("strategy", "consistent-hashing")
                    in ("consistent-hashing", "round-robin", "sticky-sessions")
                )
                for key in (
                    "url",
                    "interval",
                    "timeout",
                    "lazy",
                    "expected-status",
                ):
                    item.pop(key, None)
                notes.append(sid + " 负载均衡使用本地集合，不附带自动外发")
            else:
                target = item.get("url")
                period = item.get("interval", 300)
                require(
                    target in state.get("checks", [])
                    and type(period) is int
                    and 300 <= period <= 86400,
                    "请先批准组测速目标，间隔至少 300 秒",
                )
                if item["type"] in ("url-test", "fallback"):
                    require(
                        len(item["proxies"]) <= 32
                        and set(item)
                        <= {
                            "name",
                            "type",
                            "proxies",
                            "url",
                            "interval",
                            "tolerance",
                            "lazy",
                            "hidden",
                            "disable-udp",
                        },
                        "组测速限定每轮 32 次，含不支持的探测条件",
                    )
                    tolerance = item.pop("tolerance", 0)
                    require(type(tolerance) is int and 0 <= tolerance <= 60000)
                    schedules[names[item["name"]]] = {
                        "kind": item["type"],
                        "target": target,
                        "interval": period,
                        "tolerance": tolerance,
                        "budget": len(item["proxies"]),
                    }
                    item["type"] = "select"
                    for k in ("url", "interval", "lazy"):
                        item.pop(k, None)
                    notes.append(sid + " 管理服务按批准周期限并发测速并选线")
            item["name"] = names[item["name"]]
            members = [_lookup(names, ref) for ref in item["proxies"]]
            require(members and len(set(members)) == len(members))
            item["proxies"] = edges[item["name"]] = members
            if item["type"] == "load-balance":
                by_key = {node["name"]: node for node in nodes}
                require(
                    set(members) <= by_key.keys(), "负载均衡必须使用直接节点"
                )
                provider = "pool-" + item["name"]
                item["use"] = [provider]
                config.setdefault("proxy-providers", {})[provider] = {
                    "type": "inline",
                    "health-check": {"enable": False},
                    "payload": [by_key[m] for m in members],
                }
        config["proxies"].extend(nodes)
        config["proxy-groups"].extend(groups)
        sets = {}
        for name, provider in doc.get("rule-providers", {}).items():
            key = _id(sid, "r", _name(name))
            sets[name] = key
            if provider.get("format") == "mrs":
                require(
                    provider.get("type") == "file"
                    and re.fullmatch(r"\./[0-9a-f]{64}\.mrs", provider["path"])
                )
                config["rule-providers"][key] = provider
                continue
            require(
                provider.get("type") == "inline"
                and provider.keys() <= {"type", "behavior", "payload"}
                and provider["behavior"] in ("domain", "classical", "ipcidr")
                and provider["payload"]
                and all(
                    type(row) is str
                    and not re.search(
                        "GEOIP|GEOSITE|RULE-SET|SUB-RULE", row, re.IGNORECASE
                    )
                    for row in provider["payload"]
                ),
                "请先审查并导入本地规则集",
            )
            config["rule-providers"][key] = provider
        subs = {k: _id(sid, "s", _name(k)) for k in doc.get("sub-rules", {})}
        match = None
        for key, rows in [
            (None, doc.get("rules", [])),
            *doc.get("sub-rules", {}).items(),
        ]:
            parent = subs.get(key, "root")
            for row in rows:
                rule = _rule(row, names, sets, subs, edges, parent, geo)
                if key is not None:
                    config["sub-rules"].setdefault(parent, []).append(rule)
                elif rule.startswith("MATCH,"):
                    require(match is None, "同一来源有多个兜底")
                    match = rule
                else:
                    if match:
                        notes.append(sid + " 兜底后的规则将可达")
                    config["rules"].append(rule)
                    owners.append(sid)
        if match and not default:
            default = (match, sid)
        system = {k: doc[k] for k in ("dns", "hosts") if k in doc}
        _dns(system.get("dns", {}), sets, geo)
        layers.insert(0, (sid, system))
    _acyclic(edges)
    require(
        sum(r["budget"] for r in schedules.values()) <= 64,
        "自动探测总量超过 64",
    )
    for key in schedules:
        require(
            all(
                member in labels and member not in edges
                for member in edges[key]
            ),
            "自动探测仅支持直接节点成员",
        )
    if state.get("manual"):
        manual = mapping(state["manual"])
        require(manual.keys() <= {"dns", "hosts"})
        geodata.bind(manual, state.get("geo", {}))
        _dns(manual.get("dns", {}), {}, geo)
        layers.append(("手动", manual))
    for sid, system in layers:
        for key in system.get("dns", {}):
            origins["dns." + key] = sid
        if "hosts" in system:
            origins["hosts"] = sid
    config.update(fold([{}, *(v for _, v in layers)]))
    if not default and config["proxy-groups"]:
        fallback = state.get("fallback")
        if fallback in {g["name"] for g in config["proxy-groups"]}:
            default = ("MATCH," + fallback, labels[fallback]["sourceId"])
        else:
            notes.append("需要确认兜底策略组")
    if default:
        config["rules"].append(default[0])
        owners.append(default[1])
    require(len(labels) <= 4096 and len(owners) <= 20000, "策略规模过大")
    all_rules = list(config["rules"])
    keys = [dashboard.rule_key(o, r) for o, r in zip(owners, all_rules)]
    disabled = set(state.get("disabledRules", []))
    require(disabled <= set(keys), "停用规则已变化，请重新核对")
    config["rules"] = [r for k, r in zip(keys, all_rules) if k not in disabled]
    config.update(
        {
            "mode": state.get("mode", "rule"),
            "ipv6": bool(state.get("ipv6")),
            "profile": {"store-selected": False, "store-fake-ip": False},
            "geo-auto-update": False,
            "geodata-mode": state.get("geo", {}).get("GEOIP", {}).get("format")
            != "mmdb",
            "geodata-loader": "memconservative",
            "log-level": "silent",
        }
    )
    require(config["mode"] in ("rule", "global", "direct"))
    return {
        "config": config,
        "labels": labels,
        "origins": origins,
        "schedules": schedules,
        "owners": owners,
        "allRules": all_rules,
        "ruleKeys": keys,
        "notes": sorted(set(notes)),
        "needsFallback": bool(labels and not default),
    }


def _worker():
    resource.setrlimit(resource.RLIMIT_AS, (128 * MIB, 128 * MIB))
    resource.setrlimit(resource.RLIMIT_CPU, (10, 10))

    def audit(event, args):
        require(not event.startswith("socket."))
        if event == "subprocess.Popen":
            require(args[0] == "/usr/bin/jq")

    sys.addaudithook(audit)
    try:
        result = compile_policy(decode(sys.stdin.buffer.read(MAX_BODY + 1)))
        raw = encode(result)
        require(len(raw) <= MAX_BODY, "输出过大")
    except Rejected as exc:
        raw = encode({"error": str(exc)})
    except Exception:  # noqa: BLE001 - sanitize compiler failures
        raw = encode({"error": "编译失败，请检查订阅字段和依赖"})
    sys.stdout.buffer.write(raw)


if __name__ == "__main__":
    _worker()
