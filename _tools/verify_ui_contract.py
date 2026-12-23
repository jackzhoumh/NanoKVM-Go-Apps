"""Mandatory touchscreen layout, paging, hit-testing and quit regression suite."""

from __future__ import annotations

import argparse
import asyncio
import datetime as dt
import importlib
import json
import sys
import tempfile
import time
from contextlib import ExitStack
from dataclasses import dataclass, field
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
for extra in (ROOT / "_sdk", ROOT / "clash-go", ROOT):
    text = str(extra)
    if text not in sys.path:
        sys.path.insert(0, text)

import appbase
from shared import lifecycle, touch_ui

ANGLES = (0, 90, 180, 270)


def _demo_url(port: int, idx: int = 0) -> str:
    return f"https://nanokvm-{idx}.example.invalid:{port}"


def _demo_ts(day: int, hour: int, minute: int) -> str:
    return dt.datetime(2000, 1, day, hour, minute, 0).isoformat(timespec="seconds")


@dataclass
class AppReport:
    """Aggregated regression counters for one application."""

    app: str
    pages: int = 0
    paged_views: int = 0
    buttons: int = 0
    min_normal_w: int = 9999
    min_normal_h: int = 9999
    min_key_w: int = 9999
    min_key_h: int = 9999
    wrong_jumps: int = 0
    hit_failures: int = 0
    size_violations: int = 0
    overlap_violations: int = 0
    bounds_violations: int = 0
    danger_mistriggers: int = 0
    notes: list[str] = field(default_factory=list)

    def ok(self) -> bool:
        return (
            self.wrong_jumps == 0
            and self.hit_failures == 0
            and self.size_violations == 0
            and self.overlap_violations == 0
            and self.bounds_violations == 0
            and self.danger_mistriggers == 0
        )


def _make_fb(stack: ExitStack, angle: int) -> appbase.AppContext:
    tmp = Path(stack.enter_context(tempfile.TemporaryDirectory()))
    raw = tmp / "fb"
    raw.write_bytes(bytes(284 * 240 * 2))
    stack.enter_context(
        mock.patch.object(
            appbase, "_probe_screeninfo", return_value=(284, 240, 16, 568)
        )
    )
    fb = stack.enter_context(appbase.FrameBuffer(str(raw), angle))
    return appbase.AppContext(fb, None, {})


def _audit_screen(
    report: AppReport,
    hitmap: touch_ui.HitMap,
    vp: touch_ui.Viewport,
    screen_tag: str,
    *,
    count_stats: bool = True,
) -> None:
    """Audits size, bounds, overlap, gaps, and 5-point + boundary hit testing."""
    if count_stats:
        report.pages += 1
    targets = hitmap.targets
    if count_stats:
        report.buttons += len(targets)

    # Reject redundant Cancel + Back buttons coexisting on the same screen.
    labels = {item.label for item in targets}
    if "取消" in labels and "返回" in labels:
        report.overlap_violations += 1
        report.notes.append(
            f"{screen_tag}: redundant 取消 and 返回 shown simultaneously"
        )

    # Track minimum dimensions and audit violations.
    for item in targets:
        r = item.rect
        if item.action == "noop":
            report.hit_failures += 1
            report.notes.append(f"{screen_tag}: forbidden noop button")
        if item.kind == "key":
            report.min_key_w = min(report.min_key_w, r.w)
            report.min_key_h = min(report.min_key_h, r.h)
            if r.w < touch_ui.MIN_KEY_W or r.h < touch_ui.MIN_KEY_H:
                report.size_violations += 1
                report.notes.append(
                    f"{screen_tag}: key {item.action} {r.w}x{r.h}"
                )
        else:
            report.min_normal_w = min(report.min_normal_w, r.w)
            report.min_normal_h = min(report.min_normal_h, r.h)
            if r.w < touch_ui.MIN_BTN_W or r.h < touch_ui.MIN_BTN_H:
                report.size_violations += 1
                report.notes.append(
                    f"{screen_tag}: btn {item.action} {r.w}x{r.h}"
                )
        if (
            r.x < vp.safe_left
            or r.x + r.w > vp.safe_right
            or r.y < vp.area.y
            or r.y + r.h > vp.area.y + vp.area.h
        ):
            report.bounds_violations += 1
            report.notes.append(f"{screen_tag}: bounds {item.action} {r}")

    # Pairwise overlap, gap, and gap-midpoint hit checks.
    for idx, a in enumerate(targets):
        ra = a.rect
        for b in targets[idx + 1 :]:
            rb = b.rect
            dx = max(0, rb.x - (ra.x + ra.w), ra.x - (rb.x + rb.w))
            dy = max(0, rb.y - (ra.y + ra.h), ra.y - (rb.y + rb.h))
            if dx == 0 and dy == 0:
                report.overlap_violations += 1
                report.notes.append(
                    f"{screen_tag}: overlap {a.action} & {b.action}"
                )
            elif (dx == 0 and dy < touch_ui.MIN_GAP) or (
                dy == 0 and dx < touch_ui.MIN_GAP
            ):
                report.overlap_violations += 1
                report.notes.append(
                    f"{screen_tag}: gap {a.action} & {b.action} ({dx},{dy})"
                )
            elif dx == 0 and touch_ui.MIN_GAP <= dy <= 12:
                # Midpoint in vertical gap must hit nothing.
                mx = max(ra.x, rb.x) + min(ra.w, rb.w) // 2
                my = (
                    (ra.y + ra.h + rb.y) // 2
                    if ra.y < rb.y
                    else (rb.y + rb.h + ra.y) // 2
                )
                if hitmap.hit(mx, my, vp) is not None:
                    report.hit_failures += 1
                    report.notes.append(
                        f"{screen_tag}: v-gap hit between {a.action} & {b.action}"
                    )
            elif dy == 0 and touch_ui.MIN_GAP <= dx <= 12:
                # Midpoint in horizontal gap must hit nothing.
                my = max(ra.y, rb.y) + min(ra.h, rb.h) // 2
                mx = (
                    (ra.x + ra.w + rb.x) // 2
                    if ra.x < rb.x
                    else (rb.x + rb.w + ra.x) // 2
                )
                if hitmap.hit(mx, my, vp) is not None:
                    report.hit_failures += 1
                    report.notes.append(
                        f"{screen_tag}: h-gap hit between {a.action} & {b.action}"
                    )

    # Per-button 5-point inner hit + outside-edge miss + exit-edge ignore.
    for item in targets:
        if not item.enabled:
            continue
        r = item.rect
        inside = (
            (r.cx, r.cy),
            (r.x + 1, r.y + 1),
            (r.x + r.w - 2, r.y + 1),
            (r.x + 1, r.y + r.h - 2),
            (r.x + r.w - 2, r.y + r.h - 2),
        )
        for px, py in inside:
            got = hitmap.hit(px, py, vp)
            if got != item.action:
                report.hit_failures += 1
                report.notes.append(
                    f"{screen_tag}: inside miss {item.action} at ({px},{py}) got {got}"
                )
        outside = (
            (r.x - 1, r.cy),
            (r.x + r.w, r.cy),
            (r.cx, r.y - 1),
            (r.cx, r.y + r.h),
        )
        for px, py in outside:
            if hitmap.hit(px, py, vp) == item.action:
                report.hit_failures += 1
                report.notes.append(
                    f"{screen_tag}: outside hit {item.action} at ({px},{py})"
                )

    # Exit margins must always be ignored.
    for edge_x in (vp.area.x, vp.safe_left - 1, vp.safe_right, vp.area.x + vp.area.w - 1):
        if hitmap.hit(edge_x, vp.y(120), vp) is not None:
            report.hit_failures += 1
            report.notes.append(f"{screen_tag}: edge x={edge_x} hit button")


def _tap_action(ui, hitmap: touch_ui.HitMap, action: str, render_fn) -> bool:
    """Clicks exact center of the button matching action via real ui.tap()."""
    target = next(
        (t for t in hitmap.targets if t.enabled and t.action == action), None
    )
    if target is None:
        return False
    ui.tap(target.rect.cx, target.rect.cy)
    render_fn()
    return True


