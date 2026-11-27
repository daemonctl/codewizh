#!/bin/sh
# Self-contained bootstrap and the installed project-aware launcher.
set -eu
fail() { echo "codewizh: $*" >&2; exit 2; }

if [ "$(basename "$0")" = codewizh ] && [ "${1:-}" != --install-package ]; then
    launcher=$(realpath "$0")
    prefix=$(dirname "$(dirname "$launcher")")
    exec "$prefix/current/python/bin/python3" -I -c '
import argparse, os, re, stat, subprocess, sys, tempfile
from pathlib import Path

launcher = Path(sys.argv[1])
prefix = launcher.parent.parent
args = sys.argv[2:]
root = Path.cwd()
pos = 0
store = None
store_option = None
while pos < len(args):
    start = pos
    flag, equal, value = args[pos].partition("=")
    if flag not in ("--repo", "--workspace", "--allow-service-root", "--store", "--scope"):
        break
    if not equal:
        pos += 1
        if pos >= len(args):
            raise SystemExit("Missing argument for " + flag)
        value = args[pos]
    if flag in ("--repo", "--workspace"):
        root = Path(value).resolve()
        if root.is_file():
            root = root.parent
    elif flag == "--store":
        store = Path(os.path.abspath(value))
        store_option = slice(start, pos + 1)
    pos += 1
anchor = root
pin = None
for folder in (root, *root.parents):
    candidate = folder / ".codewizh-version"
    if candidate.is_symlink():
        raise SystemExit("Refusing a symlinked version pin")
    if candidate.is_file():
        pin = candidate
        break
    if (folder / ".git").exists():
        anchor = folder
        break
target = (prefix / "current").resolve().name.rsplit("-", 2)[-2:]
def engine(version):
    if not re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+(?:(?:-rc\.|rc)[0-9]+)?", version):
        raise SystemExit("Expected an exact CodeWizh version")
    return prefix / "releases" / ("codewizh-" + version.replace("-rc.", "rc") + "-" + "-".join(target))

if args[pos:pos+1] == ["use"]:
    parser = argparse.ArgumentParser(prog="codewizh use")
    parser.add_argument("version")
    parser.add_argument("--source")
    parser.add_argument("--trusted-key")
    select = parser.parse_args(args[pos+1:])
    destination = engine(select.version)
    if not (destination / ".archive-sha256").is_file():
        cmd = ["/bin/sh", str(launcher), "--install-package", "--prefix", str(prefix), "--keep-default", "--version", select.version]
        for flag, value in (("--source", select.source), ("--trusted-key", select.trusted_key)):
            if value:
                cmd.extend([flag,value])
        if subprocess.run(cmd).returncode:
            raise SystemExit("Version installation failed; existing pin retained")
    pin = pin or (anchor / ".codewizh-version")
    if not pin.parent.is_dir():
        raise SystemExit("Project directory does not exist")
    with tempfile.NamedTemporaryFile(mode="w", dir=pin.parent, delete=False) as stream:
        stream.write(select.version + "\n")
        stream.flush()
        os.fsync(stream.fileno())
    os.replace(stream.name, pin)
    print(f"{pin}: {select.version}")
    raise SystemExit(0)

directory = prefix / "current"
if pin:
    if pin.stat().st_size > 64:
        raise SystemExit("Invalid CodeWizh version pin")
    version = pin.read_text().strip()
    directory = engine(version)
    if not (directory / ".archive-sha256").is_file():
        raise SystemExit(f"CodeWizh {version} is missing. Run codewizh use {version}")
# Agent registrations name the private store explicitly. Older pinned engines
# otherwise index in the checkout when invoked from the terminal.
if args[pos:] and not args[pos].startswith("-"):
    state = Path(os.environ.get("XDG_STATE_HOME", ""))
    if not state.is_absolute():
        state = Path.home() / ".local/state"
    private = state.resolve() / "codewizh"
    if store in (None, root / ".codewizh", private):
        try:
            info = private.lstat()
        except FileNotFoundError:
            pass
        else:
            if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o077:
                raise SystemExit("Expected a private, user-owned index directory at " + str(private))
        args[store_option or slice(pos, pos)] = ["--store", str(private)]

