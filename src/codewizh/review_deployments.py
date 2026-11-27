"""Evaluate a candidate against each environment's recorded, immutable service revisions."""

import json
import re
import tomllib
from pathlib import Path
from urllib.parse import urlsplit

from dulwich.errors import NotGitRepository
from dulwich.objects import Commit
from dulwich.repo import Repo

from .identity import fingerprint
from .review import git_file
from .review_ci import read_input
from .review_contract import add_consumers, removed_fields, response_schemas
from .workspace import origin


def commit_available(path, sha):
    if not Path(path).is_dir():
        return False
    try:
        with Repo.discover(path) as repo:
            obj = repo[sha.encode("ascii")]
            if not isinstance(obj, Commit):
                return False
            if not repo.bare:
                rel = Path(path).relative_to(Path(repo.path).resolve())
                if rel.parts:
                    mode, _ = repo[obj.tree].lookup_path(repo.__getitem__, rel.as_posix().encode())
                    return mode == 0o040000
            return True
    except (NotGitRepository, KeyError, FileNotFoundError):
        return False


def pinned_services(record, catalog, producer):
    commits = record.get("commits", {})
    absent = record.get("absent", [])
    receipts = record.get("receipts", {})
    urls = record.get("urls", {})
    if (
        not isinstance(commits, dict)
        or not isinstance(receipts, dict)
        or not isinstance(urls, dict)
        or not isinstance(absent, list)
        or not all(isinstance(s, str) for s in absent)
    ):
        raise ValueError("Expected commits, urls and absent services in deployment record")
    issues = []
    services = {}
    for name in sorted((commits.keys() | urls.keys() | set(absent)) - catalog.keys()):
        issues.append({"service": name, "reason": "unknown_service"})
    for name, spec in sorted(catalog.items()):
        receipt = receipts.get(name)
        if name in receipts and (
            not isinstance(receipt, dict) or receipt.get("status") != "success"
        ):
            issues.append({"service": name, "reason": "deployment_not_confirmed"})
            continue
        if name in absent:
            if name == producer or name in commits or name in urls:
                issues.append({"service": name, "reason": "conflicting_or_absent_deployment"})
            continue
        sha = commits.get(name)
        if sha is None:
            issues.append({"service": name, "reason": "missing_deployed_commit"})
            continue
        if not isinstance(sha, str) or not re.fullmatch("[a-f0-9]{40}", sha):
            issues.append({"service": name, "reason": "invalid_deployed_commit"})
            continue
        if not commit_available(spec["path"], sha):
            issues.append({"service": name, "commit": sha, "reason": "deployed_commit_unavailable"})
            continue
        aliases = urls.get(name, spec.get("urls", []))
        if not isinstance(aliases, list) or any(
            not isinstance(u, str) or not origin(u) or urlsplit(u).query or urlsplit(u).fragment
            for u in aliases
        ):
            issues.append({"service": name, "reason": "invalid_service_urls"})
            continue
        services[name] = {**spec, "ref": sha, "urls": aliases}
    return services, issues


def schema_dependencies(schema, doc):
    """Include transitive local references; equal reference strings alone prove nothing."""
    pending = [schema]
    refs = {}
    while pending:
        node = pending.pop()
        if isinstance(node, list):
            pending.extend(node)
        if not isinstance(node, dict):
            continue
        pending.extend(node.values())
        if "$ref" not in node:
            continue
        ref = node["$ref"]
        if not isinstance(ref, str) or not ref.startswith("#/"):
            return None
        if ref in refs:
            continue
        target = doc
        for segment in ref[2:].split("/"):
            if not isinstance(target, dict):
                return None
            target = target.get(segment.replace("~1", "/").replace("~0", "~"))
        if target is None:
            return None
        refs[ref] = target
        pending.append(target)
    return schema, refs


def evaluate(services, producer, repo, path, candidate, tmp, roots):
    removed = []
    issues = []
    raw = git_file(repo, services[producer]["ref"], path)
    if raw is None or candidate is None:
        return removed, [{"service": producer, "reason": "contract_unavailable"}]
    try:
        deployed = json.loads(raw)
        before = response_schemas(deployed, issues)
        after = response_schemas(candidate, issues)
        issues = [dict(pair) for pair in dict.fromkeys(tuple(i.items()) for i in issues)]
        removed, unknown = removed_fields(deployed, candidate)
    except (UnicodeError, ValueError):
        return removed, [{"service": producer, "reason": "invalid_contract"}]
    # Unchanged unsupported response shapes elsewhere in the API do not obscure
    # evidence for a changed route. Missing routes and unresolved references remain open.
    unchanged = set()
    for route in {r["route"] for r in unknown} & after.keys():
        signature = schema_dependencies(before[route], deployed)
        if signature is not None and signature == schema_dependencies(after[route], candidate):
            unchanged.add(route)
    issues.extend(i for i in unknown if i["route"] not in unchanged)
    if removed and len(services) > 1:
        if not services[producer]["urls"]:
            issues.append({"service": producer, "reason": "missing_producer_urls"})
        else:
            add_consumers(removed, issues, services, producer, tmp, roots=roots, audit=True)
    return removed, issues


def compare_environments(manifest, catalog, producer, repo, contract, candidate, head, tmp, roots):
    doc = tomllib.loads(read_input(manifest).decode())
    envs = doc.get("environments")
    if (
        doc.get("schema") != "codewizh.deployments.v1"
        or not isinstance(envs, dict)
        or not 1 <= len(envs) <= 32
    ):
        raise ValueError("Expected codewizh.deployments.v1 with 1–32 environments")
    results = []
    cache = {}
    for name, record in sorted(envs.items()):
        if not re.fullmatch(r"[A-Za-z0-9_-]{1,80}", name) or not isinstance(record, dict):
            raise ValueError("Invalid environment name or record")
        services, issues = pinned_services(record, catalog, producer)
        removed = []
        if not issues:
            key = fingerprint(services)
            if key not in cache:
                cache[key] = evaluate(services, producer, repo, contract, candidate, tmp, roots)
            removed, issues = cache[key]
        state = "unverified" if issues else "no_break_observed"
        if any(r["consumers"] for r in removed):
            state = "incompatible"
        results.append(
            {
                "name": name,
                "status": state,
                "producer": producer,
                "candidate": head,
                "deployed": {n: s["ref"] for n, s in services.items()},
                "absent": sorted(record.get("absent", [])),
                "issues": issues,
                "removed_fields": removed,
            }
        )
    return results