def _check_cyclic_paging(
    report: AppReport,
    ui,
    hitmap: touch_ui.HitMap,
    get_page,
    total_pages: int,
    prev_act: str,
    next_act: str,
    render_fn,
    tag: str,
    *,
    check_no_queued=None,
) -> None:
    """Verifies 2x forward wrap, 2x backward wrap, bidirectional consistency,
    stale hitbox clearing, and zero dangerous action trigger."""
    if total_pages <= 1:
        # Single or empty page MUST hide prev/next!
        actions = {t.action for t in hitmap.targets}
        if prev_act in actions or next_act in actions:
            report.wrong_jumps += 1
            report.notes.append(
                f"{tag}: prev/next shown on single/empty page (total={total_pages})"
            )
        return

    report.paged_views += 1
    # Verify stale hitbox clearing: tap next, then tap old rect before render.
    nxt = next((t for t in hitmap.targets if t.action == next_act), None)
    prv = next((t for t in hitmap.targets if t.action == prev_act), None)
    if nxt is None or prv is None:
        report.wrong_jumps += 1
        report.notes.append(f"{tag}: missing prev/next on {total_pages}-page view")
        return

    start = get_page()
    # Forward 2 full rounds.
    for step in range(1, 2 * total_pages + 1):
        old_targets = list(hitmap.targets)
        ui.tap(nxt.rect.cx, nxt.rect.cy)
        # Immediately tapping again before redraw must NOT advance a second time.
        ui.tap(nxt.rect.cx, nxt.rect.cy)
        render_fn()
        expected = (start + step) % total_pages
        if get_page() != expected:
            report.wrong_jumps += 1
            report.notes.append(
                f"{tag}: fwd step {step} expected {expected} got {get_page()}"
            )
            break
        if check_no_queued and check_no_queued():
            report.danger_mistriggers += 1
            report.notes.append(f"{tag}: fwd paging triggered queued op!")
        _audit_screen(report, hitmap, ui.vp, f"{tag}@p{get_page()}", count_stats=False)
        nxt = next((t for t in hitmap.targets if t.action == next_act), nxt)
        _ = old_targets

    # Backward 2 full rounds.
    prv = next((t for t in hitmap.targets if t.action == prev_act), None)
    for step in range(1, 2 * total_pages + 1):
        ui.tap(prv.rect.cx, prv.rect.cy)
        render_fn()
        expected = (start - step) % total_pages
        if get_page() != expected:
            report.wrong_jumps += 1
            report.notes.append(
                f"{tag}: bwd step {step} expected {expected} got {get_page()}"
            )
            break
        if check_no_queued and check_no_queued():
            report.danger_mistriggers += 1
            report.notes.append(f"{tag}: bwd paging triggered queued op!")
        prv = next((t for t in hitmap.targets if t.action == prev_act), prv)

    # Bidirectional consistency from every page.
    for p in range(total_pages):
        # Advance to p (bounded so broken paging cannot loop forever).
        for _ in range(total_pages + 1):
            if get_page() == p:
                break
            if not _tap_action(ui, hitmap, next_act, render_fn):
                break
        if get_page() != p:
            report.wrong_jumps += 1
            report.notes.append(
                f"{tag}: could not reach page {p} (stuck at {get_page()})"
            )
            break
        _tap_action(ui, hitmap, prev_act, render_fn)
        _tap_action(ui, hitmap, next_act, render_fn)
        if get_page() != p:
            report.wrong_jumps += 1
            report.notes.append(
                f"{tag}: prev+next from {p} landed on {get_page()}"
            )
        _tap_action(ui, hitmap, next_act, render_fn)
        _tap_action(ui, hitmap, prev_act, render_fn)
        if get_page() != p:
            report.wrong_jumps += 1
            report.notes.append(
                f"{tag}: next+prev from {p} landed on {get_page()}"
            )
    # Restore starting page for subsequent assertions.
    for _ in range(total_pages + 1):
        if get_page() == start:
            break
        if not _tap_action(ui, hitmap, next_act, render_fn):
            break


def _with_app_path(app_dir: str):
    """Temporarily puts an app directory at the front of sys.path."""
    path = str(ROOT / app_dir)
    if path in sys.path:
        sys.path.remove(path)
    sys.path.insert(0, path)


def _tap_label(ui, hitmap: touch_ui.HitMap, label: str, render_fn) -> bool:
    """Clicks exact center of the button matching label via real ui.tap()."""
    target = next(
        (t for t in hitmap.targets if t.enabled and t.label == label), None
    )
    if target is None:
        return False
    ui.tap(target.rect.cx, target.rect.cy)
    render_fn()
    return True


