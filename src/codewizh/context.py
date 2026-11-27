"""Rank source symbols locally, then expand to adjacent source evidence."""

import json
import re

from .identity import digest
from .query import at_declaration
from .sources import read_snapshot, read_work_file

STOP = set("the and for find trace show change inspect ile için incele hangi nasıl bir".split())


# Local product vocabulary for mixed-language tasks and identifiers. A workspace
# can extend it using its own [terms] glossary without calling a model.
VOCABULARY = {
    "sipariş": "order",
    "iptal": "cancel",
    "ödeme": "payment",
    "iade": "refund",
    "fatura": "invoice",
    "stok": "stock",
    "kullanıcı": "user",
    "kargo": "shipment",
    "oturum": "session",
    "bildirim": "notification",
    "sepet": "cart",
    "indirim": "discount",
    "rezervasyon": "reservation",
    "yetki": "permission",
    "hata": "error",
    "hesap": "account",
    "müşteri": "customer",
    "depo": "repository",
    "kuyruk": "queue",
    "görev": "task",
    "ayar": "config",
    "arama": "search",
    "ücret": "fee",
    "para": "currency",
}


def words(text):
    text = re.sub(r"([a-z])([A-Z])", r"\1 \2", text)
    # Unicode case folding can leave a combining dot inside a Turkish word.
    folded = text.casefold().replace("i\u0307", "i")
    return {w for w in re.findall(r"[^\W_]+", folded) if len(w) > 1 and w not in STOP}


