"""Official asset verification shared by the manager and standalone helper."""

import hashlib
import json
import os
import re
import shutil
import stat
import struct
import subprocess
import zlib
from collections.abc import Callable
from pathlib import Path

APP_VERSION = "1.0.0"
VERSION = "v1.19.36"
LATEST = "https://api.github.com/repos/MetaCubeX/mihomo/releases/latest"
MAX_ARCHIVE = 48 << 20
MAX_ELF = 96 << 20
MAX_FONT = 32 << 20
MAX_RELEASES = 128
SHA = re.compile("[a-f0-9]{64}")
# The old baseline was not written to the cache. Recognize installed slots
# and interrupted transactions by exact digest without offering a downgrade.
_PREVIOUS = {
    "armhf": (
        "armv7",
        21064406,
        56164478,
        "d25c93042cbb908e84b48a02eb048fd134954d275b79fbe60d1da726614c8a68",
        "a1b30e5c4c5fb9107e091ce0b236a99ef41b7d7fb8ae9b9cf0dee7cc81624f73",
        1,
        40,
    ),
    "arm64": (
        "arm64",
        20698645,
        57344126,
        "c905e5b269be631c0b0335ea23e26693d168f01ffc6bedcd818f6e7fa86fcf94",
        "482a2c247334e892356598d956d492067d100cc7cc874145b0e0c96e4529db13",
        2,
        183,
    ),
}
ASSETS = {
    "armhf": (
        "armv7",
        23308791,
        61997182,
        "e280af3d2ddec6b0d9d41d11c3369cd5e12104668750c1f044ec62375192df6c",
        "290db9b766ddd30a9a4f83eefabe29df3ca6925c7d7747c9ea72eb34686764a7",
        1,
        40,
    ),
    "arm64": (
        "arm64",
        22864950,
        63111294,
        "8ded8c0519e8c10cecdc0e41f1317e798c47947f7337c91a562600ab3ce60925",
        "12cbf5bb870769a50ca876c75220569ccb415e2aac1c2a0c23c289a1a5c778f5",
        2,
        183,
    ),
}


def architecture() -> str:
    """Cross-checks dpkg architecture against the running Python ELF."""
    arch = (
        subprocess.check_output(
            ["/usr/bin/dpkg", "--print-architecture"], env={}, timeout=3
        )
        .decode()
        .strip()
    )
    with open("/proc/self/exe", "rb") as stream:
        check_elf(stream.read(64), arch)
    return arch


def check_elf(data: bytes, arch: str) -> None:
    """Rejects unsupported ELF class, byte order or machine."""
    if (
        arch not in ASSETS
        or len(data) < 20
        or data[:4] != b"\x7fELF"
        or data[4:6] != bytes((ASSETS[arch][-2], 1))
        or struct.unpack_from("<H", data, 18)[0] != ASSETS[arch][-1]
    ):
        raise ValueError("架构不匹配")


def version(value: str) -> tuple[int, ...]:
    """Returns the numeric components of a stable tag or raises ValueError."""
    if not isinstance(value, str) or not re.fullmatch(
        r"v(?:0|[1-9][0-9]{0,5})(?:\.(?:0|[1-9][0-9]{0,5})){2}", value
    ):
        raise ValueError("版本格式错误")
    return tuple(map(int, value[1:].split(".")))


def official(arch: str, tag: str = VERSION) -> str:
    """Builds the only allowed download URL for a stable tag and local ABI."""
    version(tag)
    return (
        "https://github.com/MetaCubeX/mihomo/releases/download/"
        f"{tag}/mihomo-linux-{ASSETS[arch][0]}-{tag}.gz"
    )


def baseline(arch: str) -> dict:
    """Returns the bundled offline reference for this architecture."""
    return _reference(arch, VERSION, ASSETS[arch])


def _reference(arch: str, tag: str, asset: tuple) -> dict:
    _, size, length, digest, local, *_ = asset
    return {
        "version": tag,
        "arch": arch,
        "bytes": size,
        "sha256": digest,
        "expandedBytes": length,
        "expandedSha256": local,
    }


