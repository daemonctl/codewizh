"""Record confirmed rollout state in a customer-owned, Git-versioned inventory."""

import fcntl
import re
from pathlib import Path

import tomlkit

from .agents import atomic, read


def record(path, environment, service, sequence, deployment_id, status, commit=None):
    if not all(re.fullmatch(r"[A-Za-z0-9_-]{1,80}", name) for name in (environment, service)):
        raise ValueError("Invalid environment or service name")
    if sequence < 1 or not re.fullmatch(r"[A-Za-z0-9_.:/-]{1,180}", deployment_id):
        raise ValueError("A positive deployment sequence and stable deployment ID are required")
    if status not in ("pending", "success", "failed"):
        raise ValueError("Unknown deployment status")
    if (status == "success" and not re.fullmatch(r"[0-9a-f]{40}", commit or "")) or (
        status != "success" and commit is not None
    ):
        raise ValueError("Only a successful rollout supplies the full deployed commit")
    path = Path(path).absolute()
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.with_suffix(path.suffix + ".lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        raw = read(path)
        doc = tomlkit.parse(raw.decode()) if raw is not None else tomlkit.document()
        if raw is None:
            doc["schema"] = "codewizh.deployments.v1"
        if doc.get("schema") != "codewizh.deployments.v1":
            raise ValueError("Expected codewizh.deployments.v1 inventory")

        def table(parent, name):
            if name not in parent:
                parent[name] = tomlkit.table()
            if not isinstance(parent[name], dict):
                raise ValueError("Invalid inventory table: " + name)
            return parent[name]

        envs = table(doc, "environments")
        if environment not in envs and len(envs) >= 32:
            raise ValueError("Inventory supports up to 32 environments")
        env = table(envs, environment)
        commits, records = table(env, "commits"), table(env, "receipts")
        previous = records.get(service)
        receipt = {"id": deployment_id, "sequence": sequence, "status": status}
        if previous is not None:
            if not isinstance(previous, dict) or not isinstance(previous.get("sequence"), int):
                raise ValueError("Invalid stored deployment receipt")
            if sequence < previous["sequence"]:
                return {"result": "stale", "sequence": previous["sequence"]}
            if sequence == previous["sequence"]:
                if previous == receipt and commits.get(service) == commit:
                    return {"result": "unchanged", "sequence": sequence}
                if previous["id"] != deployment_id or previous["status"] != "pending":
                    raise ValueError("Conflicting or completed deployment sequence")
        records[service] = receipt
        if commit is not None:
            commits[service] = commit
        else:
            commits.pop(service, None)
        if service in env.get("absent", ()):
            env["absent"].remove(service)
        atomic(path, tomlkit.dumps(doc).encode())
    return {
        "result": "recorded",
        "environment": environment,
        "service": service,
        **receipt,
        "commit": commit,
    }


def pinned_inventory(path, revision, directory):
    """Read the inventory from the specified Git object, including in a dirty checkout."""
    from dulwich.repo import Repo
    from .review import git_file

    if not re.fullmatch(r"[0-9a-f]{40}", revision):
        raise ValueError("Inventory ref must be a full commit SHA")
    path = Path(path)
    path = path.parent.resolve() / path.name
    with Repo.discover(path.parent) as git:
        root = Path(git.path).resolve()
    rel = path.relative_to(root).as_posix()
    raw = git_file(root, revision, rel)
    if raw is None:
        raise ValueError("Inventory file is missing at the selected revision")
    snapshot = Path(directory) / "pinned-deployments.toml"
    snapshot.write_bytes(raw)
    return snapshot
