"""Regression coverage for the shared design and evidence contract."""

import json
import re
import statistics
import tempfile
import unittest
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path

from _tools import check_design as check

ROOT = Path(__file__).resolve().parents[2]
DOCS = ROOT / "docs"
RULES = (DOCS / "AGENTS.md").read_text()
EXPECTED = check.outline(RULES)


def _comparison_rows(report: str, heading: str) -> list[list[str]]:
    """Reads the first simple table in the named assessment section."""
    section = report.split(f"\n{heading}\n", 1)[1].split("\n##", 1)[0]
    table = section.split("\n| ", 1)[1].split("\n\n", 1)[0]
    return [
        [field.strip() for field in line.strip("|").split("|")]
        for line in table.splitlines()[2:]
    ]


def _display_score(numerator: int) -> str:
    """Converts unrounded eighths of a point to two decimal places."""
    points = Decimal(numerator) / 8
    return str(points.quantize(Decimal(".01"), rounding=ROUND_HALF_UP))


def _display_percent(value: int, total: int) -> str:
    """Returns a coverage ratio rounded to one decimal place."""
    percent = Decimal(value * 100) / total
    return f"{percent.quantize(Decimal('.1'), rounding=ROUND_HALF_UP)}%"


class DesignTest(unittest.TestCase):
    def test_repository(self):
        self.assertEqual(check.audit(ROOT), [])

    def test_canonical_outline(self):
        with self.assertRaises(ValueError):
            check.outline(RULES.replace(EXPECTED[2], EXPECTED[3]))
        self.assertEqual(
            check.slug("08 系统变更、诊断与异常恢复"),
            "08-系统变更诊断与异常恢复",
        )

    def test_ai_dashboard_review_materials(self):
        """Checks the standalone study and its offline review views."""
        folder = DOCS / "ai-dashboard"
        report = folder / "ai-dashboard-library-evaluation.md"
        page = check.Page(report, report.read_text(encoding="utf-8"))
        page.parse()
        page.links(ROOT)
        self.assertEqual(page.errors, [])
        preview = DOCS / "screenshots" / folder.name / "touchscreen-menus.html"
        html = preview.read_text(encoding="utf-8")
        self.assertIn("default-src 'none'", html)
        self.assertIn("合成数据", html)
        self.assertNotIn("<script", html.lower())
        design = (folder / "ai-dashboard.md").read_text(encoding="utf-8")
        for view in ("touch", "web", "narrow", "settings"):
            with self.subTest(view=view):
                self.assertIn(f'href="#{view}"', html)
                self.assertIn(f"{preview.name}#{view}", design)
                self.assertIn(
                    "#shot-"
                    + ("plate-" if view == "touch" else "")
                    + "ai-"
                    + view,
                    design,
                )

    def test_ai_dashboard_comparison_coverage(self):
        """Verifies project identities, evidence links and matrix membership."""
        path = DOCS / "ai-dashboard" / "ai-dashboard-library-evaluation.md"
        report = path.read_text(encoding="utf-8")
        details = re.findall(
            r"^### (\d\d) (.+)\n([\s\S]*?)(?=^## |\n### |\Z)",
            report,
            re.MULTILINE,
        )
        self.assertEqual([int(n) for n, _, _ in details], list(range(1, 32)))
        links = {}
        projects = set()
        reviews = {}
        for number, name, body in details:
            label = f"{number} {name}"
            links[int(number)] = f"[{label}](#{check.slug(label)})"
            with self.subTest(project=label):
                pin = re.search(
                    r"https://github\.com/([^/]+/[^/]+)/commit/([a-f0-9]{40})",
                    body,
                )
                self.assertIsNotNone(pin)
                projects.add(pin[1].casefold())
                source = f"https://github.com/{pin[1]}/blob/{pin[2]}/"
                self.assertIn(source + "LICENSE", body)
                evidence = body.partition("**源码核查**")[2].split("\n")[0]
                self.assertGreaterEqual(evidence.count(source), 2)
                self.assertIn("**可复用之处**", body)
                self.assertIn("**限制与代价**", body)
                self.assertIn("**适配判断**", body)
                if "**复核表 " in body:
                    review = body.split("**复核表 ", 1)[1]
                    numbers, _, evidence = review.partition("**")
                    reviews[int(number)] = {
                        int(value) for value in numbers.split("、")
                    }
                    cites = evidence.partition("**适配判断**")[0]
                    self.assertIn(source, cites)
        self.assertEqual(set(reviews), {*range(2, 7), *range(8, 26)})
        self.assertEqual(len(projects), len(details))
        tables = re.findall(
            r"^### 表 (\d\d) (.+)\n([\s\S]*?)(?=\n##+ |\Z)",
            report,
            re.MULTILINE,
        )
        self.assertEqual([int(n) for n, _, _ in tables], list(range(1, 17)))
        protocol = [1, 4, *range(7, 26), 31]
        scope = {
            6: [*range(1, 27), 31],
            8: [*range(1, 21), *range(26, 31)],
            10: protocol,
            11: protocol,
            12: [*range(1, 26), 31],
        }
        for number, title, body in tables:
            with self.subTest(matrix=number):
                label = f"表 {number} {title}"
                self.assertIn(f"[{label}](#{check.slug(label)})", report)
                rows = re.findall(r"^\| (\[\d\d [^|]+?) \|", body, re.M)
                expected = [links[i] for i in scope.get(int(number), links)]
                self.assertEqual(rows, expected)
                for line in body.splitlines():
                    if line.startswith("| ["):
                        self.assertNotIn("待核", line)
                for project, reviewed in reviews.items():
                    if int(number) in reviewed:
                        self.assertIn(links[project], rows)

    def test_relaykit_build_evidence(self):
        """Keeps the two upstream snapshots separate from gateway results."""
        folder = DOCS / "ai-dashboard"
        path = folder / "gateway-evaluation.md"
        body = path.read_text(encoding="utf-8")
        heading = "New API RelayKit 独立组件评估"
        link = f"{path.name}#{check.slug(heading)}"
        for name in ("AGENTS.md", "ai-dashboard.md",
                     "ai-dashboard-library-evaluation.md"):
            with self.subTest(name=name):
                self.assertIn(link, (folder / name).read_text(encoding="utf-8"))

        section = body.split("## " + heading + "\n", 1)[1].split("\n## ", 1)[0]
        rows = _comparison_rows(section, "### 独立构建与上游测试")
        versions = (
            ("v0.3.9", "5456425f98d8c64a5caedfd6e1398339c7edbc46",
             163, 1487309, 219),
            ("v1.0.0-rc.53", "0143253591179419b6a1a374ee8e350018dd6c66",
             164, 1506227, 221),
        )
        for row, (tag, pin, files, size, tests) in zip(
            rows, versions, strict=True
        ):
            with self.subTest(tag=tag):
                self.assertIn(tag, row[0])
                self.assertIn(f"/tree/{pin}/relaykit)", row[0])
                self.assertEqual(row[1:4], [
                    str(files), f"{size:,}", f"{size / (1 << 20):.2f}",
                ])
                self.assertEqual(row[4:], ["通过", f"{tests} / {tests}"] * 2)
        hashes = re.findall(
            r"^\| (v0\.3\.9|rc\.53 快照) \| `([a-f0-9]{64})` "
            r"\| `([a-f0-9]{64})` \|$", section, re.M
        )
        self.assertEqual([h[0] for h in hashes], ["v0.3.9", "rc.53 快照"])
        self.assertEqual(len({v for _, *pair in hashes for v in pair}), 4)
        self.assertIn("GOWORK=off", section)
        self.assertIn("CGO_ENABLED=0", section)
        self.assertIn("AGPL-3.0", section)

    def test_relaykit_protocol_paths_and_usage(self):
        """Checks reverse response paths and the known lossy golden case."""
        path = DOCS / "ai-dashboard" / "gateway-evaluation.md"
        report = path.read_text(encoding="utf-8")
        paths = _comparison_rows(report, "### 四种协议的转换路径")
        formats = ["Chat", "Responses", "Messages", "Gemini"]
        self.assertEqual([row[0] for row in paths], formats)
        self.assertIn("| 客户端格式 | " + " | ".join(formats) + " |", report)
        two_step_requests = {
            ("Gemini", "Messages"), ("Messages", "Gemini"),
            ("Gemini", "Responses"),
        }
        two_step_responses = two_step_requests | {
            ("Messages", "Responses"), ("Responses", "Gemini"),
        }
        for client, *cells in paths:
            for target, cell in zip(formats, cells, strict=True):
                with self.subTest(client=client, target=target):
                    if client == target:
                        self.assertEqual(cell, "—")
                        continue
                    request = 1 + ((client, target) in two_step_requests)
                    response = 1 + ((target, client) in two_step_responses)
                    self.assertEqual(cell, f"{request} / {response}")

        evidence = _comparison_rows(report, "### 流式计量为何未通过")
        self.assertEqual([row[1:] for row in evidence], [
            ["4", "0", "未提供"], ["未提供", "2", "未提供"],
            ["4", "2", "6"], ["0", "2", "2"],
        ])
        self.assertIn("golden_test.go#L257-L264", report)
        self.assertIn("stream/claude_to_gemini.golden.json#L43-L60", report)
        self.assertIn(
            "37bec6e3a793c65759bbfab4a75878b45f80e69103f0b7add537e8276ce92d44",
            report,
        )

    def test_ai_dashboard_candidate_scores(self):
        """Recomputes the gateway comparison from individual review points."""
        path = DOCS / "ai-dashboard" / "ai-dashboard-library-evaluation.md"
        report = path.read_text(encoding="utf-8")
        rules = _comparison_rows(report, "### 网关评分规则")
        weights = [int(row[1]) for row in rules]
        self.assertEqual(weights, [15, 15, 15, 15, 10, 10, 10, 5, 5])
        self.assertEqual(sum(weights), 100)
        evidence = _comparison_rows(report, "### 网关分项依据")
        ranking = _comparison_rows(report, "### 网关综合排名")
        reasons = _comparison_rows(report, "### 网关入围与扣分理由")
        projects = _comparison_rows(report, "### 表 01 项目与维护")
        ids = [r[0] for r in projects[6:20]]
        self.assertCountEqual([r[0] for r in evidence], ids)
        self.assertCountEqual([r[0] for r in reasons if r[1]], ids)
        scored = {}
        gaps = {}
        for project, *values, coverage in evidence:
            with self.subTest(project=project):
                points = [cell.strip("`") for cell in values]
                self.assertEqual(len(points), len(weights))
                total = feature = unknown = missing = 0
                for i, (weight, block) in enumerate(
                    zip(weights, points, strict=True)
                ):
                    self.assertRegex(block, r"^[012?]{4}$")
                    score = weight * sum(int(c) for c in block if c != "?")
                    total += score
                    if i < 5:
                        feature += score
                    unknown += block.count("?")
                    missing += weight * block.count("?") * 2
                    for j, mark in enumerate(block, 1):
                        if mark == "?":
                            check_id = f"{rules[i][0]} {j}"
                            gaps.setdefault(check_id, []).append(project[1:3])
                self.assertEqual(coverage, f"{36 - unknown}/36")
                scored[project] = (total, feature, unknown, missing, points)
        actual_gaps = _comparison_rows(report, "### 证据不足的具体范围")
        self.assertCountEqual([r[0] for r in actual_gaps], gaps.keys())
        for key, numbers, count, reason, evidence_needed in actual_gaps:
            self.assertEqual(numbers.split("、"), sorted(gaps[key]))
            self.assertEqual(int(count), len(gaps[key]))
            self.assertTrue(reason and evidence_needed)
        absent = sum(map(len, gaps.values()))
        checks = len(ids) * 36
        self.assertIn(
            f"共 {checks} 个检查点，其中 {checks - absent} 个已有静态判断，"
            f"{absent} 个保留问号",
            report,
        )
        order = sorted(
            ids, key=lambda p: (-scored[p][0], -scored[p][1], scored[p][2], p)
        )
        self.assertEqual([r[1] for r in ranking], order)
        for rank, row in enumerate(ranking, 1):
            total, feature, unknown, missing, _ = scored[row[1]]
            self.assertEqual(row[0], str(rank))
            self.assertEqual(
                row[2:7],
                [
                    _display_score(total),
                    _display_score(feature),
                    _display_percent(feature, 560),
                    _display_percent(36 - unknown, 36),
                    _display_score(total + missing),
                ],
            )
        for heading, index in (
            ("### 表 10 协议入口", 2),
            ("### 表 12 手动与自动切换", 3),
        ):
            for project, *fields in _comparison_rows(report, heading):
                if project not in scored:
                    continue
                levels = {"原生": "2", "条件": "1", "转接": "1"}
                expected = "".join(levels.get(f, "0") for f in fields[:4])
                self.assertEqual(scored[project][4][index], expected, project)

    def test_ai_dashboard_candidate_decisions(self):
        """Checks that every project and every decision has a review outcome."""
        folder = DOCS / "ai-dashboard"
        report = (folder / "ai-dashboard-library-evaluation.md").read_text(
            encoding="utf-8"
        )
        projects = _comparison_rows(report, "### 表 01 项目与维护")
        tools = _comparison_rows(report, "### 专项工具排序")
        self.assertCountEqual(
            [row[2] for row in tools],
            [row[0] for row in projects[:6] + projects[20:]],
        )
        for group, count in (
            ("账号与切换", 6),
            ("可嵌入模型库", 5),
            ("计量与价格", 5),
            ("下游客户端", 1),
        ):
            ranks = [int(r[1]) for r in tools if r[0] == group]
            self.assertEqual(ranks, list(range(1, count + 1)))
        for heading in ("### 版本维护与校验复核", "### 权限和数据边界复核"):
            rows = _comparison_rows(report, heading)
            self.assertEqual(len(rows), 14)
            for row, project in zip(rows, projects[6:20], strict=True):
                self.assertTrue(row[0].startswith(project[0]))
                self.assertIn("](https://", " ".join(row))
        for heading, expected in (
            ("### 六条候选路线", "ABCDEF"),
            ("## 逐项评审清单", "ABCDEFGH"),
        ):
            rows = _comparison_rows(report, heading)
            self.assertEqual([r[0][0] for r in rows], list(expected))
            self.assertTrue(all(all(row) for row in rows))
        gaps = _comparison_rows(report, "### 静态结论与验收缺口")
        self.assertEqual(
            {row[0] for row in gaps},
            {
                "静态已完成",
                "明确不满足",
                "受授权限制",
                "待来源或版本证据",
                "仅实测可判定",
                "等待用户决策",
            },
        )
        design = (folder / "ai-dashboard.md").read_text(encoding="utf-8")
        self.assertIn("当前没有通过部署准入", design)

    def test_ai_dashboard_debian_costs(self):
        """Distinguishes package bytes from the dependency totals."""
        folder = DOCS / "ai-dashboard"
        path = folder / "ai-dashboard-library-evaluation.md"
        report = path.read_text(encoding="utf-8")
        section = report.split("### 系统包依赖测算", 1)[1].split("\n##", 1)[0]
        packages = {}
        for line in section.splitlines():
            if not line.startswith("| ["):
                continue
            name, version, *fields = [
                cell.strip() for cell in line.strip("|").split("|")
            ]
            key = name.split("]")[0][1:]
            self.assertNotIn(key, packages)
            direct, total, size, disk, transfer, installed = [
                int(value.replace(",", "")) for value in fields
            ]
            self.assertLess(direct, total)
            self.assertLess(size, transfer)
            self.assertLess(disk, installed)
            packages[key] = (version, size, disk)
        self.assertEqual(len(packages), 12)
        version, size, disk = packages["python3-httpx"]
        self.assertIn(f"python3-httpx_{version}_all.deb", report)
        self.assertIn(f"下载 {size:,} B，声明安装量 {disk:,} KiB", report)

    def test_ai_dashboard_archive_evidence(self):
        """Cross-checks representative package sizes without any downloads."""
        path = DOCS / "ai-dashboard" / "ai-dashboard-library-evaluation.md"
        report = path.read_text(encoding="utf-8")
        summary = report.split("### 表 03 ", 1)[1].split("\n##", 1)[0]
        audit = report.split("## 发行包核验记录", 1)[1]
        audit = audit.split("\n### 原生", 1)[0]
        libraries = report.split("#### 四份 SDK ", 1)[1].split("\n##", 1)[0]
        sizes = {}
        digests = set()
        proofs = []
        for section, columns, expected in ((audit, 7, 38), (libraries, 6, 20)):
            rows = [s for s in section.splitlines() if s.startswith("| [")]
            self.assertEqual(len(rows), expected)
            for line in rows:
                cells = [c.strip() for c in line.strip("|").split("|")]
                self.assertEqual(len(cells), columns)
                package, size, expanded, count, proof, digest = cells[-6:]
                self.assertIn("](https://", package)
                self.assertRegex(digest, r"^`[a-f0-9]{64}`$")
                self.assertNotIn(digest, digests)
                digests.add(digest)
                proofs.append(proof)
                for value in (size, expanded, count):
                    self.assertGreater(int(value.replace(",", "")), 0)
                if columns == 7:
                    key = cells[0].split(")")[0]
                    sizes.setdefault(key, []).append((size, expanded, proof))
        self.assertEqual(proofs.count("自算"), 2)
        self.assertEqual(len(digests), 58)
        self.assertIn("**58 份样本**，其中 56 份", report)
        self.assertEqual(set(proofs), {"自算", "SHA-256", "SHA-512", "h1"})
        self.assertEqual(len(sizes), 31)
        for line in summary.splitlines():
            if not line.startswith("| ["):
                continue
            cells = [c.strip() for c in line.strip("|").split("|")]
            key = cells[0].split(")")[0]
            self.assertIn((cells[2], cells[3], cells[5]), sizes[key])

    def test_planned_app_without_launcher(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            docs = root / "docs"
            (docs / "study").mkdir(parents=True)
            (docs / "study" / "evaluation.md").write_text("# Report\n")
            rules = docs / "AGENTS.md"
            rules.write_text(RULES + "\n[规范](planned-go/AGENTS.md)\n")
            errors = check.audit(root)
            self.assertIn("planned-go 缺少 planned-go.md", errors)
            self.assertFalse(any("study" in issue for issue in errors))
            planned = docs / "planned-go"
            planned.mkdir()
            (planned / "AGENTS.md").write_text("# App\n")
            (planned / "planned-go.md").write_text("# Plan\n")
            errors = check.audit(root)
            self.assertTrue(
                any("planned-go.md 二级目录" in issue for issue in errors)
            )
            rules.write_text(RULES)
            self.assertIn(
                "planned-go 未在公共规范登记 AGENTS.md", check.audit(root)
            )

    def test_pet_action_catalog_and_review_links(self):
        folder = DOCS / "pet-go"
        design = (folder / "pet-go.md").read_text()
        html = (
            DOCS / "screenshots" / folder.name / "touchscreen-menus.html"
        ).read_text()
        self.assertIn("default-src 'none'", html)
        self.assertIn('id="pet"', html)
        data = html.partition('id="matrix">')[2].partition("</script>")[0]
        catalog = json.loads(data)
        self.assertEqual(len(catalog["species"]), 12)
        self.assertIn("、".join(catalog["species"]), design)
        actions = []
        for group, labels in catalog["groups"].items():
            row = f"| {len(actions) + 1:02d} | {group} | {labels} |"
            self.assertIn(row, design)
            items = labels.split("、")
            self.assertEqual(len(items), 8)
            actions.extend(items)
        self.assertEqual(len(actions), 48)
        self.assertEqual(len(set(actions)), len(actions))
        report = folder / "pet-library-evaluation.md"
        page = check.Page(report, report.read_text())
        page.parse()
        page.links(ROOT)
        self.assertEqual(page.errors, [])

    def test_pet_synthetic_samples(self):
        folder = DOCS / "pet-go"
        design = (folder / "pet-go.md").read_text()
        samples = json.loads((folder / "performance-local.json").read_bytes())
        self.assertEqual(samples["scope"], "sdkSyntheticOnly")
        self.assertEqual(set(samples["touch"]), {"0", "90", "180", "270"})
        self.assertEqual(samples["samples"], 90)
        for angle, cases in samples["touch"].items():
            cells = [angle + "°"]
            for key in ("single", "layers", "dense", "three", "scaled"):
                times = sorted(cases[key]["wallMs"])
                self.assertEqual(len(times), samples["samples"])
                self.assertGreater(min(times), 0)
                median = statistics.median(times)
                cells.append(f"{median:.3f} / {times[85]:.3f}")
            self.assertIn("| " + " | ".join(cells) + " |", design)

    def test_dynamic_app_and_size(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            app = root / "another-app"
            app.mkdir()
            (app / "app.json").write_text("{}")
            doc = root / "docs" / app.name
            doc.mkdir(parents=True)
            (doc.parent / "AGENTS.md").write_text(RULES)
            self.assertIn("another-app 缺少 another-app.md", check.audit(root))
            (doc / "AGENTS.md").write_text("x" * 32768)
            (doc / "old.md").write_text("# Another 详细设计\n")
            errors = check.audit(root)
            self.assertIn("another-app 规范达到 32 KiB", errors)
            self.assertIn("another-app 存在重复详细设计", errors)

    def test_missing_content(self):
        contents = (DOCS / "dice-go/dice-go.md").read_text()
        for old, new, error in [
            (EXPECTED[4], EXPECTED[3], "二级目录"),
            ("**目录速查**", "路径", "首页导读"),
            ("### 设备文件及留存", "##### 设备文件及留存", "标题跳级"),
            ("### 触屏菜单树", "### 首页", "缺少 触屏菜单树"),
            ("```mermaid", "```text", "缺少流程图"),
            ("performance-local.json", "report.json", "分环境测量"),
            ("menus.html#shot-", "menus.html#missing-", "缺少界面图"),
            ("### 双端操作与时序", "### 时序", "双端操作对照"),
        ]:
            with self.subTest(error=error):
                page = check.Page(ROOT, contents.replace(old, new))
                page.parse()
                page.verify(EXPECTED, True)
                self.assertIn(error, "\n".join(page.errors))
        page = check.Page(
            ROOT, "# App\n" + "\n".join("## " + h + "\nTODO" for h in EXPECTED)
        )
        page.parse()
        page.verify(EXPECTED, False)
        self.assertEqual(12, len(page.errors))

    def test_technical_coverage_and_status(self):
        contents = (DOCS / "dice-go/dice-go.md").read_text()
        for bad, issue in [
            (
                contents.replace("| 处理顺序 |", "| 输入、默认值与输出 |", 1),
                "功能设计项缺失或错序",
            ),
            (
                contents.replace("**已实现**", "**开发中**", 1),
                "进度与章节状态不符",
            ),
            (
                contents.replace("用途 | 位置与归属", "说明 | 位置", 1),
                "首页缺少统一表头",
            ),
        ]:
            page = check.Page(ROOT, bad)
            page.parse()
            page.verify(EXPECTED, True)
            self.assertIn(issue, "\n".join(page.errors))

    def test_links_code_and_tables(self):
        page = check.Page(
            DOCS / "AGENTS.md",
            "# Demo\n```text\n## heading\n[example](ignore)\n```\n"
            "## 索引\n[本地](#索引) [错](#无效) ![](no.png) [引用][missing]\n"
            "| 列 | 其他 |\n| --- | --- |\n| 少一列 |\n"
            "```\n",
        )
        page.parse()
        page.links(ROOT)
        self.assertEqual(page.sections, ["索引"])
        self.assertNotIn("ignore", "\n".join(page.errors))
        for problem in (
            "章节链接失效",
            "本地链接失效",
            "未定义引用",
            "列数",
            "语言",
            "未闭合",
        ):
            self.assertIn(problem, "\n".join(page.errors))

    def test_offline_gallery(self):
        html = (DOCS / "screenshots/touchscreen-menus.html").read_text()
        cards, _ = json.JSONDecoder().raw_decode(
            html.partition("const data=")[2]
        )
        self.assertIn("default-src 'none'", html)
        shortcuts = set()
        for folder in ROOT.iterdir():
            if (
                folder.name.startswith(("_", "."))
                or not (folder / "app.json").is_file()
            ):
                continue
            text = (DOCS / folder.name / (folder.name + ".md")).read_text()
            intro = text.partition("\n## ")[0]
            key = intro.partition("touchscreen-menus.html#")[2].partition(")")[
                0
            ]
            self.assertTrue(key)
            self.assertNotIn(key, shortcuts)
            self.assertIn(f'data-mode="{key}"', html)
            shortcuts.add(key)
        self.assertEqual(
            {card["app"] for card in cards.values() if not card.get("plate")},
            shortcuts,
        )
        for view, card in cards.items():
            self.assertTrue(card["img"] and card["title"], view)
            for x, y, w, h, target in card["targets"]:
                self.assertTrue(
                    0 <= x < x + w <= 270 and 0 <= y < y + h <= 240, view
                )
                self.assertIn(target, cards, view)
                self.assertEqual(card["app"], cards[target]["app"], view)

    def test_screenshot_locations_and_pairs(self):
        folder = DOCS / "screenshots"
        self.assertEqual(
            {
                f.relative_to(folder).as_posix()
                for f in folder.rglob("*")
                if f.is_file()
            },
            {
                "touchscreen-menus.html",
                "web-menus.html",
                "pet-go/touchscreen-menus.html",
                "ai-dashboard/touchscreen-menus.html",
            },
        )
        self.assertTrue(
            all(
                path.is_relative_to(folder)
                for path in DOCS.rglob("*-menus.html")
            )
        )
        web = (folder / "web-menus.html").read_text()
        items, _ = json.JSONDecoder().raw_decode(
            web.partition("const data=")[2]
        )
        apps = {
            "ai": "ai-dashboard",
            "pet": "pet-go",
            "dice": "dice-go",
            "monitor": "monitor-go",
            "clash": "clash-go",
            "voice": "voice-record",
        }
        pages = {
            k: (DOCS / app / (app + ".md")).read_text()
            for k, app in apps.items()
        }
        self.assertEqual({r["app"] for r in items.values()}, set(apps))
        pairs = {}
        for key, item in items.items():
            self.assertIn(
                "screenshots/web-menus.html#shot-" + key + ")",
                pages[item["app"]],
                key,
            )
            self.assertTrue(item["pair"] and item["title"] and item["img"], key)
            group = pairs.setdefault((item["app"], item["pair"]), {})
            self.assertNotIn(item["layout"], group, key)
            group[item["layout"]] = item["img"]
        for key, group in pairs.items():
            self.assertEqual(set(group), {"桌面", "窄屏"}, key)
            self.assertNotEqual(group["桌面"], group["窄屏"], key)

    def test_measurement_tables(self):
        """Cross-check published sample sets, without rerunning timed trials."""
        for app in ("clash-go", "voice-record"):
            folder = DOCS / app
            text = (folder / (app + ".md")).read_text()
            samples = json.loads(
                (folder / "performance-local.json").read_bytes()
            )
            self.assertEqual(samples["app"], app)
            self.assertEqual(set(samples["touch"]), {"0", "90", "180", "270"})
            for kind, n in (("touch", 120), ("policy", 30)):
                if kind == "policy" and app == "voice-record":
                    continue
                for key, series in samples[kind].items():
                    values = series["wallMs"]
                    self.assertEqual(n, len(values))
                    self.assertGreater(min(values), 0)
                    median = statistics.median(values)
                    self.assertIn(
                        f"| {key + '°' if kind == 'touch' else key} | {median:.3f}",
                        text,
                    )
            for w in ("1280", "375"):
                group = samples["web"][w]
                self.assertEqual(len(group), 3)
                for timing in ("gateMs", "authorizeMs"):
                    values = [x[timing] for x in group]
                    self.assertIn(
                        f"{statistics.median(values):.2f} / {max(values):.2f}",
                        text,
                    )
        audio = DOCS / "voice-record"
        evidence = json.loads((audio / "performance-audio.json").read_bytes())
        self.assertEqual(len(evidence["samples"]), 3)
        for run in evidence["samples"]:
            self.assertIn(
                f"{run['audioBytes']:,}",
                (audio / "voice-record.md").read_text(),
            )
            self.assertEqual(run["interiorFrames"], 0)
