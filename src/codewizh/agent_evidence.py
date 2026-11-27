"""Scoped graph evidence and content-addressed, immutable PR reports for agents."""

from collections import OrderedDict
import hashlib
import json
import re
from threading import Lock

from dulwich.repo import Repo
from .agents import atomic
from .identity import fingerprint
from .graph import check_state_file, state_directory
from .sources import read_work_file

SHA = re.compile(r"[0-9a-f]{40}")
DIGEST = re.compile(r"[0-9a-f]{64}")
BRIEF_BYTES = 8192
REPORT_MAX = 64 * 1024 * 1024
GRAPH_SECTIONS = ("rows", "paths", "evidence", "changedOnDisk")
REVIEW_SECTIONS = (
    "changes",
    "conditions",
    "architecture",
    "contract",
    "test_plan",
    "line_coverage",
    "progress",
)


def wire(value):
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


def report_dir(graph, base, head, *, create=False):
    if not all(isinstance(value, str) and SHA.fullmatch(value) for value in (base, head)):
        raise ValueError("Review requires two full Git commit SHAs")
    graph.check_store(create=create)
    reviews = graph.db.with_suffix(".reviews")
    state_directory(reviews, private=True, create=create)
    directory = reviews / (base + "-" + head)
    state_directory(directory, private=True, create=create)
    return directory


def register(graph, data):
    if len(data) > REPORT_MAX:
        raise ValueError("Review exceeds 64 MiB")
    doc = json.loads(data)
    if not isinstance(doc, dict) or doc.get("schema") != "codewizh.review.v2":
        raise ValueError("Expected a frozen codewizh.review.v2 report")
    base, head = doc.get("base", ""), doc.get("head", "")
    with Repo.discover(graph.source) as repo:
        from dulwich.objects import Commit

        for sha in (base, head):
            if not isinstance(sha, str) or not SHA.fullmatch(sha):
                raise ValueError("Review requires two full Git commit SHAs")
            if sha.encode() not in repo or not isinstance(repo[sha.encode()], Commit):
                raise ValueError("Review commits must exist in the local repository")
    identity = hashlib.sha256(data).hexdigest()
    target = report_dir(graph, base, head, create=True)
    atomic(target / (identity + ".json"), data)
    return {"base": base, "head": head, "review_id": identity}


def load_review(graph, base, head, review_id=None):
    directory = report_dir(graph, base, head)
    if review_id is None:
        ids = sorted(p.stem for p in directory.glob("*.json") if DIGEST.fullmatch(p.stem))
        if not ids:
            raise ValueError(
                "No report for these revisions. Run review --register or review-import first"
            )
        if len(ids) != 1:
            raise ValueError("Multiple reports match. Specify a review_id: " + ", ".join(ids[:6]))
        review_id = ids[0]
    if not isinstance(review_id, str) or not DIGEST.fullmatch(review_id):
        raise ValueError("Invalid report digest")
    file = directory / (review_id + ".json")
    check_state_file(file)
    raw = read_work_file(graph.store, file.relative_to(graph.store).as_posix(), limit=REPORT_MAX)
    if raw is None:
        raise ValueError("Report is not registered in this project")
    if len(raw) > REPORT_MAX or hashlib.sha256(raw).hexdigest() != review_id:
        raise ValueError("Registered review digest mismatch")
    return review_id, json.loads(raw)


def capped(doc, fields):
    while len(wire(doc).encode()) > BRIEF_BYTES:
        for field in fields:
            if doc[field]:
                doc[field].pop()
                doc["preview_truncated"] = True
                break
        else:
            raise ValueError("Brief metadata exceeds 8 KiB")
    return doc


def review_brief(graph, base, head, review_id=None):
    key, doc = load_review(graph, base, head, review_id)
    refs = {name: f"r.{base}.{head}.{key}.{name}" for name in REVIEW_SECTIONS if name in doc}
    envs = (doc.get("contract") or {}).get("environments", [])
    status = [{"name": e["name"], "status": e["status"], "issues": len(e["issues"])} for e in envs]
    readers = [
        {
            "environment": e["name"],
            "service": c["service"],
            "commit": c["commit"],
            "file": c["file"],
            "line": c["line"],
            "route": field["route"],
            "field": field["field"],
        }
        for e in envs
        for field in e["removed_fields"]
        for c in field["consumers"]
    ][:8]
    plan = doc.get("test_plan") or {}
    tests = [
        {"id": t["id"], "file": t["file"], "line": t["line"], "execution": t["execution"]}
        for t in plan.get("tests", [])[:8]
    ]
    result = {
        "schema": "codewizh.brief.v1",
        "base": base,
        "head": head,
        "review_id": key,
        "inventory_commit": doc.get("inventory_commit"),
        "ci_status": doc.get("ci"),
        "partial": doc.get("impact_truncated"),
        "test_strategy": plan.get("strategy"),
        "fallback_reasons": plan.get("fallback_reasons", []),
        "line_counts": plan.get("changed_line_counts", {}),
        "environments": status,
        "environment_count": len(envs),
        "consumer_evidence": readers,
        "tests": tests,
        "evidence_ids": refs,
    }
    return capped(result, ("tests", "consumer_evidence", "environments"))


