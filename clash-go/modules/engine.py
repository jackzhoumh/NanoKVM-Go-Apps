"""Single-writer revisions, approvals, readback and rollback for both UIs."""

import base64
import copy
import hashlib
import http.client
import re
import secrets
import subprocess
import time
from collections import deque
from typing import NamedTuple

from shared import storage, web_access

from . import (
    core,
    dashboard,
    geodata,
    media,
    network,
    release,
    resources,
    store,
    transfer,
    usage,
)
from .codec import MIB, Rejected, require

_IO_ERRORS = (
    OSError,
    ValueError,
    RuntimeError,
    KeyError,
    TypeError,
    subprocess.SubprocessError,
    http.client.HTTPException,
)


def _id():
    return secrets.token_hex(12)


def _b64(raw):
    return base64.b64encode(raw).decode()


def _public(scopes):
    return {
        scope: {k: v for k, v in entry.items() if k != "passphrase"}
        for scope, entry in scopes.items()
    }


def _groups(policy):
    return {g["name"]: g for g in policy["config"]["proxy-groups"]}


def _source_summary(source):
    result = {
        k: source.get(k)
        for k in (
            "sourceId",
            "name",
            "revision",
            "enabled",
            "interval",
        )
    }
    result["remote"] = bool(source.get("url"))
    result["draft"] = not bool(source["body"])
    if result["remote"]:
        result["host"] = transfer.endpoint(source["url"])[0]
    return result


class Conflict(Rejected):
    """Expired review or concurrent edit."""


class EventLog(deque):
    """Tracks progress independently of the ring length."""

    sequence = 0

    def append(self, message: str) -> None:
        """Appends a redacted event with a one KiB UTF-8 limit."""
        super().append(message.encode()[:1024].decode(errors="ignore"))
        self.sequence += 1


_PAUSED = "手动回退已暂停版本提醒，可重新开启"
_REIMPORT = "存在未核验的内核，请重新导入对应官方 gzip"


class DelayJob(NamedTuple):
    """Immutable work reserved by the writer for independent node checks."""

    group: str
    revision: int
    current: str
    members: tuple[str, ...]
    nodes: tuple[str, ...]
    target: str


