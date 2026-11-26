"""Source-only Tree-sitter adapters. Resolve a call only within a visible lexical scope."""

import importlib
import json
import posixpath
import re
import shlex
from collections import defaultdict
from pathlib import PurePosixPath

from .model import reference, symbol, unit

GRAMMARS = {"csharp": "c_sharp", "kotlin": "kotlin", "rust": "rust", "c": "c", "cpp": "cpp"}
TYPES = {
    "class_declaration",
    "interface_declaration",
    "struct_declaration",
    "record_declaration",
    "enum_declaration",
    "object_declaration",
    "struct_item",
    "enum_item",
    "trait_item",
    "class_specifier",
    "struct_specifier",
    "enum_specifier",
    "type_item",
}
FUNCTIONS = {
    "function_definition",
    "function_item",
    "function_declaration",
    "method_declaration",
    "constructor_declaration",
    "local_function_statement",
}
SCOPES = {"namespace_definition", "namespace_declaration", "mod_item"}
CALLS = {"call_expression", "invocation_expression"}
IDENT = re.compile(r"^(?:[\w]+(?:\.|::|->))*[\w]+$", re.UNICODE)


def field(node, key):
    return node.child_by_field_name(key) if node is not None else None


def text(node):
    return node.text.decode("utf-8", "replace") if node is not None else ""


def children(node, *kinds):
    return [n for n in node.named_children if n.type in kinds] if node is not None else []


def parser(family):
    from tree_sitter import Language, Parser

    grammar = importlib.import_module("tree_sitter_" + GRAMMARS[family])
    return Parser(Language(grammar.language()))


def compile_includes(contents):
    """Interpret only relative -I/-iquote search paths, never execute compiler commands."""
    paths = defaultdict(list)
    for file, raw in contents.items():
        if PurePosixPath(file).name != "compile_commands.json":
            continue
        try:
            entries = json.loads(raw)
        except (ValueError, UnicodeError):
            continue
        if not isinstance(entries, list):
            continue
        for entry in entries:
            if not isinstance(entry, dict):
                continue
            directory, src = entry.get("directory", "."), entry.get("file")
            if not isinstance(src, str) or not isinstance(directory, str):
                continue
            directory = posixpath.join(posixpath.dirname(file), directory)
            src_path = posixpath.normpath(posixpath.join(directory, src))
            base = ""
            if posixpath.isabs(src_path):
                candidates = [p for p in contents if src_path.endswith("/" + p)]
                if len(candidates) != 1:
                    continue
                base = src_path[: -len(candidates[0])]
                src_path = candidates[0]
            try:
                args = entry.get("arguments")
                if args is None:
                    args = shlex.split(entry.get("command", ""))
            except (TypeError, ValueError, AttributeError):
                continue
            if not isinstance(args, list) or not all(isinstance(a, str) for a in args):
                continue
            args = iter(args)
            for arg in args:
                prefix = next((p for p in ("-iquote", "-I") if arg.startswith(p)), None)
                if prefix:
                    inc = arg[len(prefix) :] or next(args, "")
                    dest = posixpath.normpath(posixpath.join(directory, inc))
                    if base and dest.startswith(base):
                        dest = dest[len(base) :]
                    if inc and dest != ".." and not dest.startswith(("/", "../")):
                        paths[src_path].append(dest)
    return paths


def test_marker(node, family):
    if family == "rust":
        attr = node.prev_named_sibling
        while attr is not None and attr.type in ("attribute_item", "line_comment", "block_comment"):
            if attr.type == "attribute_item" and re.fullmatch(
                r"#\[\s*(?:(?:tokio|async_std)::)?test\s*\]", text(attr)
            ):
                return True
            attr = attr.prev_named_sibling
    elif family == "csharp":
        return any(
            text(field(attr, "name")).rsplit(".", 1)[-1].removesuffix("Attribute")
            in ("Fact", "Theory", "Test", "TestCase", "TestMethod")
            for group in children(node, "attribute_list")
            for attr in children(group, "attribute")
        )
    elif family == "kotlin":
        return any(
            re.match(r"@(?:[\w.]+\.)?Test(?:\(|$)", text(a))
            for mods in children(node, "modifiers")
            for a in children(mods, "annotation")
        )
    return False


