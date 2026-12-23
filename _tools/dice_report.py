"""Reduce Dice field journals to portable samples and recompute timing tables."""

from __future__ import annotations

import argparse
import json
import math
import statistics
from collections import Counter
from pathlib import Path

from _tools import clash_acceptance
from _tools.dice_load import DURATION

CASES = (
    "1d6",
    "2d6",
    "4d6kh3",
    "20d6",
    "100d6",
    "d20+2d6+d4-3",
    "weighted",
    "chain",
)
PROBES = ("2d6", "4d6kh3", "chain", "20d20", "20d100", "21d6")


def times(values: list) -> dict:
    """Summarize nonnegative finite milliseconds with nearest-rank P95."""
    if not values:
        return {"count": 0}
    if any(not math.isfinite(x) or x < 0 for x in values):
        raise ValueError("无效时长")
    values = sorted(values)
    return {
        "count": len(values),
        "mean": round(statistics.fmean(values), 3),
        "p50": round(statistics.median(values), 3),
        "p95": round(values[math.ceil(0.95 * len(values)) - 1], 3),
        "max": round(values[-1], 3),
    }


def _expect(condition):
    if not condition:
        raise ValueError("测量记录缺失、重复或不符合工况")


def isolated(work: list) -> dict:
    """Require the fixed matrix and separate rejection from computation."""
    colds = [w["cold"] for w in work if "cold" in w]
    history = [w["history"] for w in work if "history" in w]
    checks = [w["functional"] for w in work if "functional" in w]
    _expect(len(work) == 61 and len(colds) == 5 and len(checks) == 1)
    _expect(
        len(history) == 1
        and [x["records"] for x in history[0]] == [10, 100, 1000]
    )
    output = {
        "functional": checks[0],
        "cold": {key: times([x[key] for x in colds]) for key in colds[0]},
        "rolls": {},
        "probability": {},
    }
    for name in CASES:
        group = [w["rolls"] for w in work if "rolls" in w and w["case"] == name]
        _expect(len(group) == 3)
        row = {}
        for key in ("ipcMs", "writeMs", "sampleMs", "replyBytes"):
            _expect(all(len(r[key]) == 100 for r in group))
            row[key] = times([x for r in group for x in r[key]])
        row.update(
            firstMs=times([r["firstMs"] for r in group]),
            cpuMsPerRoll=round(sum(r["cpuMs"] for r in group) / 300, 3),
            peakRssKiB=max(r["peakRssKiB"] for r in group),
        )
        output["rolls"][name] = row
    for name in PROBES:
        group = [
            w["probability"]
            for w in work
            if "probability" in w and w["case"] == name
        ]
        _expect(len(group) == 5)
        output["probability"][name] = {
            "outcomes": dict(Counter(r["status"] for r in group)),
            "elapsedMs": times([r["ms"] for r in group]),
            "childPeakRssKiB": max(r["childPeakRssKiB"] for r in group),
        }
    return output


def window(samples: list, duration: int) -> dict:
    """Compare cumulative counters without adding process memory maxima."""
    _expect([s["sec"] for s in samples] == list(range(0, duration + 1, 5)))
    a, b = samples[0], samples[-1]
    for prev, cur in zip(samples, samples[1:]):
        _expect(
            all(
                cur[k] > prev[k]
                for k in ("vin", "encoded", "totalTicks", "elapsed")
            )
        )
        _expect(cur["dropped"] >= prev["dropped"])
    _expect(b["elapsed"] >= duration)
    elapsed = b["elapsed"] - a["elapsed"]
    total = b["totalTicks"] - a["totalTicks"]
    output = {
        "durationSec": duration,
        "count": len(samples),
        "minAvailableKiB": min(row["availableKiB"] for row in samples),
        "cpuPercent": round(
            100 * (1 - (b["idleTicks"] - a["idleTicks"]) / total), 3
        ),
        "vin": b["vin"] - a["vin"],
        "dropped": b["dropped"] - a["dropped"],
        "encoded": b["encoded"] - a["encoded"],
        "encoderFps": statistics.median(r["fps"] for r in samples),
    }
    if "service" in a:
        _expect(all(s["webClients"] > 0 for s in samples))
        output["databaseGrowthBytes"] = b["databaseBytes"] - a["databaseBytes"]
        output["service"] = {}
        for name in a["service"]:
            series = [x["service"][name] for x in samples]
            row = {}
            for key in ("pssKiB", "rssKiB", "fds"):
                values = [x[key] for x in series]
                row[key] = [values[0], max(values), values[-1]]
            for key in ("cpuSec", "childrenCpuSec"):
                value = series[-1][key] - series[0][key]
                row[key] = round(value, 3)
                row[key[:-3] + "Percent"] = round(100 * value / elapsed, 3)
            output["service"][name] = row
    return output


