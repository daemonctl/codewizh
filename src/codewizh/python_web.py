"""Source-declared Flask and FastAPI routes. Never import a target application."""

import ast
from collections import Counter, defaultdict

from . import python_testclient
from .model import python_modules

CONSTRUCTORS = {
    ("py:flask", "Flask"): "flask",
    ("py:flask", "Blueprint"): "blueprint",
    ("py:fastapi", "FastAPI"): "fastapi",
    ("py:fastapi", "APIRouter"): "router",
    ("py:fastapi.routing", "APIRouter"): "router",
}
HTTP = {"get", "post", "put", "patch", "delete", "head", "options", "trace"}


def keyword(call, name):
    return next((k.value for k in call.keywords if k.arg == name), None)


def literal(node):
    return node.value if isinstance(node, ast.Constant) and isinstance(node.value, str) else None


def collect(parser, tree):
    python_testclient.collect(parser, tree)
    file = parser.file
    objects, mounts, routes, values = {}, [], [], {}

    def scan(body, scope, inherited=None, returned=()):
        definitions = [
            (s.target if isinstance(s, ast.AnnAssign) else s.targets[0], s.value)
            for s in body
            if isinstance(s, ast.AnnAssign) or isinstance(s, ast.Assign) and len(s.targets) == 1
        ]
        counts = Counter(n.id for n, _ in definitions if isinstance(n, ast.Name))
        known = dict(inherited or {})
        config_classes = {}
        for s in body:
            if (
                not scope
                and isinstance(s, ast.ClassDef)
                and any(
                    pair
                    in {("py:pydantic_settings", "BaseSettings"), ("py:pydantic", "BaseSettings")}
                    for base in s.bases
                    for pair in parser.targets(base)
                )
            ):
                config_classes[s.name] = {
                    field.target.id: (literal(field.value), field.lineno)
                    for field in s.body
                    if isinstance(field, ast.AnnAssign)
                    and isinstance(field.target, ast.Name)
                    and literal(field.value) is not None
                }
        for n, v in definitions:
            if not isinstance(n, ast.Name) or counts[n.id] != 1:
                continue
            if not scope and literal(v) is not None:
                values[n.id] = [literal(v), n.lineno, "source_literal"]
            if not isinstance(v, ast.Call):
                continue
            if not scope and isinstance(v.func, ast.Name) and not v.args and not v.keywords:
                for attr, (value, line) in config_classes.get(v.func.id, {}).items():
                    values[n.id + "." + attr] = [
                        value,
                        line,
                        "configuration_default_runtime_override_possible",
                    ]
            kind = next(
                (CONSTRUCTORS[t] for t in parser.targets(v.func) if t in CONSTRUCTORS), None
            )
            if not kind or (scope and n.id not in returned):
                continue
            field = "url_prefix" if kind == "blueprint" else "prefix"
            arg = keyword(v, field)
            prefix = "" if arg is None else literal(arg)
            key = scope + n.id
            known[n.id] = key
            objects[key] = [kind, prefix, n.lineno]

        if scope and not any(
            key.startswith(scope) and objects[key][0] in {"flask", "fastapi"}
            for key in known.values()
        ):
            return

        def targets(expr):
            if isinstance(expr, ast.Name) and expr.id in known:
                return [(file, known[expr.id])]
            return parser.targets(expr)

        for s in body:
            if isinstance(s, (ast.FunctionDef, ast.AsyncFunctionDef)):
                for d in s.decorator_list:
                    if not isinstance(d, ast.Call) or not isinstance(d.func, ast.Attribute):
                        continue
                    action = d.func.attr
                    if action not in HTTP | {"route", "api_route"}:
                        continue
                    path = literal(
                        d.args[0] if d.args else keyword(d, "path") or keyword(d, "rule")
                    )
                    if path is None:
                        continue
                    verbs = [action.upper()]
                    if action in {"route", "api_route"}:
                        methods = keyword(d, "methods")
                        if methods is None:
                            verbs = ["GET"]
                        elif isinstance(methods, (ast.Tuple, ast.Set, ast.List)) and all(
                            literal(el) and literal(el).lower() in HTTP for el in methods.elts
                        ):
                            verbs = [literal(el).upper() for el in methods.elts]
                        else:
                            continue
                    routes.append(
                        [targets(d.func.value), action, path, verbs, scope + s.name, d.lineno]
                    )
                if not scope and not s.decorator_list:
                    returns = {
                        r.value.id
                        for r in s.body
                        if isinstance(r, ast.Return) and isinstance(r.value, ast.Name)
                    }
                    if returns:
                        local = parser.bindings(s, s.name + ".")
                        scan(
                            s.body,
                            s.name + ".",
                            {k: v for k, v in known.items() if k not in local},
                            returns,
                        )
                continue
            call = s.value if isinstance(s, ast.Expr) else None
            if not isinstance(call, ast.Call) or not isinstance(call.func, ast.Attribute):
                continue
            mode = call.func.attr
            if mode not in {"include_router", "register_blueprint"}:
                continue
            child = (
                call.args[0]
                if call.args
                else keyword(call, "router" if mode == "include_router" else "blueprint")
            )
            arg = keyword(call, "prefix" if mode == "include_router" else "url_prefix")
            refs = targets(arg) if arg is not None else []
            if isinstance(arg, ast.Name) and arg.id in values:
                refs = [(file, arg.id)]
            mounts.append(
                [
                    targets(call.func.value),
                    targets(child),
                    mode,
                    literal(arg),
                    refs,
                    arg is None,
                    call.lineno,
                ]
            )

    scan(tree.body, "")
    if objects or mounts or routes or values:
        parser.out["web"] = dict(objects=objects, mounts=mounts, routes=routes, values=values)


