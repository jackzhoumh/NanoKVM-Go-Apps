"""Check project-only Codex instructions without sending prompts to a model."""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import re
import subprocess
import tempfile
from typing import Iterator

if __package__:
    from _tools import check_design, guidance, guidance_audit, privacy_rules
    from _tools import guidance_replay
else:
    import check_design
    import guidance
    import guidance_audit
    import guidance_replay
    import privacy_rules


ROOT = Path(__file__).resolve().parents[1]
PATHS = (".", "docs", "_shared", "_tools", "_sdk", "_template") + tuple(
    path for app in guidance.APPS
    for path in (app, f"{app}/tests", f"docs/{app}")
)
HEAD = re.compile(
    r"---\nname: (nanokvm-[a-z0-9-]+)\ndescription: ([^\n]+)\n---\n\n"
)
REF = re.compile(
    r"`((?:_tools|_shared|_sdk|docs|_template|[a-z-]+/tests)/"
    r"[^ `\n]+\.(?:py|md|html|json|gitignore))`"
)


def chain(root: Path, relative: str) -> list[Path]:
    """List the effective entries, preserving repeated symlink targets."""
    result = []
    folder = root
    for part in ("", *Path(relative).parts):
        folder /= part
        for name in ("AGENTS.override.md", "AGENTS.md"):
            path = folder / name
            if path.is_file() and path.stat().st_size:
                result.append(path)
                break
    return result


def _paths(root: Path) -> list[str]:
    errors = []
    allowed = {*guidance.LINKS, *guidance.TARGETS.values(), guidance.OVERRIDE}
    for directory, children, files in os.walk(root):
        children[:] = [
            n for n in children
            if n not in {".git", "out", "dist", ".venv", "node_modules"}
        ]
        for name in ("AGENTS.md", "AGENTS.override.md"):
            if name in files or name in children:
                path = (Path(directory) / name).relative_to(root).as_posix()
                if path not in allowed:
                    errors.append("存在未登记的指令入口")
    for name in guidance.LINKS:
        if not guidance.canonical(root, name):
            errors.append(f"{name} 规范入口与目标不匹配")
    override = root / guidance.OVERRIDE
    if (not override.is_file() or override.is_symlink()
            or override.read_bytes() != "# 沿用根规范\n".encode()):
        errors.append("docs 覆盖声明缺失或改变")
    if errors:
        return errors
    for folder in PATHS:
        parts = Path(folder).parts
        expected = ["AGENTS.md"]
        if parts[:1] == ("docs",):
            expected.append(guidance.OVERRIDE)
        for app in guidance.APPS:
            if parts[:1] == (app,):
                expected.append(f"{app}/AGENTS.md")
            if parts[:2] == ("docs", app):
                expected.append(f"docs/{app}/AGENTS.md")
        actual = chain(root, folder)
        if not (root / folder).is_dir() or actual != [
            root / p for p in expected
        ]:
            errors.append(f"{folder} 加载路径不符")
        if sum(p.stat().st_size for p in actual) >= guidance.BUDGET:
            errors.append(f"{folder} 加载链达到 32 KiB")
    return errors


def _skills(root: Path) -> list[str]:
    errors = []
    shared = (root / "docs/AGENTS.md").read_text()
    guide = (root / "docs/_guidance.md").read_text()
    for skill in (root / ".agents/skills").glob("nanokvm-*"):
        if skill.name not in guidance.SKILLS:
            errors.append("存在未登记的工程技能")
    for name, file in guidance.SKILLS.items():
        slug = name.removeprefix("nanokvm-")
        target = root / file
        if not target.is_file() or target.resolve() != target:
            errors.append(f"{name} 缺少技能正文或路径有链接")
            continue
        text = target.read_text()
        match = HEAD.match(text)
        if (not match or match[1] != name or not match[2].strip()
                or ": " in match[2] or len(name) >= 64):
            errors.append(f"{name} 名称或描述错误")
            continue
        body = text[match.end():]
        page = check_design.Page(target, body)
        page.parse()
        page.links(root)
        if (page.errors or "仅限 NanoKVM-Go-Apps" not in body
                or "docs/AGENTS.md" not in body or len(page.sections) < 2
                or not all(b.strip() for b in page.bodies[1:])
                or "TODO" in body or "TBD" in body
                or privacy_rules.text_issues(text)):
            errors.append(f"{name} 正文、边界、引用或隐私错误")
        if (not re.search(rf"(?<![\w-]){slug}(?![a-z0-9-])", shared)
                or f"[{name}](../{file})" not in guide):
            errors.append(f"{name} 未在公共规范和维护索引同步")
        for app, value in guidance.APPS.items():
            if slug == value and (
                f"docs/{app}/AGENTS.md" not in body
                or f"docs/{app}/{app}.md" not in body
                or not any(f"]({app}/AGENTS.md)" in row and slug in row
                           for row in shared.splitlines())
            ):
                errors.append(f"{app} 专项路由错误")
        for path in REF.findall(body):
            if "<app>" in path:
                continue
            actual = root / path
            if not actual.is_file() or actual.resolve() != actual:
                errors.append(f"{name} 工程文件引用失效")
    return errors


