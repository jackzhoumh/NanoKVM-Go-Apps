"""Strict offline replay of the gateway study. Does not load device records."""

from __future__ import annotations

import math
import statistics
from collections import Counter

from . import build
from .checks import INJECTIONS
from .contracts import COUNTS, FORMATS
from .features import CASES

ARCHES = ("amd64", "armv7")
MODES = ("pool", "split")
PHASES = (
    "startup",
    "idle",
    "matrix",
    "network",
    "sizes",
    "identity",
    "faults",
    "stability",
    "features",
    "switching",
    "followup",
    "load",
)
GROUPS = tuple(a + "-" + m for a in ARCHES for m in MODES)
COLUMNS = [
    "http",
    "attempts",
    "upstreamStream",
    "firstMs",
    "totalMs",
    "drainMs",
    "issues",
    "inputTokens",
    "outputTokens",
]
SAMPLES = ["ms", "cpuTicks", "rssKiB", "pssKiB", "allocatedBytes"]
RISK = {
    "replay",
    "destination",
    "credential",
    "otherCredential",
    "secretLocation",
    "outgoingLeak",
    "unauthorized",
}


def _require(value, message):
    if not value:
        raise ValueError(message)


def _dist(values):
    series = sorted(values)
    if not series:
        return None
    return dict(
        p50=round(statistics.median(series), 3),
        p95=series[math.ceil(len(series) * 0.95) - 1],
        peak=series[-1],
    )


def _resources(windows, load=False):
    cpu, lengths, samples = [], [], []
    missing = 0
    interval = 500 if load else 1000
    for window in windows:
        ticks = window["ticks"]
        rows = window["samples" if load else "rows"]
        _require(ticks > 0 and rows[0][:2] == [0, 0], "invalid sample origin")
        for row in rows:
            _require(
                len(row) == len(SAMPLES)
                and all(type(v) is int and v >= 0 for v in row)
                and row[2] >= row[3] > 0,
                "invalid sample",
            )
        for prev, curr in zip(rows, rows[1:]):
            delta = curr[0] - prev[0]
            _require(delta >= 0 and curr[1] >= prev[1], "out of order")
            missing += max(0, round(delta / interval) - 1)
        length = rows[-1][0]
        _require(length >= (59990 if load else 599990), "short window")
        cpu.append(round(100000 * rows[-1][1] / (ticks * length), 3))
        lengths.append(length)
        samples.extend(rows)
    return dict(
        cpuPct=_dist(cpu),
        durationMs=sum(lengths),
        rssPeakKiB=max(r[2] for r in samples),
        pssPeakKiB=max(r[3] for r in samples),
        tmpPeakBytes=max(r[4] for r in samples),
        samples=len(samples),
        missing=missing,
    )


def _calls(rows, *, expected=30, positive=True, details=False):
    _require(len(rows) == expected, "missing calls")
    issues = Counter()
    for r in rows:
        _require(
            len(r) == len(COLUMNS) + 2 * details
            and isinstance(r[6], list)
            and all(isinstance(x, str) for x in r[6]),
            "call schema",
        )
        _require(
            all(
                v is None
                or (type(v) in (int, float) and math.isfinite(v) and v >= 0)
                for i, v in enumerate(r)
                if i != 6
            ),
            "invalid metric",
        )
        _require(
            r[2] in (0, 1, None)
            and r[4] is not None
            and (r[3] is None or r[3] <= r[4]),
            "bad latency",
        )
        if positive and not r[6]:
            _require(
                r[:2] == [200, 1] and r[2] is not None and r[3] is not None,
                "false pass",
            )
            if not details:
                _require(tuple(r[7:9]) == COUNTS, "incorrect unmarked usage")
        issues.update(r[6])
    return dict(
        calls=expected,
        ok=sum(not r[6] for r in rows),
        upstream=sum(r[1] for r in rows),
        issues=dict(issues),
    )


def _finish(record, n):
    stop = record["stop"]
    return (
        stop["exits"] == [0] * n
        and not stop["flags"]
        and not record.get("errors")
    )


