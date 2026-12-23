"""Bounded projections for local monitoring and remote API clients."""

import datetime
import hashlib
import http.client
import re
import time
from collections import Counter

from .codec import require


def rule_key(owner: str, rule: str) -> str:
    """Binds a disabled rule to its content and source across reordering."""
    return hashlib.sha256((owner + "\0" + rule).encode()).hexdigest()


def names_for(app: object, visible: bool = True) -> dict:
    """Maps scoped identifiers to disambiguated labels, never source IDs."""
    return {
        key: (row["name"] if visible else "节点")
        + " · "
        + hashlib.sha256(key.encode()).hexdigest()[:12]
        for key, row in app.policy["labels"].items()
    }


def parts(rule: str) -> tuple[str, str, str]:
    """Splits compiled rules without mistaking modifiers for targets."""
    fields = rule.split(",")
    while fields[-1] in ("src", "no-resolve"):
        fields.pop()
    return fields[0], ",".join(fields[1:-1]), fields[-1]


def _hits(app):
    if not app.live:
        return {}
    try:
        rows = app.ctrl.rules()
        active = app.policy["config"]["rules"]
        if len(rows) != len(active):
            return {}
        result = {}
        counts = Counter(active)
        for raw, row in zip(active, rows):
            kind, payload, target = parts(raw)
            if (
                counts[raw] != 1
                or row.get("proxy") != target
                or row.get("type", "").replace("-", "").lower()
                != kind.replace("-", "").lower()
                or row.get("payload", "") != payload
            ):
                continue
            result[raw] = {
                k: v
                for k, v in (row.get("extra") or {}).items()
                if k in ("hitCount", "missCount", "hitAt", "missAt")
            }
        return result
    except (
        OSError,
        ValueError,
        KeyError,
        TypeError,
        http.client.HTTPException,
    ):
        return {}


def rule_rows(app: object, names: dict, *, payload: bool, hits: bool):
    """Yields tagged rules in the full order, including disabled entries."""
    policy = app.policy
    keys = policy["ruleKeys"]
    counts = Counter(keys)
    disabled = set(app.state.get("disabledRules", []))
    stats = _hits(app) if hits else {}
    collection_ids = {
        key: f"规则集 {i}"
        for i, key in enumerate(policy["config"]["rule-providers"], 1)
    }
    for i, raw in enumerate(policy["allRules"]):
        kind, value, target = parts(raw)
        key = keys[i]
        if kind == "RULE-SET":
            value = collection_ids.get(value, "规则集")
        elif kind in ("AND", "OR", "NOT", "SUB-RULE"):
            value = re.sub(
                r"(RULE-SET,)([^,()]+)",
                lambda m: m[1] + collection_ids.get(m[2], "规则集"),
                value,
            )
        yield {
            "index": i,
            "type": kind,
            "payload": value if payload else "",
            "proxy": names.get(
                target,
                (
                    target
                    if target
                    in (
                        "DIRECT",
                        "REJECT",
                        "REJECT-DROP",
                        "PASS",
                        "COMPATIBLE",
                        "GLOBAL",
                    )
                    else "子规则"
                ),
            ),
            "size": -1,
            "canToggle": counts[key] == 1 and kind != "MATCH",
            "extra": {"disabled": key in disabled, **stats.get(raw, {})},
        }


def rule_page(app: object, query: dict) -> dict:
    """Returns a bounded, searchable administration page for one revision."""
    offset = query.get("offset", 0)
    term = query.get("search", "")
    state = query.get("filter", "all")
    require(type(offset) is int and 0 <= offset <= 20000)
    require(isinstance(term, str) and len(term) <= 160)
    require(state in ("all", "enabled", "disabled"))
    names = {k: v["name"] for k, v in app.policy["labels"].items()}
    sources = {s["sourceId"]: s["name"] for s in app.state["sources"]}
    total = 0
    rows = []
    for row in rule_rows(app, names, payload=True, hits=True):
        row["sourceId"] = app.policy["owners"][row["index"]]
        row["sourceName"] = sources.get(row["sourceId"], row["sourceId"])
        if state != "all" and row["extra"]["disabled"] != (state == "disabled"):
            continue
        if term and not any(
            term.casefold() in row[k].casefold()
            for k in ("type", "payload", "proxy", "sourceId", "sourceName")
        ):
            continue
        if offset <= total < offset + 100:
            rows.append(row)
        total += 1
    return {
        "rows": rows,
        "total": total,
        "revision": app.state["revision"],
        "collections": [
            f"规则集 {i} · " + item["behavior"]
            for i, item in enumerate(
                app.policy["config"]["rule-providers"].values(), 1
            )
        ],
    }


