# CodeWizh

CodeWizh is a local code intelligence tool for developers and coding agents. Index a repository, then follow a change from an HTTP endpoint through its handlers and callers to the tests that cover it. Results include source files, line numbers and the rules used to resolve each relationship.

The index lives in SQLite on your machine. You can query it from the command line, export a report, or connect a coding agent through the Model Context Protocol (MCP).

## Install from source

Use Python 3.12, Node.js 24 with npm, and Go 1.22 or later to build the package. Supported platforms are macOS 13 or later on Apple Silicon and Linux with glibc 2.28 or later on x86-64 or ARM64. Building downloads dependencies. The installed CLI can index and query code offline.

```sh
git clone https://github.com/daemonctl/codewizh.git
cd codewizh
python3.12 -m venv .venv
. .venv/bin/activate
python -m pip install '.[pdf]'
codewizh --version
codewizh doctor
```

The PDF extra installs the report renderer. For the CLI and HTML reports alone, use `python -m pip install .`.

## Try it on a small repository

The included Go example registers `GET /records`. Its handler calls `ReadStore`, which calls `Clean`. From the root of this checkout, run the following commands to see where the route is declared and how it reaches `Clean`.

```sh
codewizh --repo examples/records index
codewizh --repo examples/records api
codewizh --repo examples/records path 'GET /records' Clean
codewizh --repo examples/records callers Clean
```

Replace `examples/records` with your own repository. Run `index` after edits to update the graph incrementally. Use `index --ref HEAD` to analyze a committed snapshot or `--store /path/to/indexes` before the command to choose where indexes are stored.

## Common queries

| Question | Command inside an indexed repository |
| --- | --- |
| Where is this symbol defined? | `codewizh find ReadStore` |
| What calls this function? | `codewizh callers Clean` |
| Which code could this change affect? | `codewizh impact Clean` |
| Which tests are linked to this source file? | `codewizh tests store.go` |
| Has the source changed since indexing? | `codewizh status --check` |

Language adapters cover Python, Java, Go, JavaScript, TypeScript, C#, Kotlin, Rust, C and C++. The relationships available depend on the language and framework. Static analysis can leave a dynamic call unresolved. Inspect the evidence in an impact report when reviewing a change.

## Export a report

Save a query result once and render that snapshot in HTML or PDF.

```sh
codewizh --repo examples/records why 'GET /records' Clean --output records.json
codewizh report records.json --format html --output records.html
codewizh report records.json --format pdf --output records.pdf
```

## Use with Claude Code or Codex

From the repository you want to analyze, register the local MCP server with either or both clients.

```sh
codewizh setup --agents claude,codex --updates session
```

Setup writes the project's `.mcp.json` for Claude Code and `.codex/config.toml` for Codex. Open the project in your client and ask it to trace a symbol using CodeWizh. With session updates, the index refreshes while an agent session is running. To manage indexing yourself, choose `--updates manual`. To remove the agent configuration, run `codewizh uninstall` in the project.

## Issues and license

When reporting a bug, include your operating system, the output of `codewizh --version` and a small example that reproduces the issue. [Issue tracker](https://github.com/daemonctl/codewizh/issues)

CodeWizh is distributed under the [MIT License](LICENSE).