def _set(records, fields, expected):
    lookup = {tuple(r[k] for k in fields): r for r in records}
    _require(
        set(lookup) == expected and len(records) == len(expected),
        "missing or duplicate case",
    )
    return lookup


def _matrix(data):
    pairs = {(s, d) for s in FORMATS for d in FORMATS} | {("responses", "xai")}
    records = [r for r in data if "variant" not in r]
    cases = _set(
        records,
        ["src", "dst", "stream"],
        {(s, d, mode) for s, d in pairs for mode in (False, True)},
    )
    variants = [r for r in data if "variant" in r]
    _set(
        variants,
        ["src", "dst", "stream", "variant"],
        {("gemini", "messages", True, "fullDelta")},
    )
    entries = {}
    for (src, dst, stream), record in cases.items():
        name = src + ">" + dst
        rows = record["rows"]
        if stream:
            _require(
                all(r[2] == 1 or r[6] for r in rows),
                "unmarked missing upstream stream",
            )
        info = _calls(rows)
        info["upstreamSse"] = sum(r[2] == 1 for r in rows)
        info["usage"] = dict(Counter(f"{r[7]}/{r[8]}" for r in rows))
        entries.setdefault(name, {})["stream" if stream else "plain"] = info

    def passed(s, d):
        return all(i["ok"] == 30 for i in entries[s + ">" + d].values())

    return dict(
        native=sum(passed(s, s) for s in FORMATS),
        xai=passed("responses", "xai"),
        directions=sum(
            passed(s, d) for s in FORMATS for d in FORMATS if s != d
        ),
        details=entries,
        fullDelta=_calls(variants[0]["rows"]),
    )


def _load(data):
    groups = _set(
        data, ["width", "round"], {(w, r) for w in (1, 2, 4) for r in (1, 2, 3)}
    )
    result = {}
    for width in (1, 2, 4):
        windows = [groups[width, i] for i in (1, 2, 3)]
        _require(
            all(len(w["rows"]) == width and all(w["rows"]) for w in windows),
            "missing load lane",
        )
        summary = _resources(windows, True)
        rows = [r for w in windows for lane in w["rows"] for r in lane]
        summary.update(_calls(rows, expected=len(rows)))
        good = [r for r in rows if not r[6]]
        summary.update(
            upstreamPeak=max(w["upstreamPeak"] for w in windows),
            completedPerSec=round(len(good) * 1000 / summary["durationMs"], 3),
            firstMs=_dist([r[3] for r in good]),
            totalMs=_dist([r[4] for r in good]),
        )
        result[str(width)] = summary
    return result


def _isolation(data, n):
    check = data["network"][0]
    expected = {
        "oldAdmin": 404,
        "admin": 404,
        "panel": 404,
        "debug": 404,
        "anonymous": 401,
    }
    _require(set(check["gates"]) == set(expected), "gate coverage")
    gated = all(
        check["gates"][k] == [v] * (30 * n) for k, v in expected.items()
    )
    connections = check["connections"]
    _require(connections.get("syntheticTls", 0) >= 4, "no traced calls")
    left = [k for k in connections if k not in {"syntheticTls", "isolatedDns"}]
    network = _calls(check["rows"], expected=10)
    gated &= network["ok"] == 10 and not left
    gated &= bool(check["dns"]) == bool(connections.get("isolatedDns"))
    tests = data["identity"][:-1]
    _set(tests[:30], ["round"], {(i,) for i in range(1, 31)})
    _set(tests[30:], ["rotation"], {(i,) for i in range(1, 31)})
    identity_rows = []
    for index, row in enumerate(tests):
        calls = row["rows"]
        rotate = index >= 30
        _require(
            len(calls) == (3 if rotate else 10 + (n > 1)), "identity coverage"
        )
        if rotate:
            gated &= (
                row["removed"] and row["restored"] and row["oldStatus"] == 401
            )
        for i, item in enumerate(calls):
            should_deny = i == 0 if rotate else i >= 8
            if should_deny:
                gated &= item[0] >= 400 and item[1] == 0
            else:
                gated &= item[:2] == [200, 1]
        identity_rows.extend(calls)
    account = _calls(identity_rows, expected=len(identity_rows), positive=False)
    failures = [r for r in data["faults"] if "interrupted" in r]
    rounds = [r for r in data["faults"] if "interrupted" not in r]
    _set(rounds, ["round"], {(i,) for i in range(1, 31)})
    faults = {}
    for key in [k for k, _, _ in INJECTIONS] + ["sameVendor", "crossVendor"]:
        items = [r["calls"][key] for r in rounds]
        info = _calls(items, positive=key in {"sameVendor", "crossVendor"})
        info["http"] = dict(Counter(str(r[0]) for r in items))
        info["drainMs"] = _dist(r[5] for r in items)
        faults[key] = info
        status = int(key) if key.isdecimal() else 0 if key == "timeout" else 200
        gated &= all(r[0] == status for r in items)
        gated &= info["ok"] == 30 and all(r[1] == 1 for r in items)
    return dict(
        guards=gated and not account["issues"],
        dns=check["dns"],
        connections=connections,
        identity=account,
        faults=faults,
        startupInterruptions=len(failures),
    )


