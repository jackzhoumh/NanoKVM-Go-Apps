"""Check project files and the Git index locally without executing app code."""

from __future__ import annotations

import argparse
import dataclasses
import hashlib
import io
import os
import pathlib
import stat
import subprocess
import sys
from typing import BinaryIO

if __package__:
    from _tools import app_archive, guidance, privacy_rules
else:
    import app_archive
    import guidance
    import privacy_rules


_CACHE_DIRS = frozenset(
    {
        "__pycache__",
        ".venv",
        "venv",
        ".mypy_cache",
        ".pytest_cache",
        ".ruff_cache",
        ".tox",
        ".nox",
    }
)


def _report(source: str, name: str, problems: set[str]) -> None:
    """Prints relative locations, masking questionable names as stable IDs."""
    if privacy_rules.path_issues(name):
        digest = hashlib.sha256(os.fsencode(name)).hexdigest()
        name = f"<已隐藏路径 #{digest[:10]}>"
    for message in sorted(problems):
        print(f"[{source}] {name}  {message}", file=sys.stderr)


@dataclasses.dataclass
class _Scan:
    """Checks one coherent snapshot without borrowing files from another."""

    source: str
    files: int = 0
    packages: int = 0
    errors: int = 0
    apps: set[str] = dataclasses.field(default_factory=set)
    rules: set[str] = dataclasses.field(default_factory=set)
    required_targets: dict[str, str] = dataclasses.field(default_factory=dict)
    regular_targets: set[str] = dataclasses.field(default_factory=set)

    def report(self, name: str, problems: set[str]) -> None:
        if problems:
            self.errors += len(problems)
            _report(self.source, name, problems)

    def inspect(
        self, name: str, stream: BinaryIO, *, indexed: bool = False
    ) -> None:
        """Audits regular files from disk or an immutable Git blob."""
        self.files += 1
        parts = name.split("/")
        problems = privacy_rules.path_issues(name)
        if name in guidance.LINKS:
            problems.add("规范入口必须使用登记的相对软链接")
        if name in guidance.TARGETS.values() and stream.read(1):
            self.regular_targets.add(name)
            stream.seek(0)
        if (
            indexed
            and parts[0] == ".agents"
            and name not in guidance.SKILLS.values()
        ):
            problems.add("仅可跟踪已登记的工程技能文件")
        is_release = len(parts) == 2 and parts[0] == "dist"
        if name.endswith(".zip") and is_release:
            self.packages += 1
            problems.update(app_archive.check(stream, parts[-1]))
        elif parts[0] == "dist" or name.lower().endswith(".zip"):
            problems.add("仅允许根目录 dist 直属的正式应用 ZIP")
        else:
            problems.update(
                privacy_rules.content_issues(stream, name, indexed=indexed)
            )

        if (
            len(parts) == 2
            and not parts[0].startswith(("_", "."))
            and parts[0] not in ("dist", "docs")
        ):
            app, leaf = parts
            if leaf in ("main.py", "app.json"):
                self.apps.add(app)
            if leaf == "app.json":
                stream.seek(0)
                _, issues = privacy_rules.manifest_issues(stream.read(), app)
                problems.update(issues)
            elif leaf == ".gitignore":
                stream.seek(0)
                if any(
                    line.strip() and not line.lstrip().startswith(b"#")
                    for line in stream
                ):
                    self.rules.add(app)
        self.report(name, problems)

    def link(self, name: str, target: str) -> None:
        """Checks a link as data, never opening the referenced file."""
        self.files += 1
        problems = privacy_rules.path_issues(name)
        problems.update(privacy_rules.path_issues(target))
        path = pathlib.PurePosixPath(target)
        if name in guidance.LINKS:
            if guidance.LINKS[name] != target:
                problems.add("规范入口与登记的相对目标不同")
            else:
                self.required_targets[name] = guidance.TARGETS[name]
        elif (
            path.is_absolute()
            or ".." in path.parts
            or name.startswith(("dist/", ".agents/"))
            or name in guidance.TARGETS.values()
            or name.endswith(("/AGENTS.md", "/AGENTS.override.md"))
        ):
            problems.add("移除外部路径或发布目录中的软链接")
        self.report(name, problems)

    def finish(self) -> int:
        """Checks application boundaries and reports snapshot coverage."""
        for name, target in self.required_targets.items():
            if target not in self.regular_targets:
                self.report(name, {"本次检查范围缺少非空规范正文或目标不是普通文件"})
        for app in sorted(self.apps - self.rules):
            self.report(f"{app}/.gitignore", {"请添加独立且有效的应用忽略规则"})
        print(
            f"{self.source}检查了 {self.files} 个文件、"
            f"{len(self.apps)} 个应用、"
            f"{self.packages} 个发布包，发现 {self.errors} 项问题。"
        )
        return self.errors


