"""Device network discipline. No changes on import, discovery or planning."""

import copy
import hashlib
import ipaddress
import json
import re
import shlex
import socket
import subprocess
from collections.abc import Callable
from pathlib import Path

from shared import webport

IP = "/usr/sbin/ip"
FILTER = "/usr/sbin/iptables"
V6 = "/usr/sbin/ip6tables"
LOCAL = socket.inet_ntoa(socket.INADDR_LOOPBACK.to_bytes(4, "big"))
SIDES = ("local", "usb", "lan")
TUN = "nkg-tun"
PORTS = {"mixed": 7890, "http": 7891, "socks": 7892}


def _need(ok, message="网络参数不受支持"):
    if not ok:
        raise ValueError(message)


def _run(*args):
    return subprocess.check_output(
        args, timeout=6, stderr=subprocess.DEVNULL, env={"LC_ALL": "C"}
    ).decode()


def _ip(*args):
    return json.loads(_run(IP, "-j", *args))


def interfaces() -> list[dict]:
    """Lists actual, usable interface/address pairs, never wildcard addresses."""
    items = []
    routes = _ip("-4", "route", "show", "default")
    try:
        networks6 = {
            row["ifname"]: [
                str(
                    ipaddress.ip_interface(
                        a["local"] + "/" + str(a["prefixlen"])
                    ).network
                )
                for a in row.get("addr_info", [])
                if a["scope"] == "global"
            ]
            for row in _ip("-6", "addr", "show")
        }
    except subprocess.SubprocessError:
        networks6 = {}
    for row in _ip("-4", "addr", "show"):
        name = row["ifname"]
        if (
            "UP" not in row["flags"]
            or "LOOPBACK" in row["flags"]
            or not re.fullmatch("[a-zA-Z0-9][a-zA-Z0-9_.-]{0,14}", name)
        ):
            continue
        for a in row.get("addr_info", []):
            if a["scope"] != "global":
                continue
            addr = ipaddress.IPv4Interface(f"{a['local']}/{a['prefixlen']}")
            if (
                addr.ip.is_unspecified
                or addr.ip.is_multicast
                or addr.ip.is_loopback
            ):
                continue
            items.append(
                {
                    "device": name,
                    "index": row["ifindex"],
                    "address": str(addr.ip),
                    "network": str(addr.network),
                    "networks6": networks6.get(name, []),
                    "nextHop": next(
                        (
                            r.get("gateway")
                            for r in routes
                            if r.get("dev") == name
                        ),
                        None,
                    ),
                    "usb": bool(re.fullmatch(r"(usb|rndis|ncm)\d+", name)),
                }
            )
    return items


def _clients(values, link):
    result = []
    _need(type(values) is list and len(values) <= 8)
    for value in values:
        subnet = ipaddress.IPv4Network(value, strict=True)
        _need(
            subnet.subnet_of(ipaddress.IPv4Network(link["network"]))
            and subnet.prefixlen >= 16,
            "名单超出接口范围",
        )
        result.append(str(subnet))
    return result


