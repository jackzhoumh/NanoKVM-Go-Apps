"""Read-only backend probes and local-only, repeatable APT review."""

import importlib
import importlib.util
import json
import shutil
import subprocess
from collections.abc import Callable
from pathlib import Path

from shared import apt, dependencies, setup

PACKAGES = {
    "yaml": "python3-yaml",
    "freetype": "python3-freetype",
    "tornado": "python3-tornado",
    "cryptography": "python3-cryptography",
    "jq": "jq",
    "curl": "python3-pycurl",
}
OPTIONAL = ("uvloop", "orjson", "ijson")


APP_ID = "io.github.jackzhoumh.clash_go"
TASK = "clash-go-setup.service"
ACTIONS = (
    "review",
    "apply",
    "refresh",
    "cancel",
    "recheck",
    *("review-" + k for k in OPTIONAL),
)
PROVIDERS = {
    k: (
        {"yaml": "PyYAML", "freetype": "freetype-py", "curl": "pycurl"}.get(
            k, k
        ),
        v,
    )
    for k, v in PACKAGES.items()
}
PROVIDERS.update({k: (k, "python3-" + k) for k in OPTIONAL})
POLICY = ()  # Deliberately keep the device's default recommends policy.


def _font(binding):
    face = binding.Face(
        str(Path(__file__).resolve().parents[1] / "assets/fonts/base.otf")
    )
    face.set_pixel_sizes(0, 16)
    face.load_char("中")
    if not face.glyph.bitmap.rows:
        raise ValueError("empty glyph")


def launcher() -> dict:
    """Checks the foreground interpreter, without installing any dependency."""
    report = dependencies.runtime()
    try:
        info = dependencies.inventory({"freetype": PROVIDERS["freetype"]})
        if "freetype" not in info:
            report["font"] = "missing"
        elif info["freetype"].get("problem"):
            report["font"] = "shadow"
        else:
            _font(importlib.import_module("freetype"))
            report["font"] = info["freetype"]["version"]
    except Exception:  # noqa: BLE001 - font probes must keep rescue UI usable
        report["font"] = "broken"
    return report


def _probe(names, *, paced=False):
    found = {}
    installed = dependencies.inventory(
        {("pycurl" if k == "curl" else k): PROVIDERS[k] for k in names}
    )
    if "pycurl" in installed:
        installed["curl"] = installed.pop("pycurl")
    problems = {}
    for name in names:
        try:
            if installed.get(name, {}).get("problem"):
                problems[name] = "shadow"
                continue
            if name == "curl":
                from .transfer import backend

                found[name] = backend(paced=paced)
                continue
            if name == "jq":
                from .codec import Merge

                merge = Merge()
                example = [{"hosts": {"a": 1}}, {"hosts": {}}]
                if merge(example, paced=paced) != {"hosts": {}}:
                    raise ValueError()
                found[name] = "binding" if merge.binding else "command"
                continue
            obj = importlib.import_module(name)
            if name == "yaml":
                from .codec import mapping

                if mapping("a: [中文]") != {"a": ["中文"]}:
                    raise ValueError()
                found[name] = (
                    "CSafeLoader"
                    if hasattr(obj, "CSafeLoader")
                    else "SafeLoader"
                )
                continue
            if name == "freetype":
                _font(obj)
            if name == "cryptography":
                from cryptography.hazmat.primitives.ciphers.aead import AESGCM

                box = AESGCM(AESGCM.generate_key(bit_length=256))
                box.decrypt(bytes(12), box.encrypt(bytes(12), b"x", b""), b"")
            if name == "tornado":
                importlib.import_module("tornado.web")
                found["speedups"] = bool(
                    importlib.util.find_spec("tornado.speedups")
                )
            if name == "ijson":
                yajl = obj.get_backend("yajl2_c")
                if list(yajl.items(b"[2]", "item")) != [2]:
                    raise ValueError()
            if name == "uvloop":
                obj.new_event_loop().close()
            if name == "orjson" and obj.loads(obj.dumps([2**53 - 1])) != [
                2**53 - 1
            ]:
                raise ValueError()
            found[name] = getattr(obj, "__version__", "ok")
        except Exception as error:  # noqa: BLE001 - isolate vendor self-tests
            if name not in installed and (
                isinstance(error, ModuleNotFoundError)
                and error.name == name
                or name in ("jq", "curl")
                and isinstance(error, FileNotFoundError)
            ):
                problems[name] = "missing"
            elif isinstance(error, (ImportError, OSError)):
                problems[name] = "broken"
            elif isinstance(error, AttributeError):
                problems[name] = "incompatible"
            else:
                problems[name] = "selfTest"
    return installed, found, problems