class EvidenceSession:
    """Graph IDs are session-local. A frozen review can be opened across sessions."""

    def __init__(self, graph):
        self.graph = graph
        self.cache = OrderedDict()
        self.lock = Lock()

    def brief(self, result):
        # Keep at most 64 bounded MCP results, isolated from other projects and sessions.
        key = fingerprint([self.graph.scope, result])
        with self.lock:
            self.cache[key] = result
            self.cache.move_to_end(key)
            if len(self.cache) > 64:
                self.cache.popitem(last=False)
        refs = {s: f"g.{key}.{s}" for s in GRAPH_SECTIONS if result.get(s)}
        rows = [
            {
                **{k: row[k] for k in ("file", "name", "reason") if k in row},
                "line": row.get("declaration_line", row["line"]),
                "evidence_id": f"g.{key}.rows.{i}",
            }
            for i, row in enumerate(result["rows"][:8])
        ]
        paths = []
        for i, row in enumerate(result["paths"][:6]):
            if steps := row.get("steps"):
                step = steps[-1]
                paths.append({k: step.get(k) for k in ("from", "to", "file", "line", "rule")})
                paths[-1]["evidence_id"] = f"g.{key}.paths.{i}"
        unresolved = [
            e for e in result["evidence"] if e.get("state") in ("candidate", "unresolved")
        ]
        gaps = [
            {k: e[k] for k in ("file", "line", "label", "rule", "state") if k in e}
            for e in unresolved[:3]
        ]
        summary = {
            "schema": "codewizh.brief.v1",
            "operation": result["operation"],
            "source": result["source"],
            "generation": result["generation"],
            "revision": result.get("revision"),
            "rows": rows,
            "paths": paths,
            "unresolved": gaps,
            "unresolved_count": len(unresolved),
            "diagnostic_count": result.get("diagnostic_count", 0),
            "changed_on_disk": len(result["changedOnDisk"]),
            "truncated": result["truncated"],
            "stop_reason": result.get("stop_reason"),
            "evidence_ids": refs,
        }
        return capped(summary, ("paths", "unresolved", "rows"))

    def expand(self, evidence_id, offset=0):
        parts = evidence_id.split(".")
        if parts[0] == "r" and len(parts) == 5 and parts[4] in REVIEW_SECTIONS:
            _, doc = load_review(self.graph, *parts[1:4])
            value = doc.get(parts[4])
        elif parts[0] == "g" and len(parts) in (3, 4) and parts[2] in GRAPH_SECTIONS:
            with self.lock:
                result = self.cache.get(parts[1])
            if result is None:
                raise ValueError("Expired or foreign evidence ID. Repeat the brief query")
            with self.graph.reader() as db:
                metadata = dict(db.execute("SELECT key,value FROM metadata"))
                if (metadata["snapshot"], int(metadata["generation"])) != (
                    result["source"],
                    result["generation"],
                ):
                    raise ValueError("Index generation changed. Repeat the brief query")
            value = result[parts[2]]
            if len(parts) == 4:
                if not parts[3].isdigit() or int(parts[3]) >= len(value):
                    raise ValueError("Invalid evidence item")
                value = value[int(parts[3])]
        else:
            raise ValueError("Invalid evidence ID")
        encoded = wire(value)
        if offset < 0 or offset > len(encoded):
            raise ValueError("Invalid evidence offset")
        if offset == 0 and len(encoded.encode()) < 48000:
            return {"evidence_id": evidence_id, "value": value}
        end = min(offset + 8000, len(encoded))
        return {
            "evidence_id": evidence_id,
            "json_fragment": encoded[offset:end],
            "next_offset": end if end < len(encoded) else None,
        }