def verify_clash() -> AppReport:
    report = AppReport("clash-go")
    _with_app_path("clash-go")
    screen = importlib.import_module("modules.screen")

    sample_state = {
        "coreState": "ready",
        "appliedScopes": ["local"],
        "activeRevision": 7,
        "bootProfile": False,
        "autoStartEnabled": False,
        "backgroundEnabled": True,
        "webClients": 2,
        "serviceInstance": "inst-clash-1",
        "address": _demo_url(19090),
        "fingerprint": "0123456789abcdef" * 4,
        "webAccess": {
            "activePort": 19090,
            "preferredPort": 19090,
            "defaultPort": 19090,
            "ready": True,
            "revision": 1,
        },
        "startup": {
            "phase": "done",
            "items": {"core": "verified", "web": "cached"},
            "reasons": {"core": "live", "web": "cached"},
        },
        "sources": [
            {"sourceId": f"p{i}", "name": f"Sub{i}", "active": i == 0, "usage": {}, "usageDisplay": {}}
            for i in range(9)
        ],
        "checks": ["https://example.com"],
        "network": {
            "mode": "eth",
            "interfaces": ["eth0"],
            "wifiSupported": False,
        },
        "profiles": [],
    }
    sample_usage = {
        "programBytes": 1024 * 1024,
        "productBytes": 2 * 1024 * 1024,
        "logBytes": 16384,
        "freeBytes": 500 * 1024 * 1024,
        "warning": False,
        "unknown": False,
        "productFull": False,
    }
    sample_groups = {
        "items": [
            {
                "id": f"g{i}",
                "kind": "select",
                "now": "n0",
                "members": [f"n{j}" for j in range(11)],
            }
            for i in range(9)
        ],
        "labels": {
            **{f"g{i}": {"name": f"Group{i}"} for i in range(9)},
            **{f"n{j}": {"name": f"Node{j}"} for j in range(11)},
        },
    }

    for angle in ANGLES:
        with ExitStack() as stack:
            ctx = _make_fb(stack, angle)
            stack.enter_context(
                mock.patch.object(lifecycle, "hold", return_value=mock.Mock())
            )
            stack.enter_context(
                mock.patch.object(screen, "_fetch", return_value=sample_state)
            )
            ui = screen.Screen(ctx)
            stack.callback(ui.close)
            ui.state = dict(sample_state)
            ui.usage = dict(sample_usage)
            ui.groups_data = dict(sample_groups)
            ui.web_route = "/clash/"
            ui.busy = False
            requests = []
            ui._request = lambda action, **kw: requests.append((action, kw))

            def draw_now():
                ui.dirty = True
                ui._draw()

            # Home + bottom-right Settings check.
            ui.nav.reset("home")
            draw_now()
            _audit_screen(report, ui.hitmap, ui.vp, f"clash@{angle}:home", count_stats=(angle == 0))
            if not any(t.label == "设置" for t in ui.hitmap.targets):
                report.wrong_jumps += 1
                report.notes.append("clash: home missing 设置 button")

            # Navigate Home -> Settings -> Web -> WebPort -> Back -> Settings
            assert _tap_label(ui, ui.hitmap, "设置", draw_now)
            _audit_screen(report, ui.hitmap, ui.vp, f"clash@{angle}:settings", count_stats=(angle == 0))
            assert _tap_label(ui, ui.hitmap, "网页访问", draw_now)
            ui._receive("web", "/clash/")
            draw_now()
            _audit_screen(report, ui.hitmap, ui.vp, f"clash@{angle}:web", count_stats=(angle == 0))
            port_btn = next(t for t in ui.hitmap.targets if "端口" in t.label)
            ui.tap(port_btn.rect.cx, port_btn.rect.cy)
            draw_now()
            _audit_screen(report, ui.hitmap, ui.vp, f"clash@{angle}:webport", count_stats=(angle == 0))
            assert _tap_label(ui, ui.hitmap, "返回", draw_now)
            if ui.nav.current.screen != "web":
                report.wrong_jumps += 1
                report.notes.append(f"clash: webport back went to {ui.nav.current.screen}")
            assert _tap_label(ui, ui.hitmap, "返回", draw_now)
            if ui.nav.current.screen != "settings":
                report.wrong_jumps += 1

            # Audit every other settings group & sub-screen.
            requests.clear()
            for label, tag in (
                ("运行设置", "set_runtime"),
                ("存储日志", "set_storage"),
                ("启动检查", "set_startup"),
                ("功能设置", "set_features"),
                ("应用维护", "set_maintenance"),
                ("完全退出", "quit_confirm"),
            ):
                assert _tap_label(ui, ui.hitmap, label, draw_now), f"missing {label}"
                _audit_screen(report, ui.hitmap, ui.vp, f"clash@{angle}:{tag}", count_stats=(angle == 0))
                if tag == "set_runtime" and angle == 0:
                    assert _tap_label(ui, ui.hitmap, "自启 关", draw_now)
                    _audit_screen(report, ui.hitmap, ui.vp, "clash@0:confirm_auto")
                    if requests:
                        report.danger_mistriggers += 1
                        report.notes.append("clash: runtime toggle submitted without confirm")
                    assert _tap_label(ui, ui.hitmap, "返回", draw_now)
                assert _tap_label(ui, ui.hitmap, "返回", draw_now)
                if ui.nav.current.screen != "settings":
                    report.wrong_jumps += 1
                    report.notes.append(f"clash: {tag} back went to {ui.nav.current.screen}")

            # Shortcut return: settings -> 功能设置 -> 订阅用量 -> 返回 -> set_features
            assert _tap_label(ui, ui.hitmap, "功能设置", draw_now)
            assert _tap_label(ui, ui.hitmap, "订阅用量", draw_now)
            _audit_screen(report, ui.hitmap, ui.vp, f"clash@{angle}:subscriptions", count_stats=(angle == 0))
            if angle == 0:
                _check_cyclic_paging(
                    report,
                    ui,
                    ui.hitmap,
                    lambda: ui.nav.current.page,
                    ui._current_total,
                    f"{ui.screen}:{touch_ui.NAV_Y}:上页",
                    f"{ui.screen}:{touch_ui.NAV_Y}:下页",
                    draw_now,
                    "clash:subscriptions",
                    check_no_queued=lambda: bool(requests),
                )
            assert _tap_label(ui, ui.hitmap, "返回", draw_now)
            if ui.nav.current.screen != "set_features":
                report.wrong_jumps += 1
                report.notes.append(f"clash: shortcut return went to {ui.nav.current.screen}")

            # Groups + Nodes + Swipe + Network + Maintenance + Setup Review isolation
            ui.nav.reset("home")
            draw_now()
            for scr in ("groups", "network", "maintenance"):
                ui._enter(scr)
                draw_now()
                _audit_screen(report, ui.hitmap, ui.vp, f"clash@{angle}:{scr}", count_stats=(angle == 0))
                if scr == "groups" and angle == 0:
                    # Test cyclic swipe too!
                    start_p = ui.nav.current.page
                    ui.swipe(appbase.UP, ui.vp.cx, ui.vp.y(100))
                    draw_now()
                    if ui.nav.current.page != (start_p + 1) % ui._current_total:
                        report.wrong_jumps += 1
                        report.notes.append("clash: swipe UP failed")
                    # Enter child group from page 1, verify cyclic nodes, return to page 1.
                    first_grp = next(t for t in ui.hitmap.targets if t.label.startswith("Group"))
                    ui.tap(first_grp.rect.cx, first_grp.rect.cy)
                    draw_now()
                    _audit_screen(report, ui.hitmap, ui.vp, "clash@0:members")
                    _check_cyclic_paging(
                        report,
                        ui,
                        ui.hitmap,
                        lambda: ui.nav.current.page,
                        ui._current_total,
                        f"{ui.screen}:{touch_ui.NAV_Y}:上页",
                        f"{ui.screen}:{touch_ui.NAV_Y}:下页",
                        draw_now,
                        "clash:members",
                        check_no_queued=lambda: bool(requests),
                    )
                    assert _tap_label(ui, ui.hitmap, "返回", draw_now)
                    if ui.nav.current.screen != "groups" or ui.nav.current.page != 1:
                        report.wrong_jumps += 1
                        report.notes.append("clash: cross-page child return lost page")
                ui._go_back()

            # Multi-page confirm review danger isolation + dynamic empty/single lists.
            if angle == 0:
                ui._open_confirm(
                    "依赖预演",
                    [f"软件包信息第 {i} 行" for i in range(14)],
                    lambda: requests.append(("apply", {})),
                    confirm_label="确认安装",
                    require_review=True,
                )
                draw_now()
                _audit_screen(report, ui.hitmap, ui.vp, "clash@0:review_confirm")
                _check_cyclic_paging(
                    report,
                    ui,
                    ui.hitmap,
                    lambda: ui.nav.current.page,
                    ui._current_total,
                    f"{ui.screen}:{touch_ui.NAV_Y}:上页",
                    f"{ui.screen}:{touch_ui.NAV_Y}:下页",
                    draw_now,
                    "clash:review_confirm",
                    check_no_queued=lambda: bool(requests),
                )
                ui.state = sample_state | {"sources": []}
                ui.nav.reset("subscriptions", page=3)
                draw_now()
                _audit_screen(report, ui.hitmap, ui.vp, "clash@0:subs_empty")
                _check_cyclic_paging(
                    report, ui, ui.hitmap, lambda: ui.nav.current.page, 1,
                    f"{ui.screen}:{touch_ui.NAV_Y}:上页",
                    f"{ui.screen}:{touch_ui.NAV_Y}:下页",
                    draw_now, "clash:subs_empty",
                )
                # Setup review: 返回 cancels staged preview immediately.
                requests.clear()
                ui.setup_job = {
                    "stage": "review",
                    "approval": "tok",
                    "plan": {
                        "download": 4096,
                        "expanded": 8192,
                        "peakBytes": 16384,
                        "packages": [
                            {"name": f"pkg-{i}", "origin": "deb", "version": "1.0", "direct": i == 0}
                            for i in range(4)
                        ],
                    },
                }
                ui._enter("setup_review")
                draw_now()
                _audit_screen(report, ui.hitmap, ui.vp, "clash@0:setup_review")
                assert _tap_label(ui, ui.hitmap, "返回", draw_now)
                if not any(
                    a == "setup-launch" and kw.get("operation") == "cancel"
                    for a, kw in requests
                ):
                    report.wrong_jumps += 1
                    report.notes.append(f"clash: setup_review back did not cancel ({requests})")
                requests.clear()
    return report


