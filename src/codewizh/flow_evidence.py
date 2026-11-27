"""Read a bounded business-flow witness from a published CodeWizh graph."""

import json

FIELDS = "id, file, name, qualified, kind, signature, line, end, body_hash"


def node(db, node_id):
    row = db.execute(f"SELECT {FIELDS} FROM nodes WHERE id=?", (node_id,)).fetchone()
    return dict(row) if row else None


def related(db, route_id):
    """Only verified direct route bindings can be approved by an analyst."""

    def read(kind, side, other):
        sql = f"SELECT n.* FROM nodes n WHERE n.id IN (SELECT {other} FROM edges WHERE {side}=? AND kind=? AND state='resolved') ORDER BY n.file,n.line,n.id"
        return [{k: r[k] for k in FIELDS.split(", ")} for r in db.execute(sql, (route_id, kind))]

    return {"handlers": read("handles", "src", "dst"), "tests": read("tests_api", "dst", "src")}


def anchor(record):
    return {
        k: record[k] for k in ("id", "file", "qualified", "signature", "kind", "name", "body_hash")
    }


def resolve(db, old, *, route=False):
    if not old:
        return None, "unbound"
    current = node(db, old["id"])
    if current:
        return current, "matched"
    column = "name" if route else "qualified"
    sql = f"SELECT {FIELDS} FROM nodes WHERE {column}=? AND kind=? ORDER BY file,line LIMIT 2"
    rows = db.execute(sql, (old[column], old["kind"])).fetchall()
    if len(rows) == 1:
        candidate = dict(rows[0])
        if (
            route
            or candidate["file"] == old["file"]
            or (old.get("body_hash") and candidate["body_hash"] == old["body_hash"])
        ):
            return candidate, "matched"
        return None, "ambiguous"
    if rows:
        return None, "ambiguous"
    if not route and old.get("body_hash"):
        rows = db.execute(
            f"SELECT {FIELDS} FROM nodes WHERE body_hash=? AND kind=? LIMIT 2",
            (old["body_hash"], old["kind"]),
        ).fetchall()
        if len(rows) == 1:
            return dict(rows[0]), "matched"
        if rows:
            return None, "ambiguous"
    return None, "absent"


def observe(db, condition, metadata):
    witness = {}
    for key in ("route", "handler", "test"):
        old = condition.get(key)
        row, state = resolve(db, old, route=key == "route")
        if old and (
            old["file"] in metadata["invalid"] or (row and row["file"] in metadata["invalid"])
        ):
            state = "uncertain"
        if (
            state == "absent"
            and not metadata["complete"]
            and not db.execute("SELECT 1 FROM files WHERE path=?", (old["file"],)).fetchone()
        ):
            state = "uncertain"
        witness[key] = {"state": state, "symbol": row}
    route = witness["route"]["symbol"]
    links = related(db, route["id"]) if route else {"handlers": [], "tests": []}
    for key, collection in (("handler", "handlers"), ("test", "tests")):
        row = witness[key]["symbol"]
        witness[key]["linked"] = bool(row and any(r["id"] == row["id"] for r in links[collection]))
    # A newly appearing related test may be a renamed or replaced test. Never
    # confidently claim deletion while that alternative is unresolved.
    if witness["test"]["state"] == "absent" and any(
        r["id"] not in condition.get("known_tests", []) for r in links["tests"]
    ):
        witness["test"]["state"] = "ambiguous"
    return witness


def coverage(db):
    meta = dict(db.execute("SELECT key,value FROM metadata"))
    return {
        "parser": meta["parser"],
        "format": meta.get("flow_format"),
        "complete": meta.get("flow_scope_complete") == "true",
        "invalid": json.loads(meta.get("flow_invalid_files", "[]")),
    }


def compare(before, after, comparable=True):
    """Line numbers locate witnesses but do not participate in semantic comparison."""
    if not comparable:
        return "incomplete", ["coverage"]
    changed = []
    for key in ("route", "handler", "test"):
        a, b = before[key], after[key]
        if a["state"] == b["state"] == "unbound" and key == "handler":
            continue
        if {a["state"], b["state"]} & {"ambiguous", "uncertain", "unbound"}:
            return "incomplete", [key]
        if a["state"] == b["state"] == "absent":
            return "incomplete", [key]
        if key == "test" and a["state"] == "matched" and b["state"] == "absent":
            return "test_missing", [*changed, "test"]
        if a["state"] != b["state"] or a.get("linked") != b.get("linked"):
            changed.append(key)
            continue
        left, right = a["symbol"], b["symbol"]
        fields = (
            ("name", "file") if key == "route" else ("qualified", "file", "signature", "body_hash")
        )
        if key != "route" and not (left["body_hash"] and right["body_hash"]):
            return "incomplete", [key]
        if any(left[k] != right[k] for k in fields):
            changed.append(key)
    return ("review", changed) if changed else ("unchanged", [])