def extract(file, root, family):
    result = unit(file)
    declarations, sites, imports, includes, bindings = [], [], {}, [], set()
    prototypes = set()
    prefix = ""
    if family == "rust":
        parts = PurePosixPath(file).with_suffix("").parts
        start = max((i + 1 for i, p in enumerate(parts) if p == "src"), default=0)
        prefix = ".".join(parts[start:-1] if parts[-1] in ("mod", "lib", "main") else parts[start:])
    for n in root.named_children:
        if n.type in ("file_scoped_namespace_declaration", "package_header"):
            prefix = text(field(n, "name") or n.named_children[-1])
        if n.type in ("import", "use_declaration"):
            name = text(field(n, "argument") or n.named_children[0]).replace("::", ".")
            name = name.removeprefix("crate.")
            if family == "rust" and name.startswith("super."):
                name = ".".join(filter(None, (prefix.rpartition(".")[0], name[6:])))
            if IDENT.fullmatch(name):
                imports[name.rsplit(".", 1)[-1]] = name

    def visit(n, scope, owner, conditional):
        kind = n.type
        if kind.startswith("preproc_if"):
            guard = text(field(n, "name"))
            header_guard = (
                kind == "preproc_ifdef"
                and text(n).lstrip().startswith("#ifndef")
                and guard
                and any(text(field(d, "name")) == guard for d in children(n, "preproc_def"))
            )
            if not header_guard:
                conditional = True
                result["diagnostics"].append(
                    dict(line=n.start_point.row + 1, reason="conditional_compilation")
                )
        if kind == "preproc_include":
            name = text(field(n, "path"))
            if name.startswith(('"', "<")) and name.endswith(('"', ">")):
                includes.append((name[1:-1], name[0] == '"'))
        if kind in (
            "parameter",
            "parameter_declaration",
            "variable_declarator",
            "let_declaration",
            "variable_declaration",
            "init_declarator",
            "local_function_statement",
        ):
            ident = field(n, "name") or field(n, "pattern") or field(n, "declarator")
            if ident is None and kind in ("parameter", "variable_declaration") and n.named_children:
                ident = n.named_children[0]
            if ident is not None:
                bindings.add((owner, text(ident)))
        if kind == "declaration" and not owner and not conditional:
            decl = field(n, "declarator")
            while decl is not None and decl.type in ("pointer_declarator", "reference_declarator"):
                decl = field(decl, "declarator")
            if decl and decl.type == "function_declarator":
                ident = field(decl, "declarator")
                if ident and ident.type in ("identifier", "qualified_identifier"):
                    params = field(decl, "parameters")
                    count = len(children(params, "parameter_declaration"))
                    if text(params) == "(void)":
                        count = 0
                    prototypes.add(
                        (".".join(filter(None, (scope, text(ident).replace("::", ".")))), count)
                    )
        if kind in SCOPES:
            scope = ".".join(filter(None, (scope, text(field(n, "name")))))
        if kind == "impl_item":
            scope = ".".join(filter(None, (scope, text(field(n, "type")))))
        if (
            family == "cpp"
            and kind == "function_declarator"
            and n.parent.type == "ERROR"
            and not owner
        ):
            # Attribute macros may confuse the surrounding class grammar. Recover only
            # a separately parseable declaration immediately followed by a body.
            raw = root.text
            start = raw.rfind(b"\n", 0, n.start_byte) + 1
            if raw[n.end_byte :].lstrip().startswith(b"{"):
                fragment = raw[start : n.end_byte] + b" {}"
                parsed = parser("cpp").parse(fragment).root_node
                defs = children(parsed, "function_definition")
                ident = field(n, "declarator")
                if (
                    not parsed.has_error
                    and len(defs) == 1
                    and ident is not None
                    and ident.type in ("field_identifier", "identifier")
                ):
                    simple = text(ident)
                    qual = ".".join(filter(None, (scope, simple)))
                    result["symbols"].append(
                        symbol(
                            qual,
                            simple,
                            "declaration",
                            ident.start_point.row + 1,
                            n.end_point.row + 1,
                        )
                    )
                    result["diagnostics"].append(
                        dict(
                            line=ident.start_point.row + 1,
                            reason="macro_declaration_body_unresolved",
                        )
                    )
        if kind in TYPES | FUNCTIONS:
            ident, params = field(n, "name"), field(n, "parameters")
            decl = field(n, "declarator")
            while decl is not None and decl.type != "function_declarator":
                decl = field(decl, "declarator")
            if decl is not None:
                ident, params = field(decl, "declarator"), field(decl, "parameters")
            if kind == "function_declaration":
                params = next(iter(children(n, "function_value_parameters")), None)
            if ident is not None:
                name = text(ident).replace("::", ".")
                qual = ".".join(filter(None, (scope, name)))
                sig = []
                if params is not None:
                    for p in params.named_children:
                        if p.type in ("self_parameter", "comment"):
                            continue
                        typ = field(p, "type")
                        if family == "kotlin" and typ is None and len(p.named_children) > 1:
                            typ = p.named_children[1]
                        sig.append(text(typ) or text(p))
                if sig == ["void"]:
                    sig = []
                callable_ = kind in FUNCTIONS
                q = qual + "(" + ",".join(sig) + ")" if callable_ else qual
                test = callable_ and test_marker(n, family)
                simple = name.rsplit(".", 1)[-1]
                result["symbols"].append(
                    symbol(
                        q,
                        simple,
                        "function" if callable_ else "class",
                        n.start_point.row + 1,
                        n.end_point.row + 1,
                        ",".join(sig),
                        test,
                    )
                )
                result["symbols"][-1]["name_line"] = ident.start_point.row + 1
                if callable_:
                    declarations.append((qual, len(sig), file, q, conditional))
                    owner = q
                    scope = qual.rpartition(".")[0]
                else:
                    scope = qual
        if kind in CALLS and owner and n.named_children:
            fn = field(n, "function") or n.named_children[0]
            args = field(n, "arguments") or next(iter(children(n, "value_arguments")), None)
            label = text(fn)
            if args is not None:
                arguments = [text(a) for a in args.named_children if "comment" not in a.type]
                sites.append((owner, scope, label, arguments, n.start_point.row + 1))
        return scope, owner, conditional

    if root.has_error:
        result["diagnostics"].append(dict(line=1, reason="syntax_error"))
    pending = [(root, prefix, None, False)]
    while pending:
        n, scope, owner, conditional = pending.pop()
        state = visit(n, scope, owner, conditional)
        pending.extend((child, *state) for child in reversed(n.named_children))
    return result, declarations, sites, imports, includes, bindings, prototypes


