"""Device-owned authorization jobs, independent of the management browser.

Adapters must be compiled into the reviewed application. No configuration,
HTTP command or browser may register one or supply a callback destination.
"""

from __future__ import annotations

import asyncio
import copy
import hmac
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


class Adapter(Protocol):
    """An admitted adapter owns all official endpoints and callback checks."""

    origin: str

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
            )
        for name in self.tasks:
            result.setdefault(name, {})["pending"] = True
        return result

    def _write(self, name, old, provider, ref, result):
        cfg = copy.deepcopy(self.board.config)
        rules.require(cfg["identities"].get(name) == old, "授权已经变更")
        if isinstance(result, Grant):
            rules.require(
                result.subject and result.expires > self.board.clock()
            )
            subject = hmac.digest(
                self.board.key, result.subject.encode(), "sha256"
            ).hex()
            if old:
                rules.require(
                    old["subject"] == subject and old["provider"] == provider,
                    "账号或工作区不一致",
                )
            item = dict(
                id=ref,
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
        cfg["identities"][name] = item
        self.board._commit(cfg)

    async def run(self, cmd: dict, actor: str, operation: str) -> dict:
        """Accept one approved job, returning only the official sign-in URL."""
        op = cmd["op"]
        try:
            name = rules.text(cmd["name"])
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
        if self.checking.locked():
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
