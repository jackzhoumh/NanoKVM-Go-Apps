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


def in_budget(mode: str, ms: dict) -> bool:
    """Check all measured stages. Anonymous HTTPS alone is a lower bound."""
    return all(
        _time(ms.get(k), bound, k == "core" and mode in ("hot", "boot"))
        for k, bound in limits(mode).items()
    )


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
    for key, bound in caps.items():
        if not _time(
            marks.get(key), bound, key == "core" and mode in ("boot", "hot")
        ):
            problems.append(key)
    if checks.get("phase") != "done" or not checked(
        row.get("app"), items, row.get("selectedChecks")
    ):
        problems.append("incompleteChecks")
    if row.get("app") == "voice-record" and row.get("mcp") != "ready":
        problems.append("authorization")
    if row.get("businessReady") is not True:
        problems.append("businessEvidence")
    if mode != "first" and (mode == "boot") != (row.get("entry") == "boot"):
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
    if (
        row.get("abort")
        or resources.get("fault")
        or resources.get("minFreeKiB", row.get("minimumKiB", 0)) < 65536
        or row.get("video", {}).get("lost") != 0
    ):
        problems.append("guard")
    if row.get("stopOK") is False:
        problems.append("stop")
    auth = row.get("authenticated", {})
    upper = _effective(auth.get("upperMs"), spans or [])
    if (
        auth.get("status") != 200
        or auth.get("business") is not True
        or auth.get("pinned") is not True
        or not _time(upper, caps["web"])
    ):
        problems.append("authenticatedWeb")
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
        "passed": not problems,
        "managementUpperMs": max(management) if management_ok else None,
        "observedUpperMs": max(complete_ms) if observed else None,
        "issues": problems,
        "completeUpperMs": (max(complete_ms) if not problems else None),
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


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("evidence", type=Path)
    args = parser.parse_args()
    records = json.loads(args.evidence.read_bytes())["installed"]
    failed = 0
    for index, trial in enumerate(records):
        status = complete(trial)
        print(json.dumps(dict(sample=index + 1, **status)))
        failed += not status["passed"]
    if failed or not records:
        raise SystemExit(1)
