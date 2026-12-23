"""Compare reproducible candidates with the per-item Go+ release evidence."""

from __future__ import annotations

import argparse
import hashlib
import io
import json
import math
import re
import zipfile
from pathlib import Path

from _tools import acceptance, dashboard_evidence, guidance

ROOT = Path(__file__).resolve().parents[1]
COMMON = (
    "fullRegression", "allFeatures", "privacyAndLicenses", "webAndPanel",
    "oemReadback", "physicalTouch", "authenticatedWeb", "lifecycle",
    "upgradeAndReinstall", "recovery", "videoCoexistence", "cleanupTwice",
)
SPECIFIC = {
    "clash-go": (
        "realSubscription", "realExits", "gatewayAndDns", "wifiFailover",
        "productionRecovery", "webdavMigration", "singleProbe", "doubleProbe",
    ),
    "monitor-go": (
        "ssh", "prometheus", "android", "ios", "browserReport", "hotplug",
        "sustainedCapture", "concurrentCapture",
    ),
    "voice-record": (
        "hardwareCapture", "liveCall", "micHotplug", "sustainedDualOutput",
    ),
    "dice-go": (
        "sustainedRolling", "fairTable", "naturalTable", "retainedHistory",
    ),
    "pet-go": (
        "offlineRecovery", "migration", "motionReview", "stageAndOutfit",
        "independentSoundCard", "realCompanion", "sustainedCare",
    ),
    "ai-dashboard": (
        "chatgpt", "claude", "antigravity", "grok", "developerAccounts",
        "officialBilling", "priceRecovery", "correspondingSource",
        *dashboard_evidence.SECTIONS,
    ),
}
DURATIONS = {
    "singleProbe": 600, "doubleProbe": 600, "sustainedCapture": 720,
    "concurrentCapture": 720, "sustainedDualOutput": 610, "sustainedRolling": 1800,
    "sustainedCare": 3600, "soak": 3600,
}
LOCAL = {"fullRegression", "privacyAndLicenses", "webAndPanel", "correspondingSource"}
SUBSCRIPTIONS = {"chatgpt", "claude", "antigravity", "grok"}


def archive_info(raw: bytes) -> dict:
    """Return the exact artifact identity, without private build metadata."""
    with zipfile.ZipFile(io.BytesIO(raw)) as z:
        return {
            "archive": hashlib.sha256(raw).hexdigest(),
            "entries": len(z.infolist()),
            "compressedBytes": len(raw),
            "expandedBytes": sum(i.file_size for i in z.infolist()),
        }


def _measured(item: dict, name: str, digest: str) -> bool:
    if (
        type(item) is not dict or item.get("archive") != digest
        or item.get("result") != "passed"
        or item.get("environment") != ("local" if name in LOCAL else "Go+")
        or not re.fullmatch("[0-9a-f]{64}", str(item.get("reportSha256", "")))
    ):
        return False
    if name in DURATIONS:
        seconds = item.get("continuousSeconds")
        if (
            type(seconds) not in (int, float) or not math.isfinite(seconds)
            or seconds < DURATIONS[name] or item.get("interrupted") is not False
            or item.get("videoVerified") is not True
            or item.get("resourcesVerified") is not True
        ):
            return False
    if name in SUBSCRIPTIONS:
        return item.get("realAccount") is True and all(
            item.get(k) is True
            for k in ("identity", "quota", "chat", "switch", "revoke")
        )
    if name == "fullRegression":
        return (
            type(item.get("tests")) is int and item["tests"] > 0
            and item.get("failures") == 0 and item.get("skipped") == 0
            and item.get("extracted") is True
        )
    if name == "motionReview":
        return item.get("reviewedPairs") == 576 and item.get("manual") is True
    if name == "cleanupTwice":
        return item.get("audits") == 2 and item.get("retentionVerified") is True
    if name == "oemReadback":
        return item.get("complete") is True and item.get("sdk") is True
    return True


