"""Ephemeral, browser-owned conversations with official desktop clients.

A client process owns its login, workspace, approvals and conversation. This
module never registers a model, reads a login file, or contacts a provider.
"""

from __future__ import annotations

import asyncio
import hashlib
import ipaddress
import json
import re
import secrets
import time

from . import rules

AUTH = "Authorization"
# Only documented, authenticated transports may reach a desktop. Capability
# discovery never reads workstation credentials or initiates a connection.
RESTRICTED = {
    "claude": ("Claude Code", "远程操作限官方入口，未核实第三方会话与查额授权"),
    "antigravity": ("Antigravity", "须由官方运行环境持有权益，缺少受信远程查额接口"),
    "grok": ("Grok Build", "缺少合作伙伴授权及本人会话额度接口"),
    "orca": ("Orca", "账号读取限电脑本机，不能通过远端配对码读取"),
}


def capabilities() -> list[dict]:
    """List adapter availability separately from a verified subscription."""
    return [
        dict(client="codex", name="Codex", connect=True, verified=False,
             reason="需要受信任的 WSS 入口和专用连接凭据，仅合成验证"),
        *(dict(client=key, name=title, connect=False, verified=False,
               reason=reason) for key, (title, reason) in RESTRICTED.items()),
    ]


def _endpoint(peer: str, port: int) -> str:
    """Only the authenticated browser's own LAN host can be paired."""
    try:
        addr = ipaddress.IPv4Address(peer)
    except ValueError:
        raise rules.Invalid("请从配对电脑的局域网地址访问") from None
    # RFC 1918 only. is_private also includes loopback and reserved hosts.
    first, second = addr.packed[:2]
    rules.require(
        first == 10 or (first == 172 and 16 <= second <= 31)
        or (first == 192 and second == 168),
        "仅支持局域网电脑",
    )
    rules.number(port, 1024, 65535)
    return f"wss://{addr}:{port}/"


def windows(result: dict) -> list[dict]:
    """Keep only observed limits. Never turn missing data into free quota."""
    rows = []
    buckets = result.get("rateLimitsByLimitId")
    if not buckets:
        buckets = {"codex": result.get("rateLimits")}
    rules.require(type(buckets) is dict and len(buckets) <= 16)
    for key, bucket in buckets.items():
        if not isinstance(bucket, dict):
            continue
        for field in ("primary", "secondary"):
            entry = bucket.get(field)
            if type(entry) is not dict:
                continue
            used = entry.get("usedPercent")
            mins = entry.get("windowDurationMins")
            reset = entry.get("resetsAt")
            if (
                type(used) not in (int, float) or not 0 <= used <= 100
                or type(mins) is not int or not 0 < mins <= 525600
                or type(reset) is not int or not 0 < reset < 2**40
            ):
                continue
            rows.append(dict(
                bucket=key if re.fullmatch(r"[\w.-]{1,40}", key) else field,
                minutes=mins, used=used, reset=reset,
            ))
    return rows


class Codex:
    """A single managed ChatGPT session over an authenticated TLS socket."""

    def __init__(self, sock):
        self.sock = sock
        self.seq = 0
        self.subject = None
        self.thread = None

    @classmethod
    async def connect(cls, peer: str, port: int, token: str):
        """Authenticate the client endpoint without handling ChatGPT tokens."""
        from tornado import httpclient, websocket

        url = _endpoint(peer, port)
        rules.require(
            isinstance(token, str) and re.fullmatch(r"[!-~]{16,1024}", token),
            "请填写电脑端的连接凭据",
        )
        request = httpclient.HTTPRequest(
            url, headers={AUTH: "Bearer " + token},
            connect_timeout=5, request_timeout=10, validate_cert=True,
            follow_redirects=False,
        )
        sock = await websocket.websocket_connect(
            request, max_message_size=1 << 20,
        )
        client = cls(sock)
        try:
            await client._call("initialize", {
                "clientInfo": {"name": "nanokvm_dashboard", "version": "1.0.0"},
            })
            await sock.write_message({"method": "initialized"})
            await client.account()
            return client
        except BaseException:
            sock.close()
            raise

    async def _next(self):
        raw = await self.sock.read_message()
        rules.require(isinstance(raw, str), "电脑端连接已关闭")
        msg = json.loads(raw)
        rules.require(type(msg) is dict)
        # Permission prompts belong to the desktop. Never synthesize consent.
        if "id" in msg and "method" in msg:
            raise rules.Invalid("请在电脑上处理客户端请求")
        return msg

    async def _call(self, method, params):
        self.seq += 1
        await self.sock.write_message(
            {"id": self.seq, "method": method, "params": params}
        )
        while True:
            msg = await self._next()
            if msg.get("id") == self.seq:
                rules.require(
                    "error" not in msg and type(msg.get("result")) is dict,
                    "客户端未完成请求",
                )
                return msg["result"]

    async def account(self):
        """Reject API keys, absent logins and account changes between turns."""
        user = (await self._call("account/read", {"refreshToken": False})).get(
            "account"
        )
        rules.require(
            type(user) is dict and user.get("type") == "chatgpt"
            and isinstance(user.get("email"), str) and user["email"],
            "请在电脑端使用 ChatGPT 账号登录",
        )
        subject = hashlib.sha256(json.dumps(
            [user["email"], user.get("workspaceId"), user.get("accountId")]
        ).encode()).digest()
        rules.require(self.subject in (None, subject), "电脑账号已变化，请重新配对")
        self.subject = subject

    async def usage(self):
        """Read the official client's current windows."""
        await self.account()
        data = await self._call("account/rateLimits/read", {})
        # A workstation switch during a read must not move quota to another
        # session. The same check applies to a completed turn.
        await self.account()
        return windows(data)

    async def turn(self, text: str) -> str:
        """Submit exactly one user message. Ignore other threads and tool data."""
        await self.account()
        if not self.thread:
            result = await self._call("thread/start", {"ephemeral": True})
            self.thread = result["thread"]["id"]
            rules.require(type(self.thread) is str and self.thread)
        result = await self._call("turn/start", {
            "threadId": self.thread,
            "input": [{"type": "text", "text": text}],
        })
        turn = result["turn"]["id"]
        rules.require(type(turn) is str and turn)
        answer = ""
        while True:
            event = await self._next()
            params = event.get("params") or {}
            if params.get("threadId") != self.thread:
                continue
            if event.get("method") == "item/completed" and params.get("turnId") == turn:
                item = params["item"]
                if item.get("type") == "agentMessage":
                    answer = item["text"]
                    rules.require(type(answer) is str and len(answer) <= 32768)
            if event.get("method") == "turn/completed" and params["turn"]["id"] == turn:
                rules.require(
                    params["turn"].get("status") == "completed" and answer.strip(),
                    "回复未完成，请在电脑端核对",
                )
                await self.account()
                return answer


