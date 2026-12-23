"""Budgeted, pinned HTTPS for subscriptions, release assets and WebDAV."""

import base64
import contextlib
import hashlib
import io
import ipaddress
import os
import re
import secrets
import socket
import subprocess
import sys
import time
from urllib import parse

from .codec import MIB, Rejected, require
from .network import LOCAL

_HEADER = 32768
PUBLIC_HOSTS = (
    "github.com",
    "release-assets.githubusercontent.com",
    "objects.githubusercontent.com",
)


def endpoint(url: str) -> tuple[str, int]:
    """Validates a public HTTPS authority before name resolution."""
    require(
        type(url) is str
        and url.isascii()
        and 0 < len(url) <= 4096
        and all(32 < ord(c) < 127 and c not in '"\\#' for c in url)
    )
    uri = parse.urlsplit(url)
    require(
        uri.scheme == "https"
        and uri.hostname
        and re.fullmatch(r"[a-zA-Z0-9.-]+(?::[0-9]{1,5})?", uri.netloc)
        and uri.hostname.strip(".") == uri.hostname
        and not uri.hostname.endswith((".local", ".localhost"))
        and (uri.port is None or uri.port > 0),
        "仅限 HTTPS 公共地址",
    )
    return uri.hostname, uri.port or 443


def _pin(host, port):
    answers = socket.getaddrinfo(host, port, socket.AF_INET, socket.SOCK_STREAM)
    addresses = [ipaddress.ip_address(r[4][0]) for r in answers]
    require(
        addresses
        and all(i.is_global and not i.is_multicast for i in addresses),
        "目标地址范围未获准",
    )
    return f"{host}:{port}:{addresses[0]}"


def headers(values: dict) -> list[str]:
    """Allows only bounded, non-routing request headers."""
    require(type(values) is dict and len(values) <= 8)
    lines = []
    for key, value in values.items():
        require(
            re.fullmatch(
                r"(?i:authorization|user-agent|accept|x-[a-z0-9-]+"
                r"|if-none-match|if-modified-since|content-type)",
                key,
            )
            and type(value) is str
            and value.isascii()
            and value.isprintable()
            and len(value) <= 2048,
            "请求头不合法",
        )
        lines.append(f"{key}: {value}")
    return lines


def backend(*, paced: bool = False) -> str:
    """Selects one compatible local backend before starting the request."""
    try:
        import pycurl as lib

        with contextlib.closing(lib.Curl()) as handle:
            handle.setopt(lib.PROXY, "")
            handle.setopt(lib.TIMEOUT, 1)
            handle.setopt(lib.RESOLVE, [])
            if "https" in lib.version_info()[8]:
                return "PycURL"
    except (ImportError, AttributeError, RuntimeError, OSError):
        pass
    # In the isolated startup group SIGSTOP pauses curl and Python together.
    # Only the supervisor knows how much execution time remains in that group.
    result = subprocess.check_output(
        ["/usr/bin/curl", "--disable", "--version"],
        env={},
        timeout=None if paced else 3,
    )
    require(b"https" in result, "缺少 HTTPS 后端")
    return "curl"


