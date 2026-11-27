#!/bin/sh
# Install the published CodeWizh 1.0.0 archive into the current user's account.
install_codewizh() (
    set -eu
    version=1.0.0
    prefix=${XDG_DATA_HOME:-"$HOME/.local/share"}/codewizh
    bin_dir=$HOME/.local/bin
    modify_path=yes
    archive_dir=
    fail() { printf 'CodeWizh: %s\n' "$*" >&2; exit 1; }
    while [ "$#" -gt 0 ]; do
        case "$1" in
            --version|--prefix|--bin-dir|--archive-dir)
                [ "$#" -ge 2 ] && [ -n "$2" ] || fail "Missing value for $1"
                case "$1" in
                    --version) [ "${2#v}" = "$version" ] || fail "This installer provides version $version" ;;
                    --prefix) prefix=$2 ;;
                    --bin-dir) bin_dir=$2 ;;
                    --archive-dir) archive_dir=$2 ;;
                esac
                shift 2 ;;
            --no-modify-path) modify_path=no; shift ;;
            --help) echo 'Usage: sh install.sh [--version 1.0.0] [--prefix DIR] [--bin-dir DIR] [--archive-dir DIR] [--no-modify-path]'; exit 0 ;;
            *) fail "Unknown option: $1" ;;
        esac
    done
    case "$prefix" in /*) ;; *) fail '--prefix must be absolute' ;; esac
    case "$bin_dir" in /*) ;; *) fail '--bin-dir must be absolute' ;; esac
    case "$(uname -s)/$(uname -m)" in
        Darwin/arm64)
            target=macos-arm64
            hash=0ed27d4bde4c68d876f7cf019aee6d3f02115d6122c3e288df9e74b7af240a59
            [ "$(sw_vers -productVersion | cut -d. -f1)" -ge 13 ] || fail 'macOS 13 or later is required' ;;
        Linux/x86_64)
            target=linux-amd64
            hash=0b202d19da69da5a9df380fc496a127ae285fe5f3be9d22746172d0fe0fc4e7b ;;
        Linux/aarch64|Linux/arm64)
            target=linux-arm64
            hash=dfa62c83dd8f07084ab148da407513334236ac05fe8a0be0ae0819091fc33059 ;;
        *) fail 'Supported platforms: macOS Apple Silicon, Linux x86-64 and Linux ARM64' ;;
    esac
    if [ "${target#linux-}" != "$target" ]; then
        libc=$(getconf GNU_LIBC_VERSION 2>/dev/null || true)
        printf '%s\n' "$libc" | awk '$1=="glibc" {split($2,v,"."); ok=(v[1]>2 || (v[1]==2 && v[2]>=28))} END {exit !ok}' || fail 'Linux requires glibc 2.28 or later'
    fi
    umask 077
    mkdir -p "$prefix/releases"
    stage=$(mktemp -d "$prefix/releases/.install.XXXXXXXX")
    trap 'rm -rf "$stage"' EXIT
    trap 'exit 1' HUP INT TERM
    package=codewizh-$version-$target
    if [ -n "$archive_dir" ]; then
        archive=$archive_dir/$package.tar.gz
    else
        archive=$stage/$package.tar.gz
        curl -fsSL --proto '=https' --proto-redir '=https' --retry 2 \
            "https://github.com/daemonctl/codewizh/releases/download/v$version/$package.tar.gz" -o "$archive"
    fi
    if command -v sha256sum >/dev/null 2>&1; then
        actual=$(sha256sum < "$archive")
    else
        actual=$(shasum -a 256 < "$archive")
    fi
    [ "${actual%% *}" = "$hash" ] || fail 'Archive SHA-256 does not match the published package'
    tar -xzf "$archive" -C "$stage"
    "$stage/$package/python/bin/python3" -I - "$stage/$package" "$prefix" "$bin_dir" "$hash" "$modify_path" <<'PYTHON'
import fcntl
import os
import shlex
import sys
import tempfile
from pathlib import Path

staged, prefix, bindir = map(Path, sys.argv[1:4])
digest, modify_path = sys.argv[4:]
release = prefix / "releases" / staged.name
launcher = bindir / "codewizh"
bindir.mkdir(parents=True, exist_ok=True)
with (prefix / "install.lock").open("a") as lock:
    fcntl.flock(lock, fcntl.LOCK_EX)
    target = release / "bin/codewizh"
    if os.path.lexists(launcher) and not (launcher.is_symlink() and launcher.resolve() == target.resolve()):
        sys.exit(f"Another installation owns {launcher}. Choose --bin-dir or use its package manager.")
    if release.is_symlink():
        sys.exit(f"Unexpected symlink at {release}")
    if release.exists():
        marker = release / ".archive-sha256"
        if not marker.is_file() or marker.read_text().strip() != digest or not target.is_file():
            sys.exit(f"Existing package differs at {release}")
    else:
        (staged / ".archive-sha256").write_text(digest + "\n")
        staged.rename(release)
    with tempfile.TemporaryDirectory(dir=bindir) as temp:
        link = Path(temp) / "codewizh"
        link.symlink_to(target)
        os.replace(link, launcher)
    print(f"Installed CodeWizh 1.0.0 at {launcher}")
    if str(bindir) not in os.environ.get("PATH", "").split(os.pathsep):
        home = Path.home()
        shell = Path(os.environ.get("SHELL", "")).name
        profile = None
        line = 'export PATH="$HOME/.local/bin:$PATH"'
        if modify_path == "yes" and bindir == home / ".local/bin":
            if shell == "zsh":
                profile = Path(os.environ.get("ZDOTDIR") or home) / ".zshrc"
            elif shell == "bash":
                if sys.platform == "darwin":
                    profile = next((home / n for n in (".bash_profile", ".bash_login", ".profile") if (home / n).is_file()), home / ".bash_profile")
                else:
                    profile = home / ".bashrc"
            elif shell in {"sh", "dash", "ksh"}:
                profile = home / ".profile"
            elif shell == "fish":
                profile = Path(os.environ.get("XDG_CONFIG_HOME") or home / ".config") / "fish/conf.d/codewizh-path.fish"
                line = 'fish_add_path "$HOME/.local/bin"'
        if profile is not None:
            try:
                profile.parent.mkdir(parents=True, exist_ok=True)
                with profile.open("a+", encoding="utf-8", errors="surrogateescape") as stream:
                    fcntl.flock(stream, fcntl.LOCK_EX)
                    stream.seek(0)
                    if line not in stream.read().splitlines():
                        stream.write("\n# CodeWizh CLI\n" + line + "\n")
                print(f"Open a new terminal to use codewizh. PATH is configured in {profile}.")
            except OSError as exc:
                print(f"Could not configure {profile}: {exc}", file=sys.stderr)
        print("For this terminal: export PATH=" + shlex.quote(str(bindir)) + ':"$PATH"')
PYTHON
)
install_codewizh "$@"
