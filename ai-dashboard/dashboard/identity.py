"""Device-owned authorization jobs, independent of the management browser.

Adapters must be compiled into the reviewed application. No configuration,
HTTP command or browser may register one or supply a callback destination.
"""

from __future__ import annotations

import asyncio
import copy
import hmac
import json
import secrets
from dataclasses import dataclass
from typing import Protocol
from urllib.parse import urlsplit

from . import rules


@dataclass(frozen=True, repr=False)
class Grant:
    """Provider-verified subject in one workspace and a rotating token pair."""

    subject: str
    access: str
    renewal: str
    expires: int
    workspace: str = ""
    permissions: tuple[str, ...] = ()
    models: tuple[str, ...] = ()


class Adapter(Protocol):
    """An admitted adapter owns all official endpoints and callback checks."""

    origin: str
    protocols: tuple[str, ...]
    switch: bool

    async def read(self, proof: str, model: str) -> dict:
        """Retrieve plan and quota windows within the authorized workspace."""
        ...

    async def infer(
        self,
        proof: str,
        source: str,
        model: str,
        stream: bool,
        body: dict,
        emit,
    ) -> dict:
        """Validate the approved format, emit once and return terminal usage."""
        ...

    async def start(self, nonce: str) -> tuple[str, str]:
        """Return a verification URL and a private transaction handle."""
        ...

    async def receive(self, handle: str, nonce: str) -> Grant:
        """Await verified completion on the device, including scope checks."""
        ...

    async def renew(self, renewal: str) -> Grant:
        """Exchange the previous refresh token once."""
        ...

    async def revoke(self, renewal: str) -> bool:
        """Return true only after a confirmed upstream revocation."""
        ...


# Until a vendor meets the device and permission requirements there is no
# credential reader, login listener or network side effect for that vendor.
ADAPTERS: dict[str, Adapter] = {}
ACTIONS = ("linkStart", "linkCancel", "linkRevoke", "linkRenew")


TARGETS = dict(
    OpenAI="responses", Claude="messages", Antigravity="gemini", Grok="xai"
)


def profile(provider: str) -> dict:
    """Expose only capabilities implemented by an admitted vendor adapter."""
    adapter = ADAPTERS.get(provider)
    allowed = adapter is not None
    usage = allowed and callable(getattr(adapter, "read", None))
    invoke = allowed and callable(getattr(adapter, "infer", None))
    return dict(
        url=rules.SITES[provider],
        canLogin=allowed,
        usage=usage,
        invoke=invoke,
        switch=invoke and getattr(adapter, "switch", False) is True,
        status="available" if allowed else "blocked",
        reason="" if allowed else rules.RESTRICTIONS[provider],
    )


def subject(cfg: dict, ref: str) -> dict | None:
    """Locate a registration by immutable identity, independent of its name."""
    return next((i for i in cfg["identities"].values() if i["id"] == ref), None)


def permitted(board, entry: dict, action: str) -> bool:
    """Check vendor scope, expiry and permitted models."""
    item = subject(board.config, entry["identityRef"])
    return bool(
        item
        and item["status"] == "valid"
        and board.time_valid()
        and item["expires"] > board.clock()
        and TARGETS[item["provider"]] == entry["target"]
        and profile(item["provider"])[action]
        and action in item.get("permissions", ())
        and entry["model"] in item.get("models", ())
    )


def dispatch(board, entry: dict, action: str) -> dict:
    """Use only a temporary credential from the subscription adapter."""
    rules.require(permitted(board, entry, action), "订阅权限或有效期不足")
    item = subject(board.config, entry["identityRef"])
    return dict(
        adapter=ADAPTERS[item["provider"]],
        proof=board.open_field(item["access"], item["id"] + "access"),
    )


async def read(job: dict) -> dict:
    """Limit subscription observations to approved, non-identifying fields."""
    async with asyncio.timeout(30):
        answer = await job["adapter"].read(job["proof"], job["model"])
    if answer["status"] != 200:
        return {
            "status": answer["status"],
            "retryAfter": answer.get("retryAfter", 60),
        }
    windows = answer["windows"]
    rules.require(isinstance(windows, list) and 1 <= len(windows) <= 32)
    safe = []
    for item in windows:
        row = {
            "unit": rules.text(item["unit"]),
            "period": rules.text(item["period"]),
        }
        for field in ("remaining", "limit", "reset", "observed"):
            if field in item:
                row[field] = rules.number(item[field], 0, 2**53 - 1)
        if "usedPercent" in item:
            n = item["usedPercent"]
            rules.require(type(n) in (int, float) and 0 <= n <= 100)
            row["usedPercent"] = n
        if "bucket" in item:
            row["bucket"] = rules.text(item["bucket"])
        rules.require("remaining" in row or "usedPercent" in row)
        safe.append(row)
    return dict(status=200, windows=safe, plan=rules.text(answer["plan"]))


