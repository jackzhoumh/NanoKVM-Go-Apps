"""Persistent, device-private evidence for shared upstream restrictions."""

from __future__ import annotations

import hmac
import json
import math
import secrets

from . import identity, rules

BILLING = ("billingUnknown", "exhausted", "spendLimit")


def _digest(board, *parts):
    value = json.dumps(parts, separators=(",", ":")).encode()
    return hmac.digest(board.key, b"scope-v4:" + value, "sha256").hex()[:32]


def keys(board, a: dict) -> list[str]:
    """Create typed opaque keys. A report credential is never a call key."""
    vendor = rules.VENDORS[a["target"]]
    ref = a["id"]
    if a.get("identityRef"):
        subject = identity.subject(board.config, a["identityRef"])
        if subject.get("access"):
            board.call_keys[ref] = _digest(
                board, vendor, "subscriptionCall", subject["access"]
            )
        return [_digest(board, vendor, "subscription", subject["subject"])]
    out = [_digest(board, vendor, "scope", a["scope"])]
    if a.get("billing"):
        scope = "project" if a.get("project") else "billing"
        label = board.open_field(a[scope], ref + scope)
        if a.get("exportBilling"):
            spec = json.loads(
                board.open_field(a["exportBilling"], ref + "exportBilling")
            )
            label = [spec[k] for k in ("project", "serviceId", "table")]
        board.report_scopes[ref] = _digest(board, vendor, "report", label)
    for k in ("call", "project"):
        if a.get(k):
            value = board.open_field(a[k], ref + k)
            out.append(_digest(board, vendor, k, value))
            if k == "call":
                board.call_keys[ref] = out[-1]
    return out


def _partition(edges):
    parent = {}

    def root(key):
        while parent.setdefault(key, key) != key:
            parent[key] = parent[parent[key]]
            key = parent[key]
        return key

    for group in edges:
        for key in group[1:]:
            parent[root(key)] = root(group[0])
    groups = {}
    for edge in edges:
        groups.setdefault(root(edge[0]), set()).update(edge)
    parts = [tuple(sorted(g)) for g in groups.values()]
    return {k: group for group in parts for k in group}


def rebuild(board, state: dict, *, config=False) -> dict:
    """Join live aliases and still-active evidence, including retired keys."""
    if config:
        board.report_scopes = {}
        board.call_keys = {}
        board.scope_keys = {
            a["id"]: keys(board, a) for a in board.config["accounts"].values()
        }
    now = board.clock()
    holds = [
        h
        for h in state.get("scopeHolds", [])
        if h.get("billing") or h.get("until", 0) > now
    ]
    # Old per-account billing and 429 flags become independently recoverable.
    if "scopeHolds" not in state:
        for ref, previous in state["health"].items():
            if ref not in board.scope_keys:
                continue
            h = previous.copy()
            until = h.get("until", 0) if h.get("reason") == "limit" else 0
            if not (h.get("billing") or until):
                continue
            hold = dict(keys=board.scope_keys[ref], id=secrets.token_hex(8))
            if h.pop("billing", None):
                hold["billing"] = h.get("reason") or "billingUnknown"
            if until:
                hold["until"] = h.pop("until")
            holds.append(hold)
            if not h.get("blocked") and not h.get("until"):
                h = {}
            state["health"][ref] = h
    parts = _partition(
        list(board.scope_keys.values()) + [h["keys"] for h in holds]
    )
    merged = {}
    for h in holds:
        group = parts[h["keys"][0]]
        row = merged.setdefault(group, dict(keys=list(group), id=h["id"]))
        if h.get("billing"):
            row.update(billing=h["billing"], id=h["id"])
        if h.get("until", 0) > now:
            if h["until"] > row.get("until", 0):
                row["id"] = h["id"]
            row["until"] = max(h["until"], row.get("until", 0))
    state["scopeHolds"] = list(merged.values())
    return {ref: parts[ks[0]] for ref, ks in board.scope_keys.items()}


def record(board, tokens: list, result: dict, now: float) -> None:
    """Apply actual refusals to the evidence pinned at request admission."""
    status = result.get("status")
    reason = result.get("reason")
    if not tokens:
        return
    hold = dict(keys=list(tokens), id=secrets.token_hex(8))
    if status == 402 or reason in BILLING:
        hold["billing"] = reason if reason in BILLING else "billingUnknown"
    elif status == 429:
        hold["until"] = math.ceil(now + max(1, result.get("retryAfter", 60)))
    else:
        return
    board.state["scopeHolds"] = [*board.state.get("scopeHolds", []), hold]
    board.scopes = rebuild(board, board.state)


def health(board, ref: str, now: float) -> dict:
    """Project effective restrictions without exposing the private keys."""
    row = board.state["health"].get(ref, {}).copy()
    denied = board.state.get("deniedCredentials", {}).get(
        board.call_keys.get(ref)
    )
    if denied:
        row.update(
            blocked=True,
            permission=denied == 403,
            reason="permission" if denied == 403 else "credential",
        )
    group = board.scopes.get(ref)
    if not group:
        return row
    for h in board.state.get("scopeHolds", []):
        if h["keys"][0] != group[0]:
            continue
        if h.get("until", 0) > now:
            row["until"] = max(h["until"], row.get("until", 0))
            if not row.get("blocked"):
                row["reason"] = "limit"
        if h.get("billing"):
            row.update(
                billing=True, reason=h["billing"], billingRevision=h["id"]
            )
        break
    return row


def review(board, cmd: dict, *, commit=False) -> list[str]:
    """Verify an entire connected component, retaining independent limits."""
    selected = board.config["accounts"][cmd["name"]]
    ref = selected["id"]
    rules.require(
        cmd.get("ref") == ref and cmd.get("verified") is True,
        "需先核对官方账单",
    )
    scope = board.scopes[ref]
    current = health(board, ref, board.clock())
    if not current.get("billing") or (
        current["billingRevision"] != cmd.get("billingRevision")
    ):
        raise rules.Conflict("计费限制已变化，请重新核对")
    names = sorted(
        n
        for n, a in board.config["accounts"].items()
        if board.scopes[a["id"]] == scope
    )
    routes = [
        n
        for n, g in board.config["groups"].items()
        if set(g["members"]).intersection(names)
    ]
    lines = [
        "整组解除计费暂停 " + str(len(names)) + " 个账号",
        rules.VENDORS[selected["target"]] + " / " + current["reason"],
    ]
    for n in names:
        a = board.config["accounts"][n]
        h = health(board, a["id"], board.clock())
        flags = []
        if not a["enabled"]:
            flags.append("停用")
        if h.get("blocked"):
            flags.append("授权冻结")
        if h.get("until", 0) > board.clock():
            flags.append("冷却中")
        lines.append(n + " / " + a["scope"] + " " + " ".join(flags))
    lines += [
        "影响路由 " + ("、".join(routes) or "无"),
        "保留认证、冷却、订阅耗尽及预算限制",
    ]
    if commit:
        holds = []
        for hold in board.state["scopeHolds"]:
            h = hold.copy()
            if h["keys"][0] == scope[0]:
                h.pop("billing", None)
            holds.append(h)
        state = board.state | {"scopeHolds": holds}
        scopes = rebuild(board, state)
        board._save("status.json", state)
        board.state, board.scopes = state, scopes
    return lines