def build(
    scopes: dict, links: list[dict], protected: set[int] | None = None
) -> dict:
    """Checks side identities, privileges, clients and listener collisions."""
    _need(scopes.keys() <= set(SIDES))
    listeners, sockets, sides = [], set(), {}
    for side, entry in sorted(scopes.items()):
        _need(
            set(entry)
            <= {
                "path",
                "ports",
                "address",
                "device",
                "index",
                "allow",
                "deny",
                "loginName",
                "passphrase",
                "uplink",
                "uid",
                "gatewayAllow",
                "gatewayDeny",
                "gatewayAllow6",
                "singleArm",
                "network",
                "networks6",
                "nextHop",
                "masquerade",
                "ipv6",
                "udp",
                "dnsPort",
            }
        )
        path, ports = entry.get("path", "off"), entry.get("ports", {})
        _need(path in ("off", "direct", "tun") and ports.keys() <= PORTS.keys())
        _need("mixed" not in ports or len(ports) == 1)
        _need(
            all(
                type(entry.get(k, False)) is bool
                for k in ("udp", "singleArm", "ipv6", "masquerade")
            )
        )
        _need(not entry.get("udp") or set(ports) & {"mixed", "socks"})
        _need(
            not entry.get("dnsPort")
            or (
                side != "local"
                and type(entry["dnsPort"]) is int
                and 1024 <= entry["dnsPort"] <= 65535
                and entry["dnsPort"]
                not in (protected or {webport.ROUTES["clash-go"][1]})
                and entry["dnsPort"] not in ports.values()
            )
        )
        if path == "off" and not ports and not entry.get("dnsPort"):
            continue
        if side == "local":
            _need(path != "direct" and not entry.get("singleArm"))
            address = LOCAL
            if path == "tun":
                _need(
                    type(entry.get("uid")) is int
                    and 1000 <= entry["uid"] < 60000,
                    "本机接管需指定普通应用身份",
                )
        else:
            matches = [
                i
                for i in links
                if all(
                    i[k] == entry.get(k) for k in ("address", "device", "index")
                )
            ]
            _need(len(matches) == 1, "网卡身份或地址已变化")
            link = matches[0]
            _need((side == "usb") == link["usb"])
            address = link["address"]
            if entry.get("dnsPort"):
                _need(_clients(entry.get("allow"), link))
                _clients(entry.get("deny", []), link)
                _need(
                    (address, entry["dnsPort"]) not in sockets, "DNS 端口冲突"
                )
                sockets.add((address, entry["dnsPort"]))
            if ports:
                _need(_clients(entry.get("allow"), link), "缺少端口名单")
                _clients(entry.get("deny", []), link)
                _need(
                    re.fullmatch(r"[A-Za-z0-9_-]{1,32}", entry["loginName"])
                    and 12 <= len(entry["passphrase"]) <= 128
                    and entry["passphrase"].isprintable(),
                    "外部代理需要独立认证",
                )
            if path != "off":
                _need(_clients(entry.get("gatewayAllow"), link), "缺少网关名单")
                _clients(entry.get("gatewayDeny", []), link)
                _need(entry.get("uplink") in {i["device"] for i in links})
                if entry["uplink"] == link["device"]:
                    _need(
                        side == "lan"
                        and entry.get("singleArm") is True
                        and link.get("nextHop")
                        and entry.get("nextHop") == link["nextHop"]
                        and entry.get("network") == link["network"],
                        "同口接入需复核上游网关",
                    )
                else:
                    _need(not entry.get("singleArm"))
                if entry.get("ipv6"):
                    _need(not entry.get("singleArm"), "同口 IPv6 需独立回程")
                    _need(
                        entry.get("networks6") == link.get("networks6")
                        and _v6_clients(entry)
                    )
        sides[side] = entry
        for kind, port in ports.items():
            _need(
                type(port) is int
                and 1024 <= port <= 65535
                and port not in (protected or {webport.ROUTES["clash-go"][1]})
                and (address, port) not in sockets,
                "端口冲突",
            )
            sockets.add((address, port))
            listener = {
                "name": f"{side}-{kind}",
                "listen": address,
                "type": kind,
                "port": port,
                "udp": bool(entry.get("udp") and kind != "http"),
            }
            if side != "local":
                listener["users"] = [
                    {
                        "username": entry["loginName"],
                        "password": entry["passphrase"],
                    }
                ]
            listeners.append(listener)
    tun = any(s.get("path") == "tun" for s in sides.values())
    dns = [s for s in sides.values() if s.get("dnsPort")]
    _need(len(dns) <= 1, "只允许一个独立 DNS 监听")
    return {
        "dns": dns[0] if dns else None,
        "ipv6": any(s.get("ipv6") for s in sides.values()),
        "listeners": listeners,
        "sides": sides,
        "tun": tun,
        "needsCore": bool(listeners or tun or dns),
    }


