"""Replay synthetic host data separately from CLIProxyAPI and boards."""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import statistics
from pathlib import Path

from _tools import dashboard_evidence as evidence
from _tools import build_ai_dashboard as build

from .contracts import FORMATS, kind
from .features import CASES

ROOT = Path(__file__).resolve().parents[2]
DEST = ROOT / "docs/ai-dashboard/performance-local.json"
ARCHES = ("amd64", "armv7")
FAULTS = ("401", "403", "429", "503", "cut", "eof")
V2_ARM_SHA256 = (
    "ae2ad3f684917eed465f04f8ccc6d5690af7bbcb3871378d829cc2f2000cfcf6"
)


# This run predates multi-model routing. An upgrade must not silently
# reinterpret the old evidence as a measurement of a newly built host.
V3_MANIFEST = "3b4de01d1edfa2fd1ad4105998f2f4e48c44a36e01da6162019137ed6b173d30"
V3_ARM_SHA256 = (
    "14f0995848ed02d5e378ab155a41aa25008824a740d268981ec5b6b50dd32542"
)
# Historical protocol replays only. Never accepted by the ZIP builder.
RECORDED_HOSTS = {
    V3_MANIFEST: V3_ARM_SHA256,
    # Historical desktop session run, before the independent workload tools.
    "741cf133f92914b5ae407be2c9c41b144a4855dfc5014e7bcb1114abf66a78a2": "45dff6b4fa05c053b787a2c6e88a6668810a47db78f69c5e14bf9b290c235b6c",
    # Connection-pool trial, before the shared startup and port changes.
    "179acdafa1999b0d1fdf674f8cb70222d560452cc5c5c03c0700a4562d39f341": "45dff6b4fa05c053b787a2c6e88a6668810a47db78f69c5e14bf9b290c235b6c",
    "a21f74b85c3309cae926aa1b5cfd42f18955f0ac16164a608f047d23459bcc26": "fa2f99a7fe0fba8eb19934fa576da48e0af6790612521d2e4a578927a27a8a0f",
    "96be6302518f13fb110e4f82dfbb5822c144d855b3c1657d3c639483087336a6": "fa2f99a7fe0fba8eb19934fa576da48e0af6790612521d2e4a578927a27a8a0f",
    "58ddb2281ed6b1f29998e59c4bc5a8665b5e93bf50b594f110ec59d3dca709f8": "fa2f99a7fe0fba8eb19934fa576da48e0af6790612521d2e4a578927a27a8a0f",
}


def _check(ok):
    if not ok:
        raise ValueError("invalid or incomplete qualification data")


def _stats(values):
    _check(
        values
        and all(
            type(t) in (int, float) and math.isfinite(t) and t >= 0
            for t in values
        )
    )
    values = sorted(values)
    return [
        round(statistics.median(values), 3),
        values[math.ceil(0.95 * len(values)) - 1],
        values[-1],
    ]


def _matrix(groups, legacy=False):
    seen = set()
    refused = 0
    expected = {(None, None, name) for name in FAULTS}
    if not legacy:
        expected.add((None, None, "402"))
    features = CASES if legacy else (*CASES, "tools-stream", "image-stream")
    for target in (*FORMATS, "xai"):
        for source in ("responses",) if target == "xai" else FORMATS:
            for scenario in (*features, True, False):
                expected.add((source, target, scenario))
    for group in groups:
        source, target = group.get("source"), group.get("target")
        scenario = group.get("fault", group.get("case", group.get("stream")))
        key = (source, target, scenario)
        _check(key in expected and key not in seen and len(group["rows"]) == 30)
        seen.add(key)
        block = scenario == "reference" or (
            legacy and scenario in ("tools", "image") and source != kind(target)
        )
        code = 422 if block else 200
        if source is None:
            code = int(scenario) if scenario.isdecimal() else 502
        for row in group["rows"]:
            _check(not row["issues"] and row["status"] == code)
            _check(row["attempts"] == int(not block))
            if block:
                refused += 1
            elif code == 200 and scenario != "details":
                _check(row["counts"] == [13, 7])
    _check(seen == expected)
    return dict(checked=len(seen) * 30, rejectedBeforeSend=refused)


def _http(rows, legacy=False):
    names = set()
    for src in FORMATS:
        for dst in FORMATS:
            names.update(
                (src + "-" + dst + "-" + mode) for mode in ("plain", "stream")
            )
    names.update(
        (
            "xai-plain",
            "xai-stream",
            "direct4096",
            "direct65536",
            "relay4096",
            "relay65536",
        )
    )
    if not legacy:
        names.update(
            {
                k + "-" + case
                for k in names
                for case in ("image", "tools")
                if k.endswith(("-plain", "-stream"))
            }
        )
    _check(set(rows) == names and all(len(v) == 30 for v in rows.values()))
    result = {"count": sum(map(len, rows.values()))}
    for kind_name in ("plain", "stream"):
        calls = [
            r
            for k, v in rows.items()
            if k.endswith(kind_name) or ("-" + kind_name + "-") in k
            for r in v
        ]
        result[kind_name + "Ms"] = _stats([v[0] for v in calls])
        if kind_name == "stream":
            _check(all(0 <= v[1] <= v[0] for v in calls))
            result["firstMs"] = _stats([v[1] for v in calls])
    for label in ("direct4096", "relay4096", "direct65536", "relay65536"):
        result[label] = _stats([row[0] for row in rows[label]])
    return result