def _validate(doc: dict, arch: str) -> None:
    fields = {"version", "arch", "bytes", "sha256"}
    if not isinstance(doc, dict) or set(doc) not in (
        fields,
        fields | {"expandedBytes", "expandedSha256"},
    ):
        raise ValueError("内核记录格式错误")
    if (
        arch not in ASSETS
        or doc["arch"] != arch
        or version(doc["version"]) < version(VERSION)
        or type(doc["bytes"]) is not int
        or not 0 < doc["bytes"] <= MAX_ARCHIVE
        or not isinstance(doc["sha256"], str)
        or not SHA.fullmatch(doc["sha256"])
    ):
        raise ValueError("内核版本、架构、大小或摘要错误")
    if "expandedBytes" in doc and (
        type(doc["expandedBytes"]) is not int
        or not 64 <= doc["expandedBytes"] <= MAX_ELF
        or not isinstance(doc["expandedSha256"], str)
        or not SHA.fullmatch(doc["expandedSha256"])
    ):
        raise ValueError("本地内核记录错误")


def asset(response: dict, arch: str) -> dict:
    """Extracts one exact uploaded gzip. Rejects ambiguous release metadata."""
    if (
        not isinstance(response, dict)
        or response.get("draft") is not False
        or response.get("prerelease") is not False
        or not isinstance(response.get("assets"), list)
    ):
        raise ValueError("需要官方稳定版")
    tag = response.get("tag_name")
    url = official(arch, tag)
    matches = [
        item
        for item in response["assets"]
        if isinstance(item, dict) and item.get("name") == url.rsplit("/", 1)[1]
    ]
    if len(matches) != 1:
        raise ValueError("官方发布文件缺失或重复")
    item = matches[0]
    digest = item.get("digest")
    if (
        item.get("state") != "uploaded"
        or item.get("browser_download_url") != url
        or not isinstance(digest, str)
        or not digest.startswith("sha256:")
    ):
        raise ValueError("官方来源或 SHA-256 不可用")
    doc = {
        "version": tag,
        "arch": arch,
        "bytes": item.get("size"),
        "sha256": digest[7:],
    }
    _validate(doc, arch)
    return doc


def latest() -> dict:
    """Reads GitHub over bounded HTTPS in the isolated query process."""
    from . import codec, transfer

    code, _, raw = transfer.request(
        LATEST,
        codec.MIB,
        single=True,
        fields={
            "user-agent": "Clash-Go/" + APP_VERSION,
            "accept": "application/vnd.github+json",
        },
    )
    if code != 200:
        raise ValueError("无法读取官方版本")
    return asset(codec.decode(raw, codec.MIB), architecture())


def _unique(pairs):
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError("字段重复")
    return result


def _regular(path: Path, limit: int) -> int:
    info = path.lstat()
    if (
        not stat.S_ISREG(info.st_mode)
        or info.st_nlink != 1
        or info.st_uid not in (0, os.geteuid())
        or info.st_mode & 0o022
        or path.resolve() != path
        or path.is_mount()
        or info.st_size > limit
    ):
        raise ValueError("文件归属或大小异常")
    return info.st_size


def _elf(path: Path, arch: str) -> dict:
    length = _regular(path, MAX_ELF)
    with path.open("rb") as stream:
        try:
            check_elf(stream.read(64), arch)
        except ValueError as exc:
            raise UnknownCore("内核 ELF 不匹配") from exc
        stream.seek(0)
        digest = hashlib.file_digest(stream, "sha256").hexdigest()
    return {"expandedBytes": length, "expandedSha256": digest}


def matches(raw: bytes, doc: dict) -> bool:
    """Checks the original compressed bytes against a release asset."""
    return (
        len(raw) == doc["bytes"]
        and hashlib.sha256(raw).hexdigest() == doc["sha256"]
    )


def expand(
    raw: bytes, target: Path, arch: str, doc: dict | None = None
) -> dict:
    """Verifies a gzip, expands one bounded member and measures its ELF."""
    if doc is None:
        doc = baseline(arch)
    _validate(doc, arch)
    if len(raw) < 18 or not matches(raw, doc):
        raise ValueError("压缩文件 SHA-256 或大小不匹配")
    length = int.from_bytes(raw[-4:], "little")
    if not 64 <= length <= MAX_ELF:
        raise ValueError("内核展开超限")
    if shutil.disk_usage(target.parent).free < length + (8 << 20):
        raise OSError("空间不足")
    stream = zlib.decompressobj(31)
    with target.open("xb") as output:
        os.fchmod(output.fileno(), 0o600)
        for index in range(0, len(raw), 65536):
            data = raw[index : index + 65536]
            while data:
                output.write(stream.decompress(data, 262144))
                if output.tell() > length or stream.unused_data:
                    raise ValueError("内核展开超限")
                data = stream.unconsumed_tail
        if not stream.eof or output.tell() != length:
            raise ValueError("文件截断")
        output.flush()
        os.fsync(output.fileno())
    measured = _elf(target, arch)
    if "expandedSha256" in doc and measured != {k: doc[k] for k in measured}:
        raise ValueError("内核与上次解压结果不符")
    target.chmod(0o755)
    return {**doc, **measured}


