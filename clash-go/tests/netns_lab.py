"""Real client, single-interface gateway and uplink in disposable namespaces."""

import ipaddress
import os
import secrets
import select
import socket
import subprocess
import sys
import threading
from pathlib import Path

from modules import network


def _cmd(*args, check=True):
    return subprocess.run(args, capture_output=True, timeout=12, check=check)


def _peer(program):
    proc = subprocess.Popen(
        [
            "/usr/bin/unshare",
            "--net",
            "--",
            sys.executable,
            "-I",
            "-B",
            "-c",
            program,
        ],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        text=True,
    )
    if proc.stdout.readline().strip() != "isolated":
        proc.terminate()
        proc.wait()
        raise RuntimeError("无法创建独立测试客户端")
    if (
        os.stat(f"/proc/{proc.pid}/ns/net").st_ino
        == os.stat("/proc/self/ns/net").st_ino
    ):
        proc.terminate()
        proc.wait()
        raise RuntimeError("未完成网络隔离")
    return proc


def _inside(peer, *args):
    return _cmd(
        "/usr/bin/nsenter", "-t", str(peer.pid), "-n", "--", network.IP, *args
    )


def _wire(peer, label, address):
    iface = f"lab{label}"
    inside = f"peer{label}"
    _cmd(
        network.IP, "link", "add", iface, "type", "veth", "peer", "name", inside
    )
    _cmd(network.IP, "link", "set", inside, "netns", str(peer.pid))
    _cmd(network.IP, "link", "set", iface, "master", "lan0")
    _cmd(network.IP, "link", "set", iface, "up")
    _inside(peer, "link", "set", "lo", "up")
    _inside(peer, "link", "set", inside, "up")
    _inside(peer, "addr", "add", address + "/24", "dev", inside)


_CLIENT = """
import sys,socket
print("isolated",flush=True)
for line in sys.stdin:
    dst,port,kind=line.split()
    try:
        if kind=="udp":
            with socket.socket(socket.AF_INET,socket.SOCK_DGRAM) as s:
                s.settimeout(1)
                s.sendto(b"sample",(dst,int(port)))
                print(s.recv(96).decode(),flush=True)
            continue
        with socket.create_connection((dst,int(port)),timeout=2) as s:
            s.settimeout(2)
            print(s.recv(96).decode(),flush=True)
    except OSError:
        print("closed",flush=True)
"""
_SERVER = """
import sys,socket
print("isolated",flush=True)
s=socket.socket()
s.bind((sys.stdin.readline().strip(),0))
s.listen(8)
print(s.getsockname()[1],flush=True)
while True:
    client,addr=s.accept()
    with client:
        client.sendall(addr[0].encode())
"""


def _traffic(client, endpoint, port, kind="tcp"):
    client.stdin.write(f"{endpoint} {port} {kind}\n")
    client.stdin.flush()
    return client.stdout.readline().strip()


def _dns(peers, link, allowed, original, ledger):
    """Exercise actual TCP and UDP redirection without a public resolver."""
    host = link["address"]
    stop = threading.Event()
    with (
        socket.socket() as tcp,
        socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as udp,
    ):
        tcp.bind((host, 0))
        port = tcp.getsockname()[1]
        tcp.listen()
        udp.bind((host, port))

        def serve():
            while not stop.is_set():
                for server in select.select([tcp, udp], [], [], 0.1)[0]:
                    if server is tcp:
                        conn, _ = tcp.accept()
                        with conn:
                            conn.sendall(b"reply")
                    else:
                        _, source = udp.recvfrom(32)
                        udp.sendto(b"reply", source)

        worker = threading.Thread(target=serve)
        worker.start()
        try:
            entry = {k: link[k] for k in ("index", "device", "address")}
            entry.update(dnsPort=port, allow=[allowed])
            layout = network.build({"lan": entry}, [link])
            before, after = network.operations(layout, ledger["tag"])
            network.apply(before + after, ledger, lambda: None)
            for kind in ("tcp", "udp"):
                if _traffic(peers[0], host, 53, kind) != "reply":
                    raise ValueError("未收到受限 DNS 响应")
                if _traffic(peers[1], host, 53, kind) != "closed":
                    raise ValueError("名单外重定向")
            network.retain(ledger, original, lambda: None)
            if _traffic(peers[0], host, 53) != "closed":
                raise ValueError("DNS 退出残留")
            print("verified scoped TCP/UDP 53 and independent removal")
        finally:
            stop.set()
            worker.join(2)


