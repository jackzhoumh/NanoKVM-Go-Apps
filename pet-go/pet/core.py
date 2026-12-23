"""Value-only adapter for the pinned epet_core state and action functions."""

from __future__ import annotations

import ctypes
import hashlib
import math
import os
from pathlib import Path
import threading

from . import rules
from .rules import require

ROOT = Path(__file__).resolve().parents[1]
ARM = "1e83f1c5fe5274328675dbf922dab934f3436fae647e9d9baadba89034874523"
HOST = "8fc5efede1537d9258ab9921fef2f137821fe9e710b9d3349f1f097539ca3349"
VALUES = ctypes.c_float * 9
LOCK = threading.Lock()
FIELDS = ("food", "joy", "energy", "hygiene", "health")
REQUIRES = {
    "feed": "food",
    "snack": "food",
    "wash": "hygiene",
    "clean": "hygiene",
    "play": "joy",
    "stroke": "joy",
    "comfort": "joy",
    "drink": "water",
    "medicine": "health",
    "sleep": "energy",
    "wake": "energy",
}
DAY = 86400


def _load():
    """Open only the reviewed native code, never a path from user data."""
    machine = os.uname().machine
    if machine == "armv7l":
        path, expected = ROOT / "assets/bin/epet-armv7.so", ARM
    elif machine == "x86_64":
        path, expected = ROOT / "native/epet-x86_64.so", HOST
    else:
        raise rules.Invalid("设备架构不支持")
    require(path.resolve() == path and path.is_file(), "养成核心缺失")
    require(
        hashlib.sha256(path.read_bytes()).hexdigest() == expected,
        "养成核心校验失败",
    )
    step = ctypes.CDLL(str(path)).pet_step
    step.argtypes = (
        [ctypes.POINTER(ctypes.c_float)] + [ctypes.c_uint] * 6 + [ctypes.c_int]
    )
    step.restype = ctypes.c_int
    return step


def _display(state: dict) -> None:
    raw = state["raw"]
    state["needs"] = dict(
        food=round(100 - raw[0]),
        joy=round(raw[1]),
        energy=round(raw[2]),
        hygiene=round(raw[3]),
        health=round(raw[4]),
        water=state["water"],
    )
    age = state["ageSeconds"]
    state["stage"] = (
        "纪念"
        if not raw[7]
        else (
            "幼年"
            if age < DAY
            else (
                "少年"
                if age < 3 * DAY
                else "成年" if age < 30 * DAY else "老年"
            )
        )
    )
    state["asleep"] = bool(raw[6])
    state["alive"] = bool(raw[7])
    state["sick"] = bool(raw[8])
    state["waste"] = int(raw[5])


def validate(state: dict) -> None:
    """Reject corrupt or unsupported snapshots before applying any action."""
    require(type(state) is dict and state["version"] == 1)
    values = state["raw"]
    require(type(values) is list and len(values) == 9)
    require(
        all(
            type(v) in (int, float) and math.isfinite(v) and 0 <= v <= 100
            for v in values
        )
    )
    require(values[5] in range(5) and all(x in (0, 1) for x in values[6:]))
    require(bool(values[7]) == (values[4] > 0))
    for k, maximum in (
        ("seed", 2**32 - 1),
        ("ageSeconds", 2**63 - 1),
        ("phase", 59999),
        ("water", 100),
        ("waterRemainder", 899),
        ("affection", 100),
        ("training", 100),
        ("trips", 2**63 - 1),
    ):
        require(type(state[k]) is int and 0 <= state[k] <= maximum)
    for k in ("light", "immortal"):
        require(type(state[k]) is bool)
    require(type(state["cooldowns"]) is dict)
    for op, until in state["cooldowns"].items():
        require(op in rules.ACTIONS and type(until) is int and until >= 0)
    copy = state.copy()
    _display(copy)
    require(copy == state, "养成存档不一致")


