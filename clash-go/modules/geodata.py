"""Versioned, encrypted resource objects, independent of JSON policy limits."""

import hashlib
import re
import secrets
import struct

from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from shared import storage

from . import transfer
from .codec import MIB, require
from .store import CHUNK, MAX_DATA, blocks, unpack

META = "https://github.com/MetaCubeX/meta-rules-dat/releases/download/latest/"
DIST = {
    "geoip-lite.dat": "GEOIP",
    "geoip.dat": "GEOIP",
    "geosite.dat": "GEOSITE",
    "geosite-lite.dat": "GEOSITE",
    "country.mmdb": "GEOIP",
    "country-lite.mmdb": "GEOIP",
}
LEAVES = {
    "geoip": "GeoIP.dat",
    "geosite": "GeoSite.dat",
    "mmdb": "Country.mmdb",
}


def _varint(data, pos):
    number = 0
    for n in range(5):
        require(pos < len(data), "截断的 DAT")
        byte = data[pos]
        number |= (byte & 127) << (7 * n)
        pos += 1
        if byte < 128:
            return number, pos
    raise ValueError("DAT 长度异常")


def categories(raw: bytes) -> set[str]:
    """Validates protobuf framing and indexes only the category strings."""
    result = set()
    i = 0
    while i < len(raw):
        require(raw[i] == 10 and len(result) < 8192, "地理库记录无效")
        length, i = _varint(raw, i + 1)
        end = i + length
        require(i < end <= len(raw) and raw[i] == 10, "地理库已截断")
        size, pos = _varint(raw, i + 1)
        require(0 < size < 192 and pos + size <= end)
        value = raw[pos : pos + size].decode()
        require(value.isprintable() and value.upper() not in result)
        result.add(value.upper())
        i = end
    require(result)
    return result


def _seal(vault, path, raw):
    digest = path.stem
    key = secrets.token_bytes(32)
    outer = secrets.token_bytes(12)
    aad = ("object/2/" + digest).encode()
    with storage.atomic(path) as out:
        out.write(outer + AESGCM(vault.key).encrypt(outer, key, aad))
        cipher = AESGCM(key)
        for pos in range(0, len(raw), CHUNK):
            nonce = pos.to_bytes(12, "big")
            block = cipher.encrypt(nonce, raw[pos : pos + CHUNK], aad)
            out.write(struct.pack("!I", len(block)) + block)


def content(vault: object, item: dict) -> bytearray:
    """Authenticates each block and the entire digest before materialization."""
    digest = item["digest"]
    require(re.fullmatch("[a-f0-9]{64}", digest))
    path = vault.directory.parent / "objects" / (digest + ".enc")
    raw = bytearray()
    for block in blocks(path, vault.key, item):
        raw.extend(block)
    return raw