def configure(
    policy: dict,
    layout: dict,
    controller: str,
    channel: dict | None = None,
    protected: set[int] | None = None,
) -> dict:
    """Finalizes system-only Mihomo keys after all policy layers."""
    cfg = {
        **policy,
        "listeners": layout["listeners"],
        "external-controller-unix": controller,
        "allow-lan": False,
    }
    if channel:
        port = channel["port"]
        _need(
            type(port) is int
            and 1024 <= port <= 65535
            and port not in (protected or {webport.ROUTES["clash-go"][1]})
            and channel["group"] == "CLASH-PROBE"
            and re.fullmatch("[a-zA-Z0-9_-]{32}", channel["credential"])
            and not any(
                row["listen"] == LOCAL and row["port"] == port
                for row in layout["listeners"]
            )
        )
        access = {}
        access["username"] = "probe"
        access["password"] = channel["credential"]
        cfg["listeners"] = [
            *layout["listeners"],
            {
                "name": "probe-in",
                "type": "socks",
                "listen": LOCAL,
                "port": port,
                "udp": False,
                "users": [access],
                "proxy": channel["group"],
            },
        ]
    if cfg.get("proxy-providers"):
        cfg["proxy-groups"] = copy.deepcopy(cfg["proxy-groups"])
        for group in cfg["proxy-groups"]:
            if group["type"] == "load-balance":
                group.pop("proxies", None)
    cfg["ipv6"] = layout.get("ipv6", False)
    if layout.get("dns"):
        item = layout["dns"]
        dns = cfg.get("dns", {})
        _need(
            dns.get("nameserver") and item["address"] not in json.dumps(dns),
            "缺少 DNS 上游或指回本机",
        )
        cfg["dns"] = {
            **dns,
            "enable": True,
            "listen": f"{item['address']}:{item['dnsPort']}",
        }
    if layout["tun"]:
        cfg["tun"] = {
            "enable": True,
            "device": TUN,
            "stack": "system",
            "auto-route": False,
            "auto-redirect": False,
            "auto-detect-interface": False,
            "dns-mode": "disabled",
            "dns-hijack": ["any:53", "tcp://any:53"],
        }
        cfg["dns"] = {**cfg.get("dns", {}), "enable": True, "ipv6": cfg["ipv6"]}
        if cfg["ipv6"]:
            network_id = hashlib.sha256(controller.encode()).digest()[:5]
            prefix = (0xFD << 120) | (int.from_bytes(network_id, "big") << 80)
            cfg["tun"]["inet6-address"] = [
                str(ipaddress.IPv6Interface((prefix + 1, 126)))
            ]
        if cfg["dns"].get("enhanced-mode") == "fake-ip":
            fake = ipaddress.IPv4Network(
                cfg["dns"].get(
                    "fake-ip-range",
                    str(ipaddress.IPv4Network((0xC6120000, 16))),
                ),
                strict=False,
            )
            _need(
                not any(
                    fake.overlaps(ipaddress.ip_network(v["network"]))
                    for v in interfaces()
                ),
                "假地址池和接口网段重叠",
            )
            names = cfg["dns"].setdefault("fake-ip-filter", [])
            for host in ("localhost", "+.local"):
                if host not in names:
                    names.append(host)
        _need(cfg["dns"].get("nameserver"), "TUN 需要显式 DNS 上游")
    return cfg


def _forward(device):
    path = Path("/proc/sys/net/ipv4/conf") / device / "forwarding"
    _need(path.read_text().strip() == "1", "接口转发未开启，保留原厂设置")


def check_ports(layout: dict, previous: dict | None = None) -> None:
    """Checks each new TCP/UDP listener and protects existing DNS service."""

    def addresses(info):
        result = set()
        for entry in info.get("listeners", []):
            result.add((entry["listen"], entry["port"], socket.SOCK_STREAM))
            if entry.get("udp"):
                result.add((entry["listen"], entry["port"], socket.SOCK_DGRAM))
        if info.get("dns"):
            for kind in (socket.SOCK_STREAM, socket.SOCK_DGRAM):
                result.add(
                    (info["dns"]["address"], info["dns"]["dnsPort"], kind)
                )
        return result

    pending = addresses(layout) - addresses(previous or {})
    if layout.get("dns"):
        for kind in (socket.SOCK_STREAM, socket.SOCK_DGRAM):
            pending.add((layout["dns"]["address"], 53, kind))
    for address, port, kind in pending:
        with socket.socket(socket.AF_INET, kind) as test:
            test.bind((address, port))


def _route(kind, side, family):
    return [kind] if side == "local" and family == 4 else [kind, side, family]


def _identity(side):
    slot = SIDES.index(side)
    mark = 1 << (26 + slot)
    return str(17273 + slot), mark, f"{hex(mark)}/{hex(mark)}"


def _parameters(op):
    side, family = op[1:] if len(op) > 1 else ("local", 4)
    table, _, mask = _identity(side)
    _need(family in (4, 6))
    options = {
        "policy": ["rule", "priority", table, "fwmark", mask, "table", table],
        "route": [
            "route",
            "default",
            "dev",
            TUN,
            "metric",
            "1",
            "table",
            table,
        ],
        "fallback": [
            "route",
            "unreachable",
            "default",
            "metric",
            "42760",
            "table",
            table,
        ],
    }
    return "-" + str(family), options[op[0]]


def grant(scope: dict) -> str:
    """Hashes the exact reviewed same-interface grant, excluding secret material."""
    public = {k: v for k, v in scope.items() if k != "passphrase"}
    _need(public.get("singleArm") is True)
    return hashlib.sha256(
        json.dumps(public, sort_keys=True).encode()
    ).hexdigest()


def bypass(entry: dict, route: dict, settings: dict) -> dict:
    """Proves a single-interface route does not recurse through its own clients."""
    address = ipaddress.IPv4Address(entry["address"])
    gw = ipaddress.IPv4Address(route["gateway"])
    subnet = ipaddress.IPv4Network(entry["network"])
    _need(
        entry.get("singleArm") is True
        and entry["device"] == entry["uplink"]
        and route["dev"] == entry["device"]
        and str(gw) == entry["nextHop"]
        and gw in subnet.hosts()
        and gw != address,
        "上行下一跳无效",
    )
    _need(
        not any(
            gw in ipaddress.ip_network(x) or address in ipaddress.ip_network(x)
            for x in _granted(entry)
        ),
        "名单包含本机或原网关",
    )
    _need(max(settings["redirects"]) == 0, "存在 ICMP 重定向，无法局部隔离")
    _need(max(settings["reverse"]) in (1, 2), "缺少有效源校验")
    return {
        "gateway": str(gw),
        "ingress": entry["device"],
        "settings": settings,
    }