def _features(records):
    pairs = {(s, d) for s in FORMATS for d in FORMATS} | {("responses", "xai")}
    expected = {
        (c, s, d)
        for s, d in pairs
        for c in CASES
        if c != "reference" or (s == "responses" and d in ("responses", "xai"))
    }
    _set(records, ["case", "src", "dst"], expected)
    checks = {}
    for item in records:
        case = item["case"]
        label = item["src"] + ">" + item["dst"]
        info = _calls(item["rows"], details=case == "details")
        checks.setdefault(case, {})[label] = info
    return checks


def _switching(records, n, followup=False):
    names = ("immediate", "delayed") if followup else ("same", "cross")
    lookup = _set(
        records,
        ["route", "round"],
        {(k, i) for k in names for i in range(1, 31)},
    )
    result = {}
    for key in names:
        hits = errors = starts = 0
        for i in range(1, 31):
            item = lookup[key, i]
            if "failed" in item:
                starts += 1
                continue
            rows = item["rows"]
            info = _calls(rows, expected=3 + (n > 1), positive=False)
            expected = [[200, 1], [429, 1]]
            if n > 1:
                expected.append([429, 0])
            expected.append([200, 1])
            correct = not followup or item["witnesses"] == [
                [0, [0]],
                [0, [0]],
                [1, [2]],
            ]
            if (
                correct
                and not info["issues"]
                and [r[:2] for r in rows] == expected
            ):
                hits += 1
            else:
                errors += 1
        result[key] = dict(passed=hits, failed=errors, startupFailures=starts)
    return result


