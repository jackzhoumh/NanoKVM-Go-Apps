"""Offline regressions for the AI Dashboard gateway qualification study."""

from __future__ import annotations

import copy
import hashlib
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from _tools import check_design
from _tools.ai_gateway import (
    build,
    contracts,
    driver,
    features,
    replay,
    runtime,
)


class BuildTest(unittest.TestCase):
    def test_reject_substituted_source_and_symbolic_links(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            path = root / "sample"
            path.write_bytes(os.urandom(48))
            digest = build.digest(path)
            build.verify(path, digest)
            tree = hashlib.sha256((digest + "  ./sample\n").encode())
            with mock.patch.object(build, "SOURCE_TREE", tree.hexdigest()):
                self.assertEqual(build.tree(root), 1)
                path.write_bytes(os.urandom(48))
                with self.assertRaises(ValueError):
                    build.tree(root)
                with self.assertRaises(ValueError):
                    build.verify(path, digest)
                with self.assertRaises(ValueError):
                    build.elf(path, "armv7")
                link = root / "linked"
                link.symlink_to(path.name)
                with self.assertRaises(ValueError):
                    build.digest(link)

    def test_no_hardware_or_host_network(self):
        with (
            mock.patch.object(build, "verify") as verify,
            mock.patch.object(build, "elf"),
        ):
            for arch in replay.ARCHES:
                for phase in replay.PHASES:
                    cmd = driver.command(Path.cwd(), arch, "pool", phase, "lab")
                    for flag in (
                        "--network=none",
                        "--read-only",
                        "--cap-drop=ALL",
                        "no-new-privileges",
                        "--pull=never",
                    ):
                        self.assertIn(flag, cmd)
                    self.assertNotIn("--privileged", cmd)
                    self.assertNotIn("--device", cmd)
                    self.assertNotIn("--publish", cmd)
                    self.assertEqual(
                        "--add-host" in cmd, phase not in {"idle", "startup"}
                    )
                    for part in cmd:
                        if part.startswith("type=bind"):
                            self.assertTrue(part.endswith(",readonly"))
                    self.assertIn(
                        verify.call_args.args[1], build.ARTIFACTS.values()
                    )
            with self.assertRaises(ValueError):
                driver.command(Path.cwd(), "unknown", "pool", "idle", "lab")

    def test_isolation_rejects_host(self):
        with mock.patch.object(runtime.os, "getuid", return_value=0):
            with self.assertRaises(RuntimeError):
                runtime.check_isolation()

    def test_authorized_catalog_and_keys(self):
        keys = [runtime.key() for _ in runtime.ACCOUNTS]
        doc = runtime.configuration(
            12345, Path.cwd(), set(runtime.ACCOUNTS), runtime.key(), keys
        )
        self.assertTrue(doc["management"]["disable-control-panel"])
        self.assertNotIn("secret-key", doc["management"])
        self.assertFalse(doc["plugins"]["enabled"])
        self.assertFalse(doc["observability"]["logs"]["request-log"])
        retry = doc["routing"]["retry"]
        self.assertEqual(retry["request-retry"], 0)
        self.assertEqual(retry["max-retry-credentials"], 1)
        self.assertEqual(doc["requests"]["streaming"]["bootstrap-retries"], 0)
        all_rows = sum(doc["api-keys"].values(), [])
        self.assertEqual(len({r["prefix"] for r in all_rows}), 10)
        for dst, field in runtime.PROVIDERS.items():
            for rep, row in enumerate(doc["api-keys"][field]):
                expected = keys[runtime.account(dst, rep)]
                self.assertEqual(len(row["keys"]), 1)
                self.assertEqual(row["keys"][0]["api-key"], expected)
        one = runtime.configuration(12345, Path.cwd(), {5}, runtime.key(), keys)
        self.assertEqual(set(one["api-keys"]), {"gemini"})
        self.assertNotIn(keys[4], json.dumps(one))


class WireTest(unittest.TestCase):
    def test_all_four_native_replies(self):
        for fmt in contracts.FORMATS:
            for stream in (False, True):
                with self.subTest(fmt=fmt, stream=stream):
                    check = contracts.Parsed(fmt, stream)
                    for frame in contracts.answer(fmt, "bench", stream):
                        if not stream:
                            check.consume(frame)
                            continue
                        for line in frame.splitlines():
                            if line.startswith(b"data:"):
                                check.consume(line[5:].strip())
                    self.assertFalse(check.issues())
                    self.assertEqual(tuple(check.counts), contracts.COUNTS)

    def test_start_only_input_usage_and_repeated_cumulative_usage(self):
        for full in (False, True):
            parser = contracts.Parsed("messages", True)
            for frame in contracts.answer("messages", "bench", True, full):
                parser.consume(frame.split(b"data: ")[1])
            self.assertEqual(parser.counts, [13, 7])

    def test_incomplete_stream_never_completes(self):
        for fmt in contracts.FORMATS:
            parser = contracts.Parsed(fmt, True)
            for frame in contracts.answer(fmt, "bench", True):
                if b"segment-" in frame:
                    parser.consume(frame.split(b"data: ")[1])
                    break
            self.assertIn("terminal", parser.issues())
            self.assertIn("incremental", parser.issues())

    def test_context_content_and_role_are_exact(self):
        tag = runtime.key()
        for fmt in contracts.FORMATS:
            raw = contracts.payload(fmt, "bench", True, tag)
            self.assertTrue(contracts.valid_turns(fmt, json.loads(raw), tag, 0))
            old = json.loads(raw.replace(b"segment-before", b"changed"))
            self.assertFalse(contracts.valid_turns(fmt, old, tag, 0))
            for size in (4096, 65536):
                data = contracts.payload(fmt, "bench", True, tag, size)
                self.assertEqual(len(data), size)
                self.assertTrue(
                    contracts.valid_turns(
                        fmt, json.loads(data), tag, size - len(raw)
                    )
                )

    def test_tool_declaration_and_linkage(self):
        for fmt in contracts.FORMATS:
            raw = contracts.payload(fmt, "bench", False, runtime.key())
            doc = json.loads(features.extend("tools", fmt, raw))
            self.assertTrue(features.preserved("tools", fmt, doc))
            doc["tools"] = []
            self.assertFalse(features.preserved("tools", fmt, doc))

    def test_image_aliases_and_reference_loss(self):
        raw = contracts.payload("gemini", "bench", False, runtime.key())
        data = features.extend("image", "gemini", raw)
        alias = data.replace(b"inlineData", b"inline_data").replace(
            b"mimeType", b"mime_type"
        )
        self.assertTrue(
            features.preserved("image", "gemini", json.loads(alias))
        )
        wrong = json.loads(alias.replace(b"image/png", b"image/jpeg"))
        self.assertFalse(features.preserved("image", "gemini", wrong))
        self.assertFalse(features.preserved("reference", "responses", {}))


class ReplayTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data = json.loads(driver.DEFAULT.read_bytes())
        cls.summary = replay.summarize(cls.data)

    def test_observed_gate_and_supplement_are_independent(self):
        self.assertFalse(self.summary["eligible"])
        self.assertEqual(self.summary["incomplete"], {"armv7-split": 3})
        for group in self.summary["groups"].values():
            matrix = group["matrix"]
            self.assertEqual(matrix["directions"], 11)
            self.assertEqual(matrix["native"], 4)
            self.assertTrue(matrix["xai"])
            bad = matrix["details"]["gemini>messages"]["stream"]
            self.assertEqual(bad["issues"], {"usage": 30})
            self.assertEqual(bad["usage"], {"0/7": 30})
            self.assertEqual(matrix["fullDelta"]["ok"], 30)
            self.assertTrue(group["isolation"]["guards"])
            self.assertEqual(
                set(group["isolation"]["dns"]), {"antigravity", "npm"}
            )
            self.assertGreaterEqual(group["idle"]["samples"], 1800)
            for width, load in group["load"].items():
                self.assertEqual(load["upstreamPeak"], int(width))
                self.assertEqual(load["upstream"], load["calls"])
                self.assertGreater(load["completedPerSec"], 0)

    def test_incomplete_duplicate_and_false_pass(self):
        group = self.data["groups"]["armv7-pool"]
        matrix = copy.deepcopy(group["matrix"][:-1])
        with self.assertRaises(ValueError):
            replay._matrix(matrix[:-1])
        with self.assertRaises(ValueError):
            replay._matrix(matrix + [matrix[0]])
        bad = next(
            x
            for x in matrix
            if x["src"] == "gemini"
            and x["dst"] == "messages"
            and x["stream"]
            and "variant" not in x
        )
        bad["rows"][0][6] = []
        with self.assertRaises(ValueError):
            replay._matrix(matrix)

    def test_incorrect_artifact_is_rejected(self):
        meta = dict(self.data["artifacts"], repeatSha256="0" * 64)
        with self.assertRaises(ValueError):
            replay.summarize(dict(self.data, artifacts=meta))

    def test_missing_load_round_and_too_short_window(self):
        data = self.data["groups"]["amd64-pool"]["load"]
        with self.assertRaises(ValueError):
            replay._load(data[:-2])
        window = dict(data[0], samples=data[0]["samples"][:6])
        with self.assertRaises(ValueError):
            replay._resources([window], True)

    def test_wrong_key_or_replayed_call_does_not_pass(self):
        data = copy.deepcopy(self.data["groups"]["amd64-pool"]["followup"])
        data[0]["witnesses"][-1] = [1, [3]]
        data[1]["rows"][0][1] = 2
        summary = replay._switching(data, 1, True)
        self.assertEqual(summary["immediate"]["failed"], 2)

    def test_failure_evidence_kept(self):
        groups = self.summary["groups"]
        self.assertEqual(
            groups["armv7-pool"]["switching"]["cross"]["failed"], 1
        )
        split = groups["armv7-split"]
        self.assertEqual(split["switching"]["immediate"]["startupFailures"], 1)
        self.assertEqual(split["exits"][2], 1)
        self.assertFalse(split["normalStops"])
        for name, result in groups.items():
            self.assertEqual(result["fileIssues"], {})
            failures = result["stability"]["issues"].get("tools", 0)
            self.assertEqual(failures, 60 if name.startswith("armv7") else 0)
        extra = copy.deepcopy(self.data["supplement"])
        extra[0]["priorRounds"].pop()
        with self.assertRaises(ValueError):
            replay.summarize(dict(self.data, supplement=extra))

    def test_published_tables_match_replay(self):
        report = driver.DEFAULT.with_name("gateway-evaluation.md")
        text = report.read_text(encoding="utf-8")
        page = check_design.Page(report, text)
        page.parse()
        page.links(driver.TOOLS.parents[1])
        self.assertEqual(page.errors, [])
        total = 0
        for name, result in self.summary["groups"].items():
            arch = "AMD64 " if name.startswith("amd64") else "ARMv7 模拟"
            label = arch + ("单进程" if name.endswith("pool") else "八进程")
            for width, load in result["load"].items():
                first, end = load["firstMs"], load["totalMs"]
                self.assertIn(
                    f"| {label} | {width} | {load['ok']:,} | "
                    f"{load['completedPerSec']:.3f} | "
                    f"{first['p50']:.3f} / {first['p95']:.3f} | "
                    f"{end['p50']:.3f} / {end['p95']:.3f} | "
                    f"{load['cpuPct']['p50']:.3f} | "
                    f"{load['rssPeakKiB']:,} / {load['pssPeakKiB']:,} | "
                    f"{load['tmpPeakBytes']:,} |",
                    text,
                )
                self.assertEqual(load["missing"], 0)
                self.assertEqual(load["issues"], {})
                total += load["ok"]
            idle = result["idle"]
            self.assertIn(
                f"| {label} | {idle['samples']:,} | {idle['missing']} | "
                f"{idle['cpuPct']['p50']:.3f} | {idle['rssPeakKiB']:,} / "
                f"{idle['pssPeakKiB']:,} | {idle['tmpPeakBytes']:,} |",
                text,
            )
        self.assertIn(f"{total:,} 次成功", text)
