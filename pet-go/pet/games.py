"""Short server-scored rounds with six touch-friendly targets."""

from __future__ import annotations

import secrets

from . import rules

CELLS = 6
DURATION = 90
_SYMBOLS = ["桃", "梅", "梨"]


def _deal(items):
    deck = list(items)
    secrets.SystemRandom().shuffle(deck)
    return deck


def start(key: str, now: int) -> dict:
    """Creates an expiring round. Only the server retains the answer key."""
    rules.require(isinstance(key, str) and key in rules.GAMES)
    game = {
        "id": secrets.token_hex(12),
        "key": key,
        "start": now,
        "until": now + DURATION,
        "hits": 0,
        "step": 0,
        "target": secrets.randbelow(CELLS),
        "ready": now + 2,
    }
    if key in ("bubble", "pair"):
        game.update(deck=_deal(_SYMBOLS * 2), opened=[], removed=[])
    elif key == "puzzle":
        # Scramble by legal moves so a route back is guaranteed.
        deck = list(range(1, 6)) + [0]
        for _ in range(23):
            blank = deck.index(0)
            other = secrets.choice([i for i in range(6) if _near(i, blank)])
            deck[blank], deck[other] = deck[other], 0
        game["deck"] = deck
    return game


def _near(a, b):
    return abs(a % 3 - b % 3) + abs(a // 3 - b // 3) == 1


def check(game: dict) -> None:
    """Rejects invalid round references before rendering a recovered game."""
    rules.require(game["key"] in rules.GAMES)
    rules.require(isinstance(game["id"], str) and len(game["id"]) == 24)
    for key in ("start", "until", "step", "hits", "target", "ready"):
        rules.require(type(game[key]) is int and game[key] >= 0)
    rules.require(game["until"] - game["start"] == DURATION)
    rules.require(game["target"] in range(CELLS))
    if game["key"] in ("pair", "bubble"):
        rules.require(sorted(game["deck"]) == sorted(_SYMBOLS * 2))
        for name in ("opened", "removed"):
            rules.require(type(game[name]) is list)
            rules.require(all(i in range(CELLS) for i in game[name]))
    elif game["key"] == "puzzle":
        rules.require(sorted(game["deck"]) == list(range(CELLS)))


def view(game: dict, now: int) -> dict:
    """Returns a public board with unrevealed memory cards hidden."""
    if not game or now >= game["until"]:
        return {}
    key = game["key"]
    target = game["target"]
    cells = ["·"] * CELLS
    if key in ("pair", "bubble"):
        note = "翻两张相同的牌" if key == "pair" else "选两个同色泡泡"
        for i in range(CELLS):
            if i in game["removed"]:
                cells[i] = ""
            elif key == "bubble" or i in game["opened"]:
                cells[i] = game["deck"][i]
            else:
                cells[i] = "?"
    elif key == "puzzle":
        note = "移空格旁的块 排成12345"
        cells = [str(v) if v else "" for v in game["deck"]]
    elif key == "search":
        note = "找到叶丛中的花"
        cells = ["叶"] * CELLS
        cells[target] = "花"
    elif key == "beat":
        note = "亮起时点拍"
        if now >= game["ready"] and (now - game["ready"]) % 4 < 2:
            cells[target] = "拍"
    elif key == "rain":
        note = "下雨后点伞"
        cells = ["云"] * CELLS
        if now >= game["ready"]:
            cells = ["雨"] * CELLS
            cells[target] = "伞"
    elif key == "catch":
        note = "点果实所在的下排"
        cells[target % 3] = "果"
        cells[3:] = ["篮"] * 3
    else:
        note = "追逐亮光"
        cells[(target + (now - game["start"]) // 3) % CELLS] = "光"
    return {
        "id": game["id"],
        "name": rules.GAMES[key],
        "note": note,
        "cells": cells,
        "step": game["step"],
        "hits": game["hits"],
        "seconds": game["until"] - now,
    }


def move(game: dict, args: dict, now: int) -> tuple[bool, str]:
    """Validates a single input and returns whether the round was won."""
    rules.require(game and game["start"] <= now < game["until"], "本局已结束")
    rules.require(
        args.get("id") == game["id"]
        and type(args.get("step")) is int
        and args["step"] == game["step"],
        "局次已更新",
    )
    cell = args.get("cell")
    rules.require(type(cell) is int and 0 <= cell < CELLS)
    key = game["key"]
    cells = view(game, now)["cells"]
    game["step"] += 1
    if key in ("pair", "bubble"):
        rules.require(cell not in game["removed"], "已经配对")
        opened = game["opened"]
        if len(opened) == 2:
            opened.clear()
        rules.require(cell not in opened, "请选择另一张")
        opened.append(cell)
        if len(opened) == 1:
            return False, "再选一个"
        if game["deck"][opened[0]] != game["deck"][cell]:
            return False, "再试一次"
        game["removed"].extend(opened)
        opened.clear()
        game["hits"] += 1
        return len(game["removed"]) == CELLS, "配对成功"
    if key == "puzzle":
        deck = game["deck"]
        blank = deck.index(0)
        rules.require(_near(cell, blank), "请选择空格旁的块")
        deck[blank], deck[cell] = deck[cell], 0
        return deck == [1, 2, 3, 4, 5, 0], "已移动"
    if key == "catch":
        hit = cell == 3 + game["target"] % 3
    else:
        hit = cells[cell] in ("光", "花", "拍", "伞")
    game["hits"] = game["hits"] + 1 if hit else 0
    game["target"] = (game["target"] + 1 + secrets.randbelow(5)) % CELLS
    game["ready"] = now + 1 + secrets.randbelow(3)
    return game["hits"] >= 3, "命中" if hit else "重新连击"