def _binding(
    url,
    pin,
    lines,
    payload,
    limit,
    seconds,
    proxy=None,
    method=None,
    source=None,
):
    import pycurl as lib

    buf = bytearray()
    meta = bytearray()

    def write(data):
        if len(buf) + len(data) > limit:
            return 0
        buf.extend(data)
        return len(data)

    def header(data):
        if len(meta) + len(data) > _HEADER:
            return 0
        meta.extend(data)
        return len(data)

    with contextlib.closing(lib.Curl()) as handle:
        handle.setopt(lib.URL, url)
        handle.setopt(lib.PROXY, "")
        if proxy:
            handle.setopt(lib.PROXY, LOCAL)
            handle.setopt(lib.PROXYTYPE, lib.PROXYTYPE_SOCKS5)
            handle.setopt(lib.PROXYPORT, proxy["port"])
            handle.setopt(lib.PROXYUSERPWD, "probe:" + proxy["credential"])
            handle.setopt(lib.NOPROXY, "")
        if method == "HEAD":
            handle.setopt(lib.NOBODY, 1)
        elif method:
            handle.setopt(lib.CUSTOMREQUEST, method)
        if source:
            handle.setopt(lib.INTERFACE, source)
        handle.setopt(lib.NOSIGNAL, 1)
        handle.setopt(lib.TIMEOUT, seconds)
        handle.setopt(lib.CONNECTTIMEOUT, min(8, seconds))
        handle.setopt(lib.RESOLVE, [pin])
        handle.setopt(lib.WRITEFUNCTION, write)
        handle.setopt(lib.HEADERFUNCTION, header)
        handle.setopt(lib.HTTPHEADER, lines)
        if payload is not None:
            handle.setopt(lib.UPLOAD, 1)
            handle.setopt(lib.READFUNCTION, io.BytesIO(payload).read)
            handle.setopt(lib.INFILESIZE, len(payload))
        handle.perform()
        if source:
            require(handle.getinfo(lib.LOCAL_IP) == source)
        require(
            handle.getinfo(lib.PRIMARY_IP)
            == (LOCAL if proxy else pin.split(":")[-1])
        )
    return bytes(meta), bytes(buf)


def _quote(value):
    return '"' + value.replace("\\", "\\\\").replace('"', '\\"') + '"'


def _command(
    url,
    pin,
    lines,
    payload,
    limit,
    seconds,
    proxy=None,
    method=None,
    source=None,
):
    args = [
        "/usr/bin/curl",
        "--disable",
        "--silent",
        "--globoff",
        "--proto",
        "=https",
        "--proxy",
        "",
        "--connect-timeout",
        "8",
        "--max-time",
        str(seconds),
        "--include",
        "--config",
        "-",
    ]
    params = ["url = " + _quote(url), "resolve = " + _quote(pin)]
    if proxy:
        params.extend(
            [
                "socks5 = " + _quote(LOCAL + ":" + str(proxy["port"])),
                "proxy-user" + " = " + _quote("probe:" + proxy["credential"]),
                'noproxy = ""',
            ]
        )
    if source:
        params.append("interface = " + _quote(source))
    if method == "HEAD":
        # Content-Length describes the GET body that HEAD will never transfer.
        args.append("--head")
    else:
        args.extend(["--max-filesize", str(limit)])
        if method:
            args.extend(["--request", method])
    params.extend("header = " + _quote(h) for h in lines)
    with contextlib.ExitStack() as stack:
        fds = []
        if payload is not None:
            fd = os.memfd_create("ciphertext")
            stack.callback(os.close, fd)
            require(os.write(fd, payload) == len(payload))
            os.lseek(fd, 0, 0)
            args.extend(["--upload-file", f"/proc/self/fd/{fd}"])
            fds.append(fd)
        with subprocess.Popen(
            args,
            env={},
            cwd="/",
            pass_fds=fds,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
        ) as proc:
            try:
                proc.stdin.write(("\n".join(params) + "\n").encode())
                proc.stdin.close()
                result = proc.stdout.read(limit + _HEADER + 1)
                require(len(result) <= limit + _HEADER, "下载过大")
                require(proc.wait(timeout=seconds + 1) == 0, "HTTPS 传输失败")
            finally:
                if proc.poll() is None:
                    proc.kill()
    return _split(result)


def _split(raw):
    while True:
        meta, sep, body = raw.partition(b"\r\n\r\n")
        require(sep and len(meta) <= _HEADER, "响应头异常")
        if meta.split()[1] != b"100":
            return meta, body
        raw = body