def _v6_clients(item):
    rows = item.get("gatewayAllow6", [])
    _need(type(rows) is list and len(rows) <= 8)
    result = []
    for value in rows:
        addr = ipaddress.IPv6Network(value)
        _need(
            not addr.is_link_local
            and not addr.is_multicast
            and not addr.is_unspecified
            and addr.prefixlen >= 64
            and any(
                addr.subnet_of(ipaddress.IPv6Network(n))
                for n in item["networks6"]
            ),
            "IPv6 名单不属于所选接口",
        )
        result.append(str(addr))
    return result


def preflight(layout: dict, owned: dict | None = None) -> str:
    """Snapshots links, policy routing, selected paths and effective controls."""
    snapshot = []
    operations(layout, "review")
    for side, item in layout["sides"].items():
        if side != "local":
            _run(FILTER, "-w", "3", "-t", "filter", "-S", "INPUT")
        if item.get("path", "off") == "off" or side == "local":
            continue
        down, up = item["device"], item["uplink"]
        for dev in {down, up}:
            _forward(dev)
        routes = _ip("-4", "route", "show", "default")
        _need(len(routes) == 1 and routes[0]["dev"] == up, "出口或回程不唯一")
        snapshot.append(routes)
        for network in _granted(item):
            addr = ipaddress.ip_network(network).network_address
            _need(
                _ip("-4", "route", "get", str(addr))[0].get("dev") == down,
                "客户端回程未核实",
            )
        if up == down:

            def values(key, device=down):
                return [
                    int(Path("/proc/sys/net/ipv4/conf", name, key).read_text())
                    for name in ("all", device)
                ]

            snapshot.append(
                bypass(
                    item,
                    routes[0],
                    {
                        "reverse": values("rp_filter"),
                        "redirects": values("send_redirects"),
                    },
                )
            )
        if item.get("ipv6"):
            for dev in {down, up}:
                _need(
                    Path("/proc/sys/net/ipv6/conf", dev, "forwarding")
                    .read_text()
                    .strip()
                    == "1",
                    "IPv6 转发未开启",
                )
            _need(not item.get("singleArm"), "同口 IPv6 需独立回程")
            _need(_v6_clients(item))
            _need(
                any(
                    r.get("dev") == up
                    for r in _ip("-6", "route", "show", "default")
                )
            )
            for allowed in _v6_clients(item):
                _need(
                    _ip(
                        "-6",
                        "route",
                        "get",
                        str(ipaddress.ip_network(allowed).network_address),
                    )[0].get("dev")
                    == down
                )
        elif item["path"] == "tun":
            _need(
                Path("/proc/sys/net/ipv6/conf", down, "disable_ipv6")
                .read_text()
                .strip()
                == "1",
                "下游 IPv6 未限定，拒绝接管",
            )
    if layout["tun"]:
        old_tun = bool(owned and owned["layout"].get("tun"))
        _need(
            Path("/dev/net/tun").exists()
            and (old_tun or not Path("/sys/class/net", TUN).exists()),
            "缺少 TUN 或接口被占用",
        )
        entries = [r["op"] for r in (owned or {}).get("entries", [])]
        for family in ("-4", "-6") if layout.get("ipv6") else ("-4",):
            tables = {
                _identity(op[1] if len(op) > 1 else "local")[0]
                for op in entries
                if op[0] == "policy"
                and _parameters(op)[0] == family
                and present(op)
            }
            rules = [
                r
                for r in _ip(family, "rule", "show")
                if not (
                    str(r["priority"]) in tables and str(r["table"]) in tables
                )
            ]
            _need(
                all(r["priority"] in (0, 32766, 32767) for r in rules),
                "已有策略路由",
            )
            for route in _ip(family, "route", "show", "table", "all"):
                table = str(route.get("table"))
                if table in {_identity(side)[0] for side in SIDES}:
                    _need(
                        table in tables
                        and route["dst"] == "default"
                        and (
                            (
                                route.get("dev") == TUN
                                and route.get("metric") == 1
                            )
                            or (
                                route.get("type") == "unreachable"
                                and route.get("metric") == 42760
                            )
                        )
                    )
            for chain in ("OUTPUT", "PREROUTING"):
                rows = _run(
                    FILTER if family == "-4" else V6,
                    "-t",
                    "mangle",
                    "-S",
                    chain,
                ).splitlines()
                for line in rows:
                    if line.startswith("-A "):
                        _need(
                            old_tun
                            and owned.get("tag")
                            and owned["tag"] in line,
                            "已有分类规则",
                        )
            snapshot.append(rules)
    return hashlib.sha256(
        json.dumps(snapshot, sort_keys=True).encode()
    ).hexdigest()


