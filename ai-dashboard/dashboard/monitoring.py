"""Bounded, typed projections of upstream reports and change effects."""

from __future__ import annotations

import json
import re
from datetime import datetime, timezone

from . import rules


def export_spec(value: dict) -> str:
    """Validate an existing billing export. Never accept SQL or a URL."""
    project = r"[a-z][a-z0-9-]{4,28}[a-z0-9]"
    table = (
        project + r"\.[A-Za-z0-9_]{1,1024}\.gcp_billing_export_"
        r"(resource_)?v1_[A-Z0-9]{6}[-_][A-Z0-9]{6}[-_][A-Z0-9]{6}"
    )
    patterns = dict(
        project=project,
        queryProject=project,
        table=table,
        location=r"[a-zA-Z][a-zA-Z0-9-]{0,62}",
        serviceId=r"[A-Z0-9]{4}-[A-Z0-9]{4}-[A-Z0-9]{4}",
    )
    rules.require(
        type(value) is dict and set(value) == set(patterns) | {"maxBytes"},
        "请完整设置查账项目、表和扫描上限",
    )
    for key, pattern in patterns.items():
        rules.text(value[key], re.compile(pattern))
    rules.number(value["maxBytes"], 1, 1 << 40)
    return json.dumps(value, separators=(",", ":"), sort_keys=True)


def _key(row):
    return tuple(
        row.get(k) for k in ("source", "model", "unit", "period", "bucket")
    )


def merge_windows(
    state: dict, entry: str, rows: list, source: str, model: str, ordinal: int
) -> None:
    """A slow old stream cannot rewind a newer window, even in one second."""
    windows = state.setdefault("windows", {})
    merged = {_key(w): w for w in windows.get(entry, [])}
    for item in rows:
        window = item | dict(
            source=source, model=item.get("model", model), ordinal=ordinal
        )
        key = _key(window)
        old = merged.get(key, {})
        if (window.get("observed", 0), ordinal) >= (
            old.get("observed", 0),
            old.get("ordinal", 0),
        ):
            merged[key] = window
    windows[entry] = sorted(
        merged.values(), key=lambda w: w.get("observed", 0), reverse=True
    )[:32]


def windows(state: dict, entry: dict, now: float, valid: bool) -> list:
    """Present each window without inferring recovery or combining units."""
    view = []
    for win in state.get("windows", {}).get(entry["id"], []):
        reset = win.get("reset")
        waiting = valid and reset is not None and reset <= now
        stale = (
            not valid
            or win.get("failed", False)
            or win.get("observed", 0) > now + 2
            or waiting
            or now - win.get("observed", 0) > entry["period"]
        )
        left, limit = win.get("remaining"), win.get("limit")
        percent = win.get("usedPercent")
        if left is not None and limit and 0 <= left <= limit:
            percent = 100 * (limit - left) / limit
        view.append(
            win
            | dict(
                waiting=waiting,
                clockInvalid=not valid,
                stale=stale,
                resetIn=int(max(0, reset - now)) if valid and reset else None,
                usedPercent=percent,
                warning=not stale
                and percent is not None
                and percent >= entry["warn"],
                exhausted=not stale and (left == 0 or percent == 100),
            )
        )
    return view


def projected(report: dict, period: int, now: float, valid: bool) -> dict:
    """Invalidate a prior period at UTC rollover even inside the poll period."""

    def boundary(stamp, width):
        day = datetime.fromtimestamp(stamp, timezone.utc)
        if width == "week":
            return day.isocalendar()[:2]
        if width == "month":
            return day.year, day.month
        return day.date()

    result = report.copy()
    for key, item in report.items():
        if not isinstance(item, dict):
            continue
        success = item.get("success", 0)
        width = item.get("period") or ("month" if key == "invoices" else None)
        stale = (
            not valid
            or bool(item.get("error"))
            or bool(item.get("skipped"))
            or not success
            or now - success > period
            or bool(
                width
                and boundary(
                    item.get("start", success)
                    if key != "invoices"
                    else success,
                    width,
                )
                != boundary(now, width)
            )
        )
        result[key] = item | {"stale": stale}
    if report:
        result["stale"] = (
            not valid
            or bool(report.get("error"))
            or now - (report.get("success") or 0) > period
            or any(
                v.get("stale") for v in result.values() if isinstance(v, dict)
            )
        )
    return result