def expand(units):
    by_file = {u["file"]: u for u in units}
    modules = python_modules(by_file)
    objects, values, parents = {}, {}, defaultdict(list)
    for file, u in by_file.items():
        for key, value in u.get("web", {}).get("objects", {}).items():
            objects[file, key] = value
        for key, value in u.get("web", {}).get("values", {}).items():
            values[file, key] = value

    def resolve(refs, table):
        matches = set()
        for dest, symbol in refs:
            files = modules.get(dest[3:], ()) if dest.startswith("py:") else (dest,)
            if len(files) == 1:
                matches.update((f, symbol) for f in files if (f, symbol) in table)
        return next(iter(matches)) if len(matches) == 1 else None

    def witness(file, line, basis):
        return {"file": file, "line": line, "basis": basis}

    for file, u in by_file.items():
        for owner, child, mode, prefix, refs, missing, line in u.get("web", {}).get("mounts", ()):
            src, dst = resolve(owner, objects), resolve(child, objects)
            if not src or not dst:
                continue
            fast = mode == "include_router"
            if objects[dst][0] != ("router" if fast else "blueprint") or objects[src][0] not in (
                ("fastapi", "router") if fast else ("flask", "blueprint")
            ):
                continue
            proof = [witness(file, line, mode)]
            if missing:
                prefix = "" if fast else objects[dst][1]
            elif prefix is None:
                key = resolve(refs, values)
                if key:
                    prefix, decl, basis = values[key]
                    proof.append(witness(key[0], decl, basis))
            if fast and prefix is not None:
                own = objects[dst][1]
                prefix = None if own is None else prefix.rstrip("/") + own
            parents[dst].append((src, prefix, proof))

    def chains(key, seen):
        if key in seen or len(seen) >= 16:
            return
        kind, _, line = objects[key]
        if kind in {"flask", "fastapi"}:
            yield "", [witness(key[0], line, kind + "_application")]
            return
        count = 0
        for parent, prefix, evidence in parents[key]:
            if prefix is None:
                continue
            for outer, proof in chains(parent, seen | {key}):
                yield outer.rstrip("/") + prefix, proof + evidence
                count += 1
                if count >= 64:
                    return

    for file, u in by_file.items():
        for refs, action, path, verbs, handler, line in u.get("web", {}).get("routes", ()):
            obj = resolve(refs, objects)
            if not obj:
                continue
            kind = objects[obj][0]
            if (
                action == "route"
                and kind not in {"flask", "blueprint"}
                or (action == "api_route" and kind not in {"fastapi", "router"})
            ):
                continue
            paths = list(chains(obj, set()))
            if not paths:
                u["diagnostics"].append({"line": line, "reason": "python_web_mount_unresolved"})
            for prefix, proof in paths:
                for verb in verbs:
                    name = verb + " " + (prefix.rstrip("/") + path or "/")
                    u["routes"].append(
                        dict(
                            name=name,
                            line=line,
                            targets=[(file, handler)],
                            support=proof,
                            rule=kind + "_route",
                        )
                    )

    python_testclient.bind(units, objects, values, resolve)
