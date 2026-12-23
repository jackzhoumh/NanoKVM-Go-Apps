"""Durable recording windows expressed in the device's local calendar."""

from __future__ import annotations

import asyncio
import copy
import datetime as dt
import json
import math
import os
import re
import secrets
import stat
import time
from collections.abc import Awaitable, Callable
from pathlib import Path

from . import cleanup, storage

MAX_WINDOWS = 32
PERIODS = {"once": 0, "daily": 1, "weekly": 7}
TITLES = {"once": "单次", "daily": "每天", "weekly": "每周"}
FORMAT = "%Y-%m-%dT%H:%M:%S"


def _parse(value: str) -> dt.datetime:
    if not isinstance(value, str) or len(value) != 19:
        raise ValueError("时间无效")
    try:
        local = dt.datetime.strptime(value, FORMAT)
        if (
            1970 <= local.year <= 9998
            and dt.datetime.fromtimestamp(local.timestamp()) == local
        ):
            return local
    except (ValueError, OSError, OverflowError):
        pass
    raise ValueError("设备时间无效")


class Window:
    """A half-open interval and its optional calendar recurrence."""

    def __init__(self, ident: str, start: str, end: str, repeat: str):
        self.ident = ident
        self.start = _parse(start)
        self.end = _parse(end)
        self.repeat = repeat
        if not isinstance(repeat, str) or repeat not in PERIODS:
            raise ValueError("重复方式无效")
        self.period = dt.timedelta(days=PERIODS[repeat])
        if self.end <= self.start or (
            self.period and self.end - self.start >= self.period
        ):
            raise ValueError("请检查预约结束时间及重复周期")

    def view(self) -> dict:
        """Returns the next occurrence as a copy for an authorized client."""
        return {
            "id": self.ident,
            "start": self.start.strftime(FORMAT),
            "end": self.end.strftime(FORMAT),
            "repeat": self.repeat,
        }

    def occurrences(self, anchor: dt.datetime):
        """Yields candidates over a complete week starting at the later start."""
        if not self.period:
            yield self.start, self.end
            return
        n = max(0, (anchor - self.start) // self.period)
        for index in range(n, n + 9):
            shift = index * self.period
            yield self.start + shift, self.end + shift

    def conflicts(self, other: Window) -> bool:
        """Tests one-shot and daily/weekly overlaps, including overnight."""
        anchor = max(self.start, other.start)
        return any(
            a < d and c < b
            for a, b in self.occurrences(anchor)
            for c, d in other.occurrences(anchor)
        )

    def advance(self, now: dt.datetime) -> bool:
        """Skips elapsed occurrences, preserving local start and end times."""
        if not self.period:
            return False
        shift = max(1, (now - self.start) // self.period + 1) * self.period
        self.start += shift
        self.end += shift
        return True


HISTORY_LIMIT = 128
MAX_FILE = 128 * 1024
FILE = "schedule.json"
RESULTS = {
    "completed": "已完成",
    "cancelled": "已取消",
    "interrupted": "录制中断",
    "missed": "定时失败",
    "failed": "录制失败",
}
REASONS = {
    "offline": "开始时服务未运行",
    "expired": "已过结束时间",
    "busy": "已有录制",
    "denied": "授权或音源不可用",
    "storage": "存储不可用",
    "unavailable": "准备失败",
    "empty": "没有有效数据",
    "stopped": "服务中断",
    "quit": "完全退出取消",
    "legacy": "旧倒计时未续录",
    "media": "录制或封存失败",
    "": "",
}
FAILURES = {"missed", "failed", "interrupted"}


def _require(condition: bool) -> None:
    if not condition:
        raise ValueError("定时记录无效")


def _stamp(seconds: float) -> str:
    return dt.datetime.fromtimestamp(seconds).strftime(FORMAT)


def _entry(ident, mode, start, end):
    return dict(
        id=ident,
        mode=mode,
        start=start,
        end=end,
        state="preparing",
        count=1,
        reason="",
        unread=False,
    )


def _log(doc, item, state, reason="", count=1):
    history = doc["results"]
    history.insert(
        0,
        dict(
            item,
            state=state,
            reason=reason,
            count=count,
            unread=state in FAILURES,
        ),
    )
    if len(history) > HISTORY_LIMIT:
        old = history.pop()
        if old["unread"]:
            doc["olderUnread"] += old["count"]


def _unique(pairs):
    result = dict(pairs)
    _require(len(result) == len(pairs))
    return result


def _valid_id(token):
    return isinstance(token, str) and re.fullmatch("[a-f0-9]{16}", token)


def _validate(doc: dict) -> None:
    _require(
        isinstance(doc, dict)
        and set(doc)
        == {
            "schemaVersion",
            "revision",
            "windows",
            "active",
            "results",
            "olderUnread",
            "legacyUntilMs",
        }
    )
    _require(type(doc["schemaVersion"]) is int and doc["schemaVersion"] == 1)
    _require(_valid_id(doc["revision"]))
    for key in ("olderUnread", "legacyUntilMs"):
        _require(type(doc[key]) is int and 0 <= doc[key] < 2**53)
    _require(
        isinstance(doc["windows"], list) and len(doc["windows"]) <= MAX_WINDOWS
    )
    _require(
        isinstance(doc["results"], list)
        and len(doc["results"]) <= HISTORY_LIMIT
    )
    rows = {}
    for w in doc["windows"]:
        _require(
            isinstance(w, dict) and set(w) == {"id", "start", "end", "repeat"}
        )
        _require(_valid_id(w["id"]) and w["id"] not in rows)
        row = Window(w["id"], w["start"], w["end"], w["repeat"])
        _require(not any(row.conflicts(x) for x in rows.values()))
        rows[row.ident] = row
    active = doc["active"]
    for item in doc["results"] + ([] if active is None else [active]):
        _require(
            isinstance(item, dict)
            and set(item)
            == {
                "id",
                "mode",
                "start",
                "end",
                "state",
                "reason",
                "count",
                "unread",
            }
        )
        _require(
            _valid_id(item["id"]) and item["mode"] in ("countdown", "scheduled")
        )
        _parse(item["start"])
        _parse(item["end"])
        _require(type(item["count"]) is int and 0 < item["count"] <= 4000000)
        _require(type(item["unread"]) is bool and item["reason"] in REASONS)
        _require(not item["unread"] or item["state"] in FAILURES)
        _require(
            item["state"]
            in (("preparing", "recording") if item is active else RESULTS)
        )


def read_file(data: Path) -> bytes | None:
    """Validates a private calendar before service load or retained reinstall."""
    path = data / FILE
    if not os.path.lexists(path):
        return None
    cleanup.private_file(path, MAX_FILE)
    fd = os.open(path, os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW)
    with os.fdopen(fd, "rb") as stream:
        info = os.fstat(fd)
        _require(
            stat.S_ISREG(info.st_mode) and os.path.samestat(info, path.lstat())
        )
        raw = stream.read(MAX_FILE + 1)
        _require(len(raw) == info.st_size <= MAX_FILE)
    try:
        _validate(json.loads(raw, object_pairs_hook=_unique))
    except (TypeError, KeyError, OverflowError, RecursionError) as exc:
        raise ValueError("定时记录无效") from exc
    return raw


async def wait_for_accounting(budget) -> None:
    """Allows the service-bound accounting helper to finish starting."""
    until = time.monotonic() + 12
    while not budget.known and time.monotonic() < until:
        await asyncio.sleep(0.25)
        await asyncio.to_thread(budget.retry_accounting)


class Timer:
    """One accepted task. Countdown expiry never consults the calendar clock."""

    def __init__(self, mode: str, limit: float, clock: Callable[[], float]):
        self.mode = mode
        self.limit = limit
        self.clock = clock

    def left(self) -> float:
        """Returns exact time to the exclusive end, including preparation."""
        return max(0.0, self.limit - self.clock())

    def delay(self) -> float:
        """Bounds rechecks only for wall-clock appointments."""
        left = self.left()
        return min(1.0, left) if self.mode == "scheduled" else left

    def monotonic_end(self) -> float:
        """Returns the cutoff in the frame clock's coordinates."""
        if self.mode == "countdown":
            return self.limit
        return time.monotonic() + (self.limit - self.clock())

    def expired(self) -> bool:
        """Checks the cutoff again at the point of data admission."""
        return self.left() == 0


class Schedule:
    """One service's serialized calendar, task marker and bounded result log."""

    def __init__(
        self,
        clock: Callable[[], float] = time.time,
        *,
        budget=None,
        monotonic: Callable[[], float] = time.monotonic,
        launched=None,
        life=None,
        legacy_until=0,
    ):
        self.clock, self.monotonic = clock, monotonic
        self.budget, self.life = budget, life
        self.launched = clock() if launched is None else launched
        self.timer = None
        self.claiming = False
        self.notice = ""
        self.blocked = False
        self.changed = asyncio.Event()
        self.lock = asyncio.Lock()
        self.doc = dict(
            schemaVersion=1,
            revision=secrets.token_hex(8),
            windows=[],
            active=None,
            results=[],
            olderUnread=0,
            legacyUntilMs=0,
        )
        self.raw = None
        if budget is not None:
            try:
                self.raw = read_file(budget.data)
                if self.raw:
                    self.doc = json.loads(self.raw)
                self._recover(legacy_until)
            except (OSError, ValueError, OverflowError):
                self._block()

    def _block(self):
        self.blocked = True
        self.notice = "定时记录不可用，请检查文件和容量"
        self.changed.set()

    @property
    def holding(self) -> bool:
        """A future reservation is never a reason to keep this service alive."""
        return self.claiming or self.timer is not None

    @property
    def revision(self) -> str:
        """Returns the last committed edit token."""
        return self.doc["revision"]

    @property
    def windows(self) -> dict[str, Window]:
        """Copies the bounded pending set for editing."""
        return {
            w["id"]: Window(w["id"], w["start"], w["end"], w["repeat"])
            for w in self.doc["windows"]
        }

    def _store(self, doc):
        _validate(doc)
        raw = storage.encode(doc)
        _require(len(raw) <= MAX_FILE)
        if self.budget is not None:
            with self.budget.write(len(raw)):
                _require(read_file(self.budget.data) == self.raw)
                path = self.budget.data / FILE
                storage.write(path, raw, exclusive=self.raw is None)
                _require(read_file(self.budget.data) == raw)
        return raw

    def _recover(self, legacy):
        doc = copy.deepcopy(self.doc)
        if doc["active"] is not None:
            _log(doc, doc["active"], "interrupted", "stopped")
            doc["active"] = None
        if legacy and legacy != doc["legacyUntilMs"]:
            end = _stamp(min(legacy / 1000, self.launched + 31536000))
            _log(
                doc,
                _entry(
                    secrets.token_hex(8),
                    "countdown",
                    _stamp(self.launched),
                    end,
                ),
                "interrupted",
                "legacy",
            )
            doc["legacyUntilMs"] = legacy
        rows = self.windows
        for key, row in list(rows.items()):
            if row.start.timestamp() >= self.launched:
                continue
            item = _entry(
                key, "scheduled", row.view()["start"], row.view()["end"]
            )
            count = 1
            if row.period:
                anchor = dt.datetime.fromtimestamp(self.launched)
                count = max(1, (anchor - row.start) // row.period)
                row.start += row.period * count
                row.end += row.period * count
                if row.start.timestamp() < self.launched:
                    count += 1
                    row.start += row.period
                    row.end += row.period
            else:
                del rows[key]
            _log(doc, item, "missed", "offline", count)
        doc["windows"] = [r.view() for r in rows.values()]
        if doc != self.doc:
            doc["revision"] = secrets.token_hex(8)
            self.raw = self._store(doc)
            self.doc = doc

    async def _commit(self, doc):
        doc["revision"] = secrets.token_hex(8)
        try:
            raw = await asyncio.to_thread(self._store, doc)
        except (ValueError, OSError):
            self._block()
            raise
        self.raw, self.doc = raw, doc
        self.changed.set()

    def state(self, history: bool = False) -> dict:
        """Provides a small status projection. Details require a history request."""
        now = self.clock()
        doc = self.doc
        unread = [x for x in doc["results"] if x["unread"]]
        n = doc["olderUnread"] + sum(x["count"] for x in unread)
        notice = self.notice
        if n and not self.blocked:
            notice = f"定时失败或中断 {n} 次，请查看执行记录"
        return {
            "deviceTime": _stamp(now),
            "zone": time.strftime("%Z %z", time.localtime(now)),
            "scheduleRevision": self.revision,
            "windows": sorted(
                (dict(w) for w in doc["windows"]), key=lambda w: w["start"]
            ),
            "scheduleNotice": notice,
            "unreadFailures": n,
            "olderUnread": doc["olderUnread"],
            "timerMode": self.timer.mode if self.timer else "manual",
            "temporaryBackground": self.holding,
            "remaining": math.ceil(self.timer.left()) if self.timer else 0,
            "timerEnd": (
                (
                    _stamp(now + self.timer.left())
                    if self.timer.mode == "countdown"
                    else doc["active"]["end"]
                )
                if self.timer and doc["active"]
                else ""
            ),
            "timerState": (
                doc["active"]["state"] if self.timer and doc["active"] else ""
            ),
            **(
                {"scheduleHistory": copy.deepcopy(doc["results"])}
                if history
                else {}
            ),
        }

    async def edit(self, cmd: dict) -> dict:
        """Edits one pending occurrence or acknowledges the displayed revision."""
        async with self.lock:
            if cmd.get("history") is True:
                return self.state(True)
            if self.blocked or cmd.get("scheduleRevision") != self.revision:
                raise ValueError("预约已变化或不可用，请刷新")
            doc = copy.deepcopy(self.doc)
            ident = cmd.get("id", "")
            rows = self.windows
            if cmd.get("acknowledge") is True:
                for item in doc["results"]:
                    item["unread"] = False
                doc["olderUnread"] = 0
                notice = "失败提示已确认"
            elif not isinstance(ident, str) or (ident and ident not in rows):
                raise ValueError("预约不存在")
            elif cmd.get("cancel") is True:
                if not ident:
                    raise ValueError("预约不存在")
                row = rows.pop(ident)
                _log(
                    doc,
                    _entry(
                        ident,
                        "scheduled",
                        row.view()["start"],
                        row.view()["end"],
                    ),
                    "cancelled",
                )
                notice = "预约已取消"
            else:
                if not ident and len(rows) >= MAX_WINDOWS:
                    raise ValueError("预约最多 32 条")
                row = Window(
                    ident or secrets.token_hex(8),
                    cmd.get("start"),
                    cmd.get("end"),
                    cmd.get("repeat"),
                )
                if row.start.timestamp() <= self.clock():
                    raise ValueError("请选择未来的开始时间")
                if any(
                    row.conflicts(x) for key, x in rows.items() if key != ident
                ):
                    raise ValueError("预约时段重叠")
                rows[row.ident] = row
                notice = "已保存预约"
            doc["windows"] = [r.view() for r in rows.values()]
            await self._commit(doc)
            self.notice = notice
            return self.state(True)

    def _hold(self, timer):
        self.timer = timer
        if self.life is not None:
            if timer:
                self.life.first_use = False
                self.life.start_until = 0
            self.life.changed.set()

    async def countdown(self, seconds: int) -> Timer:
        """Reserves the deadline at acceptance before disk and device preparation."""
        if type(seconds) is not int or not 0 < seconds <= 31536000:
            raise ValueError("时长无效")
        timer = Timer("countdown", self.monotonic() + seconds, self.monotonic)
        now = self.clock()
        async with self.lock:
            if self.blocked or self.holding:
                raise ValueError("已有任务或定时记录不可用")
            doc = copy.deepcopy(self.doc)
            doc["active"] = _entry(
                secrets.token_hex(8),
                timer.mode,
                _stamp(now),
                _stamp(now + seconds),
            )
            self.claiming = True
            try:
                await self._commit(doc)
                self._hold(timer)
            finally:
                self.claiming = False
        return timer

    def reserved(self, end: float) -> Timer:
        """Rejects callbacks that cannot prove ownership of this occurrence."""
        timer = self.timer
        if (
            not timer
            or timer.mode != "scheduled"
            or timer.limit != end
            or timer.expired()
        ):
            raise ValueError("expired")
        return timer

    async def fail(self, timer: Timer, error: Exception) -> None:
        """Records only public reasons, never exception text."""
        reason = {
            "busy": "busy",
            "mcp": "denied",
            "expired": "expired",
            "format": "unavailable",
            "quota": "storage",
            "space": "storage",
            "storage": "storage",
        }.get(str(error), "unavailable")
        if isinstance(error, OSError):
            reason = "storage"
        await self.finish(timer, "failed", reason)

    async def recording(self, timer: Timer) -> None:
        """Marks a successful preflight without changing the original deadline."""
        async with self.lock:
            if timer is not self.timer or timer.expired():
                raise ValueError("expired")
            doc = copy.deepcopy(self.doc)
            doc["active"]["state"] = "recording"
            await self._commit(doc)
            if timer.expired():
                raise ValueError("expired")

    async def finish(self, timer: Timer, state: str, reason: str = "") -> None:
        """Releases only this session after flushing the recording and marker."""
        async with self.lock:
            if timer is None or self.timer is not timer:
                return
            doc = copy.deepcopy(self.doc)
            _log(doc, doc["active"], state, reason)
            doc["active"] = None
            try:
                await self._commit(doc)
                self.notice = RESULTS[state]
            except (OSError, ValueError):
                # Leave the previous durable marker for next-start recovery.
                self._block()
            finally:
                self._hold(None)

    async def _claim(self, key):
        async with self.lock:
            rows = self.windows
            row = rows.get(key)
            now = self.clock()
            if not row or row.start.timestamp() > now or self.blocked:
                return None
            doc = copy.deepcopy(self.doc)
            if row.period:
                delta = dt.datetime.fromtimestamp(now) - row.start
                past = max(0, delta // row.period)
                if past:
                    prior = row.view()
                    _log(
                        doc,
                        _entry(key, "scheduled", prior["start"], prior["end"]),
                        "missed",
                        "expired",
                        past,
                    )
                    row.start += past * row.period
                    row.end += past * row.period
            w = row.view()
            item = _entry(key, "scheduled", w["start"], w["end"])
            end = row.end.timestamp()
            if not row.advance(dt.datetime.fromtimestamp(now)):
                del rows[key]
            doc["windows"] = [r.view() for r in rows.values()]
            if now >= end:
                _log(doc, item, "missed", "expired")
                self.notice = "预约已过期，本次跳过"
            elif self.timer:
                _log(doc, item, "failed", "busy")
            else:
                doc["active"] = item
                self.claiming = True
            try:
                await self._commit(doc)
                if self.claiming:
                    timer = Timer("scheduled", end, self.clock)
                    self._hold(timer)
                    return timer
            finally:
                self.claiming = False

    async def run(
        self,
        begin: Callable[[float], Awaitable[None]],
        notify: Callable[[], None],
    ) -> None:
        """Advances a calendar before launch. Reopening never backfills a slot."""
        while not self.blocked:
            self.changed.clear()
            if not self.doc["windows"]:
                await self.changed.wait()
                continue
            row = min(self.doc["windows"], key=lambda w: w["start"])
            delay = _parse(row["start"]).timestamp() - self.clock()
            if delay > 0:
                try:
                    await asyncio.wait_for(self.changed.wait(), min(1, delay))
                except TimeoutError:
                    pass
                continue
            try:
                timer = await self._claim(row["id"])
            except (OSError, ValueError):
                notify()
                break
            if timer is not None:
                try:
                    if timer.expired():
                        raise ValueError("expired")
                    await begin(timer.limit)
                    if self.timer is timer:
                        self.notice = "预约已开始"
                except (OSError, ValueError, RuntimeError) as error:
                    await self.fail(timer, error)
            notify()
        # Keep manual operation available even when the calendar is damaged.
        await asyncio.Event().wait()


class Editor:
    """Small paged controls used by both SDK displays, with no device I/O."""

    def __init__(self):
        self.view = "list"
        self.index = self.field = self.history_index = 0
        self.seconds = 600
        self.repeat = "once"
        self.editing = ""
        self.base = ""

    def layout(
        self, state: dict
    ) -> tuple[str, list[str], list[tuple[int, list[tuple[str, str]], str]]]:
        """Returns (title, text_lines, [(y, buttons, style), ...]) with >=48x40 buttons."""
        from . import touch_ui

        jobs = state.get("windows", [])
        count = len(jobs)
        self.index = min(self.index, max(0, count - 1))
        if self.view == "current":
            if state.get("temporaryBackground") and state.get("timerEnd"):
                title = (
                    "倒计时"
                    if state.get("timerMode") == "countdown"
                    else "定时录制"
                )
                return (
                    title,
                    [
                        "临时后台保活中",
                        f"剩余 {state['remaining']} 秒",
                        "预计结束",
                        state["timerEnd"].replace("T", " ")[5:],
                    ],
                    [(touch_ui.NAV_Y, [("返回", "list")], "nav")],
                )
            self.view = "list"
        if self.view == "history":
            entries = state.get("scheduleHistory", [])
            if not entries:
                return (
                    "执行记录",
                    ["暂无执行记录"],
                    [(touch_ui.NAV_Y, [("返回", "list")], "nav")],
                )
            self.history_index = min(self.history_index, len(entries) - 1)
            item = entries[self.history_index]
            status = RESULTS[item["state"]]
            if item["count"] > 1:
                status += " " + str(item["count"]) + " 次"
            detail = REASONS.get(item["reason"], "") or (
                "倒计时" if item["mode"] == "countdown" else "预约"
            )
            title = touch_ui.Pager.header(
                "执行记录", self.history_index, len(entries)
            )
            actions = [("时段", "timeRange")]
            if state.get("unreadFailures"):
                actions.append(("已读", "reviewAck"))
            return (
                title,
                [
                    status,
                    item["start"][5:16].replace("T", " ") + " 起",
                    detail,
                ],
                [
                    (touch_ui.ACTION_Y, actions, "action"),
                    (
                        touch_ui.NAV_Y,
                        touch_ui.Pager.nav_row(
                            len(entries),
                            prev_action="historyPrev",
                            back_action="list",
                            next_action="historyNext",
                        ),
                        "nav",
                    ),
                ],
            )
        if self.view == "range":
            return (
                "计划时段",
                [
                    "起 " + self.result["start"].replace("T", " ")[:16],
                    "止 " + self.result["end"].replace("T", " ")[:16],
                ],
                [(touch_ui.NAV_Y, [("返回", "history")], "nav")],
            )
        if self.view == "ack":
            return (
                "确认已读",
                ["确认所有失败和中断已读", "不删除历史执行记录"],
                [
                    (touch_ui.ACTION_Y, [("确认", "ack")], "action"),
                    (touch_ui.NAV_Y, [("返回", "history")], "nav"),
                ],
            )
        if self.view == "duration":
            n = self.seconds
            return (
                "倒计时录制",
                [f"时长 {n // 3600:02}:{n // 60 % 60:02}:{n % 60:02}"],
                [
                    (44, [("-1 时", "-3600"), ("+1 时", "+3600")], "normal"),
                    (88, [("-1 分", "-60"), ("+1 分", "+60")], "normal"),
                    (132, [("-1 秒", "-1"), ("+1 秒", "+1")], "normal"),
                    (
                        touch_ui.NAV_Y,
                        [("返回", "list"), ("立即录", "begin")],
                        "action",
                    ),
                ],
            )
        if self.view == "edit":
            when = self.start if self.field < 3 else self.end
            label = ("开始" if self.field < 3 else "结束") + (
                "日期",
                "小时",
                "分钟",
            )[self.field % 3]
            return (
                label,
                [when.strftime("%Y-%m-%d %H:%M")],
                [
                    (
                        44,
                        [("减", "minus"), ("加", "plus"), ("下项", "nextField")],
                        "normal",
                    ),
                    (88, [("起 " + self.start.strftime("%m-%d %H:%M"), "from")], "normal"),
                    (132, [("止 " + self.end.strftime("%m-%d %H:%M"), "to")], "normal"),
                    (
                        touch_ui.NAV_Y,
                        [
                            ("返回", "list"),
                            (TITLES[self.repeat], "repeat"),
                            ("保存", "save"),
                        ],
                        "action",
                    ),
                ],
            )
        if self.view == "delete":
            return (
                "取消这条预约",
                [
                    "起 " + self.start.strftime("%m-%d %H:%M"),
                    "止 " + self.end.strftime("%m-%d %H:%M"),
                ],
                [
                    (touch_ui.ACTION_Y, [("确认取消", "cancel")], "danger"),
                    (touch_ui.NAV_Y, [("返回", "list")], "nav"),
                ],
            )
        unread = state.get("unreadFailures", 0)
        history = "未读记录" if unread else "记录"
        active = state.get("temporaryBackground")
        timing = ("本次录制", "current") if active else ("倒计时", "duration")
        if count:
            job = jobs[self.index]
            title = touch_ui.Pager.header(
                TITLES[job["repeat"]], self.index, count
            )
            return (
                title,
                [
                    job["start"][5:16].replace("T", " ") + " 起",
                    job["end"][5:16].replace("T", " ") + " 止",
                ],
                [
                    (64, [("修改", "edit"), ("取消预约", "delete")], "normal"),
                    (108, [timing, ("新增", "add")], "normal"),
                    (touch_ui.ACTION_Y, [(history, "history")], "normal"),
                    (
                        touch_ui.NAV_Y,
                        touch_ui.Pager.nav_row(
                            count,
                            prev_action="prev",
                            back_action="exit",
                            next_action="next",
                        ),
                        "nav",
                    ),
                ],
            )
        return (
            "录制计划",
            ["停服不唤醒 错过不补录"],
            [
                (
                    64,
                    [timing if active else ("倒计时录制", "duration")],
                    "normal",
                ),
                (108, [("新增定时预约", "add")], "normal"),
                (
                    touch_ui.ACTION_Y,
                    [("执行记录" + (" 未读" if unread else ""), "history")],
                    "normal",
                ),
                (touch_ui.NAV_Y, [("返回", "exit")], "nav"),
            ],
        )

    def rows(self, state: dict) -> tuple[str, list]:
        """Returns a heading and five rows of (label, action) buttons."""
        jobs = state.get("windows", [])
        count = len(jobs)
        self.index = min(self.index, max(0, count - 1))
        if self.view == "current":
            if state.get("temporaryBackground") and state.get("timerEnd"):
                title = (
                    "倒计时"
                    if state.get("timerMode") == "countdown"
                    else "定时录制"
                )
                return title, [
                    [("临时后台", "noop")],
                    [(f"剩余 {state['remaining']} 秒", "noop")],
                    [("预计结束", "noop")],
                    [(state["timerEnd"].replace("T", " ")[5:], "noop")],
                    [("返回", "list")],
                ]
            self.view = "list"
        if self.view == "history":
            entries = state.get("scheduleHistory", [])
            if not entries:
                return "执行记录", [[("暂无记录", "noop")], [("返回", "list")]]
            self.history_index = min(self.history_index, len(entries) - 1)
            item = entries[self.history_index]
            status = RESULTS[item["state"]]
            if item["count"] > 1:
                status += " " + str(item["count"]) + " 次"
            detail = REASONS[item["reason"]] or (
                "倒计时" if item["mode"] == "countdown" else "预约"
            )
            actions = [("返回", "list")]
            if state.get("unreadFailures"):
                actions.append(("已读", "reviewAck"))
            return f"记录 {self.history_index + 1}/{len(entries)}", [
                [(status, "noop")],
                [(item["start"][5:16].replace("T", " ") + " 起", "noop")],
                [(detail, "timeRange")],
                [
                    ("上条", "historyPrev"),
                    ("时段", "timeRange"),
                    ("下条", "historyNext"),
                ],
                actions,
            ]
        if self.view == "range":
            return "计划时段", [
                [(self.result["start"].replace("T", " ")[:16], "noop")],
                [(self.result["end"].replace("T", " ")[:16], "noop")],
                [("返回", "history")],
            ]
        if self.view == "ack":
            return "确认已读", [
                [("所有失败和中断", "noop")],
                [("返回", "history"), ("确认", "ack")],
            ]
        if self.view == "duration":
            n = self.seconds
            return "倒计时录制", [
                [(f"{n // 3600:02}:{n // 60 % 60:02}:{n % 60:02}", "noop")],
                [("-1 时", "-3600"), ("+1 时", "+3600")],
                [("-1 分", "-60"), ("+1 分", "+60")],
                [("-1 秒", "-1"), ("+1 秒", "+1")],
                [("返回", "list"), ("立即录", "begin")],
            ]
        if self.view == "edit":
            when = self.start if self.field < 3 else self.end
            label = ("开始" if self.field < 3 else "结束") + (
                "日期",
                "小时",
                "分钟",
            )[self.field % 3]
            return label, [
                [(when.strftime("%Y-%m-%d %H:%M"), "nextField")],
                [("减", "minus"), ("加", "plus"), ("下一项", "nextField")],
                [("起 " + self.start.strftime("%m-%d %H:%M"), "from")],
                [("止 " + self.end.strftime("%m-%d %H:%M"), "to")],
                [
                    ("返回", "list"),
                    (TITLES[self.repeat], "repeat"),
                    ("保存", "save"),
                ],
            ]
        if self.view == "delete":
            return "取消这条预约", [
                [("起 " + self.start.strftime("%m-%d %H:%M"), "noop")],
                [("止 " + self.end.strftime("%m-%d %H:%M"), "noop")],
                [("返回", "list"), ("确认", "cancel")],
            ]
        unread = state.get("unreadFailures", 0)
        history = "未读记录" if unread else "记录"
        active = state.get("temporaryBackground")
        timing = ("本次录制", "current") if active else ("倒计时", "duration")
        if count:
            job = jobs[self.index]
            title = TITLES[job["repeat"]] + f" {self.index + 1}/{count}"
            return title, [
                [(job["start"][5:16].replace("T", " ") + " 起", "edit")],
                [(job["end"][5:16].replace("T", " ") + " 止", "edit")],
                [("上条", "prev"), ("取消", "delete"), ("下条", "next")],
                [timing, ("新增", "add")],
                [("返回", "exit"), (history, "history")],
            ]
        return "录制计划", [
            [timing if active else ("倒计时录制", "duration")],
            [("新增定时预约", "add")],
            [("执行记录" + (" 未读" if unread else ""), "history")],
            [("停服不唤醒", "noop")],
            [("返回", "exit")],
        ]

    def act(self, action: str, state: dict) -> dict | None:
        """Updates the editor or returns one serialized schedule command."""
        jobs = state.get("windows", [])
        if action in ("history", "historyNext", "historyPrev"):
            if action == "history" and self.view == "list":
                self.history_index = 0
            if action != "history":
                count = max(1, len(state.get("scheduleHistory", [])))
                self.history_index = (
                    self.history_index + (1 if action == "historyNext" else -1)
                ) % count
            self.view = "history"
            return {"op": "schedule", "history": True}
        if action == "timeRange":
            entries = state.get("scheduleHistory", [])
            if self.history_index < len(entries):
                self.result = entries[self.history_index]
                self.view = "range"
        elif action == "reviewAck":
            self.base = state["scheduleRevision"]
            self.view = "ack"
        elif action == "ack":
            self.view = "history"
            return {
                "op": "schedule",
                "acknowledge": True,
                "scheduleRevision": self.base,
            }
        elif action in ("list", "duration", "current"):
            self.view = action
        elif action in ("prev", "next") and jobs:
            self.index = (self.index + (1 if action == "next" else -1)) % len(
                jobs
            )
        elif action.startswith(("+", "-")):
            self.seconds = min(31536000, max(1, self.seconds + int(action)))
        elif action in ("add", "edit", "delete"):
            self.base = state.get("scheduleRevision", "")
            self.field = 0
            if action == "add":
                self.editing = ""
                self.start = _parse(state["deviceTime"]).replace(
                    second=0
                ) + dt.timedelta(minutes=5)
                self.end = self.start + dt.timedelta(minutes=30)
                self.repeat = "once"
            elif self.index < len(jobs):
                job = jobs[self.index]
                self.start, self.end = _parse(job["start"]), _parse(job["end"])
                self.editing, self.repeat = job["id"], job["repeat"]
            else:
                return None
            self.view = "delete" if action == "delete" else "edit"
        elif action == "nextField":
            self.field = (self.field + 1) % 6
        elif action in ("from", "to"):
            self.field = 0 if action == "from" else 3
        elif action == "repeat":
            self.repeat = {
                "once": "daily",
                "daily": "weekly",
                "weekly": "once",
            }[self.repeat]
        elif action in ("minus", "plus"):
            delta = (1 if action == "plus" else -1) * (1440, 60, 1)[
                self.field % 3
            ]
            if self.field < 3:
                self.start += dt.timedelta(minutes=delta)
            else:
                self.end += dt.timedelta(minutes=delta)
        elif action in ("save", "cancel"):
            self.view = "list"
            return {
                "op": "schedule",
                "id": self.editing,
                "scheduleRevision": self.base,
                "start": self.start.strftime(FORMAT),
                "end": self.end.strftime(FORMAT),
                "repeat": self.repeat,
                "cancel": action == "cancel",
            }
        return None