def impact(cfg: dict, command: dict) -> list[str]:
    """Compute safe, device-side change effects, never copying secret fields."""
    op = command["op"]
    name = command.get("name", "")
    lines = []
    if op in ("account", "deleteAccount", "verifyBilling"):
        old = cfg["accounts"].get(name, {})
        creating = op == "account" and not command.get("ref")
        if creating:
            old = {}
        target = command.get("target", old.get("target"))
        lines.append(
            "账号 " + rules.text(name) + " · " + rules.PROVIDERS[target]
        )
        related = [
            n
            for n, g in cfg["groups"].items()
            if not creating and name in g["members"]
        ]
        if related:
            lines.append("涉及路由 " + "、".join(related))
            for key in related:
                group = cfg["groups"][key]
                if op == "deleteAccount" or command.get("enabled") is False:
                    candidates = (
                        group["members"]
                        if group["auto"]
                        else [group["selected"]]
                    )
                    if not any(
                        alias != name and cfg["accounts"][alias]["enabled"]
                        for alias in candidates
                    ):
                        lines.append(key + " 将无可用目标")
        if op == "account" and target in rules.PROVIDERS:
            if old.get("models") and (
                command.get("call") or command.get("billing")
            ):
                lines.append(
                    "凭据变更影响本账号全部模型 " + str(len(old["models"]))
                )
            for key, label in (
                ("newName", "别名"),
                ("model", "模型"),
                ("scope", "额度范围"),
                ("enabled", "启用"),
                ("monitor", "监控"),
                ("period", "刷新秒数"),
                ("multiPeriod", "周月报告"),
                ("budget", "预算"),
                ("warn", "提醒线"),
            ):
                old_value = name if key == "newName" else old.get(key)
                if key in command and old_value != command[key]:
                    lines.append(f"{label} {old_value} → {command[key]}")
            for k, label in (
                ("call", "调用"),
                ("billing", "查账"),
                ("project", "项目"),
                ("identityRef", "订阅"),
            ):
                if command.get(k):
                    lines.append(label + "授权将更新")
                elif command.get("clear" + k.capitalize()):
                    lines.append(label + "授权将清除")
            if command.get("exportBilling"):
                export_spec(command["exportBilling"])
                lines.append(
                    "独立查账可能计费，每次最多 "
                    + str(command["exportBilling"]["maxBytes"])
                    + " B"
                )
        elif op == "deleteAccount":
            lines.append("仅移除本机登记，保留历史，厂商撤销需另行确认")
    elif op in ("group", "deleteGroup"):
        lines.append(
            "路由 " + rules.text(name, rules.MODEL) + "，仅影响后续请求"
        )
        if op == "group":
            old = cfg["groups"].get(name, {})
            lines.append("原顺序 " + " → ".join(old.get("members", [])))
            for alias in command["members"]:
                a = cfg["accounts"][alias]
                selected = command.get("bindings", {}).get(
                    a.get("id", a.get("ref"))
                )
                if selected:
                    a = next(
                        (m for m in a["models"] if m["ref"] == selected), None
                    )
                    rules.require(a, "模型绑定已变化")
                lines.append(
                    f"{alias} → {rules.PROVIDERS[a['target']]} / {a['model']}"
                )
            lines.append(
                "自动按序选择"
                if command.get("auto")
                else "手动锁定 "
                + command.get("selected", command["members"][0])
            )
            for k, label in (
                ("inputPriceMicros", "输入微美元/百万Token"),
                ("outputPriceMicros", "输出微美元/百万Token"),
                ("monthCents", "月预算美分"),
            ):
                lines.append(f"{label} {old.get(k, 0)} → {command.get(k, 0)}")
        else:
            lines.append("移除模型入口，保留未核账目")
    elif op == "runtime":
        for k, label in (
            ("externalEnabled", "内网授权"),
            ("historyEnabled", "统计留存"),
            ("autoStartEnabled", "自启"),
            ("backgroundEnabled", "后台"),
            ("priceAutoUpdate", "定期更新"),
            ("priceUpdateHours", "更新周期"),
        ):
            if k in command:
                lines.append(f"{label} {cfg[k]} → {command[k]}")
    elif op == "unbind":
        count = sum(g["role"] == "admin" for g in cfg["grants"].values())
        lines.append(f"撤销 {count} 个管理授权及待确认操作")
        lines.append("保留调用和统计授权，重新绑定后可远程修改")
    elif op == "grant":
        lines.append(
            "签发 "
            + rules.text(name)
            + " · "
            + command["role"]
            + " · "
            + "、".join(command.get("groups", []))
        )
        if command.get("accountTotals"):
            lines.append("允许跨组汇总")
        if command.get("officialReadings"):
            lines.append("允许共享官方读数")
    elif op in ("revoke", "rotateGrant"):
        grant = cfg["grants"][command["ref"]]
        label = "立即撤销 " if op == "revoke" else "轮换访问凭据 "
        lines.append(label + grant["name"] + " · " + grant["role"])
        lines.append("、".join(grant["groups"]) or "全部业务管理")
        if op == "rotateGrant":
            lines.append("旧凭据立即失效，原授权范围及到期时间不变")
    elif op == "reconcile":
        lines.append(
            f"核账 {command['period']} · {command['unknownMicros']}"
            f" → {command['actualMicros']} 微美元"
        )
    elif op == "linkForget":
        lines.append(
            "仅删除设备授权登记 " + rules.text(name) + "，上游撤销需单独核实"
        )
    elif op.startswith("link"):
        lines.append("订阅授权 " + rules.text(name) + " · " + op)
    else:
        lines.append(
            {
                "stop": "停止新调用并结束在途连接，保留配置和审计",
                "clearLogs": "仅删除本应用日志，保留审计",
                "clearHistory": "删除统计历史，保留预算和待核账目",
                "webport": "首选端口将于下次启动生效",
                "importPrices": "按摘要导入并暂停自动更新",
                "rollbackPrices": "回退价格并暂停自动更新",
                "updatePrices": "更新官方价目，影响后续预占",
                "enroll": "生成一次性验证器绑定材料",
                "bind": "验证并绑定动态码",
            }.get(op, "复核本次变更")
        )
    return lines


