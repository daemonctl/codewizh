"""Match CI observations to a pinned revision and an unambiguous graph test."""

import json
import re
from pathlib import Path
from xml.etree import ElementTree

from .sources import MAX_FILE


def read_input(path):
    with Path(path).open("rb") as stream:
        data = stream.read(8 * MAX_FILE + 1)
    if len(data) > 8 * MAX_FILE:
        raise ValueError("Review input exceeds 16 MiB")
    return data


def test_id(node):
    return node["file"] + "::" + node["qualified"]


def ci_results(path, sha):
    if not path:
        return {}, "not_supplied"
    doc = json.loads(read_input(path))
    if not isinstance(doc, dict) or doc.get("schema") != "codewizh.ci.v1":
        raise ValueError("Expected a codewizh.ci.v1 receipt")
    if not isinstance(doc.get("commit"), str) or not re.fullmatch("[a-f0-9]{40}", doc["commit"]):
        raise ValueError("CI receipt requires a full Git commit SHA")
    tests = doc.get("tests")
    if not isinstance(tests, dict) or any(
        s not in ("passed", "failed", "skipped") for s in tests.values()
    ):
        raise ValueError("Invalid test results in CI receipt")
    return (tests, "matched") if doc["commit"] == sha else ({}, "different_commit")


def junit_receipt(graph, path, tested_commit):
    raw = read_input(path)
    if b"<!DOCTYPE" in raw.upper().replace(b"\x00", b""):
        raise ValueError("JUnit input must not declare a DTD")
    try:
        root = ElementTree.fromstring(raw)
    except ElementTree.ParseError as exc:
        raise ValueError("Invalid JUnit XML") from exc
    if root.tag not in ("testsuite", "testsuites"):
        raise ValueError("Expected JUnit testsuite or testsuites")
    commit = graph.index(ref="HEAD")["revision"]
    if tested_commit != commit:
        raise ValueError("The tested commit must match the full SHA of the checkout")
    # JUnit may use either the package directory or its Git root as its project root.
    from dulwich.repo import Repo

    with Repo.discover(graph.source) as repo:
        scope = Path() if repo.bare else graph.source.relative_to(Path(repo.path).resolve())
    aliases = {}
    with graph.reader() as db:
        for node in db.execute("SELECT file,qualified,name FROM nodes WHERE test=1 ORDER BY id"):
            file, qualified, name = node
            classname = qualified.split("(")[0].rpartition(".")[0]
            module = file.removesuffix(".py").replace("/", ".")
            if file.endswith(".py"):
                classname = ".".join(filter(None, (module, classname)))
            keys = {(file, classname, name), (None, classname, name)}
            if file.endswith(".py"):
                local_class = qualified.rpartition(".")[0]
                keys.add((file, ".".join(filter(None, (Path(file).stem, local_class))), name))
            if scope.parts:
                rooted_file = (scope / file).as_posix()
                keys.update((rooted_file, c, name) for f, c, _ in list(keys) if f == file)
                if file.endswith(".py"):
                    rooted_class = ".".join((*scope.parts, classname))
                    keys.update({(rooted_file, rooted_class, name), (None, rooted_class, name)})
            for key in keys:
                aliases.setdefault(key, set()).add(test_id(node))
    tests, unmatched = {}, 0
    priority = {"passed": 0, "skipped": 1, "failed": 2}
    for case in root.iter("testcase"):
        name, cls = case.get("name", ""), case.get("classname", "")
        file = case.get("file")
        if file:
            file = file.removeprefix("./")
        ids = aliases.get((file, cls, name), set())
        if len(ids) != 1:
            unmatched += 1
            continue
        identity = next(iter(ids))
        state = (
            "failed"
            if case.find("failure") is not None or case.find("error") is not None
            else "skipped"
            if case.find("skipped") is not None
            else "passed"
        )
        if priority[state] >= priority.get(tests.get(identity), -1):
            tests[identity] = state
    return {"schema": "codewizh.ci.v1", "commit": commit, "tests": tests, "unmatched": unmatched}
