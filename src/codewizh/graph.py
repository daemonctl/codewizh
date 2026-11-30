"""Local graph lifecycle. A committed SQLite transaction is a complete generation."""

from __future__ import annotations

import json
import os
import sqlite3
import stat
from contextlib import closing, contextmanager, nullcontext
from pathlib import Path
from urllib.parse import quote

from .identity import digest, fingerprint

SCHEMA = """
CREATE TABLE IF NOT EXISTS metadata(key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS files(path TEXT PRIMARY KEY, digest TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS cache(grp TEXT PRIMARY KEY, digest TEXT NOT NULL, facts TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS nodes(id TEXT PRIMARY KEY, file TEXT, name TEXT, qualified TEXT, kind TEXT,
                                line INTEGER, end INTEGER, signature TEXT, test INTEGER, snippet TEXT, body_hash TEXT);
CREATE INDEX IF NOT EXISTS names ON nodes(name);
CREATE INDEX IF NOT EXISTS qualified ON nodes(qualified);
CREATE INDEX IF NOT EXISTS file_nodes ON nodes(file);
CREATE INDEX IF NOT EXISTS kinds ON nodes(kind);
CREATE TABLE IF NOT EXISTS edges(src TEXT, dst TEXT, kind TEXT, file TEXT, line INTEGER, label TEXT, state TEXT, rule TEXT, support TEXT);
CREATE INDEX IF NOT EXISTS outgoing ON edges(src,state);
CREATE INDEX IF NOT EXISTS incoming ON edges(dst,state);
CREATE TABLE IF NOT EXISTS diagnostics(file TEXT,line INTEGER,reason TEXT);
CREATE TABLE IF NOT EXISTS changes(id TEXT,file TEXT,name TEXT,kind TEXT,change TEXT);
"""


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