def stage(state: dict, args: dict, vault: object) -> None:
    """Imports a separately authorized resource and records only its reference."""
    catalog = state.setdefault("geo", {})
    if args.get("remove"):
        del catalog[args["resourceId"]]
        return
    existing = catalog.get(args.get("resourceId"))
    if existing:
        args = {**existing, **args}
    fmt = args["format"]
    require(fmt in (*LEAVES, "mrs"))
    behavior = args.get("behavior", "domain")
    official = args.get("official")
    if official:
        require(
            official in DIST
            and LEAVES.get(fmt, "x").lower()
            in (official.lower().replace("-lite", ""),)
        )
        url = META + official
    else:
        url = args.get("url", "")
    expected = args.get("expected", "")
    if url:
        transfer.endpoint(url)
    if args.get("binary") is not None:
        raw = args["binary"]
    elif args.get("blob"):
        raw = unpack(args["blob"])
    else:
        require(url and args.get("confirmFetch") is True, "未批准外发")
        if official:
            code, _, response = transfer.request(
                url + ".sha256sum", 4096, release=True
            )
            require(code == 200)
            expected = response.decode().split()[0].lower()
            require(re.fullmatch("[0-9a-f]{64}", expected))
        code, _, raw = transfer.request(url, MAX_DATA, release=bool(official))
        require(code == 200)
    require(0 < len(raw) <= MAX_DATA)
    digest = hashlib.sha256(raw).hexdigest()
    require(not expected or digest == expected.lower(), "地理库摘要不符")
    key = "GEOSITE" if fmt == "geosite" else "GEOIP"
    classes = []
    if existing:
        require(
            existing["format"] == fmt and existing.get("url") == url,
            "更换来源需要单独审批",
        )
    if fmt == "mrs":
        require(url and behavior in ("domain", "ipcidr"))
        require(raw[:4] == bytes.fromhex("28b52ffd"), "缺少 MRS 压缩帧")
        key = "MRS-" + hashlib.sha256(url.encode()).hexdigest()[:20]
    elif fmt == "mmdb":
        require(b"\xab\xcd\xefMaxMind.com" in raw[-131072:], "MMDB 元数据无效")
    else:
        classes = sorted(categories(raw))
    interval = args.get("interval", 0)
    require(
        type(interval) is int
        and (not interval or (interval >= 3600 and url and interval <= 604800))
    )
    require(len(catalog) < 18 or key in catalog)
    record = {
        "id": key,
        "format": fmt,
        "digest": digest,
        "bytes": len(raw),
        "license": str(args.get("license", "仅本机使用"))[:96],
        "url": url,
        "behavior": behavior,
        "interval": interval,
        "expected": args.get("expected", ""),
        "official": official,
        "categories": classes,
        "upstreamHash": bool(expected),
        "leaf": LEAVES.get(fmt, digest + ".mrs"),
    }
    if fmt == "mrs":
        require(
            not any(
                v.get("url") == url and k != key for k, v in catalog.items()
            )
        )
    if args.get("public"):
        require(
            official
            and not args.get("blob")
            and args.get("binary") is None
            and args.get("redistributable") is True
            and bool(args.get("license"))
            and bool(expected),
            "公开资源需核实许可与来源",
        )
        record.update(public=True, redistributable=True)
    catalog[key] = record
    require(
        sum(r["bytes"] for r in catalog.values()) <= 64 * MIB,
        "资源总量超过上限",
    )
    directory = vault.directory.parent / "objects"
    require(not directory.is_symlink())
    path = directory / (digest + ".enc")
    if not path.exists():
        size = len(raw) + 60 + 20 * ((len(raw) + CHUNK - 1) // CHUNK)
        with vault.budget.write(size + 4096):
            directory.mkdir(mode=0o700, exist_ok=True)
            _seal(vault, path, raw)
    content(vault, record)


def inventory(state: dict) -> list[dict]:
    """Returns a safe catalog without URLs, credentials or absolute paths."""
    return [
        {
            **{
                k: item[k]
                for k in (
                    "id",
                    "format",
                    "digest",
                    "bytes",
                    "interval",
                    "license",
                    "upstreamHash",
                )
            },
            "categories": len(item["categories"]),
            "public": bool(item.get("public")),
            "host": transfer.endpoint(item["url"])[0]
            if item.get("url")
            else None,
        }
        for item in state.get("geo", {}).values()
    ]


def collect(vault: object, extra: dict | None = None) -> None:
    """Collects only unreferenced content-addressed encrypted blobs."""
    directory = vault.directory.parent / "objects"
    if not directory.exists() or directory.is_symlink():
        return
    keep = {v["digest"] for v in (extra or {}).get("geo", {}).values()}
    for revision in vault.directory.glob("*.enc"):
        if revision.stem.isdecimal():
            doc = vault._read(int(revision.stem))
            keep.update(v["digest"] for v in doc.get("geo", {}).values())
    for path in directory.glob("*.enc"):
        if (
            re.fullmatch("[a-f0-9]{64}", path.stem)
            and path.stem not in keep
            and not path.is_symlink()
        ):
            path.unlink()
    vault.budget.refresh(force=True)


def bind(doc: dict, catalog: dict) -> None:
    """Verifies logical rule and DNS references before running the isolated core."""
    for key, value in doc.get("rule-providers", {}).items():
        if value.get("format") != "mrs":
            continue
        matches = [
            i
            for i in catalog.values()
            if i["format"] == "mrs"
            and i["url"] == value.get("url")
            and i["behavior"] == value.get("behavior")
        ]
        require(
            value.get("type") == "http" and len(matches) == 1,
            "请先批准对应类型的 MRS",
        )
        doc["rule-providers"][key] = {
            "type": "file",
            "format": "mrs",
            "behavior": matches[0]["behavior"],
            "path": "./" + matches[0]["leaf"],
        }
    texts = [
        *doc.get("rules", []),
        *(v for rr in doc.get("sub-rules", {}).values() for v in rr),
    ]
    texts.extend(doc.get("dns", {}).get("nameserver-policy", {}))
    texts.extend(doc.get("dns", {}).get("fake-ip-filter", []))
    for row in texts:
        require(isinstance(row, str))
        for kind, category in re.findall(
            r"(?:^|\()(GEOIP|GEOSITE)[:,]([^,()@]+)", row, re.IGNORECASE
        ):
            resource = catalog.get(kind.upper())
            require(resource, "缺少地理库")
            if resource["format"] != "mmdb":
                require(
                    category.strip().upper() in resource["categories"],
                    "当前地理库缺少所需分类",
                )
