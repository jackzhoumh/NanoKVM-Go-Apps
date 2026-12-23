"""State, clock, credential and idempotency checks on synthetic data."""

import asyncio
import json
import secrets
import sqlite3
from copy import deepcopy
import tempfile
import unittest
from collections import deque
from pathlib import Path
from unittest import mock

from pet import companion, games, home, motion, rules, server, speech, store


def command(board, op, **args):
    state = board.family
    return {
        "op": op,
        "requestId": secrets.token_hex(16),
        "args": args,
        "petId": state["current"],
        "generation": state["generation"],
        "revision": state["revision"],
    }


class FamilyTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.data = Path(tmp.name) / "data"
        self.history = Path(tmp.name) / "history"
        self.data.mkdir(mode=0o700)
        self.history.mkdir(mode=0o700)
        self.now = 100
        self.key = secrets.token_bytes(32)
        self.board = self.open()
        self.board.presence(True, self.now)
        self.act("adopt", kind="fox")

    def open(self):
        return store.Board(
            self.data, self.history, clock=lambda: self.now, memory_key=self.key
        )

    def act(self, action, **args):
        return self.board.command(command(self.board, action, **args))

    def test_readers_share_only_one_tick_and_one_generation(self):
        board = self.open()
        with mock.patch.object(
            board, "_advance", wraps=board._advance
        ) as advance:
            board.state()
            board.state()
            self.assertEqual(advance.call_count, 1)
            self.now += 1
            board.state()
            self.assertEqual(advance.call_count, 2)
            board.command(command(board, "buy", item="meal"))
            before = advance.call_count
            self.assertEqual(
                board.state()["revision"], board.family["revision"]
            )
            self.assertEqual(advance.call_count, before + 1)

    def test_replay_after_restart(self):
        request = command(self.board, "buy", item="meal")
        result = self.board.command(request)
        board = self.open()
        self.assertEqual(board.command(request), result)
        self.assertEqual(board.family["coins"], 28)
        self.assertEqual(board.family["inventory"]["meal"], 9)
        with self.assertRaises(store.Conflict):
            board.command(request | {"args": {"item": "snack"}})
        with self.assertRaises(store.Conflict):
            board.command(request | {"requestId": secrets.token_hex(16)})

    def test_identity_and_overrides(self):
        fox = self.board.family["current"]
        stale = command(self.board, "look", color=3)
        self.act(
            "policy", group="manual", scope="home", field="feed", enabled=False
        )
        self.act(
            "policy", group="manual", scope="pet", field="feed", enabled=True
        )
        self.act("adopt", kind="dog")
        with self.assertRaises(store.Conflict):
            self.board.command(
                stale | {"revision": self.board.family["revision"]}
            )
        state = self.open().state()
        self.assertTrue(state["pets"][fox]["policy"]["manual"]["feed"])
        self.assertFalse(
            state["pets"][state["current"]]["policy"]["manual"]["feed"]
        )
        self.act("select", target=fox)
        self.act(
            "policy", group="manual", scope="pet", field="feed", enabled=None
        )
        self.assertFalse(
            self.board.state()["pets"][fox]["policy"]["manual"]["feed"]
        )

    def test_foreign_or_corrupt_data(self):
        self.board.file.write_bytes(b"not an archive")
        bad = self.open()
        self.assertTrue(bad.state()["dataError"])
        with self.assertRaises(rules.Invalid):
            bad.command(command(bad, "adopt", kind="cat"))
        self.assertEqual(bad.file.read_bytes(), b"not an archive")

    def test_missing_or_swapped_file(self):
        self.board.file.rename(self.data / "missing")
        with self.assertRaises(store.Conflict):
            self.act("buy", item="meal")
        self.assertFalse(self.board.file.exists())

    def test_quota_failure_has_no_side_effect(self):
        before = self.board.state()
        with (
            mock.patch.object(
                self.board.budget.outputs, "require", side_effect=OSError()
            ),
            self.assertRaises(OSError),
        ):
            self.act("buy", item="meal")
        self.assertEqual(before["inventory"], self.open().state()["inventory"])
        self.assertEqual(before["revision"], self.board.state()["revision"])

    def test_motion_catalog_covers_all_species(self):
        self.assertEqual(set(rules.SPECIES), set(motion.FRAMES))
        self.assertEqual(len(motion.POSES), 48)
        self.assertEqual(len({row[0] for row in motion.POSES}), 48)
        for kind in rules.SPECIES:
            frames = [motion.pose(kind, i) for i in range(48)]
            self.assertEqual(len({tuple(row[1:]) for row in frames}), 48)
            for row in frames:
                self.assertGreater(row[1], 300)
        self.act("play")
        current = self.board.family["current"]
        self.assertEqual(self.board.state()["pets"][current]["pose"], 24)

    def test_native_care_replay_and_rejections(self):
        self.assertEqual(self.board.provider.name, "epet_core")
        uid = self.board.family["current"]
        before = self.board.state()
        self.assertEqual(before["pets"][uid]["state"]["needs"]["food"], 80)
        cmd = command(self.board, "feed")
        reply = self.board.command(cmd)
        self.assertEqual(self.open().command(cmd), reply)
        with self.assertRaises(rules.Invalid):
            self.act("feed")
        self.assertEqual(self.board.family["inventory"]["meal"], 7)
        self.assertEqual(
            self.board.family["pets"][uid]["state"]["needs"]["food"], 100
        )
        self.act("sleep")
        with self.assertRaises(rules.Invalid):
            self.act("play")
        self.act("wake")
        self.act("play")
        with self.assertRaises(rules.Invalid):
            self.act("medicine")
        self.assertEqual(self.board.family["inventory"]["pill"], 2)
        self.now += 12000
        self.assertEqual(self.board.state()["pets"][uid]["state"]["waste"], 1)
        self.act("clean")
        self.assertEqual(self.board.family["pets"][uid]["state"]["waste"], 0)

    def test_native_time_partition_and_isolation(self):
        provider = self.board.provider
        initial = self.board.family
        for steps in ([1] * 6, [21600, 14400, 86 * 3600], [28800, 88 * 3600]):
            one, many = deepcopy(initial), deepcopy(initial)
            t = initial["last"]
            for step in steps:
                t += step
                home.advance(many, t, True, provider)
            home.advance(one, t, True, provider)
            self.assertEqual(one, many)
            self.assertEqual(many["awayUsed"], min(28800, sum(steps)))
        first = initial["current"]
        self.act("adopt", kind="cat")
        self.act("feed")
        self.assertEqual(
            self.board.family["pets"][first], initial["pets"][first]
        )
        prior = self.board.family
        projected = deepcopy(prior)
        home.advance(projected, prior["last"] + 51 * 86400, True, provider)
        pet = projected["pets"][first]["state"]
        self.assertEqual(pet["ageSeconds"], 51 * 86400)
        self.assertTrue(pet["alive"])
        self.assertEqual(pet["phase"], 28800)
        self.assertEqual(self.board.family, prior)

    def test_frozen_interval_and_disabled_need(self):
        uid = self.board.family["current"]
        self.act(
            "policy", group="needs", scope="home", field="food", enabled=False
        )
        self.now += 3600
        self.act("vacation", enabled=True)
        state = self.board.family["pets"][uid]["state"]
        self.assertEqual(state["needs"]["food"], 80)
        self.now += 86400
        self.act("vacation", enabled=False)
        self.assertEqual(state, self.board.family["pets"][uid]["state"])
        self.act(
            "policy", group="needs", scope="home", field="food", enabled=True
        )
        self.now += 1000
        self.assertEqual(
            self.board.state()["pets"][uid]["state"]["needs"]["food"], 79
        )

    def test_native_legacy_profile_and_corruption(self):
        uid = self.board.family["current"]
        legacy = deepcopy(self.board.family)
        legacy["pets"][uid].pop("life")
        legacy["pets"][uid].update(provider=None, state=None)
        self.board._save(legacy)
        self.now += 86400
        old = self.open()
        old.presence(True, self.now)
        self.assertEqual(old.family["pets"][uid]["state"]["ageSeconds"], 0)
        self.assertEqual(old.family["coins"], legacy["coins"])
        self.assertEqual(old.family["inventory"], legacy["inventory"])
        bad = deepcopy(old.family)
        bad["pets"][uid]["state"]["raw"][0] = 200
        with sqlite3.connect(old.file) as db:
            db.execute("UPDATE family SET body=?", (json.dumps(bad),))
        saved = old.file.read_bytes()
        broken = self.open()
        self.assertTrue(broken.data_error)
        with self.assertRaises(rules.Invalid):
            broken.command(command(broken, "feed"))
        self.assertEqual(old.file.read_bytes(), saved)

    def test_suspended_and_disabled_games(self):
        self.act("vacation", enabled=True)
        with self.assertRaises(rules.Invalid):
            self.act("startGame", key="pair")
        self.act("vacation", enabled=False)
        self.act("startGame", key="pair")
        self.act(
            "policy", group="manual", scope="pet", field="play", enabled=False
        )
        self.assertFalse(self.board.state()["game"])
        with self.assertRaises(rules.Invalid):
            self.act("startGame", key="pair")

    def test_eight_games_and_ledger(self):
        for game_key in rules.GAMES:
            self.act("startGame", key=game_key)
            game = self.board.family["game"]
            if game_key in ("pair", "bubble"):
                if game_key == "pair":
                    self.assertEqual(
                        self.board.state()["game"]["cells"], ["?"] * 6
                    )
                steps = sorted(range(6), key=game["deck"].__getitem__)
            elif game_key == "puzzle":
                steps = solve(game["deck"])
            else:
                steps = [None] * 3
            for cell in steps:
                game = self.board.family["game"]
                self.now = max(self.now, game["ready"])
                visible = self.board.state()["game"]
                if cell is None:
                    if game_key == "catch":
                        cell = visible["cells"].index("果") + 3
                    else:
                        cell = next(
                            i
                            for i, c in enumerate(visible["cells"])
                            if c in ("花", "拍", "光", "伞")
                        )
                request = command(
                    self.board,
                    "move",
                    cell=cell,
                    id=game["id"],
                    step=game["step"],
                )
                result = self.board.command(request)
                self.assertEqual(self.board.command(request), result)
            self.assertFalse(self.board.state()["game"])
        self.assertEqual(self.board.state()["coins"], 54)
        self.act("claim")
        self.act("claim")
        with self.assertRaises(rules.Invalid):
            self.act("claim")
        self.assertEqual(self.board.state()["coins"], 64)

    def test_stale_game_and_timeout(self):
        self.act("startGame", key="catch")
        game = self.board.state()["game"]
        with self.assertRaises(rules.Invalid):
            self.act("move", id=game["id"], step=4, cell=1)
        self.now += games.DURATION
        self.assertFalse(self.board.state()["game"])
        with self.assertRaises(rules.Invalid):
            self.act("move", id=game["id"], step=0, cell=3)

    def test_runtime_is_independent(self):
        version = self.board.family["revision"]
        for field in rules.RUNTIME:
            self.assertFalse(self.board.state()[field])
            request = {
                "op": "runtime",
                "field": field,
                "enabled": True,
                "requestId": secrets.token_hex(16),
                "runRevision": self.board.state()["runRevision"],
            }
            self.board.command(request)
            self.assertTrue(self.open().state()[field])
        self.assertEqual(self.board.family["revision"], version)
        with self.assertRaises(store.Conflict):
            self.board.command(request | {"enabled": False})
        with self.assertRaises(store.Conflict):
            self.board.command(
                request
                | {"requestId": secrets.token_hex(16), "runRevision": "0"}
            )

    def test_memory_private_recoverable(self):
        uid = self.board.family["current"]
        value = secrets.token_hex(18)
        self.act("remember", text=value)
        self.assertEqual(self.open().memories(uid), [value])
        self.assertNotIn(value.encode(), self.board.file.read_bytes())
        self.assertNotIn(value, json.dumps(self.board.state()))
        self.act("adopt", kind="dog")
        with self.assertRaises(store.Conflict):
            self.board.memories(uid)
        self.act("select", target=uid)
        self.act("remember", text="另一条", index=0)
        self.assertEqual(self.board.memories(uid), ["另一条"])
        self.act("clearMemory", confirm=True)
        self.assertEqual(self.open().memories(uid), [])
        self.assertTrue(self.board.file.stat().st_mode & 0o777 == 0o600)

    def test_malformed_inputs(self):
        for op, args in [
            ("rename", {"name": "<script>"}),
            ("buy", {"item": "invalid"}),
            ("look", {"color": True}),
            ("vacation", {"enabled": 1}),
            ("adopt", {"kind": "missing"}),
            ("clearMemory", {}),
        ]:
            with self.subTest(op=op), self.assertRaises(rules.Invalid):
                self.act(op, **args)
        self.assertEqual(self.board.family["revision"], 1)

    def test_pairing_hatch_lineage_and_no_learned_inheritance(self):
        first = self.board.family["current"]
        self.act("remember", text="偏好")
        self.act("adopt", kind="cat")
        second = self.board.family["current"]
        with self.assertRaises(rules.Invalid):
            self.act("pair", target=first, confirm=True)
        self.board.presence(False, self.now)
        self.now += 3 * 86400
        self.board.presence(True, self.now)
        self.act("social", target=first)
        self.assertEqual(
            self.board.family["pets"][first]["life"]["bond"][second], 1
        )
        cmd = command(self.board, "pair", target=first, confirm=True)
        reply = self.board.command(cmd)
        self.assertEqual(self.board.command(cmd), reply)
        child = self.board.family["current"]
        state = self.board.state()["pets"][child]
        self.assertEqual(state["activity"]["stage"], "蛋")
        self.assertEqual(state["memoryCount"], 0)
        self.assertEqual(state["life"]["experience"], {})
        self.assertEqual(state["life"]["parents"], [second, first])
        with self.assertRaises(rules.Invalid):
            self.act("play")
        self.now += 600
        self.act("play")
        self.board.presence(False, self.now)
        self.now += 3 * 86400
        self.board.presence(True, self.now)
        with self.assertRaisesRegex(rules.Invalid, "亲缘"):
            self.act("pair", target=first, confirm=True)
        self.assertEqual(len(self.board.family["pets"]), 3)

    def test_auto_budget_and_offline_no_duplicate(self):
        self.act(
            "autoCare",
            confirm=True,
            actions=["feed", "drink"],
            limit=1,
            offline=True,
        )
        self.board.presence(False, self.now)
        self.now += 8 * 3600
        self.assertEqual(self.board.state()["inventory"]["meal"], 8)
        self.board.presence(True, self.now)
        p = self.board.family["pets"][self.board.family["current"]]
        self.assertEqual(p["life"]["spent"], 1)
        self.assertEqual(self.board.family["inventory"]["meal"], 7)
        self.act("autoCare", confirm=True, actions=[], limit=0, offline=False)
        self.now += 3600
        self.assertTrue(self.board.tick())
        self.assertFalse(self.board.tick())
        self.assertEqual(self.board.family["inventory"]["meal"], 7)
        with self.assertRaises(rules.Invalid):
            self.act(
                "autoCare",
                confirm=True,
                actions=["pair"],
                limit=2,
                offline=False,
            )

    def test_daily_travel_and_learning(self):
        self.act("learning", confirm=True, enabled=False)
        self.act("play")
        self.act("stroke")
        self.act("travel", destination=2)
        self.assertFalse(
            self.board.family["pets"][self.board.family["current"]]["life"][
                "experience"
            ]
        )
        self.act("daily")
        self.act("letter")
        for op in ("daily", "letter", "travel"):
            with self.assertRaises(rules.Invalid):
                self.act(op)
        self.now += 1800
        self.assertTrue(self.board.tick())
        self.assertEqual(self.board.family["coins"], 34)
        self.assertEqual(self.open().state()["coins"], 34)

    def test_rehatch_keeps_memorial_and_immortal_protection(self):
        uid = self.board.family["current"]
        self.act("immortal", enabled=True, confirm=True)
        self.now += 4 * 86400
        self.assertTrue(self.board.tick())
        self.assertTrue(self.board.family["pets"][uid]["state"]["alive"])
        self.act("immortal", enabled=False, confirm=True)
        self.now += 86400
        self.assertTrue(self.board.tick())
        self.assertFalse(self.board.family["pets"][uid]["state"]["alive"])
        self.act("rehatch", confirm=True)
        child = self.board.family["current"]
        self.assertNotEqual(uid, child)
        self.assertEqual(
            self.board.family["pets"][child]["life"]["previous"], uid
        )
        self.assertEqual(
            self.board.state()["pets"][uid]["activity"]["stage"], "纪念"
        )

    def test_new_install_revokes_before_offline_care(self):
        self.act(
            "autoCare", confirm=True, actions=["feed"], limit=2, offline=True
        )
        self.board.presence(False, self.now)
        self.now += 8 * 3600
        with mock.patch.object(store, "_installation", return_value="new"):
            fresh = self.open()
            fresh.presence(True, self.now)
            pet = fresh.family["pets"][fresh.family["current"]]
            self.assertEqual(pet["life"]["enabled"], [])
            self.assertEqual(fresh.family["inventory"]["meal"], 8)
            self.assertEqual(pet["state"]["ageSeconds"], 8 * 3600)

    def test_portable_preview_rejects_change_and_rollback_recovers(self):
        uid = self.board.family["current"]
        self.act("remember", text="备份测试")
        self.act(
            "autoCare", confirm=True, actions=["feed"], limit=1, offline=True
        )
        self.act("backup", confirm=True)
        backup = self.act("export")
        pet = backup["family"]["pets"][uid]
        self.assertEqual(pet["memories"], [])
        self.assertEqual(pet["life"]["enabled"], [])
        preview = self.act("previewImport", text=json.dumps(backup))
        self.act("rename", name="旧伙伴")
        with self.assertRaises(store.Conflict):
            self.act("commitImport", confirm=True, **preview)
        preview = self.act("previewImport", text=json.dumps(backup))
        old = command(self.board, "feed")
        self.act("commitImport", confirm=True, **preview)
        self.assertEqual(self.board.memories(uid), [])
        with self.assertRaises(store.Conflict):
            self.board.command(old)
        preview = self.act("previewImport", slot="rollback")
        self.act("commitImport", confirm=True, **preview)
        self.assertEqual(self.open().memories(uid), ["备份测试"])
        self.assertEqual(self.board.family["pets"][uid]["name"], "旧伙伴")
        pet["state"]["raw"][0] = -1
        with self.assertRaises(rules.Invalid):
            self.act("previewImport", text=json.dumps(backup))

    def test_intervals_keep_one_offline_budget(self):
        # Check the elapsed intervals independently of the native state.
        spy = mock.Mock()
        draft = self.board.family
        periods = []
        for elapsed in (6, 10, 96):
            first = spy.advance.call_count
            home.advance(draft, 100 + elapsed * 3600, True, spy)
            calls = spy.advance.call_args_list[first:]
            periods.append(sum(c.args[2] for c in calls))
        self.assertEqual(periods, [21600, 7200, 0])
        self.assertEqual(
            sum(c.args[1] for c in spy.advance.call_args_list), 96 * 3600
        )
        count = spy.advance.call_count
        previous = draft["last"]
        home.advance(draft, 101, True, spy)
        self.assertEqual(draft["last"], previous)
        draft["vacation"] = True
        home.advance(draft, previous + 10000, True, spy)
        self.assertEqual(spy.advance.call_count, count)