class UnknownCore(ValueError):
    """Existing ELF has no matching local reference. Never execute it."""


class Rotation:
    """Maintains protected official references and a two-slot transaction."""

    def __init__(self, root: Path, record: Path, arch: str, write: Callable):
        self.root, self.arch, self.write = root, arch, write
        self.pending = record / "rotation.json"
        self.cache = record / "releases.json"

    def catalog(self) -> list[dict]:
        """Returns this ABI's protected release records plus the offline base."""
        rows = []
        if os.path.lexists(self.cache):
            _regular(self.cache, 65536)
            if stat.S_IMODE(self.cache.stat().st_mode) != 0o600:
                raise ValueError("官方摘要记录权限异常")
            rows = json.loads(
                self.cache.read_bytes(), object_pairs_hook=_unique
            )
            if not isinstance(rows, list) or len(rows) > MAX_RELEASES:
                raise ValueError("官方摘要记录异常")
            for doc in rows:
                _validate(doc, self.arch)
        return [*rows, baseline(self.arch)]

    def _save(self, doc: dict) -> None:
        rows = self.catalog()[:-1]
        if doc in rows or doc == baseline(self.arch):
            return
        rows = [r for r in rows if r["sha256"] != doc["sha256"]]
        if len(rows) >= MAX_RELEASES:
            # Never discard the evidence for either installed slot.
            keep = {
                _elf(self.root / name / "mihomo", self.arch)["expandedSha256"]
                for name in ("active", "previous")
                if (self.root / name).exists()
            }
            for index, item in enumerate(rows):
                if item.get("expandedSha256") not in keep:
                    rows.pop(index)
                    break
            else:
                raise ValueError("官方摘要记录已满")
        self.write(self.cache, json.dumps([*rows, doc]).encode())
        if self.catalog()[:-1] != [*rows, doc]:
            raise ValueError("官方摘要保存失败")

    def remember(self, doc: dict) -> dict:
        """Accepts only compressed metadata from the independent query task."""
        _validate(doc, self.arch)
        if "expandedSha256" in doc or self.pending.exists():
            raise ValueError("版本查询状态异常")
        for old in self.catalog():
            if old["sha256"] == doc["sha256"]:
                if any(old[k] != v for k, v in doc.items()):
                    raise ValueError("官方记录冲突")
                return old
        self._save(doc)
        return doc

    def info(self, name: str) -> dict:
        """Matches a slot to protected ELF evidence, ignoring legacy metadata."""
        if name not in ("active", "previous", "staged", "retired"):
            raise ValueError("无效槽位")
        path = self.root / name
        if path.is_symlink() or path.is_mount():
            raise ValueError("槽位归属冲突")
        if not path.exists():
            return {}
        if (
            path.stat().st_uid != os.geteuid()
            or path.stat().st_mode & 0o022
            or {p.name for p in path.iterdir()} - {"mihomo", "release.json"}
        ):
            raise ValueError("槽位归属冲突")
        if os.path.lexists(path / "release.json"):
            _regular(path / "release.json", 65536)
        measured = _elf(path / "mihomo", self.arch)
        previous = _reference(self.arch, "v1.19.35", _PREVIOUS[self.arch])
        for doc in [*self.catalog(), previous]:
            if all(doc.get(k) == v for k, v in measured.items()):
                return doc
        raise UnknownCore("内核未核验，请重新导入对应官方 gzip")

    def _slots(self):
        slots = {}
        unknown = []
        for name in ("active", "previous"):
            try:
                slots[name] = self.info(name)
            except UnknownCore:
                slots[name] = {}
                unknown.append(name)
        return slots["active"], slots["previous"], unknown

    def status(self) -> dict:
        """Reports unrecognized slots without blocking management or recovery."""
        active, previous, unknown = self._slots()
        return {
            "active": active.get("version"),
            "previous": previous.get("version"),
            "unverified": unknown,
            "pending": self.pending.exists(),
        }

    def _flush(self):
        fd = os.open(self.root, os.O_DIRECTORY)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)

    def _move(self, source, target, digest):
        if (
            not digest
            or self.info(source).get("expandedSha256") != digest
            or os.path.lexists(self.root / target)
        ):
            raise ValueError("轮换记录冲突")
        (self.root / source).rename(self.root / target)
        self._flush()

    def _remove(self, name, digest):
        if not os.path.lexists(self.root / name):
            return
        if self.info(name).get("expandedSha256") != digest:
            raise ValueError("版本归属冲突")
        for leaf in ("release.json", "mihomo"):
            (self.root / name / leaf).unlink(missing_ok=True)
        (self.root / name).rmdir()
        self._flush()

    def _clear(self):
        self._flush()
        self.pending.unlink()
        fd = os.open(self.pending.parent, os.O_DIRECTORY)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)

    def _discard_partial(self):
        stage = self.root / "staged"
        if os.path.lexists(stage):
            if (
                stage.is_symlink()
                or stage.is_mount()
                or stage.stat().st_uid != os.geteuid()
                or stage.stat().st_mode & 0o022
                or {p.name for p in stage.iterdir()} - {"mihomo"}
            ):
                raise ValueError("暂存归属不明")
            if os.path.lexists(stage / "mihomo"):
                _regular(stage / "mihomo", MAX_ELF + 262144)
                (stage / "mihomo").unlink()
            stage.rmdir()
        self._clear()

    def prepare(self, tag: str | None, raw: bytes = b"") -> dict:
        """Stages by protected reference or selects the verified rollback slot."""
        if self.pending.exists() or any(
            os.path.lexists(self.root / n) for n in ("staged", "retired")
        ):
            raise ValueError("尚有未结轮换")
        if tag is None:
            old, previous = self.info("active"), self.info("previous")
            if not previous or not old or raw:
                raise ValueError("缺少回退版本")
            doc = previous
        else:
            digest = hashlib.sha256(raw).hexdigest()
            doc = next(
                (
                    item
                    for item in self.catalog()
                    if item["version"] == tag
                    and item["sha256"] == digest
                    and item["bytes"] == len(raw)
                ),
                None,
            )
            if not doc:
                raise ValueError("没有匹配的官方摘要")
            old, previous, unknown = self._slots()
            if not unknown and old and version(tag) <= version(old["version"]):
                raise ValueError("禁止降级或重复安装")
            self.write(self.pending, {"phase": "preparing"})
            stage = self.root / "staged"
            stage.mkdir(mode=0o700)
            try:
                doc = expand(raw, stage / "mihomo", self.arch, doc)
                if unknown:
                    # A legacy slot can be rebound only to identical ELF bytes.
                    if not any(
                        _elf(self.root / name / "mihomo", self.arch)[
                            "expandedSha256"
                        ]
                        == doc["expandedSha256"]
                        for name in unknown
                    ):
                        raise ValueError("请导入待核验槽位的原始压缩包")
                    self._save(doc)
                    self._discard_partial()
                    return {**doc, "recovered": True}
                self._save(doc)
                stage.chmod(0o755)
                self.info("staged")
                self._flush()
            except Exception:
                self._discard_partial()
                raise
        self.write(
            self.pending,
            {
                "old": old.get("expandedSha256"),
                "previous": previous.get("expandedSha256"),
                "new": doc["expandedSha256"],
                "rollback": tag is None,
                "phase": "verified",
            },
        )
        return doc

    def switch(self) -> None:
        """Moves only individually verified directories on the same filesystem."""
        row = json.loads(self.pending.read_bytes())
        if row["phase"] != "verified":
            raise ValueError("未校验")
        if row["previous"]:
            self._move("previous", "retired", row["previous"])
        if row["old"]:
            self._move("active", "previous", row["old"])
        self._move(
            "retired" if row["rollback"] else "staged", "active", row["new"]
        )

    def finish(self, commit: bool) -> None:
        """Commits after live readback, or rolls back any interrupted rename."""
        if not self.pending.exists():
            return
        row = json.loads(self.pending.read_bytes())
        if row["phase"] == "preparing":
            if commit:
                raise ValueError("候选未就绪")
            self._discard_partial()
            return
        if commit:
            if self.info("active").get("expandedSha256") != row["new"]:
                raise ValueError("缺少候选")
            row["phase"] = "committed"
            self.write(self.pending, row)
        if row["phase"] == "committed":
            self._remove("retired", row["previous"])
        else:
            active = self.info("active").get("expandedSha256")
            if active == row["new"]:
                self._move(
                    "active", "retired" if row["rollback"] else "staged", active
                )
            if row["old"] and not (self.root / "active").exists():
                self._move("previous", "active", row["old"])
            if (self.root / "retired").exists():
                self._move("retired", "previous", row["previous"])
            if self.info("active").get("expandedSha256") != row["old"]:
                raise ValueError("回退核验失败")
            self._remove("staged", row["new"])
        self._clear()


