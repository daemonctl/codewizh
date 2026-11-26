"""Recognize source-bound ASP.NET registrations, attributes and WebApplicationFactory tests."""


from .compiled import children, field, text
from .model import symbol

VERBS = {"Get", "Post", "Put", "Patch", "Delete", "Head", "Options"}


def nodes(node):
    pending = [node]
    while pending:
        item = pending.pop()
        yield item
        pending.extend(reversed(item.named_children))


def literal(node):
    if node is None or node.type not in ("argument", "attribute_argument"):
        return None
    if len(node.named_children) != 1 or node.named_children[0].type != "string_literal":
        return None
    s = text(node.named_children[0])
    return s[1:-1] if s.startswith('"') and s.endswith('"') and "\\" not in s else None


def attributes(node):
    for group in children(node, "attribute_list"):
        for attr in children(group, "attribute"):
            args = next(iter(children(attr, "attribute_argument_list")), None)
            values = children(args, "attribute_argument")
            yield (
                text(field(attr, "name")),
                literal(values[0]) if len(values) == 1 else ("" if not values else None),
                attr,
            )


def routes(file, root, unit, sdk):
    imports = {
        text(n).removeprefix("using ").rstrip(";").strip()
        for n in root.named_children
        if n.type == "using_directive"
    }
    mvc = "Microsoft.AspNetCore.Mvc" in imports
    builder = sdk or "Microsoft.AspNetCore.Builder" in imports
    names = {(s["name_line"], s["name"]): s for s in unit["symbols"] if "name_line" in s}
    symbols = {}
    for s in unit["symbols"]:
        symbols.setdefault(s["name"], []).append(s)

    def owner(n):
        while n and n.type not in (
            "method_declaration",
            "local_function_statement",
            "class_declaration",
        ):
            n = n.parent
        ident = field(n, "name")
        return names.get((ident.start_point.row + 1, text(ident))) if ident else None

    def emit(verb, path, n, dest, rule):
        if path is not None:
            name = verb.upper() + " /" + path.lstrip("/")
            unit["routes"].append(
                dict(
                    name=name,
                    key=name + " @" + str(n.start_point.row + 1),
                    line=n.start_point.row + 1,
                    targets=[(file, d["qualified"]) for d in dest],
                    rule=rule,
                )
            )

    builders = set()
    apps = {}
    variables = {}
    calls = []
    for n in nodes(root):
        if mvc and n.type == "class_declaration":
            cls = text(field(n, "name"))
            prefixes = [p for a, p, _ in attributes(n) if a in ("Route", "RouteAttribute")]
            for method in children(field(n, "body"), "method_declaration"):
                ident = field(method, "name")
                dest = next(
                    (
                        s
                        for s in symbols.get(text(ident), [])
                        if s["name_line"] == ident.start_point.row + 1
                    ),
                    None,
                )
                if not dest:
                    continue
                for attr, path, a in attributes(method):
                    verb = attr.removeprefix("Http").removesuffix("Attribute")
                    if not attr.startswith("Http") or verb not in VERBS or path is None:
                        continue
                    for prefix in prefixes or [""]:
                        if prefix is None:
                            continue
                        full = (
                            path[2:]
                            if path.startswith("~/")
                            else path
                            if path.startswith("/")
                            else "/".join(x.strip("/") for x in (prefix, path) if x)
                        )
                        emit(
                            verb,
                            full.replace("[controller]", cls.removesuffix("Controller")).replace(
                                "[action]", dest["name"]
                            ),
                            a,
                            [dest],
                            "aspnet_controller",
                        )
        elif n.type == "variable_declarator":
            name = text(field(n, "name"))
            value = n.named_children[-1]
            variables.setdefault(name, []).append((value, owner(n)))
            if builder and value.type == "invocation_expression":
                fn = text(field(value, "function"))
                if fn == "WebApplication.CreateBuilder":
                    builders.add(name)
                elif fn.endswith(".Build") and fn[:-6] in builders:
                    apps[name] = [file, n.start_point.row + 1]
        elif n.type == "invocation_expression":
            calls.append(n)
    sdk_apps = []
    for n in calls:
        fn = field(n, "function")
        if fn is None or fn.type != "member_access_expression":
            continue
        receiver, method = text(field(fn, "expression")), text(field(fn, "name"))
        args = children(field(n, "arguments"), "argument")
        if receiver in apps and len(variables.get(receiver, ())) == 1:
            app = apps[receiver]
            if method == "MapControllers":
                sdk_apps.append(app)
            if (
                method.startswith("Map")
                and (verb := method[3:]) in VERBS
                and len(args) == 2
                and (path := literal(args[0])) is not None
            ):
                value = args[1].named_children[-1]
                dest = symbols.get(text(value), []) if value.type == "identifier" else []
                if value.type == "lambda_expression":
                    label = f"<{method}@{value.start_point.row + 1}:{value.start_point.column + 1}>"
                    dest = [
                        symbol(
                            label,
                            label,
                            "function",
                            value.start_point.row + 1,
                            value.end_point.row + 1,
                        )
                    ]
                    unit["symbols"].extend(dest)
                emit(verb, path, n, dest, "aspnet_minimal")
                unit["routes"][-1]["support"] = [
                    dict(file=app[0], line=app[1], basis="http_application")
                ]
        if (
            method.endswith("Async")
            and method[:-5] in VERBS
            and args
            and (url := literal(args[0]))
            and url.startswith("/")
        ):
            caller = owner(n)
            entries = variables.get(receiver, [])
            if not caller or not caller["test"] or len(entries) != 1 or entries[0][1] != caller:
                continue
            client = entries[0][0]
            if client.type != "invocation_expression" or not (
                fn := text(field(client, "function"))
            ).endswith(".CreateClient"):
                continue
            factories = variables.get(fn[:-13], [])
            if len(factories) != 1 or factories[0][1] != caller:
                continue
            actual = text(field(factories[0][0], "type"))
            if (
                actual == "WebApplicationFactory<Program>"
                and "Microsoft.AspNetCore.Mvc.Testing" in imports
            ):
                unit.setdefault("aspnet_requests", []).append(
                    dict(
                        owner=caller["qualified"],
                        name=method[:-5].upper() + " " + url,
                        line=n.start_point.row + 1,
                        rule="aspnet_factory_client",
                        support=[
                            dict(file=file, line=client.start_point.row + 1, basis="factory_client")
                        ],
                    )
                )
    unit["aspnet_apps"] = [*apps.values()]
    unit["aspnet_controllers"] = sdk_apps


def connect(units):
    apps = [a for u in units for a in u.get("aspnet_apps", [])]
    if len(apps) != 1:
        return
    app = apps[0]
    controllers = any(app in u.get("aspnet_controllers", []) for u in units)
    for u in units:
        if controllers:
            for r in u["routes"]:
                if r["rule"] == "aspnet_controller":
                    r["support"] = [dict(file=app[0], line=app[1], basis="http_application")]
        for site in u.get("aspnet_requests", []):
            u.setdefault("test_requests", []).append({**site, "app": app})
