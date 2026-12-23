"""Build only a pinned test core and run three candidates inside the Go+ lab."""

import argparse
import json
import subprocess
import tempfile
from pathlib import Path

from _tools import functional_device

HERE = Path(__file__).resolve().parent
UNITS = ("epet_state.c", "epet_event.c", "epet_store.c", "epet_save.c")


def payload(sources: Path) -> tuple[bytes, str, None]:
    """Verify source inputs and build a temporary static test executable."""
    locks = json.loads((HERE / "inputs.json").read_bytes())
    files = {}
    with tempfile.TemporaryDirectory() as folder:
        for name, expected in locks.items():
            raw = (sources / name).read_bytes()
            if functional_device.digest(raw) != expected:
                raise ValueError("宠物候选校验失败")
            if name.endswith(".py"):
                files[name] = raw
            else:
                (Path(folder) / name).write_bytes(raw)
        if subprocess.check_output(["zig", "version"]).strip() != b"0.13.0":
            raise ValueError("请使用已核验的 Zig 0.13.0")
        (Path(folder) / "trial.c").write_bytes(
            (HERE / "core_test.c").read_bytes()
        )
        subprocess.run(
            [
                "zig",
                "cc",
                "-target",
                "arm-linux-musleabihf",
                "-static",
                "-O2",
                "-fdata-sections",
                "-ffunction-sections",
                "-Wl,--gc-sections",
                "-o",
                "epet",
                "trial.c",
                *UNITS,
            ],
            cwd=folder,
            check=True,
        )
        files["epet"] = (Path(folder) / "epet").read_bytes()
    paths = {
        "app/pet-go/" + k: (0o755 if k == "epet" else 0o644, v)
        for k, v in files.items()
    }
    paths["lab/cases.py"] = (0o644, (HERE / "cases.py").read_bytes())
    return functional_device.pack(paths, None)


def main() -> None:
    """Print redacted results without storing state or candidate modules."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--sources", required=True, type=Path)
    parser.add_argument("--socket", required=True, type=Path)
    parser.add_argument("--target", required=True)
    args = parser.parse_args()
    args.app = "pet-go"
    result = functional_device.collect(args, payload(args.sources))
    print(json.dumps(result, allow_nan=False))
    rows = result.get("sample", {}).get("result", {})
    if (
        result.get("exit") != 0
        or result["changed"]
        or result.get("aborted")
        or set(rows) != {"epet", "libvpet", "pymagotchi"}
        or any(len(r["raw"]) != 30 for r in rows.values())
    ):
        raise SystemExit(1)


if __name__ == "__main__":
    main()