def comparison(
    current: dict, previous: dict, candidate: dict, policy: dict
) -> dict:
    """Compares review-safe values. Sensitive payloads stay on device."""

    def lines(state, compiled):
        root = compiled["config"]
        result = ["模式 " + state["mode"]]
        for side, access in sorted(state.get("scopes", {}).items()):
            result.append("接入 " + side + " · " + access.get("path", "off"))
            result.extend(
                f"{side} {kind} {port}"
                for kind, port in sorted(access.get("ports", {}).items())
            )
        result.append("可选加速 " + ", ".join(state.get("features", [])))
        result.append(
            "内核提醒间隔秒 " + str(state.get("updates", {}).get("reminderSeconds", 0))
        )
        result.append("批准的测速目标数 " + str(len(state.get("checks", []))))
        result.extend(
            "来源 "
            + s["name"]
            + " · "
            + str(s["revision"])
            + (" 启用" if s["enabled"] else " 停用")
            for s in state["sources"]
        )
        result.extend(
            "节点或组 " + v["name"] for v in compiled["labels"].values()
        )
        result.extend("DNS " + k for k in sorted(root.get("dns", {})))
        result.extend(
            "规则 "
            + parts(r)[0]
            + " · "
            + k[:12]
            + (" 停用" if k in state.get("disabledRules", []) else "")
            for k, r in zip(compiled["ruleKeys"][:500], compiled["allRules"])
        )
        return "\n".join(result)[:24000]

    return {
        "before": lines(current, previous),
        "after": lines(candidate, policy),
        "limited": any(
            len(p["ruleKeys"]) > 500 or len(p["labels"]) > 100
            for p in (previous, policy)
        ),
    }


def _proxies(app, names):
    proxies = {}
    groups = app.groups()
    delay = groups["delays"]
    for item in app.policy["config"]["proxies"]:
        key = item["name"]
        label = names[key]
        history = []
        if key in delay:
            history.append(
                {
                    "time": datetime.datetime.now(datetime.UTC).isoformat(),
                    "delay": delay[key]["delay"],
                }
            )
        proxies[label] = {
            "name": label,
            "type": item["type"],
            "udp": item.get("udp", False),
            "history": history,
            "extra": {},
            "alive": bool(history) or None,
        }
    for key in ("DIRECT", "REJECT", "REJECT-DROP", "PASS", "COMPATIBLE"):
        proxies[key] = {
            "name": key,
            "type": key.title(),
            "history": [],
            "extra": {},
        }
    for g in groups["items"]:
        title = names.get(g["id"], g["id"])
        kind = {
            "url-test": "URLTest",
            "fallback": "Fallback",
            "load-balance": "LoadBalance",
        }.get(g["kind"], "Selector")
        proxies[title] = {
            "name": title,
            "type": kind,
            "history": [],
            "extra": {},
            "all": [names.get(m, m) for m in g["members"]],
            "now": names.get(g["now"], g["now"] or ""),
        }
    return {"proxies": proxies}


