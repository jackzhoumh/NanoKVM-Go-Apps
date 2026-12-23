"""Controlled 1.0.0 scenarios. No customer configuration or public probes."""

import gzip
import hashlib
import io
import ipaddress
import json
import os
import secrets
import struct
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from cryptography.exceptions import InvalidTag

from modules import (
    codec,
    core,
    dashboard,
    engine,
    geodata,
    media,
    metrics,
    network,
    policy,
    release,
    store,
    system,
    transfer,
)
from test_policy import source


def _asset(tag):
    elf = bytearray(256)
    elf[:6] = bytes.fromhex("7f454c460101")
    struct.pack_into("<H", elf, 18, 40)
    elf[64:96] = secrets.token_bytes(32)
    raw = gzip.compress(bytes(elf))
    return {
        "version": tag,
        "arch": "armhf",
        "bytes": len(raw),
        "sha256": hashlib.sha256(raw).hexdigest(),
    }, raw


class RotationTest(unittest.TestCase):
    """Exercises the real journal using non-executable synthetic ELF objects."""

    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        path = Path(d.name)
        self.rot = release.Rotation(path, path, "armhf", system._write)
        self.first = _asset("v1.19.36")
        self.second = _asset("v1.19.37")
        self.vault = store.Store(path, secrets.token_bytes(32))

    def prepare(self, pair):
        doc, raw = pair
        self.rot.remember(doc)
        return self.rot.prepare(doc["version"], raw)

    def install(self, pair):
        self.prepare(pair)
        self.rot.switch()
        self.rot.finish(True)

    def test_previous_baseline_is_slot_evidence_only(self):
        # Previous releases omitted their built-in reference from the cache.
        doc, raw = _asset("v1.19.35")
        elf = gzip.decompress(raw)
        slot = self.rot.root / "active"
        slot.mkdir(mode=0o755)
        system._write(slot / "mihomo", elf, 0o755)
        asset = (
            "armv7",
            len(raw),
            len(elf),
            doc["sha256"],
            hashlib.sha256(elf).hexdigest(),
            1,
            40,
        )
        with mock.patch.dict(release._PREVIOUS, armhf=asset):
            self.assertEqual(self.rot.status()["active"], doc["version"])
            with self.assertRaises(ValueError):
                self.rot.prepare(doc["version"], raw)
            self.install(self.first)
            self.assertEqual(self.rot.status()["previous"], doc["version"])
            self.rot.prepare(None)
            self.rot.switch()
            self.rot.finish(True)
            self.assertEqual(self.rot.status()["active"], doc["version"])
            with (slot / "mihomo").open("ab") as stream:
                stream.write(b"x")
            self.assertEqual(self.rot.status()["unverified"], ["active"])

    def test_unknown_and_wrong_abi(self):
        doc, raw = self.first
        with self.assertRaises(ValueError):
            self.rot.prepare(doc["version"], raw)
        with self.assertRaises(ValueError):
            self.rot.remember(dict(doc, arch="arm64"))
        with self.assertRaises(ValueError):
            self.rot.remember(
                dict(doc, expandedBytes=256, expandedSha256="a" * 64)
            )
        self.assertFalse(self.rot.cache.exists())

    def test_unknown_legacy_slot_needs_matching_reimport(self):
        folder = self.rot.root / "active"
        folder.mkdir(mode=0o755)
        system._write(folder / "mihomo", gzip.decompress(self.first[1]), 0o755)
        system._write(folder / "release.json", {}, 0o644)
        self.assertEqual(self.rot.status()["unverified"], ["active"])
        with self.assertRaises(ValueError):
            self.prepare(self.second)
        self.assertTrue(self.prepare(self.first)["recovered"])
        self.assertFalse(self.rot.pending.exists())
        self.assertEqual(self.rot.status()["active"], "v1.19.36")
        with (folder / "mihomo").open("ab") as f:
            f.write(b"x")
        with self.assertRaises(release.UnknownCore):
            self.rot.info("active")

    def test_tampered_payload(self):
        doc, raw = self.first
        with self.assertRaises(ValueError):
            self.prepare((doc, raw[:-1] + bytes([raw[-1] ^ 1])))
        self.assertFalse(self.rot.pending.exists())
        self.assertEqual(self.rot.info("active"), {})

    def test_wrong_elf_extra_member_and_space(self):
        elf = gzip.decompress(self.first[1])
        for raw in (
            gzip.compress(bytes(256)),
            self.first[1] + gzip.compress(elf),
            self.first[1][:-4] + (release.MAX_ELF + 1).to_bytes(4, "little"),
        ):
            doc = dict(
                self.first[0],
                bytes=len(raw),
                sha256=hashlib.sha256(raw).hexdigest(),
            )
            with self.assertRaises(ValueError):
                self.prepare((doc, raw))
            self.assertFalse(self.rot.pending.exists())
        with (
            mock.patch.object(
                release.shutil, "disk_usage", return_value=mock.Mock(free=0)
            ),
            self.assertRaises(OSError),
        ):
            self.prepare(self.first)

    def test_cache_quota_does_not_consume_recovery_reserve(self):
        base = self.rot.root / "clash-go"
        admin = base / "admin"
        admin.mkdir(mode=0o700, parents=True)
        (base / "data").mkdir(mode=0o700)
        self.rot = release.Rotation(
            self.rot.root, admin, "armhf", system._write
        )
        self.install(self.first)
        self.rot.remember(self.second[0])
        before = self.rot.cache.read_bytes()
        with (
            mock.patch.object(
                system.quota,
                "overhead",
                return_value=system.quota.PROGRAM - system.quota.RECOVERY,
            ),
            self.assertRaises(OSError),
        ):
            self.prepare(self.second)
        self.assertEqual(before, self.rot.cache.read_bytes())
        self.assertEqual(self.rot.status()["active"], "v1.19.36")
        self.assertFalse(self.rot.pending.exists())
        self.assertFalse((self.rot.root / "staged").exists())

    def test_isolated_check_failure_and_unknown_payload_keep_original(self):
        self.install(self.first)
        doc, raw = self.second
        msg = {"action": "upgrade", "version": doc["version"], "size": len(raw)}
        with (
            mock.patch.object(system, "_rotation", return_value=self.rot),
            mock.patch.object(system, "_journal", return_value=None),
            mock.patch.object(system, "CONFIG", self.rot.root / "no-config"),
            mock.patch.object(
                system, "_check_core", side_effect=ValueError
            ) as check,
        ):
            for args in (msg, dict(msg, sha256=doc["sha256"])):
                with self.assertRaises(ValueError):
                    system._upgrade(args, io.BytesIO(raw))
            check.assert_not_called()
            self.rot.remember(doc)
            with self.assertRaises(ValueError):
                system._upgrade(msg, io.BytesIO(raw))
            check.assert_called_once()
        self.assertFalse(self.rot.pending.exists())
        self.assertEqual(self.rot.status()["active"], "v1.19.36")

    def test_restore_newer_after_rollback(self):
        self.install(self.first)
        self.install(self.second)
        with self.assertRaises(ValueError):
            self.prepare(self.first)
        self.rot.prepare(None)
        self.rot.switch()
        self.rot.finish(True)
        self.assertEqual(self.rot.status()["active"], "v1.19.36")
        self.install(self.second)
        self.assertEqual(self.rot.status()["active"], "v1.19.37")

    def test_crash_each_rename(self):
        self.install(self.first)
        self.install(self.second)
        for stop in (0, 1, 2, 3):
            third = _asset("v1.19.38")
            self.prepare(third)
            ledger = json.loads(self.rot.pending.read_bytes())
            steps = [
                ("previous", "retired", "previous"),
                ("active", "previous", "old"),
                ("staged", "active", "new"),
            ]
            for src, dst, k in steps[:stop]:
                self.rot._move(src, dst, ledger[k])
            self.rot.finish(False)
            self.assertEqual(self.rot.status()["active"], "v1.19.37")
            self.assertEqual(self.rot.status()["previous"], "v1.19.36")

    def ops(self, action, **kw):
        if action == "upgrade-status":
            return self.rot.status()
        if action == "upgrade-check":
            return self.rot.remember(self.second[0])
        if action == "upgrade-offline":
            return {"assets": self.rot.catalog()}
        if action == "upgrade":
            doc = self.rot.prepare(kw["version"], kw["binary"])
            self.rot.switch()
            return doc
        self.assertEqual(action, "upgrade-finish")
        self.rot.finish(kw["commit"])
        return {}

    def test_timer_pause_restart_and_manual_import(self):
        self.install(self.first)
        app = engine.Engine(self.vault, ops=self.ops)
        app.state["updates"] = {"reminderSeconds": 3600}
        app.next_reminder = 0
        with mock.patch.object(
            transfer, "request", return_value=(200, {}, self.second[1])
        ) as http:
            app.scheduled()
            http.assert_not_called()
            self.assertEqual(self.rot.status()["active"], "v1.19.36")
            self.assertEqual(app.status()["coreNotice"], "v1.19.37")
            self.assertIsNone(app.upgrade_offer)
            with self.assertRaises(ValueError):
                app.update("apply", {})
            result = app.update("check", {}, "screen")
            http.assert_not_called()
            app.update("apply", {"offer": result["offer"]}, "screen")
            self.assertIsNone(app.status()["coreNotice"])
        http.assert_called_once()
        self.assertEqual(self.rot.status()["active"], "v1.19.37")
        app.update("rollback", {}, "screen")
        with mock.patch.object(core, "CORE", self.rot.root / "active/mihomo"):
            app = engine.Engine(self.vault, ops=self.ops)
            self.assertFalse(app.status()["reminderInterval"])
            self.assertTrue(app.update_blocked)
            app.next_reminder = 0
            with mock.patch.object(transfer, "request") as fetch:
                app.scheduled()
                app.action(
                    "cores/stage",
                    {"baseRevision": 1, "binary": bytearray(self.second[1])},
                    "web",
                )
            fetch.assert_not_called()
            self.assertEqual(app.status()["coreVersion"], "v1.19.37")
            self.assertFalse(app.status()["reminderInterval"])

    def test_live_readback_failure_restores_running_version(self):
        self.install(self.first)
        app = engine.Engine(self.vault, ops=self.ops)
        app.engine_version = self.rot.status()["active"]
        app.live = {"group": {}}
        result = app.update("check", {}, "a")
        raw = bytearray(self.second[1])
        original = self.ops

        def operations(action, **kwargs):
            if action == "audit":
                return {}
            return original(action, **kwargs)

        app.ops = operations
        with (
            mock.patch.object(network, "interfaces", return_value=[]),
            mock.patch.object(
                app.ctrl, "verify", side_effect=[ValueError("group"), app.live]
            ) as verify,
            self.assertRaisesRegex(ValueError, "group"),
        ):
            app.update("file", {"offer": result["offer"], "binary": raw}, "a")
        self.assertEqual(verify.call_count, 2)
        self.assertIsNone(app.fault)
        self.assertEqual(self.rot.status()["active"], self.first[0]["version"])
        self.assertEqual(app.ctrl.expected_version, self.first[0]["version"])
        self.assertFalse(self.rot.pending.exists())

    def test_failed_update_does_not_rotate(self):
        self.install(self.first)
        app = engine.Engine(self.vault, ops=self.ops)
        result = app.update("check", {}, "a")
        with (
            mock.patch.object(
                transfer, "request", return_value=(200, {}, b"wrong")
            ),
            self.assertRaises(codec.Rejected),
        ):
            app.update("apply", {"offer": result["offer"]}, "a")
        self.assertEqual(self.rot.status()["active"], "v1.19.36")
        self.assertFalse(self.rot.pending.exists())

    def test_offer_cannot_be_replaced_or_reused(self):
        app = engine.Engine(self.vault, ops=self.ops)
        for field in ("manifest", "url", "sha256"):
            with self.assertRaises(ValueError):
                app.update("check", {field: "invalid"}, "a")
        result = app.update("check", {}, "a")
        args = {"offer": result["offer"], "binary": bytearray(self.second[1])}
        with self.assertRaises(ValueError):
            app.update("file", args, "b")
        app.update("file", args, "a")
        with self.assertRaises(ValueError):
            app.update("file", args, "a")

    def test_official_schedule_needs_explicit_approval(self):
        app = engine.Engine(self.vault, ops=self.ops)
        with mock.patch.object(network, "interfaces", return_value=[]):
            plan = app.preview(
                {"kind": "coreReminder", "baseRevision": 0, "interval": 7200}, "a"
            )
            self.assertEqual(plan["updateHost"], "api.github.com")
            self.assertFalse(self.vault.load()["updates"])
            app.apply(plan["planId"], {"baseRevision": 0}, "a")
        self.assertEqual(self.vault.load()["updates"], {"reminderSeconds": 7200})

    def test_migrate_schedule_to_metadata_only(self):
        state = store.empty()
        state.update(revision=1, updates={"interval": 3600})
        self.vault.save(state)
        app = engine.Engine(self.vault, ops=self.ops)
        self.assertEqual(app.status()["reminderInterval"], 3600)
        self.assertEqual(self.vault.load()["updates"], {"reminderSeconds": 3600})
        checked = app.update("check", {}, "screen")
        with mock.patch.object(transfer, "request") as fetch:
            for invalid in (None, "timer", "elsewhere"):
                with self.assertRaises(ValueError):
                    app.update("apply", {"offer": checked["offer"]}, invalid)
            app.upgrade_offer["expires"] = 0
            with self.assertRaises(ValueError):
                app.update("apply", {"offer": checked["offer"]}, "screen")
            fetch.assert_not_called()

    def test_legacy_schedule_does_not_authorize_new_channel(self):
        state = store.empty()
        state.update(
            revision=1,
            updates={"url": "https://feed.example/", "interval": 3600},
        )
        self.vault.save(state)
        app = engine.Engine(self.vault, ops=self.ops)
        self.assertEqual(app.state["updates"], {})
        with self.assertRaises(ValueError):
            app.preview(
                {
                    "kind": "coreReminder",
                    "baseRevision": 1,
                    "url": "https://feed.example/",
                    "interval": 3600,
                },
                "a",
            )


