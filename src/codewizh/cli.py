import argparse
import json
import os
import sqlite3
import sys
from pathlib import Path

from . import __version__
from .graph import Graph
from .query import OPERATIONS


def default_repo(store, scope):
    """Reuse the nearest existing index without crossing into a parent Git checkout."""
    current = Graph(".", store=store, scope=scope)
    candidate = current
    for directory in (current.source, *current.source.parents):
        if directory != current.source:
            if directory == Path.home() or directory.parent == directory:
                break
            candidate = Graph(directory, store=store, scope=scope)
        if candidate.db.is_file():
            candidate.check_store()
            return directory
        if os.path.lexists(directory / ".git"):
            break
    return current.source


def main(argv=None):
    p = argparse.ArgumentParser(
        prog="codewizh", description="Query source-level evidence in a local codebase."
    )
    p.add_argument("--version", action="version", version=__version__)
    source = p.add_mutually_exclusive_group()
    source.add_argument("--workspace", help="customer-local workspace TOML manifest")
    source.add_argument("--repo", help="exact worktree, Git repository or ZIP archive (default: nearest indexed project)")
    p.add_argument("--allow-service-root", action="append", default=[], metavar="DIR",
                   help="allow a workspace to index services under this additional directory")
    p.add_argument("--store", help="directory for isolated SQLite databases")
    p.add_argument("--scope", default="local", help="opaque project/tenant scope")
    cmds = p.add_subparsers(dest="command", required=True)

    def command(name, *, parents=()):
        parser = cmds.add_parser(name, parents=parents)
        parser.add_argument("--json", action="store_true", help="emit versioned JSON")
        return parser

    pub = command("publish")
    for key in ("tenant", "project", "directory"):
        pub.add_argument("--" + key, required=True)
    command("doctor")
    setup = command("setup")
    setup.add_argument("--agents", help="comma-separated project clients: claude,codex")
    setup.add_argument("--updates", choices=("session", "background", "manual"))
    command("uninstall")
    command("watch")
    explore = command("explore")
    explore.add_argument("term")
    explore.add_argument("--target")
    explore.add_argument("--file")
    explore.add_argument("--line", type=int)
    index = command("index")
    index.add_argument("--ref")
    index.add_argument("--workers", type=int, choices=(1, 2), default=1)
    index.add_argument("--full", action="store_true")
    index.add_argument("--no-project-marker", "--user-store", action="store_true",
                       help="use the private index for this run and skip project storage")
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--depth", type=int, default=5)
    common.add_argument("--limit", type=int, default=50)
    common.add_argument("--check", action="store_true", help="check the complete source manifest")
    common.add_argument("--output", type=Path, help="save a frozen JSON result")
    for action in OPERATIONS:
        q = command(action, parents=[common])
        if action != "status":
            q.add_argument("term", nargs="?" if action in ("api", "changes") else None, default="")
        if action in ("path", "why"):
            q.add_argument("target", nargs=None if action == "path" else "?")
            q.add_argument("--target-file", help="repository-relative file of the destination")
            q.add_argument(
                "--target-line",
                type=int,
                help="destination declaration start line in --target-file",
            )
        if action in ("context", "path", "why", "impact", "tests"):
            q.add_argument("--cross-service", action="store_true")
        if action == "context":
            q.add_argument("--symbol")
        if action == "find":
            q.add_argument("--kind")
        q.add_argument("--file")
        if action not in ("status", "changes"):
            q.add_argument("--line", type=int, help="declaration start line in --file (one-based)")
    command("mcp")
    review = command("review")
    review.add_argument("--base", required=True, help="base Git revision")
    review.add_argument("--head", required=True, help="head Git revision")
    review.add_argument("--rules", type=Path, help="trusted architecture policy TOML")
    review.add_argument("--ci", type=Path, help="trusted codewizh.ci.v1 receipt")

    storage = review.add_mutually_exclusive_group()
    storage.add_argument(
        "--ephemeral", action="store_true", help="discard review progress at the end of the run"
    )
    storage.add_argument(
        "--checkpoint", type=Path, help="directory for revision-specific local review progress"
    )
    review.add_argument(
        "--budget", type=int, default=None, help="maximum graph pages to visit this run"
    )
    review.add_argument("--route", help="advance only this exact API and directly linked tests")
    review.add_argument(
        "--coverage",
        type=Path,
        action="append",
        help="trusted commit-bound coverage receipt (repeatable)",
    )
    review.add_argument("--flows", type=Path, help="project flows response")
    review.add_argument("--contract", help="OpenAPI JSON path at both revisions")
    review.add_argument("--services", type=Path, help="local consumer workspace manifest")
    review.add_argument("--producer", help="name of the reviewed service in the manifest")
    review.add_argument("--output", type=Path, help="write frozen review JSON")
    review.add_argument("--html", type=Path, help="write offline HTML")
    review.add_argument("--summary", type=Path, help="write GitHub job summary")
    review.add_argument(
        "--fail-on-new", action="store_true", help="exit 1 for new policy violations"
    )
    receipt = command("ci-receipt")
    receipt.add_argument("--junit", required=True, type=Path)
    receipt.add_argument("--commit", required=True, help="full SHA tested by the CI producer")
    receipt.add_argument("--output", required=True, type=Path)
    cov = command("coverage-receipt")
    cov.add_argument("--commit", required=True, help="full SHA of the tested checkout")
    formats = cov.add_mutually_exclusive_group(required=True)
    formats.add_argument(
        "--python-json", type=Path, help="coverage.py JSON with optional pytest contexts"
    )
    formats.add_argument("--jacoco", type=Path, help="JaCoCo XML")
    cov.add_argument(
        "--source-root", default=".", help="source or measurement root relative to --repo"
    )
    cov.add_argument("--output", type=Path, required=True)
    report = command("report")
    report.add_argument("input", type=Path)
    report.add_argument("--format", choices=("json", "html", "pdf"), required=True)
    report.add_argument("--output", type=Path, required=True)
    args = p.parse_args(argv)
    if args.allow_service_root and not (args.workspace or (args.command == "review" and args.services)):
        p.error("--allow-service-root requires --workspace or review --services")
    try:
        if args.repo is None:
            args.repo = "." if args.workspace or args.command == "report" else default_repo(args.store, args.scope)
        if args.command in ("ci-receipt", "coverage-receipt", "review"):
            import tempfile

            from .report import write_atomic
            from .review import compare
            from .review_ci import junit_receipt
            from .review_output import render_review

            if args.workspace:
                raise ValueError("Review a Git --repo; use --services for registered consumers")
            if args.command == "review":
                from .review_progress import local_cache

                checkpoint = args.checkpoint
                if checkpoint is None and not args.ephemeral:
                    checkpoint = local_cache()
                result = compare(
                    args.repo,
                    args.base,
                    args.head,
                    rules=args.rules,
                    flows=args.flows,
                    ci=args.ci,
                    contract=args.contract,
                    services=args.services,
                    allow_roots=args.allow_service_root,
                    producer=args.producer,
                    scope=args.scope,
                    checkpoint=checkpoint,
                    budget=args.budget,
                    route=args.route,
                    coverage=args.coverage,
                )
                result["progress"]["storage"] = (
                    "local_checkpoint" if checkpoint is not None else "temporary"
                )
                for fmt in ("html", "summary"):
                    if path := getattr(args, fmt):
                        render_review(result, path, fmt)
            elif args.command == "coverage-receipt":
                from .review_coverage import coverage_receipt

                result = coverage_receipt(
                    args.repo,
                    args.commit,
                    python_json=args.python_json,
                    jacoco=args.jacoco,
                    source_root=args.source_root,
                    scope=args.scope,
                )
            else:
                with tempfile.TemporaryDirectory(prefix="codewizh-ci-") as temp:
                    result = junit_receipt(
                        Graph(args.repo, store=temp, scope=args.scope), args.junit, args.commit
                    )
            encoded = json.dumps(result, ensure_ascii=False, indent=2)
            if args.output:
                write_atomic(args.output, lambda f: f.write_text(encoded + "\n", encoding="utf-8"))
            if not args.output or args.json:
                print(encoded)
            return int(
                args.command == "review"
                and args.fail_on_new
                and bool(result["architecture"]["new"])
            )
        if args.command == "report":
            from .report import render

            data = json.loads(args.input.read_bytes())
            if isinstance(data, dict) and data.get("schema") == "codewizh.review.v2":
                from .report import write_atomic
                from .review_output import render_review

                if args.format == "json":
                    write_atomic(
                        args.output,
                        lambda f: f.write_text(
                            json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
                        ),
                    )
                elif args.format == "html":
                    render_review(data, args.output, "html")
                else:
                    raise ValueError("PR review reports support JSON and HTML")
            else:
                render(data, args.output, args.format)
            return 0
        if args.command == "doctor":
            import importlib.util

            from .agents import health
            from .languages import available

            result = {
                "version": __version__,
                "sqlite": sqlite3.sqlite_version,
                "workers": available(),
                "setup": health(Graph(args.repo, store=args.store, scope=args.scope)),
                "pdf": bool(importlib.util.find_spec("reportlab")),
            }
        else:
            if args.workspace:
                from .workspace import Workspace

                graph = Workspace(args.workspace, store=args.store, scope=args.scope,
                                  allow_roots=args.allow_service_root)
            else:
                graph = Graph(args.repo, store=args.store, scope=args.scope)
            if args.command == "mcp":
                from .agents import session
                from .mcp import serve

                with session(graph):
                    serve(graph)
                return 0
            if args.command in ("setup", "uninstall", "watch"):
                import threading

                from .agents import setup, watch

                if args.workspace:
                    raise ValueError("Agent configuration requires --repo")
                if args.command == "watch":
                    watch(graph, threading.Event(), "background")
                    return 0
                if (
                    args.command == "setup"
                    and args.updates is None
                    and sys.stdin.isatty()
                    and not args.json
                ):
                    from .agents import settings

                    current = settings(graph).get("updates", "session")
                    selected = input(
                        f"Index updates [session / background / manual] (Enter = {current}): "
                    ).strip()
                    args.updates = selected or current
                    if args.updates not in ("session", "background", "manual"):
                        raise ValueError("Choose session, background or manual")
                result = setup(
                    graph,
                    getattr(args, "agents", None),
                    getattr(args, "updates", None),
                    remove=args.command == "uninstall",
                )
            elif args.command == "explore":
                from .mcp import explore

                result = explore(
                    graph, args.term, file=args.file, line=args.line, target=args.target
                )
            elif args.command == "publish":
                if not args.workspace:
                    raise ValueError("publish requires --workspace")
                result = graph.publish(args.directory, args.tenant, args.project)
            elif args.command == "index":
                options = dict(ref=args.ref, workers=args.workers, full=args.full)
                if not args.workspace:
                    # Existing agent registrations may explicitly name the private control store.
                    if args.no_project_marker:
                        options["project"] = False
                    elif not args.store:
                        options["project"] = True
                result = graph.index(**options)
                result["index_path"] = str(graph.db)
                if not args.workspace and graph.project:
                    if graph.db == graph.project.path:
                        result["project_directory"] = str(graph.project.folder)
                    elif graph.storage_warning:
                        print(f"Index saved at {graph.db}. Could not use .codewizh: {graph.storage_warning}",
                              file=sys.stderr)
            else:
                result = graph.query(
                    args.command,
                    getattr(args, "term", ""),
                    target=getattr(args, "target", None),
                    target_file=getattr(args, "target_file", None),
                    target_line=getattr(args, "target_line", None),
                    kind=getattr(args, "kind", None),
                    file=args.file,
                    line=getattr(args, "line", None),
                    cross_service=getattr(args, "cross_service", False),
                    symbol=getattr(args, "symbol", None),
                    depth=args.depth,
                    limit=args.limit,
                    check=args.check,
                )
                if args.command == "status":
                    result["index_path"] = str(graph.db)
                if args.output:
                    from .report import render

                    render(result, args.output, "json")
        if args.json or args.command in (
            "doctor",
            "index",
            "status",
            "context",
            "publish",
            "setup",
            "uninstall",
            "explore",
        ):
            print(
                json.dumps(
                    result, ensure_ascii=False, indent=None if args.command == "context" else 2
                )
            )
        else:
            for row in result["rows"]:
                print(
                    f"{row.get('file', '')}:{row.get('line', '')}  {row.get('qualified') or row.get('name') or row.get('reason')}"
                )
            for path in result["paths"]:
                for step in path["steps"]:
                    print(
                        f"  {step['from']} → {step['to']}  {step['file']}:{step['line']}  ({step['rule']})"
                    )
            if result.get("matched_origins") == 0:
                print("Starting symbol was not found in the index.")
            if args.command == "impact" and result["evidence"]:
                from .report import evidence_label

                print("Impact analysis limits")
                for edge in result["evidence"]:
                    print(
                        f"  {edge['file']}:{edge['line']}  {edge['label']}  ({evidence_label(edge)})"
                    )
            if result["changedOnDisk"]:
                print("Changed on disk: " + ", ".join(result["changedOnDisk"]), file=sys.stderr)
            if result["truncated"]:
                print("Result limited", file=sys.stderr)
        return 0
    except KeyboardInterrupt:
        print("Index or query interrupted", file=sys.stderr)
        return 130
    except Exception as err:
        import subprocess
        import zipfile

        if not isinstance(
            err,
            (OSError, ValueError, sqlite3.Error, subprocess.SubprocessError, zipfile.BadZipFile),
        ):
            raise
        print(f"codewizh: {err}", file=sys.stderr)
        return 2