def solve(initial):
    """Finds a legal sequence for the small sliding puzzle."""
    todo = deque([(initial, [])])
    seen = set()
    while todo:
        deck, steps = todo.popleft()
        if deck == [1, 2, 3, 4, 5, 0]:
            return steps
        if tuple(deck) in seen:
            continue
        seen.add(tuple(deck))
        zero = deck.index(0)
        for i in range(6):
            if abs(i // 3 - zero // 3) + abs(i % 3 - zero % 3) == 1:
                copy = deck.copy()
                copy[zero], copy[i] = copy[i], copy[zero]
                todo.append((copy, steps + [i]))
    raise AssertionError("unsolvable puzzle")


class SessionTest(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        for name in ("data", "history"):
            (root / name).mkdir(mode=0o700)
        self.board = store.Board(
            root / "data", root / "history", memory_key=secrets.token_bytes(32)
        )
        self.ctl = server.Control(self.board)
        self.addCleanup(self.ctl.worker.shutdown)
        self.ctl.attach("panel", "panel")
        await self.ctl.call(command(self.board, "adopt", kind="dog"), True)

    async def test_voice_grants_sequence_and_late_revocation(self):
        turn_args = command(self.board, "voice") | dict(
            endpoint="https://example.invalid/v1/audio/transcriptions",
            model="local",
            direction="listen",
            consent=True,
        )
        with self.assertRaises(rules.Invalid):
            speech.Turn(turn_args | {"consent": False}, self.ctl, "session")
        with self.assertRaises(rules.Invalid):
            speech.Turn(turn_args | {"direction": "speak"}, self.ctl, "session")
        turn = self.ctl.speech = speech.Turn(turn_args, self.ctl, "session")
        block = bytes(4) + bytes.fromhex("1a45dfa3")
        turn.accept(block)
        with self.assertRaises(rules.Invalid):
            turn.accept(block)
        with self.assertRaises(rules.Invalid):
            turn.accept(bytes(speech.MAX_FRAME + 5))
        with mock.patch.object(
            speech, "request", new=mock.AsyncMock(return_value={"text": "合成"})
        ):
            self.assertEqual(await turn.finish(self.ctl), {"text": "合成"})
        self.assertFalse(turn.data)
        self.ctl.cancel_speech()
        self.assertFalse(turn.config)
        late = self.ctl.speech = speech.Turn(turn_args, self.ctl, "session")
        late.accept(block)
        started = asyncio.Event()

        async def fake(*args):
            started.set()
            await asyncio.sleep(4)

        with mock.patch.object(speech, "request", side_effect=fake):
            task = asyncio.create_task(late.finish(self.ctl))
            await asyncio.wait_for(started.wait(), 1)
            self.ctl.detach("panel")
            with self.assertRaises(asyncio.CancelledError):
                await task
            self.assertIsNone(self.ctl.speech)

    async def test_simultaneous_clients(self):
        a = command(self.board, "buy", item="meal")
        b = command(self.board, "buy", item="meal")
        results = await asyncio.gather(
            self.ctl.call(a, True), self.ctl.call(b), return_exceptions=True
        )
        self.assertEqual(sum(isinstance(r, store.Conflict) for r in results), 1)
        self.assertEqual(self.board.family["coins"], 28)

    async def test_forget_and_reconnect(self):
        self.ctl.attach("web", "web")
        self.ctl.detach("panel")
        self.assertTrue(self.ctl._visible())
        self.ctl.detach("web")
        await self.ctl.call({"op": "state"})
        self.assertFalse(self.board.present)
        self.assertGreater(self.ctl.life.remaining(False), 0)
        self.assertIsNone(self.ctl.life.remaining(True))
        self.ctl.attach("panel2", "panel")
        await self.ctl.call({"op": "state"})
        self.assertTrue(self.board.present)
        self.ctl.detach("panel2")
        self.assertEqual(self.ctl.life.remaining(False), 0)

    async def test_private_chat_and_cancel(self):
        test = command(
            self.board,
            "companion",
            endpoint="https://example.invalid/v1/chat/completions",
            model="sample",
            credential=secrets.token_hex(20),
            consent=True,
            remember=True,
        )
        await self.ctl.call(test)
        snapshot = await self.ctl.call({"op": "state"})
        self.assertNotIn(test["args"]["credential"], json.dumps(snapshot))
        chat = command(self.board, "chat") | {
            "text": "你好",
            "grant": snapshot["companion"]["grant"],
        }
        with mock.patch.object(
            companion,
            "reply",
            return_value={"reply": "好的", "memory": "喜欢水"},
        ):
            await self.ctl.call(chat)
        self.assertEqual(
            self.board.memories(self.board.family["current"]), ["喜欢水"]
        )
        chat["revision"] = self.board.family["revision"]
        with mock.patch.object(companion, "reply", side_effect=TimeoutError):
            self.assertEqual((await self.ctl.call(chat))["mode"], "offline")
        started = asyncio.Event()

        async def wait(*args):
            started.set()
            await asyncio.sleep(30)

        with mock.patch.object(companion, "reply", side_effect=wait):
            task = asyncio.create_task(self.ctl.call(chat))
            await started.wait()
            self.ctl.detach("panel")
            with self.assertRaises(rules.Invalid):
                await task
        self.assertEqual(self.ctl.config, {})
        self.assertEqual(self.ctl.last_reply, {})

    async def test_no_external_call_without_consent(self):
        setup = command(
            self.board,
            "companion",
            endpoint="https://example.invalid/v1/chat/completions",
            model="sample",
        )
        with self.assertRaises(rules.Invalid):
            await self.ctl.call(setup)
        with mock.patch.object(companion, "reply") as send:
            result = await self.ctl.call(
                command(self.board, "chat") | {"text": "你好"}
            )
            self.assertEqual(result["mode"], "local")
            send.assert_not_called()
            setup["args"]["consent"] = True
            await self.ctl.call(setup)
            with self.assertRaises(rules.Invalid):
                await self.ctl.call(
                    command(self.board, "chat") | {"text": "你好"}
                )
            send.assert_not_called()

    async def test_stale_model_response_cannot_write_memory(self):
        await self.ctl.call(
            command(
                self.board,
                "companion",
                endpoint="https://example.invalid/v1/chat/completions",
                model="sample",
                consent=True,
                remember=True,
            )
        )
        uid = self.board.family["current"]

        async def respond(*_):
            await self.ctl.call(
                command(self.board, "clearMemory", confirm=True)
            )
            return {"memory": "本轮已撤回", "reply": "收到"}

        with (
            mock.patch.object(companion, "reply", side_effect=respond),
            self.assertRaises(store.Conflict),
        ):
            await self.ctl.call(
                command(self.board, "chat")
                | {
                    "text": "你好",
                    "grant": self.ctl.config["grant"],
                }
            )
        self.assertEqual(self.board.memories(uid), [])
        self.assertFalse(self.ctl.last_reply)
