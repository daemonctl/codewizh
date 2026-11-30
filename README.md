# <img src="./codewizh-bee.svg" width="48" height="48" align="middle" alt=""> CodeWizh

CodeWizh is a local code intelligence tool for developers and coding agents.

[Explore the CodeWizh website](https://daemonctl.github.io/codewizh/) to follow an interactive code map and try example queries.

## Install CodeWizh 2.1.5

Choose one method for macOS 13+ on Apple Silicon or glibc 2.28+ Linux on x86-64 or ARM64.

### Shell installer

Install the recommended release:

```sh
curl -fsSL https://daemonctl.github.io/codewizh/install.sh | sh
```

To install an exact published version, pass `--version`. For example:

```sh
curl -fsSL https://daemonctl.github.io/codewizh/install.sh | sh -s -- --version 1.0.1
```

Choose a release on the installation page ([English](https://daemonctl.github.io/codewizh/?lang=en#install) or [Türkçe](https://daemonctl.github.io/codewizh/?lang=tr#install)) for its shell and pip commands, archives and checksums.

The installer selects the official archive for your machine, verifies its pinned SHA-256 and installs it for your user. Open a new terminal or run `"$HOME/.local/bin/codewizh" --version` immediately. When needed it adds the user bin directory to your shell profile. To keep your profile as it is, pass `sh -s -- --no-modify-path` after the pipe. To install offline, download the [installer](https://daemonctl.github.io/codewizh/install.sh) and your platform archive, then run `sh install.sh --archive-dir /path/to/downloads`.

### Homebrew

Homebrew installs the recommended version. To pin a release for a project or CI, use the shell installer or pip.

```sh
brew tap daemonctl/codewizh https://github.com/daemonctl/codewizh.git && brew install daemonctl/codewizh/codewizh
```

Homebrew verifies the same standalone archive. Run `codewizh --version` to confirm the installed version or `brew uninstall codewizh` to remove the formula.

### pip

Use an active Python 3.12+ virtual environment.

```sh
python -m pip install -r https://daemonctl.github.io/codewizh/install/v2.1.5.txt
```

The versioned requirements file selects a SHA-256-pinned wheel from this GitHub Release. It includes the CodeWizh language workers and installs PDF support and Python dependencies through pip. To create a new environment first, run `python3.12 -m venv .venv` and `. .venv/bin/activate`.

Run `codewizh doctor` to check the installation. In a project, `codewizh setup` registers Claude Code and Codex.

**Upgrading from 1.0.0.** Rerun the shell installer, run `brew update && brew upgrade daemonctl/codewizh/codewizh`, or install the pinned pip file in your existing virtual environment. Run `codewizh index` once per project to refresh the index. For Claude Code or Codex, also run `codewizh setup`. Services outside a workspace require `--allow-service-root DIR` before the command.

## Download CodeWizh v2.1.5

Download the archive **and** its SHA-256 file from the same row. Each archive includes Python, the language workers, and PDF support. Linux packages require glibc 2.28 or later.

| Platform | Archive | Checksum |
| --- | --- | --- |
| macOS 13+ · Apple Silicon | [codewizh-2.1.5-macos-arm64.tar.gz](https://github.com/daemonctl/codewizh/releases/download/v2.1.5/codewizh-2.1.5-macos-arm64.tar.gz) | [SHA-256](https://github.com/daemonctl/codewizh/releases/download/v2.1.5/codewizh-2.1.5-macos-arm64.tar.gz.sha256) |
| Linux · Intel or AMD x86-64 | [codewizh-2.1.5-linux-amd64.tar.gz](https://github.com/daemonctl/codewizh/releases/download/v2.1.5/codewizh-2.1.5-linux-amd64.tar.gz) | [SHA-256](https://github.com/daemonctl/codewizh/releases/download/v2.1.5/codewizh-2.1.5-linux-amd64.tar.gz.sha256) |
| Linux · ARM64 | [codewizh-2.1.5-linux-arm64.tar.gz](https://github.com/daemonctl/codewizh/releases/download/v2.1.5/codewizh-2.1.5-linux-arm64.tar.gz) | [SHA-256](https://github.com/daemonctl/codewizh/releases/download/v2.1.5/codewizh-2.1.5-linux-arm64.tar.gz.sha256) |

### Verify and run

Open a terminal in the folder containing both downloads. Run the block for your system. A successful checksum check prints `OK`, then the archive is extracted and the CLI prints `2.1.5`.

**macOS (Apple Silicon)**

```sh
bundle=codewizh-2.1.5-macos-arm64
shasum -a 256 -c "$bundle.tar.gz.sha256" &&
  tar -xzf "$bundle.tar.gz" &&
  export PATH="$PWD/$bundle/bin:$PATH" &&
  codewizh --version
```

**Linux (x86-64 or ARM64)**

```sh
case "$(uname -m)" in
  x86_64)        bundle=codewizh-2.1.5-linux-amd64 ;;
  aarch64|arm64) bundle=codewizh-2.1.5-linux-arm64 ;;
  *) printf 'Unsupported architecture: %s\n' "$(uname -m)" >&2; false ;;
esac &&
  sha256sum -c "$bundle.tar.gz.sha256" &&
  tar -xzf "$bundle.tar.gz" &&
  export PATH="$PWD/$bundle/bin:$PATH" &&
  codewizh --version
```

### Project SQLite index in v2.1.5

Run `codewizh index` inside a writable checkout. The active database is `.codewizh/index.sqlite3`. Use `codewizh status` to see its exact path. On upgrade, the first index reuses the previous user-state database. For external storage use `codewizh --store /absolute/path index`.

`files` counts eligible source and configuration files. The default budget is 12,000 files, 2 MiB per file and 48 MiB per snapshot. For larger repositories, `CODEWIZH_MAX_FILES=25000 codewizh index` raises the file budget (maximum 48,000).

### Project SQLite index in v2.1.3

Run `codewizh index` inside a writable checkout. The active database is `.codewizh/index.sqlite3`. Use `codewizh status` to see its exact path. On upgrade, the first index reuses the previous user-state database. For external storage use `codewizh --store /absolute/path index`.

`files` counts eligible source and configuration files. The default budget is 12,000 files, 2 MiB per file and 48 MiB per snapshot. For larger repositories, `CODEWIZH_MAX_FILES=25000 codewizh index` raises the file budget (maximum 48,000).

Starting with v2.1.5, `codewizh index` and `codewizh status` also work inside the project’s `.codewizh/` directory. If the terminal directory was moved to Trash, use `pwd -P` to check its physical location, then run `codewizh --repo /absolute/path/to/project index` to rebuild in the original checkout.

Starting with v2.1.4, `codewizh index` and `codewizh status` also work inside the project’s `.codewizh/` directory. If the terminal directory was moved to Trash, use `pwd -P` to check its physical location, then run `codewizh --repo /absolute/path/to/project index` to rebuild in the original checkout.

### Run your first query

In the same terminal, create a small example and ask which function calls `greet`.

```sh
demo=$(mktemp -d)
cat > "$demo/greeting.py" <<'PYTHON'
def greet():
    return "Hello"

def welcome():
    return greet()
PYTHON
codewizh --repo "$demo" index
codewizh --repo "$demo" callers greet
```

The result names `welcome` in `greeting.py`. To explore your own code, replace `"$demo"` with the path to your project and `greet` with one of its functions.

## Try it on a small repository

The Go example in this source repository registers `GET /records`. Its handler calls `ReadStore`, which calls `Clean`. From the root of this checkout, run the following commands to see where the route is declared and how it reaches `Clean`.

```sh
codewizh --repo examples/records index
codewizh --repo examples/records api
codewizh --repo examples/records path 'GET /records' Clean
codewizh --repo examples/records callers Clean
```

Replace `examples/records` with your own repository. Run `index` after edits to update the graph incrementally. Use `index --ref HEAD` to analyze a committed snapshot or `--store /path/to/indexes` before the command to choose where indexes are stored.

## Common queries

Index a repository, then follow a change from an HTTP endpoint through its handlers and callers to the tests that cover it. Results include source files, line numbers and the rules used to resolve each relationship.

The index lives in SQLite on your machine. You can query it from the command line, export a report, or connect a coding agent through the Model Context Protocol (MCP).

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

## Install from source

Use Python 3.12, Node.js 24 with npm, and Go 1.22 or later to build the package. Supported platforms are macOS 13 or later on Apple Silicon and Linux with glibc 2.28 or later on x86-64 or ARM64. Building downloads dependencies. The installed CLI can index and query code offline.

```sh
git clone --branch v2.1.5 https://github.com/daemonctl/codewizh.git
cd codewizh
python3.12 -m venv .venv
. .venv/bin/activate
python -m pip install '.[pdf]'
codewizh --version
codewizh doctor
```

The PDF extra installs the report renderer. For the CLI and HTML reports alone, use `python -m pip install .`.

## Issues and license

When reporting a bug, include your operating system, the output of `codewizh --version` and a small example that reproduces the issue. [Issue tracker](https://github.com/daemonctl/codewizh/issues)

CodeWizh is distributed under the [MIT License](LICENSE).
