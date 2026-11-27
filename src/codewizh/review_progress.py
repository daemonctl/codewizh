"""Resumable impact witnesses from each API or test to a changed declaration."""

import json
import os
import sqlite3
import sys
from contextlib import closing, contextmanager
from pathlib import Path

from dulwich.errors import NotGitRepository
from dulwich.objectspec import parse_commit
from dulwich.repo import Repo

from . import __version__
from .graph import Graph, check_database, state_directory
from .identity import fingerprint
from .languages import PARSER_VERSION
from .query import endpoint_label
from .review_ci import test_id

PAGE = 64
DEFAULT_BUDGET = 4096
SCHEMA = (
    "CREATE TABLE IF NOT EXISTS metadata(key TEXT PRIMARY KEY,value TEXT)",
    "CREATE TABLE IF NOT EXISTS jobs(id INTEGER PRIMARY KEY,side INTEGER,root TEXT,route TEXT,pages INTEGER DEFAULT 0,done INTEGER DEFAULT 0, UNIQUE(side,root))",
    "CREATE INDEX IF NOT EXISTS todo ON jobs(done,id)",
    "CREATE TABLE IF NOT EXISTS focus(job INTEGER,name TEXT,PRIMARY KEY(name,job))",
    "CREATE TABLE IF NOT EXISTS nodes(seq INTEGER PRIMARY KEY,job INTEGER,node TEXT,parent INTEGER,edge INTEGER,cursor INTEGER DEFAULT 0,done INTEGER DEFAULT 0, UNIQUE(job,node))",
    "CREATE INDEX IF NOT EXISTS frontier ON nodes(job,done,seq)",
    "CREATE TABLE IF NOT EXISTS hits(job INTEGER,seq INTEGER,node TEXT,PRIMARY KEY(job,node))",
)


def local_cache():
    fallback = Path.home() / ("Library/Caches" if sys.platform == "darwin" else ".cache")
    cache = Path(os.environ.get("XDG_CACHE_HOME") or fallback)
    if not cache.is_absolute():
        cache = fallback
    product = cache.resolve() / "codewizh"
    state_directory(product, create=True)
    info = product.stat()
    if info.st_uid != os.getuid() or info.st_mode & 0o022:
        raise ValueError("Review cache must be controlled by its owner")
    directory = product / "reviews"
    state_directory(directory, private=True, create=True)
    return directory


@contextmanager
def session(repo, refs, scope, directory):
    try:
        with Repo.discover(repo) as git:
            pins = [parse_commit(git, ref).id.decode() for ref in refs]
    except (NotGitRepository, KeyError, ValueError) as exc:
        raise ValueError("Both review revisions must resolve to local Git commits") from exc
    key = fingerprint([str(repo), scope, pins, PARSER_VERSION, __version__, "forward-bfs-v2"])
    directory = Path(directory).absolute()
    state_directory(directory, create=True)
    directory = directory / key
    state_directory(directory, private=True, create=True)
    checkpoint = directory / "progress.sqlite3"
    check_database(checkpoint)
    with closing(sqlite3.connect(checkpoint, timeout=15)) as db:
        db.execute("PRAGMA trusted_schema=OFF")
        db.row_factory = sqlite3.Row
        db.execute("BEGIN IMMEDIATE")
        for ddl in SCHEMA:
            db.execute(ddl)
        graphs = [Graph(repo, store=directory / side, scope=scope) for side in ("base", "head")]
        if not db.execute("SELECT 1 FROM metadata WHERE key='changes'").fetchone():
            for g, sha in zip(graphs, pins, strict=True):
                g.index(ref=sha)
        yield db, graphs, pins
        db.commit()


def seed(db, graphs, changes):
    for side, (graph, label) in enumerate(zip(graphs, ("before", "after"), strict=True)):
        changed = {c[label]["id"] for c in changes if c[label]}
        for root, kind, name in graph.execute(
            "SELECT id,kind,name FROM nodes WHERE test=1 OR kind='api' ORDER BY kind!='api',name,file,id"
        ):
            route = name if kind == "api" else None
            job = db.execute(
                "INSERT INTO jobs(side,root,route,done) VALUES(?,?,?,?)",
                (side, root, route, not changed),
            ).lastrowid
            if route:
                names = [(job, route)]
            else:
                names = [
                    (job, r[0])
                    for r in graph.execute(
                        "SELECT DISTINCT n.name FROM edges e JOIN nodes n ON n.id=e.dst WHERE e.src=? AND e.kind='tests_api' AND e.state='resolved' AND n.kind='api'",
                        (root,),
                    )
                ]
            db.executemany("INSERT OR IGNORE INTO focus VALUES(?,?)", names)
            if changed:
                seq = db.execute("INSERT INTO nodes(job,node) VALUES(?,?)", (job, root)).lastrowid
                if root in changed:
                    db.execute("INSERT INTO hits VALUES(?,?,?)", (job, seq, root))
    db.execute("INSERT INTO metadata VALUES('changes',?)", (json.dumps(changes),))


