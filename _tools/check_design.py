"""Offline checks for application designs and their matching instructions.

Run from the repository root. Pass --mermaid with a local browser bundle to
also render every diagram using Playwright in an offline browser context.
"""

from __future__ import annotations

import argparse
import json
from functools import lru_cache
import re
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import unquote, urlsplit

ROOT = Path(__file__).resolve().parents[1]
INTRO = (
    "版本与状态",
    "首次部署依赖",
    "目录速查",
    "功能导航",
    "进度矩阵",
    "使用限制",
)
SECTIONS = (
    "模块职责与信任边界",
    "状态转换与退出语义",
    "业务处理与校验",
    "触屏菜单树",
    "网页界面与菜单",
    "通信边界与请求约束",
    "文件与数据生命周期",
    "系统影响与故障处置",
    "依赖决策与替代方案",
    "部署事务与卸载边界",
    "预算与实测口径",
    "验收范围与证据",
)
STATUS = r"(?:已实现|已验证|开发中|规划中)"
FIELDS = (
    "目标与状态",
    "输入、默认值与输出",
    "实现入口",
    "处理顺序",
    "状态与并发",
    "异常与降级",
    "取舍与验收",
)
HEADING = re.compile(r"^(#{1,6})\s+(.+?)\s*$")
LINK = re.compile(r"(!?)\[([^\]\n]*)\]\(([^()\n]+)\)")
REF = re.compile(r"^\[([^]]+)\]:\s*(\S+)", re.MULTILINE)
USED_REF = re.compile(r"\[([^\]\n]+)\]\[([^\]\n]+)\]")
CODE = re.compile(r"`[^`\n]+`")
RULE = re.compile(r":?-{3,}:?")


@lru_cache(maxsize=4)
def _anchors(path: Path, mtime: int) -> dict:
    """Loads one inert gallery index for all links in a design audit."""
    html = path.read_text(encoding="utf-8")
    items = json.JSONDecoder().raw_decode(html.partition("const data=")[2])[0]
    return {
        k: v["app"] for k, v in items.items() if v.get("img") and v.get("title")
    }


def slug(title: str) -> str:
    """Returns the anchor for the repository's plain Markdown headings."""
    return re.sub(r"[^\w\s-]", "", title).strip().lower().replace(" ", "-")


def outline(source: str) -> list[str]:
    """Reads the ordered list in docs/AGENTS.md, the single canonical copy."""
    sub = source.partition("### 详细设计统一与并集维护")[2].split("\n##", 1)[0]
    match = re.search(r"```text\n(.+?)\n```", sub, re.DOTALL)
    titles = match[1].splitlines() if match else []
    if (
        len(titles) != len(SECTIONS)
        or any(
            not title.startswith(f"{i:02d} ") or not title[3:].strip()
            for i, title in enumerate(titles, 1)
        )
        or len({slug(title[3:]) for title in titles}) != len(titles)
    ):
        raise ValueError("公共规范应包含完整且有序的十二章目录")
    return titles