python = directory / "python/bin/python3"
program = "import sys; sys.argv.pop(0); from codewizh.cli import main; sys.exit(main())"
os.execv(python, [str(python), "-I", "-c", program, str(launcher), *args])
' "$launcher" "$@"
fi

if [ "${1:-}" = --install-package ]; then shift; fi
prefix=${CODEWIZH_PREFIX:-"$HOME/.local/share/codewizh"}
source_url=${CODEWIZH_RELEASE_SOURCE:-}
key=${CODEWIZH_TRUSTED_KEY:-}
keep=no
version=
archive=
expected=
case "${1:-}" in
    --*) while [ "$#" -gt 0 ]; do
        case "$1" in
            --version|--prefix|--source|--trusted-key)
                [ "$#" -ge 2 ] || fail "Missing value for $1"
                case "$1" in
                    --version) version=$2 ;;
                    --prefix) prefix=$2 ;;
                    --source) source_url=$2 ;;
                    --trusted-key) key=$2 ;;
                esac
                shift 2 ;;
            --keep-default) keep=yes; shift ;;
            *) fail "Unknown installer option $1" ;;
        esac
    done ;;
    *) [ "$#" -ge 4 ] && [ "$#" -le 5 ] || fail 'Use --version VERSION [--source URL_OR_DIRECTORY] [--trusted-key KEY] [--prefix DIR]'
       archive=$1; manifest=$2; signature=$3; key=$4; prefix=${5:-"$prefix"} ;;
esac
case "$(uname -s)/$(uname -m)" in
    Darwin/arm64) target=macos-arm64 ;;
    Linux/aarch64|Linux/arm64) target=linux-arm64 ;;
    Linux/x86_64) target=linux-amd64 ;;
    *) fail "Unsupported platform" ;;
esac
umask 077
mkdir -p "$prefix/releases"
tmp=$(mktemp -d "$prefix/releases/.staging.XXXXXXXX")
trap 'rm -rf "$tmp"' EXIT
cp "$0" "$tmp/launcher.sh"
if [ -z "$source_url" ] && [ -f "$prefix/release-source" ]; then source_url=$(cat "$prefix/release-source"); fi
source_url=${source_url:-https://github.com/daemonctl/codewizh/releases/download}
if [ -z "$key" ] && [ -f "$prefix/release-key.pem" ]; then key=$prefix/release-key.pem; fi
fetch() {
    case "$source_url" in
        https://*) curl -fsSL --proto '=https' --proto-redir '=https' --retry 2 "$source_url/$tag/$1" -o "$tmp/$1" ;;
        gh://*) gh release download "$tag" --repo "${source_url#gh://}" --pattern "$1" --dir "$tmp" ;;
        *) if [ -f "$source_url/$tag/$1" ]; then cp "$source_url/$tag/$1" "$tmp/$1"
           else cp "$source_url/$1" "$tmp/$1"; fi ;;
    esac
}
if [ -z "$archive" ]; then
    case "$version" in ''|*[!0-9.rc-]*) fail "Invalid version" ;; esac
    printf '%s\n' "$version" | grep -Eq '^[0-9]+\.[0-9]+\.[0-9]+((-rc\.|rc)[0-9]+)?$' || fail "Expected an exact version"
    normalized=$(printf '%s' "$version" | sed 's/-rc\./rc/')
    tag=v$(printf '%s' "$normalized" | sed 's/rc/-rc./')
    name=codewizh-$normalized-$target.tar.gz
    case "$source_url" in
        https://*|gh://*) : ;;
        *) [ -d "$source_url" ] || fail "Mirror does not exist"; source_url=$(cd "$source_url" && pwd -P) ;;
    esac
    fetch "$name"
    archive=$tmp/$name
    if [ "$normalized" = 1.0.0 ]; then
        case "$target" in
            macos-arm64) expected=0ed27d4bde4c68d876f7cf019aee6d3f02115d6122c3e288df9e74b7af240a59 ;;
            linux-amd64) expected=0b202d19da69da5a9df380fc496a127ae285fe5f3be9d22746172d0fe0fc4e7b ;;
            linux-arm64) expected=dfa62c83dd8f07084ab148da407513334236ac05fe8a0be0ae0819091fc33059 ;;
        esac
    else
        [ -f "$key" ] || fail "A trusted publisher key is required"
        fetch SHA256SUMS
        fetch SHA256SUMS.sig
        signature=$tmp/SHA256SUMS.sig
        manifest=$tmp/SHA256SUMS
    fi
