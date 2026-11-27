"""Read-only stdio transport. The server process is bound to one graph."""

import json
import sys
import threading
from concurrent.futures import ThreadPoolExecutor

from . import __version__
from .agent_evidence import EvidenceSession, review_brief, wire
from .query import OPERATIONS

PROTOCOLS = ("2025-11-25", "2025-06-18", "2025-03-26", "2024-11-05")
TOOLS = {
    "name": "codewizh_query",
    "description": "Read static call, API and test evidence from the configured local index.",
    "inputSchema": {
        "type": "object",
        "required": ["operation"],
        "additionalProperties": False,
        "properties": {
            "operation": {"type": "string", "enum": list(OPERATIONS)},
            "term": {"type": "string", "maxLength": 2048},
            "kind": {"type": "string", "maxLength": 64},
            "cross_service": {"type": "boolean"},
            "symbol": {"type": "string", "maxLength": 2048},
            "target": {"type": "string", "maxLength": 2048},
            "target_file": {"type": "string", "maxLength": 2048},
            "target_line": {"type": "integer", "minimum": 1, "maximum": 2147483647},
            "file": {"type": "string", "maxLength": 2048},
            "line": {
                "type": "integer",
                "minimum": 1,
                "maximum": 2147483647,
                "description": "Declaration start line within file, for the origin of a query.",
            },
            "depth": {"type": "integer", "minimum": 1, "maximum": 12},
            "limit": {"type": "integer", "minimum": 1, "maximum": 200},
        },
    },
    "annotations": {"readOnlyHint": True, "destructiveHint": False, "openWorldHint": False},
}


EXPLORE = {
    "name": "codewizh_explore",
    "description": "Explore a task or symbol with local source excerpts, file and line, call paths, tests, API evidence and unresolved calls. Optional target narrows paths.",
    "inputSchema": {
        "type": "object",
        "required": ["term"],
        "additionalProperties": False,
        "properties": {
            k: TOOLS["inputSchema"]["properties"][k]
            for k in ("term", "target", "file", "line", "cross_service")
        },
    },
    "annotations": TOOLS["annotations"],
}

EXPLORE["inputSchema"]["properties"]["detail"] = {"type": "string", "enum": ["full", "brief"]}


def agent_tool(name, description, properties, required):
    return {
        "name": name,
        "description": description,
        "annotations": TOOLS["annotations"],
        "inputSchema": {
            "type": "object",
            "properties": properties,
            "required": required,
            "additionalProperties": False,
        },
    }


REVIEW = agent_tool(
    "codewizh_review",
    "Read the registered PR report for two exact revisions.",
    {
        k: {"type": "string", "maxLength": n}
        for k, n in (("base", 40), ("head", 40), ("review_id", 64))
    },
    ["base", "head"],
)
EVIDENCE = agent_tool(
    "codewizh_evidence",
    "Expand a specific graph or frozen PR evidence ID.",
    {
        "evidence_id": {"type": "string", "maxLength": 256},
        "offset": {"type": "integer", "minimum": 0, "maximum": 67000000},
    },
    ["evidence_id"],
)
SPECS = {tool["name"]: tool for tool in (TOOLS, EXPLORE, REVIEW, EVIDENCE)}


def explore(graph, term, *, target=None, file=None, line=None, cross_service=False, _cancel=None):
    from .query import query

    if not isinstance(term, str) or not term.strip() or len(term) > 2048:
        raise ValueError("A nonempty task or symbol is required")
    if any(v is not None and (not isinstance(v, str) or len(v) > 2048) for v in (file, target)):
        raise ValueError("Invalid target or file")
    # All the evidence comes from one committed generation, even if a watcher publishes.
    with graph.reader() as db:
        options = dict(file=file, line=line, cross_service=cross_service, _cancel=_cancel)
        result = query(graph, db, "context", term, limit=8, **options)
        seed = result["rows"][0]["id"] if result["rows"] else term
        result["operation"] = "explore"
        for operation in ("path",) if target else ("callees", "impact", "tests"):
            extra = query(
                graph,
                db,
                operation,
                seed,
                target=target,
                depth=4,
                limit=8,
                cross_service=cross_service if operation != "callees" else False,
                _cancel=_cancel,
            )
            result["paths"].extend(p for p in extra["paths"] if p not in result["paths"])
            result["evidence"].extend(e for e in extra["evidence"] if e not in result["evidence"])
            result["changedOnDisk"] = sorted(
                set(result["changedOnDisk"]) | set(extra["changedOnDisk"])
            )
            result["truncated"] |= extra["truncated"]
    return result


