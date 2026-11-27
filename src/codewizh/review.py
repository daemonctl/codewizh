"""Offline review of two immutable Git revisions, isolated from live indexes."""

import json
import stat
import tempfile
from contextlib import ExitStack
from pathlib import Path

from . import __version__, flow_evidence, review_progress
from .review_ci import ci_results, read_input, test_id
from .review_rules import compare_rules, load_rules
from .sources import MAX_FILE, valid_name


def git_file(root, sha, name, *, skip_nonregular=False):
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
        if skip_nonregular and not stat.S_ISREG(mode):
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
    deployments=None,
    inventory_ref=None,
    scope="local",
    checkpoint=None,
    budget=review_progress.DEFAULT_BUDGET,
    route=None,
    coverage=None,
):
    from .review_contract import compare_contract

    repo = Path(repo).resolve()
    if deployments and not services:
        raise ValueError("--deployments requires --services, --producer and --contract")
    if bool(services) != bool(producer) or (services and not contract):
        raise ValueError("--services and --producer require each other and --contract")
    with tempfile.TemporaryDirectory(prefix="codewizh-review-") as tmp, ExitStack() as stack:
        if inventory_ref:
            from .deployment_record import pinned_inventory

            if not deployments:
                raise ValueError("--inventory-ref requires --deployments")
            deployments = pinned_inventory(deployments, inventory_ref, tmp)
        if budget is None:
            budget = review_progress.DEFAULT_BUDGET
        if type(budget) is not int or not 1 <= budget <= 1_000_000:
            raise ValueError("Review work budget must be 1–1000000")
        state, graphs, shas = stack.enter_context(
            review_progress.session(repo, (base_ref, head_ref), scope, checkpoint or tmp)
        )
        dbs = [stack.enter_context(g.reader()) for g in graphs]
        base, head = dbs
        receipts, ci_state = ci_results(ci, shas[1])
        policies = load_rules(
            read_input(rules) if rules else git_file(repo, shas[0], ".codewizh-rules.toml")
        )
        saved = state.execute("SELECT value FROM metadata WHERE key='changes'").fetchone()
        if saved:
            changes = json.loads(saved[0])
        else:
            changes = symbol_changes(base, head)
            review_progress.seed(state, dbs, changes)
        review_progress.advance(state, dbs, changes, budget, route)
        affected, progress = review_progress.results(state, dbs, changes, receipts, route)
        limited = progress["completed"] < progress["total"]
        conditions = flow_rows(flows, base, head, receipts, affected)
        pending = {r["route"] for r in progress["routes"] if r["state"] == "pending"}
        for c in conditions:
            if c["state"] == "unchanged" and any(
                r and r["name"] in pending
                for r in (c[s]["route"]["symbol"] for s in ("before", "after"))
            ):
                c.update(state="incomplete", reasons=["impact_limit"])
        files = file_changes(repo, shas)
        from .review_coverage import changed_coverage
        from .review_tests import observed_plan, select_tests

        # Selection depends only on the revision pair. Receipts annotate its results.
        plan = select_tests(head, changes, files, limited)
        lines = changed_coverage(repo, shas, files, coverage)

        return {
            "schema": "codewizh.review.v2",
            "version": __version__,
            "base": shas[0],
            "head": shas[1],
            "inventory_commit": inventory_ref,
            "files": files,
            "progress": progress,
            "line_coverage": lines,
            "test_plan": observed_plan(plan, receipts, ci_state, lines),
            "changes": changes,
            "impact_truncated": limited,
            "limits": {"work_units_per_run": budget, "edges_per_unit": review_progress.PAGE},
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
                repo, shas, contract, services, producer, Path(tmp), deployments=deployments,
                allow_roots=allow_roots,
            )
            if contract
            else None,
        }