def _foreign(ledger):
    """A third-party insertion must stop cleanup before the first write."""
    spec = ["FORWARD", "-m", "comment", "--comment", "other", "-j", "RETURN"]
    _cmd(network.FILTER, "-I", *spec)
    saved = network._run(network.FILTER, "-S")
    try:
        try:
            network.undo(ledger, lambda: None)
        except ValueError:
            if saved != network._run(network.FILTER, "-S"):
                raise ValueError("冲突时改动了规则")
        else:
            raise ValueError("外部规则未被识别")
    finally:
        _cmd(network.FILTER, "-D", *spec)
    network.audit_rules(ledger)
    print("verified foreign insertion, no mutation, audit after restoration")


def _require_setting(path: Path, value: str) -> None:
    """Allow a preconfigured private lab with read-only network sysctls."""
    if path.read_text().strip() != value:
        path.write_text(value)
    if path.read_text().strip() != value:
        raise ValueError("隔离网络参数不匹配")


def main() -> None:
    """Refuses all configuration unless entered from another, empty netns."""
    if (
        os.geteuid() != 0
        or int(os.environ["CLASH_TEST_PARENT_NS"])
        == os.stat("/proc/self/ns/net").st_ino
        or socket.if_nameindex() != [(1, "lo")]
    ):
        raise SystemExit("requires an empty private network namespace")
    subnet = ipaddress.IPv4Network((0xC0000200, 24))
    host, gw, client, other = map(str, list(subnet.hosts())[:4])
    endpoint = str(ipaddress.IPv4Address(0xC6336401))
    name = "lan0"
    _cmd(network.IP, "link", "add", name, "type", "bridge")
    _cmd(network.IP, "addr", "add", host + "/24", "dev", name)
    _cmd(network.IP, "link", "set", name, "up")
    peers = []
    try:
        for index, addr in enumerate((client, other, gw)):
            peer = _peer(_SERVER if addr == gw else _CLIENT)
            peers.append(peer)
            _wire(peer, index, addr)
            if addr != gw:
                _inside(peer, "route", "add", "default", "via", host)
        server = peers[-1]
        _inside(server, "addr", "add", endpoint + "/32", "dev", "lo")
        server.stdin.write(endpoint + "\n")
        server.stdin.flush()
        port = int(server.stdout.readline())
        _cmd(network.IP, "route", "add", "default", "via", gw, "dev", name)
        for iface in ("all", name):
            base = Path("/proc/sys/net/ipv4/conf") / iface
            _require_setting(base / "send_redirects", "0")
            _require_setting(base / "rp_filter", "1")
        _require_setting(base / "forwarding", "1")
        _cmd(network.FILTER, "-P", "FORWARD", "DROP")
        link = next(r for r in network.interfaces() if r["device"] == name)
        entry = {
            k: link[k]
            for k in ("device", "index", "address", "network", "nextHop")
        }
        entry.update(
            singleArm=True, uplink=name, path="direct", gatewayAllow=[client]
        )
        layout = network.build({"lan": entry}, [link])
        before = network.preflight(layout)
        initial = network._run(network.FILTER, "-S")
        nat = network._run(network.FILTER, "-t", "nat", "-S")
        tag = "clash-go-" + secrets.token_hex(8)
        first, last = network.operations(layout, tag)
        ledger = {
            "layout": layout,
            "tag": tag,
            "entries": [],
            "boot": Path("/proc/sys/kernel/random/boot_id").read_text().strip(),
        }
        try:
            network.apply(first + last, ledger, lambda: None)
            if _traffic(peers[0], endpoint, port) != host:
                raise ValueError("未确认同网卡回程或源地址转换")
            if _traffic(peers[1], endpoint, port) != "closed":
                raise ValueError("名单外新增通道")
            direct = network.direct_counters(ledger)["lan"]
            if direct["upload"] <= 0 or direct["download"] <= 0:
                raise ValueError("未核实独立规则流量")
            print(
                "verified single-interface TCP, return, NAT, counters and denial"
            )
            changed = network.build(
                {"lan": {**entry, "gatewayAllow": [other]}}, [link]
            )
            first2, last2 = network.operations(
                changed,
                first[0][0]
                if first
                else last[0][last[0].index("--comment") + 1],
            )
            network.reconcile(first2 + last2, ledger, lambda: None)
            network.retain(ledger, first2 + last2, lambda: None)
            if (
                _traffic(peers[0], endpoint, port) != "closed"
                or _traffic(peers[1], endpoint, port) != host
            ):
                raise ValueError("名单替换不完整")
            print("verified allowlist replacement")
            network.reconcile(first + last, ledger, lambda: None)
            network.retain(ledger, first + last, lambda: None)
            _foreign(ledger)
            _dns(peers, link, client, first + last, ledger)
            # Use the same address family syntax as the managed TUN hooks.
            twin = dict(
                device=name,
                path="tun",
                gatewayAllow=[other],
                ipv6=True,
                networks6=[str(ipaddress.IPv6Network((0x20010DB8 << 96, 64)))],
                gatewayAllow6=[
                    str(ipaddress.IPv6Address((0x20010DB8 << 96) + 1))
                ],
            )
            guards, _ = network.operations({"sides": {"usb": twin}}, tag)
            network.apply(
                [op for op in guards if op[0] in (network.FILTER, network.V6)],
                ledger,
                lambda: None,
            )
            network.audit_rules(ledger)
            network.retain(ledger, first + last, lambda: None)
            print("verified IPv4 and IPv6 rule order and scoped removal")
            for family in (4, 6):
                for side in network.SIDES:
                    network.apply(
                        [
                            network._route(k, side, family)
                            for k in ("fallback", "policy")
                        ],
                        ledger,
                        lambda: None,
                    )
                    dst = (
                        endpoint
                        if family == 4
                        else str(ipaddress.IPv6Address(0x20010DB8 << 96))
                    )
                    probe = _cmd(
                        network.IP,
                        "-" + str(family),
                        "route",
                        "get",
                        dst,
                        "mark",
                        str(network._identity(side)[1]),
                        check=False,
                    )
                    if probe.returncode == 0:
                        raise ValueError("故障保护未生效")
            print(
                "verified dual-stack policy protection", len(ledger["entries"])
            )
            if Path("/dev/net/tun").exists():
                _cmd(network.IP, "tuntap", "add", network.TUN, "mode", "tun")
                _cmd(network.IP, "link", "set", network.TUN, "up")
                network.apply([["route"]], ledger, lambda: None)
                marked = network._ip(
                    "-4", "route", "get", endpoint, "mark", str(1 << 26)
                )
                if marked[0]["dev"] != network.TUN:
                    raise ValueError("TUN 路由选择错误")
                _cmd(network.IP, "tuntap", "del", network.TUN, "mode", "tun")
                print("verified kernel TUN route and removal")
        finally:
            network.undo(ledger, lambda: None)
        if (
            ledger["entries"]
            or initial != network._run(network.FILTER, "-S")
            or nat != network._run(network.FILTER, "-t", "nat", "-S")
            or before != network.preflight(layout)
            or _traffic(peers[0], endpoint, port) != "closed"
        ):
            raise ValueError("残留变更")
        print("verified restoration")
    finally:
        for peer in peers:
            peer.terminate()
            peer.wait(timeout=4)
            peer.stdin.close()
            peer.stdout.close()


if __name__ == "__main__":
    main()
