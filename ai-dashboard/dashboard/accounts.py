"""Model bindings and transactional changes to authorized routing groups."""

from __future__ import annotations

import secrets

from . import identity, quota_scope, rules
from .rules import require

MODEL_ACTIONS = ("addModel", "updateModel", "removeModel")
REASONS = {
    "vendor": "供应商或账号类型不同",
    "model": "目标缺少相同接口及模型",
    "binding": "目标已绑定其他模型",
    "full": "路由成员已满",
    "disabled": "账号或模型停用",
    "permission": "授权不足",
    "credential": "调用凭据不可用",
    "limit": "限流冷却中",
    "billingUnknown": "计费暂停",
    "exhausted": "额度耗尽",
    "spendLimit": "支出上限",
    "budget": "月预算不足",
    "price": "超过单价上限",
    "unknownPrice": "缺少价格",
    "unapproved": "尚未批准预算",
    "clock": "设备时间待同步",
    "busy": "状态待核对",
}


def locate(cfg: dict, ref: str) -> tuple[str, dict]:
    """Resolve only a live account reference, never its namesake."""
    for name, account in cfg["accounts"].items():
        if account["id"] == ref:
            return name, account
    raise rules.Conflict("账号已变化，请重新选择")


def binding(a: dict, ref: str) -> dict:
    """Return an ephemeral view of this account with its bound model."""
    for m in a["models"]:
        if m["ref"] == ref:
            return a | dict(
                target=m["target"],
                model=m["model"],
                modelRef=ref,
                enabled=a["enabled"] and m["enabled"],
            )
    raise rules.Conflict("路由模型已变化")


def member(cfg: dict, group: dict, name: str) -> dict:
    """Pin a route to a model independently of the account default."""
    a = cfg["accounts"][name]
    return binding(a, group["bindings"][a["id"]])


def set_default(a: dict, model: dict) -> None:
    """Keep single-model clients' target and model fields in sync."""
    a.update(
        defaultModelRef=model["ref"],
        target=model["target"],
        model=model["model"],
    )


def edit_model(cfg: dict, cmd: dict) -> list[str]:
    """Validate a model edit against all current routes before applying it."""
    name, a = locate(cfg, cmd["ref"])
    models = a["models"]
    op = cmd["op"]
    if op == "addModel":
        require(len(models) < 64, "模型数量已达上限")
        target = cmd.get("target", a["target"])
        model = rules.text(cmd["model"], rules.MODEL)
        require(
            rules.VENDORS.get(target) == rules.VENDORS[a["target"]],
            "只能添加同供应商模型",
        )
        require(
            not any(
                (m["target"], m["model"]) == (target, model) for m in models
            ),
            "模型已存在",
        )
        if a.get("identityRef"):
            item = identity.subject(cfg, a["identityRef"])
            require(
                item
                and item["status"] == "valid"
                and identity.TARGETS[item["provider"]] == target
                and model in item.get("models", []),
                "订阅未获该模型授权",
            )
        m = dict(
            ref=secrets.token_hex(8), target=target, model=model, enabled=True
        )
        models.append(m)
    else:
        m = next((x for x in models if x["ref"] == cmd["modelRef"]), None)
        require(m, "模型已变化")
    affected = [
        n
        for n, g in cfg["groups"].items()
        if g["bindings"].get(a["id"]) == m["ref"]
    ]
    if op == "removeModel":
        require(not affected, "请先解除模型的路由关联")
        require(
            len(models) > 1 or not (a.get("call") or a.get("identityRef")),
            "调用账号须保留一个模型",
        )
        models.remove(m)
        if a["defaultModelRef"] == m["ref"]:
            if models:
                set_default(a, models[0])
            else:
                a.update(defaultModelRef="", model="")
    else:
        if "enabled" in cmd:
            require(type(cmd["enabled"]) is bool)
            m["enabled"] = cmd["enabled"]
        if not a["defaultModelRef"] or cmd.get("default") is True:
            set_default(a, m)
    a["generation"] += 1
    action = dict(addModel="添加", removeModel="移除", updateModel="更新")[op]
    return [
        "账号 " + name,
        action + " " + rules.PROVIDERS[m["target"]] + " / " + m["model"],
        "启用 " + ("是" if m["enabled"] else "否"),
        "默认模型 " + (a["model"] or "无"),
        "涉及路由 " + ("、".join(affected) or "无"),
        "默认模型变化不会改写已绑定路由",
    ]


