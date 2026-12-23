"""Private recording index and crash-safe segmented file publishing."""

from __future__ import annotations

import errno
import hashlib
import json
import os
import shutil
import stat
import time
from collections.abc import Callable
from copy import deepcopy
from pathlib import Path

from shared import quota, storage

from . import audio, probe, routing, sinks

RESERVE = sinks.RESERVE
PAGE_BYTES = 64 << 10
PAGE_ROWS = 256
_PAGE = routing.EVENT_PAGE


def required_space(plan: dict, index_bytes: int = 0) -> int:
    """Budgets actual split outputs, simultaneous trailers and index swaps."""
    return (
        RESERVE
        + 4 * PAGE_BYTES
        + 2 * index_bytes
        + sum(sum(sinks.allowance(item)) for item in plan["outputs"])
    )


LIMIT = (2 << 30) - (2 << 20)
_ID = routing.TAKE_ID
_FILE = routing.AUDIO_FILE


def _encode(obj: dict) -> bytes:
    # Keep the existing encoding and key order for event page digests.
    return json.dumps(obj, ensure_ascii=False).encode()


def save(path: Path, obj: dict | bytes) -> None:
    """Publishes a recording document, propagating storage errors."""
    storage.write(path, obj if isinstance(obj, bytes) else _encode(obj))


def _regular(path: Path) -> bool:
    try:
        info = path.lstat()
        return stat.S_ISREG(info.st_mode) and info.st_nlink == 1
    except FileNotFoundError:
        return False


def _check_name(name: str) -> str:
    name = name.strip() if isinstance(name, str) else ""
    if (
        not name
        or len(name) > 64
        or not name.isprintable()
        or name in (".", "..")
        or any(c in name for c in '/\\<>:*?"|')
    ):
        raise ValueError("name")
    return name


def _commit_page(entry: dict, page: dict) -> None:
    for key in ("inputs", "gaps"):
        entry[key] = [row for row in entry[key] if row not in page[key]]
    entry["eventPages"] += 1
    entry["archivedGaps"] += len(page["gaps"])
    entry.pop("pendingPage", None)


def _resume_page(folder: Path, entry: dict) -> None:
    number = entry["eventPages"]
    path = folder / f"events-{number:08d}.json"
    if not os.path.lexists(path):
        entry.pop("pendingPage")
        return
    if not _regular(path) or path.stat().st_size > PAGE_BYTES:
        raise ValueError("page conflict")
    raw = path.read_bytes()
    if hashlib.sha256(raw).hexdigest() != entry["pendingPage"]:
        raise ValueError("page digest")
    _commit_page(entry, json.loads(raw))