class _Reply:
    """Hold the final event until the adapter confirms its counts."""

    def __init__(self, job, emit):
        self.emit = emit
        self.source = job["source"]
        self.stream = job["stream"]
        self.terminal = None
        self.stopped = False
        self.counts = {}
        self.size = 0

    def _observe(self, wire, fields):
        if wire is None:
            return
        rules.require(type(wire) is dict)
        for field, key in fields.items():
            if field in wire:
                value = rules.number(wire[field], 0, 1 << 40)
                rules.require(value >= self.counts.get(key, 0))
                self.counts[key] = value

    def _finished(self, event):
        if self.source == "chat" and event == "[DONE]":
            rules.require(self.stream and self.stopped)
            return True
        rules.require(type(event) is dict and event and not event.get("error"))
        label = event.get("type")
        rules.require(
            label not in ("error", "response.failed", "response.incomplete")
        )
        if self.source == "chat":
            self._observe(
                event.get("usage"),
                {"prompt_tokens": "input", "completion_tokens": "output"},
            )
            choices = event.get("choices")
            rules.require(type(choices) is list and len(choices) <= 1)
            if choices and choices[0].get("finish_reason"):
                self.stopped = True
            return not self.stream and self.stopped
        if self.source == "gemini":
            rows = event.get("candidates", [])
            rules.require(type(rows) is list and len(rows) <= 1)
            self._observe(
                event.get("usageMetadata"),
                {
                    "promptTokenCount": "input",
                    "candidatesTokenCount": "output",
                    "thoughtsTokenCount": "reasoning",
                },
            )
            return bool(rows and rows[0].get("finishReason"))
        if self.source == "responses":
            reply = event.get("response", {}) if self.stream else event
            self._observe(
                reply.get("usage"),
                {"input_tokens": "input", "output_tokens": "output"},
            )
            return (not self.stream or label == "response.completed") and (
                reply.get("status") == "completed"
                and type(reply.get("output")) is list
            )
        rules.require(self.source == "messages")
        msg = event.get("message", event)
        self._observe(
            msg.get("usage"),
            {
                "input_tokens": "input",
                "output_tokens": "output",
                "cache_read_input_tokens": "cacheRead",
                "cache_creation_input_tokens": "cacheWrite",
            },
        )
        if not self.stream:
            return label == "message" and bool(msg.get("stop_reason"))
        if label == "message_delta" and event.get("delta", {}).get(
            "stop_reason"
        ):
            self.stopped = True
        return label == "message_stop" and self.stopped

    async def accept(self, event):
        rules.require(self.terminal is None)
        raw = json.dumps(event, ensure_ascii=False, allow_nan=False).encode()
        self.size += len(raw)
        rules.require(self.size <= 4 << 20)
        if self._finished(event):
            self.terminal = copy.deepcopy(event)
        else:
            rules.require(
                self.stream
                and event.get("type")
                not in ("message_stop", "response.completed")
            )
            await self.emit(event)

    def normalized(self):
        result = self.counts.copy()
        if self.source == "messages" and "input" in result:
            result["input"] += result.get("cacheRead", 0) + result.get(
                "cacheWrite", 0
            )
        if self.source == "gemini" and "output" in result:
            result["output"] += result.get("reasoning", 0)
        return result


async def invoke(job: dict, emit) -> dict:
    """Route once through the admitted adapter. Never infer missing usage."""
    reply = _Reply(job, emit)
    try:
        async with asyncio.timeout(185):
            result = await job["adapter"].infer(
                job["proof"],
                job["source"],
                job["model"],
                job["stream"],
                job["body"],
                reply.accept,
            )
        rules.require(
            type(result) is dict
            and type(result.get("attempts")) is int
            and result["attempts"] == 1
        )
        status = rules.number(result["status"], 200, 599)
        if status != 200:
            rules.require(status >= 400 and reply.size == 0)
            failure = {"status": status, "attempts": 1}
            if "retryAfter" in result:
                failure["retryAfter"] = rules.number(
                    result["retryAfter"], 0, 2**31 - 1
                )
            if result.get("reason") in (
                "exhausted",
                "spendLimit",
                "billingUnknown",
                "timeout",
                "permission",
                "limit",
                "connection",
            ):
                failure["reason"] = result["reason"]
            return failure
        rules.require(
            reply.terminal is not None and result.get("outcome", "ok") == "ok"
        )
        usage = result["usage"]
        rules.require(
            type(usage) is dict and "input" in usage and "output" in usage
        )
        counts = {
            k: rules.number(usage[k], 0, 2**53 - 1)
            for k in (
                "input",
                "output",
                "cacheRead",
                "cacheWrite",
                "reasoning",
                "total",
            )
            if k in usage
        }
        observed = reply.normalized()
        total = counts["input"] + counts["output"]
        rules.require(
            "input" in observed
            and "output" in observed
            and all(counts.get(k) == v for k, v in observed.items())
            and counts.get("total", total) == total
            and counts.get("reasoning", 0) <= counts["output"]
            and counts.get("cacheRead", 0) + counts.get("cacheWrite", 0)
            <= counts["input"]
        )
        model = rules.text(result.get("actualModel", job["model"]), rules.MODEL)
        rules.require(model == job["model"])
        await emit(reply.terminal)
        return dict(status=200, attempts=1, usage=counts, actualModel=model)
    except (
        ValueError,
        TypeError,
        KeyError,
        AttributeError,
        IndexError,
        OverflowError,
        OSError,
        EOFError,
        RecursionError,
    ):
        return dict(
            status=502,
            attempts=1,
            reason="incomplete",
            outcome="unknown",
            observed=reply.normalized(),
        )


