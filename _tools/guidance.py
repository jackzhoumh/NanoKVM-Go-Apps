"""Project-only Codex entry points shared by the offline auditors."""

import os
from pathlib import Path


APPS = {
    "clash-go": "clash-network-test",
    "voice-record": "voice-audio-test",
    "dice-go": "dice-probability-test",
    "monitor-go": "monitor-sampling-test",
    "pet-go": "pet-simulation",
    "ai-dashboard": "dashboard-gateway-test",
}
COMMON = (
    "audit-design", "review-ui", "review-dependencies", "verify-release",
    "test-lifecycle", "test-deployment", "audit-storage", "benchmark",
    "device-acceptance", "create-app",
)
SKILLS = {
    "nanokvm-" + name: f".agents/skills/nanokvm-{name}/SKILL.md"
    for name in (*COMMON, *APPS.values())
}
LINKS = {
    "AGENTS.md": "docs/AGENTS.md",
    **{f"{app}/AGENTS.md": f"../docs/{app}/AGENTS.md" for app in APPS},
}
TARGETS = {
    name: target.removeprefix("../") for name, target in LINKS.items()
}
OVERRIDE = "docs/AGENTS.override.md"
BUDGET = 32 * 1024


def canonical(root: Path, name: str) -> bool:
    """Check a registered link and its ordinary target without following it."""
    source = root / name
    target = root / TARGETS[name]
    return (
        source.is_symlink()
        and os.readlink(source) == LINKS[name]
        and source.parent.resolve() == source.parent
        and target.resolve() == target
        and target.is_file()
        and target.stat().st_size > 0
    )
