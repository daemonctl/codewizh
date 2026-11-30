"""Explain the project index and preserve user-authored notes."""

import os
import stat
import tempfile
from contextlib import ExitStack

LEGACY_README = (
    "CodeWizh project index\n\n"
    "Run codewizh status in this project. The index_path field shows the full path "
    "to your SQLite database. Use the same --scope or --store if you selected one.\n"
    "The database is kept in your user state directory by default. This folder is "
    "only a reminder and can be removed without deleting your index.\n"
)

FILES = {
    ".gitignore": "*\n",
    "README.txt": (
        "CodeWizh project index\n\n"
        "index.sqlite3 is the active database for the default scope. Run codewizh status "
        "to see the exact index_path. CodeWizh regenerates this ignored file with codewizh index.\n"
    ),
}


def write_project_marker(source):
    """Create ignored instructions without following links or replacing project files."""
    directory = ".codewizh"
    flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
    with ExitStack() as stack:
        root = os.open(source, flags)
        stack.callback(os.close, root)
        try:
            os.mkdir(directory, mode=0o700, dir_fd=root)
        except FileExistsError:
            pass
        folder = os.open(directory, flags, dir_fd=root)
        stack.callback(os.close, folder)
        info = os.fstat(folder)
        if info.st_uid != os.getuid() or info.st_mode & 0o077:
            raise PermissionError("project marker directory must be owned by you and have mode 0700")
        for name, text in FILES.items():
            try:
                fd = os.open(name, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW,
                             0o600, dir_fd=folder)
            except FileExistsError:
                entry = os.stat(name, dir_fd=folder, follow_symlinks=False)
                if not stat.S_ISREG(entry.st_mode) or entry.st_nlink != 1:
                    raise OSError(f"unexpected project marker entry: {name}")
                if name == "README.txt" and entry.st_size == len(LEGACY_README):
                    read_fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW, dir_fd=folder)
                    with os.fdopen(read_fd, "rb") as note:
                        legacy = note.read(len(LEGACY_README) + 1) == LEGACY_README.encode()
                    if legacy:
                        with tempfile.NamedTemporaryFile(dir=source / directory, mode="w",
                                                         encoding="utf-8", delete=False) as note:
                            note.write(text)
                        os.replace(os.path.basename(note.name), name, src_dir_fd=folder, dst_dir_fd=folder)
                continue
            with os.fdopen(fd, "w", encoding="utf-8") as stream:
                stream.write(text)
    return source / directory
