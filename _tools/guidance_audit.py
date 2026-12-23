"""Validate the reviewed NanoKVM migration ledger, including source coverage."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
import re
from typing import Iterator

if __package__:
    from _tools import guidance
else:
    import guidance


BASE = "be52dc524032768861f01be1325c9630faf1c358"
DOCS = dict(zip("GCVDMPA", guidance.TARGETS.values(), strict=True))
LEDGER = "docs/guidance-migration.md"
SNAPSHOT = "docs/guidance-baseline.json"
ADDRESS = re.compile(r"([GCVDMPAH])(\d+)(?:-(\d+))?")
EVIDENCE = frozenset("入口 设计 部署 隐私 依赖 启停 交互 存储 性能 专项".split())
VALUE = re.compile(
    r"[≥≤<>]?\d+(?:[.,]\d+)*(?:%|\s*(?:KiB|MiB|GiB|MB|秒|分钟|小时|"
    r"px|ms|FPS|帧|路|页|次))?"
)


def values(text: str) -> set[str]:
    """Keep version, limit, comparator and unit tokens, not list numbering."""
    return set(VALUE.findall(re.sub(r"^\d+\. ", "", text)))


def units(text: str) -> Iterator[tuple[int, int, str]]:
    """Group wrapped lines into sentences, keeping table and code rows whole."""
    start = 0
    pending = ""
    for i, line in enumerate(text.splitlines() + [""], 1):
        line = line.strip()
        block = line.startswith(("#", "|", "```", "- ", "[", "python3 "))
        block = block or bool(re.match(r"\d{2} ", line))
        if not line or block or re.match(r"\d+\. ", line):
            if pending:
                yield start, i - 1, pending
                pending = ""
            if not line or line.startswith("```") or re.fullmatch(
                r"\|[ :|-]+\|", line
            ):
                continue
            if line.startswith(("#", "|")) or re.match(
                r"(\d{2} |python3 |^\[[^]]+\]:)", line
            ):
                yield i, i, line
                continue
        for part in re.split(r"(?<=[。；])", line):
            if not part:
                continue
            if not pending:
                start = i
            pending += part
            if part.endswith(("。", "；")):
                yield start, i, pending
                pending = ""


def excerpt(text: str) -> str:
    """Give one short locator. The exact wording lives in the baseline."""
    text = re.sub(r"\[([^]]+)\]\([^)]*\)", r"\1", text)
    text = re.sub(r"/home(?:/[\w.-]*)+", "应用持久路径", text)
    plain = text.translate(str.maketrans("", "", "#|`[]<>*"))
    return plain.strip()[:22].strip()


def baseline(root: Path, path: str) -> str:
    """Restore a reviewed document even after replacing the root commit."""
    archive = root / SNAPSHOT
    if path not in DOCS.values() or archive.resolve() != archive:
        raise ValueError("规范基线路径异常")
    data = json.loads(archive.read_text(encoding="utf-8"))
    if data["sourceCommit"] != BASE:
        raise ValueError("规范基线版本不符")
    record = data["documents"][path]
    lines = (root / path).read_text(encoding="utf-8").splitlines(keepends=True)
    parts = []
    for item in record["parts"]:
        if isinstance(item, str):
            parts.append(item)
        elif (isinstance(item, list) and len(item) == 2
              and all(type(n) is int for n in item)
              and 1 <= item[0] <= item[1] <= len(lines)):
            parts.extend(lines[item[0] - 1:item[1]])
        else:
            raise ValueError("基线引用无效")
    text = "".join(parts)
    if digest(text) != record["sha256"]:
        raise ValueError("原始规范摘要不符")
    return text


def reference(lines: dict, targets: str) -> str:
    """Return only the reviewed line spans, never accepting arbitrary paths."""
    result = []
    for target in targets.split(","):
        match = ADDRESS.fullmatch(target)
        if not match:
            raise ValueError("无效目标")
        code, start, end = match.groups()
        a, b = int(start), int(end or start)
        if not 1 <= a <= b <= len(lines[code]):
            raise ValueError("目标越界")
        result.extend(lines[code][a - 1:b])
    return "\n".join(result)


def digest(text: str) -> str:
    """Fingerprint text as UTF-8 for reproducible source and review checks."""
    return hashlib.sha256(text.encode()).hexdigest()


def verify(root: Path, *, historical: bool = False) -> list[str]:
    """Check target spans and optionally each original Git sentence."""
    ledger = (root / LEDGER).read_text(encoding="utf-8")
    texts = {
        k: (root / v).read_text(encoding="utf-8")
        for k, v in {**DOCS, "H": "docs/_guidance.md"}.items()
    }
    lines = {k: v.splitlines() for k, v in texts.items()}
    issues = []
    if BASE not in ledger:
        issues.append("迁移原始提交不匹配")
    for code, path in DOCS.items():
        section = ledger.partition(f"## {code} ")[2].split("\n## ", 1)[0]
        rows = [s for s in section.splitlines() if s.startswith(f"| {code}")]
        meta = re.search(
            r"原文摘要 `([a-f0-9]{64})`。共 (\d+) 项。", section
        )
        if not meta or not rows or int(meta[2]) != len(rows):
            issues.append(f"{path} 原始条款行数不匹配")
            continue
        source = baseline(root, path) if historical else ""
        old = list(units(source))
        if historical and (
            digest(source) != meta[1] or len(old) != len(rows)
        ):
            issues.append(f"{path} 基线不匹配")
            continue
        if historical and code != "G":
            core = re.compile(r"^## 03 .+?(?=^## 04 )", re.M | re.S)
            before = core.findall(source)
            if len(before) != 1 or before != core.findall(texts[code]):
                issues.append(f"{path} 核心业务章与迁移基线不同")
        for i, row in enumerate(rows):
            key = f"{code}{i + 1:03}"
            try:
                fields = row.strip("| ").split(" | ")
                ident, origin, brief, kind, target, evidence, stamp = fields
                fragment = reference(lines, target)
                if not (
                    ident == key and brief and evidence in EVIDENCE
                    and kind in ("保留", "精简", "流程迁移")
                    and re.fullmatch(r"\d+(?:-\d+)?", origin)
                    and all(t[0] in (code, "H") for t in target.split(","))
                    and (code == "G" or target.startswith(code))
                    and digest(fragment)[:16] == stamp
                ):
                    raise ValueError
                if historical:
                    a, b, original = old[i]
                    if (origin != (str(a) if a == b else f"{a}-{b}")
                            or excerpt(original) != brief):
                        raise ValueError
                    if values(original) - values(fragment):
                        issues.append(f"{key} 数值、比较符或单位缺失")
                    if kind == "保留" and not (
                        original in "".join(s.strip()
                                            for s in fragment.splitlines())
                    ):
                        raise ValueError
            except ValueError:
                issues.append(f"{key} 条款来源或目标变动，须复核")
    return issues