def read(app: object, route: str, rights: tuple = ()) -> dict:
    """Returns the minimal external protocol projections."""
    if route == "configs":
        return {
            "mode": app.state["mode"],
            "mode-list": ["rule", "global", "direct"],
            "tun": {
                "enable": any(
                    s.get("path") == "tun" for s in app.scopes.values()
                )
            },
            "log-level": "info",
            "ipv6": bool(app.state.get("ipv6")),
        }
    if route == "version":
        return {
            "version": app.engine_version if app.live else "未运行",
            "meta": True,
        }
    names = names_for(app, "names" in rights)
    if route == "proxies":
        return _proxies(app, names)
    if route == "providers/rules":
        entries = {}
        if "providers" in rights:
            for i, v in enumerate(
                app.policy["config"]["rule-providers"].values(), 1
            ):
                title = f"规则集 {i}"
                entries[title] = {
                    "name": title,
                    "type": "Rule",
                    "behavior": v["behavior"],
                    "vehicleType": v["type"],
                    "ruleCount": len(v.get("payload", [])),
                }
        return {"providers": entries}
    if route == "providers/proxies":
        entries = {}
        if "providers" in rights:
            proxies = _proxies(app, names)["proxies"]
            for i, source in enumerate(app.state["sources"], 1):
                if not source["enabled"]:
                    continue
                members = [
                    proxies[names[k]]
                    for k, v in app.policy["labels"].items()
                    if v["sourceId"] == source["sourceId"]
                    and "all" not in proxies.get(names[k], {"all": []})
                ]
                if not members:
                    continue
                title = f"订阅 {i}"
                item = {
                    "name": title,
                    "type": "Proxy",
                    "vehicleType": "Inline",
                    "proxies": members,
                    "testUrl": "",
                }
                if "package" in rights:
                    summary = app._usage_view(source, app.state)
                    info = summary["usage"]
                    if {"upload", "download", "total"} <= info.keys():
                        item["subscriptionInfo"] = {
                            k.capitalize(): info[k]
                            for k in ("upload", "download", "total", "expire")
                            if k in info
                        }
                    if summary["usageAt"]:
                        item["updatedAt"] = datetime.datetime.fromtimestamp(
                            summary["usageAt"], datetime.UTC
                        ).isoformat()
                entries[title] = item
        return {"providers": entries}
    raise ValueError("未知面板视图")


def disconnect(app: object, ident: str) -> dict:
    """Checks single IDs against a current snapshot before disconnecting."""
    require(app.live and not app.fault and not app.trial, "请先启动代理内核")
    if ident != "all":
        require(
            isinstance(ident, str) and re.fullmatch("[0-9a-fA-F-]{36}", ident)
        )
        raw = app.ctrl.connections("ijson" in app.state["features"])
        require(any(row["id"] == ident for row in raw["rows"]), "连接已变化")
    app.ctrl.disconnect(ident)
    return {"closed": True}