def optional() -> dict:
    """Checks just the three accelerators for the management page."""
    _, found, _ = _probe(OPTIONAL)
    return {name: name in found for name in OPTIONAL}


def startup_test(name: str) -> dict:
    """Exercise only a fixed provider or verify the registered core identity."""
    if name == "core":
        from . import core

        if not core.CORE.exists():
            return {"problem": "", "available": False}
        if core.CORE.is_symlink() or not core.CORE.is_file():
            raise ValueError("unexpected core")
        from . import release

        with core.CORE.open("rb") as file:
            release.check_elf(file.read(64), release.architecture())
        return {"problem": "", "available": True}
    if name not in PROVIDERS:
        raise ValueError("unknown provider")
    installed, found, problems = _probe([name], paced=True)
    return dict(
        installed=installed, backends=found, problem=problems.get(name, "")
    )


def probe(*, required_only: bool = False) -> dict:
    """Exercises the complete interpreter for deployment and rechecks."""
    installed, found, problems = _probe(
        PACKAGES if required_only else PROVIDERS
    )
    return {
        **dependencies.runtime(),
        "installed": installed,
        "backends": found,
        "failed": list(problems),
        "problems": problems,
        "missing": [
            v for k, v in PACKAGES.items() if problems.get(k) == "missing"
        ],
    }


def _space(plan, path):
    if shutil.disk_usage(path).free <= plan["peakBytes"] + (8 << 20):
        raise apt.Blocked("space")


def service_probe(app: Path, *, required_only: bool = False) -> dict:
    """Checks the service UID and isolated compiler before any package change."""
    result = subprocess.run(
        [
            "/usr/bin/systemd-run",
            "--quiet",
            "--pipe",
            "--collect",
            "--wait",
            "--unit=clash-go-setup-probe.service",
            "--property=DynamicUser=yes",
            "--property=User=clash-go",
            "--property=ProtectSystem=strict",
            "--property=PrivateDevices=yes",
            "--property=NoNewPrivileges=yes",
            "--property=RuntimeMaxSec=45",
            "--working-directory=" + str(app),
            "--",
            "/usr/bin/python3",
            "-B",
            "-s",
            "-m",
            "modules.packages",
            *(["required"] if required_only else []),
        ],
        env={"PATH": "/usr/sbin:/usr/bin:/sbin:/bin"},
        cwd="/",
        check=True,
        stdin=subprocess.DEVNULL,
        capture_output=True,
        timeout=55,
    )
    result = json.loads(result.stdout)
    if not result["abi"] or not isinstance(result["problems"], dict):
        raise apt.Blocked("unavailable")
    return result


def review(snapshot: dict, option: str = "") -> dict:
    """Returns only missing, allowlisted candidates, never broken providers."""
    problems = snapshot["problems"]
    if option:
        if option not in OPTIONAL:
            raise apt.Blocked("unknown")
        names = [option] if problems.get(option) == "missing" else []
    else:
        names = [key for key in PACKAGES if problems.get(key) == "missing"]
    if not names:
        return {}
    return apt.plan(snapshot, names, PROVIDERS, POLICY, apt.run, APP_ID)


class Job(setup.Receipt):
    """Applies only reviewed APT additions without starting the network."""

    def __init__(self, directory: Path, inspect: Callable):
        super().__init__(
            directory / "packages.json",
            APP_ID,
            ACTIONS,
            inspect,
            lambda: apt.refresh(apt.run),
        )

    def blocked(self, reason: str) -> None:
        """Invalidates a proposal when the gateway cannot be changed."""
        self._save("blocked", reason=reason)

    def _prepare(self, action: str) -> str:
        option = ""
        if action.startswith("review-"):
            option = action.removeprefix("review-")
            action = "review"
        elif action not in ("review", "recheck"):
            option = self.old.get("option", "")
        self.blocked_fields = {"option": option}
        return action

    def _finish(self, snap: dict, final: bool) -> bool:
        if final:
            self._save("checked", report=snap)
        return final

    def _resolve(self, snap: dict, wheels: bool) -> dict:
        self.review_fields = {**self.blocked_fields, "report": snap}
        return review(snap, self.blocked_fields["option"])

    def _install(self, snap: dict, source: str, digest: str) -> None:
        if source != "apt":
            raise apt.Blocked("unknown")
        apt.apply(self._resolve(snap, False), digest, apt.run, _space)


if __name__ == "__main__":
    import sys

    print(json.dumps(probe(required_only=sys.argv[1:] == ["required"])))
