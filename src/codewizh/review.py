"""Offline review of two immutable Git revisions, isolated from live indexes."""

import json
import stat
import tempfile
from contextlib import ExitStack
from pathlib import Path

from . import __version__, flow_evidence
from .graph import Graph
from .review_ci import ci_results, read_input, test_id
from .review_rules import compare_rules, load_rules
from .sources import MAX_FILE, valid_name


def git_file(root, sha, name):
    from dulwich.repo import Repo

    if not valid_name(name):
        raise ValueError("Expected a repository-relative file path")
    with Repo.discover(root) as repo:
        prefix = Path() if repo.bare else root.relative_to(Path(repo.path).resolve())
        tree = repo[repo[sha.encode()].tree]
        try:
            mode, oid = tree.lookup_path(repo.__getitem__, (prefix / name).as_posix().encode())
        except KeyError:
            return None
        if not stat.S_ISREG(mode) or repo[oid].raw_length() > MAX_FILE:
            raise ValueError("Expected a regular review input of at most 2 MiB")
        return repo[oid].data


def location(row):
    return {key: row[key] for key in ("id", "file", "line", "name", "qualified", "kind", "test")}


def file_changes(root, shas):
    from collections import defaultdict

    from dulwich.diff_tree import tree_changes
    from dulwich.repo import Repo

    rows = {}
    additions, removals = defaultdict(list), defaultdict(list)
    with Repo.discover(root) as repo:
        prefix = "" if repo.bare else root.relative_to(Path(repo.path).resolve()).as_posix()
        prefix = prefix.rstrip("/") + "/" if prefix not in ("", ".") else ""
        trees = [repo[s.encode()].tree for s in shas]
        for diff in tree_changes(repo.object_store, *trees):
            entry = diff.new or diff.old
            name = entry.path.decode("utf-8", "replace")
            if not name.startswith(prefix):
                continue
            name = name[len(prefix) :]
            state = {"add": "added", "delete": "removed", "modify": "modified"}[diff.type]
            rows[name] = {"file": name, "change": state}
            if state in ("added", "removed"):
                groups = additions if state == "added" else removals
                groups[entry.sha, entry.mode].append(name)
    for identity in additions.keys() & removals.keys():
        src, dst = removals[identity], additions[identity]
        if len(src) == len(dst) == 1:
            del rows[src[0]]
            rows[dst[0]].update(change="renamed", previous_file=src[0])
    return [rows[k] for k in sorted(rows)]


def symbol_changes(before, after):
    sql = "SELECT * FROM nodes WHERE kind NOT IN ('module','class','interface','overload') ORDER BY id"
    old, new = ({r["id"]: r for r in db.execute(sql)} for db in (before, after))

    def bindings(db):
        from collections import defaultdict

        by_owner = defaultdict(set)
        for src, dst, kind, label, state, rule in db.execute(
            "SELECT src,dst,kind,label,state,rule FROM edges"
        ):
            by_owner[src].add((dst, kind, label, state, rule))
        return by_owner

    old_edges, new_edges = bindings(before), bindings(after)
    changed = []
    for key in sorted(old.keys() | new.keys()):
        a, b = old.get(key), new.get(key)
        if a and b and a["body_hash"] == b["body_hash"]:
            if old_edges.get(key) == new_edges.get(key):
                continue
            state = "dependencies"
        else:
            state = "modified" if a and b else "added" if b else "removed"
        changed.append(
            {
                "change": state,
                "before": location(a) if a else None,
                "after": location(b) if b else None,
            }
        )
    return sorted(
        changed, key=lambda x: tuple((x["after"] or x["before"])[k] for k in ("file", "line", "id"))
    )


def impact(graph, db, node, ci):
    from .query import query

    result = query(graph, db, "impact", node["id"], depth=12, limit=200)
    paths = {p["id"]: p["steps"] for p in result["paths"]}
    affected = []
    for row in [node, *result["rows"]]:
        if not (row["kind"] == "api" or row["test"]):
            continue
        item = {"symbol": location(row), "path": paths.get(row["id"], [])}
        if row["test"]:
            item["execution"] = ci.get(test_id(row), "not_observed")
        affected.append(item)
    return affected, result["truncated"]


