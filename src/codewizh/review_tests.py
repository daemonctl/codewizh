"""Select head tests using static paths, then attach same-commit observations."""

from .review_ci import test_id


def runner_selector(node):
    name = node["qualified"]
    if node["file"].endswith(".py"):
        return {"runner": "pytest", "value": node["file"] + "::" + name.replace(".", "::")}
    if node["file"].endswith(".java"):
        owner, _, method = name.partition("(")[0].rpartition(".")
        if owner and method:
            return {"runner": "maven-surefire", "value": owner + "#" + method}
    return None


def select_tests(head, changes, files, partial):
    tests = {}
    reasons = set()
    changed_files = set()
    unresolved = {
        r[0] for r in head.execute("SELECT DISTINCT file FROM edges WHERE state!='resolved'")
    }
    for change in changes:
        matched = False
        for side in ("after", "before"):
            source = change[side]
            if source is None:
                continue
            changed_files.add(source["file"])
            targets = list(change.get(side + "_impact", ()))
            if source["test"]:
                targets.append({"symbol": source, "path": []})
            for hit in targets:
                node = hit["symbol"]
                if not node["test"]:
                    continue
                if side == "before":
                    row = head.execute(
                        "SELECT * FROM nodes WHERE id=? AND test=1", (node["id"],)
                    ).fetchone()
                    if row is None:
                        continue
                    node = row
                identity = test_id(node)
                test = tests.setdefault(
                    identity,
                    {
                        "id": identity,
                        "name": node["name"],
                        "file": node["file"],
                        "line": node["line"],
                        "selector": runner_selector(node),
                        "reasons": [],
                    },
                )
                why = {
                    "revision": side,
                    "file": source["file"],
                    "line": source["line"],
                    "symbol": source["qualified"],
                    "path": hit["path"],
                }
                if why not in test["reasons"]:
                    test["reasons"].append(why)
                matched = True
                if test["selector"] is None:
                    reasons.add("unsupported_test_runner")
        if not matched:
            reasons.add("change_without_test_path")
    if partial:
        reasons.add("incomplete_impact")
    if changed_files & unresolved:
        reasons.add("unresolved_relationships")
    if any(f["file"] not in changed_files for f in files):
        reasons.add("file_without_symbol_evidence")
    if files and not tests:
        reasons.add("no_selected_tests")
    return {
        "strategy": "full_suite" if reasons else "selected",
        "fallback_reasons": sorted(reasons),
        "tests": [tests[k] for k in sorted(tests)],
    }


def observed_plan(plan, receipts, ci_state, coverage):
    return {
        **plan,
        "ci_status": ci_state,
        "changed_line_counts": coverage["counts"],
        "tests": [{**t, "execution": receipts.get(t["id"], "not_observed")} for t in plan["tests"]],
    }
