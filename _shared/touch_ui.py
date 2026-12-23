"""Shared touchscreen viewport, hit-testing, paging, navigation and settings UI."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Any

try:
    from appbase import Rect
except ImportError:

    @dataclass(frozen=True)
    class Rect:
        """Fallback rectangle matching appbase.Rect when SDK is absent."""

        x: int
        y: int
        w: int
        h: int

        def contains(self, px: int, py: int) -> bool:
            return (
                self.x <= px < self.x + self.w
                and self.y <= py < self.y + self.h
            )

        @property
        def cx(self) -> int:
            return self.x + self.w // 2

        @property
        def cy(self) -> int:
            return self.y + self.h // 2


MIN_BTN_W = 48
MIN_BTN_H = 40
MIN_KEY_W = 36
MIN_KEY_H = 36
MIN_GAP = 4
MAX_NORMAL_COLS = 3
MAX_KEY_COLS = 4
EDGE_MARGIN = 40
FRAME_HEIGHT = 240
HEADER_HEIGHT = 20
ROW_Y = (20, 64, 108, 152, 196)
NAV_Y = 196
ACTION_Y = 152

SETTINGS_GROUPS: tuple[tuple[str, str], ...] = (
    ("运行设置", "set:runtime"),
    ("网页访问", "set:web"),
    ("存储日志", "set:storage"),
    ("启动检查", "set:startup"),
    ("功能设置", "set:features"),
    ("应用维护", "set:maintenance"),
)

CHAR_ALPHABET = (
    "abcdefghijklmnopqrstuvwxyz"
    "ABCDEFGHIJKLMNOPQRSTUVWXYZ"
    "0123456789"
    "-_.,/+@=:!#$%&*?~"
)
NUMERIC_ROWS: tuple[tuple[tuple[str, str], ...], ...] = (
    (("1", "key:1"), ("2", "key:2"), ("3", "key:3"), ("删", "key:del")),
    (("4", "key:4"), ("5", "key:5"), ("6", "key:6"), ("清", "key:clr")),
    (("7", "key:7"), ("8", "key:8"), ("9", "key:9"), ("0", "key:0")),
)


def visible_area(
    width: int, height: int, rotate: int, phys_w: int = 284
) -> Rect:
    """Computes visible logical bounds, excluding the 14 px hidden bezel."""
    angle = rotate % 360
    if phys_w == 284 and {width, height} == {284, 240}:
        if angle == 0:
            return Rect(14, 0, width - 14, height)
        if angle == 90:
            return Rect(0, 0, width, height - 14)
        if angle == 180:
            return Rect(0, 0, width - 14, height)
        if angle == 270:
            return Rect(0, 14, width, height - 14)
    return Rect(0, 0, width, height)


@dataclass(frozen=True)
class Viewport:
    """Safe interactive region honoring 40 px left/right host exit margins."""

    area: Rect
    safe_left: int
    safe_right: int
    usable_w: int
    top: int
    height: int

    @classmethod
    def from_context(cls, ctx: Any) -> Viewport:
        """Builds viewport geometry from an SDK AppContext."""
        fb = ctx.fb
        area = visible_area(
            ctx.width, ctx.height, fb.rotate, getattr(fb, "phys_w", 284)
        )
        safe_left = area.x + EDGE_MARGIN
        safe_right = area.x + area.w - EDGE_MARGIN
        usable_w = min(190, max(0, safe_right - safe_left))
        frame_h = min(FRAME_HEIGHT, area.h)
        top = area.y + (area.h - frame_h) // 2
        return cls(
            area=area,
            safe_left=safe_left,
            safe_right=safe_right,
            usable_w=usable_w,
            top=top,
            height=frame_h,
        )

    @property
    def cx(self) -> int:
        return self.area.cx

    @property
    def left(self) -> int:
        return self.area.cx - self.usable_w // 2

    def y(self, offset: int) -> int:
        """Converts a 0..240 layout Y offset into logical framebuffer Y."""
        return self.top + offset

    def in_safe_zone(self, px: int, py: int) -> bool:
        """Returns True iff point lies inside visible and non-edge bounds."""
        return (
            self.safe_left <= px < self.safe_right
            and self.area.y <= py < self.area.y + self.area.h
        )


def row_rects(
    vp: Viewport,
    y_offset: int,
    cols: int,
    *,
    height: int | None = None,
    gap: int = MIN_GAP,
    kind: str = "normal",
) -> list[Rect]:
    """Calculates centered button rects enforcing mandatory minimum bounds.

    Args:
        vp: Active screen viewport.
        y_offset: Top coordinate relative to vp.top (0..240 frame).
        cols: Number of buttons in the row.
        height: Button height in pixels (defaults to 40 normal, 36 key).
        gap: Horizontal gap between adjacent buttons (>= 4 px).
        kind: Either "normal" (<= 3 cols, >= 48x40) or "key" (<= 4 cols, >= 36x36).

    Returns:
        List of Rect instances strictly inside vp's safe interactive region.

    Raises:
        ValueError: If column count, gap, width or height violates limits.
    """
    is_key = kind == "key"
    max_cols = MAX_KEY_COLS if is_key else MAX_NORMAL_COLS
    min_w = MIN_KEY_W if is_key else MIN_BTN_W
    min_h = MIN_KEY_H if is_key else MIN_BTN_H
    btn_h = min_h if height is None else height
    if not 1 <= cols <= max_cols:
        raise ValueError(f"invalid column count {cols} for {kind}")
    if gap < MIN_GAP:
        raise ValueError(f"gap {gap} below minimum {MIN_GAP}")
    if btn_h < min_h:
        raise ValueError(f"height {btn_h} below minimum {min_h}")
    avail = vp.usable_w - gap * (cols - 1)
    btn_w = avail // cols
    if btn_w < min_w:
        raise ValueError(f"width {btn_w} below minimum {min_w}")
    total_w = cols * btn_w + gap * (cols - 1)
    start_x = vp.cx - total_w // 2
    abs_y = vp.y(y_offset)
    rects = [
        Rect(start_x + i * (btn_w + gap), abs_y, btn_w, btn_h)
        for i in range(cols)
    ]
    if (
        rects[0].x < vp.safe_left
        or rects[-1].x + rects[-1].w > vp.safe_right
        or abs_y < vp.area.y
        or abs_y + btn_h > vp.area.y + vp.area.h
    ):
        raise ValueError("row rects exceed safe visible bounds")
    return rects


def stepper_rects(
    vp: Viewport, y_offset: int, *, height: int = MIN_BTN_H
) -> tuple[Rect, Rect, Rect]:
    """Returns (minus_rect, center_label_rect, plus_rect) with >= 48x40 buttons."""
    left, center, right = row_rects(vp, y_offset, 3, height=height)
    return left, center, right


@dataclass(frozen=True)
class HitTarget:
    """One rendered interactive button and its associated action token."""

    rect: Rect
    action: str
    label: str = ""
    kind: str = "normal"
    enabled: bool = True


class HitMap:
    """Single source of truth for rendered button rects and touch hit tests."""

    def __init__(self) -> None:
        self.targets: list[HitTarget] = []

    def clear(self) -> None:
        """Clears all active hitboxes immediately (e.g. before page switch)."""
        self.targets.clear()

    def add(
        self,
        rect: Rect,
        action: str,
        *,
        label: str = "",
        kind: str = "normal",
        enabled: bool = True,
    ) -> Rect:
        """Registers a rendered button rect."""
        self.targets.append(
            HitTarget(
                rect=rect,
                action=action,
                label=label,
                kind=kind,
                enabled=enabled,
            )
        )
        return rect

    def hit(self, px: int, py: int, vp: Viewport | None = None) -> str | None:
        """Resolves a tap coordinate to an enabled action, honoring safe zone."""
        if vp is not None and not vp.in_safe_zone(px, py):
            return None
        for item in self.targets:
            if item.enabled and item.rect.contains(px, py):
                return item.action
        return None

    def audit(self, vp: Viewport) -> list[str]:
        """Checks every registered button for size, margin, overlap and gap."""
        issues: list[str] = []
        for idx, item in enumerate(self.targets):
            r = item.rect
            min_w = MIN_KEY_W if item.kind == "key" else MIN_BTN_W
            min_h = MIN_KEY_H if item.kind == "key" else MIN_BTN_H
            if r.w < min_w or r.h < min_h:
                issues.append(
                    f"size {item.action} {r.w}x{r.h} < {min_w}x{min_h}"
                )
            if (
                r.x < vp.safe_left
                or r.x + r.w > vp.safe_right
                or r.y < vp.area.y
                or r.y + r.h > vp.area.y + vp.area.h
            ):
                issues.append(f"bounds {item.action} {r}")
            for other in self.targets[idx + 1 :]:
                o = other.rect
                dx = max(0, o.x - (r.x + r.w), r.x - (o.x + o.w))
                dy = max(0, o.y - (r.y + r.h), r.y - (o.y + o.h))
                if dx == 0 and dy == 0:
                    issues.append(f"overlap {item.action} & {other.action}")
                elif (dx == 0 and dy < MIN_GAP) or (dy == 0 and dx < MIN_GAP):
                    issues.append(
                        f"gap {item.action} & {other.action} ({dx},{dy})"
                    )
        return issues


class Pager:
    """Cyclic pagination helpers for menus, details, reviews and lists."""

    @staticmethod
    def total_pages(count: int, per_page: int) -> int:
        """Returns at least 1 page even for empty lists."""
        if count <= 0 or per_page <= 0:
            return 1
        return (count + per_page - 1) // per_page

    @staticmethod
    def clamp(page: int, count: int, per_page: int) -> int:
        """Clamps page index into valid range after dynamic list changes."""
        total = Pager.total_pages(count, per_page)
        if page < 0:
            return 0
        if page >= total:
            return total - 1
        return page

    @staticmethod
    def step(page: int, count: int, per_page: int, delta: int) -> int:
        """Advances page cyclically modulo total pages."""
        total = Pager.total_pages(count, per_page)
        if total <= 1:
            return 0
        return (Pager.clamp(page, count, per_page) + delta) % total

    @staticmethod
    def slice_items(
        items: Sequence[Any], page: int, per_page: int
    ) -> tuple[list[Any], int, int]:
        """Returns (visible_items, clamped_page, total_pages)."""
        total = Pager.total_pages(len(items), per_page)
        clamped = Pager.clamp(page, len(items), per_page)
        start = clamped * per_page
        return list(items[start : start + per_page]), clamped, total

    @staticmethod
    def header(title: str, page: int, total: int) -> str:
        """Formats page indicator when multiple pages exist."""
        return f"{title} {page + 1}/{total}" if total > 1 else title

    @staticmethod
    def nav_row(
        total: int,
        *,
        prev_action: str = "nav:prev",
        back_action: str = "nav:back",
        next_action: str = "nav:next",
    ) -> list[tuple[str, str]]:
        """Returns fixed navigation row: hides prev/next on single/empty page."""
        if total > 1:
            return [
                ("上页", prev_action),
                ("返回", back_action),
                ("下页", next_action),
            ]
        return [("返回", back_action)]


@dataclass
class NavEntry:
    """One level in the touchscreen navigation history."""

    screen: str
    page: int = 0
    selected: Any = None
    state: dict[str, Any] = field(default_factory=dict)


class NavStack:
    """Tracks caller screen, page index, selection and draft state."""

    def __init__(self, root: str = "home") -> None:
        self.entries: list[NavEntry] = [NavEntry(root)]

    @property
    def current(self) -> NavEntry:
        return self.entries[-1]

    def push(
        self,
        screen: str,
        *,
        page: int = 0,
        selected: Any = None,
        state: dict[str, Any] | None = None,
    ) -> NavEntry:
        """Enters a child screen, preserving the caller's exact state."""
        entry = NavEntry(
            screen=screen,
            page=max(0, page),
            selected=selected,
            state=dict(state) if state else {},
        )
        self.entries.append(entry)
        return entry

    def replace(
        self,
        screen: str,
        *,
        page: int = 0,
        selected: Any = None,
        state: dict[str, Any] | None = None,
    ) -> NavEntry:
        """Replaces top entry without growing back history."""
        entry = NavEntry(
            screen=screen,
            page=max(0, page),
            selected=selected,
            state=dict(state) if state else {},
        )
        self.entries[-1] = entry
        return entry

    def reset(
        self,
        screen: str = "home",
        *,
        page: int = 0,
        selected: Any = None,
        state: dict[str, Any] | None = None,
    ) -> NavEntry:
        """Resets stack to a single root entry."""
        entry = NavEntry(
            screen=screen,
            page=max(0, page),
            selected=selected,
            state=dict(state) if state else {},
        )
        self.entries = [entry]
        return entry

    def pop(self, default: str = "home") -> NavEntry:
        """Returns to the exact caller screen, page, selection and draft."""
        if len(self.entries) > 1:
            self.entries.pop()
            return self.entries[-1]
        return self.reset(default)

    def flip(self, delta: int, total: int) -> int:
        """Changes current page cyclically without adding a back level."""
        if total <= 1:
            self.current.page = 0
        else:
            cur = min(max(0, self.current.page), total - 1)
            self.current.page = (cur + delta) % total
        return self.current.page

    def clamp(self, count: int, per_page: int) -> int:
        """Clamps current page after dynamic data updates."""
        self.current.page = Pager.clamp(self.current.page, count, per_page)
        return self.current.page


