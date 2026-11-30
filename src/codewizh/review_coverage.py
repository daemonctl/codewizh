"""Commit-bound runtime evidence for changed head lines, independent of JUnit status."""

import ast
import difflib
import json
import re
import stat
from collections import Counter
from functools import lru_cache
from pathlib import Path, PurePosixPath
from xml.etree import ElementTree

from dulwich.errors import NotGitRepository
from dulwich.object_store import iter_tree_contents
from dulwich.objects import Blob
from dulwich.objectspec import parse_commit
from dulwich.repo import Repo

from .coverage_json import measured_files
from .project_root import project_source
from .review import git_file
from .review_ci import read_input
from .sources import MAX_FILE, read_work_file, valid_name

SCHEMA = "codewizh.coverage.v1"


def inventory(root, sha):
    with Repo.discover(root) as repo:
        commit = parse_commit(repo, "HEAD")
        if sha != commit.id.decode():
            raise ValueError("Coverage must be captured at the tested full checkout SHA")
        prefix = "" if repo.bare else root.relative_to(Path(repo.path).resolve()).as_posix()
        prefix = prefix + "/" if prefix not in (".", "") else ""
        return {
            path[len(prefix) :]: item.sha
            for item in iter_tree_contents(repo.object_store, commit.tree)
            if stat.S_ISREG(item.mode)
            and (path := item.path.decode("utf-8", "replace")).startswith(prefix)
            and path.endswith((".py", ".java"))
        }


def python_coverage(records, paths, source, root, sha):
    def resolve(name):
        if not isinstance(name, str):
            return None
        path = Path(name)
        if path.is_absolute():
            if not path.is_relative_to(root):
                return None
            key = path.relative_to(root).as_posix()
        else:
            key = (source / path).as_posix()
        return key if valid_name(key) and key in paths else None

    @lru_cache(maxsize=512)
    def test_names(file):
        try:
            tree = ast.parse(git_file(root, sha, file))
        except (SyntaxError, ValueError):
            return set()
        names = set()

        def collect(body, parts):
            for n in body:
                if isinstance(n, ast.ClassDef):
                    collect(n.body, (*parts, n.name))
                elif isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) and n.name.startswith(
                    "test"
                ):
                    names.add("::".join((*parts, n.name)))

        collect(tree.body, ())
        return names

    @lru_cache(maxsize=4096)
    def test_context(context):
        # pytest-cov nodeid|run is per test. Setup/teardown and arbitrary coverage
        # contexts cannot establish that a test body executed a source line.
        node, sep, phase = context.rpartition("|")
        if not sep or phase != "run":
            return None
        name, sep, test = node.partition("::")
        file = resolve(name)
        if (
            not sep
            or not file
            or not file.endswith(".py")
            or test.partition("[")[0] not in test_names(file)
        ):
            return None
        return file + "::" + test

    parsed = {}
    unmapped = []
    for name, row in records:
        file = resolve(name)
        if not file:
            unmapped.append(name)
            continue
        if file in parsed or not isinstance(row, dict):
            raise ValueError("Invalid or duplicate Python coverage file")
        contexts = row.get("contexts", {})
        if not isinstance(contexts, dict):
            raise ValueError("Invalid coverage contexts")
        lines = {}
        for key, state in (("executed_lines", "covered"), ("missing_lines", "uncovered")):
            values = row.get(key)
            if not isinstance(values, list):
                raise ValueError("Expected executed_lines and missing_lines")
            for ln in values:
                if type(ln) is not int or ln < 1 or str(ln) in lines:
                    raise ValueError("Invalid coverage line")
                entry = {"state": state}
                labels = contexts.get(str(ln), [])
                if not isinstance(labels, list) or any(not isinstance(v, str) for v in labels):
                    raise ValueError("Invalid coverage test contexts")
                tests = (
                    sorted({test for v in labels if (test := test_context(v))})
                    if state == "covered"
                    else []
                )
                if tests:
                    entry["tests"] = tests
                lines[str(ln)] = entry
        for key, kind in (("executed_branches", "covered"), ("missing_branches", "missed")):
            for arc in row.get(key, []):
                if (
                    not isinstance(arc, list)
                    or len(arc) != 2
                    or any(type(v) is not int for v in arc)
                ):
                    raise ValueError("Invalid coverage branch")
                entry = lines.get(str(arc[0]))
                if entry:
                    counts = entry.setdefault("branches", {"covered": 0, "missed": 0})
                    counts[kind] += 1
        for entry in lines.values():
            if entry.get("branches", {}).get("missed") and entry["state"] == "covered":
                entry["state"] = "partial"
        parsed[file] = lines
    return parsed, unmapped


