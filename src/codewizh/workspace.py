"""Publish a pinned, tenant-scoped graph assembled from local member indexes."""

import json
import os
import re
import sqlite3
import tempfile
import tomllib
from contextlib import closing
from pathlib import Path
from urllib.parse import urlsplit
from uuid import UUID

from .graph import SCHEMA, Graph
from .identity import fingerprint
from .languages import PARSER_VERSION
from .sources import read_snapshot


def route_shape(path):
    # Converters with narrower semantics (int, uuid, wildcards) are intentionally not collapsed.
    parts = path.split("/")
    return "/".join(
        "{}" if re.fullmatch(r"(?:\{\w+\}|:\w+|<\w+>)", part) else part for part in parts
    )


def origin(url):
    try:
        parsed = urlsplit(url)
        if (
            parsed.scheme not in ("http", "https")
            or not parsed.hostname
            or parsed.username is not None
        ):
            return None
        port = parsed.port or (443 if parsed.scheme == "https" else 80)
        return parsed.scheme, parsed.hostname.lower(), port
    except ValueError:
        return None


def service_roots(manifest, extra=()):
    roots = {Path(manifest).resolve().parent}
    for root in extra:
        directory = Path(root).resolve(strict=True)
        if not directory.is_dir():
            raise ValueError("An allowed service root must be a directory")
        roots.add(directory)
    return tuple(sorted(roots))


def service_path(manifest, name, value, allowed):
    path = (Path(manifest).resolve().parent / value).resolve()
    if not any(path.is_relative_to(root) for root in allowed):
        raise ValueError(f"Service {name} is outside allowed workspace roots")
    return path


