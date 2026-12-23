"""Serialized device configuration, bounded usage and single-use approvals."""

from __future__ import annotations

import base64
import copy
import hashlib
import hmac
import json
import os
import re
import secrets
import time
from pathlib import Path

from shared import cleanup, quota, storage

from . import accounts as catalog
from . import fees, history, identity, ledger, monitoring, quota_scope, rules
from .rules import Conflict, Invalid, number, require, text

CHANGES = frozenset(
    (
        *identity.ACTIONS,
        *catalog.MODEL_ACTIONS,
        "switchAccount",
        "linkForget",
        "account",
        "deleteAccount",
        "group",
        "deleteGroup",
        "grant",
        "rotateGrant",
        "revoke",
        "runtime",
        "clearHistory",
        "reconcile",
        "verifyBilling",
        "clearLogs",
        "bind",
        "unbind",
        "stop",
        *rules.PRICE_ACTIONS,
        "webport",
    )
)


def _digest(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()


def _load(path: Path, default: dict, limit=1 << 20) -> dict:
    if not os.path.lexists(path):
        return default
    cleanup.private_file(path, limit)
    return json.loads(path.read_bytes())


def _hidden(value, identity):
    return {
        k: v
        for k, v in value.items()
        if k
        not in (
            "call",
            "billing",
            "digest",
            "id",
            "project",
            "team",
            "exportBilling",
        )
    } | {"ref": identity}


class Board:
    """Call all mutating methods on the controller's single writer."""

    def __init__(
        self,
        data: Path,
        archive: Path,
        key: bytes,
        overhead=None,
        clock=time.time,
        phases=None,
    ):
        self.clock = clock
        self.uncertain = False
        self.last_clock = 0
        self.key = key
        self.budget = quota.Budget(data, archive, overhead)
        # systemd exposes the verified DynamicUser mounts through symlinks.
        # Use the same canonical roots for accounting and all private I/O.
        self.data = self.budget.data
        self.history = history.History(self.budget.outputs.root, self.budget)
        self.path = self.data / "settings.json"
        self.config = rules.preferences(
            storage.encode(
                _load(self.path, rules.defaults(), rules.SETTINGS_LIMIT)
            )
        )
        self.prices = fees.load()
        if self.config["version"] < 4:
            cfg = copy.deepcopy(self.config)
            if cfg["version"] == 1:
                for g in cfg["groups"].values():
                    g.update(id=secrets.token_hex(8), **fees.policy({}))
                for grant in cfg["grants"].values():
                    grant.update(accountTotals=False, officialReadings=False)
            rules.migrate_models(cfg)
            cfg["revision"] += 1
            rules.preferences(storage.encode(cfg))
            self._save(self.path.name, cfg, rules.SETTINGS_LIMIT)
            self.config = rules.preferences(self.path.read_bytes())
            require(cfg == self.config, "配置迁移回读失败")
        self.pending = {}
        if phases is not None:
            phases["settings"] = time.monotonic()
        self.panel_offers = {}
        self.seed = None
        self.audit = _load(self.data / "audit.json", {"items": []})["items"]
        for item in list(self.audit):
            if item.get("result") == "requested":
                item.setdefault("operationId", secrets.token_hex(12))
                self.complete(item["operationId"], "unknown")
        self.guard = _load(
            self.data / "guard.json", {"last": -1, "tries": 0, "until": 0}
        )
        self.state = _load(
            self.data / "status.json",
            {
                "readings": {},
                "health": {},
                "totals": {},
                "active": {},
                "gaps": 0,
                "switches": [],
            },
        )
        self.read_order = max(int(self.clock()), self.state.get("readOrder", 0))
        self.scope_keys = {}
        self.scopes = {}
        if self.config["clearingHistory"]:
            ledger.complete_clear(self)
        self._sync_accounts()
        ledger.recover(self)
        if phases is not None:
            phases["recovery"] = time.monotonic()
        self.budget.event("start")

    @property
    def background(self) -> bool:
        """Returns the independent no-interface preference."""
        return self.config["backgroundEnabled"]

    def _save(self, name, data, limit=1 << 20):
        require(not self.uncertain, "持久状态待复核")
        raw = storage.encode(data)
        if name == "status.json":
            # Leave headroom for finishing all admitted calls even when a
            # large monitoring batch is racing their ledger settlement.
            limit -= len(data.get("active", {})) * (12 << 10)
        require(len(raw) <= limit, "记录超出容量限制")
        with self.budget.write(len(raw)):
            path = self.data / name
            try:
                storage.write(path, raw)
                cleanup.private_file(path, limit)
                require(path.read_bytes() == raw, "写入回读不一致")
            except (OSError, ValueError):
                # A failed directory sync can follow an atomic replacement.
                # Never trust a previous in-memory revision after this.
                self.uncertain = True
                raise

    def time_valid(self) -> bool:
        """Pause absolute-time operations on an unset or reversed clock."""
        now = self.clock()
        self.last_clock = max(
            self.last_clock, self.state.get("clockFloor", 0), now
        )
        return now >= 1577836800 and now + 2 >= self.last_clock

    def _sync_accounts(self):
        """Reconcile the settings revision with durable account projections."""
        current = {a["id"]: a for a in self.config["accounts"].values()}
        bindings = {
            ref: [
                a.get("credentialRevision", 0),
                a.get("reportRevision", 0),
                a["defaultModelRef"],
                _digest(
                    ",".join(m["ref"] for m in a["models"] if m["enabled"])
                )[:16],
            ]
            for ref, a in current.items()
        }
        previous = self.state.get("bindings")
        if previous == bindings and self.scopes:
            return
        data = copy.deepcopy(self.state)
        for ref in (
            set(previous or {}) | set(data["readings"]) | set(data["health"])
        ):
            before = (previous or {}).get(ref)
            after = bindings.get(ref)
            if after is None:
                for field in ("totals", "readings", "windows", "health"):
                    data.get(field, {}).pop(ref, None)
                continue
            if before is None:
                continue
            renewal = current[ref].get("identityRef") and before[1] == after[1]
            if len(before) > 2 and before[2:] != after[2:]:
                # Model checks do not follow a change of default model.
                readings = data["readings"].get(ref, {})
                for field in list(readings):
                    if field.split(".")[0] in ("model", "subscription"):
                        readings.pop(field, None)
                readings.pop("next", None)
            if before[:2] != after[:2] and not renewal:
                data["readings"].pop(ref, None)
                if current[ref].get("identityRef") or before[0] != after[0]:
                    data.get("windows", {}).pop(ref, None)
            if before[0] != after[0]:
                h = data["health"].get(ref, {})
                if h.pop("blocked", None) is not None:
                    h.pop("permission", None)
                    if h.get("billing"):
                        h["reason"] = "billingUnknown"
                    elif h.get("until", 0) <= self.clock():
                        data["health"].pop(ref, None)
        data["bindings"] = bindings
        scopes = quota_scope.rebuild(self, data, config=True)
        if data != self.state and (bindings or previous or data["scopeHolds"]):
            self._save("status.json", data)
        self.state, self.scopes = data, scopes

    def _commit(self, cfg):
        require(not self.uncertain, "持久状态待复核")
        cfg["revision"] += 1
        rules.preferences(storage.encode(cfg))
        self._save(self.path.name, cfg, rules.SETTINGS_LIMIT)
        self.config = cfg
        self.pending.clear()
        try:
            self._sync_accounts()
        except Exception:
            self.uncertain = True
            raise
        self.budget.event("revision")

    def select_prices(self, slots, rates, pause, revision) -> None:
        """Commit the active snapshot and any schedule pause in one write."""
        if self.config["revision"] != revision:
            raise Conflict("价格设置已变化，请重试")
        cfg = self.config | {"priceSlots": slots}
        if pause:
            cfg.update(priceAutoUpdate=False, pricePaused=True)
        self._commit(cfg)
        self.prices = rates

    def record_prices(self, status: dict) -> None:
        """Save the last attempt independently of the settings revision."""
        state = self.state | {"priceCheck": status}
        self._save("status.json", state)
        self.state = state

    def _project(self, scope):
        return hmac.digest(
            self.key, b"scope:" + text(scope).encode(), "sha256"
        ).hex()[:24]

    def _seal(self, material: str, label: str) -> str:
        from cryptography.hazmat.primitives.ciphers.aead import AESGCM

        require(
            isinstance(material, str)
            and 0 < len(material) <= 4096
            and material.isascii()
            and all(32 < ord(c) < 127 for c in material),
            "凭据格式无效",
        )
        nonce = secrets.token_bytes(12)
        encrypted = AESGCM(self.key).encrypt(
            nonce, material.encode(), label.encode()
        )
        return base64.b64encode(nonce + encrypted).decode()

    def open_field(self, cipher: str, label: str) -> str:
        """Decrypts one field for a single authorized operation."""
        from cryptography.hazmat.primitives.ciphers.aead import AESGCM

        raw = base64.b64decode(cipher, validate=True)
        return (
            AESGCM(self.key)
            .decrypt(raw[:12], raw[12:], label.encode())
            .decode()
        )

    def _verify(self, supplied, enrollment=None):
        from cryptography.hazmat.primitives import hashes
        from cryptography.hazmat.primitives.twofactor import InvalidToken
        from cryptography.hazmat.primitives.twofactor.totp import TOTP

        require(self.time_valid(), "设备时钟待同步")
        now = int(self.clock())
        step = now // 30
        require(
            self.guard["until"] <= now and step > self.guard["last"],
            "请等待下一枚有效动态码",
        )
        if enrollment is None:
            require(self.config["otp"], "请先在触屏绑定验证器")
            enrollment = self.open_field(self.config["otp"], "otp")
        require(
            isinstance(supplied, str)
            and len(supplied) == 6
            and supplied.isascii()
            and supplied.isdecimal(),
            "请输入六位动态码",
        )
        try:
            TOTP(base64.b32decode(enrollment), 6, hashes.SHA1(), 30).verify(
                supplied.encode(), now
            )
        except InvalidToken:
            self.guard["tries"] += 1
            if self.guard["tries"] >= 5:
                self.guard.update(tries=0, until=now + 300)
            self._save("guard.json", self.guard)
            raise Invalid("动态码无效") from None
        self.guard.update(last=step, tries=0, until=0)
        self._save("guard.json", self.guard)

    def authorize(self, proof: str, role: str) -> tuple[str, list[str]]:
        """Checks a dedicated external grant. Never accepts an OEM cookie."""
        require(
            not self.uncertain
            and self.time_valid()
            and self.config["externalEnabled"]
            and isinstance(proof, str)
            and 0 < len(proof) <= 128,
            "访问被拒绝",
        )
        digest = _digest(proof)
        for ref, g in self.config["grants"].items():
            if (
                hmac.compare_digest(digest, g["digest"])
                and g["role"] == role
                and self.clock() < g["expires"]
            ):
                return ref, g["groups"].copy()
        raise Invalid("访问被拒绝")

    def _panel_digest(self, cmd):
        safe = {
            k: v
            for k, v in cmd.items()
            if k not in ("confirmed", "otp", "operationId")
        }
        return hmac.digest(self.key, storage.encode(safe), "sha256")

    def reserve_panel(self, cmd: dict) -> str:
        """Issue a single-use operation ID, valid only in this process."""
        require(cmd.get("op") in (*CHANGES, "refresh", "enroll"))
        while len(self.panel_offers) >= 32:
            del self.panel_offers[next(iter(self.panel_offers))]
        ref = secrets.token_hex(12)
        self.panel_offers[ref] = self._panel_digest(cmd)
        return ref

    def unread(self) -> list[dict]:
        """Return only terminal panel receipts still awaiting display."""
        return [
            i.copy()
            for i in self.audit
            if i.get("unread") and i["result"] != "requested"
        ]

    def acknowledge(self, ref: str) -> dict:
        """Mark a viewed receipt without replaying any business write."""
        found = next((i for i in self.audit if i["operationId"] == ref), None)
        require(
            found and found["by"] == "panel" and found["result"] != "requested",
            "操作结果不可确认",
        )
        if found.get("unread"):
            items = [
                i | {"unread": False} if i is found else i for i in self.audit
            ]
            self._save("audit.json", {"items": items})
            self.audit = items
        return {"acknowledged": ref}

    def requested(self, actor: str, cmd: dict) -> str:
        """Save a redacted intent before a management action."""
        challenge = cmd.get("challenge")
        offer = (
            self.pending.get(challenge) if isinstance(challenge, str) else None
        )
        ref = offer[3] if offer and offer[0] == actor else secrets.token_hex(12)
        if "operationId" in cmd:
            require(actor == "panel" and isinstance(cmd["operationId"], str))
            ref = cmd["operationId"]
            digest = self.panel_offers.pop(ref, None)
            require(
                digest and hmac.compare_digest(digest, self._panel_digest(cmd)),
                "操作已提交或预览已失效，请回读",
            )
        op = cmd.get("op")
        if op not in (*CHANGES, "refresh", "enroll", "historyExport"):
            op = "invalid"
        name = cmd.get("name")
        name = name if isinstance(name, str) else ""
        account = self.config["accounts"].get(name, {})
        group = self.config["groups"].get(name, {})
        target = (
            cmd.get("ref")
            if op
            in ("revoke", "linkForget", "rotateGrant", *catalog.MODEL_ACTIONS)
            else (
                group.get("id")
                if op in ("group", "deleteGroup", "reconcile")
                else (
                    account.get("id")
                    if op
                    in ("account", "deleteAccount", "refresh", "verifyBilling")
                    else None
                )
            )
        )
        if not isinstance(target, str) or not re.fullmatch(
            "[0-9a-f]{16}", target
        ):
            target = (
                hmac.digest(self.key, name.encode(), "sha256").hex()[:16]
                if name
                else op
            )
        if op == "reconcile" and re.fullmatch(
            "[0-9a-f]{16}", str(cmd.get("groupRef", ""))
        ):
            target = cmd["groupRef"]
        entry = dict(
            at=int(self.clock()),
            op=op,
            by=actor,
            result="requested",
            operationId=ref,
            objectRef=target,
            revision=self.config["revision"],
        )
        if actor == "panel" and "operationId" in cmd:
            entry["unread"] = True
        if op == "switchAccount":
            for k in ("fromRef", "toRef"):
                if re.fullmatch("[0-9a-f]{16}", str(cmd.get(k, ""))):
                    entry[k] = cmd[k]
            entry["objectRef"] = entry.get("toRef", op)
        items = [entry, *self.audit]
        if len(items) > 200:
            candidates = [
                i
                for i in reversed(range(len(items)))
                if items[i]["result"] != "requested"
            ]
            index = candidates[0] if candidates else None
            if index is not None and items[index].get("unread"):
                latest = next(
                    i for i in candidates[::-1] if items[i].get("unread")
                )
                if index == latest:
                    index = next((i for i in candidates if i != latest), None)
            require(index is not None, "审计队列已满")
            items.pop(index)
        self._save("audit.json", {"items": items})
        self.audit = items
        return ref

    def complete(self, ref: str, result: str, details=None) -> None:
        """Close a persisted intent once, including asynchronous failures."""
        item = next(i for i in self.audit if i.get("operationId") == ref)
        if item["result"] != "requested":
            return
        closed = item | dict(
            result=result,
            completed=int(self.clock()),
            finalRevision=self.config["revision"],
        )
        if details:
            closed.update(details)
        items = [closed, *(i for i in self.audit if i is not item)]
        self._save("audit.json", {"items": items})
        self.audit = items

    def _approval(self, cmd, actor, device):
        if cmd.get("revision") != self.config["revision"]:
            raise Conflict("配置已变更，请核对当前值")
        if device:
            require(cmd.get("confirmed") is True, "请在设备确认")
            if cmd["op"] == "unbind" or (
                cmd["op"] in ("stop", "enroll") and self.config["otp"]
            ):
                self._verify(cmd.get("otp"))
            return
        require(cmd["op"] not in ("bind", "unbind", "enroll"), "仅限触屏")
        require(self.config["otp"], "请先在触屏绑定验证器")
        request = {
            k: v for k, v in cmd.items() if k not in ("challenge", "otp")
        }
        digest = hmac.digest(
            self.key,
            json.dumps(request, sort_keys=True, allow_nan=False).encode(),
            "sha256",
        )
        now = time.monotonic()
        self.pending = {k: v for k, v in self.pending.items() if v[2] > now}
        if "challenge" not in cmd:
            require(len(self.pending) < 32, "待确认变更过多")
            ref = secrets.token_hex(16)
            effects = self.preview(cmd)
            operation = secrets.token_hex(12)
            self.pending[ref] = (actor, digest, now + 90, operation)
            return dict(
                challenge=ref,
                operation=cmd["op"],
                expiresIn=90,
                impact=effects,
                operationId=operation,
            )
        current = self.pending.pop(cmd["challenge"], None)
        require(
            current and current[:2] == (actor, digest), "确认已失效或内容已变化"
        )
        self._verify(cmd.get("otp"))

    def preview(self, cmd: dict) -> list[str]:
        """Return effects for the current revision without committing it."""
        require(
            isinstance(cmd, dict)
            and cmd.get("op") in (*CHANGES, "enroll", "historyExport")
        )
        if (
            cmd.get("revision", self.config["revision"])
            != self.config["revision"]
        ):
            raise Conflict("配置已变化，请重新复核")
        if cmd["op"] == "group":
            self._group(copy.deepcopy(self.config), cmd)
        if cmd["op"] == "switchAccount":
            return catalog.apply_switch(self, copy.deepcopy(self.config), cmd)[
                0
            ]
        if cmd["op"] in catalog.MODEL_ACTIONS:
            return catalog.edit_model(copy.deepcopy(self.config), cmd)
        if cmd["op"] == "verifyBilling":
            return quota_scope.review(self, cmd)
        if cmd["op"] == "historyExport":
            return ["按当前筛选导出脱敏逐次记录，文件将保存在浏览器端"]
        result = monitoring.impact(self.config, cmd)
        if cmd["op"] in ("deleteAccount", "deleteGroup", "account", "group"):
            is_group = cmd["op"] in ("group", "deleteGroup")
            collection = "groups" if is_group else "accounts"
            entry = self.config[collection].get(cmd.get("name"))
            if cmd["op"] == "account" and not cmd.get("ref"):
                entry = None
            if entry:
                field = "groupRef" if is_group else "account"
                count = sum(
                    row.get(field) == entry["id"]
                    for row in self.state["active"].values()
                )
                result.append(f"在途 {count} 项，按原归属结算并保留统计")
        return result

    def _account(self, cfg, c):
        name = text(c["name"])
        old = cfg["accounts"].get(name, {})
        target = c["target"]
        require(target in rules.PROVIDERS)
        vendor = rules.VENDORS[target]
        if old and not c.get("ref") and rules.VENDORS[old["target"]] != vendor:
            old = {}
        require(c.get("ref") == old.get("id"), "账号引用或别名已变化")
        alias = text(c.get("newName") or old.get("alias") or name)
        require(
            not any(
                a is not old
                and rules.VENDORS[a["target"]] == vendor
                and a["alias"] == alias
                for a in cfg["accounts"].values()
            ),
            "同一供应商别名已存在",
        )
        updated = alias
        if alias in cfg["accounts"] and cfg["accounts"][alias] is not old:
            updated = (
                name
                if old and alias == old["alias"]
                else (alias[:19] + " " + vendor + " " + secrets.token_hex(4))
            )
            require(
                updated == name and old or updated not in cfg["accounts"],
                "别名已存在",
            )
        plan = c.get("identityRef", old.get("identityRef")) or None
        if plan:
            subject = identity.subject(cfg, plan)
            require(
                subject
                and subject["status"] == "valid"
                and identity.TARGETS[subject["provider"]] == c["target"]
                and c["model"] in subject.get("models", ()),
                "订阅身份或模型无效",
            )
        scope = text(c["scope"])
        model = text(c["model"], rules.MODEL) if c.get("model") else ""
        if old and len(old["models"]) > 1:
            require(
                (target, model, scope, plan)
                == (
                    old["target"],
                    old["model"],
                    old["scope"],
                    old.get("identityRef"),
                ),
                "多模型账号请通过模型管理编辑，变更身份请另建账号",
            )
        ref = old.get("id") or secrets.token_hex(8)
        changed = old and (target != old["target"] or scope != old["scope"])
        if changed or (
            old and (model != old["model"] or plan != old.get("identityRef"))
        ):
            require(
                not any(name in g["members"] for g in cfg["groups"].values()),
                "请先将账号移出所有路由组",
            )
            ref = secrets.token_hex(8)
            old = {}
        item = dict(
            id=ref,
            alias=alias,
            target=target,
            scope=scope,
            model=model,
            enabled=c.get("enabled", True),
            monitor=c.get("monitor", False),
            multiPeriod=c.get("multiPeriod", False),
            period=number(c.get("period", 300), 60, 604800),
            budget=number(c.get("budget", 0), 0, 10**9),
            warn=number(c.get("warn", 80), 1, 100),
        )
        if old and old["model"] == model:
            item.update(
                models=old["models"], defaultModelRef=old["defaultModelRef"]
            )
        else:
            models = [rules.initial_model(item)] if model else []
            item.update(
                models=models,
                defaultModelRef=models[0]["ref"] if models else "",
            )
        for field in ("call", "billing", "project"):
            value = c.get(field)
            if value:
                item[field] = self._seal(value, ref + field)
            elif c.get("clear" + field.capitalize()) is not True and old.get(
                field
            ):
                item[field] = old[field]
        if plan:
            require(
                not any(item.get(k) for k in ("call", "billing", "project")),
                "订阅不得混用开发者凭据",
            )
            item["identityRef"] = plan
        spec = c.get("exportBilling")
        if spec:
            require(
                target == "gemini" and item.get("billing"), "请单独授权查账"
            )
            raw = monitoring.export_spec(spec)
            item["exportBilling"] = self._seal(raw, ref + "exportBilling")
            item["maxBytes"] = spec["maxBytes"]
        elif item.get("billing") and target == "gemini":
            require(old.get("exportBilling"), "需单独设置账单导出和查询上限")
            for k in ("exportBilling", "maxBytes"):
                item[k] = old[k]
        require(
            plan or item.get("call") or item.get("billing"), "至少需要一种授权"
        )
        if old and any(
            old.get(k) != item.get(k)
            for k in ("project", "exportBilling", "billing")
        ):
            # A stats grant approved for a previous billing scope must not
            # silently acquire a new project's official reports.
            for grant in cfg["grants"].values():
                if ref in grant.get("accountRefs", []):
                    grant["accountRefs"].remove(ref)
        item["reportRevision"] = old.get("reportRevision", 0) + int(
            any(
                old.get(k) != item.get(k)
                for k in ("project", "exportBilling", "billing")
            )
        )
        if target == "gemini" and item.get("billing") and item.get("call"):
            require(
                not hmac.compare_digest(
                    self.open_field(item["billing"], ref + "billing"),
                    self.open_field(item["call"], ref + "call"),
                ),
                "请为 BigQuery 使用独立查账授权",
            )
        if item.get("billing") and target == "xai":
            require(item.get("project"), "请填写团队标识")
        item["generation"] = old.get("generation", 0) + 1
        item["credentialRevision"] = old.get("credentialRevision", 0) + int(
            old.get("call") != item.get("call")
            or old.get("identityRef") != plan
        )
        if old and not plan and "call" not in item:
            require(
                not any(
                    name in group["members"] for group in cfg["groups"].values()
                ),
                "请先移出调用组",
            )
        require(model or not (plan or item.get("call")), "调用账号需要模型")
        if not old and c.get("newName"):
            require(c.get("ref"), "改名需要原账号")
        if updated != name and old:
            del cfg["accounts"][name]
            for g in cfg["groups"].values():
                g["members"] = [
                    updated if alias == name else alias
                    for alias in g["members"]
                ]
                if g["selected"] == name:
                    g["selected"] = updated
        cfg["accounts"][updated] = item
        return item["id"]

    def _group(self, cfg, c):
        name = text(c["name"], rules.MODEL)
        items = c["members"]
        require(
            type(items) is list
            and 1 <= len(items) <= 32
            and len(set(items)) == len(items)
        )
        require(all(a in cfg["accounts"] for a in items), "账号不存在")
        previous = cfg["groups"].get(name, {})
        if "groupRef" in c:
            require(previous.get("id") == c["groupRef"], "路由引用已变化")
        supplied = c.get("bindings", {})
        require(type(supplied) is dict)
        bindings = {}
        rows = []
        for alias in items:
            a = cfg["accounts"][alias]
            ref = a["id"]
            chosen = supplied.get(ref)
            if not chosen:
                require(len(a["models"]) == 1, "请明确选择该账号的路由模型")
                chosen = a["defaultModelRef"]
            rows.append(catalog.binding(a, chosen))
            bindings[ref] = chosen
        require(supplied.keys() <= bindings.keys())
        cross = len({(r["target"], r["model"]) for r in rows}) > 1
        require(
            not cross or c.get("mappingApproved") is True,
            "请确认跨平台或模型映射和费用范围",
        )
        require(
            all(r.get("call") or r.get("identityRef") for r in rows),
            "缺少调用授权",
        )
        require(
            len({bool(r.get("identityRef")) for r in rows}) == 1,
            "个人订阅和开发者计费请分别建组",
        )
        if rows[0].get("identityRef"):
            require(
                all(
                    identity.permitted(self, a, "invoke")
                    and (
                        not c.get("auto")
                        or identity.permitted(self, a, "switch")
                    )
                    for a in rows
                ),
                "订阅未获调用或切换权限",
            )
        cfg["groups"][name] = dict(
            id=cfg["groups"].get(name, {}).get("id") or secrets.token_hex(8),
            members=items,
            bindings=bindings,
            auto=c.get("auto", False),
            selected=c.get("selected", items[0]),
            mappingApproved=cross,
            **fees.policy(c),
        )

    def command(self, c: dict, actor: str = "panel") -> dict:
        """Apply a command and return only the permitted fields."""
        op = c.get("op")
        device = actor == "panel"
        require(
            not self.uncertain and not self.config["clearingHistory"],
            "请先恢复持久状态",
        )
        require(device or "operationId" not in c)
        # A preview issues only a challenge. Failed previews are audited too.
        if not device and "challenge" not in c and op in CHANGES:
            try:
                return self._approval(c, actor, False)
            except (Invalid, ValueError, TypeError, KeyError, IndexError):
                ref = self.requested(actor, c)
                self.complete(
                    ref,
                    (
                        "conflict"
                        if c.get("revision") != self.config["revision"]
                        else "denied"
                    ),
                )
                raise
        ref = self.requested(actor, c)
        c = {k: v for k, v in c.items() if k != "operationId"}
        before = self.config["revision"]
        try:
            reply = self._apply(c, actor, device, op)
        except Exception as error:
            result = (
                "partial"
                if self.config["revision"] != before
                else (
                    "conflict"
                    if isinstance(error, Conflict)
                    else (
                        "denied"
                        if isinstance(error, (Invalid, KeyError, TypeError))
                        else "failed"
                    )
                )
            )
            if not self.uncertain:
                self.complete(ref, result)
            # Otherwise leave the intent pending for restart reconciliation.
            raise
        if op not in (
            *identity.ACTIONS,
            *rules.PRICE_ACTIONS,
            "webport",
            "stop",
        ):
            details = {}
            if op == "account":
                details["objectRef"] = reply["accountRef"]
            elif op == "group":
                details["objectRef"] = self.config["groups"][c["name"]]["id"]
            elif op == "switchAccount":
                details.update(
                    fromRef=c["fromRef"],
                    toRef=c["toRef"],
                    mode=c["mode"],
                    groupRefs=[r["groupRef"] for r in reply["routes"]],
                    additions=len(c.get("addRefs", ())),
                )
            elif op == "grant":
                details["objectRef"] = reply["ref"]
            self.complete(ref, "ok", details)
        return reply | {"operationId": ref}

    def _apply(self, c, actor, device, op):
        if op == "enroll":
            require(device, "仅限触屏")
            self._approval(c, actor, True)
            seed = base64.b32encode(secrets.token_bytes(20)).decode()
            self.seed = (seed, time.monotonic() + 120, c["revision"])
            return {"enrollment": seed}
        require(op in CHANGES)
        if op == "bind":
            require(
                device
                and self.seed
                and self.seed[1] > time.monotonic()
                and self.seed[2] == self.config["revision"],
                "请重新绑定",
            )
        challenge = self._approval(c, actor, device)
        if challenge:
            return challenge
        if op in rules.PRICE_ACTIONS:
            extra = {
                "updatePrices": set(),
                "importPrices": {"uploadId", "sha256"},
                "rollbackPrices": {"bundled", "sha256"},
            }[op]
            require(
                c.keys()
                <= extra
                | {
                    "op",
                    "revision",
                    "challenge",
                    "otp",
                    "confirmed",
                }
            )
            if op != "updatePrices":
                text(c.get("sha256"), re.compile("[a-f0-9]{64}"))
            if op == "rollbackPrices":
                require(type(c.get("bundled", False)) is bool)
        if op in (*identity.ACTIONS, *rules.PRICE_ACTIONS, "stop"):
            return {}
        cfg = copy.deepcopy(self.config)
        reply = {}
        if op == "bind":
            self._verify(c.get("otp"), self.seed[0])
            cfg["otp"] = self._seal(self.seed[0], "otp")
            self.seed = None
        elif op == "unbind":
            cfg["otp"] = ""
            cfg["grants"] = {
                ref: grant
                for ref, grant in cfg["grants"].items()
                if grant["role"] != "admin"
            }
            self.seed = None
            self.panel_offers.clear()
        elif op == "account":
            reply["accountRef"] = self._account(cfg, c)
        elif op in catalog.MODEL_ACTIONS:
            catalog.edit_model(cfg, c)
        elif op == "switchAccount":
            _, reply["routes"] = catalog.apply_switch(self, cfg, c)
        elif op == "group":
            self._group(cfg, c)
        elif op == "linkForget":
            record = cfg["identities"][text(c["name"])]
            require(record["id"] == c.get("ref"), "订阅身份已变化")
            require(
                not any(
                    a.get("identityRef") == record["id"]
                    for a in cfg["accounts"].values()
                ),
                "请先解除关联账号",
            )
            del cfg["identities"][c["name"]]
            reply["revocation"] = (
                "confirmed" if record["status"] == "revoked" else "localOnly"
            )
        elif op == "deleteAccount":
            name = c["name"]
            require(
                c.get("ref", cfg["accounts"][name]["id"])
                == cfg["accounts"][name]["id"],
                "账号已变化",
            )
            require(
                not any(name in g["members"] for g in cfg["groups"].values()),
                "请先移出路由组",
            )
            del cfg["accounts"][name]
            reply["revocation"] = "localOnly"
        elif op == "deleteGroup":
            require(
                not any(
                    c["name"] in g["groups"] for g in cfg["grants"].values()
                ),
                "请先撤销关联授权",
            )
            require(
                c.get("ref", cfg["groups"][c["name"]]["id"])
                == cfg["groups"][c["name"]]["id"],
                "路由已变化",
            )
            del cfg["groups"][c["name"]]
        elif op == "grant":
            role = c["role"]
            groups = c.get("groups", [])
            require(
                role in ("admin", "invoke", "stats") and type(groups) is list
            )
            require(
                (role == "admin" and not groups)
                or (
                    role != "admin"
                    and groups
                    and len(set(groups)) == len(groups)
                    and set(groups) <= cfg["groups"].keys()
                )
            )
            require(role != "admin" or cfg["otp"], "管理授权需要绑定验证器")
            require(self.time_valid(), "设备时钟待同步")
            value = secrets.token_urlsafe(32)
            ref = secrets.token_hex(8)
            cfg["grants"][ref] = dict(
                role=role,
                groups=groups,
                accountTotals=c.get("accountTotals", False),
                officialReadings=c.get("officialReadings", False),
                accountRefs=(
                    sorted(
                        {
                            cfg["accounts"][a]["id"]
                            for group in groups
                            for a in cfg["groups"][group]["members"]
                        }
                    )
                    if role == "stats"
                    else []
                ),
                digest=_digest(value),
                name=text(c["name"]),
                expires=int(self.clock())
                + 86400 * number(c.get("days", 30), 1, 365),
            )
            reply = {"issued": value, "ref": ref}
        elif op == "rotateGrant":
            grant = cfg["grants"].get(c["ref"])
            require(
                self.time_valid() and grant and self.clock() < grant["expires"],
                "授权失效，请重新签发",
            )
            value = secrets.token_urlsafe(32)
            grant["digest"] = _digest(value)
            reply = dict(issued=value, ref=c["ref"])
        elif op == "revoke":
            del cfg["grants"][c["ref"]]
        elif op == "runtime":
            fields = {
                "backgroundEnabled",
                "autoStartEnabled",
                "externalEnabled",
                "historyEnabled",
                "priceAutoUpdate",
                "priceUpdateHours",
            }
            require(
                c.keys()
                <= fields
                | {
                    "op",
                    "revision",
                    "confirmed",
                    "challenge",
                    "otp",
                }
            )
            if c.get("priceAutoUpdate") is True:
                cfg["pricePaused"] = False
            cfg.update({k: c[k] for k in fields if k in c})
        elif op == "verifyBilling":
            quota_scope.review(self, c, commit=True)
            return {"revision": self.config["revision"]}
        elif op == "reconcile":
            ledger.reconcile(self, c)
        elif op == "clearLogs":
            reply.update(self.budget.clear())
        if (
            op == "clearHistory"
            or cfg["historyEnabled"] != self.config["historyEnabled"]
        ):
            ledger.history_change(self, cfg, op == "clearHistory")
        else:
            self._commit(cfg)
        return reply | {"revision": self.config["revision"]}

    def statistics(self, proof: str, filters=None) -> dict:
        """Revalidate grants after waiting for a writer."""
        ref, groups = self.authorize(proof, "stats")
        grant = self.config["grants"][ref]
        if filters is not None:
            return self.query(filters, groups, grant)
        return self.snapshot(groups, grant)

    def snapshot(self, groups=None, grant=None) -> dict:
        """Projects a scoped, redacted view for each reader."""
        cfg = self.config
        names = list(cfg["groups"]) if groups is None else groups
        allowed = (
            set(cfg["accounts"])
            if groups is None
            else {a for name in names for a in cfg["groups"][name]["members"]}
        )
        accounts = {}
        grant = grant or {}
        explicit = set(grant.get("accountRefs", []))
        routes = {n: cfg["groups"][n]["id"] for n in names}
        now = self.clock()
        valid = self.time_valid()
        for name in sorted(allowed):
            a = cfg["accounts"][name]
            ref = a["id"]
            include_reading = groups is None or (
                grant.get("officialReadings") and ref in explicit
            )
            if include_reading:
                reading = monitoring.projected(
                    self.state["readings"].get(ref, {}), a["period"], now, valid
                )
                windows = self._windows(a, now, valid)
            if groups is not None:
                usage = {}
                if grant.get("accountTotals") and ref in explicit:
                    usage = {
                        k: v
                        for k, v in self.state["totals"].get(ref, {}).items()
                        if k != "last"
                    }
                else:
                    for group_ref in routes.values():
                        counters = (
                            self.state.get("groupTotals", {})
                            .get(group_ref, {})
                            .get(ref, {})
                        )
                        for k, v in counters.items():
                            usage[k] = usage.get(k, 0) + v
                qualified = {
                    cfg["groups"][n]["bindings"][ref]
                    for n in names
                    if name in cfg["groups"][n]["members"]
                }
                visible = [m for m in a["models"] if m["ref"] in qualified]
                accounts[name] = dict(
                    ref=ref,
                    target=visible[0]["target"],
                    model=visible[0]["model"],
                    models=visible,
                    usage=usage,
                )
                if include_reading:
                    accounts[name].update(
                        reading=reading,
                        windows=[
                            w
                            for w in windows
                            if w.get("model") in {m["model"] for m in visible}
                        ],
                    )
                continue
            plan = bool(a.get("identityRef"))
            targets = (
                [
                    catalog.binding(a, m["ref"])
                    for m in a["models"]
                    if m["enabled"]
                ]
                if plan
                else []
            )
            allowed_call = (
                any(identity.permitted(self, row, "invoke") for row in targets)
                if plan
                else bool(a.get("call"))
            )
            hidden = _hidden(a, ref)
            hidden["models"] = [
                m
                | {
                    "cooldownUntil": self.state.get("modelCooldowns", {})
                    .get(m["ref"], {})
                    .get("until"),
                    "rates": self.prices[1]
                    .get(fees.PROVIDERS[m["target"]], {})
                    .get(m["model"]),
                }
                for m in a["models"]
            ]
            if a.get("exportBilling"):
                hidden["exportBilling"] = dict(
                    enabled=True, maxBytes=a["maxBytes"]
                )
            effective = quota_scope.health(self, ref, now)
            live_models = [m for m in hidden["models"] if m["enabled"]]
            if live_models and all(
                (m["cooldownUntil"] or 0) > now for m in live_models
            ):
                model_deadline = min(m["cooldownUntil"] for m in live_models)
                effective["until"] = max(
                    effective.get("until", 0), model_deadline
                )
                effective.setdefault("reason", "upstream")
            active_windows = [w for w in windows if not w["stale"]]
            accounts[name] = hidden | dict(
                credentialType="subscription" if plan else "apiKey",
                renewable=plan,
                remoteRevocation=plan,
                accessStatus=(
                    "disabled"
                    if not a["enabled"]
                    else "denied"
                    if quota_scope.health(self, ref, now).get("blocked")
                    else "missing"
                    if not allowed_call
                    else "authorized"
                    if plan
                    else "modelVisible"
                    if reading.get("model", {}).get("available")
                    and not reading["model"].get("stale")
                    else "unverified"
                ),
                callable=allowed_call,
                billable=bool(a.get("billing")),
                tightest=max(
                    (w for w in active_windows if w["usedPercent"] is not None),
                    key=lambda w: w["usedPercent"],
                    default=None,
                ),
                nextReset=min(
                    (w["reset"] for w in active_windows if w.get("reset")),
                    default=None,
                ),
                reading=reading,
                windows=windows,
                health=effective,
                provider=rules.VENDORS[a["target"]],
                modelCount=len(a["models"]),
                canReadQuota=any(
                    identity.permitted(self, row, "usage") for row in targets
                ),
                canSwitch=any(
                    identity.permitted(self, row, "switch")
                    and identity.permitted(self, row, "invoke")
                    for row in targets
                )
                if plan
                else allowed_call,
                budgetSummary=monitoring.budget(
                    a, self.state["totals"].get(ref, {})
                ),
                usage=self.state["totals"].get(ref, {}),
                rates=self.prices[1]
                .get(fees.PROVIDERS[a["target"]], {})
                .get(a["model"]),
            )
        result = dict(
            accounts=accounts,
            groups={
                n: (
                    {"id": r}
                    if groups is not None
                    else cfg["groups"][n]
                    | dict(
                        spending=fees.summary(
                            self.state,
                            cfg["groups"][n],
                            fees.month(self.clock()),
                        ),
                        modelNames={
                            a["id"]: catalog.member(
                                cfg, cfg["groups"][n], alias
                            )["model"]
                            for alias in cfg["groups"][n]["members"]
                            for a in (cfg["accounts"][alias],)
                        },
                        recent=self.state.get("recent", {}).get(r),
                        lastTarget=self.state.get("lastTargets", {}).get(r),
                    )
                )
                for n, r in routes.items()
            },
            active=[
                dict(
                    group=r["group"],
                    groupRef=r.get("groupRef"),
                    ref=r["account"],
                    model=r["model"],
                    modelRef=r.get("modelRef"),
                    retired=routes.get(r["group"]) != r.get("groupRef")
                    or not r.get("groupRef"),
                )
                for r in self.state["active"].values()
                if groups is None
                or (
                    r["group"] in routes
                    and routes[r["group"]] == r.get("groupRef")
                )
            ],
        )
        if groups is None:
            result.update(
                {k: v for k, v in cfg.items() if type(v) in (int, bool)}
            )
            result.update(
                providerSummary=monitoring.suppliers(self, accounts),
                otpBound=bool(cfg["otp"]),
                priceVersion=self.prices[0],
                subscriptions={
                    name: identity.profile(name) for name in rules.SITES
                },
                audit=self.audit[:30],
                auditCount=len(self.audit),
                grants=[_hidden(g, k) for k, g in cfg["grants"].items()],
                switches=self.state["switches"],
                gaps=self.state["gaps"],
                unsettled=ledger.unsettled(self),
                clockValid=self.time_valid(),
                storageUncertain=self.uncertain,
            )
        return result

    def history_filters(self, filters: dict) -> dict:
        """Convert a local scope alias to the permanent opaque reference."""
        history.predicate(filters)
        if filters.get("project"):
            return filters | {"project": self._project(filters["project"])}
        return filters.copy()

    def query(self, filters: dict, groups=None, grant=None) -> dict:
        """Keep old unassigned rows out of every group-only view."""
        require(type(filters) is dict)
        allow = refs = None
        expanded = ()
        if groups is not None:
            refs = [self.config["groups"][n]["id"] for n in groups]
            allow = [
                a["ref"] for a in self.snapshot(groups)["accounts"].values()
            ]
            if grant and grant.get("accountTotals"):
                expanded = sorted(set(allow) & set(grant["accountRefs"]))
        filters = filters.copy()
        cursor = filters.pop("cursor", None)
        size = number(filters.pop("pageSize", history.PAGE), 1, history.PAGE)
        filters = self.history_filters(filters)
        # Bind continuation to the original filter, projection and retained
        # generation. No unscoped row counts are visible to a limited reader.
        label = (
            "history:"
            + hashlib.sha256(
                storage.encode(
                    {
                        "scope": [allow, refs, expanded],
                        "query": filters,
                        "size": size,
                        "revision": self.config["revision"],
                        "epoch": self.config["historyEpoch"],
                    }
                )
            ).hexdigest()
        )
        ceiling, offset = self.history.watermark(), 0
        if cursor is not None:
            from cryptography.exceptions import InvalidTag

            require(isinstance(cursor, str) and 0 < len(cursor) <= 256)
            try:
                pinned, offset = json.loads(self.open_field(cursor, label))
            except (ValueError, TypeError, InvalidTag) as error:
                raise Conflict("历史分页已失效，请重新查询") from error
            require(pinned <= ceiling, "历史记录已变化")
            ceiling = pinned
        result = self.history.query(
            filters,
            allow,
            refs,
            expanded,
            ceiling=ceiling,
            offset=offset,
            size=size,
        )
        if result.pop("more", False):
            raw = json.dumps([ceiling, offset + size], separators=(",", ":"))
            result["nextCursor"] = self._seal(raw, label)
        result["gaps"] = self.history_gaps(filters) if groups is None else []
        return result

    def history_gaps(self, filters: dict) -> list[dict]:
        """Include pauses only in an administrator's history projection."""
        gaps = [
            gap
            for gap in self.state.get("gapIntervals", [])
            if gap["end"] > filters.get("start", 0)
            and gap["start"] < filters.get("end", 2**53)
        ]
        for start, stop in self.config["historyPauses"]:
            end = (
                stop if stop is not None else max(start + 1, int(self.clock()))
            )
            if start < filters.get("end", 2**53) and end > filters.get(
                "start", 0
            ):
                gaps.append(dict(start=start, end=end, paused=True))
        gaps.sort(key=lambda entry: entry["start"])
        return gaps

    def _shared_limit(self, a: dict, b: dict) -> bool:
        """Compare connected components, including indirect project links."""
        return self.scopes[a["id"]] == self.scopes[b["id"]]

    def _windows(self, a, now, valid):
        if not a.get("identityRef"):
            models = {m["model"] for m in a.get("models", [])}
            return [
                w
                for w in monitoring.windows(self.state, a, now, valid)
                if not w.get("model") or w["model"] in models
            ]
        shared = {}
        models = {m["model"] for m in a["models"]}
        for other in self.config["accounts"].values():
            if a["identityRef"] != other.get("identityRef"):
                continue
            for win in self.state.get("windows", {}).get(other["id"], ()):
                model = win.get("model", other["model"])
                if model not in models:
                    continue
                evidence = self._evidence(a, model)
                monitoring.merge_windows(
                    shared,
                    a["id"],
                    [win | dict(failed=evidence.get("failed", False))],
                    win["source"],
                    model,
                    win.get("ordinal", 0),
                )
        return monitoring.windows(shared, a, now, valid)

    def _evidence(self, a, model):
        key = self.scope_keys[a["id"]][0] + "/" + model
        return self.state.get("subscriptionState", {}).get(key, {})

    def _candidate(self, g, a, now, body):
        health = quota_scope.health(self, a["id"], now)
        if not a["enabled"]:
            return None, "disabled"
        if health.get("blocked"):
            return None, "permission" if health.get(
                "permission"
            ) else "credential"
        if health.get("until", 0) > now or health.get("billing"):
            return None, health.get("reason", "limit")
        cooldown = self.state.get("modelCooldowns", {}).get(
            a.get("modelRef", a["defaultModelRef"]), {}
        )
        if cooldown.get("until", 0) > now:
            return None, cooldown["reason"]
        if a.get("identityRef"):
            if not identity.permitted(self, a, "invoke") or (
                g["auto"] and not identity.permitted(self, a, "switch")
            ):
                return None, "permission"
            if self._evidence(a, a["model"]).get("blocked") or any(
                (w.get("remaining") == 0 or w["usedPercent"] == 100)
                for w in self._windows(a, now, True)
                if w["source"] == "subscription" and w["model"] == a["model"]
            ):
                return None, "exhausted"
            return {"subscription": True}, None
        if not a.get("call"):
            return None, "credential"
        return fees.reserve(self.prices, self.state, g, a, now, body)

    def models(self, proof: str) -> dict:
        """Expose only permitted model aliases and protocols."""
        _, groups = self.authorize(proof, "invoke")
        data = []
        now = self.clock()
        for name in groups:
            g = self.config["groups"][name]
            if any(
                self.config["accounts"][n].get("identityRef")
                for n in g["members"]
            ):
                continue
            for alias in g["members"] if g["auto"] else [g["selected"]]:
                a = catalog.member(self.config, g, alias)
                _, problem = self._candidate(g, a, now, {})
                if problem == "permission":
                    break
                if not problem:
                    protocols = ["chat", "responses", "messages", "gemini"]
                    if protocols:
                        data.append(
                            dict(
                                id=name,
                                object="model",
                                owned_by="ai-dashboard",
                                protocols=protocols,
                            )
                        )
                    break
        return dict(object="list", data=data)

    def begin(
        self, proof: str, source: str, name: str, stream: bool, body: dict,
        *, model_api: bool = True,
    ) -> tuple:
        """Pins exactly one authorized target before any network operation."""
        result = self.begin_batch(
            [(proof, source, name, stream, body)], model_api=model_api
        )[0]
        if isinstance(result, Invalid):
            raise result
        return result

    def begin_batch(
        self, requests: list[tuple], *, model_api: bool = True
    ) -> list[tuple | Invalid]:
        """Reserve up to four pending calls in a single durable transaction.

        Requests keep separate principals, references and outcomes. Each
        decision observes previous holds in this batch. A storage error
        aborts all grants before any caller can use its upstream credential.
        """
        require(1 <= len(requests) <= 4)
        require(not self.config["clearingHistory"], "待完成历史清理")
        ledger.flush(self)
        previous, scopes = self.state, self.scopes
        self.state = previous | {
            "active": previous["active"].copy(),
            "lastTargets": previous.get("lastTargets", {}).copy(),
        }
        results = []
        try:
            for request in requests:
                try:
                    results.append(self._reserve(*request, model_api=model_api))
                except Invalid as exc:
                    results.append(exc.with_traceback(None))
            if len(self.state["active"]) != len(previous["active"]):
                self._save("status.json", self.state)
            else:
                self.state, self.scopes = previous, scopes
        except BaseException:
            self.state, self.scopes = previous, scopes
            raise
        return results

    def _reserve(
        self, proof: str, source: str, name: str, stream: bool, body: dict,
        *, model_api: bool = True,
    ) -> tuple:
        principal, groups = self.authorize(proof, "invoke")
        require(name in groups, "模型未获授权")
        cfg = self.config
        g = cfg["groups"][name]
        # Recheck under the writer lock, including old grants and queued work.
        if model_api:
            require(
                not any(
                    cfg["accounts"][member].get("identityRef")
                    for member in g["members"]
                ),
                "个人订阅仅限电脑会话",
            )
        now = self.clock()
        # A former bridge may disappear while an existing cooldown is live.
        # Expired evidence must not link otherwise independent new calls.
        if any(
            not h.get("billing") and h.get("until", 0) <= now
            for h in self.state.get("scopeHolds", ())
        ):
            self.scopes = quota_scope.rebuild(self, self.state)
        order = g["members"] if g["auto"] else [g["selected"]]
        active = self.state["active"]
        require(len(active) < 4, "并发已满")
        skipped = []
        for alias in order:
            a = catalog.member(cfg, g, alias)
            hold, problem = self._candidate(g, a, now, body)
            if problem == "permission":
                raise Invalid("项目权限不足，需重新授权")
            if problem:
                skipped.append(problem)
                continue
            if a.get("identityRef"):
                credentials = identity.dispatch(self, a, "invoke")
                require(
                    source in credentials["adapter"].protocols,
                    "订阅不支持此协议",
                )
            else:
                credentials = dict(
                    proof=self.open_field(a["call"], a["id"] + "call")
                )
            ref = secrets.token_hex(12)
            order_id = self.state.get("sequence", 0) + 1
            self.state.update(sequence=order_id, clockFloor=int(now))
            row = dict(
                ordinal=order_id,
                historyEpoch=self.config["historyEpoch"]
                if self.config["historyEnabled"]
                else -1,
                account=a["id"],
                scopeKeys=self.scopes[a["id"]],
                credentialKey=self.call_keys.get(a["id"]),
                modelRef=a["modelRef"],
                vendor=a["target"],
                model=a["model"],
                stamp=int(now),
                group=name,
                groupRef=g["id"],
                project=self._project(a["scope"]),
                generation=a["generation"],
                credentialRevision=a["credentialRevision"],
                **hold,
            )
            active[ref] = row
            last = self.state.setdefault("lastTargets", {}).get(g["id"])
            if last != a["id"] and (last or alias != order[0]):
                self.state["switches"] = [
                    dict(
                        stamp=int(now),
                        group=name,
                        actual=a["id"],
                        model=a["model"],
                        modelRef=a["modelRef"],
                        requestRef=ref,
                        preferred=cfg["accounts"][order[0]]["id"],
                        actor=principal,
                        outcome="active",
                        previous=last,
                        groupRef=g["id"],
                        reason=(
                            skipped[0]
                            if alias != order[0]
                            else "preferred"
                            if g["auto"]
                            else "manual"
                        ),
                    ),
                    *self.state["switches"][:29],
                ]
            self.state["lastTargets"][g["id"]] = a["id"]
            return ref, dict(
                source=source,
                target=a["target"],
                **credentials,
                model=a["model"],
                stream=stream,
                body=body,
            )
        if skipped and skipped[0] in (
            "budget",
            "price",
            "unknownPrice",
            "unapproved",
        ):
            raise rules.PriceRefusal(skipped[0])
        raise Invalid("没有可用的已授权目标")

    def finish(self, ref: str, result: dict) -> None:
        """Completes once. Cooldowns affect only subsequent logical calls."""
        # Never release a hold in memory if settlement failed to commit.
        ledger.flush(self)
        previous = self.state
        scopes = self.scopes
        self.state = previous.copy()
        for field in (
            "active",
            "charges",
            "totals",
            "groupTotals",
            "recent",
            "health",
            "windows",
        ):
            if field in previous:
                self.state[field] = previous[field].copy()
        original = previous["active"][ref]
        key = original["account"]
        for field, index in (
            ("charges", original.get("budgetKey")),
            ("totals", key),
            ("groupTotals", original.get("groupRef")),
        ):
            if index in self.state.get(field, {}):
                self.state[field][index] = previous[field][index].copy()
                if field == "groupTotals" and key in self.state[field][index]:
                    self.state[field][index][key] = self.state[field][index][
                        key
                    ].copy()
        try:
            self._finish(ref, result)
        except BaseException:
            self.state, self.scopes = previous, scopes
            raise
        ledger.flush(self)

    def _finish(self, ref, result):
        row = self.state["active"].pop(ref).copy()
        row["requestRef"] = ref
        key = row["account"]
        status = result.get("status", 0)
        outcome = result.get(
            "outcome",
            (
                "ok"
                if status == 200
                else (
                    "unknown"
                    if result.get("reason") in ("incomplete", "connection")
                    else "failed"
                )
            ),
        )
        row.update(
            model=result.get("actualModel", row["model"]),
            outcome=outcome,
            attempts=result.get("attempts", 1),
            elapsed=result.get("elapsed"),
            firstMs=result.get("firstMs"),
            estimatedUsd=result.get("estimatedUsd"),
            priceVersion=result.get("priceVersion"),
        )
        for field, value in result.get("usage", {}).items():
            if field in (*ledger.COUNTERS, "total"):
                row[field] = number(value, 0, 2**53 - 1)
        if isinstance(result.get("observed"), dict):
            row["observed"] = {
                k: v
                for k, v in result["observed"].items()
                if k in ledger.COUNTERS and type(v) is int and 0 <= v < 2**53
            }
        now = self.clock()
        current_target = next(
            (
                a
                for a in self.config["accounts"].values()
                if a["id"] == key
                and (
                    a["credentialRevision"] == row["credentialRevision"]
                    if "credentialRevision" in row
                    else a["generation"] == row["generation"]
                )
            ),
            None,
        )
        self.state["switches"] = [
            switch | {"outcome": outcome}
            if switch.get("requestRef") == ref
            else switch
            for switch in self.state["switches"]
        ]
        tokens = row.pop("scopeKeys", self.scopes.get(key, ()))
        cred = row.pop("credentialKey", None)
        if cred and status in (401, 403):
            self.state["deniedCredentials"] = self.state.get(
                "deniedCredentials", {}
            ) | {cred: status}
        quota_scope.record(self, tokens, result, now)
        if current_target:
            if result.get("windows"):
                monitoring.merge_windows(
                    self.state,
                    key,
                    result["windows"],
                    "responseHeader",
                    row["model"],
                    row.get("ordinal", 0),
                )
            health = self.state["health"]
            # A delayed success cannot overrule a newer refusal or a shared
            # rate-limit window that is still active.
            prior = health.get(key, {})
            if (
                status == 200
                and not prior.get("blocked")
                and not prior.get("billing")
                and prior.get("until", 0) <= now
            ):
                health.pop(key, None)
            elif status in (401, 403):
                health[key] = prior | {
                    "blocked": current_target["credentialRevision"],
                    "permission": status == 403,
                    "reason": "credential" if status == 401 else "permission",
                }
            elif (
                row["attempts"]
                and (status >= 500 or status == 408 or outcome == "unknown")
                and not prior.get("blocked")
            ):
                delay = dict(
                    until=max(prior.get("until", 0), now + 30),
                    reason=result.get("reason") or "upstream",
                )
                if row.get("modelRef"):
                    delays = {
                        k: v
                        for k, v in self.state.get("modelCooldowns", {}).items()
                        if v["until"] > now
                    }
                    delays[row["modelRef"]] = delay
                    self.state["modelCooldowns"] = delays
                else:
                    health[key] = prior | delay
        fees.settle(self.state, row)
        row["reason"] = result.get("reason", "")
        if not row.get("reason") and outcome != "ok":
            row["reason"] = outcome
        totals = self.state["totals"].setdefault(key, {})
        scoped = {}
        if row.get("groupRef"):
            scoped = (
                self.state.setdefault("groupTotals", {})
                .setdefault(row["groupRef"], {})
                .setdefault(key, {})
            )
        for field, value in {
            "requests": 1,
            "successes": int(outcome == "ok"),
            "attempts": row["attempts"],
            "input": row.get("input"),
            "output": row.get("output"),
            "cacheRead": row.get("cacheRead"),
            "cacheWrite": row.get("cacheWrite"),
            "reasoning": row.get("reasoning"),
            "priced": int(row.get("estimatedUsd") is not None),
            "missing": int("input" not in row or "output" not in row),
            "estimatedUsd": row["estimatedUsd"],
        }.items():
            if value is not None:
                for bucket in (totals, scoped):
                    bucket[field] = bucket.get(field, 0) + value
        if totals.get("last", {}).get("ordinal", 0) <= row.get("ordinal", 0):
            totals["last"] = row
        if row.get("groupRef"):
            recent = self.state.setdefault("recent", {})
            if recent.get(row["groupRef"], {}).get("ordinal", 0) <= row.get(
                "ordinal", 0
            ):
                recent[row["groupRef"]] = row
        if (
            self.config["historyEnabled"]
            and not result.get("archived")
            and row.get("historyEpoch", 0) == self.config["historyEpoch"]
        ):
            row.setdefault("historyEpoch", 0)
            self.state["archiveIntent"] = row
        self._save("status.json", self.state)