def _granted(item):
    # Subtract denies before *any* classification, forwarding or source NAT.
    allowed = list(
        ipaddress.collapse_addresses(
            ipaddress.IPv4Network(x) for x in item["gatewayAllow"]
        )
    )
    for denied in map(ipaddress.IPv4Network, item.get("gatewayDeny", [])):
        left = []
        for subnet in allowed:
            if not subnet.overlaps(denied):
                left.append(subnet)
            elif denied.subnet_of(subnet):
                left.extend(subnet.address_exclude(denied))
        allowed = left
    _need(0 < len(allowed) <= 16, "名单为空或分片过多")
    return list(map(str, allowed))


def operations(layout: dict, tag: str) -> tuple[list, list]:
    """Orders reversible guards before forwarding. Returns pre/post-core phases."""
    before, after = [], []

    def rule(chain, match, target, table="filter", phase=None, family=FILTER):
        spec = [*match, "-m", "comment", "--comment", tag, "-j", *target]
        (before if phase is None else phase).append(
            [family, table, chain, *spec]
        )

    for side, item in layout["sides"].items():
        path = item.get("path", "off")
        dev = item.get("device")
        if side != "local":
            endpoints = [
                (port, "tcp") for port in item.get("ports", {}).values()
            ]
            if item.get("udp"):
                endpoints.extend(
                    (port, "udp")
                    for kind, port in item["ports"].items()
                    if kind != "http"
                )
            if item.get("dnsPort"):
                endpoints.extend((item["dnsPort"], p) for p in ("udp", "tcp"))
            for port, proto in endpoints:
                match = [
                    "-p",
                    proto,
                    "-d",
                    item["address"],
                    "--dport",
                    str(port),
                ]
                rule("INPUT", match, ["DROP"])
                sources = _granted(
                    {
                        "gatewayAllow": item["allow"],
                        "gatewayDeny": item.get("deny", []),
                    }
                )
                for client in sources:
                    rule("INPUT", ["-i", dev, "-s", client, *match], ["ACCEPT"])
                    if port == item.get("dnsPort"):
                        redirect = [
                            "-i",
                            dev,
                            "-s",
                            client,
                            "-p",
                            proto,
                            "-d",
                            item["address"],
                            "--dport",
                            "53",
                        ]
                        rule(
                            "PREROUTING",
                            redirect,
                            ["REDIRECT", "--to-ports", str(port)],
                            "nat",
                            after,
                        )
        if path == "off":
            continue
        for family, program in ((4, FILTER), (6, V6)):
            if family == 6 and not item.get("ipv6"):
                if side == "local" and path == "tun":
                    rule(
                        "OUTPUT",
                        [
                            "-m",
                            "owner",
                            "--uid-owner",
                            str(item["uid"]),
                            "-m",
                            "conntrack",
                            "--ctdir",
                            "ORIGINAL",
                            "-m",
                            "addrtype",
                            "--dst-type",
                            "UNICAST",
                            "!",
                            "-d",
                            str(ipaddress.IPv6Network((0xFE80 << 112, 10))),
                        ],
                        ["REJECT"],
                        family=V6,
                    )
                continue
            if path == "tun":
                before.extend(
                    [
                        _route("fallback", side, family),
                        _route("policy", side, family),
                    ]
                )
                after.append(_route("route", side, family))
            _, _, mask = _identity(side)
            if side == "local":
                match = [
                    "-m",
                    "owner",
                    "--uid-owner",
                    str(item["uid"]),
                    "-m",
                    "conntrack",
                    "--ctdir",
                    "ORIGINAL",
                    "-m",
                    "addrtype",
                    "--dst-type",
                    "UNICAST",
                ]
                if family == 6:
                    match += [
                        "!",
                        "-d",
                        str(ipaddress.IPv6Network((0xFE80 << 112, 10))),
                    ]
                rule(
                    "OUTPUT",
                    [*match, "!", "-o", TUN],
                    ["REJECT"],
                    family=program,
                )
                rule(
                    "OUTPUT",
                    match,
                    ["MARK", "--set-xmark", mask],
                    "mangle",
                    family=program,
                )
                continue
            out = TUN if path == "tun" else item["uplink"]
            exclusion = (
                ["!", "-d", item["network"]] if item.get("singleArm") else []
            )
            for client in _granted(item) if family == 4 else _v6_clients(item):
                ingress = ["-i", dev, "-s", client, *exclusion]
                if path == "tun":
                    rule(
                        "FORWARD",
                        [*ingress, "!", "-o", TUN],
                        ["REJECT"],
                        family=program,
                    )
                    rule(
                        "PREROUTING",
                        [*ingress, "-m", "addrtype", "--dst-type", "UNICAST"],
                        ["MARK", "--set-xmark", mask],
                        "mangle",
                        family=program,
                    )
                elif family == 4 and item.get("masquerade", True):
                    rule(
                        "POSTROUTING",
                        ["-s", client, "-o", out, *exclusion],
                        ["MASQUERADE"],
                        "nat",
                        after,
                    )
                rule(
                    "FORWARD",
                    [
                        "-i",
                        out,
                        "-o",
                        dev,
                        "-d",
                        client,
                        "-m",
                        "conntrack",
                        "--ctstate",
                        "ESTABLISHED,RELATED",
                    ],
                    ["ACCEPT"],
                    phase=after,
                    family=program,
                )
                rule(
                    "FORWARD",
                    [*ingress, "-o", out],
                    ["ACCEPT"],
                    phase=after,
                    family=program,
                )
    return before, after