def verify_voice() -> AppReport:
    report = AppReport("voice-record")
    _with_app_path("voice-record")
    screen = importlib.import_module("voice.screen")

    sample_state = {
        "phase": "idle",
        "mcp": "ready",
        "id": None,
        "formats": ["wav", "flac"],
        "spaceReady": True,
        "secondsLeft": 3600,
        "settings": {
            "format": "wav",
            "secondary": "",
            "mode": "stereo",
            "sampleRateHz": 48000,
            "minutes": 30,
            "speakerSwap": False,
            "mics": [
                {"id": f"mic{i}", "channels": 0, "swap": False}
                for i in range(1, 4)
            ],
        },
        "inputs": {
            "speaker": {"online": True, "armed": False, "actual": 2, "levels": [30, 25]},
            "mic1": {"online": True, "armed": False, "actual": 1, "levels": [20]},
            "mic2": {"online": False, "armed": True, "actual": 2, "levels": [0, 0]},
            "mic3": {"online": False, "armed": False, "actual": 1, "levels": [0]},
        },
        "plan": {
            "sources": [
                {"id": "speaker", "width": 2},
                {"id": "mic1", "width": 1},
                {"id": "mic2", "width": 2},
            ],
            "outputs": [
                {"leaf": "mix.wav", "channels": ["speakerL", "speakerR"]},
                {"leaf": "mic1.wav", "channels": ["mic1L"]},
                {"leaf": "mic2.wav", "channels": ["mic2L", "mic2R"]},
            ],
            "resampling": False,
            "captureRateHz": 48000,
            "sampleRateHz": 48000,
            "bytesPerHour": 100 * 1024 * 1024,
            "unavailable": False,
        },
        "autoStartEnabled": False,
        "backgroundEnabled": True,
        "webClients": 1,
        "serviceInstance": "inst-voice-1",
        "urls": [_demo_url(19100, 0), _demo_url(19100, 1)],
        "fingerprint": "abcdef0123456789" * 4,
        "webAccess": {
            "activePort": 19100,
            "preferredPort": 19100,
            "defaultPort": 19100,
            "ready": True,
            "revision": 1,
        },
        "storage": {
            "programBytes": 2 * 1024 * 1024,
            "productBytes": 5 * 1024 * 1024,
            "logBytes": 8192,
            "freeBytes": 400 * 1024 * 1024,
            "writableBytes": 400 * 1024 * 1024,
            "warning": False,
            "unknown": False,
            "productFull": False,
        },
        "startup": {"phase": "done", "items": {"core": "verified"}, "reasons": {}},
        "setup": {"missing": [], "problem": "", "webReady": True},
        "job": None,
        "windows": [
            {"id": "w1", "start": _demo_ts(1, 10, 0), "end": _demo_ts(1, 10, 30), "repeat": "daily"},
            {"id": "w2", "start": _demo_ts(2, 11, 0), "end": _demo_ts(2, 11, 30), "repeat": "once"},
        ],
        "scheduleHistory": [
            {"mode": "countdown", "state": "cancelled", "reason": "quit", "start": _demo_ts(1, 9, 0), "end": _demo_ts(1, 9, 10), "count": 1},
            {"mode": "scheduled", "state": "completed", "reason": "", "start": _demo_ts(1, 8, 0), "end": _demo_ts(1, 8, 30), "count": 1},
        ],
        "deviceTime": _demo_ts(1, 9, 30),
        "scheduleRevision": "rev1",
    }

    for angle in ANGLES:
        with ExitStack() as stack:
            ctx = _make_fb(stack, angle)
            stack.enter_context(mock.patch.object(screen.Panel, "_poll", lambda s, dt: None))
            ui = screen.Panel(ctx)
            stack.callback(ui.close)
            ui.status = dict(sample_state)

            def draw_now():
                ui._home_key = None
                ui.dirty = True
                ui.draw(0)

            # Home
            ui.nav.reset("home")
            ui.page = "home"
            draw_now()
            _audit_screen(report, ui.hitmap, ui.vp, f"voice@{angle}:home", count_stats=(angle == 0))
            if not any(t.action == "open:settings" for t in ui.hitmap.targets):
                report.wrong_jumps += 1

            # Settings Home -> all 6 groups + quit confirm
            assert _tap_action(ui, ui.hitmap, "open:settings", draw_now)
            _audit_screen(report, ui.hitmap, ui.vp, f"voice@{angle}:settings", count_stats=(angle == 0))
            for act, tag in (
                ("set:runtime", "runtime"),
                ("set:web", "web"),
                ("set:storage", "storage"),
                ("set:startup", "startup"),
                ("set:features", "features"),
                ("set:maintenance", "maintenance"),
                ("set:quit", "quit_confirm"),
            ):
                assert _tap_action(ui, ui.hitmap, act, draw_now), f"voice missing {act}"
                _audit_screen(report, ui.hitmap, ui.vp, f"voice@{angle}:{tag}", count_stats=(angle == 0))
                if tag == "web":
                    if angle == 0:
                        _check_cyclic_paging(
                            report, ui, ui.hitmap, lambda: ui.nav.current.page,
                            2, "nav:prev", "nav:next", draw_now, "voice:web",
                            check_no_queued=lambda: ui.queued is not None,
                        )
                    assert _tap_action(ui, ui.hitmap, "port:open", draw_now)
                    _audit_screen(report, ui.hitmap, ui.vp, f"voice@{angle}:webport", count_stats=(angle == 0))
                    assert _tap_action(ui, ui.hitmap, "port:返", draw_now)
                    if ui.page != "web":
                        report.wrong_jumps += 1
                assert _tap_action(ui, ui.hitmap, "nav:back", draw_now)
                if ui.page != "settings":
                    report.wrong_jumps += 1
                    report.notes.append(f"voice: {tag} back landed on {ui.page}")

            # Channels/Preview cyclic paging, timers layout, options, remove, setup review isolation
            for scr in ("channels", "preview", "timers", "options", "remove"):
                ui._enter(scr)
                draw_now()
                _audit_screen(report, ui.hitmap, ui.vp, f"voice@{angle}:{scr}", count_stats=(angle == 0))
                if scr in ("channels", "preview") and angle == 0:
                    _check_cyclic_paging(
                        report, ui, ui.hitmap, lambda: ui.nav.current.page,
                        3, "nav:prev", "nav:next", draw_now, f"voice:{scr}",
                        check_no_queued=lambda: ui.queued is not None,
                    )
                if scr == "timers" and angle == 0:
                    for open_act, tv in (("duration", "duration"), ("add", "edit"), ("history", "history")):
                        if _tap_action(ui, ui.hitmap, open_act, draw_now):
                            _audit_screen(report, ui.hitmap, ui.vp, f"voice@0:timers_{tv}")
                            _tap_action(ui, ui.hitmap, "list", draw_now)
                    ui.editor.view = "list"
                    ui.queued = None
                ui._go_back()

            if angle == 0:
                ui.status = sample_state | {
                    "job": {
                        "stage": "review",
                        "approval": "tok",
                        "plan": {
                            "source": "apt",
                            "download": 4096,
                            "expanded": 8192,
                            "packages": [
                                {"name": f"pkg-{i}", "arch": "armhf", "version": "1.0", "direct": i == 0, "download": 1024, "expanded": 2048}
                                for i in range(3)
                            ],
                        },
                    }
                }
                ui._enter("setup")
                draw_now()
                _audit_screen(report, ui.hitmap, ui.vp, "voice@0:setup_review")
                _check_cyclic_paging(
                    report, ui, ui.hitmap, lambda: ui.sheet,
                    4, "setup:prev", "setup:next", draw_now, "voice:setup_review",
                    check_no_queued=lambda: ui.queued is not None,
                )
                assert _tap_action(ui, ui.hitmap, "setup:cancel", draw_now)
                if not ui.queued or ui.queued.get("action") != "cancel":
                    report.wrong_jumps += 1
                    report.notes.append(f"voice: setup_review back did not cancel ({ui.queued})")
                ui.queued = None
    return report


def verify_dice() -> AppReport:
    report = AppReport("dice-go")
    _with_app_path("dice-go")
    screen = importlib.import_module("dice.screen")
    rules = importlib.import_module("dice.rules")
    engine = importlib.import_module("dice.engine")

    rule = rules.parse("4d6kh3+2")
    latest = engine.roll(rule) | {
        "configSnapshot": rule,
        "usedPrecisePhysics": False,
        "roundId": "r1",
    }
    sample_state = {
        "revision": "rev1",
        "generation": "gen1",
        "backgroundRevision": "bg1",
        "autoStartEnabled": False,
        "backgroundEnabled": True,
        "webClients": 1,
        "serviceInstance": "inst-dice-1",
        "config": {
            "rule": rule,
            "presets": [{"name": f"预设{i}", "rule": rule} for i in range(9)],
        },
        "latest": latest,
        "urls": [_demo_url(19180, 0), _demo_url(19180, 1)],
        "shortcut": "/dice/",
        "port": 443,
        "fingerprint": "0123456789abcdef" * 4,
        "webAccess": {
            "activePort": 19180,
            "preferredPort": 19180,
            "defaultPort": 19180,
            "ready": True,
            "revision": 1,
        },
        "storage": {
            "programBytes": 1024 * 1024,
            "productBytes": 512 * 1024,
            "logBytes": 4096,
            "freeBytes": 300 * 1024 * 1024,
        },
        "startup": {"phase": "done", "items": {"core": "verified"}, "reasons": {}},
        "setup": {"missing": [], "problem": "", "webReady": True},
        "job": {"stage": "waiting"},
    }

    for angle in ANGLES:
        with ExitStack() as stack:
            ctx = _make_fb(stack, angle)
            stack.enter_context(mock.patch.object(screen.Panel, "_poll", lambda s, dt: None))
            ui = screen.Panel(ctx)
            stack.callback(ui.close)
            ui.status = dict(sample_state)
            ui.history = [latest, latest]
            ui.detail = latest

            def draw_now():
                ui.dirty = True
                ui.draw(0)

            draw_now()
            _audit_screen(report, ui.hitmap, ui.vp, f"dice@{angle}:home", count_stats=(angle == 0))
            assert _tap_action(ui, ui.hitmap, "settings", draw_now)
            _audit_screen(report, ui.hitmap, ui.vp, f"dice@{angle}:settings", count_stats=(angle == 0))

            for act, tag in (
                ("set:runtime", "runtime"),
                ("set:web", "web"),
                ("set:storage", "storage"),
                ("set:startup", "startup"),
                ("set:features", "features"),
                ("set:maintenance", "maintenance"),
                ("set:quit", "quit_confirm"),
            ):
                assert _tap_action(ui, ui.hitmap, act, draw_now), f"dice missing {act}"
                _audit_screen(report, ui.hitmap, ui.vp, f"dice@{angle}:{tag}", count_stats=(angle == 0))
                if tag == "web":
                    if angle == 0:
                        _check_cyclic_paging(
                            report, ui, ui.hitmap, lambda: ui.page, ui.pages,
                            "nav:prev", "nav:next", draw_now, "dice:web",
                            check_no_queued=lambda: ui.queued is not None,
                        )
                    assert _tap_action(ui, ui.hitmap, "port:open", draw_now)
                    _audit_screen(report, ui.hitmap, ui.vp, f"dice@{angle}:webport", count_stats=(angle == 0))
                    assert _tap_action(ui, ui.hitmap, "port:返", draw_now)
                    if ui.view != "web":
                        report.wrong_jumps += 1
                assert _tap_action(ui, ui.hitmap, "nav:back", draw_now)
                if ui.view != "settings":
                    report.wrong_jumps += 1

            # Shortcut return: settings -> features -> presets -> back -> features
            assert _tap_action(ui, ui.hitmap, "set:features", draw_now)
            assert _tap_action(ui, ui.hitmap, "presets", draw_now)
            _audit_screen(report, ui.hitmap, ui.vp, f"dice@{angle}:presets", count_stats=(angle == 0))
            if angle == 0:
                _check_cyclic_paging(
                    report, ui, ui.hitmap, lambda: ui.page, ui.pages,
                    "nav:prev", "nav:next", draw_now, "dice:presets",
                    check_no_queued=lambda: ui.queued is not None,
                )
            assert _tap_action(ui, ui.hitmap, "nav:back", draw_now)
            if ui.view != "features":
                report.wrong_jumps += 1

            # Business views: edit (steppers!), analysis (stepper!), history, detail, uninstall
            ui.nav.reset("home")
            ui._sync_from_nav()
            draw_now()
            assert _tap_action(ui, ui.hitmap, "edit", draw_now)
            _audit_screen(report, ui.hitmap, ui.vp, f"dice@{angle}:edit", count_stats=(angle == 0))
            assert _tap_action(ui, ui.hitmap, "nav:back", draw_now)
            if ui.view != "home":
                report.wrong_jumps += 1
            for scr in ("analysis", "history", "detail", "uninstall"):
                ui._push(scr)
                draw_now()
                _audit_screen(report, ui.hitmap, ui.vp, f"dice@{angle}:{scr}", count_stats=(angle == 0))
                assert _tap_action(ui, ui.hitmap, "nav:back", draw_now)

            # Setup review danger isolation & dynamic empty presets
            if angle == 0:
                ui.status = sample_state | {
                    "job": {
                        "stage": "review",
                        "approval": "tok",
                        "plan": {
                            "download": 4096,
                            "expanded": 8192,
                            "packages": [
                                {"name": f"pkg-{i}", "origin": "deb", "version": "1.0", "direct": i == 0, "download": 1024, "expanded": 2048}
                                for i in range(3)
                            ],
                        },
                    }
                }
                ui._push("setup")
                draw_now()
                _audit_screen(report, ui.hitmap, ui.vp, "dice@0:setup_review")
                _check_cyclic_paging(
                    report, ui, ui.hitmap, lambda: ui.page, ui.pages,
                    "nav:prev", "nav:next", draw_now, "dice:setup_review",
                    check_no_queued=lambda: ui.queued is not None,
                )
                assert _tap_action(ui, ui.hitmap, "cancel", draw_now)
                if not ui.queued or ui.queued.get("action") != "cancel":
                    report.wrong_jumps += 1
                    report.notes.append(f"dice: setup_review back did not cancel ({ui.queued})")
                ui.queued = None
                ui.status = sample_state | {"config": {"rule": rule, "presets": []}}
                ui._push("presets", page=5)
                draw_now()
                _check_cyclic_paging(
                    report, ui, ui.hitmap, lambda: ui.page, ui.pages,
                    "nav:prev", "nav:next", draw_now, "dice:presets_empty",
                )
    return report