@dataclass
class Page:
    """A document with fenced code excluded from heading and URL discovery."""

    path: Path
    text: str
    sections: list[str] = field(default_factory=list)
    bodies: list[str] = field(default_factory=lambda: [""])
    anchors: set[str] = field(default_factory=set)
    diagrams: list[tuple[int, str]] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)

    def parse(self) -> None:
        """Checks Markdown structure while collecting the visible outline."""
        level = 0
        first = 0
        inside = None
        block = []
        table = []
        for line_no, line in enumerate(self.text.splitlines() + [""], 1):
            if inside is not None:
                if line.strip() == "```":
                    if inside == "mermaid":
                        self.diagrams.append(
                            (line_no - len(block) - 1, "\n".join(block))
                        )
                        if len(block) < 2 or not re.match(
                            r"^(?:flowchart|graph|sequenceDiagram|stateDiagram(?:-v2)?|classDiagram|erDiagram|mindmap|journey|gantt|timeline)\b",
                            block[0].strip(),
                        ):
                            self.errors.append(
                                f"第 {line_no} 行 Mermaid 缺少类型或正文"
                            )
                    inside = None
                else:
                    block.append(line)
                continue
            if line.startswith("|"):
                table.append(
                    [
                        cell.strip()
                        for cell in re.split(
                            r"(?<!\\)\|", line.strip().strip("|")
                        )
                    ]
                )
            elif table:
                if (
                    len(table) < 3
                    or any(not RULE.fullmatch(c) for c in table[1])
                    or any(len(row) != len(table[0]) for row in table)
                    or not all(table[0])
                ):
                    self.errors.append(
                        f"第 {line_no - len(table)} 行表头、分隔行或列数不符"
                    )
                table = []
            if line.startswith("```"):
                inside = line[3:].strip()
                block = []
                if not inside:
                    self.errors.append(f"第 {line_no} 行围栏缺少语言")
                self.bodies[-1] += line + "\n"
                continue
            match = HEADING.match(line)
            if match:
                depth = len(match[1])
                title = match[2]
                if depth > level + 1:
                    self.errors.append(f"第 {line_no} 行标题跳级")
                level = depth
                if level == 1:
                    first += 1
                elif level == 2:
                    self.sections.append(title)
                    self.bodies.append("")
                key = slug(title)
                if key in self.anchors:
                    self.errors.append(f"第 {line_no} 行标题锚点重复")
                self.anchors.add(key)
                if level <= 2:
                    continue
            self.bodies[-1] += line + "\n"
        if first != 1 or not self.text.startswith("# "):
            self.errors.append("首行须为唯一一级标题")
        if inside is not None:
            self.errors.append("代码围栏未闭合")

    def verify(self, expected: list[str], design: bool) -> None:
        """Checks canonical chapters and the minimum evidence per topic."""
        if self.sections != expected:
            self.errors.append("二级目录与公共规范不同名或不同序")
            return
        for i, body in enumerate(self.bodies[1:], 1):
            lines = [
                s.strip()
                for s in body.splitlines()
                if s.strip() and not s.startswith(("#", "```", "**"))
            ]
            if not lines or all(
                s in ("待补", "待补充", "TODO", "TBD") for s in lines
            ):
                self.errors.append(f"第 {i:02d} 章缺少正文")
            if not design:
                continue
            required = SECTIONS[i - 1]
            if not re.search(r"^\*\*" + STATUS + r"\*\*", body.strip()):
                self.errors.append(f"第 {i:02d} 章缺少范围状态")
            if "### " + required not in body.splitlines():
                self.errors.append("缺少 " + required)
            if re.search(r"^不适用[，。].{4,}", body, re.MULTILINE):
                continue
            if i == 3:
                self._features(body)
            if i in (1, 2, 5, 6, 7, 8, 9, 10, 11, 12) and "\n| " not in body:
                self.errors.append(f"第 {i:02d} 章缺少结构化对照表")
            if i in (1, 2, 3, 5, 10) and "```mermaid" not in body:
                self.errors.append(f"第 {i:02d} 章缺少流程图")
            if (
                i in (4, 5)
                and (
                    "screenshots/"
                    + ("touchscreen" if i == 4 else "web")
                    + "-menus.html#shot-"
                )
                not in body
            ):
                self.errors.append(f"第 {i:02d} 章缺少界面图")
            if i == 4 and "```text" not in body:
                self.errors.append("缺少菜单树")
            if i == 5 and (
                "### 双端操作与时序" not in body or "窄屏" not in body
            ):
                self.errors.append("缺少窄屏或双端操作对照")
            if i == 11 and any(
                x not in body
                for x in (
                    "### 本机与浏览器性能实测",
                    "本机",
                    "模拟环境",
                    "Go |",
                    "Go+ |",
                    "ZIP",
                    "CPU",
                    "RSS",
                    "performance-local.json",
                )
            ):
                self.errors.append("资源预算、样本或分环境测量不完整")
            if i == 12 and (
                "### 复现与验收" not in body or "```sh" not in body
            ):
                self.errors.append("缺少复现命令")
        if design:
            head = self.bodies[0]
            positions = [head.find(f"**{item}**") for item in INTRO]
            if min(positions) < 0 or positions != sorted(positions):
                self.errors.append("首页导读顺序不符")
            for row in (
                "| 环节或条件 | 依赖与首次操作 |",
                "| 用途 | 位置与归属 |",
                "| 章节 | 当前范围 | 状态 |",
            ):
                if row not in head.splitlines():
                    self.errors.append("首页缺少统一表头 " + row)
            for title, body in zip(expected, self.bodies[1:], strict=True):
                label = re.escape(f"[{title}](#{slug(title)})")
                match = re.search(
                    rf"^\| {label} \| [^|\n]+ \| ({STATUS}) \|$",
                    head,
                    re.MULTILINE,
                )
                if not match:
                    self.errors.append("进度矩阵缺少 " + title)
                elif not body.strip().startswith(f"**{match[1]}**"):
                    self.errors.append("进度与章节状态不符 " + title)
            if "screenshots/touchscreen-menus.html#" not in head:
                self.errors.append("缺少离线预览入口")

    def _features(self, body: str) -> None:
        """Checks the seven design decisions for every business subsection."""
        topics = re.split(r"^### (.+)$", body, flags=re.MULTILINE)
        count = 0
        for offset in range(1, len(topics), 2):
            title, detail = topics[offset], topics[offset + 1]
            if title == SECTIONS[2]:
                continue
            count += 1
            rows = detail.strip().splitlines()
            keys = []
            for row in rows[2 : 2 + len(FIELDS)]:
                cells = row.strip("|").split("|", 1)
                if len(cells) != 2 or cells[1].strip() in (
                    "",
                    "待补",
                    "TODO",
                    "TBD",
                ):
                    break
                keys.append(cells[0].strip())
            if (
                not rows
                or rows[0] != "| 设计项 | 本功能约束 |"
                or tuple(keys) != FIELDS
            ):
                self.errors.append("功能设计项缺失或错序 " + title)
        if not count:
            self.errors.append("核心算法缺少独立的业务子节")

    def links(self, root: Path) -> None:
        """Checks repository paths, heading fragments, images and references."""
        source = CODE.sub("", "\n".join(self.bodies))
        defs = {label.casefold(): ref for label, ref in REF.findall(source)}
        refs = LINK.findall(source)
        for title, label in USED_REF.findall(source):
            if label.casefold() not in defs:
                self.errors.append("未定义引用 " + label)
            else:
                refs.append(("", title, defs[label.casefold()]))
        for marker, title, ref in refs:
            addr = urlsplit(ref.strip())
            if addr.scheme in ("https", "http"):
                if marker:
                    self.errors.append("配图应使用本地资源")
                continue
            path = (
                (self.path.parent / unquote(addr.path)).resolve()
                if addr.path
                else self.path
            )
            if (
                addr.scheme
                or not path.is_relative_to(root)
                or not path.exists()
                or (
                    marker
                    and path.suffix.lower()
                    not in (".png", ".webp", ".svg", ".jpg", ".jpeg", ".gif")
                )
            ):
                self.errors.append("本地链接失效 " + ref)
                continue
            if marker and (
                not title.strip()
                or not path.is_file()
                or not path.stat().st_size
            ):
                self.errors.append("图片或替代文字为空 " + ref)
            frag = unquote(addr.fragment)
            if frag and path.suffix == ".md":
                if path == self.path:
                    keys = self.anchors
                else:
                    target = Page(path, path.read_text(encoding="utf-8"))
                    target.parse()
                    keys = target.anchors
                if frag not in keys:
                    self.errors.append("章节链接失效 " + ref)
            if frag and path.suffix == ".html":
                if path.name == "web-menus.html" and not frag.startswith(
                    "shot-"
                ):
                    if (
                        frag
                        not in _anchors(path, path.stat().st_mtime_ns).values()
                    ):
                        self.errors.append("缺少网页图库分类 " + frag)
                    continue
                if frag.startswith("shot-") and path.name in (
                    "web-menus.html",
                    "touchscreen-menus.html",
                ):
                    try:
                        app = _anchors(path, path.stat().st_mtime_ns)[frag[5:]]
                        expected = {
                            "clash-go": "clash",
                            "voice-record": "voice",
                            "dice-go": "dice",
                            "pet-go": "pet",
                            "monitor-go": "monitor",
                            "ai-dashboard": "ai",
                        }
                        if app != expected.get(self.path.parent.name, app):
                            self.errors.append("图库应用不符 " + ref)
                    except (ValueError, KeyError, TypeError):
                        self.errors.append("图库画面失效 " + ref)
                    continue
                html = path.read_text(encoding="utf-8")
                if not re.search(
                    r'(?:id|data-mode)=["\x27]' + re.escape(frag) + r'["\x27]',
                    html,
                ):
                    self.errors.append("页面入口失效 " + ref)


