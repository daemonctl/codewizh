"""Compare explicit OpenAPI JSON fields and locate proven Python and JavaScript/TypeScript client reads."""

import ast
import json
import os
import re
import subprocess
import tomllib
from pathlib import Path

import tomlkit

from .review_ci import read_input
from .workspace import Workspace, service_path, service_roots, origin

METHODS = {"get", "post", "put", "patch", "delete", "head", "options", "trace"}


def dereference(obj, doc):
    seen = set()
    while isinstance(obj, dict) and "$ref" in obj:
        ref = obj["$ref"]
        if not isinstance(ref, str) or not ref.startswith("#/") or ref in seen:
            return None
        if set(obj) - {"$ref", "description", "summary"}:
            return None
        seen.add(ref)
        obj = doc
        for part in ref[2:].split("/"):
            if not isinstance(obj, dict):
                return None
            obj = obj.get(part.replace("~1", "/").replace("~0", "~"))
    return obj if isinstance(obj, dict) else None


def object_fields(schema, doc):
    schema = dereference(schema, doc)
    if not schema or set(schema) & {
        "oneOf",
        "anyOf",
        "allOf",
        "if",
        "not",
        "patternProperties",
        "dependentSchemas",
        "$dynamicRef",
    }:
        return None
    if schema.get("type", "object") != "object":
        return None
    fields = schema.get("properties")
    return fields if isinstance(fields, dict) else ({} if schema.get("type") == "object" else None)


def response_schemas(doc, gaps=None):
    if (
        not isinstance(doc, dict)
        or not str(doc.get("openapi", "")).startswith("3.")
        or not isinstance(doc.get("paths"), dict)
    ):
        raise ValueError("Expected an OpenAPI 3 JSON document with paths")
    result = {}
    for path, raw in doc["paths"].items():
        item = dereference(raw, doc)
        if item is None:
            if gaps is not None:
                gaps.append({"route": path, "reason": "unresolved_contract_path"})
            continue
        for method, operation in item.items():
            if method not in METHODS or not isinstance(operation, dict):
                continue
            responses = operation.get("responses")
            response = (
                dereference(responses.get("200"), doc) if isinstance(responses, dict) else None
            )
            if (
                gaps is not None
                and isinstance(responses, dict)
                and "200" in responses
                and response is None
            ):
                gaps.append(
                    {"route": method.upper() + " " + path, "reason": "unresolved_contract_response"}
                )
            content = (response or {}).get("content")
            media = content.get("application/json") if isinstance(content, dict) else None
            media = media if isinstance(media, dict) else {}
            result[method.upper() + " " + path] = media.get("schema")
    return result


def removed_fields(before, after):
    docs = (before, after)
    a, b = map(response_schemas, docs)
    removed, uncovered = [], []

    def walk(route, left, right, prefix, ancestors):
        nonlocal remaining
        pair = (id(dereference(left, before)), id(dereference(right, after)))
        if pair in ancestors:
            uncovered.append({"route": route, "field": list(prefix), "reason": "recursive_schema"})
            return
        old, new = (object_fields(s, d) for s, d in zip((left, right), docs, strict=True))
        if old is None or new is None or len(prefix) >= 12:
            if not prefix or old is not None:
                uncovered.append(
                    {"route": route, "field": list(prefix), "reason": "unsupported_schema"}
                )
            return
        for key in sorted(old):
            if remaining == 0:
                return
            remaining -= 1
            if remaining == 0:
                uncovered.append(
                    {"route": route, "field": list(prefix), "reason": "schema_traversal_limit"}
                )
                return
            path = (*prefix, key)
            if key not in new:
                removed.append({"route": route, "field": list(path), "consumers": []})
            elif object_fields(old[key], before) is not None:
                walk(route, old[key], new[key], path, ancestors | {pair})

    for route in sorted(a):
        if route not in b:
            uncovered.append({"route": route, "reason": "route_absent_in_head"})
            continue

        remaining = 8193
        walk(route, a[route], b[route], (), set())
    return removed, uncovered