class ReviewGate:
    """Tracks reviewed pages so confirm stays separate from cyclic nav."""

    def __init__(self) -> None:
        self.seen: set[int] = set()

    def reset(self) -> None:
        self.seen.clear()

    def visit(self, page: int, total: int) -> None:
        if total <= 0:
            self.seen.clear()
            return
        self.seen = {p for p in self.seen if 0 <= p < total}
        if 0 <= page < total:
            self.seen.add(page)

    def ready(self, total: int) -> bool:
        return total <= 1 or len(self.seen) >= total


def settings_home_rows() -> list[tuple[int, list[tuple[str, str]], str]]:
    """Returns canonical 5-row unified settings home layout.

    Each tuple is (y_offset, [(label, action), ...], style).
    """
    return [
        (ROW_Y[0], [SETTINGS_GROUPS[0], SETTINGS_GROUPS[1]], "normal"),
        (ROW_Y[1], [SETTINGS_GROUPS[2], SETTINGS_GROUPS[3]], "normal"),
        (ROW_Y[2], [SETTINGS_GROUPS[4], SETTINGS_GROUPS[5]], "normal"),
        (ROW_Y[3], [("完全退出", "set:quit")], "danger"),
        (ROW_Y[4], [("返回", "nav:back")], "nav"),
    ]