class DataTest(unittest.TestCase):
    """Tests encrypted resources, schema upgrades, metadata and protocol limits."""

    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.root = Path(d.name)
        self.vault = store.Store(self.root, secrets.token_bytes(32))

    def test_migrate_v1(self):
        state = {
            **store.empty(),
            "revision": 1,
            "schemaVersion": 1,
            "sources": [source()],
        }
        del state["geo"]
        self.vault.save(state)
        new = self.vault.load()
        self.assertEqual(new["schemaVersion"], 2)
        self.assertEqual(new["sources"], state["sources"])
        self.assertEqual(new["revision"], 2)
        self.assertTrue((self.vault.directory / "1.enc").exists())

    def test_migration_failure(self):
        state = {
            **store.empty(),
            "revision": 1,
            "schemaVersion": 1,
            "sources": [source()],
        }
        self.vault.save(state)
        with (
            mock.patch.object(core, "compile_state", side_effect=ValueError()),
            self.assertRaises(ValueError),
        ):
            self.vault.load()
        self.assertEqual(
            json.loads(self.vault.pointer.read_bytes()), {"current": 1}
        )

    def test_encrypted_blob_and_missing_class(self):
        state = store.empty()
        raw = b"\x0a\x04\x0a\x02ZZ"
        geodata.stage(state, {"format": "geosite", "binary": raw}, self.vault)
        ref = state["geo"]["GEOSITE"]
        self.assertEqual(geodata.content(self.vault, ref), raw)
        with self.assertRaises(codec.Rejected):
            geodata.bind({"rules": ["GEOSITE,missing,REJECT"]}, state["geo"])
        path = next((self.root / "objects").iterdir())
        wrong = path.read_bytes()
        self.assertNotIn(raw, wrong)
        path.write_bytes(wrong[:-1] + bytes([wrong[-1] ^ 1]))
        with self.assertRaises(InvalidTag):
            geodata.content(self.vault, ref)

    def test_reject_mrs_mismatch(self):
        state = store.empty()
        for fmt in ("mrs", "geosite", "geoip", "mmdb"):
            with self.assertRaises(ValueError):
                geodata.stage(
                    state,
                    {
                        "format": fmt,
                        "binary": b"bad",
                        "url": "https://lab.example/incorrect",
                    },
                    self.vault,
                )

    def test_dav(self):
        name = secrets.token_hex(16)
        href = "/remote/" + name + ".enc"
        body = (
            '<d:multistatus xmlns:d="DAV:"><d:response><d:href>'
            + href
            + "</d:href><d:propstat><d:prop><d:getcontentlength>128</d:getcontentlength>"
            "</d:prop><d:status>HTTP/1.1 200 OK</d:status></d:propstat>"
            "</d:response></d:multistatus>"
        )
        settings = {"collection": "https://lab.example/remote"}
        with mock.patch.object(
            transfer, "request", return_value=(207, {}, body.encode())
        ):
            self.assertEqual(
                transfer.dav_versions(settings)[0]["version"], name
            )
        for invalid in (
            body.replace(href, "https://x.example/" + name + ".enc"),
            "<!DOCTYPE xml>" + body,
            body.replace(href, "/remote/../other"),
        ):
            with (
                mock.patch.object(
                    transfer,
                    "request",
                    return_value=(207, {}, invalid.encode()),
                ),
                self.assertRaises(ValueError),
            ):
                transfer.dav_versions(settings)

    def test_alias_bounds(self):
        doc = codec.mapping("one: &x [a,b]\ntwo: *x")
        self.assertIsNot(doc["one"], doc["two"])
        for text in [
            "one: &x [*x]",
            "a: &x [a]\nb: [" + ",".join(["*x"] * 270) + "]",
        ]:
            with self.assertRaises(ValueError):
                codec.mapping(text)

    def test_dashboard_rejects_unknown(self):
        app = engine.Engine(self.vault)
        with self.assertRaises(ValueError):
            dashboard.read(app, "configs/file")
        self.assertFalse((core.ROOT / "assets/web/panel.json").exists())

    def test_readback_metrics(self):
        measured = metrics.memory(os.getpid())
        self.assertEqual(set(measured), {"memoryKiB"})
        self.assertGreater(measured["memoryKiB"], 0)
        stat = "test) " + "0 " * 19
        for after, expected in (("1", {"memoryKiB": 42}), ("2", {})):
            with mock.patch.object(
                Path,
                "read_text",
                side_effect=[
                    stat + "1",
                    PermissionError(),
                    "VmRSS: 42 kB",
                    stat + after,
                ],
            ):
                self.assertEqual(metrics.memory(10), expected)

    def test_export_limit_only_counts_regular_files(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            data = root / "test"
            (root / "link").symlink_to(data)
            with (
                mock.patch.object(core, "ROOT", root),
                data.open("wb") as stream,
            ):
                for size, risk in ((64 << 20, False), ((64 << 20) + 1, True)):
                    stream.truncate(size)
                    self.assertEqual(
                        core.export_usage(),
                        {"entries": 1, "bytes": size, "risk": risk},
                    )


class ServiceTest(unittest.TestCase):
    """Only deterministic lab fixtures. No public calls or real IP disclosures."""

    def test_catalog(self):
        self.assertEqual(len(media.TARGETS), 17)
        for service, (_, _, marker, field) in media.TARGETS.items():
            data = codec.encode(
                {"title": marker.split("|")[0], field.split("|")[0]: "ZZ"}
            )
            result = media.classify(service, 200, data, ["ZZ"])
            self.assertEqual(result["state"], "available", service)
            self.assertEqual(
                media.classify(service, 200, data, ["XY"])["state"], "outside"
            )
            for status, content in (
                (429, data),
                (302, data),
                (200, b"<html>"),
                (200, b"captcha" + data),
            ):
                self.assertEqual(
                    media.classify(service, status, content, [])["state"],
                    "unknown",
                )

    def test_no_candidate_leak_or_premature_switch(self):
        plan = {
            "group": "production",
            "members": ["one", "two"],
            "interval": 0,
            "services": ["youtube"],
            "regions": ["ZZ"],
            "budget": 2,
            "autoSelect": True,
        }
        app = mock.Mock()
        app.state = {"revision": 1, "media": plan}
        app.channel = {"group": media.SELECTOR}
        app.live = {"production": {"now": "one"}}
        app.fault = app.trial = app.plan = None
        current = {"production": "one"}
        app.ctrl.current.side_effect = current.get
        app.ctrl.select.side_effect = lambda k, v: current.update({k: v})
        monitor = media.Monitor()

        def response(*args, **kwargs):
            self.assertEqual(current["production"], "one")
            self.assertIs(kwargs["proxy"], app.channel)
            return (
                200,
                {},
                codec.encode(
                    {
                        "title": "YouTube",
                        "GL": "ZZ"
                        if current[media.SELECTOR] == "two"
                        else "XY",
                    }
                ),
            )

        with mock.patch.object(
            transfer, "request", side_effect=response
        ) as http:
            for i in range(2):
                self.assertEqual(monitor.start(app), 2)
                monitor.step(app)
                app.select.assert_not_called()
                monitor.step(app)
            self.assertEqual(http.call_count, 4)
            app.select.assert_called_once_with(
                "production",
                {"baseRevision": 1, "member": "two"},
                automatic=True,
            )
            monitor.start(app)
            app.state["revision"] += 1
            monitor.step(app)
            self.assertEqual(http.call_count, 4)

    def test_same_interface_guard(self):
        net = ipaddress.IPv4Network((0xC0000200, 24))
        host, gw, client = map(str, list(net.hosts())[:3])
        item = {
            "singleArm": True,
            "address": host,
            "network": str(net),
            "nextHop": gw,
            "gatewayAllow": [client],
            "device": "lab0",
            "uplink": "lab0",
        }
        route = {"gateway": gw, "dev": "lab0"}
        baseline = {"reverse": [0, 1], "redirects": [0, 0]}
        self.assertEqual(network.bypass(item, route, baseline)["gateway"], gw)
        for diff in ({"redirects": [1, 0]}, {"reverse": [0, 0]}):
            with self.assertRaises(ValueError):
                network.bypass(item, route, {**baseline, **diff})
        for addr in (host, gw):
            with self.assertRaises(ValueError):
                network.bypass(
                    {**item, "gatewayAllow": [addr]}, route, baseline
                )

    def test_scoped_udp_and_dns(self):
        link = {
            "device": "lab",
            "index": 2,
            "usb": False,
            "network": str(ipaddress.ip_network((0xC0000200, 24))),
            "address": str(ipaddress.ip_address(0xC0000201)),
        }
        item = {k: link[k] for k in ("address", "device", "index")}
        item.update(
            allow=[link["network"]],
            loginName=secrets.token_hex(4),
            passphrase=secrets.token_hex(12),
            dnsPort=1053,
            ports={"mixed": 7981},
            udp=True,
        )
        layout = network.build({"lan": item}, [link])
        before, after = network.operations(layout, "test")
        self.assertTrue(any("udp" in r for r in before))
        self.assertEqual(len([r for r in after if "REDIRECT" in r]), 2)

    def test_load_balance_has_no_implicit_probes(self):
        raw = {
            "proxies": [
                {
                    "name": n,
                    "type": "http",
                    "server": "node.example",
                    "port": 8000,
                }
                for n in ("a", "b")
            ],
            "proxy-groups": [
                {"name": "pool", "type": "load-balance", "proxies": ["a", "b"]}
            ],
            "rules": ["MATCH,pool"],
        }
        cfg = policy.compile_policy(
            {"sources": [source(text=json.dumps(raw))]}
        )["config"]
        actual = network.configure(
            cfg, network.build({}, []), "controller.sock"
        )
        self.assertNotIn("proxies", actual["proxy-groups"][0])
        pool = next(iter(actual["proxy-providers"].values()))
        self.assertFalse(pool["health-check"]["enable"])