def python_reads(tree, site, url):
    """Follow a literal request through straight-line response/json bindings in its scope."""
    matches = [
        c
        for c in ast.walk(tree)
        if isinstance(c, ast.Call)
        and c.lineno == site
        and c.args
        and isinstance(c.args[0], ast.Constant)
        and c.args[0].value == url
    ]
    if len(matches) != 1:
        return []
    request = matches[0]
    parents = {child: n for n in ast.walk(tree) for child in ast.iter_child_nodes(n)}
    owner = request
    while owner in parents and not isinstance(owner, (ast.FunctionDef, ast.AsyncFunctionDef)):
        owner = parents[owner]
    variables = {}
    reads = []

    def trace(n):
        if n is request:
            return ("response", ())
        if isinstance(n, ast.Name):
            return variables.get(n.id)
        if isinstance(n, ast.Await):
            return trace(n.value)
        if (
            isinstance(n, ast.Call)
            and isinstance(n.func, ast.Attribute)
            and not n.args
            and not n.keywords
            and n.func.attr == "json"
        ):
            if trace(n.func.value) == ("response", ()):
                return ("json", ())
        if (
            isinstance(n, ast.Subscript)
            and isinstance(n.ctx, ast.Load)
            and isinstance(n.slice, ast.Constant)
            and isinstance(n.slice.value, str)
        ):
            val = trace(n.value)
            if val and val[0] == "json":
                return ("json", (*val[1], n.slice.value))
        return None

    for stmt in getattr(owner, "body", []):
        if stmt.end_lineno < site:
            continue
        if not isinstance(stmt, (ast.Assign, ast.AnnAssign, ast.Return, ast.Expr)):
            break
        value = stmt.value
        if value is None:
            continue
        # Comprehensions, nested scopes and local rebinding inside expressions are ambiguous.
        if any(
            isinstance(n, (ast.Lambda, ast.comprehension, ast.NamedExpr)) for n in ast.walk(value)
        ):
            break
        for n in ast.walk(value):
            if isinstance(n, ast.Subscript):
                item = trace(n)
                if item and item[0] == "json":
                    reads.append((item[1], n.lineno))
                elif (container := trace(n.value)) and container[0] == "json":
                    reads.append((None, n.lineno))
        bound = trace(value)
        targets = (
            stmt.targets
            if isinstance(stmt, ast.Assign)
            else [stmt.target]
            if isinstance(stmt, ast.AnnAssign)
            else []
        )
        for target in targets:
            if isinstance(target, ast.Name) and bound:
                variables[target.id] = bound
            else:
                for n in ast.walk(target):
                    if isinstance(n, ast.Name):
                        variables.pop(n.id, None)
        if isinstance(stmt, ast.Return):
            break
    return reads


def service_catalog(manifest, repo, producer, roots):
    catalog = tomllib.loads(read_input(manifest).decode()).get("services")
    if not isinstance(catalog, dict) or producer not in catalog or not 1 <= len(catalog) <= 64:
        raise ValueError("Expected a catalog of 1–64 services including the producer")
    services = {}
    for name, spec in catalog.items():
        if (
            not re.fullmatch(r"[A-Za-z0-9_-]+", name)
            or not isinstance(spec, dict)
            or not isinstance(spec.get("path"), str)
            or not spec["path"]
        ):
            raise ValueError("Each service requires a name and local path")
        path = service_path(manifest, name, spec["path"], roots)
        services[name] = {**spec, "path": str(path)}
    if Path(services[producer]["path"]) != repo:
        raise ValueError("Producer service must point to the reviewed repository")
    return services