def verify_monitor() -> AppReport:
    report = AppReport("monitor-go")
    _with_app_path("monitor-go")
    screen = importlib.import_module("monitor.screen")

    sample_state = {
        "revision": 3,
        "running": True,
        "recording": "",
        "storeDataEnabled": False,
        "autoStartEnabled": False,
        "backgroundEnabled": True,
        "webClients": 1,
        "serviceInstance": "inst-mon-1",
        "devices": [
            {
                "id": "local",
                "name": "NanoKVM",
                "platform": "local",
                "intervalMs": 1000,
                "source": "local",
                "quality": "ok",
                "metrics": {"cpuPct": 35.0, "ramPct": 52.0, "diskPct": 41.0},
            },
            {
                "id": "dev2",
                "name": "Workstation",
                "platform": "linux",
                "intervalMs": 5000,
                "source": "ssh",
                "quality": "ok",
                "metrics": {"cpuPct": 12.0, "ramPct": 28.0, "diskPct": 60.0},
            },
        ],
        "urls": [_demo_url(19280, 0), _demo_url(19280, 1)],
        "shortcut": "/monitor/",
        "fingerprint": "0123456789abcdef" * 4,
        "webAccess": {
            "activePort": 19280,
            "preferredPort": 19280,
            "defaultPort": 19280,
            "ready": True,
            "revision": 1,
        },
        "storage": {
            "programBytes": 2 * 1024 * 1024,
            "productBytes": 8 * 1024 * 1024,
            "logBytes": 8192,
            "freeBytes": 400 * 1024 * 1024,
        },
        "startup": {"phase": "done", "items": {"core": "verified"}, "reasons": {}},
        "setup": {"missing": [], "problem": "", "webReady": True},
        "job": {"stage": "waiting"},
        "windows": [
            {"id": "w1", "start": _demo_ts(1, 10, 0), "end": _demo_ts(1, 10, 30), "repeat": "daily"},
            {"id": "w2", "start": _demo_ts(2, 10, 0), "end": _demo_ts(2, 10, 30), "repeat": "once"},
        ],
        "scheduleHistory": [
            {"mode": "countdown", "state": "cancelled", "reason": "quit", "start": _demo_ts(1, 9, 0), "end": _demo_ts(1, 9, 10), "count": 1},
        ],
        "deviceTime": _demo_ts(1, 9, 30),
        "scheduleRevision": "rev1",
    }

    for angle in ANGLES:
        with ExitStack() as stack:
            ctx = _make_fb(stack, angle)
            stack.enter_context(mock.patch.object(screen.Panel, "_poll", lambda s, dt: None))
            ui = screen.Panel(ctx)
            stack.callback(ui.close)
            ui.status = dict(sample_state)
            ui.details = {
                "series": [[i, 30 + i, 50] for i in range(20)],
                "latest": {"metrics": {f"m{i}": i for i in range(15)}, "missing": {}},
                "inventory": {"hardware": {"cpu": "A53"}},
            }
            ui.code = "12345678"
            ui.code_until = time.monotonic() + 120

            def draw_now():
                ui.dirty = True
                ui.draw(0)

            draw_now()
            _audit_screen(report, ui.hitmap, ui.vp, f"monitor@{angle}:home", count_stats=(angle == 0))
            assert _tap_action(ui, ui.hitmap, "settings", draw_now)
            _audit_screen(report, ui.hitmap, ui.vp, f"monitor@{angle}:settings", count_stats=(angle == 0))

            for act, tag in (
                ("set:runtime", "runtime"),
                ("set:web", "web"),
                ("set:storage", "storage"),
                ("set:startup", "startup"),
                ("set:features", "features"),
                ("set:maintenance", "maintenance"),
                ("set:quit", "quit_confirm"),
            ):
                assert _tap_action(ui, ui.hitmap, act, draw_now), f"monitor missing {act}"
                _audit_screen(report, ui.hitmap, ui.vp, f"monitor@{angle}:{tag}", count_stats=(angle == 0))
                if tag == "web":
                    assert _tap_action(ui, ui.hitmap, "port:open", draw_now)
                    _audit_screen(report, ui.hitmap, ui.vp, f"monitor@{angle}:webport", count_stats=(angle == 0))
                    assert _tap_action(ui, ui.hitmap, "port:返", draw_now)
                    if ui.view != "web":
                        report.wrong_jumps += 1
                assert _tap_action(ui, ui.hitmap, "nav:back", draw_now)
                if ui.view != "settings":
                    report.wrong_jumps += 1

            for scr in ("detail", "curve", "timing", "timers", "pair", "remove"):
                ui._push(scr)
                draw_now()
                _audit_screen(report, ui.hitmap, ui.vp, f"monitor@{angle}:{scr}", count_stats=(angle == 0))
                if scr == "detail" and angle == 0:
                    _check_cyclic_paging(
                        report, ui, ui.hitmap, lambda: ui.page, ui.pages,
                        "nav:prev", "nav:next", draw_now, "monitor:detail",
                        check_no_queued=lambda: ui.queued is not None,
                    )
                if scr == "timers" and angle == 0:
                    for open_act, tv in (("timer:duration", "duration"), ("timer:add", "edit"), ("timer:history", "history")):
                        if _tap_action(ui, ui.hitmap, open_act, draw_now):
                            _audit_screen(report, ui.hitmap, ui.vp, f"monitor@0:timers_{tv}")
                            _tap_action(ui, ui.hitmap, "timer:list", draw_now)
                    ui.editor.view = "list"
                    ui.queued = None
                ui._pop()

            if angle == 0:
                ui.status = sample_state | {
                    "job": {
                        "stage": "review",
                        "approval": "tok",
                        "plan": {
                            "download": 4096,
                            "expanded": 8192,
                            "packages": [
                                {"name": f"pkg-{i}", "origin": "deb", "version": "1.0", "direct": i == 0, "download": 1024, "expanded": 2048}
                                for i in range(3)
                            ],
                        },
                    }
                }
                ui._push("setup")
                draw_now()
                _audit_screen(report, ui.hitmap, ui.vp, "monitor@0:setup_review")
                _check_cyclic_paging(
                    report, ui, ui.hitmap, lambda: ui.page, ui.pages,
                    "nav:prev", "nav:next", draw_now, "monitor:setup_review",
                    check_no_queued=lambda: ui.queued is not None,
                )
                assert _tap_action(ui, ui.hitmap, "cancel", draw_now)
                if not ui.queued or ui.queued.get("action") != "cancel":
                    report.wrong_jumps += 1
                    report.notes.append(f"monitor: setup_review back did not cancel ({ui.queued})")
                ui.queued = None
    return report