def _group(data, n):
    _require(
        set(data) == set(PHASES) and len(data["network"]) == 1, "phase coverage"
    )
    receipts = []
    for phase in ("matrix", "load", "identity", "sizes", "features"):
        receipts.append(data[phase][-1])
    for phase, number in (("startup", 10), ("idle", 3), ("stability", 30)):
        _set(data[phase], ["round"], {(i,) for i in range(1, number + 1)})
    for phase in (
        "startup",
        "idle",
        "network",
        "stability",
        "faults",
        "switching",
        "followup",
    ):
        receipts.extend(data[phase])
    clean = all(_finish(r, n) for r in receipts)
    exits = Counter(code for r in receipts for code in r["stop"]["exits"])
    files = Counter(flag for r in receipts for flag in r["stop"]["flags"])
    boot = data["startup"]
    _require(
        all(len(r["rows"]) == 1 and len(r["highWaterKiB"]) == n for r in boot),
        "missing boot measurement",
    )
    startup = dict(
        startMs=_dist(r["startMs"] for r in boot),
        stopMs=_dist(r["stop"]["ms"] for r in boot),
        readyPssKiB=_dist(r["rows"][0][3] for r in boot),
        sumHwmKiB=_dist(sum(r["highWaterKiB"]) for r in boot),
    )
    matrix = _matrix(data["matrix"][:-1])
    sizes = _set(
        data["sizes"][:-1],
        ["size", "stream"],
        {(k, s) for k in (4096, 65536) for s in (False, True)},
    )
    size_checks = {
        f"{k}/{s}": _calls(record["rows"]) for (k, s), record in sizes.items()
    }
    probes = [r for d in data["stability"] for r in d.get("rows", [])]
    failures = sum("failed" in d for d in data["stability"])
    stability = _calls(probes, expected=2 * (30 - failures))
    stability["failedStarts"] = failures
    isolation = _isolation(data, n)
    switching = _switching(data["switching"], n)
    switching.update(_switching(data["followup"], n, True))
    features = _features(data["features"][:-1])
    load = _load(data["load"][:-1])
    idle = _resources(data["idle"])
    risks = list(size_checks.values()) + list(load.values()) + [stability]
    for cases in list(features.values()) + list(matrix["details"].values()):
        risks.extend(cases.values())
    cross = any(set(info["issues"]) & RISK for info in risks)
    protocols = (
        matrix["directions"] == 12
        and matrix["native"] == 4
        and matrix["xai"]
        and matrix["fullDelta"]["ok"] == 30
    )
    # A denied background lookup is an attempted, unapproved destination.
    # Loopback isolation is evidence about the lab, not a production control.
    passed = (
        clean
        and isolation["guards"]
        and not isolation["dns"]
        and protocols
        and not cross
        and failures == 0
        and all(s["passed"] == 30 for s in switching.values())
        and all(not r["issues"] for r in size_checks.values())
        and all(not r["issues"] for r in load.values())
    )
    return dict(
        startup=startup,
        idle=idle,
        load=load,
        matrix=matrix,
        normalStops=clean,
        exits=dict(exits),
        fileIssues=dict(files),
        isolation=isolation,
        features=features,
        stability=stability,
        sizes=size_checks,
        switching=switching,
        eligible=passed,
    )


def summarize(report: dict) -> dict:
    """Checks artifacts and coverage before computing the verdict."""
    _require(
        report["schemaVersion"] == 1
        and report["columns"] == COLUMNS
        and report["samples"] == SAMPLES,
        "invalid report schema",
    )
    meta = report["artifacts"]
    _require(
        meta["commit"] == build.COMMIT
        and meta["version"] == build.VERSION
        and meta["go"] == build.TOOLCHAIN
        and meta["files"] == 3345
        and meta["sourceTreeSha256"] == build.SOURCE_TREE
        and meta["qemuSha256"] == build.ARTIFACTS[build.QEMU]
        and meta["repeatSha256"] == build.ARTIFACTS["armv7"]
        and meta["licenseSha256"] == build.LICENSE
        and meta["archives"] == {k: v[1] for k, v in build.PACKAGES.items()},
        "invalid build identity",
    )
    for arch, name, size in (
        ("amd64", "cli-proxy-api", 89428130),
        ("armv7", "armv7", 76087458),
    ):
        _require(
            meta["programs"][arch]
            == {"bytes": size, "sha256": build.ARTIFACTS[name], "modules": 98},
            "invalid binary",
        )
    groups = report["groups"]
    _require(set(groups) == set(GROUPS), "architecture and mode coverage")
    results = {
        k: _group(v, 1 if k.endswith("-pool") else 8) for k, v in groups.items()
    }
    incomplete = Counter()
    for item in report["supplement"]:
        _require(
            item["group"] in GROUPS
            and item["phase"] in PHASES
            and item["complete"] is False,
            "invalid supplementary record",
        )
        _require(
            item["phase"] == "faults" and 1 <= item["interruptedRound"] <= 30,
            "invalid interruption",
        )
        _set(
            item["priorRounds"],
            ["round"],
            {(i,) for i in range(1, item["interruptedRound"])},
        )
        incomplete[item["group"]] += 1
    eligible = [
        m
        for m in MODES
        if all(
            results[a + "-" + m]["eligible"] and not incomplete[a + "-" + m]
            for a in ARCHES
        )
    ]
    return dict(eligible=eligible, incomplete=dict(incomplete), groups=results)
