"""Authorization and visible-page leases, owned by the management event loop."""

import asyncio
from dataclasses import dataclass, field
import hmac
import re
import secrets
import time

from tornado.web import HTTPError

from shared import lifecycle

from . import pairing
from .codec import require

ABSOLUTE = 48 * 3600
MAX_LOGINS = 8
MAX_LIVE = 3
MAX_PAGES = 4
GRACE = lifecycle.RECONNECT
STALE = 15
MENUS = (
    "总览",
    "订阅与规则",
    "节点与策略组",
    "网络接入",
    "资源管理",
    "自动选线",
    "内核与诊断",
    "配置与备份",
    "运行监控",
    "连接管理",
    "流量与用量",
    "运行日志",
)


def token() -> str:
    return secrets.token_hex(12)


@dataclass
class Page:
    name: str
    seen: float
    seq: int
    visible: bool = True
    live: bool = False
    since: float = 0
    reason: str = ""


@dataclass
class Session:
    browser: str
    name: str
    start: float
    activity: float
    idle: int
    proof: str = field(default_factory=lambda: secrets.token_urlsafe(32))
    ref: str = field(default_factory=token)
    pages: dict[str, Page] = field(default_factory=dict)
    grant: str = ""
    since: float = 0
    release: float = 0
    displaced: bool = False
    notice: str = ""

    def expiry(self, now: float) -> str:
        if now >= self.start + ABSOLUTE:
            return "absolute"
        if now >= self.activity + self.idle:
            return "idle"
        return ""

    def info(self, now: float) -> dict:
        return dict(
            ref=self.ref,
            browser=self.browser,
            name=self.name,
            idleHours=self.idle // 3600,
            idleMs=max(0, int((self.activity + self.idle - now) * 1000)),
            absoluteMs=max(0, int((self.start + ABSOLUTE - now) * 1000)),
        )

    def live(self) -> dict[str, Page]:
        return {k: p for k, p in self.pages.items() if p.visible and p.live}

    def feed(self) -> str:
        names = {p.name for p in self.live().values()}
        if names.intersection(MENUS[8:]):
            return "monitor"
        return "summary" if "总览" in names else ""