class Identity:
    """Single flight per alias. Keep authorization links out of snapshots."""

    def __init__(self, control):
        self.control = control
        self.board = control.board
        self.tasks = {}
        self.retry = {}
        self.checking = asyncio.Lock()

    def view(self) -> dict:
        """Return aliases, providers and lifetimes with no login material."""
        result = {}
        now = self.board.clock()
        for name, item in self.board.config["identities"].items():
            state = item["status"]
            if state in ("valid", "failed"):
                if item["expires"] <= now:
                    state = "expired"
                elif state == "valid" and item["expires"] <= now + 300:
                    state = "expiring"
            result[name] = dict(
                provider=item["provider"],
                status=state,
                expires=item.get("expires"),
                ref=item["id"],
                permissions=item.get("permissions", []),
                models=item.get("models", []),
            )
        for name in self.tasks:
            result.setdefault(name, {"status": "pending"})["pending"] = True
        return result

    def _write(self, name, old, provider, ref, result):
        cfg = copy.deepcopy(self.board.config)
        rules.require(cfg["identities"].get(name) == old, "授权已经变更")
        if isinstance(result, Grant):
            rules.require(
                result.subject
                and "\0" not in result.subject
                and "\0" not in result.workspace
                and result.expires > self.board.clock()
            )
            subject = hmac.digest(
                self.board.key,
                (
                    result.subject
                    if not result.workspace
                    else result.subject + "\0" + result.workspace
                ).encode(),
                "sha256",
            ).hex()
            if old:
                rules.require(
                    old["subject"] == subject and old["provider"] == provider,
                    "账号或工作区不一致",
                )
            rules.require(
                not set(result.permissions) - {"usage", "invoke", "switch"}
                and len(result.models) <= 64
            )
            rules.require(
                not any(
                    other["provider"] == provider
                    and other["subject"] == subject
                    and other["id"] != ref
                    for other in cfg["identities"].values()
                ),
                "该工作区已登记",
            )
            item = dict(
                id=ref,
                permissions=sorted(set(result.permissions)),
                models=[rules.text(m, rules.MODEL) for m in result.models],
                provider=provider,
                subject=subject,
                status="valid",
                expires=rules.number(result.expires, 1, 2**53 - 1),
                access=self.board._seal(result.access, ref + "access"),
                renewal=self.board._seal(result.renewal, ref + "renewal"),
            )
        else:
            item = old | {"status": result}
            if result == "revoked":
                for key in ("access", "renewal", "expires"):
                    item.pop(key, None)
        for account in cfg["accounts"].values():
            if account.get("identityRef") == ref:
                # Renewal must not erase current quota evidence. Terminal
                # revocation or a different grant scope invalidates it.
                preserve = (
                    isinstance(result, Grant)
                    and old
                    and old.get("permissions") == item["permissions"]
                    and old.get("models") == item["models"]
                )
                fields = (
                    ("generation", "credentialRevision")
                    if preserve
                    else ("generation", "credentialRevision", "reportRevision")
                )
                for key in fields:
                    account[key] = account.get(key, 0) + 1
        cfg["identities"][name] = item
        self.board._commit(cfg)

    async def run(self, cmd: dict, actor: str, operation: str) -> dict:
        """Accept one approved job, returning only the official sign-in URL."""
        op = cmd["op"]
        try:
            name = rules.text(cmd["name"])
            rules.require(
                self.board.time_valid() or op in ("linkCancel", "linkRevoke"),
                "设备时钟待同步",
            )
            if op == "linkCancel":
                task = self.tasks.get(name)
                rules.require(task is not None, "没有待取消授权")
                rules.require(task.get_name() == "linkStart", "只能取消登录")
                task.cancel()
                await asyncio.gather(task, return_exceptions=True)
                await self.control._ordered(
                    self.board.complete, operation, "ok"
                )
                return {"cancelled": True}
            old = self.board.config["identities"].get(name)
            rules.require(name not in self.tasks, "授权任务执行中")
            rules.require(
                op == "linkStart" or (old and old.get("renewal")),
                "没有可用授权",
            )
            rules.require(
                old
                or len(self.board.config["identities"]) + len(self.tasks) < 64
            )
            provider = old["provider"] if old else cmd["provider"]
            if old:
                rules.require(
                    op != "linkRenew" or old["status"] in ("valid", "failed"),
                    "撤销结果待核对",
                )
                rules.require(
                    cmd.get("ref") == old["id"]
                    and cmd.get("provider", provider) == provider
                )
            rules.require(
                provider in ADAPTERS and provider in rules.SITES,
                "尚未获准设备授权",
            )
            adapter = ADAPTERS[provider]
            ref = old["id"] if old else secrets.token_hex(8)
            if op == "linkRevoke":
                # On power loss the registration must stay blocked.
                await self.control._ordered(
                    self._write, name, old, provider, ref, "unknown"
                )
                old = self.board.config["identities"][name]
            started = asyncio.get_running_loop().create_future()
        except Exception:
            await self.control._ordered(
                self.board.complete, operation, "denied"
            )
            raise

        async def task():
            status = "failed"
            update = self.control._ordered
            try:
                async with asyncio.timeout(300 if op == "linkStart" else 30):
                    if op == "linkStart":
                        nonce = secrets.token_urlsafe(32)
                        link, handle = await adapter.start(nonce)
                        parsed = urlsplit(link)
                        rules.require(
                            parsed.scheme == "https"
                            and parsed.netloc == adapter.origin
                            and not parsed.username
                            and not parsed.fragment
                        )
                        started.set_result(link)
                        result = await adapter.receive(handle, nonce)
                    else:
                        token = self.board.open_field(
                            old["renewal"], ref + "renewal"
                        )
                        started.set_result("")
                        if op == "linkRenew":
                            result = await adapter.renew(token)
                        else:
                            result = (
                                "revoked"
                                if await adapter.revoke(token)
                                else "unknown"
                            )
                    if op != "linkRevoke":
                        rules.require(isinstance(result, Grant))
                        if op == "linkRenew":
                            rules.require(
                                set(result.permissions)
                                <= set(old.get("permissions", []))
                                and set(result.models)
                                <= set(old.get("models", [])),
                                "授权范围变化，请重新确认",
                            )
                    await update(self._write, name, old, provider, ref, result)
                    status = "unknown" if result == "unknown" else "ok"
                    if op == "linkRenew":
                        self.retry[name] = self.board.clock() + 60
                    else:
                        self.retry.pop(name, None)
            except asyncio.CancelledError:
                status = "cancelled" if op == "linkStart" else "unknown"
            except Exception:
                if op != "linkStart":
                    self.retry[name] = self.board.clock() + 300
                    try:
                        failure = "unknown" if op == "linkRevoke" else "failed"
                        await update(
                            self._write, name, old, provider, ref, failure
                        )
                        status = failure
                    except Exception:
                        status = "unknown"
            finally:
                if not started.done():
                    started.set_result(None)
                try:
                    await update(
                        self.board.complete,
                        operation,
                        status,
                        {"objectRef": ref},
                    )
                finally:
                    self.tasks.pop(name, None)
                    self.control.notify()

        self.tasks[name] = asyncio.create_task(task(), name=op)
        url = await asyncio.shield(started)
        rules.require(url is not None, "授权发起失败")
        return {
            "operationId": operation,
            "started": True,
            "verificationUrl": url,
        }

    async def due(self) -> None:
        """Renew only previously granted identities with an admitted adapter."""
        if self.checking.locked() or not self.board.time_valid():
            return
        async with self.checking:
            await self._renew_due()

    async def _renew_due(self):
        now = self.board.clock()
        for name, item in self.board.config["identities"].items():
            if (
                name not in self.tasks
                and item["provider"] in ADAPTERS
                and item["status"] in ("valid", "failed")
                and item["expires"] <= now + 300
                and self.retry.get(name, 0) <= now
            ):
                cmd = dict(op="linkRenew", name=name, ref=item["id"])
                ref = await self.control._ordered(
                    self.board.requested, "scheduler", cmd
                )
                await self.run(cmd, "scheduler", ref)
