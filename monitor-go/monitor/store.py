"""Atomic preferences, device-bound secrets and compact live projections."""

import base64
import copy
import json
import os
import secrets
from collections import deque
from pathlib import Path

from shared import quota, storage

from . import records, rules


class Conflict(rules.Invalid):
    """Concurrent change detected before persistence."""


def point(item: dict) -> list:
    """Projects a real sample onto the unchanged chart columns."""
    return [item["timeMs"], *[item["metrics"].get(k) for k in rules.TOP]]


class Board:
    """Owns credentials and configuration. Call update on a serial writer."""

    def __init__(self, data: Path, history: Path, extra=None, key=None):
        self.budget = quota.Budget(data, history, extra)
        self.data = self.budget.data
        self.archive = records.Archive(self.budget)
        self.path = self.data / "settings.json"
        self.config = (
            rules.preferences(self.path.read_bytes())
            if self.path.exists()
            else copy.deepcopy(rules.INITIAL)
        )
        self._key = key
        self.status = {}
        self.series = {}
        self.breaks = {}
        self.processes = {}
        self.inventory = {}
        self.budget.event("start")

    @property
    def background(self):
        return self.config["backgroundEnabled"]

    def _cipher(self):
        from cryptography.hazmat.primitives.ciphers.aead import AESGCM

        key = (
            self._key
            or (
                Path(os.environ["CREDENTIALS_DIRECTORY"]) / "monitor.key"
            ).read_bytes()
        )
        return AESGCM(key)

    @staticmethod
    def _binding(d, key):
        cfg = d["devices"][key]
        peer = {
            k: cfg.get(k)
            for k in ("platform", "host", "hostKey", "user", "tls")
        }
        if cfg["platform"] != "android":
            peer["port"] = cfg.get("port")
        return storage.encode({"id": key, "peer": peer})

    def secret(self, key):
        value = self.config["vault"].get(key)
        if not value:
            return {}
        raw = base64.b64decode(value)
        return json.loads(
            self._cipher().decrypt(
                raw[:12], raw[12:], self._binding(self.config, key)
            )
        )

    def _seal(self, d, key, private):
        if not private:
            d["vault"].pop(key, None)
            return
        iv = secrets.token_bytes(12)
        data = self._cipher().encrypt(
            iv, records.encode(private), self._binding(d, key)
        )
        d["vault"][key] = base64.b64encode(iv + data).decode()

    @staticmethod
    def identity():
        from cryptography.hazmat.primitives import serialization as fmt
        from cryptography.hazmat.primitives.asymmetric.ed25519 import (
            Ed25519PrivateKey,
        )

        key = Ed25519PrivateKey.generate()
        return {
            "private": key.private_bytes(
                fmt.Encoding.PEM, fmt.PrivateFormat.OpenSSH, fmt.NoEncryption()
            ).decode(),
            "public": key.public_key()
            .public_bytes(fmt.Encoding.OpenSSH, fmt.PublicFormat.OpenSSH)
            .decode(),
        }

    def update(self, cmd, paired=None):
        """Commits one revision, retaining secrets only for unchanged peers."""
        d = copy.deepcopy(self.config)
        if cmd.get("revision") != d["revision"]:
            raise Conflict("配置已更新，请刷新")
        op = cmd["op"]
        devices = d["devices"]
        key = cmd.get("id", "")
        if op == "settings":
            rules.require("bootRecord" not in cmd, "请刷新后分别选择运行设置")
            for field in ("autoStartEnabled", "backgroundEnabled", "physical"):
                if field in cmd:
                    d[field] = cmd[field]
        elif op == "storagePreference":
            d.update(
                storeDataEnabled=cmd["enabled"],
                storeUntilMs=cmd["until"],
                storageReview=False,
            )
        elif op == "removeDevice":
            rules.require(key != "local" and key in devices)
            devices.pop(key)
            d["vault"].pop(key, None)
            if d["physical"] == key:
                d["physical"] = ""
        elif op == "device":
            rules.require(not key or key in devices)
            key = key or secrets.token_hex(6)
            old = devices.get(key, {})
            cfg = rules.device(cmd["device"], key == "local")
            devices[key] = cfg
            same = all(
                cfg.get(k) == old.get(k)
                for k in ("platform", "host", "user", "hostKey", "tls")
            )
            if cfg["platform"] != "android" and old.get("port") != cfg.get(
                "port"
            ):
                same = False
            private = self.secret(key) if same else {}
            if "user" in cfg:
                if cmd.get("password"):
                    private = {"password": rules.label(cmd["password"], 1024)}
                elif cmd.get("generateKey") or not private:
                    private = self.identity()
            if cmd.get("bearer"):
                rules.require(cfg.get("tls"), "访问令牌需要 HTTPS")
                private = {"bearer": rules.label(cmd["bearer"], 2048)}
            self._seal(d, key, private)
        elif op in ("iosPair", "adbPair"):
            rules.require(key in devices and paired)
            self._seal(d, key, paired)
        else:
            raise rules.Invalid("未知操作")
        d["revision"] += 1
        raw = records.encode(d)
        rules.require(len(raw) <= 524288)
        rules.preferences(raw)
        with self.budget.write(len(raw)):
            storage.write(self.path, raw)
        self.config = d
        self.budget.event("settings")
        return {"id": key, "revision": d["revision"]}

    def forget(self, key):
        for group in (
            self.status,
            self.series,
            self.breaks,
            self.processes,
            self.inventory,
        ):
            group.pop(key, None)

    def accept(self, item):
        key = item["device"]
        kind = item["kind"]
        if kind == "inventory":
            self.inventory[key] = item
        if kind == "process":
            self.processes[key] = item
        if kind == "sample":
            self.status[key] = item
            points = self.series.setdefault(key, deque(maxlen=600))
            points.append(point(item))
            if item.get("gapBefore"):
                self.breaks.setdefault(key, deque(maxlen=600)).append(
                    item["timeMs"]
                )

    def state(self, compact=False):
        cfg = self.config
        devices = []
        for key, c in cfg["devices"].items():
            last = self.status.get(key, {})
            row = {
                **c,
                "id": key,
                "source": last.get("source", ""),
                "timeMs": last.get("timeMs"),
                "quality": last.get("quality", "waiting"),
                "primaryError": last.get("primaryError"),
                "lastSuccessMs": last.get("lastSuccessMs"),
                "recoveredAtMs": last.get("recoveredAtMs"),
                "missedSamples": last.get("missedSamples", 0),
                "failedSamples": last.get("failedSamples", 0),
                "durationMs": last.get("durationMs"),
                "metrics": {
                    k: last.get("metrics", {}).get(k) for k in rules.TOP
                },
                "paired": key in cfg["vault"],
            }
            if row["timeMs"] and records.now() - row["timeMs"] > max(
                12000, 3 * c["intervalMs"]
            ):
                row["quality"] = "stale"
                row["metrics"] = dict.fromkeys(rules.TOP)
            devices.append(row)
        return {
            k: cfg[k]
            for k in (
                "revision",
                "physical",
                "backgroundEnabled",
                "autoStartEnabled",
                "storeDataEnabled",
                "storageReview",
            )
        } | {
            "devices": devices,
            "recording": self.archive.session,
            "recordError": self.archive.error,
            "storage": self.budget.snapshot(),
            "columns": list(rules.TOP),
        }

    def detail(self, key, points=600, view=None):
        rules.require(key in self.config["devices"])
        cfg = self.config["devices"][key]
        result = {}
        if view in (None, "series", "overview", "panel"):
            from itertools import islice

            values = self.series.get(key, ())
            if points >= len(values):
                result["series"] = list(values)
            else:
                # The panel wants only the tail of a bounded deque.
                tail = list(islice(reversed(values), points))
                tail.reverse()
                result["series"] = tail
            result["breaks"] = list(self.breaks.get(key, ()))
        if view != "series":
            result["latest"] = self.status.get(key, {})
        if view in (None, "hardware", "panel"):
            result["inventory"] = self.inventory.get(key, {})
        if view in (None, "process"):
            process = self.processes.get(key, {})
            if process and records.now() - process["timeMs"] > max(
                12000, cfg["processSeconds"] * 3000
            ):
                process = process | {"quality": "stale", "rows": []}
            result["process"] = process
        return result
