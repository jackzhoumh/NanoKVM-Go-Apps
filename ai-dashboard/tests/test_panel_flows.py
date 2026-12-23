"""SDK panel flows using synthetic state and no device or network calls."""

from __future__ import annotations

import asyncio
import copy
import json
import secrets
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import appbase
from dashboard import info, monitoring, screen, server, store


class PanelFlowTest(unittest.TestCase):
    """Drive the painted hit areas of a file-backed display."""

    def setUp(self):
        temp = self.enterContext(tempfile.TemporaryDirectory())
        root = Path(temp)
        for name in ("data", "history"):
            (root / name).mkdir(mode=0o700)
        self.board = store.Board(
            root / "data", root / "history", secrets.token_bytes(32)
        )
        self.names = ["项目" + "甲" * 37 + end for end in ("甲", "乙")]
        self.group = "r" * 128
        for name in self.names:
            self.change(
                "account",
                name=name,
                scope="测试项目",
                target="responses",
                model="example",
                call=secrets.token_hex(16),
            )
        self.change("group", name=self.group, members=self.names)
        self.path = root / "screen"
        self.path.write_bytes(bytes(284 * 240 * 2))
        self.enterContext(
            mock.patch.object(
                appbase, "_probe_screeninfo", return_value=(284, 240, 16, 568)
            )
        )
        self.enterContext(mock.patch.object(screen.Panel, "_poll"))
        self.panel(0)

    def change(self, op, **fields):
        return self.board.command(
            {
                "op": op,
                "revision": self.board.config["revision"],
                "confirmed": True,
                **fields,
            }
        )

    def panel(self, rotation):
        fb = self.enterContext(appbase.FrameBuffer(str(self.path), rotation))
        self.ui = screen.Panel(appbase.AppContext(fb, None, {}))
        self.addCleanup(self.ui.close)
        self.ui.status = self.board.snapshot() | {
            "serviceInstance": secrets.token_hex(8),
            "identities": {},
        }
        return self.ui

    def paint(self):
        ui = self.ui
        ui.dirty = True
        ui.draw(0)
        self.assertEqual(ui.hitmap.audit(ui.vp), [])
        return {op: rect for rect, op in ui.buttons}

    def tap(self, op):
        hits = self.paint()
        self.assertIn(op, hits, (op, self.ui.view, self.ui.page))
        self.assertFalse(self.ui.busy)
        rect = hits[op]
        self.ui.tap(rect.cx, rect.cy)

    def reply(self, op, response):
        cmd, self.ui.queued = self.ui.queued, None
        self.assertEqual(cmd["op"], op)
        self.ui._result(cmd, response)
        return cmd

    def review(self):
        ui = self.ui
        self.assertNotIn("confirm", self.paint())
        self.reply(
            "preview",
            {
                "revision": ui.status["revision"],
                "impact": self.board.preview(ui.confirm),
            },
        )
        self.paint()
        for _ in range(ui.pages - 1):
            self.assertNotIn("confirm", self.paint())
            self.tap("nav:next")
        self.tap("confirm")

    def test_batch_uses_reviewed_refs_at_every_rotation(self):
        for angle in (0, 90, 180, 270):
            ui = self.panel(angle)
            self.tap("switchStart")
            self.tap("switchTo:" + self.names[1])
            self.tap("switchPeer:" + self.names[0])
            self.tap("mode:prefer")
            self.assertEqual(ui.queued["mode"], "prefer")
            self.reply(
                "switchPreview",
                dict(
                    revision=ui.status["revision"],
                    source=self.names[0],
                    target=self.names[1],
                    scope="甲",
                    items=[
                        dict(
                            name=self.group,
                            groupRef="sample",
                            model="example",
                            target="responses",
                            eligible=True,
                            reason="",
                            needsApproval=True,
                        )
                    ],
                ),
            )
            self.tap("rowReview")
            self.assertIsNone(ui.queued)
            self.tap("rowToggle")
            self.tap("rowReview")
            self.assertEqual(ui.confirm["groupRefs"], ["sample"])
            self.assertEqual(ui.confirm["addRefs"], ["sample"])
            self.assertEqual(ui.queued["op"], "preview")

    def test_panel_lost_response_looks_up_original_id(self):
        self.tap("settings")
        self.tap("set:runtime")
        self.tap("ask:backgroundEnabled")
        ui = self.ui
        cmd = ui.confirm
        ref = self.board.reserve_panel(cmd)
        self.reply(
            "preview",
            dict(
                impact=self.board.preview(cmd),
                revision=ui.status["revision"],
                operationId=ref,
            ),
        )
        self.paint()
        for _ in range(ui.pages - 1):
            self.tap("nav:next")
        self.tap("confirm")
        self.assertEqual(ui.queued["operationId"], ref)
        self.board.command(ui.queued)
        with mock.patch.object(
            screen.info, "dispatch", side_effect=TimeoutError
        ):
            self.reply("runtime", screen.request(ui.queued))
        self.assertEqual(ui.operation["operationId"], ref)
        self.assertFalse(self.board.background)
        current = self.board.snapshot()
        current["_operation"] = self.board.unread()[0]
        ui._result(dict(op="state", _operation=ref), current)
        self.assertEqual(ui.operation["result"], "ok")
        self.assertIsNone(ui.queued)

    def test_model_binding_editor_and_summary(self):
        ui = self.ui
        self.tap("accounts")
        self.tap("providers")
        self.tap("supplier:OpenAI")
        self.tap("supplierTotals")
        self.assertIn("OpenAI", ui.details)
        self.tap("nav:back")
        self.tap("account:" + self.names[0])
        self.tap("modelList")
        a = self.board.config["accounts"][self.names[0]]
        self.reply(
            "accountModels",
            dict(
                models=a["models"],
                defaultModelRef=a["defaultModelRef"],
                revision=ui.status["revision"],
            ),
        )
        self.tap("model:" + a["defaultModelRef"])
        self.tap("toggleModel")
        self.assertEqual(ui.confirm["enabled"], False)
        self.assertEqual(ui.confirm["modelRef"], a["defaultModelRef"])
        self.review()

    def test_multi_select_reorder_lock_and_long_route(self):
        for angle in (0, 90, 180, 270):
            with self.subTest(angle=angle):
                ui = self.panel(angle)
                self.tap("groups")
                self.tap("group:" + self.group)
                self.tap("editGroup")
                self.tap("field:1")
                self.tap("nav:prev")
                self.assertEqual(ui.page, 1)
                self.tap("pick:up")
                self.assertEqual(ui.draft["members"], self.names[::-1])
                self.assertEqual(
                    ui.status["groups"][self.group]["members"], self.names
                )
                self.tap("pick:remove")
                self.tap("pick:add")
                self.tap("nav:back")
                self.tap("field:2")
                self.tap("nav:next")
                self.tap("pick:use")
                self.assertEqual(ui.draft["selected"], self.names[1])
                self.tap("nav:back")
                self.tap("nav:back")
                self.tap("nav:back")
                self.tap("grants")
                self.tap("grant")
                self.tap("field:2")
                with mock.patch.object(ui, "_text") as text:
                    self.paint()
                    visible = "".join(
                        c.args[1]
                        for c in text.call_args_list
                        if 20 < c.args[0] < 152
                    )
                    self.assertEqual(visible, self.group)
                self.tap("pick:add")
                self.tap("nav:back")
                self.assertEqual(ui.draft["groups"], [self.group])

    def test_bound_quit_masked_instance_and_rejection(self):
        ui = self.ui
        ui.status["otpBound"] = True
        self.tap("settings")
        self.tap("set:quit")
        self.review()
        self.assertTrue(ui.kb.masked)
        self.tap("key:1")
        self.tap("kb:cancel")
        self.assertIsNone(ui.queued)
        self.assertEqual(ui.view, "confirm")
        for _ in range(ui.pages - 1):
            self.tap("nav:next")
        self.tap("confirm")
        code = str(secrets.randbelow(10**6)).zfill(6)
        for digit in code:
            self.tap("key:" + digit)
        with mock.patch.object(ui, "_text") as labels:
            self.paint()
            self.assertIn("******", [c.args[1] for c in labels.call_args_list])
        self.tap("kb:done")
        self.assertIsNone(ui.kb)
        self.assertEqual(ui.queued["otp"], code)
        self.assertEqual(
            ui.queued["serviceInstance"], ui.status["serviceInstance"]
        )
        self.reply("stop", {"error": "动态码无效"})
        self.assertFalse(ui.quitted)
        self.assertIsNone(ui.confirm)
        self.assertFalse(ui.draft)
        self.assertEqual(ui.view, "settings")

    def test_local_authenticator_and_history_pagination(self):
        for angle in (0, 90, 180, 270):
            ui = self.panel(angle)
            ui.status["otpBound"] = True
            self.tap("settings")
            self.tap("set:features")
            self.tap("authenticator")
            for op in ("unbind", "enroll"):
                self.tap(op)
                self.review()
                self.assertTrue(ui.kb.masked)
                self.tap("kb:cancel")
                self.tap("nav:back")
            ui.goto("usage")
            filters = {"pageSize": 12}
            ui._result(
                {"op": "history", "filters": filters},
                {"summary": {}, "nextCursor": "page"},
            )
            self.tap("historyMore")
            self.assertEqual(ui.queued["filters"]["cursor"], "page")
            self.reply("history", {"summary": {}})
            self.tap("historyPrevious")
            self.assertEqual(ui.queued["filters"], filters)
            self.reply("history", {"summary": {}})
            self.tap("nav:back")
            self.assertEqual(ui.view, "usage")

    def test_local_quit_when_unbound(self):
        self.tap("settings")
        self.tap("set:quit")
        self.review()
        self.assertNotIn("otp", self.ui.queued)
        self.reply("stop", {"accepted": True})
        self.assertTrue(self.ui.quitted)

    def test_alias_conflict_requires_review_and_forgets_secret(self):
        ui = self.ui
        self.tap("accounts")
        self.tap("account:" + self.names[0])
        self.tap("edit")
        ui.draft.update(newName="新别名", call=secrets.token_hex(16))
        self.change("runtime", historyEnabled=True)
        ui._result({"op": "state"}, self.board.snapshot())
        self.assertEqual(ui.view, "conflict")
        self.assertNotIn("call", ui.draft)
        self.assertIn("新别名", " ".join(ui._comparison()[0]))
        self.paint()
        for _ in range(ui.pages - 1):
            self.tap("nav:next")
        self.tap("rebase")
        self.assertEqual(ui.draft["revision"], self.board.config["revision"])
        self.assertIsNone(ui.queued)
        self.tap("nav:prev")
        self.tap("save")
        self.review()
        self.assertNotIn("call", ui.queued)
        self.board.command(ui.queued)
        self.assertIn(
            "新别名", self.board.config["groups"][self.group]["members"]
        )

    def test_compact_state_detail_uses_current_revision(self):
        ui = self.ui
        index = copy.deepcopy(ui.status)
        name = self.names[0]
        old = index["accounts"][name].copy()
        for field in ("reading", "windows", "usage", "health"):
            del index["accounts"][name][field]
        ui.status = index
        self.tap("usage")
        self.tap("usage:" + name)
        self.assertEqual(ui.queued["kind"], "account")
        self.reply("detail", {"item": old, "revision": index["revision"] + 1})
        self.assertNotIn("usage", index["accounts"][name])
        with mock.patch.object(
            screen.info,
            "dispatch",
            side_effect=[index, {"item": old, "revision": index["revision"]}],
        ) as send:
            ui.status = screen.request(
                {"op": "state", "_detail": ("account", name)}
            )
            self.assertEqual(send.call_args_list[0].args[1], {"op": "state"})
            self.assertEqual(send.call_args_list[1].args[1]["name"], name)
        self.tap("usage:" + name)
        self.paint()
        self.assertIn(name, ui.details)

    def test_paged_audit_cycles_across_server_pages(self):
        ui = self.ui
        self.tap("settings")
        self.tap("set:maintenance")
        self.tap("audit")
        row = self.board.audit[0]
        self.reply("audit", {"items": [row] * 30, "total": 200})
        self.tap("nav:prev")
        self.assertEqual(ui.queued["offset"], 180)
        self.reply("audit", {"items": [row] * 20, "total": 200})
        self.assertEqual(ui.page, 66)
        self.tap("record:19")
        self.assertIn(row["operationId"], " ".join(ui.details))
        self.tap("nav:back")
        self.tap("nav:next")
        self.assertEqual(ui.queued["offset"], 0)

    def test_reconcile_retired_group_uses_explicit_month_and_ref(self):
        ui = self.ui
        ref = self.board.config["groups"][self.group]["id"]
        self.change("deleteGroup", name=self.group)
        self.change("group", name=self.group, members=self.names)
        ui.status = self.board.snapshot()
        period = "2000-12"
        self.board.state["charges"] = {
            ref + "/" + period: {"unknown": 100, "used": 54}
        }
        rows = self.board.snapshot()["unsettled"]
        self.tap("groups")
        self.tap("unsettled")
        self.reply("unsettled", {"items": rows, "total": 1})
        self.tap("record:0")
        self.tap("field:0")
        self.tap("key:8")
        self.tap("kb:done")
        self.tap("field:1")
        self.tap("save")
        self.assertIn("路由组已删除", ui.labels)
        self.review()
        self.assertEqual(ui.queued["groupRef"], ref)
        self.assertNotIn("name", ui.queued)
        self.board.command(ui.queued)
        self.assertEqual(
            self.board.state["charges"][ref + "/" + period],
            {"used": 62, "unknown": 0},
        )

    def test_export_requires_separate_auth_and_bounded_confirmation(self):
        ui = self.ui
        self.tap("accounts")
        self.tap("new")
        self.tap("field:1")
        self.tap("field:1")
        self.assertEqual(ui.draft["target"], "gemini")
        self.tap("nav:next")
        self.tap("field:15")
        key = secrets.token_hex(16)
        ui.draft.update(
            name="导出测试",
            model="example",
            scope="合成",
            billing=key,
            exportProject="demo-project",
            queryProject="demo-query",
            table="demo-table.sample.gcp_billing_export_v1_"
            + "_".join(["A" * 6] * 3),
            serviceId="-".join(["A" * 4] * 3),
            location="US",
            maxBytes=2**40 + 1,
        )
        self.tap("nav:next")
        self.tap("save")
        self.assertIsNone(ui.queued)
        ui.draft["maxBytes"] = 2**40
        self.tap("save")
        self.assertNotIn(key, " ".join(ui.labels))
        self.assertNotIn(ui.draft["table"], " ".join(ui.labels))
        self.review()
        spec = ui.queued["exportBilling"]
        self.assertTrue(monitoring.export_spec(spec))
        self.assertNotIn("project", ui.queued)
        self.assertEqual(spec["project"], ui.draft["exportProject"])
        self.board.command(ui.queued)
        item = self.board.snapshot()["accounts"]["导出测试"]
        self.assertEqual(
            item["exportBilling"], {"enabled": True, "maxBytes": 2**40}
        )
        self.assertFalse(item["callable"])

    def test_restricted_and_pending_subscription_actions(self):
        ui = self.ui
        self.tap("accounts")
        self.tap("subscriptions")
        self.tap("provider:OpenAI")
        self.assertNotIn("linkStart", self.paint())
        self.tap("capabilities")
        self.assertIn("统一调用 未获准", ui.details)
        self.tap("nav:back")
        self.tap("nav:back")
        ui.status["identities"] = {"示例": {"pending": True}}
        self.tap("identity:示例")
        self.tap("linkCancel")
        self.review()
        self.assertEqual(ui.queued["name"], "示例")

    def test_system_probe_and_case_sensitive_project_filters(self):
        ui = self.ui
        ui.status["setup"] = {
            "system": {
                "ip": "missing",
                "ca": "broken",
                "sqlite": "verified",
            }
        }
        self.tap("settings")
        self.tap("set:startup")
        self.tap("startupDetail")
        self.assertIn("iproute2 缺失", ui.details)
        self.assertIn("系统信任根 异常", ui.details)
        self.assertIn("SQLite 文件事务 已检", ui.details)
        self.tap("nav:back")
        self.tap("nav:back")
        self.tap("nav:back")
        for name, vendor in zip(
            self.names, ["TestCase", "testcase"], strict=True
        ):
            ui.status["accounts"][name].update(scope=vendor, model=vendor)
        self.tap("usage")
        self.tap("history")
        self.tap("field:2")
        self.tap("nav:next")
        self.tap("pick:use")
        self.tap("field:4")
        self.tap("nav:prev")
        self.tap("pick:use")
        self.tap("nav:next")
        self.tap("save")
        self.assertEqual(ui.queued["filters"]["model"], "TestCase")
        self.assertEqual(ui.queued["filters"]["project"], "testcase")

    def test_nonadditive_windows_and_history_gaps(self):
        rows = screen._window_lines(
            [
                {
                    "unit": "tokens",
                    "remaining": 0,
                    "usedPercent": 100,
                    "stale": True,
                    "waiting": True,
                    "exhausted": True,
                },
                {
                    "unit": "requests",
                    "remaining": 3,
                    "usedPercent": 85,
                    "warning": True,
                },
            ]
        )
        self.assertIn("额度临界", rows)
        self.assertIn("等待刷新", rows)
        self.assertNotIn("额度耗尽", rows)
        rows = screen._history_lines(
            {
                "summary": {
                    "requests": 1,
                    "successes": 0,
                    "estimatedUsd": None,
                },
                "gaps": [{"start": 1, "end": 3, "count": 2}],
            }
        )
        self.assertIn("估价 USD 未知", rows)
        self.assertIn("缺口 2 条", rows)

    def test_batch_is_bound_to_original_request(self):
        ui = self.ui
        batch = {
            "batchId": "example",
            "total": 1,
            "ok": 0,
            "waiting": 0,
            "running": 1,
            "failed": 0,
            "skipped": 0,
            "changed": 0,
            "interrupted": 0,
            "items": {"示例": "running"},
        }
        ui._result({"op": "refresh"}, batch)
        update = batch | {
            "items": {"示例": "skipped"},
            "running": 0,
            "skipped": 1,
            "details": {"示例": {"reason": "limited", "next": 1}},
        }
        ui._result(
            {"op": "state", "_batch": "example"},
            ui.status | {"refreshBatch": {}, "_batch": update},
        )
        with mock.patch.object(ui, "_lines_screen") as draw:
            self.paint()
            lines = draw.call_args.args[1]
        self.assertIn("示例 已跳过", lines)
        self.assertIn("原因 limited", lines)