def _problem(board, group, src, dst, add, mode):
    if board.uncertain or board.config["clearingHistory"]:
        return "busy"
    if not board.time_valid():
        return "clock"
    if rules.VENDORS[src["target"]] != rules.VENDORS[dst["target"]] or (
        bool(src.get("identityRef")) != bool(dst.get("identityRef"))
    ):
        return "vendor"
    if not dst.get("modelRef"):
        return "model"
    if add and len(group["members"]) >= 32:
        return "full"
    if not add and group["bindings"][dst["id"]] != dst["modelRef"]:
        return "binding"
    if quota_scope.health(board, src["id"], board.clock()).get("permission"):
        return "permission"
    if dst.get("identityRef"):
        if not identity.permitted(
            board, dst, "switch"
        ) or not identity.permitted(board, src, "switch"):
            return "permission"
        if mode == "prefer":
            for alias in group["members"]:
                a = member(board.config, group, alias)
                if not identity.permitted(board, a, "switch"):
                    return "permission"
    _, problem = board._candidate(
        group | {"auto": mode == "prefer"}, dst, board.clock(), {}
    )
    return problem


def switches(board, cmd: dict) -> dict:
    """Preview every route whose configured target is the source account."""
    cfg = board.config
    if cmd.get("revision") != cfg["revision"]:
        raise rules.Conflict("配置已变化，请重新预览")
    source, _ = locate(cfg, cmd["fromRef"])
    target, new = locate(cfg, cmd["toRef"])
    mode = cmd["mode"]
    require(source != target and mode in ("lock", "prefer"))
    items = []
    for name, group in cfg["groups"].items():
        first = group["members"][0] if group["auto"] else group["selected"]
        if first != source:
            continue
        a = member(cfg, group, source)
        ref = next(
            (
                m["ref"]
                for m in new["models"]
                if (m["target"], m["model"]) == (a["target"], a["model"])
            ),
            None,
        )
        b = binding(new, ref) if ref else new
        add = target not in group["members"]
        problem = _problem(board, group, a, b, add, mode)
        items.append(
            dict(
                groupRef=group["id"],
                name=name,
                target=a["target"],
                model=a["model"],
                modelRef=ref,
                auto=group["auto"],
                needsApproval=add,
                eligible=not problem,
                reason=REASONS.get(problem, problem or ""),
                monthCents=group["monthCents"],
                inputPriceMicros=group["inputPriceMicros"],
                outputPriceMicros=group["outputPriceMicros"],
            )
        )
    return dict(
        revision=cfg["revision"],
        source=source,
        target=target,
        scope=new["scope"],
        mode=mode,
        items=items,
    )


def apply_switch(board, cfg: dict, cmd: dict) -> tuple[list[str], list[dict]]:
    """Apply the entire reviewed selection to a private configuration copy."""
    preview = switches(board, cmd)
    requested = cmd["groupRefs"]
    approved = cmd.get("addRefs", [])
    for refs in (requested, approved):
        require(
            type(refs) is list
            and len(refs) <= 64
            and all(isinstance(r, str) for r in refs)
            and len(refs) == len(set(refs))
        )
    require(requested and set(approved) <= set(requested), "请选择路由")
    rows = [r for r in preview["items"] if r["groupRef"] in requested]
    require(len(rows) == len(requested), "路由目标已变化，请重新预览")
    target = preview["target"]
    prefer = cmd["mode"] == "prefer"
    lines = [
        preview["source"] + " → " + target,
        "目标额度范围 " + preview["scope"],
        "设为首选并开启自动切换" if prefer else "手动锁定，不自动回退",
        "只影响后续新请求，原调用保持原归属",
    ]
    changes = []
    for row in rows:
        name, ref = row["name"], row["groupRef"]
        require(row["eligible"], name + " " + row["reason"])
        require(
            row["needsApproval"] == (ref in approved),
            "请单独确认新增成员 " + name,
        )
        group = cfg["groups"][name]
        lines.append(
            name + " / " + rules.PROVIDERS[row["target"]] + " / " + row["model"]
        )
        if row["needsApproval"]:
            lines.append("新增调用成员 " + target + "，现有组授权将可使用")
            group["members"].append(target)
            group["bindings"][cmd["toRef"]] = row["modelRef"]
        if prefer:
            group["members"].remove(target)
            group["members"].insert(0, target)
            lines.append("自动顺序 " + " → ".join(group["members"]))
        else:
            group["selected"] = target
        group["auto"] = prefer
        if not cfg["accounts"][target].get("identityRef"):
            lines.append(
                "月限美分 "
                + str(row["monthCents"])
                + " 单价微美元/百万 "
                + str(row["inputPriceMicros"])
                + " / "
                + str(row["outputPriceMicros"])
            )
        changes.append(
            dict(
                groupRef=ref,
                modelRef=row["modelRef"],
                added=row["needsApproval"],
            )
        )
    return lines, changes