class Workspace(Graph):
    def __init__(self, manifest, *, store=None, scope="local", allow_roots=()):
        super().__init__(manifest, store=store, scope=scope)
        self.allow_roots = service_roots(self.source, allow_roots)
        identity = fingerprint([str(self.source), scope, [str(p) for p in self.allow_roots]])
        self.db = self.store / (identity + ".workspace.sqlite3")

    def index(self, *, ref=None, workers=1, full=False):
        if ref:
            raise ValueError("Set ref per service in the workspace manifest")
        with self.source.open("rb") as stream:
            manifest = stream.read(1024 * 1024 + 1)
        if len(manifest) > 1024 * 1024:
            raise ValueError("Workspace manifest exceeds 1 MiB")
        config = tomllib.loads(manifest.decode("utf-8"))
        terms = config.get("terms", {})
        if (
            not isinstance(terms, dict)
            or len(terms) > 2048
            or any(not isinstance(v, str) or len(k) > 100 or len(v) > 200 for k, v in terms.items())
        ):
            raise ValueError("Invalid workspace terms glossary")
        services = config.get("services")
        if not isinstance(services, dict) or not 1 <= len(services) <= 64:
            raise ValueError("Expected 1–64 [services.NAME] entries")
        paths = {}
        for name, spec in services.items():
            if (
                not re.fullmatch(r"[A-Za-z0-9_-]+", name)
                or not isinstance(spec, dict)
                or not isinstance(spec.get("path"), str)
            ):
                raise ValueError("Invalid service name or path")
            path = service_path(self.source, name, spec["path"], self.allow_roots)
            if not path.exists():
                raise ValueError(f"Workspace service does not exist: {name}")
            paths[name] = path
        self.check_store(create=True)
        with closing(sqlite3.connect(self.db, timeout=3, isolation_level=None)) as db:
            db.row_factory = sqlite3.Row
            db.execute("PRAGMA trusted_schema=OFF")
            db.execute("PRAGMA journal_mode=WAL")
            db.execute("BEGIN IMMEDIATE")
            for statement in SCHEMA.split(";"):
                if statement.strip():
                    db.execute(statement)
            db.execute(
                "CREATE TABLE IF NOT EXISTS declaration_lines(id TEXT PRIMARY KEY,line INTEGER)"
            )
            db.execute("CREATE TABLE IF NOT EXISTS sources(file TEXT PRIMARY KEY, content BLOB)")
            db.execute("PRAGMA user_version=3")
            old = dict(db.execute("SELECT key,value FROM metadata"))
            members, aliases = {}, []
            parsed = reused = 0
            for name, spec in sorted(services.items()):
                graph = Graph(
                    paths[name],
                    store=self.store / "members",
                    scope=fingerprint([str(self.source), self.scope, name]),
                )
                if graph.source != paths[name]:
                    raise ValueError("Workspace service path changed during indexing")
                summary = graph.index(ref=spec.get("ref"), workers=workers, full=full)
                members[name] = graph, summary, spec.get("ref")
                parsed += summary["parsed_inputs"]
                reused += summary["reused_inputs"]
                urls = spec.get("urls", [])
                if not isinstance(urls, list):
                    raise ValueError("Service urls must be an array")
                for url in urls:
                    if (
                        not isinstance(url, str)
                        or not origin(url)
                        or urlsplit(url).query
                        or urlsplit(url).fragment
                    ):
                        raise ValueError("Expected absolute HTTP base URL")
                    aliases.append((origin(url), urlsplit(url).path.rstrip("/"), name))
            pins = {
                name: [s["snapshot"], s["generation"], s["revision"]]
                for name, (_, s, _) in members.items()
            }
            snapshot_id = fingerprint([config, pins, PARSER_VERSION])
            if old.get("snapshot") == snapshot_id and not full:
                return self._summary(db, old, parsed, reused)
            for table in (
                "nodes",
                "edges",
                "files",
                "sources",
                "changes",
                "diagnostics",
                "declaration_lines",
            ):
                db.execute("DELETE FROM " + table)
            for name, (g, summary, revision) in members.items():
                prefix = name + "/"
                snap = read_snapshot(g.source, revision)
                with g.reader() as src:
                    meta = dict(src.execute("SELECT key,value FROM metadata"))
                    if snap.identity != summary["snapshot"] or meta["generation"] != str(
                        summary["generation"]
                    ):
                        raise ValueError("Member changed during workspace indexing; retry")
                    for table in (
                        "nodes",
                        "edges",
                        "files",
                        "changes",
                        "diagnostics",
                        "declaration_lines",
                    ):
                        for record in src.execute("SELECT * FROM " + table):
                            row = dict(record)
                            for key in ("file", "path", "id", "src", "dst"):
                                if row.get(key) is not None:
                                    row[key] = prefix + row[key]
                            if row.get("support"):
                                evidence = json.loads(row["support"])
                                for item in evidence:
                                    if item.get("file"):
                                        item["file"] = prefix + item["file"]
                                row["support"] = json.dumps(evidence)
                            marks = ",".join("?" for _ in row)
                            db.execute(f"INSERT INTO {table} VALUES({marks})", tuple(row.values()))
                db.executemany(
                    "INSERT INTO sources VALUES(?,?)",
                    ((prefix + path, raw) for path, raw in snap.contents.items()),
                )
            self._link(db, aliases)
            meta = dict(
                generation=str(int(old.get("generation", 0)) + 1),
                snapshot=snapshot_id,
                origin="workspace",
                revision="",
                parser=PARSER_VERSION,
                schema="1.0",
                members=json.dumps(pins),
                terms=json.dumps(terms),
                projects=json.dumps({n: s.get("project_id") for n, s in services.items()}),
            )
            db.executemany("INSERT OR REPLACE INTO metadata VALUES(?,?)", meta.items())
            result = self._summary(db, meta, parsed, reused)
            db.commit()
            return result

    @staticmethod
    def _link(db, aliases):
        routes = {}
        for row in db.execute(
            "SELECT n.*, EXISTS(SELECT 1 FROM edges WHERE src=n.id AND kind='handles' AND state='resolved') AS bound FROM nodes n WHERE kind='api'"
        ):
            verb, _, path = row["name"].partition(" ")
            key = (row["file"].split("/", 1)[0], verb, route_shape(path))
            routes.setdefault(key, []).append(row)
        templates, fixed = {}, {}
        for (service, verb, shape), nodes in routes.items():
            segments = shape.split("/")
            if "{}" in segments:
                templates.setdefault((service, verb, len(segments)), []).append((segments, nodes))
            else:
                fixed.setdefault((service, verb, len(segments)), []).append((segments, nodes))
        edges = []
        for site in db.execute("SELECT * FROM edges WHERE kind='http_request'"):
            verb, _, url = site["label"].partition(" ")
            key = origin(url)
            path = (urlsplit(url).path or "/") if key else ""
            matches = [
                (service, path[len(base) :] or "/")
                for host, base, service in aliases
                if host == key and (not base or path == base or path.startswith(base + "/"))
            ]
            targets, partial = [], []
            if len(matches) == 1:
                service, relative = matches[0]
                shape = route_shape(relative)
                parts = shape.split("/")
                if "{}" not in parts:
                    targets.extend(routes.get((service, verb, shape), []))
                group = (service, verb, len(parts))
                dynamic = "{}" in parts
                for pattern, nodes in templates.get(group, []):
                    pairs = tuple(zip(pattern, parts, strict=True))
                    if all(a == b or (a == "{}" and b) for a, b in pairs):
                        targets.extend(nodes)
                    elif dynamic and all(a == b or "{}" in (a, b) for a, b in pairs):
                        partial.extend(nodes)
                # A dynamic segment can also reach a literal route such as /users/me.
                if dynamic:
                    for pattern, nodes in fixed.get(group, []):
                        if all(a == b or b == "{}" for a, b in zip(pattern, parts, strict=True)):
                            partial.extend(nodes)
                    targets.extend(partial)
            state = (
                "resolved"
                if len(targets) == 1 and not partial and targets[0]["bound"]
                else "candidate"
                if targets
                else "unresolved"
            )
            for target in targets or [None]:
                support = (
                    []
                    if target is None
                    else [dict(file=target["file"], line=target["line"], basis="http_server_route")]
                )
                edges.append(
                    (
                        site["src"],
                        target["id"] if target else None,
                        "http",
                        site["file"],
                        site["line"],
                        site["label"],
                        state,
                        site["rule"],
                        json.dumps(support),
                    )
                )
        db.executemany("INSERT INTO edges VALUES(?,?,?,?,?,?,?,?,?)", edges)
        db.execute("DELETE FROM edges WHERE kind='http_request'")

    def publish(self, directory, tenant, project):
        """Export one immutable read model for an operator-managed volume."""
        tenant, project = str(UUID(tenant)), str(UUID(project))
        root = Path(directory).resolve() / tenant
        if root.is_symlink():
            raise ValueError("A tenant publication directory cannot be a symbolic link")
        root.mkdir(parents=True, exist_ok=True)
        target = root / (project + ".sqlite3")
        with self.reader() as source:
            metadata = dict(source.execute("SELECT key,value FROM metadata"))
            projects = json.loads(metadata.get("projects", "{}"))
            if (
                not projects
                or set(projects) != set(json.loads(metadata["members"]))
                or not all(projects.values())
            ):
                raise ValueError("Every published service requires a project_id")
            authorized = sorted({str(UUID(pid)) for pid in projects.values()})
            if project not in authorized:
                raise ValueError("Publication project must own a member service")
            with tempfile.NamedTemporaryFile(dir=root, delete=False) as tmp:
                scratch = Path(tmp.name)
            try:
                with closing(sqlite3.connect(scratch)) as dest:
                    dest.execute("PRAGMA trusted_schema=OFF")
                    source.backup(dest)
                    dest.execute("PRAGMA journal_mode=DELETE")
                    dest.executemany(
                        "INSERT OR REPLACE INTO metadata VALUES(?,?)",
                        [
                            ("tenant_id", tenant),
                            ("published_project", project),
                            ("authorized_projects", json.dumps(authorized)),
                        ],
                    )
                    dest.commit()
                os.replace(scratch, target)
            finally:
                scratch.unlink(missing_ok=True)
        return {"source": metadata["snapshot"], "published_project": project}

    def stale(self, db, files, *, all_files=False):
        # Queries read only the source bytes published with this workspace generation.
        return []