class PanelSocketTest(unittest.IsolatedAsyncioTestCase):
    """Use a private temporary Unix socket with the production panel handler."""

    async def asyncSetUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        for name in ("data", "history"):
            (root / name).mkdir(mode=0o700)
        self.board = store.Board(
            root / "data", root / "history", secrets.token_bytes(32)
        )
        self.control = server.Control(self.board)
        self.addCleanup(self.control.worker.shutdown)
        sock = str(root / "panel.sock")
        self.enterContext(mock.patch.object(info, "PANEL", sock))
        listener = await asyncio.start_unix_server(
            lambda r, w: server.panel(self.control, r, w), sock, limit=32768
        )
        await self.enterAsyncContext(listener)

    async def ask(self, op, **fields):
        result = await asyncio.to_thread(screen.request, {"op": op, **fields})
        self.assertNotIn("error", result)
        return result

    def populate(self):
        """Create one complete valid configuration near panel size limits."""
        board = self.board
        cfg = copy.deepcopy(board.config)
        accounts = ["项目" * 19 + f"{i:02}" for i in range(64)]
        groups = ["G" + "r" * 125 + f"{i:02}" for i in range(64)]
        for i, name in enumerate(accounts):
            board._account(
                cfg,
                {
                    "name": name,
                    "scope": "大小写" + str(i),
                    "model": "Model" + str(i),
                    "target": "responses",
                    "call": secrets.token_hex(16),
                },
            )
        for i, group in enumerate(groups):
            start = i % 2 * 32
            board._group(
                cfg,
                {
                    "name": group,
                    "members": accounts[start : start + 32],
                    "mappingApproved": True,
                },
            )
        for name in accounts:
            cfg["grants"][secrets.token_hex(8)] = {
                "role": "stats",
                "name": name,
                "groups": groups,
                "digest": secrets.token_hex(32),
                "accountRefs": [a["id"] for a in cfg["accounts"].values()],
                "accountTotals": False,
                "officialReadings": False,
                "expires": int(board.clock()) + 60,
            }
        board._commit(cfg)
        for account in cfg["accounts"].values():
            board.state.setdefault("windows", {})[account["id"]] = [
                {
                    "model": account["model"],
                    "unit": "tokens",
                    "source": "responseHeader",
                    "observed": int(board.clock()),
                    "bucket": str(j),
                    "remaining": j,
                    "limit": 40,
                }
                for j in range(32)
            ]
        return accounts, groups

    async def test_large_state_details_preview_write_and_readback(self):
        accounts, groups = await asyncio.to_thread(self.populate)
        full = await self.control.call({"op": "state"})
        size = len(
            json.dumps(full, ensure_ascii=False, separators=(",", ":")).encode()
        )
        self.assertGreater(size, info.MAX)
        index = await self.ask("state")
        self.assertTrue(index["compact"])
        for key in ("accounts", "groups", "grants"):
            self.assertEqual(len(index[key]), 64)
        self.assertNotIn("usage", index["accounts"][accounts[-1]])
        self.assertNotIn("members", index["groups"][groups[-1]])
        card = await self.ask("state", _detail=("account", accounts[-1]))
        self.assertEqual(len(card["accounts"][accounts[-1]]["windows"]), 32)
        route = await self.ask(
            "detail", kind="group", name=groups[-1], revision=index["revision"]
        )
        self.assertEqual(route["item"]["members"], accounts[32:])
        command = {
            "name": groups[-1],
            "members": accounts[32:][::-1],
            "selected": accounts[-1],
            "mappingApproved": True,
            "revision": index["revision"],
        }
        preview = await self.ask("preview", command=command | {"op": "group"})
        self.assertTrue(preview["impact"])
        self.assertEqual(preview["revision"], index["revision"])
        changed = await self.ask("group", confirmed=True, **command)
        status = await self.ask(
            "operationStatus", operationId=changed["operationId"]
        )
        self.assertEqual(status["result"], "ok")
        current = await self.ask("state", _detail=("group", groups[-1]))
        self.assertEqual(
            current["groups"][groups[-1]]["members"], accounts[32:][::-1]
        )
        stale = await asyncio.to_thread(
            screen.request,
            {
                "op": "detail",
                "kind": "group",
                "name": groups[-1],
                "revision": index["revision"],
            },
        )
        self.assertIn("error", stale)
        self.assertNotIn("item", stale)