class Library:
    """Owns one private recording tree and a small settings document."""

    def __init__(
        self, root: Path, recordings: Path | None = None, *, extra=None
    ) -> None:
        self.directory = (
            recordings if recordings is not None else root / "recordings"
        )
        if self.directory.is_symlink():
            raise ValueError("unsafe directory")
        if recordings is None:
            self.directory.mkdir(mode=0o700, exist_ok=True, parents=True)
        elif (
            not self.directory.is_dir()
            or self.directory.resolve() != self.directory
        ):
            raise ValueError("unavailable recordings mount")
        self._interrupted = set()
        self.repairing = set()
        self.budget = quota.Budget(root, self.directory, extra)
        self.root = self.budget.data
        self.config = self.root / "settings.json"
        self.run = routing.RUN_DEFAULTS.copy()
        self.products = self.budget.outputs
        try:
            self.products.scan()
        except OSError:
            pass

    def settings(self, value: dict, run: dict | None = None) -> None:
        """Publishes checked settings, charging the temporary copy as well."""
        raw = _encode(value | (run or self.run))
        with self.budget.write(len(raw)):
            save(self.config, raw)
        self.budget.event("settings")

    def metadata(self, path: Path, value: dict) -> None:
        """Reserves the next index before changing the previous one."""
        raw = _encode(value)
        old = path.lstat() if os.path.lexists(path) else None
        self.products.require(quota.allocation(path.parent, len(raw)))
        try:
            save(path, raw)
        finally:
            self.products.update(path.parent, path, replaced=old)

    def options(self) -> dict:
        """Loads valid preferences, using defaults after an invalid edit."""
        try:
            options, self.run = routing.preferences(
                json.loads(self.config.read_bytes())
            )
            return options
        except (OSError, ValueError, TypeError):
            return deepcopy(audio.DEFAULTS)

    def _path(self, ident: str) -> Path:
        if not isinstance(ident, str) or not _ID.fullmatch(ident):
            raise ValueError("id")
        folder = self.directory / ident
        if folder.is_symlink() or not folder.is_dir():
            raise FileNotFoundError()
        return folder

    def read(self, ident: str) -> dict:
        """Reads the selected index or rejects untrusted paths."""
        file = self._path(ident) / "index.json"
        if not _regular(file):
            raise FileNotFoundError()
        entry = json.loads(file.read_bytes())
        if entry["id"] != ident:
            raise ValueError("invalid index")
        if ident in self._interrupted:
            entry["state"] = "interrupted"
        return entry

    def detail(self, ident: str, cursor: int = 0) -> dict:
        """Returns one bounded page of closed events and the take summary."""
        entry = self.read(ident)
        pages = entry.get("eventPages", 0)
        if cursor < 0 or cursor > pages or entry["state"] == "active":
            raise ValueError("invalid page")
        if cursor < pages:
            path = self._path(ident) / f"events-{cursor:08d}.json"
            if not _regular(path) or path.stat().st_size > PAGE_BYTES:
                raise ValueError("invalid event page")
            data = json.loads(path.read_bytes())
            entry.update(inputs=data["inputs"], gaps=data["gaps"])
            entry["nextCursor"] = cursor + 1
        return entry

    def _entries(self):
        for folder in self.directory.iterdir():
            if _ID.fullmatch(folder.name):
                try:
                    yield self.read(folder.name)
                except (KeyError, ValueError, TypeError, OSError):
                    continue

    def list_page(self, page: int, size: int = 12) -> dict:
        """Returns a newest-first page without reading audio payloads."""
        rows = []
        for entry in self._entries():
            if entry.get("state") != "active":
                rows.append(
                    {
                        k: entry[k]
                        for k in (
                            "id",
                            "name",
                            "state",
                            "start",
                            "ticks",
                            "options",
                            "size",
                        )
                    }
                    | {
                        "parts": len(entry["files"]),
                        "missing": len(entry["gaps"])
                        + entry.get("archivedGaps", 0),
                        "failed": len(entry.get("errors", [])),
                        "legacy": "plan" not in entry,
                    }
                )
        rows.sort(key=lambda x: x["start"], reverse=True)
        return {
            "total": len(rows),
            "rows": rows[page * size : (page + 1) * size],
        }

    def files(self, ident: str, leaf: str | None = None) -> list[Path]:
        """Returns only committed regular audio files in the selected take."""
        meta = self.read(ident)
        if ident in self.repairing or meta["state"] == "active":
            raise ValueError("active")
        files = []
        for item in meta["files"]:
            name = item["name"]
            if not _FILE.fullmatch(name):
                raise ValueError("invalid name")
            path = self._path(ident) / name
            if not _regular(path) or path.stat().st_size != item["bytes"]:
                raise FileNotFoundError()
            if leaf is None or leaf == name:
                files.append(path)
        if not files:
            raise FileNotFoundError()
        return files

    def manage(self, ident: str, name: str | None) -> None:
        """Renames metadata or deletes exactly one explicitly selected take."""
        folder = self._path(ident)
        if ident in self.repairing:
            raise ValueError("recovery")
        entry = self.read(ident)
        if entry["state"] == "active":
            raise ValueError("active")
        if name is not None:
            entry["name"] = _check_name(name)
            with quota.product_writer(self.directory):
                self.products.scan()
                self.metadata(folder / "index.json", entry)
            return
        for path in folder.iterdir():
            if (
                path.name != "index.json"
                and not (
                    _PAGE.fullmatch(path.name)
                    and int(path.name[7:15]) < entry.get("eventPages", 0)
                )
                and not _FILE.fullmatch(path.name.removesuffix(".partial"))
                or not _regular(path)
            ):
                raise ValueError("unexpected file")
        for path in folder.iterdir():
            if path.name != "index.json":
                path.unlink()
        (folder / "index.json").unlink()
        folder.rmdir()
        storage.sync(self.directory)
        self.budget.event("deleted")
        self.products.scan()

    def pending_recovery(self) -> None:
        """Freeze the old candidates before a new recording can be accepted."""
        self.repairing = {
            e["id"]
            for e in self._entries()
            if e["state"] in ("active", "interrupted", "partial")
        }

    def recover(self, *, pending_only: bool = False) -> None:
        """Recovers decodable fragments as interrupted recordings."""
        for entry in self._entries():
            if pending_only and entry["id"] not in self.repairing:
                continue
            if entry["state"] not in ("active", "interrupted", "partial"):
                continue
            folder = self._path(entry["id"])
            known = {f["name"] for f in entry["files"]}
            planned = {
                row["leaf"]: row
                for row in entry.get("plan", {}).get("outputs", [])
            }
            pending = 0
            changed = entry["state"] == "active"
            if entry.get("pendingPage"):
                try:
                    _resume_page(folder, entry)
                    changed = True
                except (OSError, ValueError, KeyError):
                    pending += 1
            for path in sorted(folder.iterdir()):
                name = path.name.removesuffix(".partial")
                if not _FILE.fullmatch(name) or name in known:
                    continue
                output = planned.get(name[7:], {})
                if not _regular(path) or (planned and not output):
                    pending += 1
                    continue
                try:
                    rate, samples = probe.inspect_fragment(path, output)
                    dest = folder / name
                    if dest != path:
                        if os.path.lexists(dest):
                            raise ValueError("name taken")
                        path.rename(dest)
                        storage.sync(folder)
                    count = dest.stat().st_size
                    entry["files"].append(
                        output
                        | {
                            "name": name,
                            "bytes": count,
                            "recovered": True,
                            "decodedSamples": samples,
                            "decodedSampleRateHz": rate,
                        }
                    )
                    known.add(name)
                    entry["size"] += count
                    changed = True
                except (OSError, ValueError):
                    pending += 1
            if changed or entry.get("pendingFragments", 0) != pending:
                if entry["state"] == "active":
                    entry["state"] = "interrupted"
                entry["pendingFragments"] = pending
                try:
                    self.metadata(folder / "index.json", entry)
                except OSError as exc:
                    if exc.errno not in (errno.EDQUOT, errno.ENOSPC, errno.EIO):
                        raise
                    self._interrupted.add(entry["id"])
                    self.budget.event("limit")
        try:
            self.products.scan()
        except OSError:
            self.budget.event("unknown")
        self.repairing.clear()