def font_data(raw: bytes) -> tuple[dict, bytes]:
    """Checks the font format, glyph-map binding and license before loading."""
    if not 4 < len(raw) <= MAX_FONT:
        raise ValueError("字库大小错误")
    size = struct.unpack("!I", raw[:4])[0]
    if size > 2 << 20 or size + 4 >= len(raw):
        raise ValueError("映射大小错误")
    doc = json.loads(raw[4 : 4 + size], object_pairs_hook=_unique)
    font = raw[4 + size :]
    if (
        not isinstance(doc, dict)
        or not isinstance(doc.get("license"), str)
        or not isinstance(doc.get("mapping"), dict)
        or len(font) < 12
        or font[:4] not in (bytes.fromhex("00010000"), b"OTTO", b"ttcf")
        or doc.get("mappingVersion") != 1
        or doc.get("face") != 0
        or doc.get("unicode") != "16.0.0"
        or not doc["license"].strip()
        or len(doc["mapping"]) > 30000
        or any(
            type(v) is not int or not 0 < v < 65536 or len(k) > 64
            for k, v in doc["mapping"].items()
        )
        or hashlib.sha256(font).hexdigest() != doc.get("digest")
    ):
        raise ValueError("字库映射不匹配")
    return doc, font


def check_face(raw: bytes) -> None:
    """Loads the approved font only in the unprivileged management service."""
    import freetype

    doc, font = font_data(raw)
    try:
        face = freetype.Face.from_bytes(font)
    except freetype.FT_Exception as exc:
        raise ValueError("无法打开字库") from exc
    if any(index >= face.num_glyphs for index in doc["mapping"].values()):
        raise ValueError("字形编号超出字库范围")


