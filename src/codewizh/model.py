from __future__ import annotations

import json
from collections import defaultdict
from pathlib import PurePosixPath

from .identity import fingerprint

VERSION = "1.0"
MODULE = "<module>"


def unit(file):
    return {"file": file, "symbols": [], "references": [], "routes": [], "diagnostics": []}


def symbol(qualified, name, kind, line, end, signature="", test=False):
    return dict(
        qualified=qualified,
        name=name,
        kind=kind,
        line=line,
        end=end,
        signature=signature,
        test=test,
    )


def reference(owner, name, line, targets, rule, kind="calls"):
    return dict(owner=owner, label=name, line=line, targets=targets, rule=rule, kind=kind)


def python_module(path):
    parts = list(PurePosixPath(path).with_suffix("").parts)
    if parts and parts[0] == "src":
        parts.pop(0)
    if parts and parts[-1] == "__init__":
        parts.pop()
    return ".".join(parts)


def python_modules(files):
    """Index repository-relative imports and package roots nested in a monorepo."""
    files = {f for f in files if f.endswith(".py")}
    package_dirs = {PurePosixPath(f).parent for f in files if f.endswith("/__init__.py")}
    modules = defaultdict(set)
    for file in files:
        modules[python_module(file)].add(file)
        path = PurePosixPath(file)
        # A namespace subpackage can lack __init__.py, including in a scoped snapshot.
        top = next((p for p in reversed(path.parents) if p in package_dirs), None)
        if top:
            modules[python_module(path.relative_to(top.parent).as_posix())].add(file)
    return modules


def link(units, contents, *, external_symbols=()):
    nodes, edges, names = [], [], defaultdict(list)
    for file, qualified, sid in external_symbols:
        names[file, qualified].append(sid)
    spans = {}
    modules = python_modules(contents)
    diagnostics = []
    for u in units:
        file = u["file"]
        lines = contents[file].decode("utf-8", "replace").splitlines()
        seen = defaultdict(int)
        syms = [symbol(MODULE, file, "module", 1, max(1, len(lines))), *u["symbols"]]
        route_counts = defaultdict(int)
        for route in u["routes"]:
            route_key = "@api " + route["name"] + " " + fingerprint(route["targets"])[:12]
            route_counts[route_key] += 1
            route["key"] = route_key + " #" + str(route_counts[route_key])
            syms.append(symbol(route["key"], route["name"], "api", route["line"], route["line"]))
        for s in syms:
            key = (s["qualified"], s["kind"], s["signature"])
            seen[key] += 1
            sid = fingerprint([file, *key, seen[key]])[:32]
            start, end = s["line"], s["end"]
            line = s.get("name_line", start) if file.endswith(".java") else start
            snippet = lines[line - 1][:400] if 0 < line <= len(lines) else ""
            body = "\n".join(lines[max(0, start - 1) : end])
            node = {
                **s,
                "line": line,
                "id": sid,
                "file": file,
                "snippet": snippet,
                "body_hash": fingerprint(body),
            }
            if line != start:
                node["span_start"] = start
            nodes.append(node)
            spans[sid] = (start, end)
            if s["kind"] != "overload":
                names[file, s["qualified"]].append(sid)
        diagnostics.extend({"file": file, **d} for d in u["diagnostics"])

    def target_ids(targets):
        ids = set()
        for dest, qualified in targets:
            paths = modules.get(dest[3:], ()) if dest.startswith("py:") else (dest,)
            if len(paths) == 1:
                for path in paths:
                    ids.update(names.get((path, qualified), ()))
        return ids

    # Link after all files have been parsed. Cached units contain only local facts.
    classes = {}
    methods = {}
    factories = {}
    for u in units:
        file = u["file"]
        for cls in u.get("return_classes", ()):
            ids = names[file, cls]
            if len(ids) == 1:
                classes[ids[0]] = (file, cls)
        for method in u.get("return_methods", ()):
            ids = names[file, method]
            owner, _, member = method.rpartition(".")
            masks = u["classes"][owner]["masks"]
            if (
                len(ids) == 1
                and member not in masks
                and not names.get((file, owner + ".__getattribute__"))
            ):
                methods[file, method] = ids[0]
    for u in units:
        for factory, returns in u.get("factory_returns", {}).items():
            ids = names[u["file"], factory]
            types = target_ids(returns)
            if len(ids) == len(types) == 1:
                cls = classes.get(types.pop())
                if cls:
                    factories[ids[0]] = cls

    test_routes = defaultdict(list)
    for u in units:
        for route in u["routes"]:
            if len(route["targets"]) != 1:
                continue
            _, handler = route["targets"][0]
            if u["file"].endswith(".java"):
                scope = ("controller", handler.partition("(")[0].rpartition(".")[0])
            else:
                app = next(
                    (
                        w
                        for w in route.get("support", ())
                        if w["basis"] in ("fastapi_application", "http_application")
                    ),
                    None,
                )
                if app is None:
                    continue
                scope = ("app", app["file"], app["line"])
            test_routes[scope, route["name"]].append((u["file"], route["key"], route["line"]))

    for u in units:
        file = u["file"]
        refs = list(u["references"])
        for site in u.get("test_requests", ()):
            scope = ("app", *site["app"]) if "app" in site else ("controller", site["controller"])
            matches = test_routes.get((scope, site["name"]), ())
            if len(matches) == 1:
                dest, key, decl = matches[0]
                refs.append(
                    {
                        **reference(
                            site["owner"],
                            site["name"],
                            site["line"],
                            [(dest, key)],
                            site["rule"],
                            "tests_api",
                        ),
                        "support": [
                            *site["support"],
                            dict(file=dest, line=decl, basis="server_route"),
                        ],
                    }
                )
        for r in u["routes"]:
            refs.append(
                {
                    **reference(r["key"], r["name"], r["line"], r["targets"], r["rule"], "handles"),
                    "support": r.get("support", []),
                }
            )
        for r in refs:
            owners = names[file, r["owner"]]
            if len(owners) > 1:
                owners = [sid for sid in owners if spans[sid][0] <= r["line"] <= spans[sid][1]]
            if len(owners) != 1:
                continue
            ids = target_ids(r["targets"])
            label = r["label"]
            if r["kind"] == "http_request":
                verb, _, url = label.partition(" ")
                # Route evidence never needs user info, query parameters or fragments.
                url = url.split("?", 1)[0].split("#", 1)[0]
                if (
                    len(url) > 2048
                    or "@" in url.partition("://")[2].partition("/")[0]
                    or any(c.isspace() for c in url)
                ):
                    url = ""
                label = verb + " " + (url or "?")
            rule = r["rule"]
            if call := r.get("factory_call"):
                factory_ids = target_ids(call[0])
                if len(factory_ids) == 1 and (cls := factories.get(factory_ids.pop())):
                    method = methods.get((cls[0], cls[1] + "." + call[1]))
                    if method:
                        ids = {method}
                        rule = "python_annotated_factory_return"
            state = "resolved" if len(ids) == 1 else ("candidate" if ids else "unresolved")
            for dst in sorted(ids) or [None]:
                edges.append(
                    (
                        owners[0],
                        dst,
                        r["kind"],
                        file,
                        r["line"],
                        label,
                        state,
                        rule,
                        json.dumps(r["support"], sort_keys=True) if r.get("support") else "[]",
                    )
                )
    return (
        nodes,
        sorted(set(edges), key=lambda e: tuple("" if x is None else x for x in e)),
        diagnostics,
    )
