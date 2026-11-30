#!/bin/sh
# Offline, user-scoped install. Supply the publisher's public key out of band.
set -eu
if [ "$#" -lt 4 ] || [ "$#" -gt 5 ]; then
  echo "usage: install.sh ARCHIVE SHA256SUMS SHA256SUMS.sig TRUSTED_PUBLIC_KEY [PREFIX]" >&2
  exit 2
fi
archive=$1
manifest=$2
signature=$3
key=$4
prefix=${5:-"$HOME/.local/share/codewizh"}
case "$(uname -s)/$(uname -m)" in
  Darwin/arm64) target=macos-arm64 ;;
  Linux/aarch64|Linux/arm64) target=linux-arm64 ;;
  Linux/x86_64) target=linux-amd64 ;;
  *) echo "Unsupported platform" >&2; exit 1 ;;
esac
name=$(basename "$archive")
case "$name" in codewizh-[0-9]*-"$target".tar.gz) ;; *) echo "Archive does not match $target" >&2; exit 1 ;; esac
umask 077
mkdir -p "$prefix/releases"
tmp=$(mktemp -d "$prefix/releases/.staging.XXXXXX")
trap 'rm -rf "$tmp"' EXIT
cp "$manifest" "$tmp/SHA256SUMS"
openssl dgst -sha256 -verify "$key" -signature "$signature" "$tmp/SHA256SUMS" >/dev/null
expected=$(awk -v name="$name" '$2 == name {print $1}' "$tmp/SHA256SUMS")
cp "$archive" "$tmp/archive.tar.gz"
actual=$(openssl dgst -sha256 "$tmp/archive.tar.gz" | awk '{print $NF}')
[ "$expected" = "$actual" ] || { echo "Archive digest mismatch" >&2; exit 1; }
tar -xzf "$tmp/archive.tar.gz" -C "$tmp"
release=${name%.tar.gz}
"$tmp/$release/python/bin/python3" -I - "$prefix" "$tmp/$release" "$release" "$actual" <<'PY'
import fcntl, os, sys
from pathlib import Path
prefix,src=map(lambda s:Path(s).resolve(),sys.argv[1:3])
name,sha=sys.argv[3:]
with (prefix/"install.lock").open("a") as lock:
    fcntl.flock(lock,fcntl.LOCK_EX)
    dst=prefix/"releases"/name
    (src/".archive-sha256").write_text(sha)
    if dst.exists():
        if dst.is_symlink() or (dst/".archive-sha256").read_text()!=sha:
            raise SystemExit("Different archive already installed under this release name")
    else:
        os.rename(src,dst)
    (prefix/"bin").mkdir(exist_ok=True)
    for path,target in ((prefix/"bin/codewizh","../current/bin/codewizh"),(prefix/"current","releases/"+name)):
        if path.exists() and not path.is_symlink():raise SystemExit(f"Existing unmanaged path: {path}")
        pending=src.parent/("link-"+path.name)
        pending.symlink_to(target)
        os.replace(pending,path)
print(prefix/"bin/codewizh")
PY
