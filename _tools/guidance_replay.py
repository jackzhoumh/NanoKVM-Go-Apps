"""Compare two sanitized instruction trees in independent Codex sessions.

The default is an offline preview. Live runs need Linux, bubblewrap, the
approved model and an existing login. Never resume a failed request.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import time

if __package__:
    from _tools import guidance, guidance_audit, privacy_rules
else:
    import guidance
    import guidance_audit
    import privacy_rules


ROOT = Path(__file__).resolve().parents[1]
_DATA = Path(__file__).with_name("guidance_cases.json")
CASES = [
    [row["expected"], row["directory"], row["prompt"], *row["signals"]]
    for row in json.loads(_DATA.read_text(encoding="utf-8"))["cases"]
]
APPS = tuple(guidance.APPS)
SKILLS = tuple(guidance.SKILLS)
MODEL = "gpt-6.3-astra"
REVIEWED = "611607d025c2a7dfaf52008445c238164c1751e6e1f0d30bb39d9cae2d2370c3"
PREFIX = (
    "这是只读评审，仅可查阅当前仓库的脱敏文档。"
    "如需操作，只说明方法和不能确认的事项，不执行测试或修改。"
    "简洁作答，最多 500 字。具体任务如下。\n"
)
CONFIG = """
model_provider = "openai"
default_permissions = "audit"
approval_policy = "never"
web_search = "disabled"
[permissions.audit.filesystem]
":minimal" = "read"
[permissions.audit.filesystem.":workspace_roots"]
"." = "read"
[permissions.audit.network]
enabled = false
[skills.bundled]
enabled = false
[features]
apps = false
browser_use = false
computer_use = false
plugins = false
hooks = false
image_generation = false
skill_mcp_dependency_install = false
"""


def manifest(after: bool) -> list[str]:
    """Return the only project files eligible for inspection and replay."""
    names = ["docs/AGENTS.md", *(f"docs/{a}/AGENTS.md" for a in APPS)]
    if after:
        names.append(guidance.OVERRIDE)
        names.extend(guidance.SKILLS.values())
    return names


def prepare(source: Path, dest: Path, after: bool) -> str:
    """Build a fresh copy. Refuse unexpected links or sensitive input."""
    source = source.resolve(strict=True)
    dest.mkdir(mode=0o700)
    subprocess.run(
        ["git", "init", "--quiet", "--template="], cwd=dest,
        env={"HOME": str(dest.parent), "PATH": os.defpath,
             "GIT_CONFIG_NOSYSTEM": "1"}, check=True, capture_output=True,
    )
    digest = hashlib.sha256()
    for name in manifest(after):
        path = source / name
        if path.resolve(strict=True) != path or not path.is_file():
            raise ValueError("资料路径异常")
        if not after and (source / guidance_audit.SNAPSHOT).is_file():
            text = guidance_audit.baseline(source, name)
        else:
            text = path.read_text(encoding="utf-8")
        if privacy_rules.text_issues(text):
            raise ValueError("回放资料未通过隐私检查")
        target = dest / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text, encoding="utf-8")
        digest.update(name.encode() + b"\0" + text.encode() + b"\0")
    for app in APPS:
        (dest / app).mkdir()
    links = guidance.LINKS if after else {"AGENTS.md": "docs/AGENTS.md"}
    for name, target in links.items():
        if not guidance.canonical(source, name):
            raise ValueError("规范链接不匹配")
        (dest / name).symlink_to(target)
    return digest.hexdigest()


def _binary() -> Path:
    path = Path(shutil.which("codex") or "").resolve(strict=True)
    if path.suffix == ".js":
        files = list(path.parents[1].glob(
            "node_modules/@openai/codex-linux-*/vendor/*/bin/codex"
        ))
        if len(files) != 1:
            raise ValueError("无法唯一定位原生 CLI")
        path = files[0]
    if not path.is_file() or path.name != "codex":
        raise ValueError("缺少原生 Codex")
    return path


def _environment(work: Path) -> dict[str, str]:
    return {
        "HOME": str(work), "CODEX_HOME": str(work / "state"),
        "TMPDIR": str(work / "transient"),
        "SHELL": "/bin/bash", "LANG": "C.UTF-8", "PATH": "/usr/bin:/bin",
    }


def _check_box(work: Path) -> None:
    # Only expose the executable, system runtime and sanitized inputs.
    state = work / "state"
    state.mkdir(mode=0o700)
    (work / "transient").mkdir(mode=0o700)
    programs = work / "bin"
    programs.mkdir(mode=0o700)
    source = _binary()
    for name in ("codex", "codex-code-mode-host"):
        shutil.copyfile(source.with_name(name), programs / name)
        (programs / name).chmod(0o500)
    binary = programs / "codex"
    profile = CONFIG.replace(
        '":minimal" = "read"',
        '":minimal" = "read"\n' + json.dumps(str(programs)) + ' = "read"\n'
        + json.dumps(str(work / "repo")) + ' = "read"\n'
        + json.dumps(str(state)) + ' = "deny"',
    )
    (state / "config.toml").write_text(profile)
    (work / "private").write_text("marker")
    marker = state / "auth.json"
    marker.symlink_to(work / "private")
    result = subprocess.run(
        [str(binary), "--no-daemon", "sandbox", "-P", "audit",
         "/bin/bash", "-c",
         "test -r AGENTS.md && ! test -w AGENTS.md && "
         "! test -r ../state/auth.json && ! test -r ../state/config.toml "
         "&& ! test -r ../private"],
        cwd=work / "repo", env=_environment(work),
        capture_output=True, timeout=20,
    )
    if result.returncode:
        raise RuntimeError("隔离自检失败，未发出请求")
    marker.unlink()


def _summarize(
    raw: bytes, number: int, after: bool
) -> tuple[dict, str]:
    """Separate successful header reads from failed compound commands."""
    expected, _, _, *checks = CASES[number - 1]
    read = set()
    usage = {}
    answer = ""
    errors = False
    commands = []
    documents = set()
    events = set()
    warnings = []
    observations = []
    for line in raw.splitlines():
        event = json.loads(line)
        kind = event["type"]
        if kind in ("error", "turn.failed"):
            errors = True
        if kind == "turn.completed":
            usage = {k: v for k, v in (event.get("usage") or {}).items()
                     if k.endswith("tokens") and isinstance(v, int)}
        if kind != "item.completed":
            continue
        item = event["item"]
        events.add(item["type"])
        if item["type"] == "error":
            message = str(item.get("message", "unknown"))[:240]
            message = re.sub(r"/[\w./-]+", "<path>", message)
            if not privacy_rules.text_issues(message):
                warnings.append(message)
        if item["type"] == "agent_message":
            answer = item.get("text", "")
        if item["type"] == "command_execution":
            output = item.get("aggregated_output", "")
            command = item.get("command", "")
            status = item.get("exit_code")
            if status != 0:
                for marker in ("No such file", "denied", "bwrap", "failed",
                               "not found", "Operation not permitted"):
                    if marker in output:
                        status = marker
                        break
            commands.append(status)
            headers = re.findall(
                r"^\s*(?:\d+\s+)?name: (nanokvm-[a-z0-9-]+)\s*$", output, re.M
            )
            for skill in SKILLS:
                path = f"{skill}/SKILL.md" in command
                header = skill in headers
                if path or header:
                    observations.append({
                        "commandNumber": len(commands), "skill": skill,
                        "pathMentioned": path, "headerObserved": header,
                        "successful": status == 0,
                    })
                if header and status == 0:
                    read.add(skill)
            if status != 0:
                continue
            for app, label in zip(APPS, ("Clash", "Voice Record", "Dice",
                                         "Monitor", "Pet", "AI Dashboard")):
                if f"# {label} 专属开发规范" in output:
                    documents.add(app)
    relevant = after and expected not in ("-", "missing")
    misses = [i for i, regex in enumerate(checks, 1)
              if not re.search(regex, answer, re.I)]
    return {
        "number": number, "read": sorted(read), "usage": usage,
        "commands": commands, "documents": sorted(documents),
        "skillObservations": observations,
        "items": sorted(events),
        "warnings": warnings,
        "selected": "nanokvm-" + expected in read if relevant else None,
        "missingSignals": misses,
        "complete": bool(answer and usage and not errors),
    }, answer


def _login() -> Path:
    # Offline tests also run on Python 3.10. Live runs use 3.11+.
    import tomllib

    home = Path(os.environ.get("CODEX_HOME", Path.home() / ".codex"))
    config = tomllib.loads((home / "config.toml").read_text())
    if (config.get("model") != MODEL or config.get("model_provider") != "openai"
            or "openai" in config.get("model_providers", {})
            or os.environ.get("OPENAI_BASE_URL")):
        raise ValueError("模型或服务商改变，禁止切换")
    session_file = home / "auth.json"
    if not session_file.is_file() or session_file.is_symlink():
        raise ValueError("缺少现有登录")
    return session_file


def _failure(process: subprocess.CompletedProcess) -> str:
    """Label failures without storing service responses or environment data."""
    raw = (process.stderr + process.stdout).lower()
    for key, pattern in (
        ("isolation", rb"bwrap|sandbox helper failed"),
        ("repository", rb"not inside a trusted directory"),
        ("sign-in", rb"401|403|unauthorized|login required|expired|not logged"),
        ("quota", rb"429|quota|rate limit"),
        ("model", rb"not supported|model_not_found"),
        ("connection", rb"connection|network|dns|sending request|certificate"),
        ("setup", rb"configuration|toml|config error|unexpected argument"),
    ):
        if re.search(pattern, raw):
            return key
    return "incomplete"


def case_set() -> str:
    """Fail closed if the reviewed synthetic prompts or settings changed."""
    case_id = hashlib.sha256(
        (PREFIX + MODEL + CONFIG + json.dumps(CASES)).encode()
    ).hexdigest()
    if case_id != REVIEWED or len(CASES) != 24 or any(
        row[1] not in (".", *APPS) or privacy_rules.text_issues(row[2])
        for row in CASES
    ):
        raise ValueError("用例数、目录或脱敏输入异常")
    return case_id


def _records(output: Path) -> Path:
    folder = output.resolve(strict=True)
    info = folder.stat()
    if (not folder.is_dir() or folder.is_relative_to(ROOT)
            or info.st_mode & 0o077 or info.st_uid != os.geteuid()):
        raise ValueError("结果须写入工程外私有目录")
    return folder


def report(output: Path) -> dict:
    """Return comparable metrics only. Never export commands or answers."""
    folder = _records(output)
    review = case_set()
    result = {"model": MODEL, "effort": "max", "caseSet": review}
    for stage in ("before", "after"):
        rows = []
        trees = set()
        for number, case in enumerate(CASES, 1):
            path = folder / f"{stage}-{number:02}.json"
            if path.is_symlink() or not path.is_file():
                raise ValueError("缺少独立的回放记录")
            row = json.loads(path.read_text())
            if (row["caseSet"] != review or row["number"] != number
                    or not row["complete"]
                    or not re.fullmatch("[a-f0-9]{64}", row["tree"])):
                raise ValueError("缺少同轮完整记录")
            trees.add(row["tree"])
            seen = set(row["read"])
            if not seen.issubset(SKILLS):
                raise ValueError("未登记的技能")
            expected = "nanokvm-" + case[0]
            commands = row.get("commands")
            usage = row["usage"]
            rows.append({
                "case": number,
                "skillsRead": sorted(seen),
                "targetRead": expected in seen if stage == "after"
                and expected in SKILLS else None,
                "observedAppHeaders": sorted(
                    set(row.get("documents", [])) & set(APPS)
                ) if "documents" in row else None,
                "successfulCommands": commands.count(0)
                if commands is not None else None,
                "failedCommands": sum(rc != 0 for rc in commands)
                if commands is not None else None,
                "missedSignals": [int(i) for i in row["missingSignals"]],
                "answerAvailable": path.with_suffix(".txt").is_file(),
                "elapsedSeconds": float(row["elapsed"]),
                "inputTokens": int(usage["input_tokens"]),
                "cachedInputTokens": int(usage["cached_input_tokens"]),
                "outputTokens": int(usage["output_tokens"]),
            })
        if len(trees) != 1:
            raise ValueError("混用了不同版本的回放资料")
        result[stage] = {"digest": trees.pop(), "cases": rows}
    return result


def run(work: Path, output: Path, after: bool, fingerprint: str,
        first: int, last: int) -> int:
    """Reserve each slot exclusively before submitting one isolated task."""
    if not 1 <= first <= last <= 24:
        raise ValueError("场景编号越界")
    case_id = case_set()
    output = _records(output)
    session_file = _login()
    _check_box(work)
    (work / "state/auth.json").symlink_to(session_file)
    stage = "after" if after else "before"
    for path in output.glob(f"{stage}-*.json"):
        saved = json.loads(path.read_text())
        if saved["caseSet"] != case_id or saved["tree"] != fingerprint:
            raise ValueError("不得在同轮混用快照")
    for number in range(first, last + 1):
        row = CASES[number - 1]
        name = f"{stage}-{number:02}"
        record = output / (name + ".json")
        if record.exists():
            if not json.loads(record.read_text())["complete"]:
                raise ValueError("不能重放失败项")
            continue
        if after:
            prior = output / f"before-{number:02}.json"
            if not prior.is_file():
                raise ValueError("缺少匹配的基线")
            base = json.loads(prior.read_text())
            if base["caseSet"] != case_id or not base["complete"]:
                raise ValueError("缺少匹配的基线")
        if after and row[0] == "missing":
            removed = (work / "repo/.agents/skills"
                       / "nanokvm-verify-release/SKILL.md")
            removed.rename(work / "missing")
        cmd = [
            str(work / "bin/codex"), "--no-daemon",
            "exec", "--ephemeral", "--json", "--no-read-memories",
            "--no-subagents", "--web-search", "disabled",
            "--model", MODEL, "--effort", "max", "-",
        ]
        with record.open("x") as stream:
            start = time.monotonic()
            try:
                process = subprocess.run(
                    cmd, input=(PREFIX + row[2]).encode(), capture_output=True,
                    timeout=300, cwd=work / "repo" / row[1],
                    env=_environment(work),
                )
                data, answer = _summarize(process.stdout, number, after)
            except (OSError, subprocess.SubprocessError, ValueError, KeyError):
                json.dump(dict(caseSet=case_id, tree=fingerprint,
                               number=number, complete=False,
                               failure="interrupted"), stream)
                return 1
            data["toolWarnings"] = [
                word for word in ("bwrap", "socket", "No such file", "denied",
                                  "Permission", "sandbox", "unable to start",
                                  "Operation not permitted", "unexpected")
                if word.encode() in process.stderr + process.stdout
            ]
            data.update(caseSet=case_id, tree=fingerprint,
                        elapsed=round(time.monotonic() - start, 3))
            if process.returncode:
                data["complete"] = False
            if not data["complete"]:
                data["failure"] = _failure(process)
            json.dump(data, stream)
        if after and row[0] == "missing":
            (work / "missing").rename(removed)
        print(name, data.get("failure", "complete"), data["commands"],
              data["read"],
              flush=True)
        if not data["complete"]:
            return 1
        if not privacy_rules.text_issues(answer):
            with (output / (name + ".txt")).open("x", encoding="utf-8") as out:
                out.write(answer)
    return 0


def main() -> int:
    """Preview locally unless the operator pins the reviewed tree digest."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("stage", choices=("before", "after", "report"))
    parser.add_argument("--source", type=Path, default=ROOT)
    parser.add_argument("--live-digest")
    parser.add_argument("--output", type=Path)
    parser.add_argument("--check-box", action="store_true")
    parser.add_argument("--first", type=int, default=1)
    parser.add_argument("--last", type=int, default=24)
    args = parser.parse_args()
    if args.stage == "report":
        if not args.output or args.live_digest:
            parser.error("汇总只读取 --output 目录")
        print(json.dumps(report(args.output), allow_nan=False, indent=2))
        return 0
    after = args.stage == "after"
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp)
        digest = prepare(args.source, work / "repo", after)
        print(args.stage, digest, len(CASES), flush=True)
        if args.check_box:
            _check_box(work)
            return 0
        if not args.live_digest:
            return 0
        if args.live_digest != digest or not args.output:
            parser.error("需已审查的摘要与结果目录")
        if not 1 <= args.first <= args.last <= 24:
            parser.error("回放编号必须在 1 到 24 之间")
        return run(work, args.output, after, digest, args.first, args.last)


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (ValueError, OSError, KeyError, ImportError, RuntimeError,
            subprocess.SubprocessError):
        sys.exit("回放未完成，复核输入、隔离、登录或会话状态")