def requests(rows: list, name: str) -> dict:
    """Check schedule identity and count attempts even when a call failed."""
    start, step = (0, 1) if name == "roll" else (15, 60)
    _expect([r[0] for r in rows] == list(range(start, DURATION, step)))
    counts = Counter(row[1] for row in rows)
    _expect(
        set(counts)
        <= {
            "ok",
            "skipped",
            "busy",
            "timeout",
            "budget",
            "rejected",
            "connection",
            "mismatch",
        }
    )
    return {
        "planned": len(rows),
        "sent": len(rows) - counts["skipped"],
        "counts": dict(counts),
        "elapsedMs": times([r[2] for r in rows if r[1] == "ok"]),
        "failedMs": times(
            [r[2] for r in rows if r[1] not in ("ok", "skipped")]
        ),
    }


def summarize(run: dict) -> dict:
    """Treat unfinished stages only as interruption evidence."""
    stage = run["stage"]
    changed = run.get("requestedStop")
    if not run["complete"]:
        if not changed:
            return {"incomplete": True}
        _expect(
            stage == "soak"
            and changed["stopped"] is True
            and changed["lastSlot"] == DURATION
            and "aborted" not in run
        )
    if stage == "retention":
        if run["observation"]["installed"].get("verified"):
            return {
                "stillInstalled": True,
                "referenceCaptured": not run["retention"]["hasReference"],
                "retainedFilesMatch": run["retention"]["matchesFirst"],
            }
        return removal(run)
    if stage == "isolated":
        _expect(run["isolation"]["loopback"] and run["isolated"]["samples"] > 0)
        return isolated(run["work"])
    if stage not in ("baseline", "coexist", "soak"):
        return {}
    _expect(run["warmup"] == (0 if stage == "soak" else 120))
    _expect(("service" in run["samples"][0]) == (stage != "baseline"))
    result = window(run["samples"], DURATION if stage == "soak" else 600)
    if stage == "soak":
        for name in ("roll", "probability"):
            series = [r for r in run[name] if r[0] < DURATION]
            result[name] = requests(series, name)
            result[name]["outsideWindow"] = len(run[name]) - len(series)
        result["segments"] = []
        for start in range(0, DURATION, 600):
            part = [
                dict(s, sec=s["sec"] - start)
                for s in run["samples"]
                if start <= s["sec"] <= start + 600
            ]
            group = [r for r in run["roll"] if start <= r[0] < start + 600]
            result["segments"].append(
                {
                    **window(part, 600),
                    "rollMs": times([r[2] for r in group if r[1] == "ok"]),
                    "outcomes": dict(Counter(r[1] for r in group)),
                }
            )
        if changed:
            result["historyVerification"] = "separateAudit"
            return result
        check = run["historyCheck"]
        ok = result["roll"]["counts"].get("ok", 0)
        result["consistent"] = ok == check["added"] == check["after"] - check[
            "before"
        ] and all(
            check[k] == 0
            for k in ("missing", "foreign", "lost", "duplicate", "late")
        )
    return result


def removal(run: dict) -> dict:
    """Separate intact, deliberately retained data from software residue."""
    snap = run["observation"]
    retained = run["retention"]
    base = "/home/dice-go"
    expected = set()
    for rel in retained["files"]:
        _expect(
            rel
            in (
                "admin/web-port.json",
                "data/settings.json",
                "history/rolls.sqlite",
            )
        )
        expected.update(
            {base, base + "/" + rel.split("/")[0], base + "/" + rel}
        )
    software = sorted(set(snap["paths"]) - expected)
    missing = sorted(expected - set(snap["paths"]))
    units = [
        name
        for name, value in snap["units"].items()
        if name != "dice-go-web-port@.service"
        and (
            value.get("LoadState") != "not-found"
            or value.get("ActiveState") != "inactive"
        )
    ]
    clean = (
        not software
        and not units
        and snap["runtime"]
        == dict(diceProcesses=0, diceSockets=0, defaultListeners=0)
        and snap["resources"] == dict(testMounts=0, appMounts=0, testWorkers=0)
        and not snap["installed"]["present"]
    )
    intact = (
        (retained["hasReference"] or not expected)
        and not missing
        and not retained["otherObjects"]
        and retained["matchesFirst"]
        and (not expected or retained["mark"])
    )
    return {
        "softwareRemoved": clean,
        "retentionVerified": intact,
        "remainingPaths": software,
        "missing": missing,
        "remainingUnits": units,
        "systemComparison": run["comparison"]["equal"],
        "streamingComparison": run.get("videoComparison", {}).get("equal"),
    }


