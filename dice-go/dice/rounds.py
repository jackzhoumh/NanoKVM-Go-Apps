"""Settlement provenance and same-table sessions."""

from __future__ import annotations

from dataclasses import dataclass, field

from . import engine, rules

SOLIDS = (4, 6, 8, 10, 12, 20, 100)
SOURCE = "icepool"
NATURAL = "physicalLanding"


def provenance(source: str) -> dict:
    """Derives the history flag from the trusted settlement branch only."""
    rules.require(source in (SOURCE, NATURAL))
    return {"resultSource": source, "usedPrecisePhysics": source == NATURAL}


@dataclass
class Round:
    """Coordinate stable batches without accepting client-supplied targets."""

    source: str
    waiting: list = field(default_factory=list)
    table: list = field(default_factory=list)
    active: bool = False
    closed: bool = False
    settled: list = field(default_factory=list)

    def enqueue(self, dice: list[dict]) -> int:
        """Queues one batch, validating targets and the whole-table limit."""
        provenance(self.source)
        rules.require(
            not self.closed and 0 < len(dice) <= 20 and len(self.waiting) < 8
        )
        for item in dice:
            size = item["sides"]
            rules.require(size in SOLIDS and type(size) is int)
            if self.source == SOURCE:
                rules.require(
                    type(item.get("rolled")) is int
                    and 1 <= item["rolled"] <= size
                )
            else:
                rules.require("rolled" not in item)
        items = self.table + [d for batch in self.waiting for d in batch] + dice
        rules.require(sum(2 if d["sides"] == 100 else 1 for d in items) <= 20)
        self.waiting.append([dict(d) for d in dice])
        return len(items) - len(dice)

    def enter(self) -> list[dict]:
        """Returns the next batch only after all existing dice settle."""
        rules.require(
            not self.active and not self.closed and bool(self.waiting)
        )
        batch = self.waiting.pop(0)
        self.table.extend(batch)
        self.active = True
        return batch

    def settle(self, faces: list[int]) -> list[int]:
        """Checks the entire table after d100 pairing. Returns mismatches."""
        rules.require(
            self.active and not self.closed and len(faces) == len(self.table)
        )
        rules.require(
            all(
                type(v) is int and 1 <= v <= d["sides"]
                for v, d in zip(faces, self.table)
            )
        )
        self.settled = list(faces)
        self.active = False
        return [
            i
            for i, d in enumerate(self.table)
            if d.get("rolled", faces[i]) != faces[i]
        ]

    def cancel(self) -> None:
        """Abandons the queued batches on timeout or loss of the controller."""
        self.waiting.clear()
        self.active = False
        self.closed = True

    def finish(self) -> dict:
        """Rejects unfinished simulations and freezes final logical values."""
        rules.require(
            not (self.active or self.waiting or self.closed)
            and bool(self.settled)
        )
        self.closed = True
        return provenance(self.source) | {
            "values": [
                d.get("rolled", v) for d, v in zip(self.table, self.settled)
            ]
        }


class Session:
    """One authenticated controller owns the simulation until commit or exit."""

    def __init__(self, owner: object, key: str, source: str):
        provenance(source)
        self.owner = owner
        self.key = key
        self.round = Round(source)
        self.batch = 0
        self.variance = False

    def snapshot(self) -> dict:
        """Return public progress without the controller or future targets."""
        return {
            "source": self.round.source,
            "batch": self.batch,
            "rolling": self.round.active,
            "count": len(self.round.table),
            "faces": list(self.round.settled),
        }

    def add(self, cmd: dict) -> dict:
        """Start a batch after validating the entire table's physical size."""
        sides, count = cmd.get("sides"), cmd.get("count")
        rules.require(
            not self.round.active
            and not self.round.closed
            and type(sides) is int
            and sides in SOLIDS
            and type(count) is int
            and 1 <= count <= 20
            and "rolled" not in cmd
        )
        used = sum(2 if d["sides"] == 100 else 1 for d in self.round.table)
        rules.require(
            used + count * (2 if sides == 100 else 1) <= 20,
            "同桌最多 20 个实体",
        )
        dice = [{"sides": sides} for _ in range(count)]
        if self.round.source == SOURCE:
            rule = {"groups": [{"sides": sides, "count": count}], "modifier": 0}
            sampled = engine.roll(rule)["groups"][0]["dice"]
            for die, row in zip(dice, sampled, strict=True):
                die["rolled"] = row["value"]
        self.round.enqueue(dice)
        self.batch += 1
        return {"addition": self.round.enter(), "batch": self.batch}

    def settle(self, cmd: dict) -> dict:
        """Validate every visible die, including displaced earlier dice."""
        faces = cmd.get("faces")
        rules.require(isinstance(faces, list))
        changed = self.round.settle(faces)
        self.variance |= bool(changed)
        return {"different": changed}

    def record(self) -> dict:
        """Derive all scores and provenance on the device for one commit."""
        rules.require(not self.round.active and self.round.settled)
        # Keep the session retryable until SQLite has committed successfully.
        groups = {}
        for die, face in zip(self.round.table, self.round.settled, strict=True):
            value = die.get("rolled", face)
            rows = groups.setdefault(die["sides"], [])
            rows.append(
                dict(
                    origin=len(rows),
                    level=0,
                    attempts=[value],
                    value=value,
                    visible=face,
                )
            )
        configs = [
            {"count": len(rows), "sides": size} for size, rows in groups.items()
        ]
        rule = {"groups": configs, "modifier": 0}
        rules.check(rule)
        scores = [
            engine.score(g, rows)
            for g, rows in zip(configs, groups.values(), strict=True)
        ]
        return provenance(self.round.source) | dict(
            batchId=self.batch,
            interactionMode=(
                "fair" if self.round.source == SOURCE else "natural"
            ),
            renderMode="web3d",
            configSnapshot=rule,
            groups=scores,
            total=sum(g["subtotal"] for g in scores),
            physicsEngine="cannon-es 0.20.0",
            visualVariance=self.variance,
        )