def missing(app: str, entry: dict, digest: str) -> list[str]:
    """Keep startup lateness separate. Reject incomplete or old receipts."""
    if not re.fullmatch("[a-f0-9]{64}", digest) or entry["archive"] != digest:
        raise ValueError("候选摘要不匹配")
    items = entry["checks"]
    required = COMMON + SPECIFIC[app]
    if not isinstance(items, dict) or set(items) - set(required):
        raise ValueError("出现未登记的验收项")
    return [name for name in required if not _measured(items.get(name), name, digest)]


def _reports(docs: Path, app: str, entry: dict) -> None:
    """Require each result to be backed by the cited, consent-scoped record."""
    cache = {}
    for name, item in entry["checks"].items():
        leaf = item["report"]
        if not re.fullmatch("[a-z0-9-]+[.]json", leaf):
            raise ValueError("记录路径无效")
        path = docs / leaf
        if path.resolve() != path:
            raise ValueError("记录路径含链接")
        if leaf not in cache:
            raw = path.read_bytes()
            cache[leaf] = hashlib.sha256(raw).hexdigest(), json.loads(raw)
        sha, report = cache[leaf]
        if item["reportSha256"] != sha:
            raise ValueError("记录摘要不一致")
        if app == "ai-dashboard" and name in dashboard_evidence.SECTIONS:
            from _tools import build_ai_dashboard

            dashboard_evidence.verify_section(
                build_ai_dashboard.runtime(), report, name
            )
            if report["archive"] != entry["archive"]:
                raise ValueError("专项归档不匹配")
        else:
            source = report["apps"][app]
            if (
                source["archive"] != entry["archive"]
                or source["environment"] != item["environment"]
                or source["checks"][name] != {
                    k: v for k, v in item.items()
                    if k not in ("archive", "report", "reportSha256", "environment")
                }
            ):
                raise ValueError("验收记录与索引不符")


def audit(root: Path, *, rebuild: bool = False) -> dict[str, list[str]]:
    """Validate the manifest and current claims before reporting readiness."""
    docs = root / "docs"
    record = json.loads((docs / "release-evidence.json").read_bytes())
    page = (docs / "release-readiness.md").read_text()
    entries = record["apps"]
    if record["device"] != "Go+" or set(entries) != set(guidance.APPS):
        raise ValueError("机型或应用不匹配")
    result = {}
    for app, entry in entries.items():
        digest = entry["archive"]
        if app == "ai-dashboard":
            from _tools import build_ai_dashboard

            actual = build_ai_dashboard.fingerprint(build_ai_dashboard.runtime())
            if entry.get("runtime") != actual:
                raise ValueError("Dashboard 运行清单已变化")
        if rebuild:
            name, raw = acceptance.CANDIDATES[app].build()[:2]
            path = root / "dist" / name
            if path.resolve() != path or path.read_bytes() != raw:
                raise ValueError(app + " 安装包已变化")
            if any(entry.get(k) != v for k, v in archive_info(raw).items()):
                raise ValueError(app + " 制品统计不一致")
        _reports(docs, app, entry)
        gaps = missing(app, entry, digest)
        ready = not gaps
        status = "发布就绪" if ready else "未就绪"
        if (
            entry["releaseReady"] is not ready or entry["openRequirements"] != gaps
            or f"| {app} | {status} |" not in page
            or f"| {app} | {entry['entries']} | {entry['compressedBytes']:,} "
            f"| {entry['expandedBytes']:,} | `{digest}` |" not in page
        ):
            raise ValueError(app + " 发布表与逐项证据不一致")
        result[app] = gaps
    return result


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--records-only", action="store_true",
                        help="只查文档一致性，不做制品判定")
    args = parser.parse_args()
    result = audit(ROOT, rebuild=not args.records_only)
    for app, gaps in result.items():
        print(app, "缺证项", len(gaps), *gaps)
    if args.records_only:
        print("仅核对记录与文档")
        return 0
    return int(any(result.values()))


if __name__ == "__main__":
    raise SystemExit(main())
