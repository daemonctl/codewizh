"""Project-local MCP registration and freshness policies on POSIX hosts."""

import fcntl
import json
import os
import plistlib
import sqlite3
import subprocess
import sys
import tempfile
import threading
from contextlib import contextmanager
from pathlib import Path

from .identity import fingerprint
from .sources import language, work_paths


def atomic(path, data):
    parent = path.parent
    parent.mkdir(parents=True, exist_ok=True)
    if path.resolve() != path:
        raise ValueError(f"Refusing symlinked configuration: {path}")
    with tempfile.NamedTemporaryFile(dir=parent, delete=False) as stream:
        tmp = Path(stream.name)
        try:
            if path.exists():
                os.fchmod(stream.fileno(), path.stat().st_mode & 0o777)
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
            stream.close()
            os.replace(tmp, path)
        finally:
            tmp.unlink(missing_ok=True)


def read(path):
    if path.resolve() != path:
        raise ValueError(f"Refusing symlinked configuration: {path}")
    return path.read_bytes() if path.is_file() else None


def command(graph, *, legacy=False):
    exe = Path(sys.argv[0]).absolute()
    if exe.name == "codewizh":
        program = [str(exe)]
    else:
        program = [sys.executable, *([] if legacy else ["-I"]), "-m", "codewizh"]
    return program + [
        "--repo",
        str(graph.source),
        "--store",
        str(graph.legacy_store if legacy else graph.store),
        "--scope",
        graph.scope,
    ]


def state_file(graph):
    return graph.db.with_suffix(".setup.json")


def settings(graph):
    graph.check_store()
    raw = read(state_file(graph))
    return json.loads(raw) if raw else {}


def legacy_settings(graph):
    """Recognize only registrations generated for this project before the state migration."""
    import tomllib

    if not graph.user_store:
        return {}
    cmd = command(graph, legacy=True)
    entry = {"command": cmd[0], "args": [*cmd[1:], "mcp"]}
    owned = []
    for agent, file, key in (("claude", ".mcp.json", "mcpServers"),
                             ("codex", ".codex/config.toml", "mcp_servers")):
        raw = read(graph.source / file)
        if raw is None:
            continue
        try:
            doc = json.loads(raw) if agent == "claude" else tomllib.loads(raw.decode())
            if doc.get(key, {}).get("codewizh") == entry:
                owned.append(agent)
        except (AttributeError, ValueError, RecursionError):
            continue
    if not owned:
        return {}
    mode = "session"
    if sys.platform == "darwin" or sys.platform.startswith("linux"):
        path, expected, _, _ = service(graph, cmd)
        if read(path) == expected:
            mode = "background"
    from .agent_setup import CLIENT_DIR, SKILLS
    import hashlib

    skills = {}
    for agent in owned:
        for skill in SKILLS:
            rel = f"{CLIENT_DIR[agent]}/skills/{skill}/SKILL.md"
            shipped = (Path(__file__).parent / "skills" / skill / "SKILL.md").read_bytes()
            if read(graph.source / rel) == shipped:
                skills[rel] = hashlib.sha256(shipped).hexdigest()
    return {"agents": owned, "updates": mode, "entry": entry, "created": [], "skills": skills}


def config(graph, agent, entry, previous, created):
    import tomlkit

    claude = agent == "claude"
    path = graph.source / (".mcp.json" if claude else ".codex/config.toml")
    original = read(path)
    doc = json.loads(original or b"{}") if claude else tomlkit.parse((original or b"").decode())
    if not isinstance(doc, dict):
        raise ValueError(f"Invalid agent configuration in {path}")
    key = "mcpServers" if claude else "mcp_servers"
    servers = doc.get(key, {})
    if not isinstance(servers, dict):
        raise ValueError(f"Invalid server table in {path}")
    if "codewizh" in servers and servers["codewizh"] != previous and servers["codewizh"] != entry:
        raise ValueError(f"Existing codewizh entry is independently managed: {path}")
    if entry is None:
        if "codewizh" not in servers:
            return path, original, original
        del servers["codewizh"]
    else:
        if key not in doc:
            doc[key] = {}
        doc[key]["codewizh"] = entry
    if entry is None and created and set(doc) == {key} and not servers:
        return path, original, None
    updated = json.dumps(doc, ensure_ascii=False, indent=2) + "\n" if claude else tomlkit.dumps(doc)
    return path, original, updated.encode()