_ROUTES = {"route", "fallback", "policy"}


def _chain(op):
    if op[0] in _ROUTES:
        return None
    _need(op[0] in (FILTER, V6) and op[1] in ("nat", "mangle", "filter"))
    _need(op[2] in ("INPUT", "OUTPUT", "FORWARD", "PREROUTING", "POSTROUTING"))
    return tuple(op[:3])


def _rule_key(spec, tag):
    """Canonicalizes only the implicit matches in our own rule vocabulary."""
    _need(
        spec.count("--comment") == 1
        and spec[spec.index("--comment") + 1] == tag,
        "规则归属不符",
    )
    fields = []
    for key, inverted, value in _forward_key(spec):
        if key == "-m" and value in ("tcp", "udp") and not inverted:
            _need("-p" in spec and spec[spec.index("-p") + 1] == value)
            continue
        if (
            key == "--reject-with"
            and not inverted
            and value in ("icmp-port-unreachable", "icmp6-port-unreachable")
        ):
            continue
        if key == "--or-mark":
            key, value = "--set-xmark", value + "/" + value
        if key == "--set-xmark":
            value = tuple(int(n, 0) for n in value.split("/"))
        fields.append((key, inverted, value))
    return tuple(sorted(fields))


def _chain_rows(chain, tag):
    """Returns only the ordered, tagged prefix. Foreign rules stay untouched."""
    program, table, hook = chain
    raw = _run(program, "-w", "3", "-t", table, "-S", hook)
    _need(len(raw) <= 2 << 20, "规则过多，无法核验")
    rows = []
    foreign = False
    for line in raw.splitlines():
        if not line.startswith("-A "):
            continue
        if tag not in line:
            foreign = True
            continue
        fields = shlex.split(line)
        if (
            "--comment" not in fields
            or fields[fields.index("--comment") + 1] != tag
        ):
            foreign = True
            continue
        _need(not foreign and fields[1] == hook, "规则前有外部变更")
        rows.append(_rule_key(fields[2:], tag))
    return rows


def audit_rules(
    journal: dict, *, retiring: bool = False, only: tuple | None = None
) -> None:
    """Checks tag, uniqueness and insertion order, including legacy ledgers.

    Rules are inserted at the head. An interrupted add/remove can leave only
    that particular operation absent. A reboot can remove the entire prefix.
    """
    expected = {}
    tag = journal.get("tag", "")
    prior = 0
    for index, record in enumerate(journal["entries"]):
        op = record["op"]
        chain = _chain(op)
        if not chain or (only and only != chain):
            continue
        _need(re.fullmatch("clash-go-[a-f0-9]{16}", tag), "缺少事务归属")
        sequence = record.get("sequence", index + 1)
        _need(
            sequence > prior and record.get("owner", tag) == tag,
            "规则记录顺序或归属冲突",
        )
        prior = sequence
        _need(record["phase"] in ("prepared", "verified", "retiring"))
        _need(retiring or record["phase"] == "verified", "尚有未完成的网络操作")
        expected.setdefault(chain, []).append(
            (
                _rule_key(op[3:], tag),
                "sequence" not in record or record["phase"] != "verified",
            )
        )
    if only:
        expected.setdefault(only, [])
    for chain, entries in expected.items():
        rows = _chain_rows(chain, tag)
        keys = [k for k, _ in reversed(entries)]
        _need(len(set(keys)) == len(keys), "恢复记录中存在重复规则")
        if (
            journal["boot"]
            != Path("/proc/sys/kernel/random/boot_id").read_text().strip()
        ):
            _need(retiring and not rows, "跨重启发现同名项，请核对")
            continue
        if retiring and rows != keys:
            # Old ledgers had no 'retiring' phase. A missing exact rule
            # requires no deletion. Never remove an extra/reordered rule.
            seen = set(rows)
            keys = [
                k
                for k, optional in reversed(entries)
                if not optional or k in seen
            ]
        _need(rows == keys, "规则缺失、重复或顺序已变化")


