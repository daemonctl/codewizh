import html
import json
import os
import tempfile
from pathlib import Path


def write_atomic(path, writer):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, prefix=".codewizh-", delete=False) as tmp:
        scratch = Path(tmp.name)
    try:
        writer(scratch)
        os.replace(scratch, path)
    finally:
        scratch.unlink(missing_ok=True)


def evidence_label(edge):
    return {
        "possible_caller": "Possible caller",
        "possible_callee": "Possible callee",
        "unknown_callee": "Unresolved call target",
    }.get(edge.get("relation"), edge["state"])


def render(data, path, fmt):
    if (
        not isinstance(data, dict)
        or data.get("schema") != "codewizh.query.v1"
        or not isinstance(data.get("rows"), list)
    ):
        raise ValueError("Expected a codewizh.query.v1 result")
    if fmt == "json":
        write_atomic(
            path,
            lambda f: f.write_text(
                json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
            ),
        )
        return

    def row_text(r):
        name = r.get("qualified") or r.get("name") or r.get("reason") or ""
        position = r.get("file", "") + (":" + str(r["line"]) if "line" in r else "")
        return str(name), position

    subtitle = f"{data['operation']} · {data['term']}"
    meta = f"Generation {data['generation']} · {data['origin']} · {data['source']}"
    provenance = f"Parser {data.get('parser', 'unknown')} · {data['schema']}"
    if data.get("revision"):
        provenance += " · Git " + str(data["revision"])
    state = f"Static source analysis · {len(data['rows'])} results · {data.get('diagnostic_count', 0)} diagnostics"
    if data.get("matched_origins") == 0:
        state += " · Starting symbol was not found in the index"
    if data.get("truncated"):
        state += " · Query limit reached"
    if data.get("changedOnDisk"):
        state += " · Files changed on disk: " + ", ".join(data["changedOnDisk"])
    rows = [row_text(r) for r in data["rows"]]
    labels = {r["id"]: r.get("name", "") for r in data["rows"] if "id" in r}
    paths = []
    for route in data.get("paths", []):
        steps = [
            (s["from"], s["to"], s["file"] + ":" + str(s["line"]), s["state"] + " · " + s["rule"])
            for s in route["steps"]
        ]
        if steps:
            paths.append((labels.get(route["id"], route["id"]), steps))
    evidence_title = (
        "Impact analysis limits" if data["operation"] == "impact" else "Resolution evidence"
    )
    unresolved = [
        (e["label"], e["file"] + ":" + str(e["line"]), evidence_label(e) + " · " + e["rule"])
        for e in data.get("evidence", [])
    ]

    def esc(value):
        return html.escape(str(value), quote=True)

    if fmt == "html":
        body = [
            "<!doctype html><html lang=en><meta charset=utf-8><title>CodeWizh · Code review</title>",
            "<style>body{font:16px/1.5 system-ui;max-width:72rem;margin:3em auto;padding:0 1.5em;color:#173348;overflow-wrap:anywhere}h1,h2{color:#115955}small{color:#405463}td,th{text-align:left;padding:.45em;border-bottom:1px solid #ccdadc}table{width:100%}svg{vertical-align:middle}li{margin:.5em 0}</style>",
            "<h1>CodeWizh</h1><h2>"
            + esc(subtitle)
            + "</h2><p>"
            + esc(meta)
            + "</p><p>"
            + esc(provenance)
            + "</p><p>"
            + esc(state)
            + "</p>",
            "<table><thead><tr><th>Symbol / diagnostic</th><th>Source location</th></tr></thead><tbody>",
        ]
        body.extend("<tr><td>" + esc(n) + "</td><td>" + esc(p) + "</td></tr>" for n, p in rows)
        body.append("</tbody></table>")
        arrow = '<svg width="32" height="14" viewBox="0 0 32 14" aria-label="calls" role="img"><path d="M1 7 H27 M20 2 L27 7 L20 12" stroke="#14746d" stroke-width="2" fill="none"/></svg>'
        for title, steps in paths:
            body.append("<h3>" + esc(title) + "</h3><ol>")
            body.extend(
                "<li>"
                + esc(a)
                + " "
                + arrow
                + " "
                + esc(b)
                + "<br><small>"
                + esc(p)
                + " · "
                + esc(s)
                + "</small></li>"
                for a, b, p, s in steps
            )
            body.append("</ol>")
        if unresolved:
            body.append("<h2>" + evidence_title + "</h2>")
        body.extend("<p>" + esc(" · ".join(e)) + "</p>" for e in unresolved)
        body.append("</html>")
        write_atomic(path, lambda f: f.write_text("\n".join(body), encoding="utf-8"))
        return
    if fmt != "pdf":
        raise ValueError("Unknown report format")
    try:
        import reportlab
        from reportlab.lib.colors import HexColor
        from reportlab.lib.pagesizes import A4
        from reportlab.lib.styles import ParagraphStyle
        from reportlab.pdfbase import pdfmetrics
        from reportlab.pdfbase.ttfonts import TTFont
        from reportlab.platypus import Paragraph, SimpleDocTemplate
    except ImportError as err:
        raise ValueError('Install the PDF extra: pip install "codewizh[pdf]"') from err
    fonts = Path(reportlab.__file__).parent / "fonts"
    for name, face in (("CWBody", "Vera.ttf"), ("CWTitle", "VeraBd.ttf")):
        if name not in pdfmetrics.getRegisteredFontNames():
            pdfmetrics.registerFont(TTFont(name, str(fonts / face)))

    def make(scratch):
        doc = SimpleDocTemplate(
            str(scratch), pagesize=A4, title="CodeWizh · " + subtitle, author="CodeWizh"
        )
        regular = ParagraphStyle(
            "body", fontName="CWBody", fontSize=9.5, leading=14, spaceAfter=5, splitLongWords=True
        )
        head = ParagraphStyle(
            "head",
            fontName="CWTitle",
            fontSize=16,
            leading=20,
            spaceBefore=12,
            spaceAfter=8,
            textColor=HexColor("#145D59"),
        )
        story = []

        def add(text, style=regular):
            story.append(Paragraph(esc(text), style))

        add("CodeWizh", head)
        add(subtitle, head)
        add(meta)
        add(provenance)
        add(state)
        add("Results", head)
        for name, position in rows:
            add(name + " · " + position)
        for title, steps in paths:
            add(title, head)
            for a, b, p, s in steps:
                add(a + " -> " + b)
                add(p + " · " + s)
        if unresolved:
            add(evidence_title, head)
        for e in unresolved:
            add(" · ".join(e))

        def footer(canvas, doc):
            canvas.setFont("CWBody", 8)
            canvas.drawRightString(A4[0] - 48, 28, f"CodeWizh   /   {doc.page}")

        doc.build(story, onFirstPage=footer, onLaterPages=footer)

    write_atomic(path, make)
