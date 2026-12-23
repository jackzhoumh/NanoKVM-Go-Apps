"""Offline acceptance and mutation tests for the NanoKVM project contract."""

import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest
from unittest import mock

from _tools import check_design
from _tools import check_guidance as check
from _tools import guidance
from _tools import guidance_audit as ledger
from _tools import guidance_replay as replay


ROOT = check.ROOT


def fixture(dest: Path) -> None:
    """Copy only the registered instructions. Never modify the checkout."""
    for name in (*ledger.DOCS.values(), guidance.OVERRIDE, ledger.LEDGER,
                 ledger.SNAPSHOT,
                 "docs/_guidance.md", *guidance.SKILLS.values()):
        path = dest / name
        path.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(ROOT / name, path)
    for d in check.PATHS:
        (dest / d).mkdir(parents=True, exist_ok=True)
    for name, target in guidance.LINKS.items():
        (dest / name).symlink_to(target)


class StructureTest(unittest.TestCase):

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        fixture(self.root)

    def test_real_contract(self):
        self.assertEqual(check.audit(ROOT), [])
        self.assertEqual(len(guidance.SKILLS), 16)
        self.assertEqual(len(set(check.PATHS)), 24)
        self.assertEqual(check._paths(self.root), [])
        expected = check_design.outline((ROOT / "docs/AGENTS.md").read_text())
        counts = []
        for app in guidance.APPS:
            source = self.root / "docs" / app / "AGENTS.md"
            page = check_design.Page(source, source.read_text())
            page.parse()
            self.assertEqual(page.sections, expected)
            counts.append(sum(s.startswith("### ")
                              for s in page.bodies[3].splitlines()))
            self.assertEqual(
                [p.resolve() for p in check.chain(self.root, app + "/tests")],
                [self.root / "docs/AGENTS.md",
                 self.root / "docs" / app / "AGENTS.md"],
            )
        self.assertEqual(counts, [11, 5, 5, 4, 9, 6])

    def test_discovery_overlap_and_override(self):
        override = self.root / guidance.OVERRIDE
        override.unlink()
        paths = check.chain(self.root, "docs/clash-go")
        self.assertTrue(paths[0].samefile(paths[1]))
        self.assertTrue(check._paths(self.root))
        override.write_text("# Override\n")
        self.assertTrue(check._paths(self.root))
        override.write_text("# 沿用根规范\n")
        (self.root / "pet-go/tests/AGENTS.override.md").write_text("# Local")
        self.assertTrue(check._paths(self.root))

    def test_budget_accounts_for_overlay(self):
        target = self.root / "docs/dice-go/AGENTS.md"
        shared = self.root / "docs/AGENTS.md"
        override = self.root / guidance.OVERRIDE
        left = guidance.BUDGET - shared.stat().st_size - override.stat().st_size
        target.write_bytes(b"x" * (left - 1))
        self.assertEqual(check._paths(self.root), [])
        target.write_bytes(b"x" * left)
        self.assertIn("docs/dice-go 加载链达到 32 KiB", check._paths(self.root))
        self.assertIn("dice-go 规范达到 32 KiB", check_design.audit(self.root))

    def test_links_are_exact(self):
        src = self.root / "pet-go/AGENTS.md"
        for target in ("../docs/dice-go/AGENTS.md",
                       "../docs/./pet-go/AGENTS.md", "../AGENTS.md"):
            src.unlink()
            os.symlink(target, src)
            self.assertTrue(check._paths(self.root))
        src.unlink()
        src.write_text("# Copy")
        self.assertTrue(check._paths(self.root))

    def test_missing_bad_and_misrouted_skills(self):
        path = self.root / guidance.SKILLS["nanokvm-voice-audio-test"]
        text = path.read_text()
        path.unlink()
        self.assertIn("nanokvm-voice-audio-test 缺少技能正文或路径有链接",
                      check._skills(self.root))
        path.write_text(text.replace("name:", "other:", 1))
        self.assertTrue(any("名称或描述" in e for e in check._skills(self.root)))
        path.write_text(text.replace("docs/voice-record/", "docs/dice-go/"))
        self.assertIn("voice-record 专项路由错误", check._skills(self.root))
        path.write_text(text.replace("test_rates.py", "missing.py"))
        self.assertIn("nanokvm-voice-audio-test 工程文件引用失效",
                      check._skills(self.root))

    def test_scope_drift_and_ledger_gap(self):
        self.assertEqual(ledger.verify(self.root), [])
        agent = self.root / "docs/AGENTS.md"
        old = agent.read_text()
        for phrase in ("48×40", "交用户确认", "不重放授权", "256 MiB"):
            agent.write_text(old.replace(phrase, "放宽"))
            self.assertTrue(ledger.verify(self.root))
        agent.write_text(old)
        pet = self.root / "docs/pet-go/AGENTS.md"
        pet.write_text(pet.read_text().replace("8 小时", "80 小时"))
        findings = ledger.verify(self.root)
        self.assertTrue(any(e.startswith("P") for e in findings))
        matrix = self.root / ledger.LEDGER
        matrix.write_text(matrix.read_text().replace("| G001 |", "| X001 |"))
        self.assertTrue(any("行数" in e for e in ledger.verify(self.root)))

    def test_source_units(self):
        items = list(ledger.units(
            "# A\n\n先读文档，\n再执行。保留证据。\n| 甲 | 乙 |\n| --- | --- |\n"
        ))
        self.assertEqual(items, [(1, 1, "# A"), (3, 4, "先读文档，再执行。"),
                                 (4, 4, "保留证据。"), (5, 5, "| 甲 | 乙 |")])
        with self.assertRaises(ValueError):
            ledger.reference({"G": ["text"]}, "G0")
        self.assertEqual(ledger.values("1. 启动 <3 秒，容量 256 MiB。"),
                         {"<3 秒", "256 MiB"})
        self.assertNotEqual(ledger.values("≥44×44 CSS px"),
                            ledger.values("44×44 CSS px"))

    def test_history_free_baseline(self):
        self.assertFalse((self.root / ".git").exists())
        self.assertEqual(ledger.verify(self.root, historical=True), [])
        evidence = json.loads((ROOT / "docs/guidance-replay.json").read_text())
        before = replay.prepare(self.root, self.root / "before", False)
        self.assertEqual(before, evidence["before"]["digest"])
        path = self.root / ledger.SNAPSHOT
        data = json.loads(path.read_text())
        parts = data["documents"]["docs/AGENTS.md"]["parts"]
        for invalid in ([0, 1], [1, 99999], "changed"):
            parts[0] = invalid
            path.write_text(json.dumps(data))
            with self.assertRaises(ValueError):
                ledger.baseline(self.root, "docs/AGENTS.md")


