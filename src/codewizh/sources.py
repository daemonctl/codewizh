"""Read bounded source snapshots without building or importing the target."""

from __future__ import annotations

import errno
import os
import stat
import zipfile
from dataclasses import dataclass
from pathlib import Path, PurePosixPath

from .identity import digest, fingerprint

DEFAULT_MAX_FILES = 12_000
MAX_CONFIGURED_FILES = 48_000
MAX_FILE = 2 * 1024 * 1024
MAX_TOTAL = 48 * 1024 * 1024
MAX_ZIP_BYTES = 96 * 1024 * 1024
MAX_ZIP_DIRECTORY = 8 * 1024 * 1024
MAX_ZIP_ENTRIES = 48_000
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


def read_work_file(root, name):
    """Read an ordinary source file through directory handles rooted in the checkout."""
    if not valid_name(name):
        return None
    parts = name.split("/")
    directory_flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
    try:
        parent = os.open(root, directory_flags)
    except (FileNotFoundError, NotADirectoryError):
        return None
    try:
        for part in parts[:-1]:
            child = os.open(part, directory_flags, dir_fd=parent)
            os.close(parent)
            parent = child
        fd = os.open(parts[-1], os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=parent)
        try:
            if not stat.S_ISREG(os.fstat(fd).st_mode):
                return None
            with os.fdopen(fd, "rb", closefd=False) as stream:
                return stream.read(MAX_FILE + 1)
        finally:
            os.close(fd)
    except OSError as exc:
        if exc.errno in (errno.ENOENT, errno.ENOTDIR, errno.ELOOP, errno.ENXIO):
            return None
        raise
    finally:
        os.close(parent)


def file_limit():
    raw = os.environ.get("CODEWIZH_MAX_FILES")
    if raw is None:
        return DEFAULT_MAX_FILES
    if not raw.isascii() or not raw.isdecimal() or len(raw) > 5 or not 1 <= int(raw) <= MAX_CONFIGURED_FILES:
        raise ValueError(f"CODEWIZH_MAX_FILES must be an integer from 1 to {MAX_CONFIGURED_FILES}")
    return int(raw)


def git_tree(root, ref, max_files):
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
            check_bounds(name, length, total, len(contents) + 1, max_files)
            contents[name] = blob.data
        return commit.id.decode("ascii"), contents


def check_bounds(name, size, total, count, max_files):
    if not valid_name(name):
        raise ValueError(f"Invalid source path: {name!r}")
    if count > max_files:
        raise ValueError(f"Snapshot exceeds the {max_files:,} eligible-file limit at {name!r}. Adjust CODEWIZH_MAX_FILES if needed.")
    if size > MAX_FILE:
        raise ValueError(f"Source exceeds the {MAX_FILE:,}-byte per-file limit: {name!r}")
    if total > MAX_TOTAL:
        raise ValueError(f"Snapshot exceeds the {MAX_TOTAL:,}-byte total limit at {name!r}")


def disk_paths(root):
    for base, dirs, names in os.walk(root, followlinks=False):
        dirs[:] = sorted(d for d in dirs if d not in SKIP and not (Path(base) / d).is_symlink())
        for name in sorted(names):
            yield (Path(base) / name).relative_to(root).as_posix()


def work_paths(root):
    if not any((parent / ".git").exists() for parent in (root, *root.parents)):
        yield from disk_paths(root)
        return
    # Read the index and ignore rules without invoking repository-configured Git helpers.
    from dulwich.ignore import IgnoreFilterManager
    from dulwich.repo import Repo

    with Repo.discover(root) as repo:
        if repo.bare:
            return
        repo_root = Path(repo.path).resolve()
        manager = IgnoreFilterManager.from_repo(repo)
        rel = root.relative_to(repo_root).as_posix()
        if rel != "." and manager.is_ignored(rel + "/"):
            yield from disk_paths(root)
            return
        tracked = repo.open_index()
        for name in disk_paths(root):
            relative = (root / name).relative_to(repo_root).as_posix()
            if os.fsencode(relative) in tracked or not manager.is_ignored(relative):
                yield name


def zip_contents(source, max_files):
    if not source.is_file():
        raise ValueError("Expected a regular ZIP archive")
    contents = {}
    total = 0
    with source.open("rb") as stream:
        if os.fstat(stream.fileno()).st_size > MAX_ZIP_BYTES:
            raise ValueError("ZIP archive exceeds input limit")
        # ZipFile constructs all entries up front. Inspect the bounded end record first,
        # including the ZIP64 values interpreted by the same standard-library reader.
        end = zipfile._EndRecData(stream)
        if end is None:
            raise zipfile.BadZipFile("Missing ZIP directory")
        if (end[zipfile._ECD_ENTRIES_TOTAL] > MAX_ZIP_ENTRIES
                or end[zipfile._ECD_SIZE] > MAX_ZIP_DIRECTORY):
            raise ValueError("ZIP directory exceeds input limit")
        with zipfile.ZipFile(stream) as archive:
            if len(archive.filelist) > MAX_ZIP_ENTRIES:
                raise ValueError("ZIP entry count exceeds input limit")
            for item in archive.infolist():
                name = item.filename.rstrip("/")
                if not valid_name(name):
                    raise ValueError(f"Invalid archive member: {name!r}")
                mode = stat.S_IFMT(item.external_attr >> 16)
                if item.is_dir() or mode not in (0, stat.S_IFREG) or not language(name):
                    continue
                if name in contents:
                    raise ValueError(f"Duplicate archive member: {name}")
                if item.compress_type not in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED):
                    raise ValueError("Source ZIP members must use Store or Deflate")
                check_bounds(name, item.file_size, total + item.file_size, len(contents) + 1, max_files)
                with archive.open(item) as entry:
                    raw = entry.read(MAX_FILE + 1)
                total += len(raw)
                check_bounds(name, len(raw), total, len(contents) + 1, max_files)
                if len(raw) != item.file_size:
                    raise ValueError("Incomplete ZIP member")
                contents[name] = raw
    return contents


def read_snapshot(source: Path, ref: str | None = None) -> Snapshot:
    source = Path(source).resolve(strict=True)
    max_files = file_limit()
    contents, revision, total = {}, None, 0
    if ref is not None:
        if not source.is_dir() or not ref:
            raise ValueError("A Git directory and nonempty revision are required")
        origin = "git"
        revision, contents = git_tree(source, ref, max_files)
    elif source.is_dir():
        origin = "worktree"
        for name in work_paths(source):
            if not language(name) or not valid_name(name):
                continue
            raw = read_work_file(source, name)
            if raw is None:
                continue
            total += len(raw)
            check_bounds(name, len(raw), total, len(contents) + 1, max_files)
            contents[name] = raw
    else:
        origin = "zip"
        contents = zip_contents(source, max_files)
    manifest = {name: digest(raw) for name, raw in contents.items()}
    return Snapshot(origin, revision, contents, manifest, fingerprint(manifest))