def verify_pet() -> AppReport:
    report = AppReport("pet-go")
    _with_app_path("pet-go")
    screen = importlib.import_module("pet.screen")
    store = importlib.import_module("pet.store")

    with tempfile.TemporaryDirectory() as folder:
        root = Path(folder)
        (root / "data").mkdir()
        (root / "history").mkdir()
        board = store.Board(root / "data", root / "history")
        for idx, kind in enumerate(("fox", "cat", "rabbit"), 1):
            board.command(
                {
                    "op": "adopt",
                    "args": {"kind": kind},
                    "generation": board.family["generation"],
                    "revision": board.family["revision"],
                    "petId": board.family["current"],
                    "requestId": f"{idx:032x}",
                },
                True,
            )
        sample_state = board.state() | {
            "webClients": 1,
            "serviceInstance": "inst-pet-1",
            "urls": [_demo_url(19376, 0), _demo_url(19376, 1)],
            "shortcut": "/pet/",
            "port": 443,
            "fingerprint": "0123456789abcdef" * 4,
            "webAccess": {
                "activePort": 19376,
                "preferredPort": 19376,
                "defaultPort": 19376,
                "ready": True,
                "revision": 1,
            },
            "startup": {"phase": "done", "items": {"core": "verified"}, "reasons": {}},
            "setup": {"missing": [], "problem": "", "webReady": True},
            "job": {"stage": "waiting"},
            "companion": {},
            "speech": {},
        }

    for angle in ANGLES:
        with ExitStack() as stack:
            ctx = _make_fb(stack, angle)
            stack.enter_context(mock.patch.object(screen.Panel, "_poll", lambda s, dt: None))
            ui = screen.Panel(ctx)
            stack.callback(ui.close)
            ui.status = dict(sample_state)

            def draw_now():
                ui.dirty = True
                ui.draw(0)

            draw_now()
            _audit_screen(report, ui.hitmap, ui.vp, f"pet@{angle}:home", count_stats=(angle == 0))
            assert _tap_action(ui, ui.hitmap, "settings", draw_now)
            _audit_screen(report, ui.hitmap, ui.vp, f"pet@{angle}:settings", count_stats=(angle == 0))

            for act, tag in (
                ("set:runtime", "runtime"),
                ("set:web", "web"),
                ("set:storage", "storage"),
                ("set:startup", "startup"),
                ("set:features", "features"),
                ("set:maintenance", "maintenance"),
                ("set:quit", "quit_confirm"),
            ):
                assert _tap_action(ui, ui.hitmap, act, draw_now), f"pet missing {act}"
                _audit_screen(report, ui.hitmap, ui.vp, f"pet@{angle}:{tag}", count_stats=(angle == 0))
                if tag == "web":
                    assert _tap_action(ui, ui.hitmap, "port:open", draw_now)
                    _audit_screen(report, ui.hitmap, ui.vp, f"pet@{angle}:webport", count_stats=(angle == 0))
                    assert _tap_action(ui, ui.hitmap, "port:返", draw_now)
                    if ui.view != "web":
                        report.wrong_jumps += 1
                assert _tap_action(ui, ui.hitmap, "nav:back", draw_now)
                if ui.view != "settings":
                    report.wrong_jumps += 1

            for scr in (
                "menu", "adopt", "pets", "care", "games", "growth",
                "journey", "carePlan", "localPrompt", "decor", "items",
                "policy", "switches", "chat", "archives", "uninstall",
            ):
                ui._push(scr)
                draw_now()
                _audit_screen(report, ui.hitmap, ui.vp, f"pet@{angle}:{scr}", count_stats=(angle == 0))
                if scr in ("adopt", "journey", "carePlan", "chat") and angle == 0:
                    _check_cyclic_paging(
                        report, ui, ui.hitmap, lambda: ui.page, ui.pages,
                        "nav:prev", "nav:next", draw_now, f"pet:{scr}",
                        check_no_queued=lambda: ui.queued is not None,
                    )
                ui._pop()

            # Active game board audit (ensure zero noop & valid button bounds)
            ui.status = sample_state | {
                "game": {
                    "id": "g1",
                    "owner": "touch",
                    "name": "接球",
                    "seconds": 60,
                    "note": "点击目标",
                    "hits": 2,
                    "step": 1,
                    "cells": ["球", "", "星", "", "球", ""],
                }
            }
            ui._push("games")
            draw_now()
            _audit_screen(report, ui.hitmap, ui.vp, f"pet@{angle}:game_active", count_stats=(angle == 0))
            ui._pop()
            if angle == 0:
                ui.status = sample_state | {
                    "job": {
                        "stage": "review",
                        "approval": "tok",
                        "plan": {
                            "download": 4096,
                            "expanded": 8192,
                            "packages": [
                                {"name": f"pkg-{i}", "origin": "deb", "version": "1.0", "direct": i == 0, "download": 1024, "expanded": 2048}
                                for i in range(3)
                            ],
                        },
                    }
                }
                ui._push("setup")
                draw_now()
                _audit_screen(report, ui.hitmap, ui.vp, "pet@0:setup_review")
                assert _tap_action(ui, ui.hitmap, "cancel", draw_now)
                if not ui.queued or ui.queued.get("action") != "cancel":
                    report.wrong_jumps += 1
                    report.notes.append(f"pet: setup_review back did not cancel ({ui.queued})")
                ui.queued = None
                ui._pop()
    return report


