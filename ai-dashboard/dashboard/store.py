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

from . import fees, history, identity, rules
from .rules import Conflict, Invalid, number, require, text

CHANGES = frozenset(
    (
        *identity.ACTIONS,
        "account",
        "deleteAccount",
        "group",
        "deleteGroup",
        "grant",
        "revoke",
        "runtime",
        "clearHistory",
        "reconcile",
        "verifyBilling",
        "clearLogs",
        "bind",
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
        if k not in ("call", "billing", "digest", "id", "project", "team")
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
    ):
        self.clock = clock
        self.data = data
        self.key = key
        self.budget = quota.Budget(data, archive, overhead)
        self.history = history.History(archive, self.budget)
        self.path = data / "settings.json"
        self.config = rules.preferences(
            storage.encode(
                _load(self.path, rules.defaults(), rules.SETTINGS_LIMIT)
            )
        )
        self.prices = fees.load()
        if self.config["version"] < 3:
            cfg = copy.deepcopy(self.config)
            if cfg["version"] == 1:
                for g in cfg["groups"].values():
                    g.update(id=secrets.token_hex(8), **fees.policy({}))
                for grant in cfg["grants"].values():
                    grant.update(accountTotals=False, officialReadings=False)
            cfg["version"] = 3
            cfg["revision"] += 1
            rules.preferences(storage.encode(cfg))
            self._save(self.path.name, cfg, rules.SETTINGS_LIMIT)
            self.config = rules.preferences(self.path.read_bytes())
            require(cfg == self.config, "配置迁移回读失败")
        self.pending = {}
        self.seed = None
        self.audit = _load(data / "audit.json", {"items": []})["items"]
        for item in list(self.audit):
            if item.get("result") == "requested":
                item.setdefault("operationId", secrets.token_hex(12))
                self.complete(item["operationId"], "unknown")
        self.guard = _load(
            data / "guard.json", {"last": -1, "tries": 0, "until": 0}
        )
        self.state = _load(
            data / "status.json",
            {
                "readings": {},
                "health": {},
                "totals": {},
                "active": {},
                "gaps": 0,
                "switches": [],
            },
        )
        for ref in list(self.state["active"]):
            self.finish(
                ref, {"outcome": "unknown", "attempts": 1, "elapsed": None}
            )
        self.budget.event("start")

    @property
    def background(self) -> bool:
        """Returns the independent no-interface preference."""
        return self.config["backgroundEnabled"]

    def _save(self, name, data, limit=1 << 20):
        raw = storage.encode(data)
        require(len(raw) <= limit, "记录超出容量限制")
        with self.budget.write(len(raw)):
            storage.write(self.data / name, raw)

    def _commit(self, cfg):
        cfg["revision"] += 1
        rules.preferences(storage.encode(cfg))
        self._save(self.path.name, cfg, rules.SETTINGS_LIMIT)
        previous = self.config["accounts"]
        self.config = cfg
        if previous != cfg["accounts"]:
            for alias, a in previous.items():
                other = cfg["accounts"].get(alias, {})
                ref = a["id"]
                if a.get("call") != other.get("call") or other.get("id") != ref:
                    health = self.state["health"].get(ref, {})
                    if health.get("blocked"):
                        health.pop("blocked")
                        health.pop("permission", None)
                        if health.get("billing"):
                            health["reason"] = "billingUnknown"
                        elif health.get("until", 0) <= self.clock():
                            self.state["health"].pop(ref, None)
                    self.state.get("windows", {}).pop(ref, None)
                if other.get("id") != ref or any(
                    a.get(k) != other.get(k)
                    for k in ("call", "billing", "project")
                ):
                    self.state["readings"].pop(ref, None)
                if other.get("id") != ref:
                    for field in ("totals", "health"):
                        self.state[field].pop(ref, None)
            self._save("status.json", self.state)
        self.pending.clear()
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
            self.config["externalEnabled"]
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

    def requested(self, actor: str, cmd: dict) -> str:
        """Persist a redacted intent before executing an administrative action."""
        ref = secrets.token_hex(12)
        op = cmd.get("op")
        op = op if op in (*CHANGES, "refresh", "enroll") else "invalid"
        name = cmd.get("name")
        name = name if isinstance(name, str) else ""
        account = self.config["accounts"].get(name, {})
        group = self.config["groups"].get(name, {})
        target = (
            cmd.get("ref")
            if op == "revoke"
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
        entry = dict(
            at=int(self.clock()),
            op=op,
            by=actor,
            result="requested",
            operationId=ref,
            objectRef=target,
            revision=self.config["revision"],
        )
        items = [entry, *self.audit]
        if len(items) > 200:
            index = next(
                (
                    i
                    for i in reversed(range(len(items)))
                    if items[i]["result"] != "requested"
                ),
                None,
            )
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
            return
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
            self.pending[ref] = (actor, digest, now + 90)
            return {"challenge": ref, "operation": cmd["op"], "expiresIn": 90}
        current = self.pending.pop(cmd["challenge"], None)
        require(
            current and current[:2] == (actor, digest), "确认已失效或内容已变化"
        )
        self._verify(cmd.get("otp"))

    def _account(self, cfg, c):
        name = text(c["name"])
        old = cfg["accounts"].get(name, {})
        require(not old or c.get("ref") == old["id"], "别名已存在")
        target = c["target"]
        require(target in rules.PROVIDERS)
        scope = text(c["scope"])
        model = text(c["model"], rules.MODEL)
        ref = old.get("id") or secrets.token_hex(8)
        changed = old and (target != old["target"] or scope != old["scope"])
        if changed or (old and model != old["model"]):
            require(
                not any(name in g["members"] for g in cfg["groups"].values()),
                "请先将账号移出所有路由组",
            )
            ref = secrets.token_hex(8)
            old = {}
        item = dict(
            id=ref,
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
        for field in ("call", "billing", "project"):
            value = c.get(field)
            if value:
                item[field] = self._seal(value, ref + field)
            elif c.get("clear" + field.capitalize()) is not True and old.get(
                field
            ):
                item[field] = old[field]
        require(item.get("call") or item.get("billing"), "至少需要一种授权")
        require(
            not item.get("billing") or target != "gemini",
            "Gemini 仅接入项目调用用量",
        )
        if item.get("billing") and target == "xai":
            require(item.get("project"), "请填写团队标识")
        item["generation"] = old.get("generation", 0) + 1
        item["credentialRevision"] = old.get("credentialRevision", 0) + int(
            old.get("call") != item.get("call")
        )
        if "call" not in item:
            require(
                not any(
                    name in group["members"] for group in cfg["groups"].values()
                ),
                "请先移出调用组",
            )
        cfg["accounts"][name] = item

    def _group(self, cfg, c):
        name = text(c["name"], rules.MODEL)
        items = c["members"]
        require(
            type(items) is list
            and 1 <= len(items) <= 32
            and len(set(items)) == len(items)
        )
        require(all(a in cfg["accounts"] for a in items), "账号不存在")
        rows = [cfg["accounts"][a] for a in items]
        cross = len({(r["target"], r["model"]) for r in rows}) > 1
        require(
            not cross or c.get("mappingApproved") is True,
            "请确认跨平台或模型映射和费用范围",
        )
        require(all(r.get("call") for r in rows), "缺少调用授权")
        cfg["groups"][name] = dict(
            id=cfg["groups"].get(name, {}).get("id") or secrets.token_hex(8),
            members=items,
            auto=c.get("auto", False),
            selected=c.get("selected", items[0]),
            mappingApproved=cross,
            **fees.policy(c),
        )

    def command(self, c: dict, actor: str = "panel") -> dict:
        """Applies one checked command and returns only an allowed projection."""
        op = c.get("op")
        device = actor == "panel"
        # A preview issues only a challenge. Failed previews are audited too.
        if not device and "challenge" not in c and op in CHANGES:
            try:
                return self._approval(c, actor, False)
            except (Invalid, ValueError, TypeError):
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
            self.complete(ref, result)
            raise
        if op not in (
            *identity.ACTIONS,
            *rules.PRICE_ACTIONS,
            "webport",
        ):
            details = {}
            if op in ("account", "group"):
                details["objectRef"] = self.config[op + "s"][c["name"]]["id"]
            elif op == "grant":
                details["objectRef"] = reply["ref"]
            self.complete(ref, "ok", details)
        return reply | {"operationId": ref}

    def _apply(self, c, actor, device, op):
        if op == "enroll":
            require(device and c.get("confirmed") is True)
            seed = base64.b32encode(secrets.token_bytes(20)).decode()
            self.seed = (seed, time.monotonic() + 120)
            return {"enrollment": seed}
        require(op in CHANGES)
        if op == "bind":
            require(
                device and self.seed and self.seed[1] > time.monotonic(),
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
        if op in (*identity.ACTIONS, *rules.PRICE_ACTIONS):
            return {}
        cfg = copy.deepcopy(self.config)
        reply = {}
        if op == "bind":
            self._verify(c.get("otp"), self.seed[0])
            cfg["otp"] = self._seal(self.seed[0], "otp")
            self.seed = None
        elif op == "account":
            self._account(cfg, c)
        elif op == "group":
            self._group(cfg, c)
        elif op == "deleteAccount":
            name = c["name"]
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
                    and set(groups) <= cfg["groups"].keys()
                )
            )
            require(role != "admin" or cfg["otp"], "管理授权需要绑定验证器")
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
            a = cfg["accounts"][c["name"]]
            require(
                c.get("ref") == a["id"] and c.get("verified") is True,
                "需先核对官方账单",
            )
            health = self.state["health"].copy()
            h = health.get(a["id"], {}).copy()
            require(h.get("billing"), "无待核验计费状态")
            h.pop("billing")
            if not h.get("blocked") and h.get("until", 0) <= self.clock():
                health.pop(a["id"])
            else:
                h["reason"] = "credential" if h.get("blocked") else "limit"
                health[a["id"]] = h
            self._save("status.json", self.state | {"health": health})
            self.state["health"] = health
        elif op == "reconcile":
            group = cfg["groups"][c["name"]]
            period = text(c["period"], re.compile(r"[0-9]{4}-[0-9]{2}"))
            key = group["id"] + "/" + period
            ledger = self.state["charges"][key]
            require(
                c.get("verified") is True
                and ledger.get("unknown")
                and ledger["unknown"] == c.get("unknownMicros"),
                "请核对待结算金额",
            )
            amount = number(c["actualMicros"], 0, 2**53 - 1)
            charges = self.state["charges"] | {
                key: dict(used=ledger.get("used", 0) + amount, unknown=0)
            }
            self._save("status.json", self.state | {"charges": charges})
            self.state["charges"] = charges
        elif op == "clearLogs":
            reply.update(self.budget.clear())
        elif op == "clearHistory":
            self.history.clear()
        self._commit(cfg)
        return reply | {"revision": cfg["revision"]}

    def statistics(self, proof: str, filters=None) -> dict:
        """Revalidate grants at the writer, including changes during queueing."""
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
        for name in sorted(allowed):
            a = cfg["accounts"][name]
            ref = a["id"]
            include_reading = groups is None or (
                grant.get("officialReadings") and ref in explicit
            )
            if include_reading:
                reading = copy.deepcopy(self.state["readings"].get(ref, {}))
                for item in reading.values():
                    if isinstance(item, dict):
                        item["stale"] = (
                            bool(item.get("error"))
                            or now - item.get("success", 0) > a["period"]
                        )
                if reading:
                    reading["stale"] = bool(reading.get("error")) or (
                        now - reading.get("success", 0) > a["period"]
                    )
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
                accounts[name] = dict(
                    ref=ref, target=a["target"], model=a["model"], usage=usage
                )
                if include_reading:
                    accounts[name].update(
                        reading=reading,
                        windows=self.state.get("windows", {}).get(ref, []),
                    )
                continue
            accounts[name] = _hidden(a, ref) | dict(
                credentialType="apiKey",
                renewable=False,
                remoteRevocation=False,
                accessStatus=(
                    "disabled"
                    if not a["enabled"]
                    else (
                        "denied"
                        if self.state["health"].get(ref, {}).get("blocked")
                        else (
                            "missing"
                            if not a.get("call")
                            else (
                                "modelVisible"
                                if reading.get("model", {}).get("available")
                                and not reading["model"].get("stale")
                                else "unverified"
                            )
                        )
                    )
                ),
                callable=bool(a.get("call")),
                billable=bool(a.get("billing")),
                reading=reading,
                windows=self.state.get("windows", {}).get(ref, []),
                health=self.state["health"].get(ref, {}),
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
                        recent=self.state.get("recent", {}).get(r),
                        lastTarget=self.state.get("lastTargets", {}).get(r),
                    )
                )
                for n, r in routes.items()
            },
            active=[
                {"group": r["group"], "ref": r["account"], "model": r["model"]}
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
                otpBound=bool(cfg["otp"]),
                priceVersion=self.prices[0],
                subscriptions={
                    name: dict(
                        url=url,
                        status="blocked",
                        reason=rules.RESTRICTIONS[name],
                        canLogin=name in identity.ADAPTERS,
                        usage=False,
                        invoke=False,
                        switch=False,
                    )
                    for name, url in rules.SITES.items()
                },
                audit=self.audit[:30],
                auditCount=len(self.audit),
                grants=[_hidden(g, k) for k, g in cfg["grants"].items()],
                switches=self.state["switches"],
                gaps=self.state["gaps"],
            )
        return result

    def query(self, filters: dict, groups=None, grant=None) -> dict:
        """Keep old unassigned rows out of every group-only view."""
        require(type(filters) is dict)
        allow = refs = None
        if groups is not None:
            refs = [self.config["groups"][n]["id"] for n in groups]
            allow = [
                a["ref"] for a in self.snapshot(groups)["accounts"].values()
            ]
            if grant and grant.get("accountTotals"):
                allow = list(set(allow) & set(grant["accountRefs"]))
                refs = None
        if filters.get("project"):
            filters = filters | {"project": self._project(filters["project"])}
        return self.history.query(filters, allow, refs)

    def _shared_limit(self, a: dict, b: dict) -> bool:
        """Groups aliases of the same project even after an alias rename."""
        if (
            rules.PROVIDERS[a["target"]].split()[0]
            != rules.PROVIDERS[b["target"]].split()[0]
        ):
            return False
        if a["scope"] == b["scope"]:
            return True
        for k in ("call", "project"):
            if (
                a.get(k)
                and b.get(k)
                and hmac.compare_digest(
                    self.open_field(a[k], a["id"] + k),
                    self.open_field(b[k], b["id"] + k),
                )
            ):
                return True
        return False

    def begin(
        self, proof: str, source: str, name: str, stream: bool, body: dict
    ) -> tuple:
        """Pins exactly one authorized target before any network operation."""
        _, groups = self.authorize(proof, "invoke")
        require(name in groups, "模型未获授权")
        cfg = self.config
        g = cfg["groups"][name]
        now = self.clock()
        order = g["members"] if g["auto"] else [g["selected"]]
        active = self.state["active"]
        require(len(active) < 4, "并发已满")
        skipped = []
        for alias in order:
            a = cfg["accounts"][alias]
            health = self.state["health"].get(a["id"], {})
            if (
                a["enabled"]
                and health.get("blocked")
                and (
                    health.get("permission")
                    or health.get("reason") == "permission"
                )
            ):
                raise Invalid("项目权限不足，需重新授权")
            if (
                not a["enabled"]
                or not a.get("call")
                or health.get("until", 0) > now
                or health.get("billing")
                or (
                    health.get("blocked")
                    and health["blocked"] == a["credentialRevision"]
                )
            ):
                skipped.append(health.get("reason", "disabled"))
                continue
            hold, problem = fees.reserve(
                self.prices, self.state, g, a, now, body
            )
            if problem:
                skipped.append(problem)
                continue
            secret = self.open_field(a["call"], a["id"] + "call")
            ref = secrets.token_hex(12)
            row = dict(
                account=a["id"],
                vendor=a["target"],
                model=a["model"],
                stamp=int(now),
                group=name,
                groupRef=g["id"],
                project=self._project(a["scope"]),
                generation=a["generation"],
                **hold,
            )
            active[ref] = row
            switches = self.state["switches"]
            try:
                last = self.state.setdefault("lastTargets", {}).get(g["id"])
                if last != a["id"] and (last or alias != order[0]):
                    self.state["switches"] = [
                        dict(
                            stamp=int(now),
                            group=name,
                            actual=a["id"],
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
                self._save("status.json", self.state)
            except Exception:
                del active[ref]
                self.state["switches"] = switches
                if last is None:
                    self.state["lastTargets"].pop(g["id"], None)
                else:
                    self.state["lastTargets"][g["id"]] = last
                raise
            return ref, dict(
                source=source,
                target=a["target"],
                proof=secret,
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
        previous = self.state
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
            self.state = previous
            raise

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
        row.update(result.get("usage", {}))
        now = self.clock()
        current_target = next(
            (
                a
                for a in self.config["accounts"].values()
                if a["id"] == key and a["generation"] == row["generation"]
            ),
            None,
        )
        if current_target:
            if result.get("windows"):
                self.state.setdefault("windows", {})[key] = [
                    win | dict(source="responseHeader", model=row["model"])
                    for win in result["windows"]
                ]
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
            elif status == 402 or result.get("reason") in (
                "exhausted",
                "spendLimit",
                "billingUnknown",
            ):
                reason = result.get("reason", "")
                if reason not in ("exhausted", "spendLimit"):
                    reason = "billingUnknown"
                for a in self.config["accounts"].values():
                    if self._shared_limit(a, current_target):
                        prev = health.get(a["id"], {})
                        health[a["id"]] = prev | {
                            "billing": True,
                            "reason": reason,
                        }
            elif status == 429:
                wait = max(1, result.get("retryAfter", 60))
                for a in self.config["accounts"].values():
                    if self._shared_limit(a, current_target):
                        prev = health.get(a["id"], {})
                        health[a["id"]] = prev | {
                            "until": max(prev.get("until", 0), int(now + wait)),
                            "reason": (
                                prev.get("reason")
                                if prev.get("blocked") or prev.get("billing")
                                else "limit"
                            ),
                        }
            elif (status >= 500 or outcome == "unknown") and not prior.get(
                "blocked"
            ):
                health[key] = prior | {
                    "until": max(prior.get("until", 0), int(now + 30)),
                    "reason": (
                        prior.get("reason")
                        if prior.get("billing")
                        else result.get("reason", "upstream")
                    ),
                }
        fees.settle(self.state, row)
        row["reason"] = result.get("reason", "")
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
            "estimatedUsd": row["estimatedUsd"],
        }.items():
            if value is not None:
                for bucket in (totals, scoped):
                    bucket[field] = bucket.get(field, 0) + value
        totals["last"] = row
        if row.get("groupRef"):
            self.state.setdefault("recent", {})[row["groupRef"]] = row
        if self.config["historyEnabled"]:
            try:
                self.history.add(row)
            except (OSError, history.sqlite3.Error):
                self.state["gaps"] += 1
        self._save("status.json", self.state)
