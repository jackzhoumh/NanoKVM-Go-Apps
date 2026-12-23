"""Evaluate elapsed times measured outside an application, including restarts.

The caller distinguishes a retained process from a stopped service. A cache
miss or an interrupted self-test never reclassifies a restart as a first run.
"""

from __future__ import annotations

import argparse
import json
import math
from pathlib import Path

# All launch performance policy stays outside shipped packages.
# Core, authenticated management (including required checks), business.
TARGETS = {
    "first": (5000, 10000, 20000),
    "boot": (3000, 4000, 5000),
    "restart": (3000, 4000, 5000),
    "hot": (2000, 3000, 5000),
}
STARTS = ("first", "boot", "restart", "hot")
FINISHED = ("cached", "verified", "missing")
REQUIRED = {
    "dice-go": {"web", "dice"},
    "pet-go": {"web", "care"},
    "ai-dashboard": {"web", "relay"},
    "clash-go": {
        "core",
        "yaml",
        "freetype",
        "tornado",
        "cryptography",
        "jq",
        "curl",
    },
    "monitor-go": {"web", "hardware"},
    "voice-record": {"transport"},
}
OPTIONAL = {
    "monitor-go": {
        "psutil",
        "orjson",
        "zstandard",
        "prometheus_client",
        "ssh",
        "adb",
        "fastfetch",
    },
    "clash-go": {"uvloop", "orjson", "ijson"},
}
FORMATS = {
    "m4a",
    "wav",
    "flac",
    "mp3",
    "opus",
    "aac",
    "alac",
    "aiff",
    "wv",
    "caf",
}


def limits(mode: str) -> dict[str, int]:
    """Return cumulative caps in ms, rejecting unknown launch modes."""
    if mode not in STARTS:
        raise ValueError("unknown launch mode")
    core, web, business = TARGETS[mode]
    return dict(core=core, web=web, checks=web, business=business)


def _time(value, cap: int, strict=False) -> bool:
    return (
        type(value) in (float, int)
        and 0 < value
        and (value < cap if strict else value <= cap)
    )


def _effective(value, intervals):
    """Subtract only measured installation work preceding this endpoint."""
    if type(value) not in (int, float):
        return None
    return value - sum(
        max(0, min(value, end) - start) for start, end in intervals
    )


def _intervals(row):
    spans = row.get("installIntervalsMs", [])
    if not isinstance(spans, list) or (spans and row["kind"] != "first"):
        return None
    finish = row.get("ms", {}).get("business")
    if spans and (
        type(finish) not in (int, float) or not math.isfinite(finish)
    ):
        return None
    previous = 0
    for pair in spans:
        if not isinstance(pair, list) or len(pair) != 2:
            return None
        start, end = pair
        if not all(type(v) in (int, float) and math.isfinite(v) for v in pair):
            return None
        if not previous <= start < end <= finish:
            return None
        previous = end
    return spans


def video_group(video: dict) -> str:
    """Classify measured counters, never infer a stopped stream from silence."""
    if not isinstance(video, dict):
        return "invalid"
    active = video.get("active")
    if (
        type(active) is not bool
        or any(type(video.get(k)) is not int for k in ("vin", "encoded", "lost"))
        or video["vin"] <= 0
        or video["lost"] != 0
        or video.get("changed")
        or video.get("fault")
        or video.get("jpegStream")
    ):
        return "invalid"
    if active and video["encoded"] > 0:
        return "on"
    if not active and video["encoded"] == 0:
        return "off"
    return "invalid"


def assess(mode: str, ms: dict, group: str, *, authenticated=False) -> dict:
    """Separate missing observations from slow but successful stages."""
    caps = limits(mode)
    if authenticated:
        caps["authenticatedWeb"] = caps["web"]
    missing = []
    late = []
    if group not in ("off", "on"):
        missing.append("video")
    for key, bound in caps.items():
        value = ms.get(key)
        if type(value) not in (float, int) or not math.isfinite(value) or value <= 0:
            missing.append(key)
        elif group == "off" and not _time(
            value, bound, key == "core" and mode in ("boot", "hot")
        ):
            late.append(key)
    if missing:
        status = "invalid"
    elif group == "on":
        status = "notApplicable"
    else:
        status = "failed" if late else "passed"
    return dict(
        videoGroup=group,
        timingApplicable=group == "off",
        timingStatus=status,
        missing=missing,
        late=late,
    )


def in_budget(mode: str, ms: dict) -> bool:
    """Check a synthetic or verified stream-off sample."""
    return assess(mode, ms, "off")["timingStatus"] == "passed"


def checked(app: str, items: dict, selected=None) -> bool:
    """Require every check, including live and missing optional providers."""
    if app not in REQUIRED or not isinstance(items, dict):
        return False
    optional = OPTIONAL.get(app, set())
    if not (REQUIRED[app] | optional) <= items.keys():
        return False
    if selected is None:
        if app == "monitor-go" and "deferred" in items.values():
            return False
        selected = (
            [fmt + "-48000" for fmt in FORMATS] if app == "voice-record" else []
        )
    if not isinstance(selected, list) or any(
        type(k) is not str for k in selected
    ):
        return False
    if app == "voice-record":
        if not selected or any(
            k.partition("-")[0] not in FORMATS
            or not k.partition("-")[2].isdigit()
            for k in selected
        ):
            return False
    if any(items.get(k) not in ("verified", "cached") for k in selected):
        return False
    for key, value in items.items():
        if value == "deferred" and (
            key in optional
            or app == "voice-record"
            and key.partition("-")[0] in FORMATS
            and key.endswith("-48000")
        ):
            continue
        if value not in FINISHED or (
            value == "missing" and key not in optional
        ):
            return False
    if app == "monitor-go" and (
        items["hardware"] != "verified" or items["ssh"] == "cached"
    ):
        return False
    if app == "voice-record":
        for fmt in FORMATS:
            if items.get(fmt + "-48000") not in (
                "verified",
                "cached",
                "deferred",
            ):
                return False
    return True


