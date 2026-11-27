"""Render a frozen review without executing project content."""

from html import escape
from pathlib import Path

from .report import write_atomic


def summary(data):
    a = data["architecture"]
    return [
        ("Revisions", data["base"] + " → " + data["head"]),
        *(
            [("Deployment inventory commit", data["inventory_commit"])]
            if data.get("inventory_commit")
            else []
        ),
        ("Files / symbols", f"{len(data['files'])} / {len(data['changes'])}"),
        ("CI evidence", data["ci"]),
        ("Business criteria evaluated", str(len(data["conditions"]))),
        ("Architecture rules evaluated", str(len(a["rules"]))),
        (
            "Parser diagnostics (base / head)",
            f"{data['diagnostics']['base']} / {data['diagnostics']['head']}",
        ),
        ("New architecture violations", str(len(a["new"]))),
        (
            "Review coverage",
            "bounded / partial"
            if data["impact_truncated"]
            else "within configured traversal limits",
        ),
    ]


def sections(data):
    if plan := data.get("test_plan"):
        yield (
            "Test selection",
            ["Run", "Reasons for full suite", "Head CI"],
            [[plan["strategy"], ", ".join(plan["fallback_reasons"]) or "—", plan["ci_status"]]],
        )
        yield (
            "Recommended tests",
            ["Test", "Head declaration", "Why selected", "Observed on head"],
            [
                [
                    f"{t['name']} ({t['id']})"
                    if t.get("name") and t["name"] not in t["id"] else t["id"],
                    f"{t['file']}:{t['line']}",
                    ", ".join(
                        f"{r['revision']} {r['file']}:{r['line']} ({r['symbol']})"
                        for r in t["reasons"]
                    ),
                    t["execution"],
                ]
                for t in plan["tests"]
            ],
        )
    if progress := data.get("progress"):
        yield (
            "Impact progress",
            ["Completed jobs", "All jobs", "Stop reason", "Selected API"],
            [
                [
                    progress["completed"],
                    progress["total"],
                    progress["reason"] or "complete",
                    progress["focus"] or "all",
                ]
            ],
        )
        yield (
            "API progress",
            ["API", "State", "Completed jobs", "All jobs", "Graph pages read"],
            [
                [r["route"], r["state"], r["completed"], r["total"], r.get("pages_processed", 0)]
                for r in progress["routes"]
            ],
        )
    if coverage := data.get("line_coverage"):
        yield (
            "Coverage inputs",
            ["Provider", "Commit", "Status"],
            [
                [s.get("provider", "—"), s.get("commit", "—"), s["status"]]
                for s in coverage["receipts"]
            ],
        )
        yield (
            "Changed-line coverage",
            ["Head source", "Execution", "Test body observed", "Branches (covered / missed)"],
            [
                [
                    f"{r['file']}:{r['line']}",
                    r["state"],
                    ", ".join(r["tests"]) or "—",
                    f"{b['covered']} / {b['missed']}" if (b := r.get("branches")) else "—",
                ]
                for r in coverage["lines"]
            ],
        )
    conditions = []
    for row in data["conditions"]:
        test = row["after"]["test"]["symbol"] or row["before"]["test"]["symbol"]
        conditions.append(
            [
                row["flow"],
                row["criterion"],
                row["state"],
                ", ".join(row["reasons"]) or "—",
                " → ".join(
                    f"{h['file']}:{h['line']}"
                    for side in ("before", "after")
                    if (h := row[side]["handler"]["symbol"])
                )
                or "—",
                row["execution"],
                f"{test['file']}:{test['line']}" if test else "—",
            ]
        )
    impacts = []
    for row in data["changes"]:
        for side in ("before", "after"):
            node = row[side]
            if not node:
                continue
            for item in row.get(side + "_impact", []):
                target = item["symbol"]
                path = " → ".join(f"{s['file']}:{s['line']} ({s['rule']})" for s in item["path"])
                impacts.append(
                    [
                        side,
                        node["qualified"],
                        target["name"],
                        f"{target['file']}:{target['line']}",
                        path,
                        item.get("execution", "—"),
                    ]
                )
    yield (
        "Changed files",
        ["Path", "Change"],
        [
            [(r["previous_file"] + " → " if "previous_file" in r else "") + r["file"], r["change"]]
            for r in data["files"]
        ],
    )
    yield (
        "Changed symbols",
        ["Change", "Base declaration", "Head declaration"],
        [
            [
                r["change"],
                *(
                    f"{n['qualified']} · {n['file']}:{n['line']}" if n else "—"
                    for n in (r["before"], r["after"])
                ),
            ]
            for r in data["changes"]
        ],
    )
    yield (
        "Business acceptance",
        ["Flow", "Criterion", "Impact", "Reasons", "Handler (base → head)", "Head CI", "Test"],
        conditions,
    )
    yield (
        "Affected APIs and tests",
        ["Revision", "Changed symbol", "Affected", "Declaration", "Evidence path", "CI"],
        impacts,
    )
    violations = []
    for state in ("new", "existing", "resolved"):
        for v in data["architecture"][state]:
            violations.append(
                [
                    state,
                    v["rule"],
                    v["caller"],
                    f"{v['caller_file']}:{v['call_line']}",
                    v["callee"],
                    f"{v['callee_file']}:{v['declaration_line']}",
                ]
            )
    yield (
        "Architecture",
        ["State", "Rule", "Caller", "Call site", "Target", "Declaration"],
        violations,
    )
    if contract := data["contract"]:
        if envs := contract.get("environments"):
            yield (
                "Deployment environments",
                [
                    "Environment",
                    "Result",
                    "Deployed producer",
                    "Candidate",
                    "Removed-field reads",
                    "Gaps",
                ],
                [
                    [
                        e["name"],
                        e["status"],
                        e["deployed"].get(e["producer"], "—"),
                        e["candidate"],
                        sum(len(r["consumers"]) for r in e["removed_fields"]),
                        len(e["issues"]),
                    ]
                    for e in envs
                ],
            )
            yield (
                "Installed service revisions",
                ["Environment", "Service", "Commit"],
                [
                    [e["name"], service, sha]
                    for e in envs
                    for service, sha in sorted(e["deployed"].items())
                ],
            )
            yield (
                "Deployed consumer evidence",
                ["Environment", "Route", "Removed field", "Consumer", "Commit", "Request", "Read"],
                [
                    [
                        e["name"],
                        r["route"],
                        ".".join(r["field"]),
                        v["service"],
                        v["commit"],
                        f"{v['file']}:{v['request_line']}",
                        f"{v['file']}:{v['line']}",
                    ]
                    for e in envs
                    for r in e["removed_fields"]
                    for v in r["consumers"]
                ],
            )
            yield (
                "Deployment evidence gaps",
                ["Environment", "Service", "Reason", "Route or file"],
                [
                    [
                        e["name"],
                        i.get("service", "—"),
                        i["reason"],
                        i.get("route") or i.get("file", "—"),
                    ]
                    for e in envs
                    for i in e["issues"]
                ],
            )
        fields = []
        reader_summary = "see deployed consumer evidence" if envs else "no proven read"
        for c in contract["removed_fields"]:
            for reader in c["consumers"] or [None]:
                fields.append(
                    [
                        c["route"],
                        ".".join(c["field"]),
                        reader["service"] if reader else reader_summary,
                        f"{reader['file']}:{reader['line']}" if reader else "—",
                        reader["commit"] if reader else "—",
                    ]
                )
        yield (
            "Removed response fields",
            ["Route", "Field", "Consumer", "Read site", "Consumer commit"],
            fields,
        )
        yield (
            "Contract coverage limits",
            ["Route", "Reason"],
            [[r.get("route", "—"), r["reason"]] for r in contract["uncovered"]],
        )