class Access:
    """Separates a durable browser identity from a short-lived admin login."""

    def __init__(self, manager):
        self.manager = manager
        self.db = pairing.Registry(manager.app.vault)
        self.sessions: dict[str, Session] = {}
        self.pending = None
        self.challenges = {}
        self.reviews = {}
        self.ended = {}
        self.lock = asyncio.Lock()
        self.expired = {}

    def issue(self) -> str:
        code = f"{secrets.randbelow(10**8):08d}"
        self.pending = [code, time.monotonic() + 120, 5]
        return code

    def _consume(self, value):
        item = self.pending
        if not item or time.monotonic() >= item[1]:
            self.pending = None
            raise HTTPError(403, reason="pair_expired")
        item[2] -= 1
        if (
            not isinstance(value, str)
            or not value.isascii()
            or not hmac.compare_digest(item[0], value)
        ):
            if not item[2]:
                self.pending = None
            raise HTTPError(403, reason="pair_invalid")
        self.pending = None

    def pair(self, value: str) -> tuple:
        """A code-only client explicitly has no lasting sign-in credential."""
        self._consume(value)
        self._space("")
        return self._start("", "临时浏览器", self.db.hours())

    def _space(self, ident):
        self.tick()
        if len(self.sessions) >= MAX_LOGINS and not (
            ident and any(s.browser == ident for s in self.sessions.values())
        ):
            raise HTTPError(429, reason="login_limit")

    def _start(self, ident, name, hours):
        for sid, s in list(self.sessions.items()):
            if ident and ident == s.browser:
                self.end(sid, "replaced")
        now = time.monotonic()
        sid = secrets.token_urlsafe(32)
        session = Session(ident, name, now, now, hours * 3600)
        self.sessions[sid] = session
        self.expired.pop(ident, None)
        return sid, session.proof

    async def authenticate(self, route: str, data: dict) -> tuple:
        """Serializes code use, proof verification and slot allocation."""
        async with self.lock:
            if route == "pair":
                self._consume(data.get("code"))
            ident = data.get("browser", "")
            require(isinstance(ident, str))
            self._space(ident)
            hours = await asyncio.to_thread(self.db.hours)
            if route == "pair" and not ident:
                return self._start("", "临时浏览器", hours)
            pairing.identifier(ident)
            if route == "pair":
                record = await asyncio.to_thread(
                    self.db.create, ident, data["key"], data["name"]
                )
            else:
                challenge = self.challenges.pop(ident, None)
                if not challenge or challenge[1] <= time.monotonic():
                    raise HTTPError(403, reason="challenge_expired")
                try:
                    record = await asyncio.to_thread(
                        self.db.login, ident, challenge[0], data["signature"]
                    )
                except (ValueError, KeyError, OSError):
                    raise HTTPError(403, reason="unpaired") from None
            return self._start(ident, record["name"], hours)

    def challenge(self, ident: str) -> dict:
        pairing.identifier(ident)
        self.tick()
        if len(self.challenges) >= 64 and ident not in self.challenges:
            raise HTTPError(429)
        nonce = (
            "clash-login-v1:"
            + self.manager.origin
            + ":"
            + ident
            + ":"
            + secrets.token_urlsafe(32)
        )
        self.challenges[ident] = (nonce, time.monotonic() + 60)
        return dict(challenge=nonce)

    def validate(
        self, sid: str, request_proof: str | None = None, touch=False
    ) -> str:
        """Background reads, reconnects and heartbeats never refresh activity."""
        now = time.monotonic()
        s = self.sessions.get(sid)
        if not s or s.expiry(now):
            reason = s.expiry(now) if s else self.ended.get(sid, "signed_out")
            raise HTTPError(403, reason=reason)
        if request_proof is not None and not hmac.compare_digest(
            s.proof.encode(), request_proof.encode()
        ):
            raise HTTPError(403, reason="bad_proof")
        if touch:
            s.activity = now
        return s.proof

    def _drop(self, sid, reason):
        s = self.sessions[sid]
        s.grant = ""
        s.release = 0
        if reason == "taken":
            s.displaced = True
            for p in s.pages.values():
                if p.live:
                    p.reason = "taken"
                    p.live = False
        for ws in list(self.manager.streams):
            if ws.sid == sid:
                self.manager.streams.discard(ws)
                ws.close(
                    4002 if reason in ("taken", "manual", "hidden") else 4001,
                    reason,
                )

    def end(self, sid: str, reason: str) -> None:
        """Invalidates the login before disposing of its private pending work."""
        if sid not in self.sessions:
            return
        self._drop(sid, reason)
        s = self.sessions.pop(sid)
        self.ended[sid] = reason
        while len(self.ended) > 32:
            self.ended.pop(next(iter(self.ended)))
        if s.browser and reason in ("idle", "absolute"):
            self.expired[s.browser] = True
        for key in s.pages:
            self.manager.life.detach((s.ref, key))
        for key, r in list(self.reviews.items()):
            if sid in (r["owner"], r.get("victim")):
                self.reviews.pop(key, None)
                if r["owner"] in self.sessions:
                    self.sessions[
                        r["owner"]
                    ].notice = "原连接已释放，请重试连接"
        self.manager.retire(sid)

    def tick(self) -> None:
        now = time.monotonic()
        for key, (_, end) in list(self.challenges.items()):
            if now >= end:
                del self.challenges[key]
        for key, r in list(self.reviews.items()):
            if now >= r["end"]:
                del self.reviews[key]
                if r["owner"] in self.sessions:
                    self.sessions[r["owner"]].notice = "申请已过期"
        for sid, s in list(self.sessions.items()):
            if reason := s.expiry(now):
                self.end(sid, reason)
                continue
            for key, p in list(s.pages.items()):
                if p.visible and now - p.seen >= STALE:
                    self._hide(s, key, p.seen)
                if not p.visible and now - p.seen >= GRACE:
                    del s.pages[key]
            if s.release and now >= s.release:
                self._drop(sid, "hidden")

    def _hide(self, s, key, now):
        page = s.pages[key]
        page.visible = False
        page.live = False
        life = self.manager.life
        was_present = (s.ref, key) in life.pages
        life.detach((s.ref, key))
        # A missed heartbeat already consumed part of the reconnect window.
        if was_present and not life.pages and not life.panels:
            life.reconnect_until = now + GRACE
        if s.grant and not any(p.visible for p in s.pages.values()):
            s.release = s.release or now + GRACE

    def count(self):
        return sum(bool(s.grant) for s in self.sessions.values())

    def listing(self, sid: str) -> dict:
        now = time.monotonic()
        sessions = []
        for s in self.sessions.values():
            if not s.grant:
                continue
            sessions.append(
                dict(
                    ref=s.ref,
                    name=s.name,
                    grant=s.grant,
                    seconds=int(now - s.since),
                    releaseSeconds=max(0, int(s.release - now + 0.999)),
                    menus=[p.name for p in s.live().values()],
                )
            )
        s = self.sessions.get(sid)
        pages = (
            [
                dict(id=k, menu=p.name, seconds=int(now - p.since))
                for k, p in s.live().items()
            ]
            if s
            else []
        )
        return dict(sessions=sessions, pages=pages)

    def _acquire(self, s, p, now):
        if len(s.live()) >= MAX_PAGES and not p.live:
            p.reason = "pages"
        elif not s.grant and self.count() >= MAX_LIVE:
            p.reason = "sessions"
        else:
            if not s.grant:
                s.grant, s.since = token(), now
            s.displaced = False
            if not p.live:
                p.since = now
            p.live, p.reason = True, ""

    def realtime(self, sid: str, data: dict) -> dict:
        """Updates one tab. A hidden tab never frees a sibling's lease."""
        self.tick()
        self.validate(sid)
        s = self.sessions[sid]
        now = time.monotonic()
        key, op, seq = data["page"], data["op"], data["seq"]
        require(
            isinstance(key, str) and re.fullmatch("[a-zA-Z0-9-]{12,64}", key)
        )
        require(type(seq) is int and seq > 0 and data.get("ref") == s.ref)
        require(
            op
            in (
                "join",
                "hide",
                "beat",
                "manual",
                "retry",
                "replace",
                "takeover",
            )
        )
        name = data["menu"]
        require(name in MENUS)
        p = s.pages.get(key)
        if p and seq <= p.seq:
            return self._answer(s, p)
        if not p:
            # Bound ephemeral bookkeeping, including delayed hide notifications.
            if len(s.pages) >= 128:
                old = next(
                    (k for k, v in s.pages.items() if not v.visible), None
                )
                if old is None:
                    raise HTTPError(429)
                del s.pages[old]
            p = Page(name, now, seq, visible=False)
            s.pages[key] = p
        p.seen, p.seq, p.name = now, seq, name
        if op == "hide":
            self._hide(s, key, now)
            return {}
        visible = p.visible
        p.visible = True
        s.release = 0
        if not visible:
            self.manager.life.attach((s.ref, key), "web")
        if op == "manual":
            for nonce, request in list(self.reviews.items()):
                if request["owner"] == sid and request.get("page") == key:
                    del self.reviews[nonce]
                    s.notice = "接管申请已取消"
            was_live = p.live
            p.live, p.reason = False, "manual"
            if was_live and not s.live():
                self._drop(sid, "manual")
        elif op == "replace":
            target = s.pages.get(data.get("target"))
            if len(s.live()) >= MAX_PAGES and not p.live:
                require(
                    target and target.visible and target.live and target != p,
                    "页面已变化，请重试",
                )
                target.live, target.reason = False, "taken"
            self._acquire(s, p, now)
        elif op == "takeover":
            if s.grant or self.count() < MAX_LIVE:
                self._acquire(s, p, now)
            else:
                victim = next(
                    (
                        k
                        for k, v in self.sessions.items()
                        if v.ref == data.get("target")
                        and v.grant
                        and v.grant == data.get("grant")
                    ),
                    None,
                )
                require(victim and victim != sid, "实时会话已变化，请重试")
                self._ask(
                    sid,
                    "takeover",
                    self.sessions[victim].name,
                    victim=victim,
                    grant=data["grant"],
                    page=key,
                )
                p.reason = "sessions"
        elif op == "retry" or (
            op in ("join", "beat")
            and not visible
            and p.reason not in ("manual", "taken")
            and not s.displaced
        ):
            self._acquire(s, p, now)
        elif s.displaced and not p.live:
            p.reason = "taken"
        return self._answer(s, p)

    def _answer(self, s, p):
        return dict(
            session=s.info(time.monotonic()),
            trialId=self.manager.snapshot.get("trialId"),
            trialRemaining=self.manager.snapshot.get("trialRemaining"),
            live=p.live,
            reason=p.reason,
            count=self.count(),
            pages=len(s.live()),
            notice=s.notice,
            grant=s.grant if p.live else "",
            pending=any(
                self.sessions.get(r["owner"]) is s
                for r in self.reviews.values()
            ),
        )

    def _ask(self, sid, kind, name, **fields):
        require(
            not any(r["owner"] == sid for r in self.reviews.values()),
            "已有待审批申请",
        )
        self.reviews[token()] = dict(
            owner=sid,
            kind=kind,
            name=name,
            end=time.monotonic() + 120,
            **fields,
        )
        self.sessions[sid].notice = "等待触屏批准，120 秒内有效"

    def pending_reviews(self) -> list:
        self.tick()
        return [
            dict(
                id=k,
                kind=r["kind"],
                target=r["name"],
                source=self.sessions[r["owner"]].name,
                seconds=int(r["end"] - time.monotonic() + 0.999),
                sourceRef=self.sessions[r["owner"]].ref[-6:],
                targetRef=(
                    self.sessions[r["victim"]].ref[-6:]
                    if "victim" in r
                    else r["target"][-6:]
                ),
            )
            for k, r in self.reviews.items()
        ]

    async def _remove(self, ident):
        # Invalidate first. A failed removal must never be reported as durable.
        for k, s in list(self.sessions.items()):
            if ident == "all" or ident == s.browser:
                self.end(k, "revoked")
        if ident == "all":
            self.pending = None
            self.challenges.clear()
            self.expired.clear()
        else:
            self.challenges.pop(ident, None)
            self.expired.pop(ident, None)
        await asyncio.to_thread(self.db.remove, ident)

    async def _decide(self, data):
        r = self.reviews.pop(data["id"], None)
        require(r and r["end"] > time.monotonic(), "申请已过期")
        sid = r["owner"]
        self.validate(sid)
        s = self.sessions[sid]
        s.notice = "申请已拒绝"
        if data.get("approve") is not True:
            return
        s.notice = "目标已变化，请重新申请"
        if r["kind"] == "takeover":
            p = s.pages.get(r["page"])
            require(
                p and p.visible and not s.grant and p.reason == "sessions",
                "申请页面已离开",
            )
            if self.count() >= MAX_LIVE:
                target = self.sessions.get(r["victim"])
                require(target and target.grant == r["grant"], "目标已变化")
                self._drop(r["victim"], "taken")
            self._acquire(s, p, time.monotonic())
            s.notice = "已获得实时名额"
        else:
            require(r["version"] == self.db.version, "配对列表已变化")
            await self._remove(r["target"])
            s.notice = "配对已撤销"

    async def page(self, sid: str, offset: int) -> dict:
        self.tick()
        result = await asyncio.to_thread(self.db.page, offset)
        if sid != "screen":
            self.validate(sid)
        hours = await asyncio.to_thread(self.db.hours)
        now = time.monotonic()
        for item in result["items"]:
            key = item["id"]
            s = next(
                (v for v in self.sessions.values() if v.browser == key), None
            )
            item.update(
                current=bool(s and s is self.sessions.get(sid)),
                state=(
                    "实时"
                    if s.grant and s.live()
                    else "等待释放"
                    if s.release
                    else "手动"
                )
                if s
                else ("已过期" if key in self.expired else "未登录"),
                session=s.info(now) if s else None,
                visible=sum(p.visible for p in s.pages.values()) if s else 0,
                live=len(s.live()) if s else 0,
            )
        # Temporary clients are addressable by the panel for ending a login.
        # They have no registration that can be renamed or restored.
        if sid == "screen":
            temporary = [
                dict(
                    id=s.ref,
                    name="临时" + s.ref[-3:],
                    temporary=True,
                    session=s.info(now),
                    visible=sum(p.visible for p in s.pages.values()),
                    live=len(s.live()),
                    state="临时登录",
                )
                for s in self.sessions.values()
                if not s.browser
            ]
            start = max(0, offset - result["total"])
            result["total"] += len(temporary)
            result["items"].extend(
                temporary[start : start + 8 - len(result["items"])]
            )
        return result | dict(
            hours=hours, logins=len(self.sessions), connections=self.count()
        )

    async def manage(self, sid: str, route: str, data: dict) -> dict:
        """Only the private touchscreen RPC can authorize cross-browser actions."""
        async with self.lock:
            self.tick()
            local = sid == "screen"
            if not local:
                self.validate(sid)
            if route == "pairings":
                return await self.page(sid, data.get("offset", 0))
            if local and route == "pairings/review":
                return dict(items=self.pending_reviews())
            if local and route == "pairings/decision":
                await self._decide(data)
                return dict(message="审批已处理")
            if local and route == "pairings/end":
                target = next(
                    (
                        k
                        for k, s in self.sessions.items()
                        if s.ref == data["ref"]
                    ),
                    None,
                )
                require(target and data.get("confirm") is True, "会话已结束")
                self.end(target, "terminated")
                return dict(message="登录已结束")
            if route == "pairings/hours":
                hours = data["hours"]
                require(type(hours) is int and 1 <= hours <= 48)
                require(
                    data.get("before")
                    == await asyncio.to_thread(self.db.hours),
                    "设置已变化，请刷新",
                )
                if not local:
                    self.validate(sid)
                await asyncio.to_thread(self.db.hours, hours)
                return dict(message="已保存，下次登录生效", hours=hours)
            ident = data["target"]
            own = not local and self.sessions[sid].browser == ident
            if ident != "all":
                pairing.identifier(ident)
            require(
                data.get("version") == self.db.version, "配对列表已变化，请刷新"
            )
            if route == "pairings/rename":
                require((local or own) and ident != "all")
                name = pairing.label(data["name"])
                await asyncio.to_thread(self.db.rename, ident, name)
                for s in self.sessions.values():
                    if s.browser == ident:
                        s.name = name
                return dict(message="名称已保存")
            require(route == "pairings/revoke" and data.get("confirm") is True)
            if local or own:
                await self._remove(ident)
                return dict(message="配对已撤销", selfRevoked=own)
            name = "所有浏览器"
            if ident != "all":
                name = (await asyncio.to_thread(self.db.get, ident))["name"]
            self.validate(sid)
            self._ask(
                sid, "revoke", name, target=ident, version=self.db.version
            )
            return dict(message="待触屏批准，120 秒内有效", pending=True)