def present(op: list) -> bool:
    """Checks exact ownership, treating foreign use as a recovery conflict."""
    if op[0] in _ROUTES:
        family, _ = _parameters(op)
        table, mark, _ = _identity(op[1] if len(op) > 1 else "local")
        if op[0] == "policy":
            rules = [
                r
                for r in _ip(family, "rule", "show")
                if str(r["priority"]) == table
            ]
            _need(
                not rules
                or (
                    len(rules) == 1
                    and str(rules[0]["table"]) == table
                    and int(str(rules[0]["fwmark"]), 0) == mark
                    and int(str(rules[0]["fwmask"]), 0) == mark
                )
            )
            return bool(rules)
        rows = [
            r
            for r in _ip(family, "route", "show", "table", "all")
            if str(r.get("table")) == table
            and r.get("metric") == (1 if op[0] == "route" else 42760)
        ]
        _need(
            not rows
            or (
                len(rows) == 1
                and rows[0]["dst"] == "default"
                and (
                    rows[0].get("dev") == TUN
                    if op[0] == "route"
                    else rows[0].get("type") == "unreachable"
                )
            )
        )
        return bool(rows)
    program, table, chain, *spec = op
    _need(program in (FILTER, V6))
    _run(program, "-w", "3", "-t", table, "-S", chain)
    result = subprocess.run(
        [program, "-w", "3", "-t", table, "-C", chain, *spec],
        check=False,
        capture_output=True,
        env={"LC_ALL": "C"},
        timeout=6,
    )
    if result.returncode == 0:
        return True
    _need(
        result.returncode == 1 and b"Bad rule" in result.stderr,
        "无法核实过滤规则",
    )
    return False


def _change(op, add):
    if op[0] in _ROUTES:
        family, route = _parameters(op)
        kind, *params = route
        _run(IP, family, kind, "add" if add else "del", *params)
    else:
        program, table, chain, *spec = op
        _need(program in (FILTER, V6))
        _run(
            program, "-w", "3", "-t", table, "-I" if add else "-D", chain, *spec
        )
    _need(present(op) == add, "规则未生效")


def apply(ops: list, journal: dict, sync: Callable) -> None:
    """Persists each intent before writing, then verifies and marks it."""
    for op in ops:
        _need(not present(op), "已存在相同规则")
        record = {"op": op, "phase": "prepared", "before": False}
        chain = _chain(op)
        if chain:
            tag = journal["tag"]
            _rule_key(op[3:], tag)
            audit_rules(journal, only=chain)
            sequence = max(
                (
                    row.get("sequence", i)
                    for i, row in enumerate(journal["entries"], 1)
                ),
                default=0,
            )
            record.update(owner=tag, sequence=sequence + 1)
        journal["entries"].append(record)
        sync()
        _change(op, True)
        record["phase"] = "verified"
        if chain:
            audit_rules(journal, only=chain)
        sync()


def _retire(entry, journal, sync):
    op = entry["op"]
    chain = _chain(op)
    if chain:
        audit_rules(journal, retiring=True, only=chain)
    if present(op):
        _need(
            journal["boot"]
            == Path("/proc/sys/kernel/random/boot_id").read_text().strip(),
            "跨重启发现同名项，请核对",
        )
        if chain:
            entry["phase"] = "retiring"
            sync()
        _change(op, False)
    journal["entries"].remove(entry)
    if chain:
        audit_rules(journal, retiring=True, only=chain)
    sync()


def retain(journal: dict, desired: list, sync: Callable) -> None:
    """Removes obsolete entries in reverse order, preserving shared guards."""
    audit_rules(journal, retiring=True)
    for entry in reversed(journal["entries"].copy()):
        op = entry["op"]
        if op in desired:
            continue
        _retire(entry, journal, sync)


def reconcile(ops: list, journal: dict, sync: Callable) -> None:
    """Writes missing records and restores only routes lost with the TUN."""
    audit_rules(journal)
    current = [v["op"] for v in journal["entries"]]
    for op in ops:
        if op not in current:
            apply([op], journal, sync)
        elif op[0] == "route" and not present(op):
            _change(op, True)
        else:
            _need(present(op), "网络状态被外部修改")


