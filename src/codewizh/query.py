import json
import sqlite3
import time
from collections import deque

OPERATIONS = (
    "context",
    "status",
    "find",
    "callers",
    "callees",
    "path",
    "api",
    "impact",
    "why",
    "tests",
    "changes",
)
NODE_FIELDS = "id,file,name,qualified,kind,line,end,signature,test,snippet"


def endpoint_label(node):
    return node["name"] if node["kind"] == "api" else node["qualified"]


def at_declaration(db, line):
    if db.execute("PRAGMA user_version").fetchone()[0] >= 3:
        return (
            "(line=? OR EXISTS(SELECT 1 FROM declaration_lines AS d WHERE d.id=nodes.id AND d.line=?))",
            (line, line),
        )
    return "line=?", (line,)


def query(
    graph,
    db,
    operation,
    term="",
    *,
    file=None,
    line=None,
    target=None,
    target_file=None,
    target_line=None,
    depth=5,
    limit=50,
    check=False,
    kind=None,
    cross_service=False,
    symbol=None,
    timeout=3.0,
    _cancel=None,
):
    if (
        type(cross_service) is not bool
        or cross_service
        and operation not in ("why", "path", "impact", "context", "tests")
    ):
        raise ValueError("cross_service requires an impact, tests, path, why or context query")
    if symbol is not None and (
        operation != "context" or not isinstance(symbol, str) or len(symbol) > 2048
    ):
        raise ValueError("symbol requires a context query")
    if kind and operation != "find":
        raise ValueError("kind is valid only for find")
    if operation not in OPERATIONS:
        raise ValueError("Unknown query operation")
    if line is not None:
        if type(line) is not int or not 1 <= line <= 2_147_483_647:
            raise ValueError("line must be a positive declaration line")
        if not isinstance(file, str) or not file or operation in ("status", "changes"):
            raise ValueError("line requires a file and a symbol or API query")
    if target_file is not None or target_line is not None:
        if operation not in ("path", "why") or not target:
            raise ValueError(
                "target_file and target_line require a path or why query with a target"
            )
        if not isinstance(target_file, str) or not 0 < len(target_file) <= 2048:
            raise ValueError("a target declaration requires a target_file")
        if target_line is not None and (
            type(target_line) is not int or not 1 <= target_line <= 2_147_483_647
        ):
            raise ValueError("target_line must be a positive declaration line")
    if not isinstance(term, str) or len(term) > 2048:
        raise ValueError("Invalid query term")
    if (
        not isinstance(depth, int)
        or not 1 <= depth <= 12
        or not isinstance(limit, int)
        or not 1 <= limit <= 200
    ):
        raise ValueError("depth must be 1–12 and limit 1–200")
    if not isinstance(timeout, (int, float)) or not 0.01 <= timeout <= 15:
        raise ValueError("timeout must be 0.01–15s")
    expires = time.monotonic() + timeout

    def expired():
        return time.monotonic() >= expires or (_cancel is not None and _cancel.is_set())

    db.set_progress_handler(expired, 5000)
    metadata = dict(db.execute("SELECT key,value FROM metadata"))
    if cross_service and metadata["origin"] != "workspace":
        raise ValueError("cross_service requires a workspace index")
    result = dict(
        schema="codewizh.query.v1",
        operation=operation,
        term=term,
        source=metadata["snapshot"],
        origin=metadata["origin"],
        revision=metadata["revision"] or None,
        generation=int(metadata["generation"]),
        parser=metadata["parser"],
        rows=[],
        paths=[],
        evidence=[],
        changedOnDisk=[],
        truncated=False,
        limits=dict(depth=depth, results=limit, timeout_seconds=timeout, visited=3000),
        coverage="static source",
        diagnostic_count=db.execute("SELECT count(*) FROM diagnostics").fetchone()[0],
    )
    if line is not None:
        result["selector"] = {"file": file, "line": line}
    if target_file is not None:
        result["target_selector"] = {"file": target_file}
        if target_line is not None:
            result["target_selector"]["line"] = target_line
    files = {p for p in (file, target_file) if p}

    def fetch(sql, args, count=limit):
        batch = [dict(r) for r in db.execute(sql + " LIMIT ?", (*args, count + 1))]
        if len(batch) > count:
            result["truncated"] = True
        return batch[:count]

    def locate(term, count, scoped=None, declaration_line=None):
        clause = "(id=? OR name=? OR qualified=? OR file=?)"
        args = (term,) * 4
        if kind:
            clause += " AND kind=?"
            args += (kind,)
        if scoped:
            clause += " AND file=?"
            args += (scoped,)
        if declaration_line is not None:
            predicate, values = at_declaration(db, declaration_line)
            clause += " AND " + predicate
            args += values
        return fetch(
            f"SELECT {NODE_FIELDS} FROM nodes WHERE {clause} ORDER BY file,line,id", args, count
        )

    impact_nodes = set()

    def impact_evidence():
        # Incoming candidates have a known possible destination. Unknown destinations
        # can only be attributed to an outgoing call in the confirmed neighborhood.
        ids = sorted(impact_nodes)
        for side, state, relation in (
            ("dst", "candidate", "possible_caller"),
            ("src", "unresolved", "unknown_callee"),
            ("src", "candidate", "possible_callee"),
        ):
            for offset in range(0, len(ids), 500):
                batch = ids[offset : offset + 500]
                marks = ",".join("?" for _ in batch)
                remaining = limit - len(result["evidence"])
                sql = (
                    f"SELECT * FROM edges WHERE {side} IN ({marks}) AND state=? "
                    "AND (kind='calls' OR (? AND kind='http')) ORDER BY file,line,label,src,dst"
                )
                hits = db.execute(sql + " LIMIT ?", (*batch, state, cross_service, remaining + 1))
                for index, row in enumerate(hits):
                    if index == remaining:
                        result.update(truncated=True, evidence_truncated=True)
                        return
                    edge = dict(row)
                    result["evidence"].append({**edge, "relation": relation})
                    files.add(edge["file"])
                if expired():
                    result.update(truncated=True, stop_reason="timeout")
                    return

    def walk():
        start = locate(term, 3000, file, line)
        files.update(s["file"] for s in start)
        if operation == "impact":
            result["matched_origins"] = len(start)
            impact_nodes.update(s["id"] for s in start)
        if not start:
            return
        to = {s["id"] for s in locate(target, 200, target_file, target_line)} if target else set()
        if target and not to:
            return
        reverse = operation in ("impact", "tests") or (operation == "why" and not target)
        side, other = ("dst", "src") if reverse or operation == "callers" else ("src", "dst")
        parent = {s["id"]: None for s in start}
        nodes = {s["id"]: s for s in start}
        queue = deque((s["id"], 0) for s in start)
        seen_out = set()

        def include(nid, direct_edge=None):
            if nid in seen_out:
                return
            seen_out.add(nid)
            if operation == "impact":
                impact_nodes.add(nid)
            trail = []
            curr = nid
            link = (None, direct_edge) if direct_edge else parent[curr]
            while link:
                prev, edge = link
                trail.append(
                    {
                        "support": json.loads(edge.get("support") or "[]"),
                        "from": endpoint_label(nodes[edge["src"]]),
                        "to": endpoint_label(nodes[edge["dst"]]),
                        **{
                            k: edge[k]
                            for k in ("src", "dst", "kind", "file", "line", "state", "rule")
                        },
                    }
                )
                link = parent[prev] if prev is not None else None
            if not reverse and operation != "callers":
                trail.reverse()
            result["rows"].append(nodes[nid])
            result["paths"].append({"id": nid, "steps": trail})
            files.update(s["file"] for s in trail)

        if target:
            for sid in sorted(to.intersection(parent)):
                include(sid)
            if result["rows"]:
                return
        while queue:
            if expired():
                result.update(truncated=True, stop_reason="timeout")
                return
            current, level = queue.popleft()
            if level >= depth:
                continue
            if operation == "callees" and level == 0:
                remaining = limit - len(result["evidence"])
                result["evidence"].extend(
                    fetch(
                        "SELECT * FROM edges WHERE src=? AND state!='resolved' ORDER BY line,label,dst",
                        (current,),
                        remaining,
                    )
                )
            remaining = 3000 - len(parent)
            if remaining <= 0:
                result.update(truncated=True, stop_reason="visited")
                return
            edges = fetch(
                f"SELECT * FROM edges WHERE {side}=? AND state='resolved' AND (? OR kind!='http') ORDER BY line,{other}",
                (current, cross_service),
                min(remaining, 1000),
            )
            # Wide frontiers otherwise issue one SQLite statement per discovered node.
            unseen = {e[other] for e in edges if e[other] not in parent}
            if len(unseen) > 1:
                keys = list(unseen)
                for offset in range(0, len(keys), 500):
                    batch = keys[offset : offset + 500]
                    marks = ",".join("?" for _ in batch)
                    for row in db.execute(
                        f"SELECT {NODE_FIELDS} FROM nodes WHERE id IN ({marks})", batch
                    ):
                        nodes[row["id"]] = dict(row)
            for e in edges:
                nid = e[other]
                if nid in parent:
                    if operation in ("callees", "callers") and nid not in seen_out:
                        if len(result["rows"]) >= limit:
                            result["truncated"] = True
                            return
                        include(nid, e)
                    continue
                node = nodes.get(nid) or dict(
                    db.execute(f"SELECT {NODE_FIELDS} FROM nodes WHERE id=?", (nid,)).fetchone()
                )
                parent[nid] = (current, e)
                nodes[nid] = node
                match = (
                    nid in to if target else bool(node["test"]) if operation == "tests" else True
                )
                if match:
                    if len(result["rows"]) >= limit:
                        result["truncated"] = True
                        return
                    include(nid)
                    if operation in ("path", "why") and target:
                        return
                if operation not in ("callees", "callers"):
                    queue.append((nid, level + 1))

    try:
        if operation == "context":
            from .context import collect

            collect(graph, db, result, term, file, line, symbol, cross_service, limit, expired)
        elif operation == "status":
            result["counts"] = {
                k: db.execute("SELECT count(*) FROM " + k).fetchone()[0]
                for k in ("files", "nodes", "edges", "diagnostics")
            }
            result["rows"] = fetch("SELECT * FROM diagnostics ORDER BY file,line,reason", ())
        elif operation == "changes":
            result["rows"] = fetch(
                "SELECT * FROM changes WHERE (?='' OR file=?) ORDER BY file,name,change",
                (term, term),
            )
        elif operation in ("api", "find"):
            if operation == "api":
                result["rows"] = fetch(
                    f"SELECT {NODE_FIELDS} FROM nodes WHERE kind='api' AND instr(name,?)>0 "
                    "AND (? IS NULL OR file=?) AND (? IS NULL OR line=?) ORDER BY name,file,line",
                    (term, file, file, line, line),
                )
            elif term:
                result["rows"] = locate(term, limit, file, line)
        elif operation == "path" and not target:
            raise ValueError("path needs a target")
        elif term:
            walk()
            if impact_nodes and not expired():
                impact_evidence()
        else:
            raise ValueError(f"{operation} requires a term")
    except sqlite3.OperationalError as err:
        if "interrupt" not in str(err).lower():
            raise
        result.update(truncated=True, stop_reason="timeout")
    finally:
        db.set_progress_handler(None, 0)
    files.update(n["file"] for n in result["rows"] if "file" in n)
    result["changedOnDisk"] = sorted(
        set(result["changedOnDisk"]) | set(graph.stale(db, files, all_files=check))
    )
    stale = set(result["changedOnDisk"])
    for n in result["rows"]:
        if n.get("file") in stale:
            n.pop("snippet", None)
    if operation == "context":
        # Bound the full wire response, including diagnostics and changed paths.
        while len(json.dumps(result, ensure_ascii=False).encode()) > 24576:
            for field in ("evidence", "changedOnDisk", "rows"):
                if result[field]:
                    result[field].pop()
                    break
            else:
                break
            result["truncated"] = True
    return result