def literal_types(arguments, qualified, family):
    names = {
        "kotlin": ("Int", "String", "Boolean"),
        "csharp": ("int", "string", "bool"),
        "java": ("int", "String", "boolean"),
        "cpp": ("int", "", "bool"),
    }[family]
    actual = []
    for arg in arguments:
        if re.fullmatch(r"[0-9]+", arg):
            actual.append(names[0])
        elif re.fullmatch(r'"[^"\\]*"', arg) and names[1]:
            actual.append(names[1])
        elif arg in ("true", "false"):
            actual.append(names[2])
        else:
            return False
    return qualified.endswith("(" + ",".join(actual) + ")")


def link_jvm(units):
    methods = defaultdict(list)
    for u in units:
        if u["file"].endswith(".java"):
            for s in u["symbols"]:
                if s.get("jvm_static"):
                    methods[s["qualified"].partition("(")[0]].append((u["file"], s))
    for u in units:
        if not u["file"].endswith((".kt", ".kts")):
            continue
        for ref in u["references"]:
            if "jvm_target" in ref:
                name, args = ref["jvm_target"]
                candidates = [
                    (path, s["qualified"])
                    for path, s in methods[name]
                    if s["jvm_arity"] == len(args)
                ]
                if len(candidates) > 1:
                    typed = [d for d in candidates if literal_types(args, d[1], "java")]
                    if len(typed) == 1:
                        candidates = typed
                ref.update(targets=candidates, rule="kotlin_java_static_import")