def undo(journal: dict, sync: Callable) -> None:
    """Resumes interrupted rollback in reverse order, stopping at conflicts."""
    audit_rules(journal, retiring=True)
    while journal["entries"]:
        _retire(journal["entries"][-1], journal, sync)


def management() -> list[dict]:
    """Offers address-bound management and narrower, directly observed peers."""
    links = interfaces()
    result = []
    try:
        for row in _ip("-6", "addr", "show"):
            dev = row["ifname"]
            if (
                "UP" not in row["flags"]
                or "LOOPBACK" in row["flags"]
                or not re.fullmatch("[a-zA-Z0-9][a-zA-Z0-9_.-]{0,14}", dev)
            ):
                continue
            for entry in row.get("addr_info", []):
                if entry["scope"] != "global" or entry.get("tentative"):
                    continue
                ip = ipaddress.IPv6Interface(
                    f"{entry['local']}/{entry['prefixlen']}"
                )
                if (
                    ip.ip.is_unspecified
                    or ip.ip.is_multicast
                    or ip.ip.is_loopback
                ):
                    continue
                links.append(
                    {
                        "device": dev,
                        "index": row["ifindex"],
                        "address": str(ip.ip),
                        "network": str(ip.network),
                        "usb": bool(re.fullmatch(r"(usb|rndis|ncm)\d+", dev)),
                    }
                )
    except subprocess.SubprocessError:
        pass
    for item in links:
        link = {
            k: item[k] for k in ("device", "index", "address", "network", "usb")
        }
        block = ipaddress.ip_network(link["network"])
        if block.prefixlen >= (16 if block.version == 4 else 48):
            result.append(link)
        try:
            rows = _ip("neigh", "show", "dev", link["device"])
        except subprocess.SubprocessError:
            continue
        for row in rows[:32]:
            if not set(row.get("state", [])) & {
                "STALE",
                "REACHABLE",
                "DELAY",
                "PROBE",
            }:
                continue
            ip = ipaddress.ip_address(row["dst"])
            if ip in block:
                result.append(
                    {**link, "network": str(ip) + "/" + str(ip.max_prefixlen)}
                )
    return result


def valid_management(link: dict) -> bool:
    """Ensures the approved interface, literal address and subnet remain valid."""
    candidates = management()
    if link in candidates:
        return True
    # Peer cache expiry is not an address change.
    return any(
        all(
            link.get(k) == item.get(k)
            for k in ("device", "index", "address", "usb")
        )
        and ipaddress.ip_network(link["network"]).subnet_of(
            ipaddress.ip_network(item["network"])
        )
        for item in candidates
    )


def _forward_key(spec):
    """Normalizes iptables-save field order, masks and conntrack state order."""
    pairs = []
    index = 0
    while index < len(spec):
        negated = spec[index] == "!"
        index += int(negated)
        key, value = spec[index : index + 2]
        index += 2
        if key in ("-s", "-d"):
            value = str(ipaddress.ip_network(value, strict=False))
        elif key == "--ctstate":
            value = ",".join(sorted(value.split(",")))
        pairs.append((key, negated, value))
    return tuple(sorted(pairs))


def direct_counters(journal: dict) -> dict:
    """Returns only verified direct FORWARD counters. Rejects partial reads."""
    expected = {}
    result = {}
    tag = journal["tag"]
    owned = [
        row["op"] for row in journal["entries"] if row["phase"] == "verified"
    ]
    for side, item in journal["layout"]["sides"].items():
        if item.get("path") != "direct":
            continue
        result[side] = {"upload": 0, "download": 0}
        _, rules = operations({"sides": {side: item}}, tag)
        for op in rules:
            if op[2] != "FORWARD" or op[-1] != "ACCEPT":
                continue
            _need(op in owned)
            key = (op[0], _forward_key(op[3:]))
            _need(key not in expected)
            expected[key] = (side, "upload" if "-s" in op else "download")
    seen = set()
    for family in {k[0] for k in expected}:
        raw = _run(family + "-save", "-c", "-t", "filter")
        _need(len(raw) <= 2 << 20)
        for line in raw.splitlines():
            if tag not in line or " -A FORWARD " not in line:
                continue
            count, action, chain, *spec = shlex.split(line)
            _need(action == "-A" and chain == "FORWARD")
            if spec[-1] != "ACCEPT" or TUN in spec:
                continue
            key = (family, _forward_key(spec))
            if key not in expected:
                continue
            _need(key not in seen)
            seen.add(key)
            match = re.fullmatch(r"\[\d+:(\d+)\]", count)
            _need(match)
            side, direction = expected[key]
            result[side][direction] += int(match[1])
    _need(seen == expected.keys() and (expected or not result))
    return result
