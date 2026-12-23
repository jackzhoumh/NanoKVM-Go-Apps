"""Inventory of actual interpreter providers, without publishing paths."""

import importlib.util
import sys
import sysconfig
from pathlib import Path


def _origin(location: str) -> str:
    if location.startswith("/usr/local/"):
        return "local"
    if location.startswith("/usr/lib/"):
        return "debian"
    return "other"


def inventory(providers: dict) -> dict:
    """Reports versions and source classes without disclosing local paths."""
    import importlib.metadata

    result = {}
    cwd = Path.cwd()
    for name, (dist, _) in providers.items():
        try:
            distribution = importlib.metadata.distribution(dist)
        except importlib.metadata.PackageNotFoundError:
            distribution = None
        spec = importlib.util.find_spec(name)
        if not spec and not distribution:
            continue
        version = distribution.version if distribution else None
        location = spec.origin if spec else None
        result[name] = {
            "version": version or "unknown",
            "origin": _origin(location or ""),
        }
        if location and location not in ("built-in", "frozen"):
            path = Path(location).resolve()
            if path.is_relative_to(cwd) or (
                distribution
                and not path.is_relative_to(
                    Path(distribution.locate_file("")).resolve()
                )
            ):
                result[name]["problem"] = "shadow"
    return result


def runtime() -> dict:
    """Returns architecture and interpreter identity for a plan fingerprint."""
    return {
        "abi": sysconfig.get_config_var("SOABI") or "unknown",
        "platform": sysconfig.get_platform(),
        "python": sys.version.split()[0],
    }