def request(
    url: str,
    limit: int = MIB,
    fields: dict | None = None,
    payload: bytes | None = None,
    release: bool = False,
    proxy: dict | None = None,
    single: bool = False,
    method: str | None = None,
) -> tuple:
    """Returns status, response fields and bounded bytes. Never retries PUT."""
    require(method in (None, "PROPFIND", "HEAD"))
    require(method != "HEAD" or payload is None)
    if proxy:
        require(
            proxy.get("group") == "CLASH-PROBE"
            and re.fullmatch(r"[A-Za-z0-9_-]{32}", proxy["credential"])
            and type(proxy["port"]) is int
            and 1024 <= proxy["port"] <= 65535
        )
    action = _binding if backend() == "PycURL" else _command
    deadline = time.monotonic() + (10 if single else 240 if release else 35)
    lines = headers(fields or {})
    if method == "PROPFIND":
        lines.append("Depth: 1")
    for _ in range(4):
        host, port = endpoint(url)
        require(not release or (host in PUBLIC_HOSTS and port == 443))
        pin = _pin(host, port)
        seconds = int(deadline - time.monotonic())
        require(seconds > 0, "传输超时")
        meta, body = action(
            url, pin, lines, payload, limit, seconds, proxy, method
        )
        require(len(body) <= limit and len(meta) <= _HEADER, "下载过大")
        head = (
            meta.rstrip().split(b"\r\n\r\n")[-1].decode("latin1").splitlines()
        )
        status = int(head[0].split()[1])
        info = {
            k.lower(): v.strip()
            for k, _, v in (line.partition(":") for line in head[1:])
        }
        if method != "HEAD":
            require(info.get("content-encoding", "identity") == "identity")
        if single or status not in (301, 302, 303, 307, 308):
            return status, info, body
        require(payload is None and "location" in info, "拒绝写入重定向")
        target = parse.urljoin(url, info["location"])
        require(release or endpoint(target) == (host, port), "拒绝跨站跳转")
        url = target
        limit -= len(body)
        require(limit > 0)
    raise Rejected("跳转次数过多")


def wifi_check(url: str, route: dict) -> None:
    """Resolves an approved name and checks HTTPS on the new direct uplink."""
    from . import network

    host, port = endpoint(url)
    require(any(c.isalpha() for c in host) and "?" not in url)
    # Bound libc name resolution separately. Pass the name over stdin.
    lookup = subprocess.check_output(
        [
            sys.executable,
            "-I",
            "-B",
            "-c",
            (
                "import socket,sys;print(*[r[4][0] for r in socket.getaddrinfo("
                "sys.stdin.read(),None,socket.AF_INET,socket.SOCK_STREAM)])"
            ),
        ],
        input=host.encode(),
        timeout=4,
        stderr=subprocess.DEVNULL,
        env={},
    )
    addresses = [ipaddress.IPv4Address(v) for v in lookup.decode().split()]
    require(
        addresses and all(a.is_global and not a.is_multicast for a in addresses)
    )
    address = str(addresses[0])
    source = str(ipaddress.IPv4Address(route["source"]))
    target = network._ip("-4", "route", "get", address, "from", source)
    require(target and target[0]["dev"] == route["device"])
    action = _binding if backend() == "PycURL" else _command
    meta, body = action(
        url, f"{host}:{port}:{address}", [], None, 256 * 1024, 6, source=source
    )
    require(
        len(body) <= 256 * 1024 and 200 <= int(meta.split()[1]) < 300,
        "无线出口未核验",
    )


def userinfo(info: dict) -> dict:
    """Returns unambiguous, bounded counters from a subscription header."""
    result = {}
    for pair in info.get("subscription-userinfo", "").split(";"):
        name, _, raw = pair.partition("=")
        key, value = name.strip().lower(), raw.strip()
        if key not in ("upload", "download", "total", "expire"):
            continue
        if key == "expire" and not value:
            continue
        if key in result or not re.fullmatch("[0-9]{1,16}", value):
            return {}
        number = int(value)
        if number >= (253402300800 if key == "expire" else 2**53):
            return {}
        result[key] = number
    if result.get("upload", 0) + result.get("download", 0) >= 2**53:
        return {}
    return result


def fetch(source: dict, proxy: dict | None = None, limit: int = MIB) -> bool:
    """Updates a private candidate. Returns whether the body changed."""
    fields = dict(source.get("headers", {}))
    if source.get("etag"):
        fields["If-None-Match"] = source["etag"]
    status, info, raw = request(
        source["url"], limit, fields=fields, proxy=proxy
    )
    unchanged = status == 304 and source.get("body")
    require(
        unchanged
        or status == 200
        and raw.strip()
        and not raw.lstrip().startswith(b"<"),
        "订阅响应无效",
    )
    usage = userinfo(info)
    if {"upload", "download", "total"} <= usage.keys() or (
        usage and not source.get("usage") and not source.get("usageApi")
    ):
        source.update(usage=usage, usageAt=time.time())
    if unchanged:
        return False
    source["etag"] = info.get("etag")
    text = raw.decode("utf-8-sig")
    changed = source.get("body") != text
    source["body"] = text
    return changed


