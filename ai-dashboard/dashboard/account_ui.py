"""Touchscreen supplier lists, model bindings and reviewed route switches."""

from shared import touch_ui

from . import rules


def alternatives(state: dict, name: str) -> list[str]:
    """Return same-provider accounts without crossing billing types."""
    a = state["accounts"][name]
    return [
        n
        for n, b in state["accounts"].items()
        if n != name
        and rules.VENDORS[b["target"]] == rules.VENDORS[a["target"]]
        and bool(a.get("identityRef")) == bool(b.get("identityRef"))
    ]


def budget_lines(a: dict) -> list[str]:
    """Explain the priced fraction and distinguish alerts from hard caps."""
    b = a.get("budgetSummary", {})
    if not b.get("limitUsd"):
        return ["累计预算提醒已关闭"]
    rows = [
        "累计预算 USD " + str(b["limitUsd"]),
        "提醒比例 " + str(b["warn"]) + "%",
    ]
    if b["percent"] is None:
        rows.append("预算使用比例未知")
    else:
        rows += [
            f"已用 {b['percent']:.2f}%",
            f"参考剩余 USD {b['remainingUsd']:.6g}",
        ]
    if b["status"] in ("warning", "exceeded"):
        rows.append(
            "预算提醒 "
            + ("已达上限" if b["status"] == "exceeded" else "已达提醒线")
        )
    rows += [
        f"已估价 {b['priced']} / {b['requests']}",
        f"未估价 {b['unpriced']} 次",
    ]
    return rows


def supplier_lines(state: dict, vendor: str) -> list[str]:
    """Present local observations separately from dated vendor statements."""
    r = state["providerSummary"][vendor]
    usage = r["usage"]
    lines = [
        vendor,
        f"可用 {r['available']} / {r['accounts']}",
        f"停用 {r['disabled']} 冷却 {r['cooling']} 异常 {r['abnormal']}",
        f"模型 {r['models']} 去重 {r['distinct']}",
        f"请求 {usage.get('requests', 0)} 成功 {usage.get('successes', 0)}",
        "本机估价 USD " + str(usage.get("estimatedUsd", "未知")),
    ]
    if usage.get("requests"):
        lines += [
            f"成功率 {usage['successes'] / usage['requests']:.1%}",
            f"已估价 {usage.get('priced', 0)} / {usage['requests']}",
        ]
    for k, title in (
        ("input", "输入"),
        ("output", "输出"),
        ("cacheRead", "缓存读"),
        ("cacheWrite", "缓存写"),
        ("reasoning", "推理"),
    ):
        lines.append(title + " " + str(usage.get(k, "未知")))
    lines += [
        "近期切换记录",
        f"手动 {r['manual']} 自动 {r['automatic']}",
        "首选恢复 " + str(r["recovered"]),
    ]
    for bill in r["bills"]:
        lines += [
            bill["name"] + " " + bill["period"],
            f"官方 {bill['value']} {bill['currency']}",
        ]
    return lines


