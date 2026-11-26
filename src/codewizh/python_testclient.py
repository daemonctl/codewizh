"""Source evidence for pytest clients bound to a specific FastAPI application."""

import ast
from collections import defaultdict
from pathlib import PurePosixPath

CLIENT = ("py:fastapi.testclient", "TestClient")
SCOPES = (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef, ast.Lambda)


def statements(node):
    """Walk only the executing function body, excluding nested declarations."""
    for child in ast.iter_child_nodes(node):
        if not isinstance(child, SCOPES):
            yield child
            yield from statements(child)


def collect(parser, tree):
    path = PurePosixPath(parser.file)
    if (
        path.name != "conftest.py"
        and not path.name.startswith("test_")
        and not path.name.endswith("_test.py")
    ):
        return
    fixtures, requests = {}, []
    for fn in tree.body:
        if not isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        if any(
            ("py:pytest", "fixture") in parser.targets(d.func if isinstance(d, ast.Call) else d)
            for d in fn.decorator_list
        ):
            name = fn.name
            for d in fn.decorator_list:
                if isinstance(d, ast.Call):
                    for kw in d.keywords:
                        if (
                            kw.arg == "name"
                            and isinstance(kw.value, ast.Constant)
                            and isinstance(kw.value.value, str)
                        ):
                            name = kw.value.value
            duplicate = name in fixtures
            fixtures[name] = None
            if duplicate or len(fn.body) != 1 or not isinstance(fn.body[0], ast.With):
                continue
            block = fn.body[0]
            if len(block.items) != 1 or len(block.body) != 1:
                continue
            item = block.items[0]
            call = item.context_expr
            value = getattr(block.body[0], "value", None)
            if (
                isinstance(call, ast.Call)
                and CLIENT in parser.targets(call.func)
                and len(call.args) == 1
                and not call.keywords
                and isinstance(item.optional_vars, ast.Name)
                and isinstance(value, ast.Yield)
                and isinstance(value.value, ast.Name)
                and value.value.id == item.optional_vars.id
            ):
                fixtures[name] = [parser.targets(call.args[0]), call.lineno]
        if not fn.name.startswith("test_") or fn.decorator_list:
            continue
        args = {
            a.arg
            for a in (*fn.args.args, *fn.args.kwonlyargs)
            if CLIENT in parser.targets(a.annotation)
        }
        if not args:
            continue
        body = [
            child
            for statement in fn.body
            if not isinstance(statement, SCOPES)
            for child in (statement, *statements(statement))
        ]
        assigned = {
            n.id
            for n in body
            if isinstance(n, ast.Name) and isinstance(n.ctx, (ast.Store, ast.Del))
        }
        assigned.update(
            alias.asname or alias.name.split(".")[0]
            for node in body
            if isinstance(node, (ast.Import, ast.ImportFrom))
            for alias in node.names
        )
        parameters = {
            arg.arg
            for arg in (
                *fn.args.posonlyargs,
                *fn.args.args,
                *fn.args.kwonlyargs,
                fn.args.vararg,
                fn.args.kwarg,
            )
            if arg is not None
        }
        for n in body:
            if not (
                isinstance(n, ast.Call)
                and isinstance(n.func, ast.Attribute)
                and isinstance(n.func.value, ast.Name)
                and n.func.value.id in args - assigned
                and n.args
                and n.func.attr in ("get", "post", "put", "patch", "delete", "head", "options")
            ):
                continue
            url = n.args[0]
            refs = []
            if isinstance(url, ast.Constant) and isinstance(url.value, str):
                suffix = url.value
            elif (
                isinstance(url, ast.JoinedStr)
                and len(url.values) == 2
                and isinstance(url.values[0], ast.FormattedValue)
                and url.values[0].conversion == -1
                and url.values[0].format_spec is None
                and isinstance(url.values[1], ast.Constant)
            ):
                prefix = url.values[0].value
                if any(
                    isinstance(v, ast.Name) and v.id in assigned | parameters
                    for v in ast.walk(prefix)
                ):
                    continue
                refs = parser.targets(prefix)
                if not refs:
                    continue
                suffix = url.values[1].value
            else:
                continue
            if isinstance(suffix, str) and suffix.startswith("/") and not suffix.startswith("//"):
                requests.append(
                    [
                        fn.name,
                        n.func.value.id,
                        n.func.attr.upper(),
                        refs,
                        suffix.partition("?")[0],
                        n.lineno,
                    ]
                )
    if fixtures or requests:
        parser.out["pytest_http"] = {"fixtures": fixtures, "requests": requests}


def competing_routes(units):
    # FastAPI uses registration order. A parameter route can consume a literal URL.
    routes, templates = defaultdict(list), defaultdict(list)
    for unit in units:
        for route in unit["routes"]:
            proof = route.get("support", ())
            app = next((s for s in proof if s["basis"] == "fastapi_application"), None)
            if not app:
                continue
            verb, path = route["name"].split(" ", 1)
            key = (app["file"], app["line"], verb)
            declaration = (unit["file"], proof, route["line"])
            if "{" in path:
                templates[key].append((path, declaration))
            else:
                routes[key, path].append(declaration)
    hidden = set()
    for (key, path), declarations in routes.items():
        for pattern, (file, proof, line) in templates[key]:
            # Prefix and suffix deliberately over-approximate unfamiliar converters.
            if not path.startswith(pattern.partition("{")[0]) or not path.endswith(
                pattern.rpartition("}")[2]
            ):
                continue
            if any((f, chain) != (file, proof) or n >= line for f, chain, n in declarations):
                hidden.add((*key, path))
                break
    return hidden


def bind(units, objects, values, resolve):
    hidden = competing_routes(units)
    units_by_file = {u["file"]: u.get("pytest_http", {}).get("fixtures", {}) for u in units}
    for unit in units:
        file = PurePosixPath(unit["file"])
        data = unit.get("pytest_http", {})
        for owner, fixture, verb, prefix, suffix, line in data.get("requests", ()):
            seen = [file, *(parent / "conftest.py" for parent in file.parents)]
            for source in seen:
                defs = units_by_file.get(str(source), {})
                if fixture not in defs:
                    continue
                binding = defs[fixture]
                if not binding:
                    break
                app = resolve(binding[0], objects)
                if not app or objects[app][0] != "fastapi":
                    break
                path = suffix
                support = [
                    dict(file=str(source), line=binding[1], basis="pytest_testclient_fixture")
                ]
                if prefix:
                    value = resolve(prefix, values)
                    if not value:
                        break
                    default, decl, basis = values[value]
                    path = default + suffix
                    support.append(dict(file=value[0], line=decl, basis=basis))
                if "{" in path or (app[0], objects[app][2], verb, path) in hidden:
                    break
                unit.setdefault("test_requests", []).append(
                    dict(
                        owner=owner,
                        line=line,
                        name=verb + " " + path,
                        app=[app[0], objects[app][2]],
                        rule="pytest_fastapi_testclient",
                        support=support,
                    )
                )
                break
