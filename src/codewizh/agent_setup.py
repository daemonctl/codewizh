"""Owned Skill files and opt-in diagnostics for actual client registrations."""

import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import time

from . import __version__
from .identity import fingerprint

SKILLS = ("codewizh-impact", "codewizh-review")
CLIENT_DIR = {"claude": ".claude", "codex": ".agents"}


def skill_changes(graph, selected, previous):
    from .agents import read

    changes, owned, conflicts = [], {}, []
    for agent, root in CLIENT_DIR.items():
        for skill in SKILLS:
            rel = f"{root}/skills/{skill}/SKILL.md"
            path = graph.source / rel
            if agent not in selected and rel not in previous:
                continue
            old = read(path)
            old_hash = hashlib.sha256(old).hexdigest() if old is not None else None
            wanted = (
                (Path(__file__).parent / "skills" / skill / "SKILL.md").read_bytes()
                if agent in selected
                else None
            )
            if old is not None and old_hash != previous.get(rel):
                if old != wanted:
                    conflicts.append(rel)
                continue
            if wanted is not None:
                owned[rel] = hashlib.sha256(wanted).hexdigest()
            changes.append((path, old, wanted))
    return changes, owned, conflicts


def observed(graph, client, tool):
    """Persist only the first successful tool name per client session, without arguments."""
    from .agents import atomic, settings

    name = client.casefold()
    agent = "claude" if "claude" in name else "codex" if "codex" in name else None
    if agent:
        entry = settings(graph).get("entry")
        if entry:
            note = {
                "version": __version__,
                "entry": fingerprint(entry),
                "client": client[:80],
                "tool": tool,
                "observed_at": int(time.time()),
            }
            atomic(graph.db.with_suffix(f".{agent}-call.json"), json.dumps(note).encode())


def client_status(agent, root):
    binary = shutil.which(agent)
    if binary is None:
        return "client_missing"
    try:
        run = subprocess.run(
            [binary, "mcp", "get", "codewizh"],
            cwd=root,
            capture_output=True,
            text=True,
            timeout=6,
            errors="replace",
        )
    except (OSError, subprocess.TimeoutExpired):
        return "not_confirmed"
    if "pending approval" in (run.stdout + run.stderr).lower():
        return "pending_approval"
    return "visible" if run.returncode == 0 else "not_visible"


def diagnose(graph):
    from .agents import command, read, settings

    entry = settings(graph)
    if not entry:
        return {"configured": False}
    expected = command(graph)
    registered = entry["entry"]
    trusted = registered == {"command": expected[0], "args": [*expected[1:], "mcp"]}
    probe = {"status": "registration_mismatch"}
    if trusted:
        messages = [
            {
                "jsonrpc": "2.0",
                "id": 1,
                "method": "initialize",
                "params": {
                    "protocolVersion": "2025-06-18",
                    "capabilities": {},
                    "clientInfo": {"name": "codewizh-doctor", "version": __version__},
                },
            },
            {"jsonrpc": "2.0", "method": "notifications/initialized"},
            {
                "jsonrpc": "2.0",
                "id": 2,
                "method": "tools/call",
                "params": {"name": "codewizh_query", "arguments": {"operation": "status"}},
            },
        ]
        try:
            out = subprocess.run(
                [*expected, "mcp"],
                cwd=graph.source,
                text=True,
                capture_output=True,
                input="".join(json.dumps(m) + "\n" for m in messages),
                timeout=10,
            )
            replies = {
                r.get("id"): r.get("result", {}) for r in map(json.loads, out.stdout.splitlines())
            }
            ok = replies.get(2, {}).get("isError") is False
            probe = {
                "status": "passed" if ok else "index_or_server_not_ready",
                "version": replies.get(1, {}).get("serverInfo", {}).get("version"),
            }
        except (OSError, ValueError, subprocess.TimeoutExpired):
            probe = {"status": "probe_failed"}
    clients = {}
    for agent in entry["agents"]:
        path = graph.db.with_suffix(f".{agent}-call.json")
        sample = json.loads(read(path) or b"{}")
        current = (
            sample.get("entry") == fingerprint(registered) and sample.get("version") == __version__
        )
        clients[agent] = {
            "client_registration": client_status(agent, graph.source),
            "last_client_tool_call": sample if current else None,
            "missing_skills": [
                s
                for s in SKILLS
                if not (graph.source / CLIENT_DIR[agent] / "skills" / s / "SKILL.md").is_file()
            ],
        }
    return {"configured": True, "server_probe": probe, "clients": clients}
