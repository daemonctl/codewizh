"""Read bounded source snapshots without building or importing the target."""

from __future__ import annotations

import os
import stat
import subprocess
import zipfile
from dataclasses import dataclass
from pathlib import Path, PurePosixPath

from .identity import digest, fingerprint

MAX_FILES = 12_000
MAX_FILE = 2 * 1024 * 1024
MAX_TOTAL = 48 * 1024 * 1024
SKIP = {
    ".git",
    ".codegraph",
    ".codewizh",
    ".venv",
    "node_modules",
    "vendor",
    "dist",
    "target",
    "build",
    "__pycache__",
    ".runtime",
    "site-packages",
}
EXTENSIONS = {
    ".py": "python",
    ".java": "java",
    ".go": "go",
    ".cs": "csharp",
    ".kt": "kotlin",
    ".kts": "kotlin",
    ".rs": "rust",
    **dict.fromkeys((".c", ".h"), "c"),
    **dict.fromkeys((".cpp", ".cxx", ".cc", ".hpp", ".hh", ".hxx", ".ipp"), "cpp"),
    **dict.fromkeys((".js", ".jsx", ".mjs", ".cjs", ".ts", ".tsx", ".cts", ".mts"), "js"),
}
CONFIG = {
    "go.mod",
    "compile_commands.json",
    "Cargo.toml",
    "tsconfig.json",
    "jsconfig.json",
    "package.json",
    "lombok.config",
    "pom.xml",
    "web.xml",
    "build.gradle",
    "build.gradle.kts",
}


def valid_name(name: str) -> bool:
    return bool(name) and not (
        "\\" in name
        or "\x00" in name
        or ":" in name
        or any(part in ("", ".", "..") for part in name.split("/"))
    )


def language(name: str) -> str | None:
    path = PurePosixPath(name)
    if any(part in SKIP for part in path.parts):
        return None
    if path.name in CONFIG or path.suffix in (".graphqls", ".graphql", ".yaml", ".yml", ".csproj"):
        return "config"
    return EXTENSIONS.get(path.suffix.lower())


@dataclass
class Snapshot:
    origin: str
    revision: str | None
    contents: dict[str, bytes]
    manifest: dict[str, str]
    identity: str


def git(root, *args, data=None, check=True):
    return subprocess.run(
        ["git", "-C", str(root), *args],
        input=data,
        capture_output=True,
        timeout=60,
        check=check,
    )


def git_tree(root, ref):
    from dulwich.errors import NotGitRepository
    from dulwich.object_store import iter_tree_contents
    from dulwich.objectspec import parse_commit
    from dulwich.repo import Repo

    try:
        repo = Repo.discover(root)
    except NotGitRepository as err:
        raise ValueError("A Git reference needs a Git repository") from err
    contents, total = {}, 0
    with repo:
        try:
            commit = parse_commit(repo, ref)
        except (KeyError, ValueError) as err:
            raise ValueError(f"Unknown Git commit or ref: {ref}") from err
        prefix = "" if repo.bare else root.relative_to(Path(repo.path).resolve()).as_posix()
        prefix = prefix.rstrip("/") + "/" if prefix and prefix != "." else ""
        for entry in iter_tree_contents(repo.object_store, commit.tree):
            raw_name = os.fsdecode(entry.path)
            if not raw_name.startswith(prefix) or not stat.S_ISREG(entry.mode):
                continue
            name = raw_name[len(prefix) :]
            if not language(name):
                continue
            blob = repo.object_store[entry.sha]
            length = blob.raw_length()
            total += length
            check_bounds(name, length, total, len(contents) + 1)
            contents[name] = blob.data
        return commit.id.decode("ascii"), contents


def check_bounds(name, size, total, count):
    if not valid_name(name) or size > MAX_FILE or total > MAX_TOTAL or count > MAX_FILES:
        raise ValueError(f"Source path or snapshot limit exceeded: {name!r}")


def disk_paths(root):
    for base, dirs, names in os.walk(root, followlinks=False):
        dirs[:] = sorted(d for d in dirs if d not in SKIP and not (Path(base) / d).is_symlink())
        for name in sorted(names):
            yield (Path(base) / name).relative_to(root).as_posix()


def work_paths(root):
    if not any((parent / ".git").exists() for parent in (root, *root.parents)):
        yield from disk_paths(root)
        return
    try:
        managed = git(root, "rev-parse", "--is-inside-work-tree", check=False)
    except FileNotFoundError:
        managed = None
    if managed and managed.stdout.strip() == b"true":
        if git(root, "check-ignore", "-q", "--", ".", check=False).returncode == 0:
            yield from disk_paths(root)
        else:
            raw = git(root, "ls-files", "-co", "--exclude-standard", "-z", "--", ".").stdout
            yield from sorted({os.fsdecode(p) for p in raw.split(b"\0") if p})
        return
    from dulwich.ignore import IgnoreFilterManager
    from dulwich.repo import Repo

    with Repo.discover(root) as repo:
        repo_root = Path(repo.path).resolve()
        manager = IgnoreFilterManager.from_repo(repo)
        rel = root.relative_to(repo_root).as_posix()
        if rel != "." and manager.is_ignored(rel + "/"):
            yield from disk_paths(root)
            return
        tracked = {os.fsdecode(p) for p in repo.open_index()}
        for name in disk_paths(root):
            relative = (root / name).relative_to(repo_root).as_posix()
            if relative in tracked or not manager.is_ignored(relative):
                yield name


def read_snapshot(source: Path, ref: str | None = None) -> Snapshot:
    source = Path(source).resolve(strict=True)
    contents, revision, total = {}, None, 0
    if ref is not None:
        if not source.is_dir() or not ref:
            raise ValueError("A Git directory and nonempty revision are required")
        origin = "git"
        revision, contents = git_tree(source, ref)
    elif source.is_dir():
        origin = "worktree"
        for name in work_paths(source):
            if not language(name) or not valid_name(name):
                continue
            path = source / name
            if (
                not path.is_file()
                or path.resolve() != path
                or not stat.S_ISREG(path.stat().st_mode)
            ):
                continue
            # Bound the actual read even when the file changes during enumeration.
            with path.open("rb") as stream:
                raw = stream.read(MAX_FILE + 1)
            total += len(raw)
            check_bounds(name, len(raw), total, len(contents) + 1)
            contents[name] = raw
    else:
        origin = "zip"
        with zipfile.ZipFile(source) as archive:
            for item in archive.infolist():
                name = item.filename.rstrip("/")
                if not valid_name(name):
                    raise ValueError(f"Invalid archive member: {name!r}")
                mode = stat.S_IFMT(item.external_attr >> 16)
                if item.is_dir() or mode not in (0, stat.S_IFREG) or not language(name):
                    continue
                if name in contents:
                    raise ValueError(f"Duplicate archive member: {name}")
                total += item.file_size
                check_bounds(name, item.file_size, total, len(contents) + 1)
                contents[name] = archive.read(item)
    manifest = {name: digest(raw) for name, raw in contents.items()}
    return Snapshot(origin, revision, contents, manifest, fingerprint(manifest))
