"""Recover the three CodeWizh v1 wheels from their verified, already published archives."""
import argparse
import base64
import csv
import hashlib
import io
from pathlib import Path
import tarfile
import zipfile

TARGETS = {
    "macos-arm64": ("macosx_13_0_arm64", "0ed27d4bde4c68d876f7cf019aee6d3f02115d6122c3e288df9e74b7af240a59", "c7e9d0fa043c13dfff434a8a8730ace301f3729d97abaa8c8ee5c54fa019731e"),
    "linux-amd64": ("manylinux_2_28_x86_64", "0b202d19da69da5a9df380fc496a127ae285fe5f3be9d22746172d0fe0fc4e7b", "1831045e33ffd643fe7f843b6d3a51d26afe539fc3f07d5effb17a3364494de5"),
    "linux-arm64": ("manylinux_2_28_aarch64", "dfa62c83dd8f07084ab148da407513334236ac05fe8a0be0ae0819091fc33059", "bb9171d4bb9f820defb0ded5a5fe2908204fcb8469bf26eb20c96dbc3e44b02a"),
}
DIST = "codewizh-1.0.0.dist-info/"
INFO = ["licenses/LICENSE", "METADATA", "WHEEL", "entry_points.txt", "top_level.txt"]
STAMP = (2026, 11, 26, 17, 35, 38)


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def recover(target, archive, output):
    tag, archive_hash, wheel_hash = TARGETS[target]
    if digest(archive) != archive_hash:
        raise ValueError("Unexpected public archive digest")
    base = "codewizh-1.0.0-" + target + "/python/lib/python3.12/site-packages/"
    with tarfile.open(archive, "r|gz") as tar:
        payload = {}
        for member in tar:
            if not member.isfile() or not member.name.startswith(base):
                continue
            name = member.name[len(base):]
            if name.startswith("codewizh/"):
                parts = name.split("/")
                if not ((len(parts) == 2 and name.endswith(".py")) or (len(parts) == 3 and parts[1] == "_native")):
                    continue
            elif name not in [DIST + part for part in INFO]:
                continue
            payload[name] = tar.extractfile(member).read()
    files = sorted(n for n in payload if n.startswith("codewizh/") and "/_native/" not in n)
    files += sorted(n for n in payload if n.startswith("codewizh/_native/"))
    files += [DIST + part for part in INFO]
    out = output / f"codewizh-1.0.0-py3-none-{tag}.whl"
    records = io.StringIO(newline="")
    writer = csv.writer(records, lineterminator="\n")
    record = DIST + "RECORD"
    def write(z, name, data, mode):
        entry = zipfile.ZipInfo(name, STAMP)
        entry.create_system = 3
        entry.external_attr = (0o100000 | mode) << 16
        entry.compress_type = zipfile.ZIP_DEFLATED
        z.writestr(entry, data)
    with zipfile.ZipFile(out, "w") as z:
        for name in files:
            data = payload[name]
            path = "codewizh-1.0.0.data/purelib/" + name if name.startswith("codewizh/") else name
            write(z, path, data, 0o755 if name.endswith("/go-inspect") else 0o644)
            value = base64.urlsafe_b64encode(hashlib.sha256(data).digest()).rstrip(b"=").decode()
            writer.writerow((path, "sha256=" + value, len(data)))
        writer.writerow((record, "", ""))
        write(z, record, records.getvalue().encode(), 0o664)
    if digest(out) != wheel_hash:
        raise ValueError("Recovered wheel differs from the qualified original: " + out.name)
    print(out.name, wheel_hash)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archives", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    args.output.mkdir(exist_ok=True, parents=True)
    for target in TARGETS:
        recover(target, args.archives / f"codewizh-1.0.0-{target}.tar.gz", args.output)