else
    name=$(basename "$archive")
    case "$name" in codewizh-[0-9]*-"$target".tar.gz) ;; *) fail "Archive does not match $target" ;; esac
    cp "$archive" "$tmp/archive.tar.gz"
    cp "$manifest" "$tmp/SHA256SUMS"
    cp "$signature" "$tmp/SHA256SUMS.sig"
    archive=$tmp/archive.tar.gz
    manifest=$tmp/SHA256SUMS
    signature=$tmp/SHA256SUMS.sig
fi
if [ -n "$key" ]; then
    cp "$key" "$tmp/publisher.pem"
    key=$tmp/publisher.pem
fi
if [ -z "${expected:-}" ]; then
    openssl dgst -sha256 -verify "$key" -signature "$signature" "$manifest" >/dev/null
    expected=$(awk -v n="$name" '$2==n {print $1}' "$manifest")
fi
actual=$(openssl dgst -sha256 "$archive" | awk '{print $NF}')
[ "$expected" = "$actual" ] || fail "Archive digest mismatch"
release=${name%.tar.gz}
tar -xzf "$archive" -C "$tmp"
"$tmp/$release/python/bin/python3" -I - "$prefix" "$tmp/$release" "$actual" "$tmp/launcher.sh" "$source_url" "$key" "$keep" <<'PY'
import fcntl, os, sys
from pathlib import Path

prefix, staged = map(lambda p: Path(p).resolve(), sys.argv[1:3])
digest, bootstrap, source, key, keep = sys.argv[3:]
launcher = prefix / "bin/codewizh"
current = prefix / "current"
destination = prefix / "releases" / staged.name
with (prefix / "install.lock").open("a") as lock:
    fcntl.flock(lock, fcntl.LOCK_EX)
    if current.exists() and not current.is_symlink():
        raise SystemExit("Existing unmanaged current path")
    program = Path(bootstrap).read_bytes()
    if launcher.is_symlink() and os.readlink(launcher) != "../current/bin/codewizh":
        raise SystemExit("Existing unmanaged launcher symlink")
    if launcher.exists() and not launcher.is_symlink() and not launcher.read_bytes().startswith(b"#!/bin/sh\n# Self-contained bootstrap"):
        raise SystemExit("Existing unmanaged launcher")
    public_key = Path(key).read_bytes() if key else None
    if destination.exists():
        if destination.is_symlink() or (destination/".archive-sha256").read_text() != digest:
            raise SystemExit("Different archive already exists under this version")
    else:
        (staged / ".archive-sha256").write_text(digest)
        os.rename(staged, destination)
    launcher.parent.mkdir(exist_ok=True)
    def replace_file(path, content, mode):
        pending = staged.parent / ("new-" + path.name)
        pending.write_bytes(content)
        pending.chmod(mode)
        os.replace(pending, path)
    if keep != "yes" or not current.exists():
        pending = staged.parent / "new-current"
        pending.symlink_to("releases/" + destination.name)
        os.replace(pending, current)
        replace_file(prefix/"release-source", source.encode(), 0o600)
        if public_key:
            replace_file(prefix/"release-key.pem", public_key, 0o600)
    replace_file(launcher, program, 0o755)
print(launcher)
PY
