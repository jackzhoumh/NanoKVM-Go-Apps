"""Exhaustive rule checks, persistent store and same-table interaction tests."""

import collections
import itertools
import secrets
import signal
import subprocess
import tempfile
import unittest
from fractions import Fraction
from pathlib import Path
from unittest import mock

from dice import engine, rounds, rules, store
from shared import quota


class RuleTest(unittest.TestCase):
    def test_small_pool_matches_icepool_for_all_take_modes(self):
        for mode in ("", "kh2", "dl2", "kl2", "dh2"):
            for dice in ("3d6", "3df"):
                rule = rules.parse(dice + mode + "-2")
                for success in (False, True):
                    if success:
                        rule["groups"][0]["success"] = {"op": ">=", "target": 1}
                    self.assertTrue(engine._small_pool(rule))
                    points = engine._enumerate(rule)
                    dist = engine.distribution(rule)
                    self.assertEqual(points, list(dist.items()))
                    result = engine._summary(points, 0)
                    self.assertEqual(result["meanExact"], str(dist.mean()))
                    self.assertEqual(
                        result["exact"], str(dist.probability(">=", 0))
                    )
        self.assertTrue(engine._small_pool(rules.parse("12d2")))
        self.assertFalse(engine._small_pool(rules.parse("13d2")))
        self.assertTrue(engine._small_pool(rules.parse("2d6+1d4")))
        self.assertFalse(engine._small_pool(rules.parse("4d6+1d4")))

    def test_multiset_preview_preserves_weighted_mixed_dice(self):
        for mode in ("kh", "dh", "kl", "dl"):
            rule = rules.parse("3d6+2df-2")
            group = rule["groups"][0]
            group.update(
                sides="custom", keep=mode, amount=2,
                faces=[dict(value=v, weight=w) for v, w in
                       ((4, 1), (-2, 5), (0, 3))],
            )
            for success in (False, True):
                if success:
                    group["success"] = dict(op="<=", target=0)
                self.assertTrue(engine._small_pool(rule))
                points = engine._enumerate(rule)
                self.assertEqual(points, list(engine.distribution(rule).items()))
                self.assertEqual(sum(n for _, n in points), 9 ** 3 * 3 ** 2)
            group["explode"] = dict(op="=", target=4, depth=1)
            self.assertFalse(engine._small_pool(rule))
            del group["explode"]
            group["reroll"] = dict(op="=", target=-2, depth=1)
            self.assertFalse(engine._small_pool(rule))

    def test_preview_reuses_integer_counts_without_sharing_replies(self):
        calculate = engine.Preview()
        rule = rules.parse("4d6kh3+2")
        first = calculate(rule, 7)
        first["points"].clear()
        with mock.patch.object(engine, "preview", wraps=engine.preview) as run:
            for target in (-1, 7, 16, 21):
                reply = calculate(rule, target)
                scores = itertools.product(range(1, 7), repeat=4)
                hits = sum(sum(sorted(x)[1:]) + 2 >= target for x in scores)
                self.assertEqual(reply["exact"], str(Fraction(hits, 1296)))
                self.assertEqual(len(reply["points"]), 16)
                self.assertNotIn("timingsUs", reply)
            with self.assertRaises(rules.Invalid):
                calculate(rule, True)
            run.assert_not_called()
            rule["modifier"] = -2
            self.assertEqual(calculate(rule, 0)["min"], 1)
            run.assert_called_once()

    def assert_distribution(self, rule, scores):
        actual = engine.distribution(rule)
        counted = collections.Counter(scores)
        self.assertEqual(set(actual.outcomes()), set(counted))
        for value, n in counted.items():
            self.assertEqual(
                actual.probability(value), Fraction(n, sum(counted.values()))
            )

    def test_one_distribution_independent_samples_per_group(self):
        group = rules.parse("d6")["groups"][0]
        rule = dict(groups=[group, dict(group)], modifier=0)
        with (
            mock.patch.object(engine, "library", wraps=engine.library) as lib,
            mock.patch.object(engine, "_die", wraps=engine._die) as die,
            mock.patch.object(engine.secrets, "randbelow", side_effect=[0, 5]),
        ):
            result = engine.roll(rule)
        lib.assert_called_once()
        die.assert_called_once()
        self.assertEqual([g["subtotal"] for g in result["groups"]], [1, 6])

    def test_mixed(self):
        self.assert_distribution(
            rules.parse("d20+2d6+1d4-3"),
            (
                sum(row) - 3
                for row in itertools.product(
                    range(1, 21), range(1, 7), range(1, 7), range(1, 5)
                )
            ),
        )

    def test_keep(self):
        rule = rules.parse("4d6kh3+2")
        self.assert_distribution(
            rule,
            (
                sum(sorted(row)[1:]) + 2
                for row in itertools.product(range(1, 7), repeat=4)
            ),
        )
        self.assertEqual(engine.preview(rule, 7)["meanExact"], "18461/1296")

    def test_weighted_reroll_explode(self):
        group = {
            "count": 2,
            "sides": "custom",
            "faces": [
                {"value": k, "weight": w} for k, w in ((1, 1), (2, 2), (4, 1))
            ],
            "reroll": {"op": "=", "target": 1, "depth": 1},
            "explode": {"op": "=", "target": 4, "depth": 1},
        }
        rule = {"groups": [group], "modifier": 0}

        def branch(a, b, c, d):
            first = b if a == 1 else a
            second = d if c == 1 else c
            return [first, second] if first == 4 else [first]

        outcomes = [
            branch(*x) for x in itertools.product((1, 2, 2, 4), repeat=4)
        ]
        for key, selection in (
            ("kh", slice(-2, None)),
            ("kl", slice(2)),
            ("dh", slice(-1)),
            ("dl", slice(1, None)),
        ):
            group.update(keep=key, amount=2 if key.startswith("k") else 1)
            group.pop("success", None)
            cases = [
                sorted(x + y)[selection]
                for x, y in itertools.product(outcomes, repeat=2)
            ]
            self.assert_distribution(rule, map(sum, cases))
            group["success"] = {"op": ">=", "target": 3}
            self.assert_distribution(
                rule, (sum(v >= 3 for v in row) for row in cases)
            )

    def test_raw_trace(self):
        rule = rules.parse("2d6kh2")
        rule["groups"][0].update(
            reroll={"op": "=", "target": 1, "depth": 1},
            explode={"op": "=", "target": 6, "depth": 1},
        )
        with mock.patch(
            "dice.engine.secrets.randbelow", side_effect=[0, 5, 0, 1, 1]
        ):
            res = engine.roll(rule)
        dice = res["groups"][0]["dice"]
        self.assertEqual([d["attempts"] for d in dice], [[1, 6], [1, 2], [2]])
        self.assertEqual([d["kept"] for d in dice], [True, True, False])
        self.assertEqual(res["total"], 8)

    def test_bounded(self):
        for expr in [
            "",
            "2d0",
            "0d6",
            "2d6dl2",
            "101d6",
            "d10001",
            "d6" * 130,
            "1d6+abc",
            "+".join(["1d6"] * 9),
            "1d6!",
        ]:
            with self.assertRaises(rules.Invalid):
                rules.parse(expr)
        self.assertEqual(engine.distribution(rules.parse("4dF")).mean(), 0)
        self.assertEqual(rules.parse("d%")["groups"][0]["sides"], 100)
        with self.assertRaises(rules.Invalid):
            rules.check(rules.parse("21d6"), preview=True)
        r = rules.parse("100d6")
        r["groups"][0]["explode"] = {"op": ">=", "target": 6, "depth": 2}
        with self.assertRaises(rules.Invalid):
            engine.roll(r)
        r["groups"][0]["explode"].update(target=1, depth=1)
        with self.assertRaises(rules.Invalid):
            engine.roll(r)
        for value in (True, False, None, [], {}, 1.3):
            with self.assertRaises(rules.Invalid):
                engine.roll(
                    {"groups": [{"count": value, "sides": 6}], "modifier": 0}
                )

    def test_analysis_failure_categories(self):
        for failure, message in (
            (subprocess.TimeoutExpired([], 4), "4 秒"),
            (subprocess.CalledProcessError(-signal.SIGXCPU, []), "CPU"),
            (subprocess.CalledProcessError(73, []), "内存"),
            (subprocess.CalledProcessError(-signal.SIGKILL, []), "异常退出"),
            (OSError(), "启动或通信"),
        ):
            with (
                self.subTest(reason=message),
                mock.patch("dice.engine.subprocess.run", side_effect=failure),
                self.assertRaisesRegex(rules.Invalid, message),
            ):
                engine.preview(rules.DEFAULT, 7)
        for raw in (b"unexpected", b"{}"):
            with (
                mock.patch("dice.engine.subprocess.run") as run,
                self.assertRaisesRegex(rules.Invalid, "结果"),
            ):
                run.return_value.stdout = raw
                engine.preview(rules.DEFAULT, 7)

    def test_timeout(self):
        with (
            mock.patch("dice.engine.subprocess.run", side_effect=OSError),
            self.assertRaises(rules.Invalid),
        ):
            engine.preview(rules.DEFAULT, 7)
        self.assertIn("total", engine.roll(rules.DEFAULT))


class StoreTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.data = Path(temp.name) / "data"
        self.folder = self.data.parent / "history"
        for folder in (self.data, self.folder):
            folder.mkdir(mode=0o700)
        self.board = store.Board(self.data, self.folder)

    def request(self):
        return {
            "op": "roll",
            "requestId": secrets.token_hex(16),
            "generation": self.board.generation,
            "revision": self.board.revision,
            "renderMode": "web3d",
        }

    def test_session_fair_and_natural_round_trip(self):
        for source in (rounds.SOURCE, rounds.NATURAL):
            client = object()
            board = self.board
            result = board.interactive(
                client, self.request() | dict(action="begin", source=source)
            )
            key = result["roundId"]
            cmd = dict(roundId=key, batch=0)
            with self.assertRaises(rules.Invalid):
                board.interactive(object(), cmd | dict(action="finish"))
            with self.assertRaises(rules.Invalid):
                board.command(self.request())
            with self.assertRaises(rules.Invalid):
                board.interactive(
                    client, cmd | dict(action="add", count=11, sides=100)
                )
            values = []
            for n, size in enumerate((20, 6)):
                add = cmd | dict(action="add", count=1, sides=size)
                batch = board.interactive(client, add)
                die = batch["addition"][0]
                self.assertEqual("rolled" in die, source == rounds.SOURCE)
                values.append(die.get("rolled", 4))
                with self.assertRaises(store.Conflict):
                    board.interactive(client, add)
                cmd["batch"] = n + 1
                with self.assertRaises(rules.Invalid):
                    board.interactive(client, cmd | dict(action="finish"))
                reply = cmd | dict(action="settle", faces=[False])
                with self.assertRaises(rules.Invalid):
                    board.interactive(client, reply)
                reply["faces"] = [17] if n == 0 else [18, 4]
                board.interactive(client, reply)
            board.interactive(client, cmd | dict(action="finish"))
            with self.assertRaises(rules.Invalid):
                board.interactive(client, cmd | dict(action="finish"))
            latest = store.Board(self.data, self.folder).latest
            self.assertEqual(latest["roundId"], key)
            self.assertEqual(latest["resultSource"], source)
            natural = source == rounds.NATURAL
            self.assertEqual(latest["usedPrecisePhysics"], natural)
            self.assertEqual(latest["total"], 22 if natural else sum(values))
            self.assertEqual(latest["batchId"], 2)

    def test_session_disconnect_and_write_failure(self):
        client = object()
        board = self.board
        start = self.request() | dict(action="begin", source=rounds.NATURAL)
        cmd = board.interactive(client, start)
        board.interactive(object(), {"action": "disconnect"})
        self.assertTrue(board.state()["interactive"])
        with self.assertRaises(rules.Invalid):
            board.interactive(
                client,
                cmd | dict(action="add", batch=0, count=1, sides=6, rolled=1),
            )
        board.interactive(
            client, cmd | dict(action="add", batch=0, count=1, sides=6)
        )
        board.interactive(
            client, cmd | dict(action="settle", batch=1, faces=[6])
        )
        with (
            mock.patch.object(
                board.budget.outputs, "require", side_effect=OSError
            ),
            self.assertRaises(rules.Invalid),
        ):
            board.interactive(client, cmd | dict(action="finish", batch=1))
        self.assertIsNone(board.latest)
        board.interactive(client, {"action": "disconnect"})
        self.assertIsNone(board.state()["interactive"])
        self.assertIsNone(store.Board(self.data, self.folder).latest)

    def test_isolated_background_revision_and_rollback(self):
        board = self.board
        change = {
            "op": "background",
            "backgroundRevision": "0",
            "requestId": secrets.token_hex(16),
            "enabled": True,
        }
        with (
            mock.patch.object(store.storage, "write", side_effect=OSError),
            self.assertRaises(OSError),
        ):
            board.command(change)
        self.assertFalse(board.background)
        self.assertEqual(board.background_revision, "0")
        with self.assertRaises(rules.Invalid):
            board.command(change | {"enabled": 1})
        board.command(change)
        self.assertTrue(store.Board(self.data, self.folder).background)
        self.assertEqual(board.revision, "0")
        board.command(
            {
                "op": "config",
                "requestId": secrets.token_hex(16),
                "revision": "0",
                "config": {"rule": rules.parse("d12"), "presets": []},
            }
        )
        updated = board.command(change)
        self.assertTrue(updated["backgroundEnabled"])
        self.assertEqual(updated["config"]["rule"], rules.parse("d12"))
        self.assertIsNone(board.latest)
        with self.assertRaises(store.Conflict):
            board.command(change | {"requestId": secrets.token_hex(16)})
        with self.assertRaises(store.Conflict):
            board.command(change | {"enabled": False})
        self.assertTrue(store.Board(self.data, self.folder).background)

    def test_restart_idempotency_and_conflict(self):
        cmd = self.request()
        item = self.board.command(
            cmd
            | {"usedPrecisePhysics": True, "resultSource": "physicalLanding"}
        )
        self.assertFalse(item["usedPrecisePhysics"])
        self.board.command(
            {
                "op": "visual",
                "generation": self.board.generation,
                "roundId": item["roundId"],
                "status": "variance",
            }
        )
        self.assertEqual(item["total"], self.board.latest["total"])
        self.assertTrue(self.board.latest["visualVariance"])
        config = {
            "rule": rules.parse("d20"),
            "presets": [{"name": "A", "rule": rules.DEFAULT}],
        }
        new = self.request() | {"op": "config", "config": config}
        self.board.command(new)
        self.board.command(new)
        reopened = store.Board(self.data, self.folder)
        self.assertEqual(reopened.config, config)
        self.assertEqual(reopened.command(cmd), self.board.latest)
        self.assertEqual(len(reopened.command({"op": "history"})["items"]), 1)
        with self.assertRaises(store.Conflict):
            reopened.command(cmd | {"requestId": secrets.token_hex(16)})

    def test_pages_and_clear(self):
        cmd = self.request()
        old = self.board.command(cmd, True)
        self.assertEqual(old["renderMode"], "device2d")
        for _ in range(10):
            self.board.command(self.request())
        page = self.board.command({"op": "history"})
        self.assertEqual(len(page["items"]), 10)
        self.assertEqual(
            self.board.command({"op": "history", "cursor": page["next"]})[
                "items"
            ],
            [old],
        )
        self.board.budget.flush()
        self.board.command({"op": "clearLogs", "confirm": True})
        self.assertTrue(self.board.file.exists())
        clear = {
            "op": "clearHistory",
            "generation": self.board.generation,
            "confirm": True,
            "last": old["roundId"],
        }
        with self.assertRaises(store.Conflict):
            self.board.command(clear)
        self.board.command(clear | {"last": self.board.latest["roundId"]})
        self.assertIsNone(self.board.latest)
        with self.assertRaises(store.Conflict):
            self.board.command(cmd)
        self.assertFalse(list(self.folder.iterdir()))

    def test_budget_and_unknown(self):
        item = self.board.command(self.request())
        with (
            mock.patch.object(
                quota, "PRODUCT", self.board.file.stat().st_size + 1024
            ),
            self.assertRaises(rules.Invalid),
        ):
            self.board.command(self.request())
        self.assertEqual(self.board.latest, item)
        (self.folder / "foreign").touch()
        with self.assertRaises(rules.Invalid):
            self.board.command(self.request())
        with self.assertRaises(rules.Invalid):
            self.board.command({"op": "settle", "total": 999})