def service(graph, cmd):
    label = "org.codewizh." + graph.db.stem
    args = [*cmd, "watch"]
    if sys.platform == "darwin":
        path = Path.home() / "Library/LaunchAgents" / (label + ".plist")
        body = plistlib.dumps(
            dict(Label=label, ProgramArguments=args, RunAtLoad=True, KeepAlive=False)
        )
        domain = f"gui/{os.getuid()}"
        return (
            path,
            body,
            [["launchctl", "bootstrap", domain, str(path)]],
            [["launchctl", "bootout", f"{domain}/{label}"]],
        )
    if not sys.platform.startswith("linux"):
        raise ValueError("Background updates require launchd or systemd --user")
    name = label + ".service"
    path = Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config")) / "systemd/user" / name
    if any(any(ord(c) < 32 for c in v) for v in args):
        raise ValueError("Control characters are unsupported in service paths")

    def quote(v):
        return (
            '"'
            + v.replace("\\", "\\\\").replace('"', '\\"').replace("%", "%%").replace("$", "$$")
            + '"'
        )

    body = (
        "[Unit]\nDescription=CodeWizh project index\n[Service]\nExecStart="
        + " ".join(map(quote, args))
        + "\n[Install]\nWantedBy=default.target\n"
    )
    ctl = ["systemctl", "--user"]
    return (
        path,
        body.encode(),
        [[*ctl, "daemon-reload"], [*ctl, "enable", "--now", name]],
        [[*ctl, "disable", "--now", name]],
    )


