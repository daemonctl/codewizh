#!/bin/sh
# Install the published CodeWizh archive into the current user's account.
install_codewizh() (
    set -eu
    selected=2.1.5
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
                    --version) selected=${2#v} ;;
                    --prefix) prefix=$2 ;;
                    --bin-dir) bin_dir=$2 ;;
                    --archive-dir) archive_dir=$2 ;;
                esac
                shift 2 ;;
            --no-modify-path) modify_path=no; shift ;;
            --help)
                echo 'Usage: sh install.sh [--version VERSION] [--prefix DIR] [--bin-dir DIR] [--archive-dir DIR] [--no-modify-path]'
                echo 'Defaults to the recommended release. Use --version with an exact published tag or version.'
                exit 0 ;;
            *) fail "Unknown option: $1" ;;
        esac
    done
    case "$prefix" in /*) ;; *) fail '--prefix must be absolute' ;; esac
    case "$bin_dir" in /*) ;; *) fail '--bin-dir must be absolute' ;; esac
    case "$(uname -s)/$(uname -m)" in
        Darwin/arm64)
            target=macos-arm64
            [ "$(sw_vers -productVersion | cut -d. -f1)" -ge 13 ] || fail 'macOS 13 or later is required' ;;
        Linux/x86_64)
            target=linux-amd64 ;;
        Linux/aarch64|Linux/arm64)
            target=linux-arm64 ;;
        *) fail 'Supported platforms: macOS Apple Silicon, Linux x86-64 and Linux ARM64' ;;
    esac
    known=$(awk -v platform="$target" '$2==platform { print $1, $3 }' <<'CHECKSUMS'
1.0.0 linux-amd64 0b202d19da69da5a9df380fc496a127ae285fe5f3be9d22746172d0fe0fc4e7b
1.0.0 linux-arm64 dfa62c83dd8f07084ab148da407513334236ac05fe8a0be0ae0819091fc33059
1.0.0 macos-arm64 0ed27d4bde4c68d876f7cf019aee6d3f02115d6122c3e288df9e74b7af240a59
1.0.1 linux-amd64 a564c0034104608c98b95d10c87aed7ed9fa287049a3415b9c6f0c8c608caa07
1.0.1 linux-arm64 8d598291804f3e8e8b9aff55e3d369314057c24c483fd97c2bb5cbdc5423f565
1.0.1 macos-arm64 50bb55d5d0b3232422834a63376e2cd1cc7a1d74f8ad667bac356619b051099c
2.0.1 linux-amd64 279c36f355f27f5b930c44c9dbcf53bc48a2292488677ecd57634cbabb025852
2.0.1 linux-arm64 aaba2b6dd5b82981dcc1f6cbc6a9faa1fbe94b63ddc794e0294f2b27eea47831
2.0.1 macos-arm64 1f7482ed220877a08b98f7af041b6dbe8d916bf2defb4067e241162fdd5852d7
2.1.1 linux-amd64 46e37e1dc04bb33cc2de93c885d93bab7fc4403fab7b4d02ac8dbe7d859b0a91
2.1.1 linux-arm64 9c2fadb515902d0b4dcf41b883a58ee0fe22a1626ab04814c9f5d8928914e049
2.1.1 macos-arm64 ba754a991bc64262934c8961164c207a03453bcc1188ab59e471fb9e69e93c1f
2.1.2 linux-amd64 cabedda818571fe58146381f3a5abfbce7eb96ce70e49b50d8e67dec4813f844
2.1.2 linux-arm64 e03a788c01d954f355546f8322d7d8d665cbee2b79e46edf5b61e981e3847ad9
2.1.2 macos-arm64 78ff133c10db0a2671392df7f9c41ff3bc87bcd679364f71eae41c06708d292f
2.1.3 linux-amd64 12cbe33ca81a11bae055b6225780816d82d826933b7f7f4d1a674ab210bc44c1
2.1.3 linux-arm64 235a07d86f6b7491bdebb6a177cf2e04a5ea116b37199f4e3351d52bcd59e7e8
2.1.3 macos-arm64 5c2ebe3039fccd1d31cc05d527ca662fe3b8927856d8dfc5fc6a3b2717badc75
2.1.4 linux-amd64 4dc7684b88f0ec0a071517cee44d5ec9189b4e65d914902db196181d0c935ec5
2.1.4 linux-arm64 c5129f4c4f83e2ddf98b47ad885bc05d5ffc93b1e8aa908d99e9d07f6964a1da
2.1.4 macos-arm64 9f689bd9d10427185397784e6372a4531cb81f28021e73a8540cdc31459a5237
2.1.5 linux-amd64 686028859017d6c100bf36ac6d730d4a399f9e9cdc817d36bf47a6e03c0399b1
2.1.5 linux-arm64 5a2ac118df95aea356ef708f61b7cb1eb1cbc166bd43b1d56b1c79cfb3ad7e4f
2.1.5 macos-arm64 319d4a914cbeabea4b6b16c8611e2119df18aa4d8c46af457bc19429dcc8600d
2.2.2 linux-amd64 c15c700f403e2fedef5764e335d977cd1689c61b4de57ce906199ea1e82e4b24
2.2.2 linux-arm64 3f91e5c3b0b02d043693cc66aa0614a61d7ec64bd80167c0fe072abd96f57efb
2.2.2 macos-arm64 3647172d16174ef81e547d0a388c4cbb9cc4ecb7670c7e2809be82567e342ef8
2.3.1 linux-amd64 a5f14f911e185f7bab1673c8573495cbe447919e2401da8dbc54b4d3b1f5dd37
2.3.1 linux-arm64 2c7072cb46ea798bde692e97d07cb634bf9c2305f3ec49a259ea591e722d5725
2.3.1 macos-arm64 5f0b34d14e4b44271516788a6d3c8d88d9fb93e02b4de3e12f1f79b464c8bd44
CHECKSUMS
    )
    case "$selected" in ''|*[!0-9.rc-]*) fail "Invalid release version: $selected" ;; esac
    # Only use a tag and digest from the verified release list for the download.
    match=$(printf '%s\n' "$known" | awk -v selected="$selected" '{
        number=$1; sub(/-rc\./, "rc", number)
        if (selected==$1 || selected==number) print $1, $2
    }')
    [ -n "$match" ] || fail "No verified $target package for version $selected"
    tag_suffix=${match%% *}
    hash=${match#* }
    version=$(printf '%s\n' "$tag_suffix" | sed 's/-rc\./rc/')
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
    archive=$stage/$package.tar.gz
    if [ -n "$archive_dir" ]; then
        cp "$archive_dir/$package.tar.gz" "$archive"
    else
        curl -fsSL --proto '=https' --proto-redir '=https' --retry 2 \
            "https://github.com/daemonctl/codewizh/releases/download/v$tag_suffix/$package.tar.gz" -o "$archive"
    fi
    if command -v sha256sum >/dev/null 2>&1; then
        actual=$(sha256sum < "$archive")
    else
        actual=$(shasum -a 256 < "$archive")
    fi
    [ "${actual%% *}" = "$hash" ] || fail 'Archive SHA-256 does not match the published package'
    tar -xzf "$archive" -C "$stage"
    "$stage/$package/python/bin/python3" -I - "$stage/$package" "$prefix" "$bin_dir" "$hash" "$modify_path" "$version" "$target" "$known" <<'PYTHON'
import fcntl
import os
import shlex
import sys
import tempfile
from pathlib import Path

staged, prefix, bindir = map(Path, sys.argv[1:4])
digest, modify_path, version, platform, known = sys.argv[4:]
release = prefix / "releases" / staged.name
launcher = bindir / "codewizh"
bindir.mkdir(parents=True, exist_ok=True)
with (prefix / "install.lock").open("a") as lock:
    fcntl.flock(lock, fcntl.LOCK_EX)
    target = release / "bin/codewizh"
    if os.path.lexists(launcher):
        owned = False
        if launcher.is_symlink():
            for row in known.splitlines():
                old_tag, expected = row.split()
                old_version = old_tag.replace("-rc.", "rc")
                previous = prefix / "releases" / f"codewizh-{old_version}-{platform}"
                previous_cli = previous / "bin/codewizh"
                if os.readlink(launcher) != str(previous_cli):
                    continue
                marker = previous / ".archive-sha256"
                owned = (not previous.is_symlink() and previous_cli.is_file()
                         and not marker.is_symlink() and marker.is_file()
                         and marker.read_text().strip() == expected)
                break
        if not owned:
            sys.exit(f"Another installation owns {launcher}. Choose --bin-dir or use its package manager.")
    if release.is_symlink():
        sys.exit(f"Unexpected symlink at {release}")
    if release.exists():
        marker = release / ".archive-sha256"
        if marker.is_symlink() or not marker.is_file() or marker.read_text().strip() != digest or not target.is_file():
            sys.exit(f"Existing package differs at {release}")
    else:
        (staged / ".archive-sha256").write_text(digest + "\n")
        staged.rename(release)
    with tempfile.TemporaryDirectory(dir=bindir) as temp:
        link = Path(temp) / "codewizh"
        link.symlink_to(target)
        os.replace(link, launcher)
    print(f"Installed CodeWizh {version} at {launcher}")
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