class Graph:
    def __init__(self, source=".", *, store=None, scope="local"):
        self.source = Path(source).resolve()
        if not isinstance(scope, str) or not scope or len(scope) > 256:
            raise ValueError("Scope must contain 1–256 characters")
        self.scope = scope
        base = self.source if self.source.is_dir() else self.source.parent
        self.legacy_store = base / ".codewizh"
        requested = Path(os.path.abspath(store)) if store else None
        state = Path(os.environ.get("XDG_STATE_HOME", ""))
        if not state.is_absolute():
            state = Path.home() / ".local/state"
        private = state.resolve() / "codewizh"
        self.user_store = requested in (None, self.legacy_store, private)
        self.store = private if self.user_store else requested.parent.resolve() / requested.name
        if self.store.is_symlink():
            raise ValueError("The index store must be an operator-owned directory")
        self.control_db = self.store / (fingerprint([str(self.source), scope]) + ".sqlite3")
        self.db = self.control_db
        self.project = None
        self.storage_warning = None
        if self.user_store and self.source.is_dir():
            from .project_store import ProjectIndex

            self.project = ProjectIndex(self.source, self.control_db, scope)
            self.check_store()
            if self.project.selected():
                self.db = self.project.path

    def check_store(self, *, create=False):
        state_directory(self.store, private=self.user_store, create=create)
        check_database(self.control_db if self.project else self.db)
        if self.project:
            check_state_file(self.project.receipt)
            check_state_file(self.project.lock)
            check_state_file(self.project.external)
        check_database(self.control_db.with_suffix(".java-cache"))
        for suffix in (".setup.lock", ".watch.lock", ".setup.json"):
            check_state_file(self.control_db.with_suffix(suffix))

    @contextmanager
    def reader(self):
        self.check_store()
        if self.project and self.project.selected():
            self.db = self.project.path
            conn = self.project.connect()
        else:
            if self.project:
                self.db = self.control_db
            if not self.db.exists():
                raise ValueError("No index. Run codewizh index first.")
            conn = sqlite3.connect("file:" + quote(str(self.db)) + "?mode=ro", uri=True, timeout=3)
        with closing(conn):
            conn.row_factory = sqlite3.Row
            conn.execute("PRAGMA trusted_schema=OFF")
            conn.execute("BEGIN")
            if not conn.execute("SELECT 1 FROM metadata WHERE key='snapshot'").fetchone():
                raise ValueError("No completed index generation")
            yield conn

    @staticmethod
    def _matches(meta, snapshot):
        from .languages import PARSER_VERSION

        return (meta.get("snapshot"), meta.get("origin"), meta.get("revision"), meta.get("parser")) == (
            snapshot.identity, snapshot.origin, snapshot.revision or "", PARSER_VERSION
        )

    def index(self, *, ref=None, workers=1, full=False, project=None):
        from .sources import read_snapshot

        if workers not in (1, 2):
            raise ValueError("workers must be 1 or 2")
        self.check_store(create=True)
        self.storage_warning = None
        if self.project and ref is None and project is not False:
            with self.project.writer():
                if project or self.project.selected():
                    try:
                        self.project.prepare()
                    except OSError as err:
                        self.storage_warning = str(err)
                    else:
                        snapshot = read_snapshot(self.source)
                        if self.project.managed() and not full:
                            with closing(self.project.connect()) as db:
                                db.execute("PRAGMA trusted_schema=OFF")
                                meta = dict(db.execute("SELECT key,value FROM metadata"))
                                if self._matches(meta, snapshot):
                                    self.project.external.unlink(missing_ok=True)
                                    self.db = self.project.path
                                    return self._summary(db, meta, 0, len(snapshot.manifest))
                        with self.project.generation() as stage:
                            result = self._index(stage, snapshot, workers, full, project=True)
                        self.db = self.project.path
                        return result
        self.db = self.control_db
        result = self._index(self.db, None, workers, full, ref=ref)
        if self.project and self.project.receipt.exists():
            self.project.external.touch(mode=0o600)
        return result

    def _index(self, path, snapshot, workers, full, *, project=False, ref=None):
        from concurrent.futures import ThreadPoolExecutor

        from . import languages, python_lang
        from .model import VERSION, link
        from .sources import read_snapshot

        with closing(sqlite3.connect(path, timeout=3, isolation_level=None)) as db:
            db.execute("PRAGMA trusted_schema=OFF")
            db.execute("PRAGMA journal_mode=DELETE" if project else "PRAGMA journal_mode=WAL")
            db.execute("BEGIN IMMEDIATE")
            version = db.execute("PRAGMA user_version").fetchone()[0]
            if version not in (0, 1, 2, 3):
                raise ValueError("Unsupported index schema")
            deferred_indexes = []
            if version == 0:
                for statement in SCHEMA.split(";"):
                    if statement.lstrip().startswith("CREATE INDEX"):
                        deferred_indexes.append(statement)
                    elif statement.strip():
                        db.execute(statement)
            elif version == 1:
                db.execute("ALTER TABLE edges ADD COLUMN support TEXT DEFAULT '[]'")
            if version < 3:
                db.execute("CREATE TABLE declaration_lines(id TEXT PRIMARY KEY, line INTEGER)")
                db.execute("PRAGMA user_version=3")
            if snapshot is None:
                snapshot = read_snapshot(self.source, ref)
            meta = dict(db.execute("SELECT key,value FROM metadata"))
            if self._matches(meta, snapshot) and not full:
                return self._summary(db, meta, 0, len(snapshot.manifest))
            saved = {} if full else dict(db.execute("SELECT grp,digest FROM cache"))
            units, pending, active = [], [], set()
            parsed, reused = 0, 0
            for group, family, files in languages.groups(snapshot):
                active.add(group)
                key = languages.cache_key(snapshot, files, family)
                old_key = saved.get(group)
                exact_match = (
                    old_key
                    and old_key.startswith("raw:")
                    and old_key[4:] == languages.cache_key(snapshot, files, family, exact=True)
                )
                if old_key == key or exact_match:
                    facts = db.execute("SELECT facts FROM cache WHERE grp=?", (group,)).fetchone()[
                        0
                    ]
                    if group == "java" and facts == "by_file":
                        units.extend(
                            json.loads(row[0])
                            for row in db.execute("SELECT facts FROM java_units ORDER BY path")
                        )
                    else:
                        units.extend(json.loads(facts))
                    reused += len(files)
                else:
                    pending.append((group, family, files, key))

            update_file = None
            old_files = dict(db.execute("SELECT path,digest FROM files")) if "java" in saved else {}
            changed_files = set(old_files) ^ set(snapshot.manifest)
            changed_files.update(
                f
                for f in old_files.keys() & snapshot.manifest.keys()
                if old_files[f] != snapshot.manifest[f]
            )

            def run(item):
                if item[1] == "java":
                    return languages.parse_group(
                        "java",
                        item[2],
                        snapshot.contents,
                        java_cache={
                            "path": str(self.control_db.with_suffix(".java-cache")),
                            "version": languages.PARSER_VERSION,
                            "full": full,
                            "previous": saved.get(item[0]),
                            "generation": item[3],
                            "changed": sorted(changed_files),
                        },
                    )
                return languages.parse_group(item[1], item[2], snapshot.contents), 0, False

            executor = (
                ThreadPoolExecutor(max_workers=workers)
                if workers > 1 and len(pending) > 1
                else nullcontext()
            )
            with executor as pool:
                parsed_groups = pool.map(run, pending) if pool is not None else map(run, pending)
                for (group, family, files, key), (result, reused_files, partial) in zip(
                    pending, parsed_groups, strict=True
                ):
                    if family == "java":
                        db.execute(
                            "CREATE TABLE IF NOT EXISTS java_units(path TEXT PRIMARY KEY, facts TEXT)"
                        )
                        if not partial:
                            db.execute("DELETE FROM java_units")
                        db.executemany(
                            "INSERT OR REPLACE INTO java_units VALUES(?,?)",
                            ((u["file"], json.dumps(u)) for u in result),
                        )
                        if partial:
                            file = next(iter(changed_files))
                            # A standalone Java leaf cannot change another unit's resolution.
                            # Keep whole-graph linking for cross-file framework facts and mixed projects.
                            if (
                                active == {"java"}
                                and len(result) == 1
                                and result[0]["file"] == file
                                and not result[0]["routes"]
                                and not result[0].get("test_requests")
                                and not db.execute(
                                    "SELECT 1 FROM nodes WHERE file=? AND kind='api' LIMIT 1",
                                    (file,),
                                ).fetchone()
                                and not db.execute(
                                    "SELECT 1 FROM nodes n JOIN edges e ON e.dst=n.id "
                                    "WHERE n.file=? AND e.file<>? LIMIT 1",
                                    (file, file),
                                ).fetchone()
                            ):
                                update_file = file
                            else:
                                result = [
                                    json.loads(row[0])
                                    for row in db.execute(
                                        "SELECT facts FROM java_units ORDER BY path"
                                    )
                                ]
                    if any(
                        "parse_failed" in d["reason"] or "syntax_error" in d["reason"]
                        for u in result
                        for d in u["diagnostics"]
                    ):
                        key = "raw:" + languages.cache_key(snapshot, files, family, exact=True)
                    parsed += len(files) - reused_files
                    reused += reused_files
                    db.execute(
                        "INSERT OR REPLACE INTO cache VALUES(?,?,?)",
                        (group, key, "by_file" if family == "java" else json.dumps(result)),
                    )
                    units.extend(result)
            for (grp,) in db.execute("SELECT grp FROM cache").fetchall():
                if grp not in active:
                    db.execute("DELETE FROM cache WHERE grp=?", (grp,))
            if "java" not in active:
                if "java" in saved or full:
                    db.execute("DROP TABLE IF EXISTS java_units")
                self.control_db.with_suffix(".java-cache").unlink(missing_ok=True)
            if "kotlin" in active and "java" in active:
                languages.compiled.link_jvm(units)
            python_lang.expand_routes([u for u in units if u["file"].endswith(".py")])
            external = (
                db.execute(
                    "SELECT file,qualified,id FROM nodes WHERE file<>? AND kind<>'overload'",
                    (update_file,),
                )
                if update_file
                else ()
            )
            nodes, edges, diagnostics = link(units, snapshot.contents, external_symbols=external)
            predicate = " WHERE file=?" if update_file else ""
            args = (update_file,) if update_file else ()
            previous = {
                r[0]: r[1:]
                for r in db.execute(
                    "SELECT id,file,name,kind,body_hash FROM nodes" + predicate, args
                )
            }
            db.execute("DELETE FROM changes")
            edits = []
            for n in nodes:
                old = previous.pop(n["id"], None)
                delta = (
                    ("added" if old is None else "body")
                    if not old or old[-1] != n["body_hash"]
                    else None
                )
                if delta:
                    edits.append((n["id"], n["file"], n["name"], n["kind"], delta))
            from collections import Counter

            added = Counter((row[1], row[2], row[3]) for row in edits if row[4] == "added")
            removed = Counter(row[:3] for row in previous.values())
            edits = [
                (
                    i,
                    f,
                    n,
                    k,
                    (
                        "signature"
                        if added[f, n, k] == removed[f, n, k] == 1 and k in ("function", "method")
                        else "api_added"
                        if k == "api"
                        else action
                    )
                    if action == "added"
                    else action,
                )
                for i, f, n, k, action in edits
            ]
            edits.extend(
                (i, *record[:3], "api_removed" if record[2] == "api" else "removed")
                for i, record in previous.items()
                if not (
                    record[2] in ("function", "method")
                    and added[record[:3]] == removed[record[:3]] == 1
                )
            )
            db.executemany("INSERT INTO changes VALUES(?,?,?,?,?)", edits)
            if update_file:
                db.execute(
                    "DELETE FROM declaration_lines WHERE id IN (SELECT id FROM nodes WHERE file=?)",
                    args,
                )
                db.execute(
                    "UPDATE files SET digest=? WHERE path=?",
                    (snapshot.manifest[update_file], update_file),
                )
            else:
                db.execute("DELETE FROM declaration_lines")
                db.execute("DELETE FROM files")
                db.executemany("INSERT INTO files VALUES(?,?)", snapshot.manifest.items())
            for table in ("nodes", "edges", "diagnostics"):
                db.execute("DELETE FROM " + table + predicate, args)
            db.executemany(
                "INSERT INTO nodes VALUES(:id,:file,:name,:qualified,:kind,:line,:end,:signature,:test,:snippet,:body_hash)",
                nodes,
            )
            db.executemany(
                "INSERT INTO declaration_lines VALUES(?,?)",
                ((n["id"], n["name_line"]) for n in nodes if "name_line" in n),
            )
            db.executemany("INSERT INTO edges VALUES(?,?,?,?,?,?,?,?,?)", edges)
            db.executemany("INSERT INTO diagnostics VALUES(:file,:line,:reason)", diagnostics)
            meta = dict(
                generation=str(int(meta.get("generation", 0)) + 1),
                snapshot=snapshot.identity,
                origin=snapshot.origin,
                revision=snapshot.revision or "",
                parser=languages.PARSER_VERSION,
                schema=VERSION,
            )
            db.executemany("INSERT OR REPLACE INTO metadata VALUES(?,?)", meta.items())
            for statement in deferred_indexes:
                db.execute(statement)
            summary = self._summary(db, meta, parsed, reused)
            db.commit()
            return summary

    @staticmethod
    def _summary(conn, meta, parsed, reused):
        return {
            **meta,
            "generation": int(meta["generation"]),
            "parsed_inputs": parsed,
            "reused_inputs": reused,
            **{
                t: conn.execute("SELECT count(*) FROM " + t).fetchone()[0]
                for t in ("files", "nodes", "edges", "diagnostics")
            },
        }

    def stale(self, db, files, *, all_files=False):
        from .sources import read_work_file

        meta = dict(db.execute("SELECT key,value FROM metadata"))
        if meta["origin"] == "git":
            return []
        if meta["origin"] == "zip" or all_files:
            old = dict(db.execute("SELECT path,digest FROM files"))
            from .sources import read_snapshot

            new = read_snapshot(self.source).manifest
            return sorted(f for f in old.keys() | new.keys() if old.get(f) != new.get(f))
        changed = []
        for name in sorted(set(files)):
            row = db.execute("SELECT digest FROM files WHERE path=?", (name,)).fetchone()
            if not row:
                continue
            raw = read_work_file(self.source, name)
            if raw is None or digest(raw) != row[0]:
                changed.append(name)
        return changed

    def query(self, operation, term="", **options):
        from .query import query

        with self.reader() as db:
            return query(self, db, operation, term, **options)