class Provider:
    """One native provider. No native structure or pointer is serialized."""

    name = "epet_core"

    def __init__(self):
        self.step = _load()

    def _run(self, state, action, elapsed=0, enabled=31, protect=False):
        data = VALUES(*state["raw"])
        with LOCK:
            ok = self.step(
                data,
                len(data),
                state["seed"],
                state["phase"],
                elapsed,
                action,
                enabled,
                protect,
            )
        require(ok, "当前无法执行此动作")
        state["raw"] = list(data)
        state["phase"] = (state["phase"] + elapsed) % 60000

    def create(self, species: str, identity: str) -> dict:
        """Create the library's newborn with an independent per-pet seed."""
        require(species in rules.SPECIES)
        seed = int.from_bytes(
            hashlib.sha256(identity.encode()).digest()[:4], "big"
        )
        state = dict(
            version=1,
            raw=[0] * 9,
            phase=0,
            seed=seed or 1,
            ageSeconds=0,
            light=True,
            water=100,
            waterRemainder=0,
            affection=0,
            training=0,
            trips=0,
            cooldowns={},
            immortal=False,
        )
        self._run(state, 5)
        _display(state)
        return state

    def revive(self, previous: dict, uid: str, species: str) -> dict:
        """Use the upstream revival action with an independent new identity."""
        validate(previous)
        require(not previous["alive"])
        state = self.create(species, uid)
        state["raw"] = list(previous["raw"])
        self._run(state, 4)
        _display(state)
        return state

    @staticmethod
    def _flags(policy):
        return sum(1 << i for i, k in enumerate(FIELDS) if policy["needs"][k])

    def advance(
        self, pet: dict, age: int, needs: int, away: bool, policy: dict
    ) -> None:
        """Use the full trusted age but charge only the allowed care interval."""
        state = pet["state"]
        validate(state)
        if not state["alive"]:
            return
        require(0 <= needs <= age)
        state["ageSeconds"] += age
        if policy["needs"]["water"]:
            loss, state["waterRemainder"] = divmod(
                state["waterRemainder"] + needs, 900
            )
            state["water"] = max(0, state["water"] - loss)
        # The app clock is bounded per offline interval. An implausible online
        # interval must not trigger an unbounded run of native ticks.
        require(needs <= 7 * DAY, "请复核设备时钟")
        while needs:
            step = min(DAY, needs)
            self._run(
                state, 0, step, self._flags(policy), away or state["immortal"]
            )
            needs -= step
        _display(state)

    def apply(self, pet: dict, action: str, policy: dict) -> str:
        """Apply one authorized operation to the caller's disposable draft."""
        s = pet["state"]
        validate(s)
        require(s["alive"], "伙伴已进入纪念册")
        now = s["ageSeconds"]
        field = REQUIRES.get(action)
        require(not field or policy["needs"][field], "该需求已关闭")
        remaining = s["cooldowns"].get(action, 0) - now
        require(remaining <= 0, f"还需等待{remaining}秒")
        raw = s["raw"]
        if action in ("feed", "snack"):
            require(raw[0] >= 1, "已经吃饱了")
            require(not s["asleep"], "请先唤醒")
            self._run(s, 1, enabled=self._flags(policy))
        elif action == "play":
            require(not s["asleep"] and raw[2] >= 8, "请先休息")
            self._run(s, 2, enabled=self._flags(policy))
        elif action in ("clean", "wash"):
            self._run(s, 3, enabled=self._flags(policy))
        elif action == "drink":
            require(s["water"] < 100, "水分充足")
            s["water"] = min(100, s["water"] + 30)
        elif action in ("stroke", "comfort"):
            require(raw[1] < 100, "心情很好")
            raw[1] = min(100, raw[1] + (5 if action == "stroke" else 9))
        elif action == "medicine":
            require(s["sick"] or raw[4] < 40, "无需用药")
            raw[4] = min(100, raw[4] + 30)
            raw[8] = int(raw[4] < 55)
        elif action in ("sleep", "wake"):
            require(s["asleep"] != (action == "sleep"), "作息状态未变")
            raw[6] = int(action == "sleep")
        elif action == "light":
            s["light"] = not s["light"]
        elif action == "train":
            require(not s["asleep"] and s["training"] < 100, "暂时无法训练")
            s["training"] = min(100, s["training"] + 5)
        elif action == "travel":
            require(
                not s["asleep"] and raw[2] >= 15 and policy["needs"]["energy"],
                "请先恢复精力",
            )
            raw[2] -= 15
            s["trips"] += 1
        else:
            raise rules.Invalid()
        if action not in ("light", "wake", "sleep"):
            s["affection"] = min(100, s["affection"] + 1)
            s["cooldowns"][action] = now + (
                3600 if action == "medicine" else 30
            )
        _display(s)
        return "已完成" + rules.ACTIONS[action]


def selected() -> Provider:
    """Load exactly the selected epet_core adapter."""
    return Provider()
