"""Storage comparison invariants. Extra codecs are only needed for a rerun."""

import json
import statistics
import unittest
from pathlib import Path

import storage_benchmark as bench

DOCS = Path(__file__).resolve().parents[2] / "docs" / "monitor-go"


class StorageBenchmarkTest(unittest.TestCase):
    def test_workloads(self):
        for profile, samples, processes in (
            ("default", 180, 0),
            ("mixed", 900, 3300),
        ):
            chunks = list(bench.batches(bench.observations(profile, 60)))
            self.assertEqual(len(chunks), 12)
            rows = [r for batch in chunks for r in batch]
            series = [r for r in rows if r["kind"] == "sample"]
            self.assertEqual(len(series), samples)
            self.assertTrue(all(len(r["metrics"]) == 48 for r in series))
            self.assertTrue(
                any(v is None for v in series[0]["metrics"].values())
            )
            self.assertTrue(
                any(v and v > 2**53 for v in series[0]["metrics"].values())
            )
            self.assertEqual(
                sum(len(r.get("rows", [])) for r in rows), processes
            )

    def test_raw_and_medians(self):
        report = json.loads((DOCS / "storage-benchmark.json").read_bytes())
        html = (DOCS / "storage-benchmark.html").read_text()
        data = html.split('id="results">', 1)[1].split("</script>", 1)[0]
        published = json.loads(data)
        self.assertEqual(set(report["cases"]), set(bench.SCENARIOS))
        self.assertEqual(report["rounds"], 5)
        self.assertEqual(report["seconds"], 600)
        self.assertEqual(report["sampleFields"], 48)
        for profile, case in report["cases"].items():
            mixed = profile == "mixed"
            self.assertEqual(
                case["expected"]["counts"]["sample"], 9000 if mixed else 1800
            )
            self.assertEqual(
                case["expected"]["processes"], 33000 if mixed else 0
            )
            self.assertEqual(case["hits"], 300 if mixed else 60)
            self.assertEqual(set(published[profile]), set(bench.METHODS))
            for method in bench.METHODS:
                rows = [
                    r for r in case["measurements"] if r["method"] == method
                ]
                self.assertEqual([r["round"] for r in rows], list(range(1, 6)))
                for row in rows:
                    self.assertGreater(row["bytes"], 0)
                    self.assertGreater(row["wallMs"], 0)
                    self.assertGreater(row["scanMs"], 0)
                    self.assertGreater(row["windowMs"], 0)
                    self.assertGreaterEqual(row["peakKiB"], row["writePeakKiB"])
                    if method in bench.DIRECT:
                        self.assertEqual(row["commits"], 120)
                        self.assertGreaterEqual(row["maxMs"], row["p95Ms"])
                self.assertEqual(
                    published[profile][method],
                    {
                        k: statistics.median(r[k] for r in rows)
                        for k in rows[0]
                        if k not in ("method", "round")
                    },
                )

    @unittest.skipUnless(
        bench.records.orjson, "orjson is a benchmark dependency"
    )
    def test_flat_round_trip(self):
        for r in bench.observations("mixed", 60):
            row = bench.wide(r, False)
            restored = bench.unflatten(row, expanded=True)
            self.assertEqual(r, restored)
            self.assertEqual(bench.digest([r]), bench.digest([restored]))
        self.assertEqual(len(bench.METRICS), 48)
