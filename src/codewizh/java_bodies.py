"""Precompute simple Java method bodies using native syntax ranges.

Java's original lexer still supplies every body token to the existing resolver.
Keep the full CST path for nested types, lambda parameters and resource bindings.
"""

from bisect import bisect_left
from functools import lru_cache


@lru_cache(maxsize=1)
def grammar():
    import tree_sitter_java
    from tree_sitter import Language, Query

    lang = Language(tree_sitter_java.language())
    return lang, Query(
        lang,
        """
      (method_declaration body: (block) @body)
      (constructor_declaration body: (constructor_body) @body)
      (local_variable_declaration) @local
      [(class_body) (interface_body) (enum_body) (annotation_type_body)
       (enhanced_for_statement) (resource) (lambda_expression) (instanceof_expression) (switch_expression)] @complex
    """,
    )


def utf16_offset(raw):
    if raw.isascii():
        return int
    starts, savings = [], [0]
    # UTF-8 continuation bytes cannot begin a token. Store only non-ASCII positions.
    index = 0
    for char in raw.decode("utf-8"):
        size = len(char.encode("utf-8"))
        if size > 1:
            starts.append(index)
            savings.append(savings[-1] + size - (2 if ord(char) > 0xFFFF else 1))
        index += size
    return lambda offset: offset - savings[bisect_left(starts, offset)]


def project(contents):
    from tree_sitter import Parser, QueryCursor

    lang, query = grammar()
    parser = Parser(lang)
    output = {}
    for file, raw in contents.items():
        if not file.endswith(".java") or b"\\u" in raw:
            continue
        tree = parser.parse(raw)
        if tree.root_node.has_error:
            continue
        captures = QueryCursor(query).captures(tree.root_node)
        complex_starts = sorted(n.start_byte for n in captures.get("complex", ()))
        locals_ = sorted(captures.get("local", ()), key=lambda n: n.start_byte)
        starts = [n.start_byte for n in locals_]
        # The JavaScript lexer uses UTF-16 code units.
        try:
            offset = utf16_offset(raw)
        except UnicodeDecodeError:
            continue
        bodies = []
        for body in sorted(captures.get("body", ()), key=lambda n: n.start_byte):
            lo, hi = body.start_byte, body.end_byte
            j = bisect_left(complex_starts, lo)
            if j < len(complex_starts) and complex_starts[j] < hi:
                continue
            facts = []
            for var in locals_[bisect_left(starts, lo) : bisect_left(starts, hi)]:
                typ = var.child_by_field_name("type")
                for d in var.children_by_field_name("declarator"):
                    name = d.child_by_field_name("name")
                    if (
                        typ is None
                        or name is None
                        or d.child_by_field_name("dimensions") is not None
                    ):
                        break
                    facts.append(
                        [
                            name.text.decode(),
                            typ.text.decode(),
                            name.start_point.row + 1,
                            var.parent == body,
                        ]
                    )
                else:
                    continue
                break
            else:
                bodies.append([offset(lo), offset(hi) - 1, facts])
        if bodies:
            output[file] = bodies
    return output