class AccountViews:
    """Additional pages on the existing SDK navigation stack."""

    def show_lines(self, title: str, lines: list[str]) -> None:
        """Present paged details without retaining any credential."""
        self.detail_title = title
        self.details = lines
        self._push("details")

    def paint_accounts(self) -> bool:
        """Draw an account subpage and report whether it was handled."""
        s, v = self.status, self.view
        ctx = self.nav.current.state
        if v == "providers":
            self._menu(
                "供应商",
                [(n, "supplier:" + n) for n in s.get("providerSummary", {})],
            )
        elif v == "supplier":
            vendor = ctx["vendor"]
            self._menu(
                vendor,
                [("用量汇总", "supplierTotals"), ("添加账号", "supplierAdd")]
                + [
                    (a.get("alias", n), "account:" + n)
                    for n, a in s["accounts"].items()
                    if a.get("provider") == vendor
                ],
            )
        elif v == "modelList":
            buttons = [] if ctx.get("member") else [("添加模型", "newBinding")]
            for m in ctx["models"]:
                buttons.append(
                    (
                        ("*" if m["ref"] == ctx["default"] else "")
                        + m["model"],
                        "model:" + m["ref"],
                    )
                )
            self._menu(
                "选择路由模型" if ctx.get("member") else "模型管理", buttons
            )
        elif v == "modelView":
            m = ctx["model"]
            buttons = [("详情", "modelDetail")]
            if ctx.get("member"):
                buttons.append(("绑定路由", "bindModel"))
            else:
                buttons += [
                    ("设为默认", "defaultModel"),
                    ("停用" if m["enabled"] else "启用", "toggleModel"),
                    ("移除", "removeModel"),
                ]
            self._menu(m["model"], buttons)
        elif v == "bindMembers":
            self._menu(
                "为成员选模型",
                [(n, "bindFor:" + n) for n in self.draft["members"]],
            )
        elif v == "switchStart":
            self._menu(
                "选择目标账号",
                [
                    (n, "switchTo:" + n)
                    for n, a in s["accounts"].items()
                    if a["callable"]
                ],
            )
        elif v == "switchSelect":
            self._menu(
                "选择原账号" if ctx["target"] else "选择目标账号",
                [(n, "switchPeer:" + n) for n in ctx["peers"]],
            )
        elif v == "switchMode":
            self._menu(
                "切换方式",
                [("手动锁定", "mode:lock"), ("自动首选", "mode:prefer")],
            )
        elif v == "switchRows":
            rows = ctx["rows"]
            self.pages = max(1, len(rows))
            self._header(
                touch_ui.Pager.header("路由选择", self.page, self.pages)
            )
            if rows:
                r = rows[self.page]
                checked = r["groupRef"] in ctx["chosen"]
                self._text(36, r["name"])
                self._text(60, r["model"])
                self._text(
                    84,
                    r["reason"]
                    or ("需新增调用成员" if r["needsApproval"] else "已有成员"),
                )
                self._text(
                    108,
                    ("已选中" if checked else "未选中")
                    + " 合计 "
                    + str(len(ctx["chosen"])),
                )
                buttons = [("详情", "rowInfo")]
                if r["eligible"]:
                    label = (
                        "取消选"
                        if checked
                        else ("授权" if r["needsApproval"] else "勾选")
                    )
                    buttons.append((label, "rowToggle"))
                buttons.append(("复核", "rowReview"))
                self._draw_row(touch_ui.ACTION_Y, buttons)
            else:
                self._text(84, "没有符合来源的路由")
            self._draw_nav(self.pages)
        elif v == "receipt":
            self._menu(
                "待确认结果",
                [("详情", "receiptInfo"), ("已查看", "ackReceipt")],
            )
        else:
            return False
        return True

    def switch_result(self, cmd: dict, reply: dict) -> None:
        """Preselect eligible existing members of the requested routes."""
        rows = [
            r
            for r in reply["items"]
            if not cmd.get("_single") or r["groupRef"] == cmd["_single"]
        ]
        chosen = {
            r["groupRef"]
            for r in rows
            if r["eligible"] and not r["needsApproval"]
        }
        self._push("switchRows")
        self.nav.current.state.update(
            rows=rows,
            chosen=chosen,
            source=reply["source"],
            target=reply["target"],
            scope=reply["scope"],
            args={k: cmd[k] for k in ("revision", "fromRef", "toRef", "mode")},
        )

    def account_action(self, op: str, key: str) -> bool:
        """Handle a selection or queue its preview off the UI thread."""
        s = self.status
        ctx = self.nav.current.state
        a = s["accounts"].get(self.selected, {})
        if op in ("providers", "switchStart"):
            self._push(op)
        elif op == "supplier":
            self._push("supplier")
            self.nav.current.state["vendor"] = key
        elif op == "supplierTotals":
            self.show_lines("供应商用量", supplier_lines(s, ctx["vendor"]))
        elif op == "supplierAdd":
            self._edit_account("new")
            self.draft["target"] = next(
                t for t, v in rules.VENDORS.items() if v == ctx["vendor"]
            )
            self._account_fields()
        elif op == "budgetAlerts":
            rows = []
            for name, row in s["accounts"].items():
                if row.get("budgetSummary", {}).get("status") in (
                    "warning",
                    "exceeded",
                ):
                    rows += [name, *budget_lines(row)]
            self.show_lines("累计预算提醒", rows or ["暂无已知超线估价"])
        elif op == "unread":
            entry = s.get("unreadOperation")
            if not entry:
                self._notify("暂无未确认结果")
            else:
                self._push("receipt")
                self.nav.current.state["item"] = entry
        elif op == "ackReceipt":
            self._queue("ackOperation", operationId=ctx["item"]["operationId"])
        elif op == "bindFor":
            self._queue(
                "accountModels", ref=s["accounts"][key]["ref"], _member=key
            )
        elif op == "modelList":
            self._queue("accountModels", ref=a["ref"])
        elif op == "model":
            m = next(x for x in ctx["models"] if x["ref"] == key)
            self._push("modelView")
            self.nav.current.state.update(ctx, model=m)
        elif op == "modelDetail":
            m = ctx["model"]
            self.show_lines(
                "模型详情",
                [
                    rules.PROVIDERS[m["target"]],
                    m["model"],
                    "启用" if m["enabled"] else "停用",
                    "默认模型" if ctx["default"] == m["ref"] else "独立模型",
                ],
            )
        elif op == "bindModel":
            self.draft["bindings"][ctx["ref"]] = ctx["model"]["ref"]
            self.draft["mappingApproved"] = False
            for _ in range(3):
                self._pop()
        elif op == "newBinding":
            if ctx["revision"] != s["revision"]:
                self._notify("配置已变化 请重开")
                return True
            self._edit(
                "addModel",
                [
                    ("target", "接口", "target"),
                    ("model", "模型名", "text"),
                    ("default", "默认", "bool"),
                ],
                ref=ctx["ref"],
                target=a["target"],
                default=False,
            )
        elif op in ("defaultModel", "toggleModel", "removeModel"):
            m = ctx["model"]
            cmd = dict(
                op="removeModel" if op == "removeModel" else "updateModel",
                ref=ctx["ref"],
                modelRef=m["ref"],
                revision=ctx["revision"],
            )
            if op == "toggleModel":
                cmd["enabled"] = not m["enabled"]
            if op == "defaultModel":
                cmd["default"] = True
            self._confirm(cmd, "模型变更", [m["model"]])
        elif op in ("switchTo", "switchRoute"):
            single = None
            name = key or self.selected
            if not key and op == "switchTo" and a.get("ref") != ctx.get("ref"):
                self._notify("账号已变化 请重开")
                return True
            if op == "switchRoute":
                group = s["groups"][self.selected]
                single = group["id"]
                name = (
                    group["members"][0] if group["auto"] else group["selected"]
                )
            peers = alternatives(s, name)
            if not peers:
                self._notify("没有同类可选账号")
                return True
            self._push("switchSelect")
            self.nav.current.state.update(
                target=op == "switchTo",
                single=single,
                name=name,
                peers=peers,
                revision=s["revision"],
            )
        elif op == "switchPeer":
            if ctx["revision"] != s["revision"]:
                self._notify("配置已变化 请重开")
                return True
            src, dst = (
                (key, ctx["name"]) if ctx["target"] else (ctx["name"], key)
            )
            self._push("switchMode")
            self.nav.current.state.update(
                fromRef=s["accounts"][src]["ref"],
                toRef=s["accounts"][dst]["ref"],
                revision=ctx["revision"],
                _single=ctx["single"],
            )
        elif op == "mode":
            self._queue("switchPreview", mode=key, **ctx)
        elif op in ("rowToggle", "rowInfo", "rowReview"):
            row = ctx["rows"][self.page]
            ref = row["groupRef"]
            if op == "rowInfo":
                self.show_lines(
                    "路由变更",
                    [
                        ctx["source"] + " → " + ctx["target"],
                        "额度 " + ctx["scope"],
                        row["name"],
                        rules.PROVIDERS[row["target"]],
                        row["model"],
                        row["reason"]
                        or ("需授权加入" if row["needsApproval"] else "已授权"),
                    ],
                )
            elif op == "rowToggle":
                if row["eligible"]:
                    ctx["chosen"].symmetric_difference_update({ref})
            elif ctx["chosen"]:
                args = dict(
                    op="switchAccount",
                    **ctx["args"],
                    groupRefs=sorted(ctx["chosen"]),
                    addRefs=[
                        r["groupRef"]
                        for r in ctx["rows"]
                        if r["needsApproval"] and r["groupRef"] in ctx["chosen"]
                    ],
                )
                self._confirm(args, "确认账号切换", ["逐项核对生效范围"])
            else:
                self._notify("请先选中路由")
        else:
            return False
        return True