def render_review(data, path, fmt):
    if data.get("schema") != "codewizh.review.v2":
        raise ValueError("Expected codewizh.review.v2 input")
    compact = fmt == "summary"
    lines = ["<h2>CodeWizh · PR review</h2>" if compact else "<h1>CodeWizh · PR review</h1>"]
    for key, value in summary(data):
        lines.append(f"<p><b>{escape(key)}</b> {escape(value)}</p>")
    if data.get("progress", {}).get("storage") == "local_checkpoint" and data["impact_truncated"]:
        lines.append(
            "<p>Progress saved locally. Repeat the review with the same revisions and checkpoint. Use <code>--route</code> with an API from the progress table to finish its analysis first.</p>"
        )
    for title, headers, rows in sections(data):
        if compact:
            if rows and title in (
                "Business acceptance",
                "Test selection",
                "Recommended tests",
                "Architecture",
                "Impact progress",
                "Changed-line coverage",
                "Deployment environments",
                "Deployed consumer evidence",
                "Deployment evidence gaps",
                "Removed response fields",
                "Affected APIs and tests",
            ):
                lines.append("<p><b>" + escape(title) + "</b></p><ul>")
                for row in rows[:8]:
                    lines.append("<li>" + escape(" · ".join(str(v)[:160] for v in row)) + "</li>")
                lines.append("</ul>")
            continue
        lines.append("<section><h2>" + escape(title) + "</h2>")
        if rows:
            lines.append(
                '<div class="scroll"><table><thead><tr>'
                + "".join("<th>" + escape(h) + "</th>" for h in headers)
                + "</tr></thead><tbody>"
            )
            for row in rows:
                lines.append(
                    "<tr>" + "".join("<td>" + escape(str(v)) + "</td>" for v in row) + "</tr>"
                )
            lines.append("</tbody></table></div>")
        else:
            lines.append("<p>0 findings</p>")
        lines.append("</section>")
    text = "\n".join(lines)
    if not compact:
        text = (
            '<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">'
            "<title>CodeWizh · PR review</title><style>"
            "body{font:16px/1.55 system-ui;color:#193a41;background:#f7faf8;margin:0}main{max-width:1200px;margin:auto;padding:4vw}"
            "h1,h2{line-height:1.2;letter-spacing:-.035em;color:#064e4b}h1{font-size:clamp(30px,5vw,60px)}"
            "section{margin:2em 0;border-top:1px solid #bfd3c9}.scroll{overflow:auto}table{width:100%;border-collapse:collapse;background:white}"
            "td,th{text-align:left;vertical-align:top;padding:.55em;border-bottom:1px solid #d6e0db;overflow-wrap:anywhere}"
            "th{background:#e5f1ea}p{overflow-wrap:anywhere}</style></head><body><main>"
            + text
            + "</main></body></html>"
        )
    write_atomic(Path(path), lambda f: f.write_text(text + "\n", encoding="utf-8"))
