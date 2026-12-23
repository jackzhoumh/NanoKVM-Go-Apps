"""Cross-check documented menus, screenshots and saved measurement series."""

import base64
import io
import json
import re
import statistics
import unittest
from collections import Counter
from pathlib import Path

import preview
import profile_local
from PIL import Image

from _tools import dice_report
from _tools.check_design import slug

DOCS = Path(__file__).resolve().parents[2] / "docs"
APP = DOCS / "dice-go"
DESIGN = (APP / "dice-go.md").read_text(encoding="utf-8")


class DesignTest(unittest.TestCase):
    """Runs on local fixtures, without browser, network or device operations."""

    def test_documents(self):
        headings = re.compile("^## .+$", re.MULTILINE)
        self.assertEqual(
            headings.findall(DESIGN),
            headings.findall((APP / "AGENTS.md").read_text(encoding="utf-8")),
        )
        for link in re.findall(r"\]\(([^)]*)\)", DESIGN):
            path, _, section = link.partition("#")
            if "://" in path:
                continue
            if path:
                self.assertTrue((APP / path).is_file(), path)
            elif section:
                self.assertIn(
                    section,
                    [
                        slug(h)
                        for h in re.findall(
                            r"^#{2,4} (.+)$", DESIGN, re.MULTILINE
                        )
                    ],
                )
        from _tools import gallery

        references = re.findall(
            r"\.\./screenshots/((?:touchscreen|web)-menus\.html)#shot-([\w-]+)",
            DESIGN,
        )
        self.assertGreaterEqual(len(set(references)), 49)
        for view in ("touchscreen-menus.html", "web-menus.html"):
            cards = gallery.read(gallery.DOCS / view)[1]
            for _, key in (row for row in references if row[0] == view):
                self.assertEqual(cards[key]["app"], "dice")
                with Image.open(
                    io.BytesIO(base64.b64decode(cards[key]["img"]))
                ) as img:
                    self.assertFalse(
                        set(img.info)
                        & {"exif", "timestamp", "icc_profile", "comment"}
                    )
                    img.verify()

    def test_offline_links_and_framebuffer(self):
        before, all_cards, after = preview.read_menu(
            DOCS / "screenshots/touchscreen-menus.html"
        )
        self.assertIn('data-mode="dice"', before)
        self.assertIn("default-src 'none'", before)
        self.assertIn("dice:'Dice'", after)
        # Other applications can add pages independently of Dice.
        counts = Counter(x["app"] for x in all_cards.values())
        self.assertEqual(counts["dice"], 75)
        self.assertGreaterEqual(counts["clash"], 35)
        self.assertGreaterEqual(counts["voice"], 25)
        for item in all_cards.values():
            for x, y, w, h, dest in item["targets"]:
                self.assertIn(dest, all_cards)
                self.assertEqual(item["app"], all_cards[dest]["app"])
                if item["app"] == "dice":
                    self.assertTrue(
                        40 <= x < x + w <= 230 and 0 <= y < y + h <= 240
                    )
        actual = preview.cards()
        self.assertEqual(len(actual), 75)
        for key in ("dice-removed", "dice-purging"):
            self.assertIn("处理中", actual[key]["labels"])
            self.assertEqual(actual[key]["targets"], [])
        # Three dependency screens add two independent startup actions.
        for key in ("dice-setup", "dice-blocked", "dice-ready"):
            self.assertIn("强制复检", actual[key]["labels"])
            self.assertIn("检查结果", actual[key]["labels"])
            row = [b for b in actual[key]["targets"] if b[1] == 108]
            self.assertEqual(len(row), 2)
            self.assertLessEqual(row[0][0] + row[0][2], row[1][0])
        self.assertEqual(sum(len(c["targets"]) for c in actual.values()), 223)
        for key, frame in actual.items():
            with self.subTest(key=key):
                expected = all_cards[key].copy()
                with Image.open(
                    io.BytesIO(base64.b64decode(expected.pop("img")))
                ) as old:
                    self.assertEqual(old.size, (270, 240))
                    with Image.open(
                        io.BytesIO(base64.b64decode(frame.pop("img")))
                    ) as new:
                        self.assertEqual(new.tobytes(), old.tobytes())
                self.assertEqual(frame, expected)

    def test_local_samples(self):
        result = json.loads((APP / "performance-local.json").read_bytes())
        self.assertEqual(set(result["rolls"]), set(profile_local.CASES))
        self.assertEqual(len(result["cold"]), 5)
        for batches in result["rolls"].values():
            self.assertEqual(len(batches), 3)
            for field in ("ipcMs", "sampleMs", "writeMs", "replyBytes"):
                values = [v for batch in batches for v in batch[field]]
                self.assertEqual(len(values), 300)
                self.assertGreater(min(values), 0)
            series = [v for batch in batches for v in batch["ipcMs"]]
            self.assertIn(f"{statistics.median(series):.3f}", DESIGN)
        for case in profile_local.PROBES:
            results = result["probability"][case]
            self.assertEqual(len(results), 5)
            self.assertTrue(
                all(
                    x["status"]
                    in {"refused", "ok", "memoryLimit", "timeout", "childExit"}
                    for x in results
                )
            )
        self.assertEqual(len(result["touch"]), 16)
        self.assertTrue(
            all(len(v["ms"]) == 160 for v in result["touch"].values())
        )
        for row in result["history"]:
            self.assertEqual(len(row["pagesMs"]) * 10, row["records"])
            self.assertGreaterEqual(row["allocatedBytes"], row["databaseBytes"])

    def test_device_evidence_by_archive_and_stage(self):
        raw = json.loads((APP / "performance-device.json").read_bytes())
        runs = raw["runs"]
        for row in runs:
            self.assertIn(row["archive"]["sha256"], DESIGN)
            self.assertEqual(row["summary"], dice_report.summarize(row))
            self.assertFalse({"privateComparison", "target"} & row.keys())
        isolated = next(
            r for r in runs if r["stage"] == "isolated" and r["complete"]
        )
        for row in isolated["summary"]["rolls"].values():
            self.assertEqual(row["ipcMs"]["count"], 300)
            self.assertIn(f"{row['ipcMs']['p50']:.3f}", DESIGN)
        soak = next(r for r in runs if r["stage"] == "soak")
        summary = soak["summary"]
        self.assertEqual(summary["durationSec"], 1800)
        self.assertEqual(len(soak["samples"]), 361)
        attempts = [
            sec * 1000 + delay
            for sec, status, _, delay in soak["roll"]
            if status != "skipped"
        ]
        self.assertTrue(
            all(b - a >= 999.999 for a, b in zip(attempts, attempts[1:]))
        )
        self.assertEqual(summary["roll"]["sent"], len(attempts))
        audit = next(r["historyAudit"] for r in runs if "historyAudit" in r)
        self.assertEqual(audit["unique"], audit["records"])
        self.assertTrue(audit["integrity"])
        self.assertEqual(audit["mismatches"], 0)
        self.assertEqual(audit["deviceSuffix"], len(attempts) + 1)
        self.assertIn(f"{audit['records']:,}", DESIGN)
        self.assertIn(f"{summary['roll']['elapsedMs']['p95']:.3f}", DESIGN)
        final = runs[-1]
        self.assertEqual(final["retention"]["records"], audit["records"])
        for key in ("retentionVerified", "softwareRemoved", "systemComparison"):
            self.assertTrue(final["summary"][key])
        self.assertTrue(
            any(
                "dice-go-check.service"
                in row["summary"].get("remainingUnits", [])
                for row in runs
            )
        )

    def test_browser_samples(self):
        raw = json.loads((APP / "performance-web.json").read_bytes())
        for view, size in (("desktop", [1280, 890]), ("mobile", [375, 812])):
            state = raw[view]
            self.assertEqual(state["viewport"], size)
            self.assertEqual(len(state["load"]), 3)
            self.assertEqual(len(state["graphics"]), 10)
            for key, batch in state["graphics"].items():
                self.assertEqual(len(batch), 3)
                for sample in batch:
                    self.assertEqual(
                        sample["status"],
                        "fallback" if key == "3d-21" else "matched",
                    )
                    if sample["status"] == "matched":
                        self.assertTrue(sample["rafGapsMs"])
            for field, n in [
                ("deviceToWebMs", 10),
                ("webToDeviceMs", 10),
                ("conflictMs", 3),
            ]:
                self.assertEqual(len(state[field]), n)
