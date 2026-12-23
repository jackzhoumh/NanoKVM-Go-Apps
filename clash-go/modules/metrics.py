"""Memory used by the verified forwarding process on the live dashboard."""

from pathlib import Path


def memory(pid: int) -> dict:
    """Returns PSS or fallback RSS in KiB, omitting stale readings."""
    root = Path("/proc") / str(pid)

    def started():
        return (root / "stat").read_text().rsplit(")", 1)[1].split()[19]

    try:
        before = started()
        for filename, label in (("smaps_rollup", "Pss:"), ("status", "VmRSS:")):
            try:
                lines = (root / filename).read_text().splitlines()
            except OSError:
                continue
            for line in lines:
                if line.startswith(label):
                    if started() != before:
                        return {}
                    return {"memoryKiB": int(line.split()[1])}
    except (OSError, ValueError, IndexError):
        pass
    return {}