def _font_pointer(path: Path) -> dict:
    _regular(path, 131072)
    index = json.loads(path.read_bytes(), object_pairs_hook=_unique)
    if not isinstance(index, dict) or set(index) != {"active", "previous"}:
        # Old indices are not an authority for the user's expected hash.
        return {}
    return index


def _read_font(root: Path, digest: str) -> bytes:
    if not isinstance(digest, str) or not SHA.fullmatch(digest):
        raise ValueError("字库摘要无效")
    file = root / (digest + ".font")
    _regular(file, MAX_FONT)
    raw = file.read_bytes()
    if hashlib.sha256(raw).hexdigest() != digest:
        raise ValueError("字库摘要不符")
    return raw


def install_font(app: Path, expected: str, raw: bytes, write: Callable) -> dict:
    """Publishes a verified font and retains one usable fallback by digest."""
    if hashlib.sha256(raw).hexdigest() != expected:
        raise ValueError("字库 SHA-256 不符")
    font_data(raw)
    root = app / "resources"
    for directory in (root, root / "fonts"):
        if not directory.exists():
            directory.mkdir()
            directory.chmod(0o755)
        if (
            directory.resolve() != directory
            or directory.is_mount()
            or directory.stat().st_uid != os.geteuid()
            or directory.stat().st_mode & 0o022
        ):
            raise ValueError("字库路径冲突")
    root = root / "fonts"
    pointer = root / "current.json"
    old = _font_pointer(pointer) if os.path.lexists(pointer) else {}
    file = root / (expected + ".font")
    if not os.path.lexists(file):
        write(file, raw, 0o644, exclusive=True)
    _read_font(root, expected)
    previous = None
    retired = None
    for item in (old.get("active"), old.get("previous")):
        if item is None or item == expected or item == previous:
            continue
        try:
            _read_font(root, item)
        except (OSError, ValueError):
            continue
        if previous is None:
            previous = item
        else:
            retired = root / (item + ".font")
    current = {"active": expected, "previous": previous}
    if old != current:
        write(pointer, current, 0o644)
        if _font_pointer(pointer) != current:
            raise ValueError("字库索引异常")
    if retired is not None:
        retired.unlink()
    return {"digest": expected, "size": len(raw)}


def load_font(app: Path) -> tuple[dict, bytes]:
    """Returns the first intact, approved font or raises ValueError."""
    root = app / "resources/fonts"
    index = _font_pointer(root / "current.json")
    for digest in (index.get("active"), index.get("previous")):
        try:
            return font_data(_read_font(root, digest))
        except (ValueError, OSError, KeyError, TypeError, AttributeError):
            continue
    raise ValueError("扩展字体不可用")


if __name__ == "__main__":
    print(json.dumps(latest()))
