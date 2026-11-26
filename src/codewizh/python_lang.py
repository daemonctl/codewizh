import ast
import io
import keyword
import tokenize
from pathlib import PurePosixPath

from . import python_inheritance, python_web
from .model import MODULE, python_module, reference, symbol, unit

FUNCTIONS = (ast.FunctionDef, ast.AsyncFunctionDef)
SCOPES = (*FUNCTIONS, ast.ClassDef, ast.Lambda)
VERBS = ("get", "post", "put", "patch", "delete", "head", "options")


def dotted(node):
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        root = dotted(node.value)
        return root + "." + node.attr if root else ""
    return ""


class Parser:
    def __init__(self, file):
        self.file = file
        self.out = unit(file)
        module = python_module(file)
        self.package = module if file.endswith("/__init__.py") else module.rpartition(".")[0]
        self.scopes = []
        self.owner = MODULE
        self.class_scope = None
        self.method_class = None
        self.routers = {}
        self.router_mounts = {}

    def import_from(self, node):
        base = node.module or ""
        if node.level:
            parts = self.package.split(".") if self.package else []
            if node.level > len(parts) + 1:
                return ""
            base = ".".join([*parts[: len(parts) + 1 - node.level], *([base] if base else [])])
        return base

    def bindings(self, node, prefix):
        table = {}

        def bind(key, target):
            if key in table and table[key] != target:
                table[key] = None
            else:
                table[key] = target

        def scan(item):
            if isinstance(item, (*FUNCTIONS, ast.ClassDef)):
                bind(item.name, (self.file, prefix + item.name))
                return
            if isinstance(item, ast.Lambda):
                return
            if isinstance(item, ast.ImportFrom):
                base = self.import_from(item)
                for a in item.names:
                    bind(a.asname or a.name, ("py:" + base, a.name))
            elif isinstance(item, ast.Import):
                for a in item.names:
                    key = a.asname or a.name.split(".")[0]
                    bind(key, ("py:" + (a.name if a.asname else key), ""))
            elif isinstance(item, (ast.ExceptHandler, ast.MatchAs, ast.MatchStar)) and item.name:
                bind(item.name, None)
            elif isinstance(item, ast.MatchMapping) and item.rest:
                bind(item.rest, None)
            elif isinstance(item, ast.Name):
                if isinstance(item.ctx, (ast.Store, ast.Del)):
                    bind(item.id, None)
                return
            elif isinstance(item, ast.Constant) or not item._fields:
                return
            for c in ast.iter_child_nodes(item):
                scan(c)

        if isinstance(node, FUNCTIONS):
            for arg in (
                *node.args.posonlyargs,
                *node.args.args,
                *node.args.kwonlyargs,
                node.args.vararg,
                node.args.kwarg,
            ):
                if arg:
                    bind(arg.arg, None)
        for item in node.body:
            scan(item)
        return table

    def targets(self, expr):
        return self.named_targets(dotted(expr))

    def named_targets(self, name):
        if not name:
            return []
        first, _, suffix = name.partition(".")
        for table in reversed(self.scopes):
            if first not in table:
                continue
            val = table[first]
            if val is None:
                return []
            dest, root = val
            qual = ".".join(s for s in (root, suffix) if s)
            targets = [(dest, qual)]
            if dest.startswith("py:") and "." in qual:
                parent, _, leaf = qual.rpartition(".")
                targets.append((dest + ("." if dest != "py:" else "") + parent, leaf))
            return targets
        return []

    def discover_routers(self, tree):
        for statement in tree.body:
            if (
                not isinstance(statement, ast.Assign)
                or len(statement.targets) != 1
                or not isinstance(statement.targets[0], ast.Name)
            ):
                continue
            key = statement.targets[0].id
            if key in self.routers:
                self.routers[key] = None
                continue
            if isinstance(statement.value, ast.Call) and any(
                dest == "py:rest_framework.routers" and name in ("DefaultRouter", "SimpleRouter")
                for dest, name in self.targets(statement.value.func)
            ):
                self.routers[key] = []
        for statement in tree.body:
            call = statement.value if isinstance(statement, ast.Expr) else None
            if (
                not isinstance(call, ast.Call)
                or not isinstance(call.func, ast.Attribute)
                or call.func.attr != "register"
            ):
                continue
            key = dotted(call.func.value)
            if self.routers.get(key) is None or len(call.args) < 2:
                continue
            prefix, view = call.args[:2]
            if isinstance(prefix, ast.Constant) and isinstance(prefix.value, str):
                self.routers[key].append((prefix.value.strip("/"), self.targets(view), call.lineno))

    def route(self, node, targets):
        if not any(
            t in (("py:django.urls", "path"), ("py:django.urls", "re_path")) for t in targets
        ):
            return
        if (
            len(node.args) < 2
            or not isinstance(node.args[0], ast.Constant)
            or not isinstance(node.args[0].value, str)
        ):
            return
        view = node.args[1]
        path = "/" + node.args[0].value.lstrip("/")
        if isinstance(view, ast.Call) and any(
            t == ("py:django.urls", "include") for t in self.targets(view.func)
        ):
            if (
                view.args
                and isinstance(view.args[0], ast.Constant)
                and isinstance(view.args[0].value, str)
            ):
                self.out.setdefault("mounts", []).append([path, view.args[0].value])
            elif (
                view.args
                and isinstance(view.args[0], ast.Attribute)
                and view.args[0].attr == "urls"
            ):
                for prefix, handlers, line in self.routers.get(dotted(view.args[0].value)) or ():
                    base = path.rstrip("/") + "/" + prefix + "/"
                    for suffix, actions in (
                        ("", {"get": "list", "post": "create"}),
                        (
                            "{pk}/",
                            {
                                "get": "retrieve",
                                "put": "update",
                                "patch": "partial_update",
                                "delete": "destroy",
                            },
                        ),
                    ):
                        self.out.setdefault("view_routes", []).append(
                            dict(path=base + suffix, line=line, handlers=handlers, actions=actions)
                        )
            return
        if (
            isinstance(view, ast.Call)
            and isinstance(view.func, ast.Attribute)
            and view.func.attr == "as_view"
        ):
            handlers = self.targets(view.func.value)
            actions = {}
            if view.args and isinstance(view.args[0], ast.Dict):
                actions = {
                    k.value: v.value
                    for k, v in zip(view.args[0].keys, view.args[0].values, strict=True)
                    if isinstance(k, ast.Constant)
                    and isinstance(v, ast.Constant)
                    and k.value in VERBS
                    and isinstance(v.value, str)
                }
            self.out.setdefault("view_routes", []).append(
                dict(
                    path=path,
                    line=node.lineno,
                    handlers=handlers,
                    actions=actions or {v: v for v in VERBS},
                )
            )
            return
        handlers = self.targets(view)
        self.out["routes"].append(
            dict(
                key=f"url {path} {node.lineno}",
                name=path,
                line=node.lineno,
                targets=handlers,
                rule="django.urls.path",
            )
        )

    def visit(self, node):
        if isinstance(node, (ast.Name, ast.Constant)) or not node._fields:
            return
        if isinstance(node, (ast.Yield, ast.YieldFrom)):
            self.out.get("factory_returns", {}).pop(self.owner, None)
        if isinstance(node, (*FUNCTIONS, ast.ClassDef)):
            parent = "" if self.owner == MODULE else self.owner + "."
            owner = parent + node.name
            is_class = isinstance(node, ast.ClassDef)
            kind = (
                "class"
                if is_class
                else ("method" if self.owner == self.class_scope else "function")
            )
            if is_class:
                python_inheritance.declaration(self, node, owner)
            if not is_class and any(
                module in {"py:typing", "py:typing_extensions"} and member == "overload"
                for decorator in node.decorator_list
                for module, member in self.targets(decorator)
            ):
                kind = "overload"
            signature = "" if is_class else ast.unparse(node.args)
            is_test = (
                not is_class
                and node.name.startswith("test")
                and (
                    PurePosixPath(self.file).name.startswith("test")
                    or "tests" in PurePosixPath(self.file).parts
                )
            )
            self.out["symbols"].append(
                symbol(owner, node.name, kind, node.lineno, node.end_lineno, signature, is_test)
            )
            stable = self.scopes[-1].get(node.name) == (self.file, owner)
            if stable and self.owner == MODULE and is_class and not node.decorator_list:
                self.out.setdefault("return_classes", []).append(owner)
            if stable and kind == "method" and not node.decorator_list:
                self.out.setdefault("return_methods", []).append(owner)
            if (
                stable
                and self.owner == MODULE
                and isinstance(node, ast.FunctionDef)
                and not node.decorator_list
            ):
                annotation = node.returns
                if isinstance(annotation, ast.Constant) and isinstance(annotation.value, str):
                    name = annotation.value
                    targets = (
                        self.named_targets(name)
                        if all(
                            part.isidentifier() and not keyword.iskeyword(part)
                            for part in name.split(".")
                        )
                        else []
                    )
                else:
                    targets = self.targets(annotation)
                if targets:
                    self.out.setdefault("factory_returns", {})[owner] = targets
            if not is_class:
                for deco in node.decorator_list:
                    if isinstance(deco, ast.Call) and (
                        "py:rest_framework.decorators",
                        "api_view",
                    ) in self.targets(deco.func):
                        if deco.args and isinstance(deco.args[0], (ast.Tuple, ast.List)):
                            verbs = [
                                v.value.upper()
                                for v in deco.args[0].elts
                                if isinstance(v, ast.Constant)
                                and isinstance(v.value, str)
                                and v.value.lower() in VERBS
                            ]
                            self.out.setdefault("verbs", {})[owner] = verbs
            old_owner, old_class, old_method = self.owner, self.class_scope, self.method_class
            self.method_class = None
            table = self.bindings(node, owner + ".")
            if kind == "method" and not any(
                dotted(deco) in ("staticmethod", "builtins.staticmethod")
                for deco in node.decorator_list
            ):
                positional = node.args.posonlyargs or node.args.args
                arg = positional[0].arg if positional else None
                if arg in ("self", "cls") and not any(
                    isinstance(n, ast.Name)
                    and n.id == arg
                    and isinstance(n.ctx, (ast.Store, ast.Del))
                    for stmt in node.body
                    for n in ast.walk(stmt)
                ):
                    table[arg] = (self.file, self.class_scope)
                    self.method_class = self.class_scope
            self.owner = owner
            self.class_scope = owner if is_class else None
            # Class namespaces do not enclose the bodies of Python methods.
            outer = self.scopes
            self.scopes = (outer[:-1] if kind == "method" else outer) + [table]
            for child in node.body:
                self.visit(child)
            self.scopes = outer
            self.owner, self.class_scope, self.method_class = old_owner, old_class, old_method
            return
        if isinstance(node, ast.Lambda):
            return
        if isinstance(node, ast.Call):
            lexical = self.targets(node.func)
            if lexical:
                self.route(node, lexical)
                for module, member in lexical:
                    if module in ("py:requests", "py:httpx") and member in (
                        "get",
                        "post",
                        "put",
                        "patch",
                        "delete",
                        "head",
                        "options",
                    ):
                        url = (
                            node.args[0]
                            if node.args
                            else next((kw.value for kw in node.keywords if kw.arg == "url"), None)
                        )
                        literal = (
                            url.value
                            if isinstance(url, ast.Constant) and isinstance(url.value, str)
                            else "?"
                        )
                        if isinstance(url, ast.JoinedStr) and all(
                            isinstance(v, ast.Constant)
                            or isinstance(v, ast.FormattedValue)
                            and isinstance(v.value, ast.Name)
                            and not v.format_spec
                            and v.conversion == -1
                            for v in url.values
                        ):
                            literal = "".join(
                                v.value if isinstance(v, ast.Constant) else "{" + v.value.id + "}"
                                for v in url.values
                            )
                        self.out["references"].append(
                            reference(
                                self.owner,
                                member.upper() + " " + literal,
                                node.lineno,
                                [],
                                "python_http_client",
                                "http_request",
                            )
                        )
                        break
            name = dotted(node.func) or "<dynamic>"
            ref = reference(self.owner, name, node.lineno, lexical, "python_lexical_binding")
            if isinstance(node.func, ast.Attribute) and isinstance(node.func.value, ast.Call):
                factories = self.targets(node.func.value.func)
                if factories:
                    ref["factory_call"] = [factories, node.func.attr]
                    ref["label"] = node.func.attr
            if self.method_class and isinstance(node.func, ast.Attribute):
                recv = node.func.value
                local = self.targets(recv) == [(self.file, self.method_class)]
                use_super = (
                    isinstance(recv, ast.Call)
                    and isinstance(recv.func, ast.Name)
                    and recv.func.id == "super"
                    and not recv.args
                    and not recv.keywords
                    and not any("super" in table for table in self.scopes)
                )
                if local or use_super:
                    ref["python_dispatch"] = [self.method_class, node.func.attr, use_super]
            self.out["references"].append(ref)
        for child in ast.iter_child_nodes(node):
            self.visit(child)