class Sessions:
    """No credential, conversation text or client address goes to storage."""

    def __init__(self):
        self.entries = {}
        self.pending = {}
        self.selected = None
        self.generation = 0

    def close(self, ref=None):
        """Drop registered sessions and invalidate delayed results."""
        if ref is None:
            self.generation += 1
        for key in list(self.entries) if ref is None else [ref]:
            item = self.entries.pop(key, None)
            if item:
                item["timer"].cancel()
                item["client"].sock.close()
            if key == self.selected:
                self.selected = None

    def status(self, owner=None):
        """Expose only approved aliases and unexpired quota observations."""
        now = time.time()
        return [
            dict(
                ref=ref, alias=item["alias"], busy=item["busy"],
                client=item["client_id"],
                selected=ref == self.selected,
                windows=[r for r in item["windows"] if r["reset"] > now],
            )
            for ref, item in self.entries.items()
            if owner is None or owner == item["owner"]
        ]

    def forget(self, owner):
        """Revoke the connections owned by a departed management session."""
        for alias, record in self.pending.items():
            if record[0] == owner:
                record[1] = False
        for ref, item in list(self.entries.items()):
            if owner == item["owner"]:
                self.close(ref)

    def _expire(self, ref):
        entry = self.entries[ref]
        if entry.get("timer"):
            entry["timer"].cancel()
        entry["timer"] = asyncio.get_running_loop().call_later(
            900, self.close, ref
        )

    async def pair(self, owner, peer, cmd, verify):
        """Require a fresh administrator confirmation for each connection."""
        client_id = cmd.get("client", "codex")
        rules.require(type(client_id) is str)
        if client_id in RESTRICTED:
            raise rules.Invalid(RESTRICTED[client_id][1])
        rules.require(client_id == "codex", "未知的电脑客户端")
        alias = cmd.get("alias")
        rules.require(
            type(alias) is str and re.fullmatch(r"[\w-]{1,12}", alias)
            and len(self.entries) + len(self.pending) < 4
            and alias not in self.pending
            and not any(alias == i["alias"] for i in self.entries.values()),
            "连接名已使用、无效或已达四个连接",
        )
        _endpoint(peer, cmd.get("port"))
        self.pending[alias] = [owner, True]
        generation = self.generation
        try:
            await verify(cmd.get("otp"))
            async with asyncio.timeout(20):
                client = await Codex.connect(
                    peer, cmd["port"], cmd.get("connectionProof")
                )
            if self.generation != generation or not self.pending[alias][1]:
                client.sock.close()
                raise rules.Invalid("配对已失效")
            ref = secrets.token_hex(16)
            self.entries[ref] = dict(
                client=client, owner=owner, alias=alias, windows=[], busy=False,
                client_id=client_id,
            )
            self._expire(ref)
            self.selected = self.selected or ref
        finally:
            self.pending.pop(alias, None)

    def select(self, ref):
        rules.require(type(ref) is str and ref in self.entries, "连接已失效")
        self.selected = ref

    async def run(self, owner, cmd):
        """Pin each operation to one connection and never retry a lost turn."""
        ref = cmd.get("ref")
        rules.require(type(ref) is str and ref in self.entries, "连接已失效")
        item = self.entries[ref]
        rules.require(item["owner"] == owner)
        op = cmd.get("op")
        if op == "disconnect":
            self.close(ref)
            return {}
        if op == "select":
            self.select(ref)
            return {}
        rules.require(not item["busy"], "正在等待电脑端")
        if op == "turn":
            text = cmd.get("text")
            rules.require(ref == self.selected, "已切换账号，请刷新")
            rules.require(type(text) is str and 0 < len(text.strip()) <= 4096)
        else:
            rules.require(op == "usage")
        item["busy"] = True
        self._expire(ref)
        try:
            async with asyncio.timeout(180 if op == "turn" else 15):
                if op == "turn":
                    result = {"text": await item["client"].turn(text)}
                else:
                    item["windows"] = await item["client"].usage()
                    result = {}
            rules.require(self.entries.get(ref) is item, "连接已断开")
            return result
        except BaseException:
            self.close(ref)
            raise
        finally:
            item["busy"] = False