class Engine:
    """Owns all mutable state. Its caller serializes actions off the event loop."""

    def __init__(self, vault: store.Store, ctrl=None, ops=core.operations):
        self.vault, self.ctrl, self.ops = vault, ctrl or core.Controller(), ops
        self.external_port = None
        self.web = web_access.Access(
            "clash-go", lambda msg: self.ops("webport", request=msg)
        )
        self.state = vault.load()
        self.runtime = store.runtime(vault.budget.data, vault.key)
        enhanced = core.enhanced()
        self.single_limit = 2 * MIB if enhanced else MIB
        self.policy = core.compile_state(self.state)
        self.scopes = {}
        self.live = {}
        self.engine_version = release.VERSION
        self.next_reminder = time.monotonic() + 60
        self.core_notice = None
        self.upgrade_offer = None
        self.upload = None
        self.font_offer = None
        self.update_blocked = self._pause_reason()
        if core.CORE.is_file():
            status = self.ops("upgrade-status")
            self.engine_version = status["active"]
            if status.get("unverified"):
                self.update_blocked = _REIMPORT
        self.ctrl.expected_version = self.engine_version
        self.fault = None
        self.plan = None
        self.trial = None
        self.paused_scopes = {}
        self.cache = {}
        self.logs = EventLog(maxlen=512 if enhanced else 256)
        self._failures = {}
        self.budget = vault.budget
        self.budget.event("start")
        self.retries = 0
        self.next_check = 0
        self.next_refresh = {}
        self.next_data = {}
        self.next_dav = 0
        self.last_dav = None
        self.scan = {}
        self.rounds = {}
        self.probes = core.ProbeMeter()
        self.delay_job = None
        self.verified_entries = None
        self.hold = {}
        self.streak = {}
        self.quitting = False
        self.resume_notice = ""
        self.channel = None
        self.monitor = media.Monitor()
        self.readings = {}
        self.querying = None
        for source in self.state["sources"]:
            if source.get("usageApi"):
                self._reading(source).schedule(
                    source["usageApi"], immediate=True
                )

    def _event(self, message, code="error"):
        self.logs.append(message)
        self.budget.event(code)

    def health(
        self, task: str, error: Exception | None = None, target: str = ""
    ) -> None:
        """Records a checked transition. Only the fixed task label is public."""
        key = (task, target)
        if error is None:
            if self._failures.pop(key, None):
                self._event(task + "已恢复", "recovered")
            return
        reason = (type(error), getattr(error, "errno", None))
        if self._failures.get(key) != reason:
            self._failures[key] = reason
            self._event(task + "未通过")

    def _revision(self, args):
        if (
            type(args.get("baseRevision")) is not int
            or args["baseRevision"] != self.state["revision"]
        ):
            raise Conflict("修订已变化，请重新预览")

    def _group_view(self, policy):
        items = []
        for name, group in _groups(policy).items():
            items.append(
                {
                    "id": name,
                    "kind": policy["schedules"]
                    .get(name, {})
                    .get("kind", group["type"]),
                    "members": group["proxies"],
                    "saved": self.state["selections"].get(name),
                    "now": self.live.get(name, {}).get("now"),
                }
            )
        if policy["config"]["mode"] == "global":
            live = self.live.get("GLOBAL", {})
            items.append(
                {
                    "id": "GLOBAL",
                    "kind": "select",
                    "members": live.get("members", []),
                    "saved": self.state["selections"].get("GLOBAL"),
                    "now": live.get("now"),
                }
            )
        return items

    def status(self) -> dict:
        """Projects approved public fields, keeping credentials and YAML private."""
        state = self.state
        mode = "fault" if self.fault else "ready" if self.live else "stopped"
        installed = core.CORE.is_file()
        return {
            **self.runtime,
            "webAccess": self.web.state(),
            "activeRevision": state["revision"],
            "storage": self.budget.snapshot(),
            "mode": state["mode"],
            "pendingRevision": state["revision"] + 1 if self.plan else None,
            "serviceState": "running",
            "resumeNotice": self.resume_notice,
            "coreState": mode,
            "installed": installed and bool(self.engine_version),
            "coreNotice": self.core_notice,
            "coreVersion": self.engine_version if installed else None,
            "reminderInterval": state.get("updates", {}).get(
                "reminderSeconds", 0
            ),
            "updateBlocked": self.update_blocked,
            "desired": _public(state["scopes"]),
            "bootProfile": state["bootProfile"] is not None,
            "appliedScopes": _public(self.scopes) if not self.fault else None,
            "selections": state["selections"],
            "egressChecks": (
                self.monitor.egress
                if self.monitor.egress
                and time.monotonic() - self.monitor.egress["observed"] < 60
                else None
            ),
            "remainingChanges": ([self.fault] if self.fault else [])
            + (["旧密文清理未完成"] if self.vault.cleanup_pending else []),
            "recoveryState": "pending" if self.fault else "clear",
            "delayProbes": self.probes.state(),
            "verifiedEntries": None if self.fault else self.verified_entries,
            "trialId": self.trial["trialId"] if self.trial else None,
            "trialRemaining": (
                max(0, int(self.trial["deadline"] - time.monotonic()))
                if self.trial
                else 0
            ),
            "wifiTargets": self._wifi_targets(),
            "backup": (
                {
                    "host": transfer.endpoint(state["dav"]["collection"])[0],
                    "interval": state["dav"]["interval"],
                    "include": state["dav"]["include"],
                }
                if state.get("dav")
                else {}
            ),
            "media": state.get("media", {}),
            "checks": state["checks"],
            "features": state["features"],
            "usageDisplayUnit": state.get("usageDisplayUnit", "auto"),
            "sources": [self._usage_view(s, state) for s in state["sources"]],
            "geo": geodata.inventory(state),
            "resources": list(
                map(resources.summary, state.get("resources", []))
            ),
            "ruleCount": len(self.policy["owners"]),
            "nodeCount": len(self.policy["config"]["proxies"]),
        }

    def groups(self) -> dict:
        """Returns stable IDs paired with isolated display labels."""
        return {
            "items": self._group_view(self.policy),
            "labels": self.policy["labels"],
            "delays": {
                k: v
                for k, v in self.cache.items()
                if v["expires"] > time.monotonic()
            },
        }

    def _import(self, state, args):
        target = args.get("sourceId")
        old = next(
            (s for s in state["sources"] if s["sourceId"] == target), None
        )
        require(not target or old)
        item = copy.deepcopy(
            old
            or {
                "sourceId": secrets.token_hex(6),
                "revision": 0,
                "body": "",
                "enabled": True,
            }
        )
        name = args.get("name", item.get("name"))
        require(
            type(name) is str and 0 < len(name) <= 60 and name.isprintable()
        )
        item["name"] = name
        for key in ("edits", "override", "enabled", "interval", "viaProbe"):
            if key in args:
                item[key] = args[key]
        if "viaProbe" in args:
            require(
                type(args["viaProbe"]) is str
                and (
                    not args["viaProbe"]
                    or args["viaProbe"]
                    in self.state["media"].get("members", [])
                )
            )
        if "operations" in args:
            entries = item.setdefault("edits", {})
            for change in args["operations"]:
                key, mode, value = (
                    change["key"],
                    change["mode"],
                    change["value"],
                )
                require(
                    key in ("rules", "proxies", "proxy-groups")
                    and mode in ("prepend", "delete", "append")
                )
                entries.setdefault(key, {}).setdefault(mode, []).append(value)
        require(type(item["enabled"]) is bool)
        interval = item.get("interval", 0)
        require(
            type(interval) is int
            and (not interval or 900 <= interval <= 604800)
        )
        if args.get("url"):
            require(args.get("confirmFetch") is True, "需批准下载")
            item.pop("usageAt", None)
            item.update(
                url=args["url"],
                headers=args.get("headers", {}),
                etag=None,
                usage={},
            )
            if args.get("draft"):
                item.update(enabled=False, interval=0)
            else:
                self._download(item)
        elif "body" in args:
            item.update(body=args["body"], usage={})
            for key in ("url", "headers", "etag", "viaProbe", "usageAt"):
                item.pop(key, None)
        if (
            old
            and old.get("usageApi")
            and (
                old.get("viaProbe") != item.get("viaProbe")
                or old.get("url") != item.get("url")
            )
        ):
            item["usageApi"].update(auto=False, review=True)
        if (
            not item.get("body")
            and item.get("url")
            and item.get("enabled")
            and not args.get("url")
        ):
            require(args.get("confirmFetch") is True)
            self._download(item)
        require(
            (item["body"] or not item["enabled"])
            and len(item["body"].encode()) <= self.single_limit
        )
        item["revision"] += 1
        if old:
            state["sources"][state["sources"].index(old)] = item
        else:
            state["sources"].append(item)

    def _download_channel(self, source):
        if source.get("url") and source.get("viaProbe"):
            node = source["viaProbe"]
            require(
                self.channel and node in self.state["media"].get("members", []),
                "代理下载路径不可用",
            )
            self.ctrl.select(media.SELECTOR, node)
            return self.channel
        return None

    def _download(self, source):
        return transfer.fetch(
            source,
            proxy=self._download_channel(source),
            limit=self.single_limit,
        )

    def _refresh(self, state, ids, *, scheduled=False):
        results = {}
        for index, source in enumerate(state["sources"]):
            if source["sourceId"] not in ids:
                continue
            require(source["enabled"] and source.get("url"))
            candidate = copy.deepcopy(source)
            row = self._reading(source)
            if row.etag:
                candidate["etag"] = row.etag
            try:
                changed = self._download(candidate)
                if changed:
                    candidate["revision"] += 1
                    core.compile_state(
                        {**state, "disabledRules": [], "sources": [candidate]}
                    )
                    state["sources"][index] = candidate
                else:
                    row.etag = candidate.get("etag")
                    if candidate.get("usageAt") != source.get("usageAt"):
                        row.header = {
                            "at": candidate["usageAt"],
                            "values": candidate["usage"],
                        }
                results[source["sourceId"]] = "已更新" if changed else "未变化"
            except Exception:
                if scheduled:
                    raise
                results[source["sourceId"]] = "失败，沿用旧版"
        require(results, "未选择可刷新的来源")
        return results

    def _reading(self, source):
        return self.readings.setdefault(source["sourceId"], usage.Reading())

    def _usage_view(self, source, state, reading=None):
        if reading is None:
            reading = self.readings.get(source["sourceId"]) or usage.Reading()
        return {
            **_source_summary(source),
            **reading.project(source, state.get("usageDisplayUnit", "auto")),
        }

    @staticmethod
    def _usage_source(state, sid):
        for source in state["sources"]:
            if source["sourceId"] == sid:
                return source
        raise Rejected("来源已移除")

    def _metadata_plan(self, kind, state, owner, details, sample=None):
        # These changes never enter the forwarding-policy transaction.
        summary = {
            "planId": _id(),
            "baseRevision": state["revision"],
            "kind": kind,
            "metadata": True,
            **details,
        }
        self.plan = {
            "summary": summary,
            "metadata": True,
            "state": state,
            "sample": sample,
            "owner": owner,
            "expires": time.monotonic() + 120,
        }
        return summary

    def _usage_plan(self, args, owner):
        state = copy.deepcopy(self.state)
        unit = args.get("usageDisplayUnit")
        if "sourceId" not in args:
            require("usageApi" not in args and unit in usage.UNITS)
            state["usageDisplayUnit"] = unit
            return self._metadata_plan(
                "usage", state, owner, {"usageDisplayUnit": unit}
            )
        source = self._usage_source(state, args["sourceId"])
        if unit == "inherit":
            source.pop("usageDisplayUnit", None)
        elif unit is not None:
            require(unit in usage.UNITS)
            source["usageDisplayUnit"] = unit
        probe = False
        if "usageApi" in args:
            if args["usageApi"] is None:
                source.pop("usageApi", None)
            else:
                probe = usage.configure(source, args["usageApi"])
        usage.check_sources(state["sources"])
        reading = None
        sample = None
        if probe:
            require(args.get("confirmFetch") is True, "请先批准用量查询")
            require(not core.pressure(), "内存不足，暂缓查询")
            sample = self._usage_sample(source)
            reading = usage.Reading()
            reading.sample = sample
        elif not source.get("usageApi"):
            reading = usage.Reading()
        details = {
            "source": self._usage_view(source, state, reading),
            "identified": bool(sample),
        }
        return self._metadata_plan("usage", state, owner, details, sample)

    def _save_metadata(self, plan):
        state = plan["state"]
        summary = plan["summary"]
        self.plan = None
        sid = summary.get("source", {}).get("sourceId")
        purge = False
        same_query = False
        if sid:
            old = self._usage_source(self.state, sid).get("usageApi", {})
            new = self._usage_source(state, sid).get("usageApi", {})
            purge = bool(old) and any(
                old.get(k) != new.get(k) for k in ("url", "headers")
            )
            same_query = all(
                old.get(k) == new.get(k)
                for k in (old.keys() | new.keys()) - {"auto", "minutes"}
            )
        if state != self.state:
            state["revision"] += 1
            self.vault.save(state, purge=purge)
            self._sync_readings(state)
            self.state = state
            self._event("用量设置已保存", "revision")
        if plan["sample"]:
            source = self._usage_source(self.state, sid)
            row = self._reading(source)
            # A query may have completed while the user reviewed the preview.
            if (
                not same_query
                or row.sample.get("at", 0) <= plan["sample"]["at"]
            ):
                row.success(source["usageApi"], plan["sample"])
                self.health("用量查询", target=sid)
        return self.status()

    def _sync_readings(self, state, restoring=False):
        # Run only after the durable revision has committed. A failed or
        # cancelled proposal must not invalidate a working binding.
        before = {s["sourceId"]: s for s in self.state["sources"]}
        keep = {}
        for source in state["sources"]:
            sid = source["sourceId"]
            old = before.get(sid, {})
            prev, api = old.get("usageApi"), source.get("usageApi")
            row = self.readings.get(sid)
            if restoring or old.get("url") != source.get("url"):
                row = None
            if not row:
                row = usage.Reading()
            if restoring or api != prev:
                if not api or api.get("review") or restoring:
                    row.sample = {}
                    row.error = None
                    self._failures.pop(("用量查询", sid), None)
                row.failures = 0
                row.schedule(api, immediate=not prev or not prev.get("auto"))
            if old.get("body") != source["body"] or old.get(
                "headers"
            ) != source.get("headers"):
                row.etag = None
            if row.header or row.etag or api:
                keep[sid] = row
        self.readings = keep

    def _usage_sample(self, source):
        sid = source["sourceId"]
        self.querying = sid
        try:
            proxy = self._download_channel(source)
            values = usage.query(source["usageApi"], proxy)
            if proxy:
                require(
                    self.ctrl.current(media.SELECTOR) == source["viaProbe"],
                    "代理下载路径未核实",
                )
            return {"values": values, "at": time.time()}
        finally:
            self.querying = None

    def _query_usage(self, source):
        api = source.get("usageApi")
        require(api and not api.get("review"), "请先识别并确认绑定")
        row = self._reading(source)
        sid = source["sourceId"]
        try:
            sample = self._usage_sample(source)
        except Exception as error:  # noqa: BLE001 - redact transport errors
            message = (
                str(error) if isinstance(error, Rejected) else "用量查询失败"
            )
            row.failure(api, message)
            self.health("用量查询", error, sid)
            raise Rejected(message) from None
        row.success(api, sample)
        self.health("用量查询", target=sid)

    def poll_usage(self) -> bool:
        """Consumes at most one overdue binding on the serialized worker."""
        if self.trial or self.fault or self.quitting:
            return False
        now = time.monotonic()
        due = [
            (row.due, sid)
            for sid, row in self.readings.items()
            if row.due is not None and row.due <= now
        ]
        if not due:
            return False
        _, sid = min(due)
        try:
            self._query_usage(self._usage_source(self.state, sid))
        except Rejected:
            pass  # Failure and a bounded retry were recorded for this source.
        return True

    def _modify(self, state, args):
        action = args["kind"]
        results = {}
        if action == "copy":
            src = next(
                r for r in state["sources"] if r["sourceId"] == args["sourceId"]
            )
            state["sources"].append(
                {
                    "sourceId": secrets.token_hex(6),
                    "name": src["name"][:48] + " 副本",
                    "interval": src.get("interval", 0),
                    "enabled": False,
                    "body": "",
                    "revision": 1,
                }
            )
        elif action == "import":
            self._import(state, args)
        elif action == "resources":
            if args.get("format") in (
                "geoip",
                "geosite",
                "mmdb",
                "mrs",
            ) or args.get("resourceId") in state.get("geo", {}):
                geodata.stage(state, args, self.vault)
            else:
                resources.refresh(state, args)
        elif action == "refresh":
            results = self._refresh(state, args["ids"])
        elif action == "order":
            existing = {s["sourceId"]: s for s in state["sources"]}
            ids = args["ids"]
            require(set(ids) == existing.keys() and len(ids) == len(existing))
            state["sources"] = [existing[i] for i in ids]
        elif action == "delete":
            items = state["sources"]
            items.remove(
                next(s for s in items if s["sourceId"] == args["sourceId"])
            )
        elif action == "settings":
            for k in ("override", "manual", "mode", "features", "checks"):
                if k in args:
                    state[k] = args[k]
            require(set(state["features"]) <= {"uvloop", "orjson", "ijson"})
            require(type(state["checks"]) is list and len(state["checks"]) <= 3)
            for url in state["checks"]:
                transfer.endpoint(url)
                require("?" not in url, "探测地址不得带查询参数")
        elif action == "dav":
            schedule = args["schedule"]
            if schedule:
                require(
                    set(schedule)
                    == {
                        "collection",
                        "auth",
                        "interval",
                        "recoveryKey",
                        "include",
                    }
                )
                transfer.endpoint(schedule["collection"])
                require(
                    "?" not in schedule["collection"]
                    and type(schedule["interval"]) is int
                    and 3600 <= schedule["interval"] <= 604800
                )
                require(len(store.unpack(schedule["recoveryKey"])) == 32)
                require(
                    set(schedule["include"])
                    <= {s["sourceId"] for s in state["sources"]}
                )
            state["dav"] = schedule
        elif action == "media":
            state["media"] = (
                media.settings(args["media"], self.policy, self.protected_ports)
                if args.get("media")
                else {}
            )
        elif action == "coreReminder":
            require(
                set(args) <= {"kind", "baseRevision", "requestId", "interval"}
            )
            interval = args.get("interval")
            require(
                type(interval) is int
                and (interval == 0 or 3600 <= interval <= 604800)
            )
            state["updates"] = {"reminderSeconds": interval} if interval else {}
        elif action == "rule":
            index = args["index"]
            require(
                type(index) is int and 0 <= index < len(self.policy["ruleKeys"])
            )
            key = self.policy["ruleKeys"][index]
            require(
                self.policy["ruleKeys"].count(key) == 1
                and not self.policy["allRules"][index].startswith("MATCH,"),
                "重复或兜底规则不可单独停用",
            )
            disabled = set(state.get("disabledRules", []))
            if args["disabled"] is True:
                disabled.add(key)
            else:
                disabled.discard(key)
            state["disabledRules"] = sorted(disabled)
        elif action == "network":
            scopes = copy.deepcopy(args["scopes"])
            for side, entry in scopes.items():
                if (
                    side != "local"
                    and entry.get("ports")
                    and not entry.get("passphrase")
                ):
                    previous = state["scopes"].get(side, {})
                    require(
                        all(
                            entry.get(k) == previous.get(k)
                            for k in ("address", "index", "device", "loginName")
                        )
                    )
                    entry["passphrase"] = previous.get("passphrase")
            state["scopes"] = network.build(
                scopes, network.interfaces(), self.protected_ports
            )["sides"]
        elif action == "restore":
            raw = (
                transfer.remote(args["dav"])
                if args.get("dav")
                else store.unpack(args["blob"])
            )
            state = store.restore(
                raw, store.unpack(args["recoveryKey"]), state["revision"]
            )
        elif action == "boot":
            require(type(args["enabled"]) is bool)
            state["bootProfile"] = None
            if args["enabled"]:
                state["bootProfile"] = {
                    "scopes": copy.deepcopy(self.scopes),
                    "revision": state["revision"] + 1,
                }
        else:
            raise Rejected("未知操作")
        return state, results

    def preview(self, args: dict, owner: str) -> dict:
        """Builds a short-lived proposal from server state. Does not apply it."""
        self._revision(args)
        require(not self.trial and not self.fault, "请先完成换网或恢复")
        require(args["kind"] != "boot" or owner == "screen")
        if args["kind"] == "usage":
            return self._usage_plan(args, owner)
        candidate, results = self._modify(copy.deepcopy(self.state), args)
        if args["kind"] == "refresh" and candidate == self.state:
            return self._metadata_plan(
                "refresh", candidate, owner, {"results": results}
            )
        return self._plan(args["kind"], candidate, owner, results)

    def _plan(self, kind, state, owner, results):
        policy = core.compile_state(state)
        groups = _groups(policy)
        if state.get("media"):
            require(state["mode"] == "rule", "请在规则模式启用隔离探测")
            media.settings(state["media"], policy, self.protected_ports)
        for name, selected in list(state["selections"].items()):
            if name == "GLOBAL" and state["mode"] == "global":
                continue
            if name not in groups:
                del state["selections"][name]
            else:
                require(
                    selected in groups[name]["proxies"],
                    "已选成员消失，请先改选",
                )
        scopes = (
            state["scopes"] if kind in ("network", "restore") else self.scopes
        )
        layout = network.build(
            scopes, network.interfaces(), self.protected_ports
        )
        if layout["needsCore"]:
            require(policy["labels"], "请先导入策略")
        baseline = (
            self.ops("preflight", scopes=scopes)["baseline"] if scopes else ""
        )
        summary = {
            "planId": _id(),
            "kind": kind,
            "baseRevision": state["revision"],
            "mode": state["mode"],
            "updateHost": (
                transfer.endpoint(release.LATEST)[0]
                if state.get("updates", {}).get("reminderSeconds")
                else None
            ),
            "reminderInterval": state.get("updates", {}).get("reminderSeconds", 0),
            "before": _public(self.scopes),
            "after": _public(scopes),
            "notes": policy["notes"],
            "diff": dashboard.comparison(
                self.state, self.policy, state, policy
            ),
            "networkBaseline": baseline,
            "networkActions": (
                network.operations(layout, "clash-go")
                if scopes != self.scopes
                else []
            ),
            "origins": policy["origins"],
            "results": results,
            "sources": [self._usage_view(s, state) for s in state["sources"]],
            "backup": (
                {
                    "host": transfer.endpoint(state["dav"]["collection"])[0],
                    "interval": state["dav"]["interval"],
                    "include": state["dav"]["include"],
                }
                if state.get("dav")
                else {}
            ),
            "media": state.get("media", {}),
            "checks": state["checks"],
            "features": state["features"],
            "geo": geodata.inventory(state),
            "resources": list(
                map(resources.summary, state.get("resources", []))
            ),
            "groups": list(groups),
            "labels": policy["labels"],
            "schedules": policy["schedules"],
            "needsFallback": policy["needsFallback"],
            "rules": len(policy["owners"]),
            "nodes": len(policy["config"]["proxies"]),
            "default": (
                policy["owners"][-1]
                if policy["owners"] and not policy["needsFallback"]
                else None
            ),
            "targets": sorted(
                {n["server"] for n in policy["config"]["proxies"]}
            ),
            "bootProfile": state["bootProfile"] is not None,
            "dns": sorted(policy["config"].get("dns", {})),
            "requiresTouch": kind == "boot"
            or any(
                v.get("singleArm") and v != self.scopes.get(k)
                for k, v in scopes.items()
            ),
        }
        self.plan = {
            "summary": summary,
            "state": state,
            "policy": policy,
            "owner": owner,
            "expires": time.monotonic() + 120,
            "scopes": scopes,
            "baseline": baseline,
        }
        return summary

    def _stage_objects(self, state):
        files = {}
        for item in state.get("geo", {}).values():
            raw = geodata.content(self.vault, item)
            self.ops(
                "materialize",
                binary=raw,
                size=len(raw),
                leaf=item["leaf"],
                digest=item["digest"],
                public=item.get("public", False),
            )
            files[item["leaf"]] = item["digest"]
        return files

    def _apply_network(self, scopes, config, selected, baseline, state=None):
        layout = network.build(
            scopes, network.interfaces(), self.protected_ports
        )
        files = (
            self._stage_objects(state or self.state)
            if layout["needsCore"]
            else {}
        )
        cfg = copy.deepcopy(config)
        options = (state or self.state).get("media")
        channel = (
            media.attach(cfg, options)
            if options and layout["needsCore"]
            else None
        )
        self.ops(
            "apply",
            scopes=scopes,
            config=cfg,
            baseline=baseline,
            files=files,
            channel=channel,
        )
        live = (
            self.ctrl.verify(cfg, layout, selected)
            if layout["needsCore"]
            else {}
        )
        self._audit(scopes)
        self.channel = channel
        return live

    def _audit(self, scopes):
        self.verified_entries = None
        result = self.ops("audit", scopes=scopes)
        if isinstance(result, dict):
            self.verified_entries = result.get("verifiedEntries")

    def apply(self, ident: str, args: dict, owner: str) -> dict:
        """Commits verified state or re-applies the old forwarding policy."""
        self._revision(args)
        plan = self.plan
        if not (
            plan
            and plan["summary"]["planId"] == ident
            and plan["expires"] > time.monotonic()
            and (owner == plan["owner"] or owner == "screen")
        ):
            raise Conflict("预览过期或已被替换")
        if plan.get("metadata"):
            require(owner == plan["owner"])
            return self._save_metadata(plan)
        state, policy = plan["state"], plan["policy"]
        require(state["revision"] == self.state["revision"])
        require(not plan["summary"]["requiresTouch"] or owner == "screen")
        if policy["needsFallback"]:
            require(args.get("fallback") in _groups(policy), "请选择兜底")
            state["fallback"] = args["fallback"]
            policy = core.compile_state(state)
        require(not policy["needsFallback"])
        scopes = plan["scopes"]
        boot = plan["summary"]["kind"] == "boot"
        if boot and state["bootProfile"]:
            state["bootProfile"]["baseline"] = plan["baseline"]
        active = (
            bool(scopes or self.scopes)
            and not boot
            and plan["summary"]["kind"] not in ("coreReminder", "dav")
        )
        require(not active or not self.delay_job, "请等待本轮节点测速结束")
        if scopes:
            require(
                self.ops("preflight", scopes=scopes)["baseline"]
                == plan["baseline"],
                "网络基线已变化",
            )
        state["revision"] += 1
        self.plan = None
        try:
            live = (
                self._apply_network(
                    scopes,
                    policy["config"],
                    state["selections"],
                    plan["baseline"],
                    state,
                )
                if active
                else self.live
            )
            if (
                not active
                and plan["summary"]["kind"] == "resources"
                and state.get("geo")
            ):
                require(core.CORE.exists(), "请先安装内核，用于离线核验资源")
                self.ops(
                    "verify-assets",
                    files=self._stage_objects(state),
                    config=policy["config"],
                )
            self.vault.save(
                state,
                purge=plan["summary"]["kind"] in ("delete", "restore")
                or (
                    plan["summary"]["kind"] == "resources"
                    and not state.get("geo")
                ),
            )
        except Exception:
            if active:
                try:
                    if not self.scopes or not any(
                        s.get("path") == "tun" for s in self.scopes.values()
                    ):
                        self.ops("recover")
                    if self.scopes:
                        baseline = self.ops("preflight", scopes=self.scopes)[
                            "baseline"
                        ]
                        self.live = self._apply_network(
                            self.scopes,
                            self.policy["config"],
                            self.state["selections"],
                            baseline,
                        )
                except _IO_ERRORS:
                    self.fault = "旧配置恢复未完成"
            raise
        self._sync_readings(state, plan["summary"]["kind"] == "restore")
        self.state, self.policy, self.scopes, self.live = (
            state,
            policy,
            scopes,
            live,
        )
        self.monitor.reset()
        if plan["summary"]["kind"] in ("network", "restore"):
            self.resume_notice = ""
        if plan["summary"]["kind"] in ("coreReminder", "restore"):
            if self.update_blocked == _PAUSED:
                self.update_blocked = None
            self.core_notice = None
            self.next_reminder = time.monotonic() + state["updates"].get(
                "reminderSeconds", 0
            )
        self.cache.clear()
        self.rounds.clear()
        self.streak.clear()
        try:
            geodata.collect(self.vault)
        except (OSError, ValueError) as error:
            self.health("资源清理", error)
        else:
            self.health("资源清理")
        if self._failures:
            active = {s["sourceId"] for s in state["sources"]}
            active.update(r["id"] for r in state.get("resources", []))
            active.update(r["id"] for r in state.get("geo", {}).values())
            for key in list(self._failures):
                if key[1] and key[1] not in active:
                    del self._failures[key]
        if plan["summary"]["kind"] == "dav":
            self._failures.pop(("定时备份", ""), None)
            self.next_dav = time.monotonic() + state.get("dav", {}).get(
                "interval", 0
            )
        self._event("修订已提交", "revision")
        return self.status()

    def reopen(self) -> None:
        """Consume the previous clean exit once, without granting boot rights."""
        try:
            saved = self.ops("take-reopen")
            if not saved:
                return
            scopes = self.state["scopes"]
            require(
                scopes and not self.scopes and not self.trial and not self.plan
            )
            require(not self.fault and not self.quitting)
            require(
                hashlib.sha256(storage.encode(scopes)).hexdigest()
                == saved["scopes"]
            )
            self._restore_scopes({**saved, "scopes": scopes}, "重开")
        except _IO_ERRORS:
            self.resume_notice = "恢复条件已变化，请在网络接入重新审查"
            self._event(self.resume_notice)

    def start_approved(self) -> None:
        """Reconciles a boot grant only for its exact revision and baseline."""
        self._restore_scopes(self.state["bootProfile"], "自启")

    def _restore_scopes(self, grant, source):
        if not grant or not grant["scopes"]:
            return
        if grant["revision"] != self.state["revision"]:
            self.resume_notice = source + "修订已变化，请在触屏重新授权"
            self._event(self.resume_notice)
            return
        scopes = grant["scopes"]
        problem = "接口或端口检查失败"
        try:
            baseline = self.ops("preflight", scopes=scopes)["baseline"]
            problem = "网络基线已变化"
            require(baseline == grant["baseline"])
            problem = "网络接管或内核核验失败"
            live = self._apply_network(
                scopes,
                self.policy["config"],
                self.state["selections"],
                grant["baseline"],
            )
        except _IO_ERRORS:
            self.resume_notice = source + problem + "，请检查网络接入"
            self._event(self.resume_notice)
            try:
                self.ops("recover")
            except _IO_ERRORS:
                self.fault = source + "恢复未完成"
            return
        self.resume_notice = ""
        self.scopes, self.live = scopes, live

    def select(
        self,
        group: str,
        args: dict,
        automatic: bool = False,
        *,
        operator: bool = False,
    ) -> dict:
        """Persists only after readback. Also rolls back ambiguous timeouts."""
        self._revision(args)
        require(self.live and not self.fault and not self.trial)
        row = next(g for g in self._group_view(self.policy) if g["id"] == group)
        member = args["member"]
        require(
            (
                row["kind"] == "select"
                or (automatic or operator)
                and group in self.policy["schedules"]
            )
            and member in row["members"]
        )
        old = self.ctrl.current(group)
        require(old == row["now"], "组选择已变化")
        candidate = copy.deepcopy(self.state)
        candidate["selections"][group] = member
        candidate["revision"] += 1
        try:
            self.ctrl.select(group, member)
            self.vault.save(candidate)
        except Exception:
            try:
                self.ctrl.select(group, old)
            except _IO_ERRORS:
                self.fault = "选择恢复未完成"
                self.live[group]["now"] = None
            raise
        self.live[group]["now"] = member
        self.state = candidate
        self.rounds.clear()
        self.streak.clear()
        self.hold[group] = time.monotonic() + 600
        if not automatic:
            self.monitor.reset()
            self.monitor.cooldown = time.monotonic() + 600
        self.plan = None
        return self.status()

    def _resume_after_wifi(self):
        scopes = self.paused_scopes
        self.paused_scopes = {}
        if not scopes:
            return
        try:
            baseline = self.ops("preflight", scopes=scopes)["baseline"]
            self.live = self._apply_network(
                scopes,
                self.policy["config"],
                self.state["selections"],
                baseline,
            )
            self.scopes = scopes
        except Exception:
            self.fault = "换网后原授权入口恢复未完成"
            raise

    def _wifi_targets(self):
        targets = list(self.state["checks"])
        extra = self.state.get("media", {}).get("exitURL")
        if extra and extra not in targets:
            targets.append(extra)
        return [
            url
            for url in targets
            if any(c.isalpha() for c in transfer.endpoint(url)[0])
        ]

    def _try_wifi(self, action, args, **fields):
        require(not self.delay_job, "请等待本轮节点测速结束")
        url = None
        if action == "trial" or fields.get("enabled"):
            approved = self._wifi_targets()
            index = args.get("probeIndex")
            require(
                args.get("confirmProbe") is True
                and type(index) is int
                and 0 <= index < len(approved),
                "请选择已批准的换网探测目标",
            )
            url = approved[index]
            transfer.backend()

        require(
            all(
                s.get("path", "off") == "off" and not s.get("dnsPort")
                for s in self.scopes.values()
            ),
            "请先关闭 TUN 和共享",
        )
        if self.scopes:
            self.ops("recover")
            self.paused_scopes = self.scopes
            self.scopes, self.live, self.channel = {}, {}, None
        self.scan.clear()
        self.plan = None
        try:
            trial = self.ops(action, **fields)
        except Exception:
            self._resume_after_wifi()
            raise
        self.trial = {
            **trial,
            "targetURL": url,
            "deadline": trial.get(
                "deadline", time.monotonic() + trial["remaining"]
            ),
        }
        try:
            if url:
                transfer.wifi_check(url, trial["route"])
            require(time.monotonic() < self.trial["deadline"], "换网试用超时")
        except Exception:
            self._finish_wifi(False)
            raise
        return {
            "trialId": trial["trialId"],
            "remaining": self.status()["trialRemaining"],
        }

    def _finish_wifi(self, keep):
        trial = self.trial
        try:
            if keep and trial.get("targetURL"):
                require(time.monotonic() < trial["deadline"])
                transfer.wifi_check(trial["targetURL"], trial["route"])
            result = self.ops(
                "confirm" if keep else "cancel", trialId=trial["trialId"]
            )
        except Exception:
            if keep:
                self._finish_wifi(False)
            else:
                self.fault = "无线回切未完成"
            raise
        self.trial = None
        self._resume_after_wifi()
        if keep:
            require(result["confirmed"], "换网已回切")
        return result

    def maintain(self, ticks: int) -> DelayJob | None:
        """Checks pressure once before running optional maintenance."""
        self.check()
        if ticks % 5 == 0:
            self.budget.flush()
        self.probes.paused = core.pressure()
        if self.probes.paused:
            self.cache.clear()
            self.rounds.clear()
            self.streak.clear()
        elif self.delay_job:
            return
        elif ticks % 30 == 0:
            self.scheduled()
            self.poll_usage()
        elif self.poll_usage():
            return
        elif self.state.get("media") and (
            ticks % 2 or not self.policy["schedules"]
        ):
            self.monitor.step(self)
        elif self.policy["schedules"]:
            return self.reserve_delays()

    def check(self) -> None:
        """Reconciles live state on the manager's serialized maintenance queue."""
        now = time.monotonic()
        for name in ("upgrade_offer", "upload", "font_offer"):
            ticket = getattr(self, name)
            if ticket and now >= ticket["expires"]:
                setattr(self, name, None)
        if self.plan and now > self.plan["expires"]:
            self.plan = None
            geodata.collect(self.vault)
        if self.trial and now >= self.trial["deadline"]:
            self._finish_wifi(False)
        if not self.scopes or self.trial or now < self.next_check:
            return
        self.next_check = now + 15
        try:
            self._audit(self.scopes)
            if self.live:
                self.live = self.ctrl.groups()
            self.retries = 0
            if self.fault == "内核故障":
                self.fault = None
            self.health("健康检查")
        except _IO_ERRORS as error:
            self.fault = "内核故障"
            self.rounds.clear()
            self.streak.clear()
            if self.retries < 3 and self.live:
                self.next_check = now + (2, 5, 15)[self.retries]
                self.retries += 1
                self.ops("restart", scopes=self.scopes)
                layout = network.build(
                    self.scopes, network.interfaces(), self.protected_ports
                )
                self.live = self.ctrl.verify(
                    self.policy["config"], layout, self.state["selections"]
                )
            self.health("健康检查", error)

    def reserve_delays(self) -> DelayJob | None:
        """Reserves one batch. Only the serial writer may mutate round state."""
        if (
            not self.live
            or self.plan
            or self.trial
            or self.fault
            or self.quitting
            or self.delay_job
            or self.probes.paused
        ):
            return None
        now = time.monotonic()
        for group, spec in self.policy["schedules"].items():
            if now < self.hold.get(group, 0):
                continue
            live = self.live.get(group)
            approved = _groups(self.policy)[group]["proxies"]
            if (
                not live
                or live.get("members") != approved
                or len(approved) > spec["budget"]
                or not approved
            ):
                self.rounds.pop(group, None)
                self.streak.pop(group, None)
                continue
            batch = self.rounds.setdefault(
                group,
                {
                    "revision": self.state["revision"],
                    "old": live["now"],
                    "todo": list(approved),
                    "samples": {},
                    "start": now,
                },
            )
            if (
                batch["revision"] != self.state["revision"]
                or live["now"] != batch["old"]
            ):
                self.rounds.pop(group)
                self.streak.pop(group, None)
                continue
            nodes = tuple(batch["todo"][: self.probes.limit])
            del batch["todo"][: len(nodes)]
            job = DelayJob(
                group,
                batch["revision"],
                batch["old"],
                tuple(approved),
                nodes,
                spec["target"],
            )
            self.delay_job = job
            return job
        return None

    def finish_delays(self, job: DelayJob, results: list) -> None:
        """Commits fresh results in policy order, never in completion order."""
        if self.delay_job is not job:
            return
        self.delay_job = None
        group = job.group
        batch = self.rounds.get(group)
        spec = self.policy["schedules"].get(group)
        live = self.live.get(group, {})
        now = time.monotonic()
        if (
            not batch
            or not spec
            or self.quitting
            or self.plan
            or self.trial
            or self.fault
            or self.probes.paused
            or core.pressure()
            or job.revision != self.state["revision"]
            or live.get("now") != job.current
            or tuple(live.get("members", ())) != job.members
            or spec["target"] != job.target
            or now - batch["start"] >= spec["interval"]
            or len(job.nodes) != len(results)
        ):
            self.rounds.pop(group, None)
            self.streak.pop(group, None)
            return
        samples = batch["samples"]
        for node, delay in zip(job.nodes, results):
            if type(delay) is not int or delay <= 0:
                self.cache.pop(node, None)
                continue
            samples[node] = delay
            self.cache[node] = dict(
                delay=delay,
                target=job.target,
                revision=job.revision,
                expires=now + 60,
            )
        if batch["todo"]:
            return
        self.rounds.pop(group)
        self.hold[group] = now + spec["interval"]
        if not samples:
            self.streak.pop(group, None)
            return
        candidate = (
            next(iter(samples))
            if spec["kind"] == "fallback"
            else min(samples, key=samples.get)
        )
        old = job.current
        if candidate == old or (
            spec["kind"] == "url-test"
            and old in samples
            and samples[old] <= samples[candidate] + spec["tolerance"]
        ):
            self.streak.pop(group, None)
            return
        if self.streak.pop(group, None) == (old, candidate):
            self.select(
                group,
                {"member": candidate, "baseRevision": job.revision},
                automatic=True,
            )
        else:
            self.streak[group] = (old, candidate)

    def probe_step(self) -> None:
        """Runs a standalone probe turn without the asynchronous manager."""
        job = self.reserve_delays()
        if job:
            self.finish_delays(
                job,
                [
                    self.probes.measure(self.ctrl, node, job.target)
                    for node in job.nodes
                ],
            )

    def scheduled(self) -> None:
        """Refreshes only approved sources, with bounded failure backoff."""
        if self.plan or self.trial or self.fault or self.quitting:
            return
        now = time.monotonic()
        schedule = self.state.get("dav")
        if schedule and now >= self.next_dav:
            self.next_dav = now + schedule["interval"]
            try:
                blob = store.backup(
                    self.state,
                    schedule["include"],
                    store.unpack(schedule["recoveryKey"]),
                )
                self.last_dav = transfer.remote(schedule, blob)
                self._event("定时备份已核验", "backup")
                self.health("定时备份")
            except Exception as error:  # noqa: BLE001 - isolate WebDAV
                self.health("定时备份", error)
            return
        interval = self.state.get("updates", {}).get("reminderSeconds")
        if (interval and now >= self.next_reminder and not self.update_blocked
                and not (self.upgrade_offer and now < self.upgrade_offer["expires"])):
            self.next_reminder = now + interval
            try:
                # A timer has no administrator session or install capability.
                self.update("check", {})
                self.health("内核版本提醒")
            except Exception as error:
                self.health("内核版本提醒", error)
            return
        for item in [
            *self.state.get("geo", {}).values(),
            *self.state.get("resources", []),
        ]:
            interval = item.get("interval", 0)
            if (
                not interval
                or self.next_data.setdefault(item["id"], now + interval) > now
            ):
                continue
            self.next_data[item["id"]] = now + interval
            try:
                preview = self.preview(
                    {
                        "kind": "resources",
                        "resourceId": item["id"],
                        "confirmFetch": True,
                        "baseRevision": self.state["revision"],
                    },
                    "timer",
                )
                if self.plan["state"] == self.state:
                    self.plan = None
                else:
                    self.apply(preview["planId"], preview, "timer")
                self.health("资源刷新", target=item["id"])
            except Exception as error:  # noqa: BLE001 - reject whole candidate
                self.plan = None
                self.health("资源刷新", error, item["id"])
            return
        for src in self.state["sources"]:
            interval = src.get("interval", 0)
            if not (src["enabled"] and src.get("url") and interval):
                continue
            sid = src["sourceId"]
            due, failures = self.next_refresh.setdefault(
                sid, (now + interval, 0)
            )
            if now < due:
                continue
            try:
                state = copy.deepcopy(self.state)
                results = self._refresh(state, [sid], scheduled=True)
                if state != self.state:
                    preview = self._plan("refresh", state, "timer", results)
                    require(not preview["needsFallback"])
                    require(preview["schedules"] == self.policy["schedules"])
                    for name in preview["schedules"]:
                        require(
                            _groups(self.policy)[name]
                            == _groups(self.plan["policy"])[name]
                        )
                    self.apply(preview["planId"], preview, "timer")
                failures = 0
                self.health("订阅刷新", target=sid)
            except Exception as error:  # noqa: BLE001 - isolate each source
                failures = min(4, failures + 1)
                self.health("订阅刷新", error, sid)
                self.plan = None
            self.next_refresh[sid] = (now + interval * (2**failures), failures)
            return

    @property
    def protected_ports(self) -> set[int]:
        """Returns active or preferred management and remote API ports."""
        return self.web.protected | (
            {self.external_port} if self.external_port else set()
        )

    def business_ports(self) -> set[int]:
        """Collects proxy, DNS and probe ports, including approved profiles."""
        result = {self.external_port} if self.external_port else set()
        boot = self.state.get("bootProfile") or {}
        for scopes in (
            self.scopes,
            self.state["scopes"],
            boot.get("scopes", {}),
        ):
            for scope in scopes.values():
                result.update(scope.get("ports", {}).values())
                if scope.get("dnsPort"):
                    result.add(scope["dnsPort"])
        if self.state.get("media"):
            result.add(self.state["media"]["port"])
        return result

    def action(self, route: str, args: dict, owner: str) -> dict:
        """Dispatches an authenticated, revision-bound action, never a command."""
        self._revision(args)
        require(not self.quitting)
        if route == "webport":
            require(not self.trial, "请先结束换网")
            revision = self.web.prefs["revision"]
            result = self.web.save(args, self.business_ports())
            if self.web.prefs["revision"] != revision:
                # A reviewed network draft used the old management exclusion.
                self.plan = None
            return result
        if route == "runtime":
            field = args["field"]
            require(field in ("autoStartEnabled", "backgroundEnabled"))
            require(type(args["enabled"]) is bool)
            if (
                type(args.get("runRevision")) is not int
                or args["runRevision"] != self.runtime["runRevision"]
            ):
                raise Conflict("运行设置已变化，请刷新")
            value = self.runtime | {
                field: args["enabled"],
                "runRevision": self.runtime["runRevision"] + 1,
            }
            self.vault.save_runtime(value)
            self.runtime = value
            return self.status()
        if route == "logs/clear":
            require(args.get("confirm") is True, "请确认清空日志")
            result = self.budget.clear()
            self.logs.clear()
            return result
        if self.trial:
            require(
                route in ("wifi/confirm", "stop", "recover"), "请先完成换网"
            )
        if route == "sources/usage":
            require(set(args) <= {"baseRevision", "requestId", "sourceId"})
            source = self._usage_source(self.state, args["sourceId"])
            require(not self.fault and not core.pressure(), "暂缓用量查询")
            self._query_usage(source)
            return self._usage_view(source, self.state)
        if route in (
            "plans",
            "sources/import",
            "sources/refresh",
            "restores",
            "resources/refresh",
        ):
            kind = {
                "sources/import": "import",
                "sources/refresh": "refresh",
                "restores": "restore",
                "resources/refresh": "resources",
            }.get(route, args.get("kind"))
            return self.preview({**args, "kind": kind}, owner)
        if re.fullmatch(r"plans/[a-f0-9]{24}/apply", route):
            return self.apply(route.split("/")[1], args, owner)
        if re.fullmatch(r"groups/[\w-]+/select", route):
            return self.select(
                route.split("/")[1], args, operator=owner != "remote"
            )
        if route == "resources/font":
            require(
                set(args)
                <= {"baseRevision", "requestId", "expected", "url", "size"}
            )
            expected = args.get("expected")
            require(
                isinstance(expected, str)
                and release.SHA.fullmatch(expected.lower()),
                "请提供扩展包的 SHA-256",
            )
            url, size = args.get("url", ""), args.get("size")
            require(type(url) is str)
            if url:
                require(size is None)
                host = transfer.endpoint(url)[0]
            else:
                require(type(size) is int and 4 < size <= release.MAX_FONT)
                host = None
            self.font_offer = {
                "id": _id(),
                "owner": owner,
                "revision": self.state["revision"],
                "expires": time.monotonic() + 120,
                "url": url,
                "size": size,
                "digest": expected.lower(),
            }
            return {
                "offer": self.font_offer["id"],
                "size": size,
                "host": host,
                "digest": expected.lower(),
            }
        if route in ("fonts/file", "fonts/install"):
            offer = self.font_offer
            require(
                offer
                and offer["owner"] == owner
                and offer["id"] == args["offer"]
                and offer["expires"] > time.monotonic()
                and offer["revision"] == self.state["revision"]
            )
            self.font_offer = None
            if route == "fonts/file":
                raw = args["binary"]
                require(not offer["url"] and len(raw) == offer["size"])
            else:
                require(offer["url"])
                code, _, raw = transfer.request(offer["url"], release.MAX_FONT)
                require(code == 200, "字库下载失败")
            require(
                hashlib.sha256(raw).hexdigest() == offer["digest"],
                "字库 SHA-256 不匹配",
            )
            try:
                release.check_face(raw)
            except (TypeError, ValueError, ImportError, AttributeError):
                raise Rejected("字库格式、映射或许可不正确") from None
            return self.ops(
                "install-font",
                binary=raw,
                size=len(raw),
                expected=offer["digest"],
            )
        if route == "network/preview":
            return self.preview({**args, "kind": "network"}, owner)
        if route == "resources/prepare":
            require(
                args.get("kind") == "resources"
                and args.get("format") in ("geoip", "geosite", "mmdb", "mrs")
            )
            self.upload = {
                "id": _id(),
                "args": args,
                "expires": time.monotonic() + 120,
                "owner": owner,
            }
            return {"uploadId": self.upload["id"]}
        if route == "resources/file":
            upload = self.upload
            self.upload = None
            require(
                upload
                and upload["id"] == args["offer"]
                and upload["owner"] == owner
                and upload["expires"] > time.monotonic()
            )
            return self.preview(
                {**upload["args"], "binary": args["binary"]}, owner
            )
        if route == "monitor/disconnect":
            return dashboard.disconnect(self, args["connection"])
        if route in (
            "updates/check",
            "updates/apply",
            "updates/rollback",
            "updates/file",
        ):
            return self.update(route.split("/")[1], args, owner)
        if route == "cores/stage":
            require(type(args.get("binary")) is bytearray)
            return self.update("import", args, owner)
        if route == "backups/list":
            return {"versions": transfer.dav_versions(args["dav"])}
        if route in ("backups", "backups/export"):
            key = store.unpack(args["recoveryKey"])
            require(len(key) == 32)
            blob = store.backup(self.state, args.get("include", []), key)
            if args.get("dav"):
                return {"version": transfer.remote(args["dav"], blob)}
            return {"blob": _b64(blob)}
        if route in ("probes/exit", "probes/run", "probes"):
            require(
                not self.delay_job and not core.pressure(),
                "等待当前探测或内存恢复",
            )
        if route == "probes/exit":
            return self.monitor.exit_check(self, args["node"])
        if route == "probes/run":
            return {"requests": self.monitor.start(self)}
        if route == "probes/cancel":
            self.rounds.clear()
            self.streak.clear()
            self.monitor.reset()
            self.monitor.due = time.monotonic() + self.state.get(
                "media", {}
            ).get("interval", 0)
            return {"cancelled": True}
        if route == "probes":
            node, url = args["node"], args["target"]
            require(
                self.live
                and node in self.policy["labels"]
                and url in self.state["checks"]
            )
            delay = self.ctrl.delay(node, url)
            self.cache[node] = {
                "delay": delay,
                "expires": time.monotonic() + 60,
                "target": url,
                "revision": self.state["revision"],
            }
            return {"delay": delay}
        if route == "wifi/power":
            require(
                set(args)
                <= {
                    "enabled",
                    "requestId",
                    "baseRevision",
                    "probeIndex",
                    "confirmProbe",
                }
                and type(args["enabled"]) is bool
            )
            return self._try_wifi("power", args, enabled=args["enabled"])
        if route == "wifi/scan":
            require(
                not self.trial
                and all(
                    s.get("path", "off") == "off" for s in self.scopes.values()
                )
            )
            result = self.ops("scan")
            self.scan = {
                _id(): (r, time.monotonic() + 90) for r in result["targets"]
            }
            return {
                "targets": [{**v[0], "id": k} for k, v in self.scan.items()]
            }
        if route == "wifi/trial":
            require(
                set(args)
                <= {
                    "targetId",
                    "baseRevision",
                    "requestId",
                    "probeIndex",
                    "confirmProbe",
                }
            )
            target, deadline = self.scan[args["targetId"]]
            require(deadline > time.monotonic() and not self.trial)
            return self._try_wifi("trial", args, target=target)
        if route == "wifi/confirm":
            require(self.trial and args["trialId"] == self.trial["trialId"])
            return self._finish_wifi(args["keep"] is True)
        if route == "stop":
            require(args.get("confirm") is True, "请先确认完全退出")
            scopes = self.scopes if not self.fault and not self.trial else {}
            if scopes:
                try:
                    self._audit(scopes)
                except _IO_ERRORS:
                    scopes = {}
            receipt = self.ops(
                "prepare-quit", revision=self.state["revision"], scopes=scopes
            )
            self.quitting = True
            self.plan = None
            self.rounds.clear()
            self.streak.clear()
            return {"accepted": True, "staged": receipt["staged"]}
        if route == "recover":
            self.plan = None
            self.rounds.clear()
            self.streak.clear()
            try:
                self.ops(route)
            except _IO_ERRORS:
                self.fault = "网络恢复未完成"
                raise
            self.scopes, self.live, self.trial, self.fault = {}, {}, None, None
            self.health("健康检查")
            self.verified_entries = 0
            return {"accepted": True}
        raise Rejected("不支持的操作")

    def _pause_reason(self):
        return _PAUSED if self.state.get("updates", {}).get("paused") else None

    def _pause_updates(self):
        # Persist revocation before switching. Power loss must not re-enable it.
        if not self._pause_reason():
            state = {
                **self.state,
                "revision": self.state["revision"] + 1,
                "updates": {"paused": True},
            }
            self.vault.save(state)
            self.state = state
            self.plan = None
        self.core_notice = None
        self.update_blocked = _PAUSED

    def _check_update(self, info, owner):
        self.upgrade_offer = None
        try:
            doc = self.ops("upgrade-check")
        except _IO_ERRORS:
            raise Rejected(
                "无法取得官方稳定版摘要，请检查网络或稍后重试"
            ) from None
        if (
            not info.get("unverified")
            and info.get("active")
            and release.version(doc["version"])
            <= release.version(info["active"])
        ):
            self.core_notice = None
            return {**info, "available": False}
        self.core_notice = doc["version"]
        if owner is None:
            return {"available": True, "candidate": self.core_notice}
        self.upgrade_offer = {
            "id": _id(),
            "owner": owner,
            "doc": doc.copy(),
            "active": info.get("active"),
            "revision": self.state["revision"],
            "expires": time.monotonic() + 600,
        }
        return {
            **info,
            "offer": self.upgrade_offer["id"],
            "available": True,
            "candidate": doc["version"],
            "size": doc["bytes"],
            "arch": doc["arch"],
            "digest": doc["sha256"],
        }

    def _candidate(self, action, args, owner, active):
        if action == "import":
            blob = args["binary"]
            assets = self.ops("upgrade-offline")["assets"]
            digest = hashlib.sha256(blob).hexdigest()
            doc = next(
                (
                    item
                    for item in assets
                    if item["sha256"] == digest and item["bytes"] == len(blob)
                ),
                None,
            )
            require(doc, "文件与内置或已缓存的官方 SHA-256 不匹配")
            return doc["version"], blob

        offer = self.upgrade_offer
        require(
            offer
            and offer["owner"] == owner
            and offer["active"] == active
            and offer["id"] == args.get("offer")
            and offer["revision"] == self.state["revision"]
            and time.monotonic() < offer["expires"],
            "请重新检查官方版本",
        )
        self.upgrade_offer = None
        doc = offer["doc"]
        if action == "file":
            blob = args["binary"]
            require(type(blob) is bytearray)
        else:
            # Account for bounded redirect bodies separately from the gzip.
            code, _, blob = transfer.request(
                release.official(doc["arch"], doc["version"]),
                doc["bytes"] + 32768,
                release=True,
            )
            require(code == 200, "内核下载失败")
        require(release.matches(blob, doc), "内核与官方 SHA-256 不匹配")
        return doc["version"], blob

    def update(self, action: str, args: dict, owner: str | None = None) -> dict:
        """Checks or applies an official asset, with no caller-defined source."""
        require(not self.trial and not self.fault)
        require(action in ("check", "apply", "file", "import", "rollback"))
        require(owner != "timer" and (owner or action == "check"),
                "必须由管理员确认安装")
        allowed = {"baseRevision", "requestId"}
        if action in ("file", "import"):
            allowed.add("binary")
        if action in ("apply", "file", "import"):
            allowed.add("offer")
        require(set(args) <= allowed, "只接受官方内核来源")
        info = self.ops("upgrade-status")
        require(not info["pending"], "存在未结升级，请先恢复")
        if action == "check":
            return self._check_update(info, owner)
        require(not self.delay_job, "请等待本轮节点测速结束")
        self.rounds.clear()
        self.streak.clear()
        previous = self.engine_version
        if action == "rollback":
            require(
                info.get("previous") and info.get("active"), "没有可回退内核"
            )
            self._pause_updates()
            tag, blob = None, b""
        else:
            tag, blob = self._candidate(action, args, owner, info.get("active"))
            if not info.get("unverified") and info.get("active"):
                require(
                    release.version(tag) > release.version(info["active"]),
                    "禁止降级或重复安装",
                )

        def verify(expected):
            self.ctrl.expected_version = expected
            if self.live:
                layout = network.build(
                    self.scopes, network.interfaces(), self.protected_ports
                )
                self.live = self.ctrl.verify(
                    self.policy["config"], layout, self.state["selections"]
                )
                self._audit(self.scopes)

        try:
            new = self.ops("upgrade", binary=blob, version=tag, size=len(blob))
            self.core_notice = None
            if new.get("recovered"):
                self.engine_version = new["active"]
                self.ctrl.expected_version = self.engine_version
                self.update_blocked = (
                    _REIMPORT if new["unverified"] else self._pause_reason()
                )
                return {
                    "version": self.engine_version,
                    "recovered": True,
                    "unverified": new["unverified"],
                }
            verify(new["version"])
            self.ops("upgrade-finish", commit=True)
            self.engine_version = new["version"]
        except Exception:
            self.update_blocked = "版本切换失败，请重新检查"
            try:
                self.ops("upgrade-finish", commit=False)
                verify(previous)
            except _IO_ERRORS:
                self.fault = "内核回退未核验"
            raise
        finally:
            self.upgrade_offer = None
        self.update_blocked = self._pause_reason()
        self._event("内核版本已核验", "upgrade")
        return {"version": self.engine_version, "verified": True}
