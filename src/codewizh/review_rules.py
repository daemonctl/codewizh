"""Evaluate the same dependency policy on both revisions."""

import tomllib
from fnmatch import fnmatchcase


def load_rules(raw):
    if raw is None:
        return []
    rows = tomllib.loads(raw.decode()).get("rule")
    if not isinstance(rows, list) or not rows or len(rows) > 128:
        raise ValueError("Expected 1–128 [[rule]] entries")
    ids = set()
    for row in rows:
        if not isinstance(row, dict) or any(
            not isinstance(row.get(k), str) or not 0 < len(row[k]) <= 256
            for k in ("id", "from", "to")
        ):
            raise ValueError("Each rule requires id, from and to")
        if row["id"] in ids:
            raise ValueError("Duplicate architecture rule ID")
        ids.add(row["id"])
    return rows


def violations(db, rules):
    hits = {}
    if not rules:
        return hits
    for row in db.execute("""
        SELECT s.file AS caller_file,s.qualified AS caller,d.file AS callee_file,
               d.qualified AS callee,e.line AS call_line,d.line AS declaration_line
        FROM edges e JOIN nodes s ON s.id=e.src JOIN nodes d ON d.id=e.dst
        WHERE e.kind='calls' AND e.state='resolved'
        ORDER BY s.file,s.qualified,d.file,d.qualified,e.line
    """):
        for rule in rules:
            if fnmatchcase(row["caller_file"], rule["from"]) and fnmatchcase(
                row["callee_file"], rule["to"]
            ):
                key = (
                    rule["id"],
                    row["caller_file"],
                    row["caller"],
                    row["callee_file"],
                    row["callee"],
                )
                hits.setdefault(key, {"rule": rule["id"], **dict(row)})
    return hits


def compare_rules(base, head, rules):
    old, new = violations(base, rules), violations(head, rules)
    return {
        "rules": [r["id"] for r in rules],
        "new": [new[k] for k in sorted(new.keys() - old.keys())],
        "existing": [new[k] for k in sorted(new.keys() & old.keys())],
        "resolved": [old[k] for k in sorted(old.keys() - new.keys())],
    }
