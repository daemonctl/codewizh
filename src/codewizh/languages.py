import importlib.util
import json
import os
import re
import subprocess
from pathlib import Path

from . import compiled, python_lang
from .identity import digest, fingerprint
from .model import reference, symbol, unit
from .sources import language

PARSER_VERSION = "2026.11.27.1"


def native_dir():
    override = os.environ.get("CODEWIZH_NATIVE_DIR")
    return Path(override) if override else Path(__file__).with_name("_native")


def node_binary():
    location = importlib.util.find_spec("nodejs_wheel")
    if location and location.origin:
        return Path(location.origin).parent / "bin/node"
    return None


def available():
    root = native_dir()
    node = node_binary()
    return {
        "python": True,
        **{
            k: bool(
                importlib.util.find_spec("tree_sitter")
                and importlib.util.find_spec("tree_sitter_" + module)
            )
            for k, module in compiled.GRAMMARS.items()
        },
        "go": (root / "go-inspect").is_file(),
        "java": bool(node and node.exists() and (root / "java.cjs").is_file()),
        "js": bool(
            node
            and node.exists()
            and (root / "javascript.cjs").is_file()
            and (root / "ecmascript.cjs").is_file()
        ),
    }


def groups(snapshot):
    by_family = {}
    for f in sorted(snapshot.contents):
        family = language(f)
        if family in ("c", "cpp"):
            family = "cc"
        if family == "python":
            yield "python:" + f, "python", [f]
        elif family != "config":
            by_family.setdefault(family, []).append(f)
    for family, files in by_family.items():
        for f in snapshot.contents:
            base = Path(f).name
            if (
                (family == "go" and base == "go.mod")
                or (family == "cc" and base == "compile_commands.json")
                or (family == "rust" and base == "Cargo.toml")
                or (family == "csharp" and f.endswith(".csproj"))
                or (family == "js" and base in ("tsconfig.json", "package.json", "jsconfig.json"))
                or (
                    family == "java"
                    and (
                        base
                        in (
                            "lombok.config",
                            "pom.xml",
                            "web.xml",
                            "build.gradle",
                            "build.gradle.kts",
                        )
                        or f.endswith((".yaml", ".yml", ".graphql", ".graphqls"))
                    )
                )
            ):
                files.append(f)
        yield family, family, sorted(files)


# Only complete trailing lines of ordinary prose are reusable. Compiler directives,
# delimiters, comments inside declarations and configuration bytes stay in the key.
PLAIN_COMMENT = re.compile(rb"//[ \t]+[ A-Za-z0-9_.,-]*")
JS_PROSE_COMMENT = re.compile(rb"//[ \t]+[ A-Za-z0-9_.,:;!?()'\x22-]*")


def cache_key(snapshot, files, family, *, exact=False):
    entries = []
    for name in files:
        content = snapshot.manifest[name]
        if not exact and family in ("js", "java", "go") and language(name) == family:
            raw = snapshot.contents[name]
            end = len(raw)
            comment = JS_PROSE_COMMENT if family == "js" else PLAIN_COMMENT
            while end:
                start = raw.rfind(b"\n", 0, end) + 1
                line = raw[start:end].strip(b" \t\r")
                if line and not comment.fullmatch(line):
                    break
                end = max(0, start - 1)
            content = digest(raw[:end])
        entries.append((name, content))
    return fingerprint([PARSER_VERSION, family, entries])


def normalize(m):
    u = unit(m["path"])
    file = m["path"]
    for item in m["symbols"]:
        n = item["name"]
        test = "test" in item.get("roles", []) or (
            file.endswith("_test.go") and n.startswith("Test")
        )
        q = item.get("qualified_name", n)
        sig = ",".join(item.get("parameter_types", ()))
        u["symbols"].append(
            symbol(
                q,
                n,
                item["kind"],
                item["line"],
                item.get("end", item["line"]),
                sig,
                test,
            )
        )
        if item.get("is_static") and file.endswith(".java"):
            u["symbols"][-1].update(jvm_static=True, jvm_arity=len(item.get("parameter_types", ())))
        if item.get("name_line") and item["name_line"] != item["line"]:
            u["symbols"][-1]["name_line"] = item["name_line"]
    u["references"].extend(m.get("call_sites") or [])
    if m.get("test_requests"):
        u["test_requests"] = m["test_requests"]
    for e in m.get("function_edges", []):
        u["references"].append(
            reference(
                e["from_symbol"],
                e["to_symbol"],
                e["line"],
                [(e["to"], e["to_symbol"])],
                e["provenance"],
                e["kind"],
            )
        )
    for e in m.get("endpoints", ()):
        if "path" not in e or "method" not in e:
            continue
        name = e["method"] + " " + e["path"]
        handler = e.get("handler_symbol") or e.get("handler")
        direct = (
            e.get("mount_resolution") != "unknown_router_mount"
            and e.get("handler_binding") != "source_argument_candidate"
        )
        targets = [(e.get("handler_file", file), handler)] if handler and direct else []
        u["routes"].append(
            dict(
                key=name + " @" + str(e["line"]),
                name=name,
                line=e["line"],
                targets=targets,
                support=[
                    *e.get("mount_evidence", []),
                    *(
                        [
                            {
                                "file": e["contract_file"],
                                "line": e.get("contract_line", 1),
                                "basis": "contract_declaration",
                            }
                        ]
                        if e.get("contract_file")
                        else []
                    ),
                ],
                rule=e.get("provenance") or e.get("basis") or "static_route",
            )
        )
    for finding in m.get("findings", []):
        u["diagnostics"].append({"reason": finding["reason"], "line": finding.get("line", 1)})
    if m.get("parse_errors") and not u["diagnostics"]:
        u["diagnostics"].append({"reason": "syntax_error", "line": 1})
    return u