def parse(file, raw):
    parser = Parser(file)
    try:
        encoding, _ = tokenize.detect_encoding(io.BytesIO(raw).readline)
        tree = ast.parse(raw.decode(encoding), filename=file)
    except (UnicodeError, SyntaxError, LookupError, ValueError, RecursionError) as error:
        parser.out["diagnostics"].append(
            {"line": getattr(error, "lineno", None) or 1, "reason": "python_parse_failed"}
        )
        return parser.out
    parser.scopes.append(parser.bindings(tree, ""))
    parser.discover_routers(tree)
    python_web.collect(parser, tree)
    for node in tree.body:
        parser.visit(node)
    return parser.out


def expand_routes(units):
    by_module = {python_module(u["file"]): u for u in units}
    by_file = {u["file"]: u for u in units}
    parents = {}
    for owner, u in by_module.items():
        for prefix, child in u.get("mounts", ()):
            parents.setdefault(child, []).append((owner, prefix))

    def prefixes(module, visited):
        if module in visited or len(visited) > 12:
            return []
        if module not in parents:
            return [""]
        return [
            outer.rstrip("/") + "/" + prefix.strip("/")
            for parent, prefix in parents[module]
            for outer in prefixes(parent, visited | {module})
        ][:64]

    def bindings(targets):
        for dst, name in targets:
            dest = by_module.get(dst[3:]) if dst.startswith("py:") else by_file.get(dst)
            if dest:
                yield dest, name

    for module, u in by_module.items():
        for view in u.get("view_routes", ()):
            for dest, cls in bindings(view["handlers"]):
                names = {s["qualified"] for s in dest["symbols"]}
                for verb, action in view["actions"].items():
                    target = f"{cls}.{action}"
                    if target in names:
                        u["routes"].append(
                            dict(
                                key=verb + " " + view["path"],
                                name=view["path"],
                                verb=verb.upper(),
                                targets=[(dest["file"], target)],
                                line=view["line"],
                                rule="django_view_dispatch",
                            )
                        )
        routes = []
        for r in u["routes"]:
            verbs = [r.get("verb", "ANY")]
            for dest, name in bindings(r["targets"]):
                verbs = dest.get("verbs", {}).get(name, verbs)
            for prefix in prefixes(module, set()):
                for verb in verbs:
                    name = verb + " " + prefix.rstrip("/") + r["name"]
                    routes.append({**r, "name": name, "key": name + " @" + r["key"]})
        u["routes"] = routes
    python_inheritance.expand(units)
    python_web.expand(units)