def remote(settings: dict, blob: bytes | None = None) -> bytes | str:
    """GETs a known WebDAV version or conditionally PUTs and verifies a new one."""
    base = settings["collection"]
    endpoint(base)
    require("?" not in base)
    ident = secrets.token_hex(16) if blob is not None else settings["version"]
    require(re.fullmatch("[0-9a-f]{32}", ident))
    url = base.rstrip("/") + "/" + ident + ".enc"
    fields = {}
    if settings.get("auth"):
        fields["Authorization"] = (
            "Basic " + base64.b64encode(settings["auth"].encode()).decode()
        )
    if blob is not None:
        try:
            status, _, _ = request(
                url,
                fields={
                    **fields,
                    "If-None-Match": "*",
                    "Content-Type": "application/octet-stream",
                },
                payload=blob,
            )
        except Exception:  # noqa: BLE001 - PUT may already have completed
            status = None
        require(status in (None, 200, 201, 204), "写入冲突或拒绝，保留两份")
    status, _, data = request(url, limit=13 * MIB, fields=fields)
    require(status == 200, "远端状态未知")
    if blob is None:
        return data
    require(
        hashlib.sha256(data).digest() == hashlib.sha256(blob).digest(),
        "远端密文未核实",
    )
    return ident


def dav_versions(settings: dict) -> list[dict]:
    """Lists only authenticated, same-collection, immutable backup IDs."""
    from xml.etree import ElementTree as tree

    base = settings["collection"].rstrip("/") + "/"
    endpoint(base)
    require("?" not in base and "%" not in base and "/../" not in base)
    fields = {"Content-Type": "application/xml"}
    if settings.get("auth"):
        fields["Authorization"] = (
            "Basic " + base64.b64encode(settings["auth"].encode()).decode()
        )
    payload = (
        b'<d:propfind xmlns:d="DAV:"><d:prop><d:getcontentlength/>'
        b"<d:getetag/></d:prop></d:propfind>"
    )
    status, _, body = request(
        base, 256 * 1024, fields, payload, method="PROPFIND"
    )
    require(
        status == 207 and len(body) <= 256 * 1024, "远端不支持列举，请指定版本"
    )
    raw = body.decode("utf-8-sig")
    require("<!" not in raw and "\0" not in raw, "XML 声明不受支持")
    depth = 0
    rows = []
    for index, (event, elem) in enumerate(
        tree.iterparse(io.StringIO(raw), events=("start", "end"))
    ):
        require(index < 8192 and depth <= 14, "集合响应超限")
        if event == "start":
            depth += 1
            if depth == 1:
                require(elem.tag == "{DAV:}multistatus")
            continue
        depth -= 1
        if elem.tag != "{DAV:}response":
            continue
        href = elem.findtext("{DAV:}href")
        require(
            href and "%" not in href and ".." not in href and "\\" not in href
        )
        full = parse.urljoin(base, href)
        require(
            endpoint(full) == endpoint(base) and not parse.urlsplit(full).query
        )
        path = parse.urlsplit(full).path
        prefix = parse.urlsplit(base).path
        if path.rstrip("/") == prefix.rstrip("/"):
            continue
        require(path.startswith(prefix) and "/" not in path[len(prefix) :])
        name = path[len(prefix) :]
        if not re.fullmatch("[a-f0-9]{32}[.]enc", name):
            continue
        for prop in elem.findall("{DAV:}propstat"):
            if " 200 " not in (prop.findtext("{DAV:}status") or ""):
                continue
            length = prop.findtext("{DAV:}prop/{DAV:}getcontentlength")
            require(len(rows) < 256)
            if length and length.isdecimal() and 88 <= int(length) <= 13 * MIB:
                rows.append({"version": name[:-4], "bytes": int(length)})
                break
    require(len(rows) == len({r["version"] for r in rows}))
    return sorted(rows, key=lambda r: r["version"])