def parse_group(family, files, contents, *, typed=False, java_cache=None, js_cache=None):
    if family == "python":
        return [python_lang.parse(files[0], contents[files[0]])]
    workers = available()
    if not (workers["c"] and workers["cpp"] if family == "cc" else workers[family]):
        raise ValueError(
            f"Missing {family} worker. Install a built platform wheel; see codewizh doctor."
        )
    if family == "cc" or family in compiled.GRAMMARS:
        return compiled.parse(family, files, contents)
    root = native_dir()
    plain_js = (
        family == "js"
        and not typed
        and sum(Path(f).name == "package.json" for f in files) <= 1
        and not any(
            any(t in contents[f] for t in (b"fastify", b"@nestjs/", b"supertest")) for f in files
        )
        and all(
            f.endswith((".js", ".mjs", ".cjs")) or Path(f).name == "package.json" for f in files
        )
    )
    worker = "ecmascript" if plain_js else "javascript" if family == "js" else "java"
    cmd = (
        [str(root / "go-inspect")]
        if family == "go"
        else [
            str(node_binary()),
            "--max-old-space-size=768"
            if family == "java" and sum(len(contents[f]) for f in files) > 8 * 1024 * 1024
            else "--max-old-space-size=384",
            *(
                [
                    "--max-semi-space-size=4"
                    if java_cache and java_cache.get("previous")
                    else "--max-semi-space-size=12"
                ]
                if family == "java"
                else []
            ),
            str(root / (worker + ".cjs")),
        ]
    )
    payload = {f: contents[f].decode("utf-8", "replace") for f in files}
    request = {"sources": payload}
    if family == "java" and (not java_cache or not java_cache.get("previous")):
        from .java_bodies import project

        request["bodies"] = project(contents)
    if java_cache:
        request["cache"] = java_cache
    if js_cache and js_cache[0]:
        previous, changed = js_cache
        request["previous"] = {u["file"]: u["js_context"] for u in previous}
        request["changed"] = changed
    encoded = json.dumps(request, ensure_ascii=False).encode()
    if family == "go" and len(encoded) >= 24 * 1024 * 1024:
        raise ValueError("Go worker input exceeds 24 MiB")
    with subprocess.Popen(
        cmd,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        env={k: v for k, v in os.environ.items() if k not in ("NODE_OPTIONS", "NODE_PATH")},
    ) as proc:
        try:
            stdout, error = proc.communicate(encoded, timeout=120)
        except BaseException:
            proc.kill()
            proc.wait()
            raise
    if proc.returncode:
        raise ValueError(
            f"{family} parser failed ({proc.returncode}): " + error[-500:].decode(errors="replace")
        )
    rows = json.loads(stdout)
    if java_cache:
        return (
            [normalize(m) for m in rows["modules"] if m.get("path") in contents],
            rows["reused"],
            rows["partial"],
        )
    if plain_js and isinstance(rows, dict) and rows.get("fallback"):
        return parse_group(family, files, contents, typed=True, js_cache=js_cache)
    if family == "js":
        if isinstance(rows, dict):
            if rows.get("retry_full"):
                return parse_group(family, files, contents, typed=True, js_cache=([], []))
            units = rows["units"]
            if rows["partial"]:
                combined = {u["file"]: u for u in js_cache[0]}
                combined.update((u["file"], u) for u in units)
                return (
                    [combined[f] for f in sorted(combined)],
                    len(files) - rows["parsed"],
                    False,
                )
        else:
            units = rows
        return (units, 0, False) if js_cache is not None else units
    return [normalize(m) for m in rows if m.get("path") in contents]