def advance(db, graphs, changes, budget, route):
    changed = [{c[s]["id"] for c in changes if c[s]} for s in ("before", "after")]
    if route and not db.execute("SELECT 1 FROM jobs WHERE route=?", (route,)).fetchone():
        raise ValueError(f"Unknown API for these revisions: {route}")
    sql = "SELECT j.id,j.side FROM jobs j WHERE j.done=0"
    args = ()
    if route:
        sql += " AND j.id IN (SELECT job FROM focus WHERE name=?)"
        args = (route,)
    for _ in range(budget):
        task = db.execute(sql + " ORDER BY j.id LIMIT 1", args).fetchone()
        if task is None:
            break
        job, side = task
        db.execute("UPDATE jobs SET pages=pages+1 WHERE id=?", (job,))
        seq, node, cursor = db.execute(
            "SELECT seq,node,cursor FROM nodes WHERE job=? AND done=0 ORDER BY seq LIMIT 1", (job,)
        ).fetchone()
        # Paginate the adjacency list as well as the BFS frontier. A fan-out of
        # thousands cannot consume an entire local run in a single work unit.
        rows = (
            graphs[side]
            .execute(
                "SELECT rowid AS pos,* FROM edges WHERE src=? AND state='resolved' AND kind!='http' AND rowid>? ORDER BY rowid LIMIT ?",
                (node, cursor, PAGE + 1),
            )
            .fetchall()
        )
        for e in rows[:PAGE]:
            dest = e["dst"]
            inserted = db.execute(
                "INSERT INTO nodes(job,node,parent,edge) VALUES(?,?,?,?) ON CONFLICT(job,node) DO NOTHING RETURNING seq",
                (job, dest, seq, e["pos"]),
            ).fetchone()
            if inserted and dest in changed[side]:
                db.execute("INSERT INTO hits VALUES(?,?,?)", (job, inserted[0], dest))
        if len(rows) > PAGE:
            db.execute("UPDATE nodes SET cursor=? WHERE seq=?", (rows[PAGE - 1]["pos"], seq))
        else:
            db.execute("UPDATE nodes SET done=1 WHERE seq=?", (seq,))
            if not db.execute(
                "SELECT 1 FROM nodes WHERE job=? AND done=0 LIMIT 1", (job,)
            ).fetchone():
                db.execute("UPDATE jobs SET done=1 WHERE id=?", (job,))


def results(db, graphs, changes, receipts, route):
    from .review import location

    by_side = [{c[s]["id"]: c for c in changes if c[s]} for s in ("before", "after")]
    affected = [set(), set()]
    for job, side, root, seq, dest in db.execute(
        "SELECT j.id,j.side,j.root,h.seq,h.node FROM hits h JOIN jobs j ON j.id=h.job ORDER BY j.id,h.node"
    ):
        graph = graphs[side]
        endpoint = location(graph.execute("SELECT * FROM nodes WHERE id=?", (root,)).fetchone())
        path = []
        while True:
            parent, edge = db.execute(
                "SELECT parent,edge FROM nodes WHERE seq=? AND job=?", (seq, job)
            ).fetchone()
            if parent is None:
                break
            e = graph.execute(
                "SELECT e.*,s.kind AS sk,s.name AS sn,s.qualified AS sq,d.kind AS dk,d.name AS dn,d.qualified AS dq FROM edges e JOIN nodes s ON s.id=e.src JOIN nodes d ON d.id=e.dst WHERE e.rowid=?",
                (edge,),
            ).fetchone()
            step = {k: e[k] for k in ("src", "dst", "kind", "file", "line", "state", "rule")}
            for label, prefix in (("from", "s"), ("to", "d")):
                step[label] = endpoint_label(
                    {"kind": e[prefix + "k"], "name": e[prefix + "n"], "qualified": e[prefix + "q"]}
                )
            step["support"] = json.loads(e["support"] or "[]")
            path.append(step)
            seq = parent
        label = ("before", "after")[side]
        change = by_side[side][dest]
        item = {"symbol": endpoint, "path": list(reversed(path))}
        if endpoint["test"]:
            item["execution"] = (receipts if side else {}).get(test_id(endpoint), "not_observed")
        if endpoint["kind"] == "api" and not change[label]["test"]:
            affected[side].add(root)
        change.setdefault(label + "_impact", []).append(item)
    routes = []
    for name, total, done, pages in db.execute(
        "SELECT f.name,count(*),sum(j.done),sum(j.pages) FROM focus f JOIN jobs j ON j.id=f.job GROUP BY f.name ORDER BY f.name"
    ):
        routes.append(
            {
                "route": name,
                "pages_processed": pages,
                "completed": done,
                "total": total,
                "state": "complete" if done == total else "pending",
            }
        )
    total, done, pages = db.execute(
        "SELECT count(*),coalesce(sum(done),0),coalesce(sum(pages),0) FROM jobs"
    ).fetchone()
    selected = next((r for r in routes if r["route"] == route), None)
    reason = (
        None
        if done == total
        else "focus_complete"
        if selected and selected["state"] == "complete"
        else "work_budget"
    )
    return affected, {
        "pages_processed": pages,
        "completed": done,
        "total": total,
        "reason": reason,
        "focus": route,
        "routes": routes,
    }