def _git(root: Path) -> list[str]:
    """Check ignore decisions without adding files to the real index."""
    if not (root / ".git").exists():
        return ["工程缺少 Git 元数据，无法验证技能跟踪范围"]
    allowed = {*guidance.LINKS, *guidance.TARGETS.values(),
               *guidance.SKILLS.values(), guidance.OVERRIDE}
    private = {
        ".agents/skills/local/SKILL.md", ".agents/config.toml",
        ".codex/config.toml", ".agents/skills/nanokvm-other/SKILL.md",
        *(str(Path(p).with_name("local.py"))
          for p in guidance.SKILLS.values()),
    }
    result = subprocess.run(
        ["git", "check-ignore", "--no-index", "-z", "--stdin"],
        cwd=root, input="\0".join(sorted(allowed | private)) + "\0",
        text=True, capture_output=True, check=False,
    )
    if (result.returncode != 0
            or set(result.stdout.rstrip("\0").split("\0")) != private):
        return ["工程规范或技能的 Git 忽略范围异常"]
    return []


def _strings(value: object) -> Iterator[str]:
    if isinstance(value, str):
        yield value
    elif isinstance(value, list):
        for item in value:
            yield from _strings(item)
    elif isinstance(value, dict):
        for item in value.values():
            yield from _strings(item)


def _evidence(root: Path) -> list[str]:
    """Check exact evaluated inputs. A new skill revision needs new evidence."""
    record = json.loads((root / "docs/guidance-replay.json").read_text())
    if (record["model"] != guidance_replay.MODEL or record["effort"] != "max"
            or record["caseSet"] != guidance_replay.case_set()):
        return ["回放条件不匹配"]
    errors = []
    for stage in ("before", "after"):
        after = stage == "after"
        fragments = []
        for name in guidance_replay.manifest(after):
            data = ((root / name).read_text() if after
                    else guidance_audit.baseline(root, name))
            fragments.append(name + "\0" + data + "\0")
        if guidance_audit.digest("".join(fragments)) != record[stage]["digest"]:
            errors.append(f"{stage} 资料与回放快照不同，历史结论不可沿用")
        cases = record[stage]["cases"]
        if [row["case"] for row in cases] != list(range(1, 25)):
            errors.append(f"{stage} 回放编号不完整")
            continue
        for row, scenario in zip(cases, guidance_replay.CASES, strict=True):
            target = "nanokvm-" + scenario[0]
            seen = set(row["skillsRead"])
            expected = None
            if after and target in guidance.SKILLS:
                expected = target in seen
            if (seen - guidance.SKILLS.keys() or (not after and seen)
                    or row["targetRead"] is not expected):
                errors.append(f"{stage} 场景 {row['case']} 读取记录不一致")
    return errors


def cli_audit(root: Path) -> list[str]:
    """Inspect full local CLI input, never printing or persisting the prompt."""
    errors = []
    with tempfile.TemporaryDirectory() as scratch:
        isolated = Path(scratch)
        external = isolated / "unrelated"
        external.mkdir()
        (external / ".git").mkdir()
        env = {
            "HOME": scratch, "CODEX_HOME": scratch, "LANG": "C.UTF-8",
            "PATH": os.environ["PATH"], "TMPDIR": scratch,
        }
        for folder in (*PATHS, None):
            cwd = root / folder if folder else external
            raw = subprocess.run(
                ["codex", "debug", "prompt-input"], cwd=cwd, env=env,
                capture_output=True, check=True, timeout=30,
            )
            body = "\n".join(_strings(json.loads(raw.stdout)))
            entries = chain(root, folder) if folder else []
            names = {p.resolve() for p in entries}
            for path in (*guidance.TARGETS.values(), guidance.OVERRIDE):
                doc = root / path
                text = doc.read_text().strip()
                count = int(doc in names)
                if (body.count(text) != count
                        or body.count(text.splitlines()[0]) != count):
                    errors.append(f"{folder or '外部'} 指令重复、缺失或截断 {path}")
            for name in guidance.SKILLS:
                if body.count(f"{name}/SKILL.md") != int(bool(folder)):
                    errors.append(f"{folder or '外部'} 技能发现异常 {name}")
    return errors


def audit(root: Path, *, historical: bool = False) -> list[str]:
    """Check links before reading any guarded project guidance file."""
    root = root.resolve(strict=True)
    errors = _paths(root)
    if errors:
        return errors
    errors.extend(_skills(root))
    errors.extend(_git(root))
    errors.extend(guidance_audit.verify(root, historical=historical))
    return errors


def main() -> int:
    """Run structural checks and optional CLI and baseline checks."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--baseline", action="store_true")
    parser.add_argument("--cli", action="store_true")
    parser.add_argument("--evidence", action="store_true")
    args = parser.parse_args()
    try:
        errors = audit(ROOT, historical=args.baseline)
        if not errors and args.cli:
            errors.extend(cli_audit(ROOT))
        if not errors and args.evidence:
            errors.extend(_evidence(ROOT))
    except (OSError, KeyError, RuntimeError, ValueError,
            subprocess.SubprocessError):
        print("检查未完成，核实规范、基线差异、CLI 和目录权限。")
        return 2
    if errors:
        for message in errors[:24]:
            print(message)
        print(f"发现 {len(errors)} 项问题。")
        return 1
    sizes = [sum(p.stat().st_size for p in chain(ROOT, f)) for f in PATHS]
    print(f"{len(PATHS)} 条路径，最长 {max(sizes)} B，"
          f"{len(guidance.SKILLS)} 项技能与迁移对照检查通过。")
    if args.cli:
        print("已核对本机 CLI 实际指令、技能及外部工程隔离。")
    if args.baseline:
        print("已按摘要核对原始规范全文。")
    if args.evidence:
        print("已核对两轮回放的资料摘要、用例及读取记录。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