class Samples:
    """A single snapshot and delta baseline per manager, never persisted."""

    def __init__(self):
        self.last = None
        self.log_count = 0
        self.at = 0
        self.recent = None
        self.direct_last = None
        self.direct_result = {}

    def direct(self, app: object) -> dict:
        """Shares per-side direct deltas without mixing in Mihomo traffic."""
        sides = {
            key
            for key, item in app.scopes.items()
            if item.get("path") == "direct"
        }
        revision = app.state["revision"]
        now = time.monotonic()
        if not sides or app.fault:
            self.direct_last = None
            return dict.fromkeys(sides)
        old = {}
        if self.direct_last and self.direct_last[0] == revision:
            _, previous, old = self.direct_last
            if now - previous < 1:
                return self.direct_result
        try:
            counters = app.ops("direct-stats")
            require(set(counters) == sides)
            result = {}
            for side, row in counters.items():
                result[side] = {}
                for key in ("upload", "download"):
                    count = row[key]
                    before = old.get(side, {}).get(key)
                    rate = None
                    if before is not None and before <= count:
                        rate = round((count - before) / (now - previous))
                    result[side][key] = count
                    result[side][key + "PerSecond"] = rate
            self.direct_last = revision, now, counters
            self.direct_result = result
            return result
        except (KeyError, OSError, ValueError, TypeError):
            self.direct_last = None
            return dict.fromkeys(sides)

    def snapshot(self, app: object, rights: list) -> dict:
        """Returns a one-off snapshot without consuming stream events."""
        return Samples().packet(
            app,
            tuple(
                set(rights).intersection(
                    (
                        "sourceIP",
                        "destinationIP",
                        "sourcePort",
                        "destinationPort",
                        "host",
                        "rulePayload",
                    )
                )
            ),
            memory=False,
        )

    def packet(
        self, app: object, fields: tuple = (), *, memory=True, traffic=True
    ) -> dict:
        """Creates a redacted, bounded live dashboard update for all viewers."""
        report = {
            "revision": app.state["revision"],
            "traffic": None,
            "connections": None,
            "memory": None,
            "logs": [],
        }
        self.recent = None
        count = getattr(app.logs, "sequence", len(app.logs))
        start = max(0, len(app.logs) - (count - self.log_count))
        report["logs"] = [
            {"type": "info", "payload": s} for s in list(app.logs)[start:]
        ]
        self.log_count = count
        if not app.live or not (memory or traffic):
            self.last = None
            return report
        try:
            size = app.ops("stats").get("memoryKiB") if memory else None
            if size is not None:
                report["memory"] = {"inuse": size * 1024, "oslimit": 0}
        except (OSError, ValueError):
            pass
        if not traffic:
            self.last = None
            return report
        raw = app.ctrl.connections("ijson" in app.state["features"], fields)
        if raw.get("count") is None:
            self.last = None
            return report
        names = names_for(app) if raw["rows"] else {}
        rows = []
        for row in raw["rows"]:
            rows.append(
                {
                    "id": row.get("id", ""),
                    "metadata": {
                        "network": row.get("network", ""),
                        "type": row.get("inbound", ""),
                        "sourceIP": (
                            row.get("sourceIP", "")
                            if "sourceIP" in fields
                            else ""
                        ),
                        "destinationIP": (
                            row.get("destinationIP", "")
                            if "destinationIP" in fields
                            else ""
                        ),
                        "sourcePort": (
                            row.get("sourcePort", "")
                            if "sourcePort" in fields
                            else ""
                        ),
                        "destinationPort": (
                            row.get("destinationPort", "")
                            if "destinationPort" in fields
                            else ""
                        ),
                        "process": "",
                        "host": row.get("host", "") if "host" in fields else "",
                        "inboundName": row.get("inbound", ""),
                    },
                    "upload": row["upload"],
                    "download": row["download"],
                    "start": row.get("start"),
                    "rule": row["rule"],
                    "rulePayload": (
                        row.get("rulePayload", "")
                        if "rulePayload" in fields
                        else ""
                    ),
                    "chains": [
                        names.get(k, k)
                        for k in row.get("chains", [])
                        if k in names or k in ("DIRECT", "REJECT", "GLOBAL")
                    ],
                }
            )
        now = time.monotonic()
        up, down = raw.get("upload"), raw.get("download")
        report["connections"] = {
            "connections": rows,
            "uploadTotal": up,
            "downloadTotal": down,
            "limited": raw["limited"],
            "count": raw["count"],
        }
        if up is not None and down is not None:
            if self.last:
                start, u, d = self.last
                if now > start and up >= u and down >= d:
                    report["traffic"] = {
                        "up": round((up - u) / (now - start)),
                        "down": round((down - d) / (now - start)),
                    }
            self.last = now, up, down
        self.at, self.recent = now, report
        return report


def detail(app: object, ident: str) -> dict:
    """Returns only a requested live row to the paired administrator."""
    from . import core

    require(app.live and not app.fault and isinstance(ident, str))
    raw = app.ctrl.connections(
        "ijson" in app.state["features"], core.DETAIL_FIELDS
    )
    for row in raw["rows"]:
        if row["id"] == ident:
            return {k: row.get(k, "") for k in core.DETAIL_FIELDS}
    raise ValueError("连接已结束")


def local_packet(packet: dict, summary: bool) -> dict:
    """Drops details on the overview stream."""
    if not summary:
        return packet
    return dict(
        packet,
        logs=[],
        connections=(
            dict(packet["connections"], connections=[])
            if packet["connections"]
            else None
        ),
    )