def runtime_confirm_lines(
    field: str, current: bool, extra_impact: str = ""
) -> tuple[str, list[str]]:
    """Formats standardized before/after confirmation lines for run switches."""
    is_auto = field == "autoStartEnabled"
    label = "开机自启" if is_auto else "后台运行"
    before = "开启" if current else "关闭"
    after = "关闭" if current else "开启"
    if is_auto:
        impact = (
            "下次开机不自动启动服务"
            if current
            else "下次开机自动启动并等待首次使用"
        )
    else:
        impact = (
            "退出触屏且无网页后停服"
            if current
            else "退出界面后继续在后台运行"
        )
    lines = [f"{label} {before} -> {after}", impact]
    if extra_impact:
        lines.append(extra_impact)
    return f"确认修改{label}", lines


def quit_confirm_lines(
    active_task: str, web_clients: int, impacts: Sequence[str]
) -> list[str]:
    """Formats standardized complete-quit confirmation details."""
    lines = [
        f"当前任务 {active_task or '空闲'}",
        f"在线网页 {max(0, int(web_clients))} 个",
    ]
    lines.extend(impacts)
    lines.append("保留配置自启与后台偏好")
    return lines


class CharKeyboard:
    """4-column paged touchscreen keyboard complying with >=36x36 key bounds."""

    def __init__(
        self,
        title: str,
        value: str = "",
        *,
        numeric: bool = False,
        max_len: int = 128,
        masked: bool = False,
    ) -> None:
        self.title = title
        self.value = value
        self.numeric = numeric
        self.max_len = max_len
        self.masked = masked
        self.page = 0

    @property
    def total_pages(self) -> int:
        if self.numeric:
            return 1
        return Pager.total_pages(len(CHAR_ALPHABET), 12)

    def header(self) -> str:
        return Pager.header(self.title, self.page, self.total_pages)

    def preview(self, limit: int = 18) -> str:
        text = "*" * len(self.value) if self.masked else self.value
        return text[-limit:] if text else "(空)"

    def key_rows(self) -> list[tuple[int, list[tuple[str, str]]]]:
        """Returns 3 rows of 4 keys at y=35, 75, 115 (height 36, gap 4)."""
        if self.numeric:
            return [
                (35, list(NUMERIC_ROWS[0])),
                (75, list(NUMERIC_ROWS[1])),
                (115, list(NUMERIC_ROWS[2])),
            ]
        chars, self.page, _ = Pager.slice_items(
            CHAR_ALPHABET, self.page, 12
        )
        rows = []
        for idx, y in enumerate((35, 75, 115)):
            chunk = chars[idx * 4 : (idx + 1) * 4]
            if chunk:
                rows.append((y, [(ch, "key:" + ch) for ch in chunk]))
        return rows

    def action_rows(
        self,
    ) -> list[tuple[int, list[tuple[str, str]], str]]:
        """Returns edit/confirm row (y=155) and nav row (y=199), height 40."""
        if self.numeric:
            return [
                (155, [("返回", "kb:cancel"), ("完成", "kb:done")], "action"),
            ]
        return [
            (
                155,
                [
                    ("删除", "key:del"),
                    ("清空", "key:clr"),
                    ("完成", "kb:done"),
                ],
                "action",
            ),
            (
                199,
                Pager.nav_row(
                    self.total_pages,
                    prev_action="kb:prev",
                    back_action="kb:cancel",
                    next_action="kb:next",
                ),
                "nav",
            ),
        ]

    def act(self, action: str) -> str | None:
        """Handles a keyboard tap. Returns 'done', 'cancel', or None."""
        if action == "kb:prev":
            self.page = Pager.step(self.page, len(CHAR_ALPHABET), 12, -1)
        elif action == "kb:next":
            self.page = Pager.step(self.page, len(CHAR_ALPHABET), 12, 1)
        elif action == "kb:done":
            return "done"
        elif action == "kb:cancel":
            return "cancel"
        elif action == "key:del":
            self.value = self.value[:-1]
        elif action == "key:clr":
            self.value = ""
        elif action.startswith("key:"):
            ch = action[4:]
            if len(self.value) < self.max_len and (
                not self.numeric or ch.isdigit()
            ):
                self.value += ch
        return None