def read_run(path: Path, baseline: dict | None) -> tuple[dict, dict | None]:
    """Strip comparison digests and archive metadata before publication."""
    header, *events = [json.loads(s) for s in path.read_text().splitlines()]
    run = {
        "stage": header["stage"],
        "archive": {
            k: header["archive"][k]
            for k in (
                "sha256",
                "zipBytes",
                "expandedBytes",
                "entries",
                "tree",
                "sdk",
            )
        },
    }
    for event in events:
        if "observation" in event:
            baseline = baseline or {"system": event["comparison"]}
            run["comparison"] = clash_acceptance.difference(
                baseline["system"], event["comparison"]
            )
            run["observation"] = event["observation"]
            info = event["observation"]
            if info.get("encoderState") == "STARTED":
                streaming = baseline.setdefault(
                    "streaming", event["comparison"]
                )
                run["videoComparison"] = clash_acceptance.difference(
                    streaming, event["comparison"]
                )
            if info.get("installed", {}).get("verified"):
                baseline["installed"] = run["archive"]["sha256"]
        elif "retention" in event:
            fingerprints = event["privateComparison"]
            reference = "files" in baseline
            if not reference and run["observation"]["installed"]["verified"]:
                baseline["files"] = fingerprints
            previous = baseline.get("files", {})
            run["retention"] = event["retention"] | {
                "hasReference": reference,
                "matchesFirst": fingerprints == previous,
                "lastInstalledSha256": baseline.get("installed"),
            }
        elif "sample" in event:
            run.setdefault("samples", []).append(event["sample"])
        elif "work" in event:
            run.setdefault("work", []).append(event["work"])
        elif "requests" in event:
            _expect(event["requests"] in ("roll", "probability"))
            run.setdefault(event["requests"], []).extend(event["rows"])
        else:
            for field in (
                "historyAudit",
                "readback",
                "exercise",
                "stopProbe",
                "isolation",
                "isolated",
                "warmup",
                "video",
                "codec",
                "services",
                "minFreeKiB",
                "historyCheck",
                "aborted",
                "lines",
                "workerLines",
            ):
                if field in event:
                    run[field] = event[field]
    run["complete"] = bool(events and events[-1].get("complete") is True)
    return run, baseline


def main() -> None:
    """Build a report or check that the saved summaries reproduce exactly."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--replay", type=Path)
    parser.add_argument("--output", type=Path)
    parser.add_argument("--stop-record", type=Path)
    parser.add_argument("--child-window", type=Path)
    parser.add_argument("logs", nargs="*", type=Path)
    args = parser.parse_args()
    if args.replay:
        report = json.loads(args.replay.read_bytes())
        for run in report["runs"]:
            _expect(run["summary"] == summarize(run))
            state = "complete" if run["complete"] else "interrupted"
            if run.get("requestedStop"):
                state = "requested duration reached"
            print(run["stage"], state, run["archive"]["sha256"][:12])
        return
    if not args.output or not args.logs:
        parser.error("请按实测顺序指定记录和新输出文件")
    runs = []
    baseline = None
    for path in args.logs:
        run, baseline = read_run(path, baseline)
        if run["stage"] == "soak" and not run["complete"] and args.stop_record:
            stop = json.loads(args.stop_record.read_bytes())
            run["requestedStop"] = {
                k: stop[k]
                for k in ("stopped", "signalFallback", "exitMs", "lastSlot")
            }
            if args.child_window:
                sample = json.loads(args.child_window.read_bytes())["analysis"]
                run["partialChildSample"] = {
                    key: int(sample[key]) for key in (
                        "samples", "peakPssKiB", "peakRssKiB", "peakFds"
                    )
                }
        run["summary"] = summarize(run)
        runs.append(run)
    with args.output.open("x", encoding="utf-8") as output:
        json.dump(
            {"schema": 1, "runs": runs},
            output,
            ensure_ascii=False,
            allow_nan=False,
            indent=2,
        )
        output.write("\n")


if __name__ == "__main__":
    main()