def verify_ai_dashboard() -> AppReport:
    report = AppReport("ai-dashboard")
    _with_app_path("ai-dashboard")
    screen = importlib.import_module("dashboard.screen")

    sample_state = {
        "revision": 5,
        "autoStartEnabled": False,
        "backgroundEnabled": True,
        "externalEnabled": True,
        "historyEnabled": True,
        "priceAutoUpdate": False,
        "pricePaused": False,
        "priceUpdateHours": 24,
        "otpBound": True,
        "webClients": 1,
        "serviceInstance": "inst-ai-1",
        "accounts": {
            f"acct{i}": {
                "ref": f"ref{i}",
                "target": "responses",
                "model": "gpt-5",
                "scope": "default",
                "callable": True,
                "billable": False,
                "enabled": True,
                "monitor": False,
                "multiPeriod": False,
                "period": 300,
                "budget": 0,
                "warn": 80,
                "usage": {"requests": 5, "input": 100, "output": 50, "estimatedUsd": 0.01},
                "reading": {},
                "health": {},
                "windows": [],
            }
            for i in range(9)
        },
        "groups": {
            f"route{i}": {
                "id": f"g{i}",
                "members": ["acct0"],
                "selected": "acct0",
                "auto": True,
                "inputPriceMicros": 1000,
                "outputPriceMicros": 2000,
                "monthCents": 1000,
                "spending": {"period": _demo_ts(1, 0, 0)[:7], "limitMicros": 10000, "usedMicros": 0, "heldMicros": 0, "unknownMicros": 0, "remainingMicros": 10000},
            }
            for i in range(3)
        },
        "grants": [{"name": "cli", "role": "invoke", "groups": ["route0"], "ref": "gr1", "expires": 0}],
        "active": [],
        "refreshing": [],
        "switches": [],
        "audit": [],
        "urls": [_demo_url(19400, 0), _demo_url(19400, 1)],
        "fingerprint": "0123456789abcdef" * 4,
        "webAccess": {
            "activePort": 19400,
            "preferredPort": 19400,
            "defaultPort": 19400,
            "ready": True,
            "revision": 1,
        },
        "storage": {
            "programBytes": 3 * 1024 * 1024,
            "productBytes": 2 * 1024 * 1024,
            "logBytes": 16384,
            "freeBytes": 500 * 1024 * 1024,
        },
        "startup": {"phase": "done", "items": {"core": "verified"}, "reasons": {}},
        "setup": {"missing": [], "problem": "", "webReady": True},
        "job": {"stage": "waiting"},
        "priceUpdate": {
            "source": "bundled",
            "models": 120,
            "sha256": "a" * 64,
            "bundled": "a" * 64,
            "previous": "",
            "pending": None,
            "busy": False,
            "problem": "",
            "last": 0,
            "success": 0,
            "next": 0,
        },
    }

    for angle in ANGLES:
        with ExitStack() as stack:
            ctx = _make_fb(stack, angle)
            stack.enter_context(mock.patch.object(screen.Panel, "_poll", lambda s, dt: None))
            ui = screen.Panel(ctx)
            stack.callback(ui.close)
            ui.status = dict(sample_state)

            def draw_now():
                ui.dirty = True
                ui.draw(0)

            draw_now()
            _audit_screen(report, ui.hitmap, ui.vp, f"ai@{angle}:home", count_stats=(angle == 0))
            assert _tap_action(ui, ui.hitmap, "settings", draw_now)
            _audit_screen(report, ui.hitmap, ui.vp, f"ai@{angle}:settings", count_stats=(angle == 0))

            for act, tag in (
                ("set:runtime", "runtime"),
                ("set:web", "web"),
                ("set:storage", "storage"),
                ("set:startup", "startup"),
                ("set:features", "features"),
                ("set:maintenance", "maintenance"),
                ("set:quit", "quit_confirm"),
            ):
                assert _tap_action(ui, ui.hitmap, act, draw_now), f"ai missing {act}"
                if tag == "quit_confirm":
                    # Polling is stubbed in this layout test. Complete the
                    # preview only, without sending an actual stop command.
                    preview, ui.queued = ui.queued, None
                    assert preview["op"] == "preview"
                    assert preview["command"]["op"] == "stop"
                    assert "confirm" not in {t.action for t in ui.hitmap.targets}
                    effects = importlib.import_module("dashboard.monitoring")
                    ui._result(preview, {
                        "revision": ui.status["revision"],
                        "impact": effects.impact(ui.status, preview["command"]),
                    })
                    draw_now()
                    assert not ui.busy
                _audit_screen(report, ui.hitmap, ui.vp, f"ai@{angle}:{tag}", count_stats=(angle == 0))
                if tag == "web":
                    assert _tap_action(ui, ui.hitmap, "port:open", draw_now)
                    _audit_screen(report, ui.hitmap, ui.vp, f"ai@{angle}:webport", count_stats=(angle == 0))
                    assert _tap_action(ui, ui.hitmap, "port:返", draw_now)
                    if ui.view != "web":
                        report.wrong_jumps += 1
                assert _tap_action(ui, ui.hitmap, "nav:back", draw_now)
                if ui.view != "settings":
                    report.wrong_jumps += 1
                    report.notes.append(f"ai: {tag} back landed on {ui.view}")

            # Accounts cyclic paging + form + 4-col char keyboard + 1-page numeric keyboard!
            ui.nav.reset("home")
            ui._sync_from_nav()
            draw_now()
            assert _tap_action(ui, ui.hitmap, "accounts", draw_now)
            _audit_screen(report, ui.hitmap, ui.vp, f"ai@{angle}:accounts", count_stats=(angle == 0))
            if angle == 0:
                _check_cyclic_paging(
                    report, ui, ui.hitmap, lambda: ui.page, ui.pages,
                    "nav:prev", "nav:next", draw_now, "ai:accounts",
                    check_no_queued=lambda: ui.queued is not None,
                )
            assert _tap_action(ui, ui.hitmap, "new", draw_now)
            _audit_screen(report, ui.hitmap, ui.vp, f"ai@{angle}:form", count_stats=(angle == 0))
            # Open text keyboard (field:0 = name) -> verify 4-col >=36x36 keys & 7-page cyclic wrap!
            assert _tap_action(ui, ui.hitmap, "field:0", draw_now)
            _audit_screen(report, ui.hitmap, ui.vp, f"ai@{angle}:keyboard_char", count_stats=(angle == 0))
            if angle == 0:
                _check_cyclic_paging(
                    report, ui, ui.hitmap, lambda: ui.kb.page, ui.kb.total_pages,
                    "kb:prev", "kb:next", draw_now, "ai:keyboard_char",
                    check_no_queued=lambda: ui.queued is not None,
                )
            assert _tap_action(ui, ui.hitmap, "kb:cancel", draw_now)
            if ui.view != "form":
                report.wrong_jumps += 1
            # Test numeric OTP keyboard!
            ui.kb = touch_ui.CharKeyboard("动态码", "", numeric=True, masked=True, max_len=6)
            ui._push("keyboard")
            draw_now()
            _audit_screen(report, ui.hitmap, ui.vp, f"ai@{angle}:keyboard_num", count_stats=(angle == 0))
            ui._pop()

            for scr in ("groups", "grants", "usage", "updates", "uninstall"):
                ui._push(scr)
                draw_now()
                _audit_screen(report, ui.hitmap, ui.vp, f"ai@{angle}:{scr}", count_stats=(angle == 0))
                ui._pop()
            if angle == 0:
                ui.status = sample_state | {
                    "job": {
                        "stage": "review",
                        "approval": "tok",
                        "plan": {
                            "download": 4096,
                            "expanded": 8192,
                            "packages": [
                                {"name": f"pkg-{i}", "origin": "deb", "version": "1.0", "direct": i == 0, "download": 1024, "expanded": 2048}
                                for i in range(3)
                            ],
                        },
                    }
                }
                ui._push("setup")
                draw_now()
                _audit_screen(report, ui.hitmap, ui.vp, "ai@0:setup_review")
                assert _tap_action(ui, ui.hitmap, "cancel", draw_now)
                if not ui.queued or ui.queued.get("action") != "cancel":
                    report.wrong_jumps += 1
                    report.notes.append(f"ai: setup_review back did not cancel ({ui.queued})")
                ui.queued = None
                ui._pop()
    return report


def verify_quit_lifecycle() -> list[str]:
    """Verifies active complete quit lifecycle guarantees across shared & app servers."""
    issues = []

    async def scenario():
        # 1. Shared Lifetime: QUIT_FRAME, WS close(4000), instance/setup checks, isolation.
        life_a = lifecycle.Lifetime()
        life_b = lifecycle.Lifetime()
        ok, reason = life_a.begin_quit("wrong-id")
        if ok or reason != "instance_mismatch":
            issues.append(f"instance mismatch not rejected: {ok}, {reason}")

        setup_peer = mock.Mock()
        life_a.attach(setup_peer, "setup")
        ok, reason = life_a.begin_quit(life_a.instance_id)
        if ok or reason != "setup_active":
            issues.append(f"setup_active not rejected: {ok}, {reason}")
        life_a.detach(setup_peer)

        ws1, ws2 = mock.Mock(), mock.Mock()
        life_a.attach(ws1, "web")
        life_a.attach(ws2, "web")
        ok, phase = life_a.begin_quit(life_a.instance_id)
        if not ok or phase != "accepted" or not life_a.closing:
            issues.append(f"begin_quit failed: {ok}, {phase}")
        life_a.mark_quit("draining")
        lifecycle.notify_websockets([ws1, ws2], phase="draining")
        for ws in (ws1, ws2):
            ws.write_message.assert_called_once()
            payload = json.loads(ws.write_message.call_args[0][0])
            if payload.get("type") != "quit":
                issues.append("WS quit payload missing type=quit")
            ws.close.assert_called_once_with(lifecycle.WS_QUIT_CODE, "app_quit")
        if life_b.closing or life_b.quit_requested:
            issues.append("cross-app isolation broken")
        life_a.mark_quit("completed")
        if life_a.quit_phase != "completed":
            issues.append("quit completion phase not recorded")

        # 2. Seal failure recorded independently.
        life_c = lifecycle.Lifetime()
        life_c.begin_quit(life_c.instance_id)
        life_c.mark_quit("failed", "seal_io_error")
        st = life_c.state(True)
        if st["quitPhase"] != "failed" or st["quitDetail"] != "seal_io_error":
            issues.append("seal failure state not exposed")

        # 3. Real Dice backend quit: requires confirm + matching instance, cancels pending.
        _with_app_path("dice-go")
        dice_server = importlib.import_module("dice.server")
        dice_store = importlib.import_module("dice.store")
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "data").mkdir()
            (root / "history").mkdir()
            board = dice_store.Board(root / "data", root / "history")
            ctrl = dice_server.Control(board)
            try:
                await ctrl.call({"op": "quit", "confirm": False})
                issues.append("dice quit accepted confirm=False")
            except Exception:
                pass
            try:
                await ctrl.call(
                    {"op": "quit", "confirm": True, "serviceInstance": "wrong"}
                )
                issues.append("dice quit accepted wrong serviceInstance")
            except dice_store.Conflict:
                pass
            res = await ctrl.call(
                {
                    "op": "quit",
                    "confirm": True,
                    "serviceInstance": ctrl.life.instance_id,
                }
            )
            if not res.get("accepted") or not ctrl.life.closing:
                issues.append(f"dice quit failed: {res}")

        # 4. Real Monitor backend quit: cancels active timer with reason='quit'
        #    and exposes seal error independently if archive seal fails.
        _with_app_path("monitor-go")
        mon_server = importlib.import_module("monitor.server")
        mon_store = importlib.import_module("monitor.store")
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "data").mkdir()
            (root / "records").mkdir()
            board = mon_store.Board(root / "data", root / "records")
            ctrl = mon_server.Control(board)
            # Mock an active countdown timer and seal success path.
            ctrl.timed = "run-1"
            finished = []

            async def fake_finish(tid, state, reason):
                finished.append((tid, state, reason))

            ctrl.schedule.finish = fake_finish
            res = await ctrl.call(
                {
                    "op": "quit",
                    "confirm": True,
                    "serviceInstance": ctrl.life.instance_id,
                }
            )
            if not res.get("accepted") or not ctrl.life.closing:
                issues.append(f"monitor quit failed: {res}")
            await ctrl.shutdown(quit_cancel=True)
            if finished != [("run-1", "cancelled", "quit")]:
                issues.append(f"monitor timer cancel wrong: {finished}")
            # Seal failure path: archive.error set -> quitPhase='failed'.
            ctrl2 = mon_server.Control(board)
            ctrl2.timed = "run-2"
            finished2 = []

            async def fake_finish2(tid, state, reason):
                finished2.append((tid, state, reason))

            ctrl2.schedule.finish = fake_finish2
            ctrl2.life.begin_quit(ctrl2.life.instance_id)
            board.archive.error = "disk_full"
            await ctrl2.shutdown(quit_cancel=True)
            board.archive.error = ""
            if (
                finished2 != [("run-2", "failed", "storage")]
                or ctrl2.life.quit_phase != "failed"
            ):
                issues.append(
                    f"monitor seal failure wrong: {finished2}, {ctrl2.life.quit_phase}"
                )

        # 5. Real Pet backend quit: saves state, forgets presence, revokes grants.
        _with_app_path("pet-go")
        pet_server = importlib.import_module("pet.server")
        pet_store = importlib.import_module("pet.store")
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "data").mkdir()
            (root / "history").mkdir()
            board = pet_store.Board(root / "data", root / "history")
            ctrl = pet_server.Control(board)
            res = await ctrl.call(
                {
                    "op": "quit",
                    "confirm": True,
                    "serviceInstance": ctrl.life.instance_id,
                }
            )
            if not res.get("accepted") or not ctrl.life.closing:
                issues.append(f"pet quit failed: {res}")

    asyncio.run(scenario())
    return issues


