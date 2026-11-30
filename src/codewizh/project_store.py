"""Publish complete SQLite generations in an owner-controlled checkout directory."""

import fcntl
import hashlib
import json
import os
import sqlite3
import stat
import tempfile
from contextlib import closing, contextmanager
from pathlib import Path


def check_state_file(path):
    try:
        info = path.lstat()
    except FileNotFoundError:
        return
    if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
        raise ValueError(f"Unexpected state file type: {path.name}")


def check_database(path):
    for suffix in ("", "-journal", "-wal", "-shm"):
        check_state_file(path.with_name(path.name + suffix))


def state_directory(path, *, private=False, create=False):
    if create:
        path.mkdir(parents=True, exist_ok=True, mode=0o700)
    try:
        info = path.lstat()
    except FileNotFoundError:
        return
    if not stat.S_ISDIR(info.st_mode):
        raise ValueError(f"Unexpected state directory type: {path.name}")
    if private and (info.st_uid != os.getuid() or info.st_mode & 0o077):
        raise ValueError(f"State directory must be owned by you and have mode 0700: {path}")


class ProjectIndex:
    def __init__(self, root, private_db, scope):
        self.folder = root / ".codewizh"
        self.path = self.folder / ("index.sqlite3" if scope == "local" else private_db.name)
        self.private_db = private_db
        self.receipt = private_db.with_suffix(".project.json")
        self.lock = private_db.with_suffix(".project.lock")
        self.external = private_db.with_suffix(".external")

    def selected(self):
        return not self.external.exists() and self.managed()

    def _records(self):
        try:
            return json.loads(self.receipt.read_text(encoding="ascii"))
        except FileNotFoundError:
            return []

    def owns_directory(self, info):
        identity = [info.st_dev, info.st_ino]
        return any(entry["stamp"][:2] == identity for entry in self._records())

    def _stamp(self, path):
        folder = self.folder.lstat()
        if not stat.S_ISDIR(folder.st_mode) or folder.st_uid != os.getuid() or folder.st_mode & 0o077:
            raise PermissionError(".codewizh must be an owner-only directory (mode 0700)")
        info = path.lstat()
        if (not stat.S_ISREG(info.st_mode) or info.st_nlink != 1
                or info.st_uid != os.getuid() or info.st_mode & 0o077):
            raise PermissionError("the project index must be an owner-only regular file")
        return [folder.st_dev, folder.st_ino, info.st_dev, info.st_ino, info.st_size,
                info.st_mtime_ns, info.st_ctime_ns]

    @staticmethod
    def _digest(path):
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        with os.fdopen(fd, "rb") as stream:
            return hashlib.file_digest(stream, "sha256").hexdigest()

    def managed(self):
        records = self._records()
        if not records or any(os.path.lexists(str(self.path) + suffix)
                              for suffix in ("-journal", "-wal", "-shm")):
            return False
        try:
            stamp = self._stamp(self.path)
            for item in records:
                if item["stamp"] == stamp:
                    return True
                # A crash between rename and the final receipt can change just ctime.
                if item["stamp"][:-1] == stamp[:-1] and self._digest(self.path) == item["sha256"]:
                    return True
        except (FileNotFoundError, PermissionError, NotADirectoryError):
            pass
        return False

    def _record(self, entries):
        with tempfile.NamedTemporaryFile(dir=self.receipt.parent, mode="w", delete=False) as out:
            name = Path(out.name)
            try:
                json.dump(entries, out)
                out.flush()
                os.fsync(out.fileno())
                os.replace(name, self.receipt)
            finally:
                name.unlink(missing_ok=True)

    def prepare(self):
        from .project_marker import write_project_marker

        write_project_marker(self.folder.parent)
        info = self.folder.lstat()
        if info.st_mode & 0o077:
            raise PermissionError(".codewizh must have mode 0700")
        self._recover_first_link()
        self.check_destination()

    def _recover_first_link(self):
        # A hard-link install cannot clobber another file. Recover if the process
        # stopped after first linking its stage but before removing the stage name.
        try:
            info = self.path.lstat()
        except FileNotFoundError:
            return
        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 2:
            return
        for item in self._records():
            name = item.get("stage", "")
            if not name.startswith(".build-") or Path(name).name != name:
                continue
            stage = self.folder / name
            try:
                original = stage.lstat()
            except FileNotFoundError:
                continue
            if ([info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns] == item["stamp"][2:-1]
                    and os.path.samestat(info, original) and self._digest(stage) == item["sha256"]):
                stage.unlink()
                return

    def check_destination(self):
        if os.path.lexists(self.path) and not self.managed():
            raise PermissionError(f"unrecognized project index at {self.path}")
        for suffix in ("-journal", "-wal", "-shm"):
            if os.path.lexists(str(self.path) + suffix):
                raise PermissionError(f"unexpected SQLite sidecar at {self.path}{suffix}")

    @contextmanager
    def writer(self):
        with self.lock.open("a") as stream:
            fcntl.flock(stream, fcntl.LOCK_EX)
            yield

    def connect(self):
        if not self.managed():
            raise ValueError("Project index changed. Run codewizh index again.")
        conn = sqlite3.connect(self.path.as_uri() + "?mode=ro&immutable=1", uri=True, timeout=3)
        if not self.managed():
            conn.close()
            raise ValueError("Project index changed while opening it. Retry the query.")
        return conn

    @contextmanager
    def generation(self):
        # Readers keep using the previous complete file while the next one is built.
        with tempfile.NamedTemporaryFile(prefix=".build-", suffix=".sqlite3",
                                         dir=self.folder, delete=False) as temp:
            stage = Path(temp.name)
        try:
            source = None
            if self.managed():
                source = self.connect()
            elif self.private_db.is_file():
                source = sqlite3.connect(self.private_db.as_uri() + "?mode=ro", uri=True, timeout=3)
            if source is not None:
                with closing(source), closing(sqlite3.connect(stage)) as target:
                    source.backup(target)
                    target.execute("PRAGMA journal_mode=DELETE")
            yield stage
            self.check_destination()
            exists = self.managed()
            old = [item for item in self._records() if exists and
                   item["stamp"][:-1] == self._stamp(self.path)[:-1]]
            pending = {"stamp": self._stamp(stage), "sha256": self._digest(stage), "stage": stage.name}
            self._record([*old[-1:], pending])
            if exists:
                os.replace(stage, self.path)
            else:
                # Never overwrite an unrecognized file appearing during first install.
                os.link(stage, self.path)
                stage.unlink()
            self._record([{"stamp": self._stamp(self.path), "sha256": pending["sha256"]}])
            self.external.unlink(missing_ok=True)
        finally:
            stage.unlink(missing_ok=True)