def complete(row: dict) -> dict:
    """Judge an external trial. Missing evidence can never earn a pass.

    The authenticated request must start after this trial's launch request.
    Its upper bound may include remote-shell setup and the transport delay.
    On a hot reconnect the service may still report a historical cold timeout.
    Use its current per-item results and this trial's own monotonic clock.
    """
    mode = row["kind"]
    caps = limits(mode)
    spans = _intervals(row)
    raw = row.get("ms", {})
    marks = {k: _effective(raw.get(k), spans or []) for k in caps}
    checks = row.get("startup", {})
    items = checks.get("items", {})
    problems = [] if spans is not None else ["installation"]
    group = video_group(row.get("video"))
    if row.get("group", group) != group:
        group = "invalid"
    if checks.get("phase") != "done" or not checked(
        row.get("app"), items, row.get("selectedChecks")
    ):
        problems.append("incompleteChecks")
    if row.get("app") == "voice-record" and row.get("mcp") != "ready":
        problems.append("authorization")
    if row.get("businessReady") is not True:
        problems.append("businessEvidence")
    if (mode != "first" and (mode == "boot") != (row.get("entry") == "boot")) or (
        mode == "hot" and row.get("sameService") is False
    ):
        problems.append("entry")
    if row.get("entry") == "boot":
        if row.get("waiting") is not True:
            problems.append("initialWait")
    elif (
        row.get("entry") != "panel"
        or row.get("responded") is not True
        or row.get("panelExit") != 0
        or not _time(row.get("tapMs"), 500)
    ):
        problems.append("touch")
    resources = row.get("resources", {})
    free = resources.get("minFreeKiB", row.get("minimumKiB"))
    if (
        row.get("abort")
        or resources.get("fault")
        or type(free) is not int
        or free < 65536
        or group == "invalid"
    ):
        problems.append("guard")
    if row.get("stopOK") is False:
        problems.append("stop")
    auth = row.get("authenticated", {})
    upper = _effective(auth.get("upperMs"), spans or [])
    if (
        row.get("http") != (403 if row.get("app") == "clash-go" else 401)
        or auth.get("status") != 200
        or auth.get("business") is not True
        or auth.get("pinned") is not True
    ):
        problems.append("authenticatedWeb")
    assessment = assess(
        mode, dict(marks, authenticatedWeb=upper), group, authenticated=True
    )
    if problems:
        assessment["timingStatus"] = "invalid"
    issues = list(
        dict.fromkeys(problems + assessment["missing"] + assessment["late"])
    )
    complete_ms = [*marks.values(), upper]
    management = [marks["checks"], marks["web"], upper]
    management_ok = all(
        type(v) in (float, int) and math.isfinite(v) and v > 0
        for v in management
    )
    observed = all(
        type(v) in (float, int) and math.isfinite(v) and v > 0
        for v in complete_ms
    )
    return {
        **assessment,
        "functionalPassed": not problems and not assessment["missing"],
        "passed": not issues,
        "managementUpperMs": max(management) if management_ok else None,
        "observedUpperMs": max(complete_ms) if observed else None,
        "issues": issues,
        "completeUpperMs": max(complete_ms) if not issues else None,
    }


def percentile(samples: list[float], percent: int) -> float:
    """Nearest rank. Reject empty or invalid samples instead of imputing zero."""
    if (
        not samples
        or not 0 < percent <= 100
        or any(
            type(n) not in (float, int) or not math.isfinite(n) or n < 0
            for n in samples
        )
    ):
        raise ValueError("invalid samples")
    return sorted(samples)[math.ceil(len(samples) * percent / 100) - 1]


def summarize(results: list[dict]) -> dict:
    """Count stream-off passes only. Streaming trials still require function."""
    counts = {
        status: sum(row["timingStatus"] == status for row in results)
        for status in ("passed", "failed", "notApplicable", "invalid")
    }
    by_group = {}
    for group in ("off", "on", "invalid"):
        samples = [row for row in results if row["videoGroup"] == group]
        by_group[group] = {
            "samples": len(samples),
            "functionalPassed": sum(row["functionalPassed"] for row in samples),
            "timingPassed": sum(row["timingStatus"] == "passed" for row in samples)
            if group == "off" else None,
        }
    return {
        "timing": counts,
        "byGroup": by_group,
        "functionalFailures": sum(not row["functionalPassed"] for row in results),
        "startupPassed": (
            by_group["off"]["samples"] > 0
            and by_group["off"]["samples"] == counts["passed"]
            and not by_group["invalid"]["samples"]
        ),
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("evidence", type=Path)
    args = parser.parse_args()
    records = json.loads(args.evidence.read_bytes())["installed"]
    results = []
    for index, trial in enumerate(records):
        status = complete(trial)
        print(json.dumps(dict(sample=index + 1, **status), allow_nan=False))
        results.append(status)
    summary = summarize(results)
    print(json.dumps(dict(summary=summary)))
    if not summary["startupPassed"] or summary["functionalFailures"]:
        raise SystemExit(1)