def flow_rows(path, base, head, ci, impacts):
    if not path:
        return []
    doc = json.loads(read_input(path))
    flows = doc.get("items") if isinstance(doc, dict) else None
    if not isinstance(flows, list):
        raise ValueError("Expected the project flows response with items")
    rows = []
    coverage = [
        {
            "complete": True,
            "invalid": {r[0] for r in db.execute("SELECT DISTINCT file FROM diagnostics")},
        }
        for db in (base, head)
    ]
    for flow in flows:
        if (
            not isinstance(flow, dict)
            or not isinstance(flow.get("criteria"), list)
            or not isinstance(flow.get("name"), str)
        ):
            raise ValueError("Invalid project flow definition")
        for c in flow["criteria"]:
            if not isinstance(c, dict) or not all(
                isinstance(c.get(k), str) for k in ("id", "text")
            ):
                raise ValueError("Invalid flow criterion")
            if not isinstance(c.get("known_tests", []), list):
                raise ValueError("Invalid known_tests in flow definition")
            for key in ("route", "handler", "test"):
                anchor = c.get(key)
                if anchor is not None and (
                    not isinstance(anchor, dict)
                    or not all(
                        isinstance(anchor.get(k), str)
                        for k in ("id", "file", "name", "qualified", "kind")
                    )
                ):
                    raise ValueError("Invalid flow anchor")
            a, b = (
                flow_evidence.observe(db, c, meta)
                for db, meta in zip((base, head), coverage, strict=True)
            )
            state, reasons = flow_evidence.compare(a, b)
            # A changed dependency can affect a bound handler even when its own body is unchanged.
            if state == "unchanged" and any(
                side["route"]["symbol"] and side["route"]["symbol"]["id"] in ids
                for side, ids in zip((a, b), impacts, strict=True)
            ):
                state, reasons = "review", ["dependency"]
            test = b["test"]["symbol"]
            execution = (
                ci.get(test_id(test), "not_observed")
                if test and b["test"].get("linked")
                else "not_observed"
            )
            rows.append(
                {
                    "flow": flow["name"],
                    "criterion": c["text"],
                    "id": c["id"],
                    "state": state,
                    "reasons": reasons,
                    "execution": execution,
                    "before": a,
                    "after": b,
                }
            )
    return rows


def compare(
    repo,
    base_ref,
    head_ref,
    *,
    rules=None,
    flows=None,
    ci=None,
    contract=None,
    services=None,
    allow_roots=(),
    producer=None,
    scope="local",
):
    from .review_contract import compare_contract

    repo = Path(repo).resolve()
    if bool(services) != bool(producer) or (services and not contract):
        raise ValueError("--services and --producer require each other and --contract")
    with tempfile.TemporaryDirectory(prefix="codewizh-review-") as tmp, ExitStack() as stack:
        graphs, dbs, shas = [], [], []
        for label, ref in (("base", base_ref), ("head", head_ref)):
            if not ref:
                raise ValueError("Both Git revisions are required")
            g = Graph(repo, store=Path(tmp) / label, scope=scope)
            shas.append(g.index(ref=ref)["revision"])
            graphs.append(g)
            dbs.append(stack.enter_context(g.reader()))
        base, head = dbs
        receipts, ci_state = ci_results(ci, shas[1])
        policies = load_rules(
            read_input(rules) if rules else git_file(repo, shas[0], ".codewizh-rules.toml")
        )
        changes = symbol_changes(base, head)
        affected = [set(), set()]
        limited = len(changes) > 200
        remaining_witnesses = 2000
        for change in changes[:200]:
            if remaining_witnesses == 0:
                limited = True
                break
            for i, side in enumerate(("before", "after")):
                node = change[side]
                if node:
                    items, partial = impact(graphs[i], dbs[i], node, receipts if i else {})
                    limited |= len(items) > remaining_witnesses
                    items = items[:remaining_witnesses]
                    remaining_witnesses -= len(items)
                    change[side + "_impact"] = items
                    # Removing a test affects its own criterion, not sibling criteria on its route.
                    if not node["test"]:
                        affected[i].update(
                            x["symbol"]["id"] for x in items if x["symbol"]["kind"] == "api"
                        )
                    limited |= partial
        conditions = flow_rows(flows, base, head, receipts, affected)
        if limited:
            for c in conditions:
                if c["state"] == "unchanged":
                    c.update(state="incomplete", reasons=["impact_limit"])
        return {
            "schema": "codewizh.review.v2",
            "version": __version__,
            "base": shas[0],
            "head": shas[1],
            "files": file_changes(repo, shas),
            "changes": changes,
            "impact_truncated": limited,
            "limits": {
                "impact_symbols": 200,
                "depth": 12,
                "results_per_symbol": 200,
                "witnesses": 2000,
            },
            "diagnostics": dict(
                zip(
                    ("base", "head"),
                    [db.execute("SELECT count(*) FROM diagnostics").fetchone()[0] for db in dbs],
                    strict=True,
                )
            ),
            "ci": ci_state,
            "conditions": conditions,
            "architecture": compare_rules(base, head, policies),
            "contract": compare_contract(
                repo, shas, contract, services, producer, Path(tmp), allow_roots=allow_roots
            )
            if contract
            else None,
        }