class Take:
    """One locked source map with independent format lifetimes and one clock."""

    def __init__(
        self,
        library: Library,
        ident: str,
        options: dict,
        plan: dict | None = None,
        workers: dict | None = None,
    ) -> None:
        if not _ID.fullmatch(ident):
            raise ValueError("id")
        self.options = audio.settings(options)
        self.plan = plan or routing.plan(
            self.options, {}, probe.for_options(self.options)
        )
        if self.plan["unavailable"] or not self.plan["outputs"]:
            raise ValueError("unsupported format")
        self.library = library
        self.folder = library.directory / ident
        self.index_bytes = 0
        self._check_space(library.directory)
        self.folder.mkdir(mode=0o700)
        storage.sync(library.directory)
        self.library.products.update(library.directory, self.folder)
        self.meta = {
            "id": ident,
            "name": "录音 " + ident[:6],
            "options": self.options,
            "start": time.time(),
            "state": "active",
            "ticks": 0,
            "size": 0,
            "files": [],
            "eventPages": 0,
            "archivedGaps": 0,
            "gaps": [],
            "inputs": [],
            "errors": [],
            "plan": self.plan,
        }
        self.part_number = 0
        self.part_start = 0
        self.segment_ticks = self.options["minutes"] * 60 * 50
        self.router = audio.Router(self.plan, self.options["mode"] == "mix")
        self.groups = {}
        for output in self.plan["outputs"]:
            self.groups.setdefault(output["format"], []).append(output)
        self.sinks = workers if workers is not None else {}
        self.keys = {
            fmt: [tuple(row["channels"]) for row in items]
            for fmt, items in self.groups.items()
        }
        self.converters = {}
        self.largest = 0
        self.started = False
        self.events = {}
        self._save()

    def _save(self) -> None:
        path = self.folder / "index.json"
        self.library.metadata(path, self.meta)
        self.index_bytes = path.stat().st_size
        self.library.budget.index_bytes = self.index_bytes

    def _account(self) -> None:
        files = []
        for item in self.plan["outputs"]:
            leaf = f"{self.part_number:06d}-" + item["leaf"]
            files.extend(
                (self.folder / leaf, self.folder / (leaf + ".partial"))
            )
        self.library.products.update(self.folder, *files)

    def _check_space(self, folder: Path) -> None:
        if self.index_bytes:
            self._account()
        minimum = required_space(self.plan, self.index_bytes)
        self.library.products.require(minimum - RESERVE)
        if shutil.disk_usage(folder).free <= minimum:
            raise OSError(errno.ENOSPC, "space")

    def _archive_events(self) -> None:
        # Each closed span is emitted once. Never split an open half-interval.
        page = {"inputs": [], "gaps": []}
        active = {id(row) for row in self.events.values()}
        for key in page:
            page[key] = [r for r in self.meta[key] if id(r) not in active]
        if len(json.dumps(page).encode()) > PAGE_BYTES:
            raise ValueError("event page overflow")
        number = self.meta["eventPages"]
        path = self.folder / f"events-{number:08d}.json"
        if os.path.lexists(path):
            raise FileExistsError("event page conflict")
        raw = _encode(page)
        self.meta["pendingPage"] = hashlib.sha256(raw).hexdigest()
        self._save()
        self.library.metadata(path, page)
        _commit_page(self.meta, page)
        self._save()

    def _output(self, fmt: str, action: Callable, *args) -> int:
        """Propagates shared storage failures, isolating a failed codec."""
        try:
            return action(*args) or 0
        except OSError as exc:
            if exc.errno in (
                errno.ENOSPC,
                errno.EDQUOT,
                errno.EIO,
                errno.EROFS,
                errno.EACCES,
            ):
                raise
            self._fail(fmt, exc)
        except Exception as exc:  # noqa: BLE001 - isolate any one codec failure
            self._fail(fmt, exc)
        return 0

    def _fail(self, fmt: str, exc: Exception) -> None:
        sink = self.sinks.pop(fmt, None)
        if sink:
            sink.close()
        self.groups.pop(fmt)
        self.meta["errors"].append(
            {
                "format": fmt,
                "from": self.part_start,
                "at": self.meta["ticks"],
                "part": self.part_number,
                "reason": "encode",
            }
        )
        self._save()
        if not self.groups:
            raise sinks.FormatError("no remaining output") from exc

    def _open_output(self, fmt: str) -> None:
        if fmt not in self.sinks:
            factory = (
                sinks.Worker if self.options["secondary"] else sinks.Streams
            )
            self.sinks[fmt] = factory(self.folder, self.groups[fmt])
        self.sinks[fmt].begin(self.part_number)

    def _begin(self) -> None:
        self.part_number += 1
        self.part_start = self.meta["ticks"]
        self.largest = 0
        self.converters.clear()
        if self.plan["resampling"]:
            for items in self.groups.values():
                for item in items:
                    keys = tuple(item["channels"])
                    if keys not in self.converters:
                        self.converters[keys] = audio.RateConverter(
                            item["layout"], len(keys), item["sampleRateHz"]
                        )
        for fmt in list(self.groups):
            self._output(fmt, self._open_output, fmt)
        self.started = True

    def _commit(self) -> None:
        if not self.started:
            return
        self.started = False
        # A capacity stop must still use its preallocated trailer allowance.
        if shutil.disk_usage(self.folder).free <= RESERVE:
            self.meta["lowSpace"] = True
        if self.converters:
            self._send({k: c.convert(None) for k, c in self.converters.items()})
        for fmt, sink in list(self.sinks.items()):
            self._output(fmt, sink.finish)
            for item in self.groups.get(fmt, ()):
                name = f"{self.part_number:06d}-" + item["leaf"]
                final = self.folder / name
                (self.folder / (name + ".partial")).rename(final)
                count = final.stat().st_size
                self.meta["files"].append(
                    item
                    | {
                        "name": name,
                        "bytes": count,
                        "from": self.part_start,
                        "to": self.meta["ticks"],
                    }
                )
                self.meta["size"] += count
        self._account()
        self._save()

    def _observe(self, source: dict, block: bytes | None, tick: int) -> None:
        name = source["id"]
        count = len(block) // len(audio.SILENCE) if block else 0
        current = self.events.get(name)
        if not current or current.get("actual", 0) != count:
            current = {"channel": name, "from": tick}
            if count:
                current.update(
                    actual=count,
                    stored=source["width"],
                    conversion=audio.adaptation(source, count),
                )
            if len(self.meta["inputs"]) + len(self.meta["gaps"]) >= PAGE_ROWS:
                self._archive_events()
            self.meta["inputs" if count else "gaps"].append(current)
            self.events[name] = current
        current["to"] = tick + 1

    def _send(self, packed: dict) -> int:
        largest = 0
        for fmt, sink in list(self.sinks.items()):
            blocks = [packed[k] for k in self.keys[fmt]]
            largest = max(largest, self._output(fmt, sink.write, blocks))
        return largest

    def append(self, speaker: bytes | None, mics: dict | bytes | None) -> None:
        """Writes a single tick using the same accounting as live capture."""
        self.extend([(speaker, mics)])

    def extend(self, batch: list) -> None:
        """Combines pairs without crossing quota, segment or sync boundaries."""
        offset = 0
        while offset < len(batch):
            tick = self.meta["ticks"]
            count = min(
                2, len(batch) - offset, sinks.WINDOW - tick % sinks.WINDOW
            )
            if self.started and self.segment_ticks:
                count = min(count, self.part_start + self.segment_ticks - tick)
            # Resume single-tick checks close to a forced container rollover.
            if self.largest + (2 << 20) >= LIMIT:
                count = 1
            self._append(batch[offset : offset + count])
            offset += count

    def _append(self, batch: list) -> None:
        tick = self.meta["ticks"]
        if tick % sinks.WINDOW == 0 or not self.started:
            self._check_space(self.folder)
            if self.started:
                for fmt, sink in list(self.sinks.items()):
                    self._output(fmt, sink.renew)
        if not self.started:
            self._begin()
        packed = {}
        for index, (speaker, mics) in enumerate(batch):
            inputs = mics if isinstance(mics, dict) else {"mic1": mics}
            inputs = inputs | {"speaker": speaker}
            for source in self.plan["sources"]:
                self._observe(source, inputs.get(source["id"]), tick + index)
            mapped = self.router.map(inputs)
            if not index:
                packed = mapped
            else:
                for keys, block in mapped.items():
                    packed[keys] += block
        for keys, converter in self.converters.items():
            packed[keys] = converter.convert(packed[keys])
        self.largest = self._send(packed)
        self.meta["ticks"] += len(batch)
        if (
            self.segment_ticks
            and self.meta["ticks"] - self.part_start >= self.segment_ticks
        ) or self.largest >= LIMIT:
            self._commit()
        elif self.meta["ticks"] % 250 == 0:
            for fmt, sink in list(self.sinks.items()):
                self._output(fmt, sink.flush)
            self._save()

    def finish(self, state: str = "saved") -> None:
        """Finalizes surviving outputs and reaps both subprocesses."""
        try:
            self._commit()
        except sinks.FormatError:
            state = "interrupted"
        finally:
            for sink in self.sinks.values():
                sink.close()
            self.sinks.clear()
            self._account()
        for event in self.meta["errors"]:
            event["to"] = self.meta["ticks"]
        if self.meta["errors"] and state == "saved":
            state = "partial" if self.groups else "interrupted"
        self.meta["state"] = state
        self._save()
