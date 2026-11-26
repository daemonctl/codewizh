"""Build the JavaScript and Java workers and the platform Go binary, with notices."""

import json
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
JS = ROOT / "native/js"


def build(out):
    out.mkdir(parents=True, exist_ok=True)
    esbuild = JS / "node_modules/.bin/esbuild"
    if not esbuild.exists():
        subprocess.run(
            ["npm", "ci", "--ignore-scripts", "--no-audit", "--no-fund"], cwd=JS, check=True
        )
    for worker in ("javascript", "ecmascript", "java"):
        subprocess.run(
            [
                esbuild,
                f"{worker}.mjs",
                "--bundle",
                "--platform=node",
                "--format=cjs",
                "--target=node24",
                "--log-level=warning",
                "--outfile=" + str(out / (worker + ".cjs")),
            ],
            cwd=JS,
            check=True,
        )
    go = os.environ.get("CODEWIZH_BUILD_GO", "go")
    env = {
        **os.environ,
        "GO111MODULE": "on",
        "CGO_ENABLED": "0",
        "GOWORK": "off",
        "GOTOOLCHAIN": "local",
        "GOPROXY": "off",
    }
    subprocess.run(
        [
            go,
            "build",
            "-p",
            "2",
            "-buildvcs=false",
            "-trimpath",
            "-ldflags=-s -w",
            "-o",
            str(out / "go-inspect"),
            ".",
        ],
        cwd=ROOT / "native/go",
        env=env,
        check=True,
    )
    notices = [(ROOT / "native/NOTICE").read_text(), (ROOT / "LICENSE").read_text()]
    goroot = Path(subprocess.check_output([go, "env", "GOROOT"], text=True).strip())
    notices.extend(["Go standard library", (goroot / "LICENSE").read_text()])
    lock = json.loads((JS / "package-lock.json").read_text())
    for path, entry in sorted(lock["packages"].items()):
        if not path or entry.get("dev"):
            continue
        licenses = sorted(
            p
            for p in (JS / path).iterdir()
            if p.is_file()
            and p.name.lower().startswith(
                ("license", "licence", "notice", "thirdpartynotice", "copyright")
            )
        )
        if not licenses and path == "node_modules/esrecurse":
            header = (JS / path / "esrecurse.js").read_text().partition("*/")[0]
            if "Redistribution and use" in header and "DISCLAIMED" in header:
                notices.extend([path + " " + entry["version"], header + "*/"])
                continue
        if not licenses:
            raise RuntimeError(f"License missing for {path}")
        notices.extend(
            [path + " " + entry["version"], *(p.read_text(errors="replace") for p in licenses)]
        )
    (out / "THIRD-PARTY.txt").write_text("\n\n".join(notices))


if __name__ == "__main__":
    build(Path(sys.argv[1]).resolve())
