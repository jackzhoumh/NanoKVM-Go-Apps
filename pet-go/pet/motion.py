"""Shared pose channels for original Pet characters.

Rows give the label, period in ms, forward and vertical reach, body roll,
head pitch, head yaw, limb swing, eyelid closure and a prop label. Angles
are in degrees. Rendering these rows never commits a care event.
"""

from . import rules

POSES = (
    ("待机", 3000, 0, 2, 2, 3, 6, 3, 0, ""),
    ("伸展", 2200, 0, 7, -4, -20, 0, 65, 50, ""),
    ("打哈欠", 2600, 0, 3, 0, -29, 4, 18, 90, "哈"),
    ("整理身体", 1250, 1, -3, 8, 32, 31, 38, 40, ""),
    ("环顾", 2700, 3, 0, 2, -6, 56, 0, 0, ""),
    ("打盹", 2100, 0, -3, 6, 22, 0, -9, 80, "Z"),
    ("熟睡", 3500, 0, -6, 22, 8, 0, -18, 100, "ZZ"),
    ("醒来", 1600, 0, 8, 0, -18, 12, 31, 70, "早"),
    ("慢行", 1700, 15, 3, 3, 4, 9, 24, 0, ""),
    ("快跑", 760, 21, 7, 9, 20, 5, 55, 0, ""),
    ("跃起", 1340, 0, 13, 2, -13, 4, 70, 0, ""),
    ("转身", 1760, 6, 0, 6, 0, 35, 14, 0, ""),
    ("靠近", 2100, 9, 5, 0, -7, -14, 20, 0, ""),
    ("退让", 1480, -15, -4, -8, -10, 21, -16, 0, ""),
    ("躲藏", 2200, -8, -12, 15, 34, -20, 40, 60, "草"),
    ("探索", 2450, 14, -5, -6, 22, 42, 12, 0, "叶"),
    ("吃主食", 1150, 0, -5, 0, 31, 0, 32, 30, "饭"),
    ("吃零食", 840, 3, 3, 9, 15, 7, 44, 42, "果"),
    ("饮水", 1750, 0, -7, -4, 38, 0, 4, 20, "水"),
    ("拒食", 920, -10, 0, 0, -8, 42, -19, 60, "饭"),
    ("洗浴", 1420, 2, 5, 15, 9, 16, 52, 82, "泡"),
    ("清洁", 1270, 10, -4, 13, 28, -11, 62, 18, "扫"),
    ("服药", 1850, -2, 2, -9, -23, 0, 30, 86, "药"),
    ("康复", 2140, 0, 9, 7, -11, 4, 56, 13, "+"),
    ("欢呼", 920, 0, 11, 4, -15, 1, 92, 44, "!"),
    ("委屈", 2350, 0, -7, 13, 17, -6, 28, 46, "泪"),
    ("生气", 650, 2, 4, 6, 12, 13, -28, 51, "!"),
    ("害怕", 520, -5, -3, 4, -4, 16, 36, 4, "怕"),
    ("惊讶", 1590, -2, 9, -9, -22, 1, 12, 0, "!"),
    ("好奇", 2550, 7, 3, 16, 2, 24, 9, 0, "?"),
    ("困倦", 3240, 0, -2, 5, 25, 10, -2, 73, "困"),
    ("生病", 2820, 1, -6, -8, 10, 4, -7, 83, "+"),
    ("招呼", 1310, 5, 4, 9, -8, 12, 71, 10, "嗨"),
    ("依偎", 2530, 13, -3, -21, 6, -14, 31, 91, ""),
    ("回应抚摸", 1690, 0, 6, 18, -23, 12, 16, 92, "心"),
    ("邀请", 1680, 8, 0, -6, 26, 9, 57, 12, "玩"),
    ("追逐", 860, 24, 6, 12, 12, 29, 46, 1, "球"),
    ("赠礼", 1950, 7, 2, 4, 17, -5, 26, 16, "礼"),
    ("分享", 1920, 12, -2, 2, 11, 17, 32, 10, "果"),
    ("告别", 2070, -16, 3, -6, -4, 32, 79, 3, "再见"),
    ("抛接", 1440, 2, 6, 0, -25, 0, 59, 0, "球"),
    ("扑击", 1220, 19, 10, 11, 23, 0, 80, 8, "叶"),
    ("吹泡泡", 2050, 0, 1, 7, -17, 10, -4, 31, "泡"),
    ("跟拍", 930, 3, 7, 17, 13, 14, 37, 32, "拍"),
    ("寻宝", 1830, 12, -7, -13, 30, 22, 44, 0, "宝"),
    ("解谜", 2830, 2, 0, 12, 15, 30, 34, 24, "?"),
    ("庆祝胜利", 1210, 5, 12, 14, -26, 1, 88, 57, "星"),
    ("失败反应", 2370, -8, -9, -11, 24, 0, -23, 95, "唉"),
)
EVENTS = {
    "feed": 16,
    "snack": 17,
    "drink": 18,
    "wash": 20,
    "clean": 21,
    "medicine": 22,
    "play": 24,
    "sleep": 6,
    "wake": 7,
    "stroke": 34,
    "comfort": 33,
    "social": 36,
    "gift": 37,
    "celebrate": 24,
    "travel": 15,
    "buy": 37,
    "claim": 46,
    "pair": 33,
    "adopt": 32,
    "daily": 46,
    "letter": 29,
    "train": 43,
}
FRAMES = {
    "fox": (1.06, 0.92),
    "cat": (1.0, 1.04),
    "rabbit": (1.18, 0.83),
    "dog": (1.07, 0.87),
    "bear": (0.76, 1.24),
    "parrot": (1.28, 0.80),
    "fish": (0.78, 1.17),
    "dolphin": (1.14, 0.97),
    "turtle": (0.62, 1.34),
    "gecko": (0.69, 0.89),
    "dragon": (1.13, 1.12),
    "unicorn": (1.10, 1.03),
}