def bounded(result, budget=60000):
    # Return a complete JSON document even when a graph contains many long paths.
    def encode():
        return json.dumps(result, ensure_ascii=False, separators=(",", ":"))

    encoded = encode()
    while len(encoded.encode()) > budget:
        for key in ("paths", "evidence", "rows", "changedOnDisk"):
            if result[key]:
                del result[key][len(result[key]) // 2 :]
                break
        else:
            raise ValueError("Response metadata exceeds budget")
        result["truncated"] = True
        encoded = encode()
    return encoded


def serve(graph, stdin=None, stdout=None):
    stream = stdin or sys.stdin.buffer
    out = stdout or sys.stdout
    mutex = threading.RLock()
    jobs = {}
    evidence = EvidenceSession(graph)
    ready = False
    initialized = False
    client_name = ""
    observed_call = False

    def reply(id, result=None, error=None):
        msg = {"jsonrpc": "2.0", "id": id}
        if error:
            msg["error"] = {"code": error[0], "message": error[1]}
        else:
            msg["result"] = result
        with mutex:
            out.write(json.dumps(msg, ensure_ascii=True) + "\n")
            out.flush()

    def execute(id, name, args, cancel):
        nonlocal observed_call
        try:
            spec = SPECS[name]
            schema = spec["inputSchema"]
            if (
                set(args) - schema["properties"].keys()
                or not set(schema["required"]) <= args.keys()
            ):
                raise ValueError("Unknown or missing tool argument")
            for key, value in args.items():
                prop = schema["properties"][key]
                if prop["type"] == "string" and (
                    not isinstance(value, str) or len(value) > prop.get("maxLength", 2048)
                ):
                    raise ValueError("Invalid " + key)
                if prop["type"] == "integer" and (
                    type(value) is not int or not prop["minimum"] <= value <= prop["maximum"]
                ):
                    raise ValueError("Invalid " + key)
                if prop["type"] == "boolean" and type(value) is not bool:
                    raise ValueError("Invalid " + key)
                if "enum" in prop and value not in prop["enum"]:
                    raise ValueError("Invalid " + key)
            if spec is EXPLORE:
                detail = args.pop("detail", "full")
                result = bounded(explore(graph, **args, _cancel=cancel))
                if detail == "brief":
                    result = wire(evidence.brief(json.loads(result)))
            elif spec is REVIEW:
                result = wire(review_brief(graph, **args))
            elif spec is EVIDENCE:
                result = wire(evidence.expand(**args))
            else:
                result = bounded(graph.query(**args, _cancel=cancel))
            with mutex:
                if not cancel.is_set():
                    if not observed_call:
                        from .agent_setup import observed

                        try:
                            observed(graph, client_name, name)
                        except (OSError, ValueError):
                            pass
                        observed_call = True
                    reply(id, {"content": [{"type": "text", "text": result}], "isError": False})
        except (ValueError, OSError, RuntimeError) as err:
            with mutex:
                if not cancel.is_set():
                    reply(id, {"content": [{"type": "text", "text": str(err)}], "isError": True})
        except Exception:
            if not cancel.is_set():
                reply(id, error=(-32603, "Graph query failed"))
        finally:
            with mutex:
                jobs.pop(id, None)

    with ThreadPoolExecutor(max_workers=2) as pool:
        while line := stream.readline(65537):
            if len(line) > 65536:
                while not line.endswith(b"\n") and line:
                    line = stream.readline(65537)
                reply(None, error=(-32600, "Message exceeds input limit"))
                continue
            try:
                msg = json.loads(line)
            except (ValueError, RecursionError):
                reply(None, error=(-32700, "Invalid JSON"))
                continue
            if (
                not isinstance(msg, dict)
                or msg.get("jsonrpc") != "2.0"
                or not isinstance(msg.get("method"), str)
            ):
                reply(None, error=(-32600, "Invalid request"))
                continue
            method = msg["method"]
            id = msg.get("id")
            params = msg.get("params", {})
            if not isinstance(params, dict) or (id is not None and type(id) not in (str, int)):
                reply(None, error=(-32600, "Invalid request"))
                continue
            if id is None:
                if method == "notifications/initialized" and initialized:
                    ready = True
                if method == "notifications/cancelled" and type(params.get("requestId")) in (
                    str,
                    int,
                ):
                    with mutex:
                        event = jobs.get(params["requestId"])
                        if event:
                            event.set()
                continue
            if method == "initialize":
                info = params.get("clientInfo", {})
                client_name = str(info.get("name", ""))[:80] if isinstance(info, dict) else ""
                ver = params.get("protocolVersion")
                initialized = True
                reply(
                    id,
                    {
                        "protocolVersion": ver if ver in PROTOCOLS else PROTOCOLS[0],
                        "capabilities": {"tools": {}},
                        "serverInfo": {"name": "codewizh", "version": __version__},
                    },
                )
            elif method == "ping":
                reply(id, {})
            elif not ready:
                reply(id, error=(-32002, "Session not initialized"))
            elif method == "tools/list":
                reply(id, {"tools": list(SPECS.values())})
            elif method == "tools/call":
                if (
                    not isinstance(params.get("name"), str)
                    or params["name"] not in SPECS
                    or not isinstance(params.get("arguments"), dict)
                ):
                    reply(id, error=(-32602, "Unknown tool or invalid arguments"))
                    continue
                with mutex:
                    if len(jobs) >= 2 or id in jobs:
                        reply(id, error=(-32000, "Query capacity reached"))
                        continue
                    cancel = threading.Event()
                    jobs[id] = cancel
                pool.submit(execute, id, params["name"], params["arguments"], cancel)
            else:
                reply(id, error=(-32601, "Method not found"))