def render(pages: list[Page], bundle: Path, browser: str | None) -> None:
    """Renders every local diagram in offline light and dark browser contexts."""
    from playwright.sync_api import sync_playwright

    with (
        sync_playwright() as tools,
        tools.chromium.launch(executable_path=browser) as chrome,
    ):
        for theme in ("default", "dark"):
            ctx = chrome.new_context(offline=True)
            tab = ctx.new_page()
            tab.add_script_tag(path=bundle)
            tab.evaluate(
                """theme => mermaid.initialize({startOnLoad:false,
                    securityLevel:'strict',theme,htmlLabels:false})""",
                theme,
            )
            number = 0
            for doc in pages:
                for line, code in doc.diagrams:
                    number += 1
                    try:
                        ok = tab.evaluate(
                            """async ([id,source])=>{
                              const result=await mermaid.render(id,source);
                              const svg=new DOMParser().parseFromString(result.svg,'image/svg+xml');
                              return svg.documentElement.localName==='svg' &&
                                svg.querySelectorAll('text,foreignObject').length>0;
                            }""",
                            [f"graph{number}", code],
                        )
                    except (
                        Exception
                    ):  # noqa: BLE001 - do not print generated HTML or local paths
                        ok = False
                    if not ok:
                        doc.errors.append(
                            f"第 {line} 行 Mermaid 渲染失败 ({theme})"
                        )
            ctx.close()


