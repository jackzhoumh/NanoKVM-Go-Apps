"""Touchscreen number pad shared by the management panels."""

from __future__ import annotations

import inspect
from collections.abc import Callable

_KEY_ROWS = ("123删", "456清", "7890")
_ACTION_ROW = "返默存"
_KEYS = {"选": "选用", "返": "返回", "默": "默认", "存": "保存"}
_MESSAGES = {
    "invalid": "网页禁用",
    "inUse": "已占用",
    "system": "系统保留",
    "registered": "已登记",
    "common": "常用端口",
    "stale": "配置已变化 请重新打开",
    "reserved": "已预留",
    "business": "业务冲突",
    "unavailable": "端口配置不可用",
}


def caption(state: dict) -> str:
    """Summarizes the effective endpoint without assuming a successful bind."""
    access = state.get("webAccess", {})
    suffix = (
        "待重启"
        if access.get("pending")
        else "已偏移" if access.get("shifted") else ""
    )
    return f"端口 {access.get('activePort') or '--'} {suffix}".rstrip()


class Editor:
    """Keeps unsaved digits bound to the revision shown on entry."""

    def __init__(self, state: dict):
        self.saved = state.get("webAccess", {})
        self.digits = str(self.saved.get("preferredPort", ""))
        self.replace = True
        self.suggested = None
        old = self.saved.get("previousPort")
        self.hint = f"原 {old} 已迁移" if old else ""

    def layout(
        self, state: dict
    ) -> tuple[list[tuple[int, str]], list[tuple[int, str, list[tuple[str, str]]]]]:
        """Returns compliant text lines and button rows inside a 240 px view.

        Key rows use 4 columns (>=36x36, gap 4). Action rows use <=3 columns
        (>=48x40, gap 4). When a suggested port is available, it gets its own
        full-width action row instead of squeezing a fourth action button.
        """
        if self.suggested:
            lines = [(4, self.hint or f"建议 {self.suggested}")]
            rows = [
                (
                    22 + i * 40,
                    "key",
                    [(_KEYS.get(k, k), "port:" + k) for k in keys],
                )
                for i, keys in enumerate(_KEY_ROWS)
            ]
            rows.append(
                (142, "normal", [(f"选用建议 {self.suggested}", "port:选")])
            )
            rows.append(
                (
                    186,
                    "normal",
                    [(_KEYS.get(k, k), "port:" + k) for k in _ACTION_ROW],
                )
            )
            return lines, rows

        lines = [
            (4, caption(state)),
            (
                22,
                "首选 "
                + self.digits
                + " 默认 "
                + str(self.saved.get("defaultPort", "--")),
            ),
            (208, self.hint or "保存后下次启动生效"),
        ]
        rows = [
            (
                40 + i * 40,
                "key",
                [(_KEYS.get(k, k), "port:" + k) for k in keys],
            )
            for i, keys in enumerate(_KEY_ROWS)
        ]
        rows.append(
            (
                160,
                "normal",
                [(_KEYS.get(k, k), "port:" + k) for k in _ACTION_ROW],
            )
        )
        return lines, rows

    def draw(self, state: dict, text: Callable, row: Callable) -> None:
        """Draws status lines and keypad/action rows inside a 240 px view."""
        lines, rows = self.layout(state)
        for y, content in lines:
            text(y, content)
        sig = inspect.signature(row)
        accepts_kind = "kind" in sig.parameters or any(
            p.kind == inspect.Parameter.VAR_KEYWORD
            for p in sig.parameters.values()
        )
        for y, kind, pairs in rows:
            if accepts_kind:
                row(y, *pairs, kind=kind)
            else:
                row(y, *pairs)

    def act(self, key: str) -> dict | None:
        """Edits the draft or returns a single revision-bound request."""
        self.hint = ""
        if key == "选" and self.suggested:
            self.digits = str(self.suggested)
            self.suggested = None
            self.replace = True
            self.hint = "请确认后保存"
            return None
        self.suggested = None
        if key == "存":
            if not self.saved.get("ready"):
                self.hint = _MESSAGES["unavailable"]
            elif not self.digits or not 1 <= int(self.digits) <= 65535:
                self.hint = "请输入有效端口 1024-65535"
            else:
                self.hint = "正在保存"
                return {
                    "op": "webport",
                    "port": int(self.digits),
                    "portRevision": self.saved["revision"],
                }
            return None
        if key == "默":
            self.digits = str(self.saved.get("defaultPort", ""))
        elif key == "删":
            self.digits = self.digits[:-1]
        elif key == "清":
            self.digits = ""
        elif key.isdigit() and (self.replace or len(self.digits) < 5):
            self.digits = ("" if self.replace else self.digits) + key
        self.replace = key == "默"
        return None

    def result(self, reply: dict) -> None:
        """Keeps rejected drafts until an update is acknowledged."""
        if "webAccess" in reply and not reply.get("portProblem"):
            self.saved = reply["webAccess"]
            self.replace = True
            self.hint = (
                "已保存 下次启动生效" if self.saved["pending"] else "已保存"
            )
        else:
            self.hint = _MESSAGES.get(reply.get("portProblem"), "保存失败")
            if reply.get("portOwner"):
                owner = reply["portOwner"].split("-")[0]
                self.hint = owner + "预留"
            port = reply.get("suggestedPort")
            from . import webport

            if webport.valid(port):
                self.suggested = port
                self.hint += f" 建议 {port}"
            elif reply.get("portProblem") in (
                "common",
                "registered",
                "system",
                "inUse",
                "reserved",
                "business",
            ):
                self.hint = "无更高可用端口"
