"""Approved, private subscription resources. Never follows embedded URLs."""

import hashlib
import secrets

from . import transfer
from .codec import MIB, encode, mapping, require, subscription


def summary(resource: dict) -> dict:
    """Shows only a public host and checksum of explicitly approved data."""
    return {
        "id": resource["id"],
        "kind": resource["kind"],
        "host": transfer.endpoint(resource["url"])[0],
        "bytes": len(resource["body"].encode()),
        "digest": hashlib.sha256(resource["body"].encode()).hexdigest(),
    }


def refresh(state: dict, args: dict) -> None:
    """Fetches one explicitly approved collection or validates local content."""
    catalog = state.setdefault("resources", [])
    item = next((r for r in catalog if r["id"] == args.get("resourceId")), None)
    if args.get("remove"):
        require(item)
        catalog.remove(item)
        return
    if item is None:
        require(not args.get("resourceId") and len(catalog) < 12)
        kind = args["resourceKind"]
        require(kind in ("proxies", "yaml", "text"))
        transfer.endpoint(args["url"])
        require(not any(r["url"] == args["url"] for r in catalog), "集合已存在")
        item = {"id": secrets.token_hex(6), "kind": kind, "url": args["url"]}
        catalog.append(item)
    if args.get("body"):
        item["body"] = args["body"]
        item.pop("etag", None)
    else:
        require(args.get("confirmFetch") is True, "尚未授权下载")
        transfer.fetch(item)
    interval = args.get("interval", item.get("interval", 0))
    require(
        type(interval) is int and (interval == 0 or 900 <= interval <= 604800)
    )
    item["interval"] = interval
    require(
        len(item["body"].encode()) <= MIB and len(encode(catalog)) <= 2 * MIB,
        "集合过大",
    )
    _read(item)


def _read(item):
    body = item["body"]
    if item["kind"] == "text":
        rows = [
            s.strip()
            for s in body.splitlines()
            if s.strip() and not s.lstrip().startswith(("#", "//"))
        ]
    elif item["kind"] == "yaml":
        rows = mapping(body)["payload"]
    else:
        rows = subscription(body)["proxies"]
        require(rows and type(rows) is list and len(rows) <= 4096)
        return rows
    require(
        type(rows) is list
        and 0 < len(rows) <= 20000
        and all(
            type(r) is str and len(r) <= 4096 and r.isprintable() for r in rows
        ),
        "无效规则集",
    )
    return rows


def _payload(provider, approved, kind):
    if provider["type"] == "inline":
        require(set(provider) <= {"type", "behavior", "payload", "format"})
        return provider["payload"]
    require(
        provider["type"] == "http"
        and set(provider)
        <= {
            "type",
            "url",
            "path",
            "behavior",
            "format",
            "interval",
            "health-check",
        },
        "集合参数未经审查",
    )
    remote = next(
        (
            r
            for r in approved
            if r["url"] == provider["url"] and r["kind"] == kind
        ),
        None,
    )
    require(remote, "请先在资源管理中按原地址批准集合")
    return _read(remote)


def localize(doc: dict, approved: list, notices: list) -> None:
    """Expands local providers before source scoping, leaving no remote paths."""
    for name, ref in doc.get("rule-providers", {}).items():
        fmt = ref.get("format", "yaml")
        if fmt == "mrs" and ref.get("type") == "file":
            continue
        require(fmt in ("text", "yaml"), "不支持此规则格式")
        payload = _payload(ref, approved, fmt)
        doc["rule-providers"][name] = {
            "type": "inline",
            "behavior": ref["behavior"],
            "payload": payload,
        }
        if ref["type"] == "http":
            notices.append("规则集已本地化，原路径及定时下载已禁用")
    members = {}
    for name, ref in doc.pop("proxy-providers", {}).items():
        require(type(name) is str and len(name) <= 128)
        nodes = _payload(ref, approved, "proxies")
        require(type(nodes) is list and nodes)
        members[name] = []
        for node in nodes:
            label = name + " / " + node["name"]
            doc.setdefault("proxies", []).append({**node, "name": label})
            members[name].append(label)
        notices.append("代理集合已本地化，原健康检查和更新已禁用")
    for group in doc.get("proxy-groups", []):
        for name in group.pop("use", []):
            require(name in members, "未找到本来源的代理集合")
            group.setdefault("proxies", []).extend(members[name])
        if group.pop("include-all-proxies", False):
            group["proxies"] = list(
                dict.fromkeys(
                    group.get("proxies", [])
                    + [n["name"] for n in doc.get("proxies", [])]
                )
            )