def pose(kind: str, index: int) -> list:
    """Return the shared species-adjusted keyframe and timing parameters."""
    rules.require(
        kind in FRAMES and type(index) is int and 0 <= index < len(POSES)
    )
    values = list(POSES[index])
    lift, speed = FRAMES[kind]
    values[1] = round(values[1] * speed)
    values[3] = round(values[3] * lift)
    return values


def decision(family: dict, pet: dict, now: int) -> tuple[int, str]:
    """Choose a visible action without advancing time or consuming items."""
    state = pet["state"]
    if not state["alive"] or state["sick"]:
        return 31, "需要照料" if state["alive"] else "纪念伙伴"
    if pet["life"]["egg"]:
        return 0, "等待孵化"
    if state["asleep"] or pet["paused"] or family["vacation"]:
        return 6, "睡眠中" if state["asleep"] else "养成暂停"
    if pet["life"]["tripEnd"]:
        return 15, "正在旅行"
    if family["events"]:
        last = family["events"][0]
        time_at = last.get("at", 0)
        if (
            last["petId"] == family["current"]
            and type(time_at) is int
            and now - time_at in range(6)
        ):
            return EVENTS.get(last.get("op"), 0), "刚完成互动"
    if family["game"]:
        return 40, "正在游戏"

    # A choice is stable for a given pet and interval, even after reconnects.
    # Only non-consuming poses participate. Sleep and care are separate writes.
    policy = rules.effective(family, pet)
    auto = policy["auto"]
    needs = state["needs"]
    traits = pet["life"]["genes"]
    experience = pet["life"]["experience"] if pet["life"]["learning"] else {}
    choices = [(0, "安静休息", 20)]
    energy = needs["energy"] if policy["needs"]["energy"] else 50
    if auto["nap"] and energy < 40:
        choices.append((5, "精力不足 想打盹", 2 * (60 - energy)))
    if auto["wander"] and energy >= 30:
        weight = 12 + energy // 3 + experience.get("travel", 0) // 5
        if traits["temper"] in (1, 3, 4):
            weight += 25
        # Species preferences change the probability, never the core clock.
        habitat = {
            "fish": 1, "dolphin": 1, "turtle": 1, "dragon": 2,
            "cat": 2, "gecko": 2,
        }.get(pet["kind"], 0)
        local = habitat == family["scene"]
        if local:
            weight += 15
        if state["ageSeconds"] - pet["life"]["lastFeedback"].get(
            "travel", -600
        ) < 600:
            weight //= 2
        choices.append((15, "喜欢这里 去探索" if local else "精力充足 去探索", weight))
    if auto["greet"]:
        low = policy["needs"]["joy"] and needs["joy"] < 45
        weight = 15 + experience.get("stroke", 0) // 4
        if traits["temper"] == 2:
            weight += 25
        choices.append((35 if low else 32, "想一起玩" if low else "向你问好",
                        weight + (60 if low else 0)))
    slot = state["ageSeconds"] // 30
    total = sum(item[2] for item in choices)
    # Use a separate deterministic draw. The core's saved seed is unchanged.
    ticket = ((state["seed"] ^ (slot * 2654435761)) & 0xffffffff) % total
    for index, reason, weight in choices:
        if ticket < weight:
            return index, reason
        ticket -= weight
    return 0, "安静休息"


def current(family: dict, pet: dict, now: int) -> int:
    """Resolve the current pose for consumers that need only its index."""
    return decision(family, pet, now)[0]