def budget(settings: dict, totals: dict) -> dict:
    """Project cumulative estimates separately from monthly spend admission."""
    cap, warn = settings.get("budget", 0), settings.get("warn", 80)
    value = totals.get("estimatedUsd")
    count = totals.get("requests", 0)
    priced = totals.get("priced", 0)
    percent = value * 100 / cap if cap and value is not None else None
    return dict(
        limitUsd=cap,
        usedUsd=value,
        warn=warn,
        percent=percent,
        remainingUsd=max(0, cap - value) if percent is not None else None,
        priced=priced,
        requests=count,
        unpriced=max(0, count - priced),
        status=(
            "off"
            if not cap
            else "unknown"
            if percent is None
            else "exceeded"
            if percent >= 100
            else "warning"
            if percent >= warn
            else "ok"
        ),
    )


def suppliers(board, accounts: dict) -> dict:
    """Aggregate local counters and show independent report scopes once."""
    result = {}
    reports = {}
    for name, a in accounts.items():
        vendor = a["provider"]
        row = result.setdefault(
            vendor,
            dict(
                accounts=0,
                available=0,
                disabled=0,
                cooling=0,
                abnormal=0,
                models=0,
                distinct=set(),
                usage={},
                bills=[],
                manual=0,
                automatic=0,
                recovered=0,
            ),
        )
        row["accounts"] += 1
        row["models"] += len(a["models"])
        row["distinct"].update(m["model"] for m in a["models"])
        h = a["health"]
        status = (
            "disabled"
            if not a["enabled"]
            else "abnormal"
            if h.get("blocked") or h.get("billing")
            else "cooling"
            if h.get("until", 0) > board.clock()
            else "available"
            if a["callable"] and any(m["enabled"] for m in a["models"])
            else "abnormal"
        )
        row[status] += 1
        a["availability"] = status
        for k, v in a["usage"].items():
            if type(v) in (float, int):
                row["usage"][k] = row["usage"].get(k, 0) + v
        # Organization-wide and project reports may overlap. Show them
        # separately. Never add account totals to an official bill.
        origin = board.config["accounts"][name]
        for k, item in a["reading"].items():
            if not isinstance(item, dict) or item.get("stale"):
                continue
            if not k.startswith(("cost", "export", "invoices")):
                continue
            report = (
                vendor,
                board.report_scopes.get(origin["id"]),
                k,
                item.get("start"),
                item.get("currency"),
            )
            end = item.get("end", 0)
            if report in reports and reports[report].get("end", 0) >= end:
                continue
            reports[report] = dict(
                name=name,
                period=item.get("period") or "previousMonth",
                currency=item.get("currency", "USD"),
                value=item.get("usd", item.get("paidUsd", item.get("cost"))),
                credits=item.get("credits"),
                end=end,
            )
    for key, bill in reports.items():
        result[key[0]]["bills"].append(bill)
    for row in result.values():
        row["distinct"] = len(row["distinct"])
    vendors = {v["ref"]: v["provider"] for v in accounts.values()}
    for event in board.state["switches"]:
        vendor = vendors.get(event.get("actual"))
        if vendor in result and event.get("reason") != "manual":
            kind = (
                "recovered" if event["reason"] == "preferred" else "automatic"
            )
            result[vendor][kind] += 1
    for item in board.audit:
        vendor = vendors.get(item.get("toRef"))
        if vendor in result and item["result"] == "ok":
            result[vendor]["manual"] += 1
    return result


def subscription_result(
    state: dict,
    subject: str,
    model: str,
    rows: list,
    order: int,
    now: int,
    period: int,
) -> None:
    """Retain exhausted buckets independently of the 32 displayed windows."""
    import hashlib

    key = subject + "/" + model
    scopes = state.setdefault("subscriptionState", {})
    result = scopes.get(key, {})
    if result.get("order", 0) > order:
        return
    blocked = result.get("blocked", {}).copy()
    for win in rows:
        bucket = hashlib.sha256(
            json.dumps(
                [win.get(k) for k in ("period", "unit", "bucket")]
            ).encode()
        ).hexdigest()[:24]
        stamp = win["observed"]
        if (stamp, order) <= tuple(blocked.get(bucket, (-1, -1))):
            continue
        if win.get("remaining") == 0 or win.get("usedPercent") == 100:
            blocked[bucket] = [stamp, order]
        elif (
            0 <= now - stamp <= period
            and win.get("reset", now + 1) > now
            and (
                win.get("remaining", 0) > 0 or win.get("usedPercent", 100) < 100
            )
        ):
            blocked.pop(bucket, None)
    scopes[key] = dict(order=order, failed=not rows, blocked=blocked)