def collect(graph, db, result, task, file, line, symbol, cross, limit, expired):
    terms = words(task)
    identifiers = {token.casefold() for token in re.findall(r"\w+", task)}
    terms.update(
        t[:-1]
        for t in tuple(terms)
        if t.isascii() and t.endswith("s") and not t.endswith("ss") and len(t) > 4
    )
    glossary = VOCABULARY
    if result["origin"] == "workspace":
        glossary = {
            **glossary,
            **json.loads(dict(db.execute("SELECT key,value FROM metadata")).get("terms", "{}")),
        }
    terms.update(w for t in tuple(terms) for w in words(glossary.get(t, "")))
    ranked = []
    clauses, params = [], []
    if file:
        clauses.append("file=?")
        params.append(file)
    if symbol:
        clauses.append("(name=? OR id=?)")
        params.extend((symbol, symbol))
    if line is not None:
        predicate, values = at_declaration(db, line)
        clauses.append(predicate)
        params.extend(values)
    where = " WHERE " + " AND ".join(clauses) if clauses else ""
    for node in db.execute(
        "SELECT id,name,file,line,end,kind,snippet,test FROM nodes"
        + where
        + " ORDER BY file,line,id",
        params,
    ):
        if expired():
            result.update(truncated=True, stop_reason="timeout")
            break
        name_terms = words(node["name"])
        overlap = terms & name_terms
        filename = terms & words(node["file"])
        score = 6 * len(overlap | filename) + 3 * len(overlap) + len(terms & words(node["snippet"]))
        if len(name_terms) > 1:
            if node["name"].casefold() in identifiers:
                score += 12
            elif overlap == name_terms and node["kind"] in ("function", "method"):
                score += 6
        if node["kind"] in ("function", "method") and overlap:
            score += 3
        if node["test"] and not terms.intersection({"test", "tests", "testini"}):
            score -= 6
        if file or symbol or score > 0:
            ranked.append(
                (-score, node["kind"] == "module", node["file"], node["line"], dict(node))
            )
    ranked.sort(key=lambda n: n[:4])
    result["matched_origins"] = len(ranked)
    result["limits"].update(files=min(limit, 8), bytes=24576)
    candidates = []
    if ranked:
        visited = set()
        seeds = [r[-1] for r in ranked[:2]]
        # Leave room for direct matches in different files before graph expansion.
        seed_files = set()
        for *_, node in ranked:
            if node["file"] not in seed_files:
                candidates.append((node, "source_match"))
                seed_files.add(node["file"])
                if len(seed_files) == 4:
                    break
        frontier = list(seeds)
        for _ in range(min(result["limits"]["depth"], 3)):
            following = []
            for node in frontier:
                if node["id"] in visited or expired():
                    continue
                visited.add(node["id"])
                if len(result["evidence"]) < 8:
                    for edge in db.execute(
                        "SELECT label,file,line,state,rule FROM edges WHERE src=? AND state!='resolved' AND (kind='calls' OR (? AND kind='http')) ORDER BY line,label LIMIT ?",
                        (node["id"], cross, 8 - len(result["evidence"])),
                    ):
                        result["evidence"].append(dict(edge))

                for side, other in (("src", "dst"), ("dst", "src")):
                    for row in db.execute(
                        f"SELECT n.id,n.file,n.line,n.end,n.name,n.kind,n.snippet,e.kind AS relation FROM edges e JOIN nodes n ON n.id=e.{other} WHERE e.{side}=? AND e.state='resolved' AND (? OR e.kind!='http') ORDER BY n.test DESC,e.kind='http' DESC,n.file,n.line,n.id LIMIT 32",
                        (node["id"], cross),
                    ):
                        candidates.append((dict(row), row["relation"]))
                        following.append(dict(row))
            frontier = following[:16]
        candidates.extend((node, "source_match") for *_, node in ranked[2:])
    seen = set()
    snapshot = None
    has_declarations = db.execute("PRAGMA user_version").fetchone()[0] >= 3
    for node, reason in candidates:
        path = node["file"]
        if len(result["changedOnDisk"]) >= 32:
            result["truncated"] = True
            break
        if path in seen:
            continue
        if len(seen) >= min(limit, 8) or expired():
            result["truncated"] = True
            break
        start = node["line"]
        declaration = (
            db.execute("SELECT line FROM declaration_lines WHERE id=?", (node["id"],)).fetchone()
            if has_declarations
            else None
        )
        if declaration and path.endswith(".java"):
            # Existing indexes and current indexes store the same two anchors
            # in opposite order. The excerpt always starts at the modifiers.
            start, name_line = sorted((start, declaration[0]))
            declaration = (name_line,)
        if result["origin"] == "analysis":
            lines = (
                db.execute("SELECT content FROM excerpts WHERE id=?", (node["id"],))
                .fetchone()[0]
                .splitlines()
            )
        else:
            if result["origin"] == "workspace":
                raw = db.execute("SELECT content FROM sources WHERE file=?", (path,)).fetchone()[0]
            elif result["origin"] in ("zip", "git"):
                if snapshot is None:
                    snapshot = read_snapshot(graph.source, result["revision"])
                raw = snapshot.contents.get(path, b"")
            else:
                raw = read_work_file(graph.source, path)
                if raw is None:
                    continue
            if (
                digest(raw)
                != db.execute("SELECT digest FROM files WHERE path=?", (path,)).fetchone()[0]
            ):
                result["changedOnDisk"].append(path)
                continue
            lines = raw.decode("utf8", "replace").splitlines()[
                start - 1 : min(node["end"], start + 11)
            ]
        while lines:
            record = dict(
                id=node["id"],
                name=node["name"],
                file=path,
                line=start,
                end=start + len(lines) - 1,
                reason=reason,
                snippet="\n".join(lines),
            )
            if declaration and declaration[0] != start:
                record["declaration_line"] = declaration[0]
            output = [*result["rows"], record]
            if len(json.dumps({**result, "rows": output}, ensure_ascii=False).encode()) <= 23500:
                break
            lines.pop()
            result["truncated"] = True
        if not lines:
            continue
        result["rows"].append(record)
        seen.add(path)
    if not ranked and not result.get("stop_reason"):
        result["stop_reason"] = "no_source_match"