def java_coverage(raw, paths, source):
    # JaCoCo emits this public DTD; ElementTree does not need to load it.
    if b"\x00" in raw:
        raise ValueError("Expected UTF-8 JaCoCo XML")
    raw = re.sub(
        rb'<!DOCTYPE\s+report\s+PUBLIC\s+"-//JACOCO//DTD Report 1\.[0-9]+//EN"\s+"report\.dtd"\s*>',
        b"",
        raw,
        count=1,
    )
    if b"<!DOCTYPE" in raw.upper() or b"<!ENTITY" in raw.upper():
        raise ValueError("Unexpected XML declaration in JaCoCo report")
    try:
        root = ElementTree.fromstring(raw)
    except ElementTree.ParseError as exc:
        raise ValueError("Invalid JaCoCo XML") from exc
    if root.tag != "report":
        raise ValueError("Expected JaCoCo report")
    parsed, unmapped = {}, []
    for package in root.iter("package"):
        for file in package.findall("sourcefile"):
            path = (PurePosixPath(package.get("name", "")) / file.get("name", "")).as_posix()
            if not valid_name(path):
                raise ValueError("Invalid JaCoCo source path")
            if source.parts:
                key = (source / path).as_posix()
                matches = {key} if key in paths else set()
            else:
                matches = {p for p in paths if p == path or p.endswith("/" + path)}
            if len(matches) != 1:
                unmapped.append(path)
                continue
            key = next(iter(matches))
            if key in parsed:
                raise ValueError("Multiple JaCoCo records identify the same source")
            lines = {}
            for row in file.findall("line"):
                ln, mi, ci, mb, cb = (int(row.get(k, "-1")) for k in ("nr", "mi", "ci", "mb", "cb"))
                if ln < 1 or min(mi, ci, mb, cb) < 0 or str(ln) in lines:
                    raise ValueError("Invalid JaCoCo line counters")
                if not (mi or ci):
                    continue
                entry = {"state": ("uncovered" if not ci else "partial" if mi or mb else "covered")}
                if cb or mb:
                    entry["branches"] = {"covered": cb, "missed": mb}
                lines[str(ln)] = entry
            parsed[key] = lines
    return parsed, unmapped


def coverage_receipt(repo, commit, *, python_json=None, jacoco=None, source_root=".", scope="local"):
    if bool(python_json) == bool(jacoco):
        raise ValueError("Select one Python JSON or JaCoCo XML report")
    root = project_source(repo, scope)
    source = PurePosixPath(source_root)
    if source.parts and not valid_name(source.as_posix()):
        raise ValueError("Source root must be repository-relative")
    try:
        paths = inventory(root, commit)
    except NotGitRepository as exc:
        raise ValueError("Coverage requires the tested Git checkout") from exc
    if python_json:
        files, unmapped = python_coverage(measured_files(python_json), paths, source, root, commit)
        provider = "coverage.py"
    else:
        files, unmapped = java_coverage(read_input(jacoco), paths, source)
        provider = "jacoco"
    # Raw coverage reports contain no Git SHA. Bind in the trusted test job and
    # reject a working tree that disagrees with the measured source or named tests.
    evidence_files = set(files)
    for lines in files.values():
        for row in lines.values():
            evidence_files.update(t.split("::", 1)[0] for t in row.get("tests", ()))
    for name in sorted(evidence_files):
        raw = read_work_file(root, name)
        if raw is None or len(raw) > MAX_FILE or Blob.from_string(raw).id != paths[name]:
            raise ValueError(f"Measured source differs from the tested commit: {name}")
    return {
        "schema": SCHEMA,
        "commit": commit,
        "provider": provider,
        "files": files,
        "unmapped_files": sorted(unmapped),
    }


def changed_coverage(repo, shas, files, receipts):
    observed = {}
    sources = []
    for path in receipts or ():
        try:
            data = json.loads(read_input(path))
        except FileNotFoundError:
            sources.append({"status": "missing"})
            continue
        if (
            not isinstance(data, dict)
            or data.get("schema") != SCHEMA
            or not re.fullmatch("[a-f0-9]{40}", str(data.get("commit", "")))
            or data.get("provider") not in ("jacoco", "coverage.py")
            or not isinstance(data.get("files"), dict)
        ):
            raise ValueError("Invalid coverage receipt")
        status = "matched" if data["commit"] == shas[1] else "different_commit"
        sources.append(
            {
                "provider": data["provider"],
                "commit": data["commit"],
                "status": status,
                "unmapped_files": data.get("unmapped_files", []),
            }
        )
        if status == "matched":
            for file, rows in data["files"].items():
                if file in observed or not isinstance(rows, dict):
                    raise ValueError("Duplicate or invalid measured file")
                observed[file] = (data["provider"], rows)
    result = []
    for change in files:
        file = change["file"]
        if not file.endswith((".py", ".java")) or change["change"] in ("removed", "renamed"):
            continue
        old = (
            git_file(repo, shas[0], file, skip_nonregular=True)
            if change["change"] != "added"
            else None
        )
        new = git_file(repo, shas[1], file, skip_nonregular=True)
        if new is None:
            continue
        diff = difflib.SequenceMatcher(None, (old or b"").splitlines(), new.splitlines())
        provider, entries = observed.get(file, (None, {}))
        for tag, _, _, start, stop in diff.get_opcodes():
            if tag not in ("replace", "insert"):
                continue
            for line in range(start + 1, stop + 1):
                obs = entries.get(str(line), {})
                state = obs.get("state", "not_measured") if isinstance(obs, dict) else None
                if state not in ("covered", "partial", "uncovered", "not_measured"):
                    raise ValueError("Invalid line coverage state")
                row = {"file": file, "line": line, "state": state, "tests": []}
                if obs:
                    row["provider"] = provider
                    if provider == "coverage.py" and state in ("covered", "partial"):
                        names = obs.get("tests", [])
                        if not isinstance(names, list) or any(
                            not isinstance(x, str) for x in names
                        ):
                            raise ValueError("Invalid test names in coverage receipt")
                        row["tests"] = names
                    if "branches" in obs:
                        counts = obs["branches"]
                        if not isinstance(counts, dict) or any(
                            type(counts.get(k)) is not int or counts[k] < 0
                            for k in ("covered", "missed")
                        ):
                            raise ValueError("Invalid branch counts in coverage receipt")
                        row["branches"] = counts
                result.append(row)
    return {
        "receipts": sources,
        "counts": dict(Counter(r["state"] for r in result)),
        "lines": result,
    }
