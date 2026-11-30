"""A human-readable hint in a checkout. The engine never reads state from it."""

import os
import stat
from contextlib import ExitStack

FILES = {
    ".gitignore": "*\n",
    "README.txt": (
        "CodeWizh project index\n\n"
        "Run codewizh status in this project. The index_path field shows the full path "
        "to your SQLite database. Use the same --scope or --store if you selected one.\n"
        "The database is kept in your user state directory by default. This folder is "
        "only a reminder and can be removed without deleting your index.\n"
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
        if info.st_uid != os.getuid() or info.st_mode & 0o022:
            raise PermissionError("project marker directory must be owned by you and writable only by you")
        for name, text in FILES.items():
            try:
                fd = os.open(name, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW,
                             0o600, dir_fd=folder)
            except FileExistsError:
                entry = os.stat(name, dir_fd=folder, follow_symlinks=False)
                if not stat.S_ISREG(entry.st_mode) or entry.st_nlink != 1:
                    raise OSError(f"unexpected project marker entry: {name}")
                continue
            with os.fdopen(fd, "w", encoding="utf-8") as stream:
                stream.write(text)
    return source / directory