def add_consumers(removed, uncovered, services, producer, tmp, *, roots, audit=False):
    config = {"services": services}
    pinned = tmp / "workspace.toml"
    pinned.write_text(tomlkit.dumps(config))
    ws = Workspace(pinned, store=tmp / "services", allow_roots=roots)
    ws.index()
    by_route = {}
    for change in removed:
        by_route.setdefault(change["route"], {})[tuple(change["field"])] = change
    with ws.reader() as db:
        pins = json.loads(
            db.execute("SELECT value FROM metadata WHERE key='members'").fetchone()[0]
        )
        if audit and removed:
            for row in db.execute("SELECT DISTINCT file FROM diagnostics ORDER BY file"):
                service, file = row["file"].split("/", 1)
                uncovered.append({"service": service, "file": file, "reason": "source_diagnostic"})
            origins = {origin(url) for url in services[producer].get("urls", [])}
            for row in db.execute(
                "SELECT DISTINCT file,line,label FROM edges WHERE kind='http' AND state!='resolved' ORDER BY file,line,label"
            ):
                service, file = row["file"].split("/", 1)
                host = origin(row["label"].partition(" ")[2])
                if service != producer and (host is None or host in origins):
                    uncovered.append(
                        {
                            "service": service,
                            "file": file,
                            "line": row["line"],
                            "reason": "unresolved_http_request",
                        }
                    )
        files = {}
        sites = []
        for row in db.execute("""
            SELECT n.name,n.file AS route_file,e.file,e.line,e.label FROM edges e JOIN nodes n ON n.id=e.dst
            WHERE e.kind='http' AND e.state='resolved' ORDER BY e.file,e.line,n.id
        """):
            route = row["name"]
            service, file = row["file"].split("/", 1)
            if (
                row["route_file"].split("/", 1)[0] != producer
                or service == producer
                or route not in by_route
            ):
                continue
            path = row["file"]
            if not file.endswith(
                (".py", ".js", ".ts", ".mjs", ".cjs", ".tsx", ".jsx", ".mts", ".cts")
            ):
                uncovered.append(
                    {
                        "route": route,
                        "service": service,
                        "file": file,
                        "line": row["line"],
                        "reason": "unsupported_client_language",
                    }
                )
                continue
            if path not in files:
                source = db.execute("SELECT content FROM sources WHERE file=?", (path,)).fetchone()[
                    0
                ]
                files[path] = {
                    "file": path,
                    "source": source.decode("utf-8", "replace"),
                    "sites": [],
                }
            files[path]["sites"].append(
                {"id": len(sites), "line": row["line"], "url": row["label"].partition(" ")[2]}
            )
            sites.append((route, service, file, row["line"]))

        observed_sites = set()

        def register(index, field, line):
            route, service, file, site = sites[index]
            if field is None:
                if audit:
                    issue = {
                        "route": route,
                        "service": service,
                        "file": file,
                        "line": line,
                        "request_line": site,
                        "reason": "dynamic_response_field",
                    }
                    if issue not in uncovered:
                        uncovered.append(issue)
                return
            observed_sites.add(index)
            change = by_route[route].get(tuple(field))
            if change is not None:
                witness = {
                    "service": service,
                    "commit": pins[service][2],
                    "file": file,
                    "line": line,
                    "request_line": site,
                }
                if witness not in change["consumers"]:
                    change["consumers"].append(witness)

        js = []
        for entry in files.values():
            if not entry["file"].endswith(".py"):
                js.append(entry)
                continue
            try:
                tree = ast.parse(entry["source"])
            except (SyntaxError, ValueError):
                continue
            for site in entry["sites"]:
                for field, line in python_reads(tree, site["line"], site["url"]):
                    register(site["id"], field, line)
        if js:
            from .languages import native_dir, node_binary

            worker = node_binary()
            if not worker:
                raise ValueError("Missing JavaScript worker")
            for entry in js:
                proc = subprocess.run(
                    [worker, native_dir() / "javascript.cjs", "--response-fields"],
                    input=json.dumps({"files": [entry]}),
                    text=True,
                    capture_output=True,
                    timeout=45,
                    check=True,
                    env={
                        k: v
                        for k, v in os.environ.items()
                        if k not in ("NODE_OPTIONS", "NODE_PATH")
                    },
                )
                for hit in json.loads(proc.stdout):
                    register(hit["site"], hit["field"], hit["line"])
        if audit and removed:
            seen_services = set()
            for index, (route, service, file, line) in enumerate(sites):
                seen_services.add(service)
                if index not in observed_sites:
                    uncovered.append(
                        {
                            "route": route,
                            "service": service,
                            "file": file,
                            "line": line,
                            "reason": "unresolved_response_usage",
                        }
                    )
            for service in sorted(services.keys() - seen_services - {producer}):
                if not any(issue.get("service") == service for issue in uncovered):
                    uncovered.append({"service": service, "reason": "no_resolved_consumer_read"})
    return {k: v[2] for k, v in pins.items()}


def compare_contract(repo, shas, name, manifest, producer, tmp, *, deployments=None, allow_roots=()):
    from .review import git_file

    raw = [git_file(repo, sha, name) for sha in shas]
    if None in raw and not deployments:
        raise ValueError("The OpenAPI contract must exist at both revisions")
    # A deployment may predate the PR base, even when the PR introduces the contract.
    old, candidate = (json.loads(blob) if blob is not None else None for blob in raw)
    if old is None or candidate is None:
        removed, uncovered = [], [{"reason": "pr_contract_unavailable"}]
    else:
        removed, uncovered = removed_fields(old, candidate)
    report = {
        "file": name,
        "removed_fields": removed,
        "uncovered": uncovered,
        "members": {},
        "coverage": "Declared HTTP 200 application/json object fields; resolved Python JSON subscripts and JavaScript/TypeScript fetch/axios property reads",
    }
    if manifest:
        roots = service_roots(manifest, allow_roots)
        catalog = service_catalog(manifest, repo, producer, roots)
        if deployments:
            from .review_deployments import compare_environments

            report["environments"] = compare_environments(
                deployments, catalog, producer, repo, name, candidate, shas[1], tmp, roots
            )
        else:
            catalog[producer]["ref"] = shas[0]
            for spec in catalog.values():
                if not isinstance(spec.get("ref"), str) or not re.fullmatch(
                    "[0-9a-f]{40}", spec["ref"]
                ):
                    raise ValueError("Consumer services require a full Git commit SHA")
            report["members"] = add_consumers(removed, uncovered, catalog, producer, tmp, roots=roots)
    return report