def _resources(run, pin):
    for mode in ("start", "idle", "load"):
        _check(run[mode][0] == {"sha256": pin})
    ready = [r["readyMs"] for r in run["start"][1:]]
    _check(len(ready) == 10)
    result = {"startupMs": _stats(ready)}
    for width in (0, 1, 2, 4):
        trials = [
            r
            for r in run["load" if width else "idle"]
            if r.get("width") == width
        ]
        _check(len(trials) == 3)
        cpu = []
        rss = []
        pss = []
        first = []
        for trial in trials:
            rows = trial["samples"]
            duration = trial["seconds"]
            _check(duration == (60 if width else 600))
            _check(len(rows) == (121 if width else 601))
            _check(all(len(row) == 5 for row in rows))
            _check(
                all(
                    b[0] > a[0] and b[1] >= a[1] for a, b in zip(rows, rows[1:])
                )
            )
            _check(abs(rows[-1][0] - duration * 1000) < 2500)
            cpu.append(100000 * rows[-1][1] / trial["tickHz"] / rows[-1][0])
            rss.extend(row[2] for row in rows)
            pss.extend(row[3] for row in rows)
            first.extend(trial["firstMs"])
        result[str(width)] = dict(
            cpuPct=round(statistics.median(cpu), 3),
            rssPeakKiB=max(rss),
            pssPeakKiB=max(pss),
            firstMs=_stats(first) if width else None,
            completed=len(first),
        )
    return result


def summarize(data: dict) -> dict:
    """Validate workload membership and recompute summary metrics."""
    _check(set(data["runs"]) == set(ARCHES))
    legacy = data.get("schema", 1) == 1
    _check(legacy or data["schema"] in (2, 3))
    if data.get("schema") == 3:
        if data.get("manifest") not in RECORDED_HOSTS:
            _check(data.get("manifest") == build.fingerprint(build.runtime()))
        _check(set(data.get("shortChecks", {})) == set(ARCHES))
    result = {}
    for arch, entry in data["runs"].items():
        pin = entry["core"]["sha256"]
        if arch == "armv7":
            f = ROOT / "ai-dashboard/assets/bin/relay-armv7"
            expected = (
                "e158783472881d865c33822f3a0410385218d82c26c4e4324fb2f9bf67c246e2"
                if legacy
                else V2_ARM_SHA256
                if data["schema"] == 2
                else RECORDED_HOSTS[data["manifest"]]
                if data["manifest"] in RECORDED_HOSTS
                else hashlib.sha256(f.read_bytes()).hexdigest()
            )
            _check(expected == pin)
        result[arch] = dict(
            matrix=_matrix(entry["core"]["groups"], legacy),
            http=_http(entry["http"], legacy),
        )
        if data.get("schema") == 3:
            short = data["shortChecks"][arch]
            evidence.verify_case_timings(short, 1)
            result[arch]["functional"] = dict(
                count=len(short),
                refreshMs={
                    k: v[0] for k, v in short.items() if k.startswith("refresh")
                },
            )
        if data.get("scope") == "protocol":
            _check(not legacy and set(entry) == {"core", "http"})
        else:
            result[arch].update(
                standard=_http(entry["standard"], legacy),
                resources=_resources(entry, pin),
            )
    for width in ("1280", "390"):
        rows = data["browser"][width]
        _check(len(rows) == 30 and all(len(row) == 3 for row in rows))
        result[width] = [_stats(series) for series in zip(*rows, strict=True)]
    return result


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path, default=DEST)
    parser.add_argument("--collect", type=Path)
    parser.add_argument("--protocol-only", action="store_true")
    args = parser.parse_args()
    if not args.collect:
        data = json.loads(args.output.read_bytes())
    else:
        manifest = (args.collect / "manifest").read_text().strip()
        _check(manifest == build.fingerprint(build.runtime()))
        data = {
            "schema": 3,
            "manifest": manifest,
            "runs": {},
            "shortChecks": {},
            "browser": json.loads((args.collect / "browser.json").read_bytes()),
        }
        if args.protocol_only:
            data["scope"] = "protocol"
        for arch in ARCHES:
            folder = args.collect / arch
            data["shortChecks"][arch] = json.loads(
                (folder / "functional.json").read_bytes()
            )
            entry = {
                name: json.loads((folder / (name + ".json")).read_bytes())
                for name in (
                    ("core", "http")
                    if args.protocol_only
                    else ("core", "http", "standard")
                )
            }
            for name in () if args.protocol_only else ("start", "idle", "load"):
                entry[name] = [
                    json.loads(row)
                    for row in (folder / (name + ".jsonl"))
                    .read_bytes()
                    .splitlines()
                ]
            data["runs"][arch] = entry
        summarize(data)
        with args.output.open("x") as f:
            json.dump(data, f, separators=(",", ":"), allow_nan=False)
    print(json.dumps(summarize(data), indent=2))


if __name__ == "__main__":
    main()