def _walk_error(error: OSError) -> None:
    raise error


def _worktree(root: pathlib.Path) -> int:
    """Includes untracked and ignored inputs except Git internals and caches."""
    scan = _Scan("工作区")
    for directory, dirs, names in os.walk(root, onerror=_walk_error):
        parent = pathlib.Path(directory)
        prefix = parent.relative_to(root)
        for folder in dirs.copy():
            if folder == ".git":
                dirs.remove(folder)
            elif (parent / folder).is_symlink():
                dirs.remove(folder)
                names.append(folder)
            elif prefix == pathlib.Path("dist"):
                scan.report(
                    (prefix / folder).as_posix(), {"移除发布目录中的子目录"}
                )
            elif folder in _CACHE_DIRS:
                dirs.remove(folder)
        for leaf in sorted(names):
            if leaf == ".git":
                continue
            path = parent / leaf
            name = (prefix / leaf).as_posix()
            try:
                mode = path.lstat().st_mode
                if stat.S_ISLNK(mode):
                    scan.link(name, os.readlink(path))
                elif stat.S_ISREG(mode):
                    with path.open("rb") as stream:
                        scan.inspect(name, stream)
                else:
                    scan.report(name, {"无法验证特殊文件，请移出工程"})
            except OSError:
                scan.report(name, {"文件无法读取，请检查文件状态和权限"})
    return scan.finish()


def _git(root: pathlib.Path, *args: str) -> bytes:
    return subprocess.run(
        ["git", *args],
        cwd=root,
        check=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
    ).stdout


def _index(root: pathlib.Path) -> int:
    """Checks all indexed blobs, including staged edits and forced additions."""
    marker = root / ".git"
    if not marker.exists() or (marker.is_dir() and not any(marker.iterdir())):
        print("工程无可用 Git 索引，本次仅检查工作区。")
        return 0

    scan = _Scan("Git 索引")
    entries = _git(root, "ls-files", "--stage", "-z")
    ignored = _git(
        root, "ls-files", "-ci", "--exclude-per-directory=.gitignore", "-z"
    )
    for raw_name in ignored.split(b"\0"):
        if raw_name:
            scan.report(os.fsdecode(raw_name), {"请将被忽略的文件移出索引"})
    for entry in entries.split(b"\0"):
        if not entry:
            continue
        metadata, raw_name = entry.split(b"\t", 1)
        mode, object_id, stage = metadata.split()
        name = os.fsdecode(raw_name)
        if stage != b"0" or mode not in (b"100644", b"100755", b"120000"):
            scan.report(name, {"请检查合并冲突或无法审计的索引条目"})
            continue
        data = _git(root, "cat-file", "blob", object_id.decode("ascii"))
        if mode == b"120000":
            scan.link(name, os.fsdecode(data))
        else:
            scan.inspect(name, io.BytesIO(data), indexed=True)
    return scan.finish()


def main() -> int:
    """Returns 0 on success, 1 for violations, 2 for incomplete scans."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--root",
        type=pathlib.Path,
        default=pathlib.Path(__file__).resolve().parents[1],
        help="待检查的工程根目录，默认为工具所在工程",
    )
    args = parser.parse_args()
    try:
        root = args.root.resolve(strict=True)
        errors = _worktree(root) + _index(root)
    except (OSError, subprocess.CalledProcessError):
        print("检查未完成，请核对工程目录、权限及 Git 索引。", file=sys.stderr)
        return 2
    if errors:
        return 1
    print("隐私检查通过，未命中已配置的规则。")
    return 0


if __name__ == "__main__":
    sys.exit(main())