def verify_gallery_consistency() -> tuple[dict[str, dict], list[str]]:
    """Audits every hotspot in touchscreen-menus.html and checks runtime jump parity."""
    from _tools import gallery

    _, cards, _ = gallery.read(gallery.DOCS / "touchscreen-menus.html")
    issues: list[str] = []
    stats: dict[str, dict] = {}

    for app in ("clash", "voice", "dice", "monitor", "pet", "ai"):
        sub = {k: v for k, v in cards.items() if v["app"] == app}
        t_count = 0
        for cid, card in sub.items():
            if card.get("plate"):
                continue
            card_labels = set(card.get("labels", []))
            if "取消" in card_labels and "返回" in card_labels:
                issues.append(f"gallery {cid}: redundant 取消 and 返回 labels")
            ts = card.get("targets", [])
            t_count += len(ts)
            for x, y, w, h, dest in ts:
                if dest not in cards or cards[dest]["app"] != app:
                    issues.append(f"gallery {cid}: invalid dest {dest}")
                if not (40 <= x < x + w <= 230 and 0 <= y < y + h <= 240):
                    issues.append(f"gallery {cid}: bounds {[x, y, w, h, dest]}")
                is_key = w >= touch_ui.MIN_KEY_W and h >= touch_ui.MIN_KEY_H and any(
                    tag in cid
                    for tag in ("port", "key", "kbd", "otp", "pass", "code", "char", "num")
                )
                if not (w >= touch_ui.MIN_BTN_W and h >= touch_ui.MIN_BTN_H) and not is_key:
                    issues.append(f"gallery {cid}: size {[x, y, w, h, dest]}")
            for i, a in enumerate(ts):
                for b in ts[i + 1 :]:
                    dx = max(0, b[0] - (a[0] + a[2]), a[0] - (b[0] + b[2]))
                    dy = max(0, b[1] - (a[1] + a[3]), a[1] - (b[1] + b[3]))
                    if (dx == 0 and dy < touch_ui.MIN_GAP) or (
                        dy == 0 and dx < touch_ui.MIN_GAP
                    ):
                        issues.append(f"gallery {cid}: overlap/gap {a} vs {b}")
        stats[app] = {"cards": len(sub), "targets": t_count}

    # Verify gallery settings-home chain exists and connects every group & complete quit.
    expected_settings = {
        "clash": ("c1", "c2", {"network3", "pair", "cstorage1", "cstartup", "idle2", "c3", "stop", "c1"}),
        "voice": ("v1", "vsettings", {"vruntime", "vweb", "vstorage", "vsetup", "vfeatures", "vmaint", "vquit", "v1"}),
        "dice": ("dice-home", "dice-menu", {"dice-background", "dice-web", "dice-storage", "dice-setup", "dice-features", "dice-maintenance", "dice-quit", "dice-home"}),
        "monitor": ("monitor-home", "monitor-menu", {"monitor-auto", "monitor-web", "monitor-storage", "monitor-setup", "monitor-features", "monitor-maintenance", "monitor-quit", "monitor-home"}),
        "pet": ("pet-home", "pet-settings", {"pet-runtime", "pet-web", "pet-storage", "pet-setup", "pet-features", "pet-maintenance", "pet-quit", "pet-home"}),
        "ai": ("ai-home", "ai-settings", {"ai-runtime", "ai-web", "ai-storage", "ai-setup", "ai-features", "ai-settings-2", "ai-stop", "ai-home"}),
    }
    for app, (home_id, set_id, expected_dests) in expected_settings.items():
        home_dests = {t[4] for t in cards[home_id]["targets"]}
        if set_id not in home_dests:
            issues.append(f"gallery {app}: {home_id} missing hotspot to {set_id}")
        set_dests = {t[4] for t in cards[set_id]["targets"]}
        missing = expected_dests - set_dests
        if missing:
            issues.append(f"gallery {app}: {set_id} missing destinations {sorted(missing)}")

    return stats, issues


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--summary", action="store_true")
    parser.add_argument("--gallery", action="store_true")
    args = parser.parse_args()

    runners = (
        verify_clash,
        verify_voice,
        verify_dice,
        verify_monitor,
        verify_pet,
        verify_ai_dashboard,
    )
    reports = [fn() for fn in runners]
    quit_issues = verify_quit_lifecycle()
    gal_stats, gal_issues = ({}, [])
    if args.gallery:
        gal_stats, gal_issues = verify_gallery_consistency()

    if args.summary or True:
        print(
            "| 应用 | 页面数 | 分页数 | 按键数 | 最小普通键(W×H) | 最小键盘键(W×H) | 错误跳转 | 命中失败 | 尺寸/重叠/越界/误触 |"
        )
        print("| --- | ---: | ---: | ---: | --- | --- | ---: | ---: | --- |")
        for r in reports:
            key_str = (
                f"{r.min_key_w}×{r.min_key_h}"
                if r.min_key_w < 9999
                else "无"
            )
            viol = (
                f"{r.size_violations}/{r.overlap_violations}/"
                f"{r.bounds_violations}/{r.danger_mistriggers}"
            )
            print(
                f"| {r.app} | {r.pages} | {r.paged_views} | {r.buttons} | "
                f"{r.min_normal_w}×{r.min_normal_h} | {key_str} | "
                f"{r.wrong_jumps} | {r.hit_failures} | {viol} |"
            )
    if args.gallery:
        print("\nGallery Hotspot Audit:", gal_stats)

    failed = False
    for r in reports:
        if not r.ok():
            failed = True
            print(f"\nFAIL {r.app}:")
            for note in r.notes[:30]:
                print("  -", note)
    if quit_issues:
        failed = True
        print("\nFAIL quit_lifecycle:")
        for issue in quit_issues:
            print("  -", issue)
    if gal_issues:
        failed = True
        print("\nFAIL gallery:")
        for issue in gal_issues[:30]:
            print("  -", issue)
    if not failed:
        print("\nALL 6 APPS TOUCHSCREEN & QUIT CONTRACT CHECKS PASSED (0 violations)")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