def parse(family, files, contents):
    from .sources import language

    adapters = {}
    lookup = defaultdict(list)
    data = {}
    cc = family in ("c", "cpp", "cc")
    search = compile_includes(contents) if cc else {}
    owners = {}
    for file in files:
        actual = language(file)
        if not (actual in ("c", "cpp") if cc else actual == family):
            continue
        if file.endswith(".h") and re.search(
            rb"\b(namespace|class|template)\s+[\w<]", contents[file]
        ):
            actual = "cpp"
        if actual not in adapters:
            adapters[actual] = parser(actual)
        root = adapters[actual].parse(contents[file]).root_node
        data[file] = extract(file, root, actual)
        if family in ("rust", "csharp"):
            manifest = "Cargo.toml" if family == "rust" else ".csproj"
            owner = max(
                (
                    str(PurePosixPath(p).parent)
                    for p in files
                    if p.endswith(manifest)
                    and PurePosixPath(file).is_relative_to(PurePosixPath(p).parent)
                ),
                key=len,
                default="",
            )
            owners[file] = owner
        if family == "csharp":
            from .aspnet import routes

            sdk = any(
                p.endswith(".csproj")
                and PurePosixPath(file).is_relative_to(PurePosixPath(p).parent)
                and b"Microsoft.NET.Sdk.Web" in contents[p]
                for p in files
            )
            routes(file, root, data[file][0], sdk)
        for name, count, path, qualified, conditional in data[file][1]:
            lookup[name, count].append((path, qualified, conditional))

    def include_graph():
        edges = defaultdict(set)
        for f, entry in data.items():
            for header, quoted in entry[4]:
                for base in ([posixpath.dirname(f)] if quoted else []) + list(search.get(f, [])):
                    path = posixpath.normpath(posixpath.join(base, header))
                    if path in data:
                        edges[f].add(path)
                        break
        visibility = {}
        for f in data:
            seen, stack = {f}, [f]
            while stack:
                for dest in edges[stack.pop()] - seen:
                    seen.add(dest)
                    stack.append(dest)
            visibility[f] = seen
        return visibility

    visibility = include_graph() if cc else {}
    for file, (result, _, sites, imports, _headers, bindings, _) in data.items():
        visible = visibility.get(file, {file})
        for owner, scope, label, arguments, line in sites:
            count = len(arguments)
            dest = []
            if IDENT.fullmatch(label):
                name = label.replace("::", ".").replace("->", ".")
                receiver, _, member = name.rpartition(".")
                shadowed = (owner, receiver or member) in bindings
                if receiver in ("self", "Self", "this"):
                    name = member
                elif receiver:
                    head, _, tail = name.partition(".")
                    name = imports.get(head, head) + "." + tail
                    if family == "rust" and head == "crate":
                        name = tail
                else:
                    name = imports.get(member, member)
                if not shadowed:
                    for candidate in dict.fromkeys((".".join(filter(None, (scope, name))), name)):
                        dest = lookup.get((candidate, count), [])
                        if cc:
                            declared_in = {f for f in visible if (candidate, count) in data[f][6]}
                            dest = [
                                d for d in dest if d[0] in visible or declared_in & visibility[d[0]]
                            ]
                        elif owners:
                            dest = [d for d in dest if owners[d[0]] == owners[file]]
                        if len(dest) > 1 and family in ("kotlin", "csharp", "cpp", "cc"):
                            typed = [
                                d
                                for d in dest
                                if literal_types(arguments, d[1], "cpp" if cc else family)
                            ]
                            if len(typed) == 1:
                                dest = typed
                        if dest:
                            dest = [] if any(d[2] for d in dest) else [d[:2] for d in dest]
                            break
            ref = reference(owner, label, line, dest, family + "_lexical_call")
            if not dest and family == "kotlin" and IDENT.fullmatch(label):
                cls, sep, member = label.rpartition(".")
                if sep and cls in imports and (owner, cls) not in bindings:
                    ref["jvm_target"] = [imports[cls] + "." + member, arguments]
            result["references"].append(ref)
    units = [v[0] for v in data.values()]
    if family == "csharp":
        from .aspnet import connect

        connect(units)
    return units
