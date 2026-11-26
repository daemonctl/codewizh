"""Resolve self and zero-argument super across unambiguous source-declared bases."""

import ast

from .model import python_modules

MARKERS = {
    ("py:typing", "Generic"),
    ("py:typing", "Protocol"),
    ("py:typing_extensions", "Protocol"),
    ("py:abc", "ABC"),
}


def declaration(parser, node, owner):
    bases = []
    for b in node.bases:
        base = b.value if isinstance(b, ast.Subscript) else b
        refs = parser.targets(base)
        if (isinstance(base, ast.Name) and base.id == "object" and not refs) or any(
            r in MARKERS for r in refs
        ):
            continue
        bases.append(refs)
    masks = set()
    for child in node.body:
        if isinstance(child, (ast.Assign, ast.AnnAssign)):
            for target in child.targets if isinstance(child, ast.Assign) else [child.target]:
                if isinstance(target, ast.Name):
                    masks.add(target.id)
        elif isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef)):
            for a in ast.walk(child):
                if (
                    isinstance(a, ast.Attribute)
                    and isinstance(a.ctx, (ast.Store, ast.Del))
                    and isinstance(a.value, ast.Name)
                    and a.value.id in ("self", "cls")
                ):
                    masks.add(a.attr)
    parser.out.setdefault("classes", {})[owner] = {
        "bases": bases,
        "masks": sorted(masks),
        "custom": bool(node.keywords or node.decorator_list),
    }


def expand(units):
    modules = python_modules(u["file"] for u in units)
    classes = {(u["file"], name): cls for u in units for name, cls in u.get("classes", {}).items()}
    methods = {
        (u["file"], s["qualified"]) for u in units for s in u["symbols"] if s["kind"] == "method"
    }

    def base_of(key):
        bases = classes[key]["bases"]
        if len(bases) != 1:
            return None
        matches = set()
        for dest, name in bases[0]:
            paths = modules.get(dest[3:], ()) if dest.startswith("py:") else (dest,)
            if len(paths) == 1:
                matches.update((f, name) for f in paths if (f, name) in classes)
        return next(iter(matches)) if len(matches) == 1 else None

    for u in units:
        for ref in u["references"]:
            dispatch = ref.get("python_dispatch")
            if not dispatch:
                continue
            cls, member, use_super = dispatch
            if member.startswith("__") and not member.endswith("__"):
                continue
            key = (u["file"], cls)
            seen = set()
            while key in classes and key not in seen and len(seen) < 32:
                seen.add(key)
                entry = classes[key]
                if entry["custom"] or member in entry["masks"]:
                    break
                method = key[0], key[1] + "." + member
                if not use_super and method in methods:
                    if len(seen) > 1:
                        ref.update(targets=[method], rule="python_inherited_method")
                    break
                use_super = False
                key = base_of(key)
