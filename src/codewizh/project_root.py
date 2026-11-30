"""Resolve a source argument without treating index storage as a worktree."""

import os
from pathlib import Path

from .identity import fingerprint
from .project_store import ProjectIndex, check_state_file, state_directory


def user_state():
    base = Path(os.environ.get("XDG_STATE_HOME", ""))
    if not base.is_absolute():
        base = Path.home() / ".local/state"
    return base.resolve() / "codewizh"


def in_trash(path):
    if any(part in (".Trash", ".Trashes") or (part.startswith(".Trash-") and part[7:].isdecimal())
           for part in path.parts):
        return True
    if "Trash" in path.parts:
        data = Path(os.environ.get("XDG_DATA_HOME", ""))
        if not data.is_absolute():
            data = Path.home() / ".local/share"
        return path.is_relative_to(data.resolve() / "Trash")
    return False


def project_source(source, scope="local"):
    request = Path(source)
    recovery = "Run from the project root or use --repo /absolute/path/to/project."
    try:
        lexical = request.absolute()
        physical = lexical.resolve(strict=True)
    except FileNotFoundError as err:
        raise ValueError(f"Source directory or file no longer exists: {source}. {recovery}") from err
    except PermissionError as err:
        raise ValueError(f"Cannot access the requested source: {source}. {recovery}") from err
    if in_trash(physical):
        raise ValueError(f"Source is in Trash: {physical}. {recovery}")

    # PWD is only a diagnostic hint. It must never select a scan or write target.
    if request == Path("."):
        logical = Path(os.environ.get("PWD", ""))
        if logical.is_absolute() and ".codewizh" in logical.parts:
            try:
                matches = logical.samefile(physical)
            except OSError:
                matches = False
            if not matches:
                raise ValueError(f"The shell's project index directory has moved. {recovery}")
            lexical = logical
    if ".codewizh" in lexical.parts:
        if any(p.is_symlink() for p in (lexical, *lexical.parents) if p.name == ".codewizh"):
            raise ValueError(f"The project index directory is a symbolic link. {recovery}")
        normalized = Path(os.path.normpath(lexical))
        for entry in (normalized, *normalized.parents):
            if entry.name == ".codewizh" and not physical.is_relative_to(entry.resolve()):
                raise ValueError(f"The source leaves the project index through a symbolic link. {recovery}")

    if ".codewizh" not in physical.parts or not physical.is_dir():
        return physical
    # Use the outermost marker, including when an older CLI created nested ones.
    marker = next(p for p in (*reversed(physical.parents), physical) if p.name == ".codewizh")
    owner = marker.parent
    private = user_state()
    state_directory(private, private=True)
    directory = marker.stat()
    previous_index = False
    for candidate in dict.fromkeys((scope, "local")):
        control = private / (fingerprint([str(owner), candidate]) + ".sqlite3")
        project = ProjectIndex(owner, control, candidate)
        check_state_file(project.receipt)
        if project.owns_directory(directory):
            return owner
        check_state_file(control)
        if control.is_file():
            previous_index = True

    # A pre-2.1.3 marker only held a README. An existing database without a
    # matching private receipt may have been moved here from another checkout.
    git = owner / ".git"
    if previous_index or (not git.is_symlink() and (git.is_dir() or git.is_file())):
        if not any(p.name.endswith(".sqlite3") for p in marker.iterdir()):
            return owner
    raise ValueError(f"Cannot identify the project that owns {marker}. {recovery}")