def setup(graph, agents=None, updates=None, *, remove=False):
    if not graph.source.is_dir():
        raise ValueError("Agent setup requires a project directory")
    graph.check_store(create=True)
    with graph.db.with_suffix(".setup.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        old = settings(graph) or legacy_settings(graph)
        selected = (
            list(dict.fromkeys(agents.split(",")))
            if agents is not None
            else old.get("agents", ["claude", "codex"])
        )
        if not selected or set(selected) - {"claude", "codex"}:
            raise ValueError("--agents accepts claude,codex")
        mode = updates or old.get("updates", "session")
        if remove:
            selected, mode = [], "manual"
        cmd = command(graph)
        entry = {"command": cmd[0], "args": [*cmd[1:], "mcp"]}
        changes = [
            config(
                graph,
                a,
                entry if a in selected else None,
                old.get("entry"),
                a in old.get("created", []),
            )
            for a in sorted(set(selected) | set(old.get("agents", [])))
        ]
        created = [
            a
            for a in selected
            if a in old.get("created", [])
            or not (
                graph.source / (".mcp.json" if a == "claude" else ".codex/config.toml")
            ).exists()
        ]
        from .agent_setup import skill_changes

        skill_edits, owned, conflicts = skill_changes(graph, selected, old.get("skills", {}))
        changes.extend(skill_edits)
        new = dict(agents=selected, updates=mode, entry=entry, created=created, skills=owned)
        state = state_file(graph)
        changes.append((state, read(state), None if remove else json.dumps(new).encode()))
        prev_service = old.get("updates") == "background"
        next_service = mode == "background"
        reload_service = prev_service and next_service and old.get("entry") != entry
        enable = disable = []
        if prev_service or next_service:
            path, data, enable, disable = service(graph, cmd)
            original = read(path)
            if (
                original is not None
                and original
                != service(
                    graph,
                    [old.get("entry", entry)["command"], *old.get("entry", entry)["args"][:-1]],
                )[1]
            ):
                raise ValueError(f"Existing service has different settings: {path}")
            changes.append((path, original, data if next_service else None))
        completed = []
        stopped = False
        try:
            if prev_service and (not next_service or reload_service):
                for action in disable:
                    subprocess.run(action, check=True)
                stopped = True
            for path, before, after in changes:
                if before == after:
                    continue
                if after is None:
                    path.unlink(missing_ok=True)
                else:
                    atomic(path, after)
                completed.append((path, before))
            if next_service and (not prev_service or reload_service):
                for action in enable:
                    subprocess.run(action, check=True)
        except BaseException:
            if next_service and (not prev_service or stopped):
                for action in disable:
                    subprocess.run(action, check=False)
            for path, before in reversed(completed):
                if before is None:
                    path.unlink(missing_ok=True)
                else:
                    atomic(path, before)
            if stopped:
                for action in enable:
                    subprocess.run(action, check=False)
            raise
    return {
        "agents": selected,
        "updates": mode,
        "repository": str(graph.source),
        "skill_conflicts": conflicts,
    }


def health(graph):
    cfg = settings(graph)
    if not cfg:
        return {"configured": False}
    issues = []
    for agent in cfg.get("agents", []):
        try:
            import tomllib

            path = graph.source / (".mcp.json" if agent == "claude" else ".codex/config.toml")
            raw = read(path)
            entry = (
                json.loads(raw or b"{}").get("mcpServers", {})
                if agent == "claude"
                else tomllib.loads((raw or b"").decode()).get("mcp_servers", {})
            )
            if entry.get("codewizh") != cfg["entry"]:
                issues.append(agent + " registration changed")
        except (ValueError, OSError, AttributeError, TypeError):
            issues.append(agent + " configuration unreadable")
    if not Path(cfg["entry"]["command"]).is_file():
        issues.append("MCP executable missing")
    generation = None
    if graph.db.is_file():
        try:
            with graph.reader() as db:
                generation = int(dict(db.execute("SELECT key,value FROM metadata"))["generation"])
        except (ValueError, OSError, sqlite3.Error):
            issues.append("index not ready")
    return dict(
        configured=True,
        agents=cfg["agents"],
        updates=cfg["updates"],
        generation=generation,
        issues=issues,
    )


def stamp(graph):
    items = []
    for file in work_paths(graph.source):
        if language(file):
            path = graph.source / file
            try:
                stat = path.lstat()
            except FileNotFoundError:
                continue
            items.append((file, stat.st_size, stat.st_mtime_ns, stat.st_ctime_ns))
    return fingerprint(items)


def watch(graph, stop, mode, ready=None, interval=2):
    """Elect a session with flock. A surviving session takes over after exit or crash."""
    graph.check_store(create=True)
    with graph.db.with_suffix(".watch.lock").open("a") as lock:
        while not stop.is_set() and settings(graph).get("updates") == mode:
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                if ready and graph.db.exists():
                    try:
                        with graph.reader():
                            ready.set()
                    except (OSError, ValueError, sqlite3.Error):
                        pass
                stop.wait(interval)
                continue
            previous = None
            while not stop.is_set() and settings(graph).get("updates") == mode:
                try:
                    current = stamp(graph)
                    if current != previous:
                        graph.index()
                        previous = current
                except (
                    OSError,
                    ValueError,
                    RuntimeError,
                    subprocess.SubprocessError,
                    sqlite3.Error,
                ) as err:
                    print(f"codewizh index update: {err}", file=sys.stderr)
                finally:
                    if ready:
                        ready.set()
                stop.wait(interval)
            return


@contextmanager
def session(graph):
    if settings(graph).get("updates") != "session":
        yield
        return
    stop, ready = threading.Event(), threading.Event()
    worker = threading.Thread(target=watch, args=(graph, stop, "session", ready), daemon=True)
    worker.start()
    try:
        ready.wait(1)
        yield
    finally:
        stop.set()
        worker.join()
