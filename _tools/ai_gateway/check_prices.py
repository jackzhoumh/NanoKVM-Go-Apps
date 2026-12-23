"""Recompute the standard tariff bounds using the locked Go data file."""

import json
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
APP = ROOT / "ai-dashboard"


def main() -> None:
    """Require the original verified feed and compare the entire projection."""
    sys.path.insert(0, str(APP))
    from dashboard import fees

    env = os.environ | dict(GOWORK="off", GOTOOLCHAIN="local", GOFLAGS="")
    subprocess.run(
        ["go", "mod", "verify"], cwd=APP / "native", env=env, check=True
    )
    module = json.loads(
        subprocess.check_output(
            [
                "go",
                "list",
                "-mod=readonly",
                "-m",
                "-json",
                "github.com/pydantic/genai-prices/packages/go",
            ],
            cwd=APP / "native",
            env=env,
        )
    )
    if module["Version"] != fees.VERSION or "Replace" in module:
        raise ValueError("价目来源未锁定")
    src = Path(module["Dir"]) / "internal/data/prices.json"
    digest, expected = fees.parse(src.read_bytes())
    if digest != fees.BUNDLED_SHA256:
        raise ValueError("内置价格摘要不符")
    if expected != fees.load()[1]:
        raise ValueError("单价上限与锁定数据不匹配")
    print("已核对模型上限", sum(map(len, expected.values())))


if __name__ == "__main__":
    main()