def audit(
    root: Path, bundle: Path | None = None, browser: str | None = None
) -> list[str]:
    """Checks installed layouts and indexed designs, including planned apps."""
    root = root.resolve()
    docs = root / "docs"
    rules = docs / "AGENTS.md"
    overlay = docs / "AGENTS.override.md"
    overhead = overlay.stat().st_size if overlay.is_file() else 0
    try:
        contract = rules.read_text(encoding="utf-8")
        expected = outline(contract)
    except (ValueError, OSError) as exc:
        return [str(exc)]
    errors = []
    pages = []
    # An indexed design may precede a launcher. Also detect an accidentally
    # removed index entry, without promoting a standalone study to an app.
    apps = set(re.findall(r"\]\(([a-z][a-z0-9-]*)/AGENTS\.md\)", contract))
    apps.update(
        path.parent.name
        for path in docs.glob("*/AGENTS.md")
        if re.fullmatch(r"[a-z][a-z0-9-]*", path.parent.name)
    )
    for folder in root.iterdir():
        if (
            not folder.is_dir()
            or folder.name in ("dist", "docs")
            or folder.name.startswith(("_", "."))
        ):
            continue
        if any((folder / name).is_file() for name in ("app.json", "main.py")):
            apps.add(folder.name)
    for app in sorted(apps):
        local = docs / app
        for name in ("AGENTS.md", f"{app}.md"):
            if f"]({app}/{name})" not in contract:
                errors.append(f"{app} 未在公共规范登记 {name}")
        paired = []
        for path in (local / "AGENTS.md", local / f"{app}.md"):
            if not path.is_file():
                errors.append(f"{app} 缺少 {path.name}")
                continue
            agent = path.name == "AGENTS.md"
            if (
                agent
                and rules.stat().st_size + overhead + path.stat().st_size
                >= 32 * 1024
            ):
                errors.append(f"{app} 规范达到 32 KiB")
            page = Page(path, path.read_text(encoding="utf-8"))
            page.parse()
            page.verify(expected, not agent)
            page.links(root)
            pages.append(page)
            if page.sections == expected:
                paired.append(
                    [
                        n
                        for n in re.findall(
                            r"^### (.+)$", page.bodies[3], re.MULTILINE
                        )
                        if n != SECTIONS[2]
                    ]
                )
        if len(paired) == 2 and paired[0] != paired[1]:
            errors.append(f"{app} 核心子功能与规范未同步")
        for file in local.glob("*.md"):
            if (
                file.name not in ("AGENTS.md", f"{app}.md")
                and "详细设计" in file.read_text().partition("\n")[0]
            ):
                errors.append(f"{app} 存在重复详细设计")
    for path in [
        *docs.glob("*.md"),
        *root.glob("README.md"),
        *root.glob("*/README.md"),
    ]:
        page = Page(path, path.read_text(encoding="utf-8"))
        page.parse()
        page.errors.clear()
        page.links(root)
        pages.append(page)
    if bundle:
        render(
            [p for p in pages if p.path.parent.parent == docs], bundle, browser
        )
    for doc in pages:
        errors.extend(
            f"{doc.path.relative_to(root)} {err}" for err in doc.errors
        )
    return errors


def main() -> int:
    """Returns a nonzero status if any design violates the shared contract."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--mermaid", type=Path, help="Local mermaid.min.js")
    parser.add_argument("--browser", help="Local Chromium executable")
    args = parser.parse_args()
    errors = audit(ROOT, args.mermaid, args.browser)
    for issue in errors:
        print(issue)
    if not errors:
        print("应用设计、专属规范和本地引用检查通过。")
        if args.mermaid:
            print("Mermaid 浅色、深色离线渲染检查通过。")
    return int(bool(errors))


if __name__ == "__main__":
    raise SystemExit(main())