class RoundTest(unittest.TestCase):
    def test_collision_with_old_die(self):
        session = rounds.Round("icepool")
        session.enqueue(
            [{"sides": 20, "rolled": 17}, {"sides": 6, "rolled": 4}]
        )
        session.enter()
        session.enqueue([{"sides": 6, "rolled": 5}, {"sides": 8, "rolled": 6}])
        with self.assertRaises(rules.Invalid):
            session.enter()
        self.assertFalse(session.settle([17, 4]))
        session.enter()
        self.assertEqual(session.settle([18, 4, 5, 6]), [0])
        result = session.finish()
        self.assertEqual(sum(result["values"]), 32)
        self.assertFalse(result["usedPrecisePhysics"])

    def test_natural(self):
        session = rounds.Round("physicalLanding")
        with self.assertRaises(rules.Invalid):
            session.enqueue([{"sides": 6, "rolled": 4}])
        session.enqueue([{"sides": 20}])
        session.enter()
        with self.assertRaises(rules.Invalid):
            session.finish()
        session.settle([17])
        session.enqueue([{"sides": 6}])
        session.enter()
        session.settle([18, 4])
        result = session.finish()
        self.assertTrue(result["usedPrecisePhysics"])
        self.assertEqual(result["values"], [18, 4])
        with self.assertRaises(rules.Invalid):
            session.finish()

    def test_cancelled(self):
        session = rounds.Round("physicalLanding")
        session.enqueue([{"sides": 6}])
        session.enter()
        session.cancel()
        with self.assertRaises(rules.Invalid):
            session.settle([5])
        with self.assertRaises(rules.Invalid):
            session.finish()

    def test_bounds(self):
        session = rounds.Round("physicalLanding")
        with self.assertRaises(rules.Invalid):
            session.enqueue([{"sides": 100}] * 11)
        for _ in range(8):
            session.enqueue([{"sides": 6}])
        with self.assertRaises(rules.Invalid):
            session.enqueue([{"sides": 6}])