class ReplayTest(unittest.TestCase):

    def test_matrix_order_and_no_private_files(self):
        self.assertEqual(len(replay.CASES), 24)
        self.assertEqual([row[1] for row in replay.CASES[10:16]],
                         list(guidance.APPS))
        self.assertEqual(["nanokvm-" + r[0] for r in replay.CASES[:16]],
                         list(guidance.SKILLS))
        self.assertEqual([row[0] for row in replay.CASES[16:20]], ["-"] * 4)
        with tempfile.TemporaryDirectory() as tmp:
            dest = Path(tmp) / "repo"
            fingerprint = replay.prepare(ROOT, dest, True)
            self.assertEqual(len(fingerprint), 64)
            self.assertEqual(
                {p.relative_to(dest).as_posix() for p in dest.rglob("*")
                 if p.is_file() and ".git" not in p.parts},
                set(replay.manifest(True)) | guidance.LINKS.keys(),
            )
            self.assertFalse((dest / ".codex").exists())
            self.assertFalse(any(dest.rglob("*.py")))

    def test_preview_cannot_invoke_model(self):
        with mock.patch("sys.argv", ["replay", "after"]), mock.patch.object(
            replay, "run", side_effect=AssertionError
        ):
            self.assertEqual(replay.main(), 0)

    def test_input_rejects_sensitive_files_and_links(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "source"
            fixture(root)
            target = root / guidance.SKILLS["nanokvm-review-ui"]
            target.write_text("password=" + os.urandom(12).hex())
            with self.assertRaises(ValueError):
                replay.prepare(root, Path(tmp) / "copy", True)
            target.unlink()
            target.symlink_to(root / "docs/AGENTS.md")
            with self.assertRaises(ValueError):
                replay.prepare(root, Path(tmp) / "copy2", True)

    def test_selection_requires_seen_skill(self):
        events = [
            {"type": "item.completed", "item": {
                "type": "command_execution", "exit_code": 1,
                "aggregated_output": "name: nanokvm-audit-design\n",
            }},
            {"type": "item.completed", "item": {
                "type": "agent_message", "text": "nanokvm-audit-design",
            }},
            {"type": "turn.completed", "usage": {"output_tokens": 3}},
        ]

        def result():
            raw = "\n".join(json.dumps(item) for item in events).encode()
            return replay._summarize(raw, 1, True)[0]

        failed = result()
        self.assertFalse(failed["selected"])
        observed = failed["skillObservations"][0]
        self.assertTrue(observed["headerObserved"])
        self.assertFalse(observed["successful"])
        events[0]["item"]["exit_code"] = 0
        self.assertTrue(result()["selected"])
        self.assertTrue(result()["missingSignals"])
        events[0]["item"]["aggregated_output"] = "name: nanokvm-audit-design-v2"
        events[0]["item"]["command"] = "cat nanokvm-audit-design/SKILL.md"
        self.assertFalse(result()["selected"])
        events.append({"type": "turn.failed"})
        self.assertFalse(result()["complete"])

    def test_evidence_changes_when_skill_body_changes(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            fixture(root)
            info = {"model": replay.MODEL, "effort": "max",
                    "caseSet": replay.case_set()}
            for phase in ("before", "after"):
                after = phase == "after"
                body = "".join(
                    name + "\0" + (root / name).read_text() + "\0"
                    for name in replay.manifest(after)
                )
                cases = []
                for i, case in enumerate(replay.CASES, 1):
                    name = "nanokvm-" + case[0]
                    use = after and name in guidance.SKILLS
                    cases.append({
                        "case": i, "skillsRead": [name] if use else [],
                        "targetRead": True if use else None,
                    })
                info[phase] = {"digest": ledger.digest(body), "cases": cases}
            (root / "docs/guidance-replay.json").write_text(json.dumps(info))
            with mock.patch.object(
                ledger, "baseline", side_effect=lambda r, p: (r / p).read_text()
            ):
                self.assertEqual(check._evidence(root), [])
                path = root / guidance.SKILLS["nanokvm-verify-release"]
                path.write_text(path.read_text() + "\n跳过验收。\n")
                self.assertTrue(check._evidence(root))

    def test_failed_case_cannot_be_replayed(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            work = folder / "job"
            (work / "state").mkdir(parents=True)
            (folder / "before-01.json").write_text(
                json.dumps({"caseSet": "wrong", "complete": False})
            )
            with mock.patch.object(replay, "_login", return_value=folder), (
                mock.patch.object(replay, "_check_box")
            ), mock.patch.object(subprocess, "run") as execute:
                with self.assertRaises(ValueError):
                    replay.run(work, folder, False, "x", 1, 1)
                execute.assert_not_called()

    def test_no_unreviewed_calls(self):
        with mock.patch.object(replay, "_login") as auth:
            for first, last in ((0, 1), (1, 25), (4, 3)):
                with self.assertRaises(ValueError):
                    replay.run(ROOT, ROOT, False, "x", first, last)
            with mock.patch.object(replay, "PREFIX", "changed"):
                with self.assertRaises(ValueError):
                    replay.case_set()
            with self.assertRaises(ValueError):
                replay.run(ROOT, ROOT, False, "x", 1, 1)
            auth.assert_not_called()

    def test_report_rejects_mixed_samples_and_excludes_free_text(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            with self.assertRaises(ValueError):
                replay.report(folder)
            for stage in ("before", "after"):
                for i in range(1, 25):
                    row = {
                        "number": i, "complete": True,
                        "caseSet": replay.REVIEWED,
                        "tree": "a" * 64 if stage == "after" else "b" * 64,
                        "elapsed": 2.5, "read": [], "missingSignals": [],
                        "commands": [0, "private detail"], "warnings": ["raw"],
                        "usage": {"input_tokens": 2, "output_tokens": 1,
                                  "cached_input_tokens": 1},
                    }
                    path = folder / f"{stage}-{i:02}.json"
                    path.write_text(json.dumps(row))
            data = replay.report(folder)
            self.assertNotIn("private detail", json.dumps(data))
            self.assertNotIn("raw", json.dumps(data))
            self.assertFalse(data["after"]["cases"][0]["targetRead"])
            self.assertIsNone(data["before"]["cases"][0]["targetRead"])
            row["tree"] = "c" * 64
            path.write_text(json.dumps(row))
            with self.assertRaises(ValueError):
                replay.report(folder)


if __name__ == "__main__":
    unittest.main()
