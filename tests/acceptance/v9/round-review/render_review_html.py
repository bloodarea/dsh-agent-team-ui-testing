"""Render a round-review markdown file to a single self-contained HTML.

Images are embedded as data URIs so the review is visible without sibling files.
"""
import base64
import html
import re
from pathlib import Path
import sys


def inline(text, base):
    text = html.escape(text)
    text = re.sub(r"\*\*(.+?)\*\*", r"<strong>\1</strong>", text)
    text = re.sub(r"`([^`]+)`", r"<code>\1</code>", text)
    def image(m):
        alt, rel = m.group(1), m.group(2)
        p = (base / rel).resolve()
        if not p.is_file():
            return f'<span class="missing">[missing image: {html.escape(rel)}]</span>'
        data = base64.b64encode(p.read_bytes()).decode("ascii")
        return f'<figure><img alt="{alt}" src="data:image/png;base64,{data}"><figcaption>{alt}</figcaption></figure>'
    text = re.sub(r"!\[([^\]]*)\]\(([^)]+)\)", image, text)
    return text


def render(md_path):
    base = md_path.parent
    lines = md_path.read_text(encoding="utf-8").splitlines()
    out = [
        '<!doctype html><html><head><meta charset="utf-8">',
        '<title>' + html.escape(md_path.stem) + ' review</title>',
        '<style>body{font-family:Segoe UI,Microsoft YaHei,sans-serif;max-width:1100px;margin:32px auto;padding:0 20px;line-height:1.55;color:#1f2328}'
        'h1{border-bottom:2px solid #d0d7de;padding-bottom:8px}h2{margin-top:30px}'
        'table{border-collapse:collapse;width:100%;margin:14px 0}th,td{border:1px solid #d0d7de;padding:6px 9px;vertical-align:top}'
        'code{background:#eff1f3;padding:1px 4px;border-radius:4px}figure{margin:16px 0}'
        'img{max-width:100%;height:auto;border:1px solid #d0d7de}figcaption{color:#57606a;font-size:90%;margin-top:4px}'
        '.missing{color:#b00020}</style></head><body>',
    ]
    i = 0
    while i < len(lines):
        line = lines[i]
        if not line.strip():
            i += 1
            continue
        if line.startswith("#"):
            level = len(line) - len(line.lstrip("#"))
            out.append(f"<h{level}>{inline(line[level:].strip(), base)}</h{level}>")
            i += 1
        elif line.startswith("|") and i + 1 < len(lines) and set(lines[i + 1].replace("|", "").replace(" ", "")) <= set("-:"):
            rows = []
            while i < len(lines) and lines[i].startswith("|"):
                rows.append(lines[i]); i += 1
            out.append("<table>")
            for ri, row in enumerate(rows):
                cells = [c.strip() for c in row.strip().strip("|").split("|")]
                if ri == 1:
                    continue
                tag = "th" if ri == 0 else "td"
                out.append("<tr>" + "".join(f"<{tag}>{inline(c, base)}</{tag}>" for c in cells) + "</tr>")
            out.append("</table>")
        elif line.startswith("- "):
            out.append("<ul>")
            while i < len(lines) and lines[i].startswith("- "):
                out.append("<li>" + inline(lines[i][2:].strip(), base) + "</li>")
                i += 1
            out.append("</ul>")
        else:
            para = [line]
            i += 1
            while i < len(lines) and lines[i].strip() and not lines[i].startswith(("#", "- ", "|", "![")):
                para.append(lines[i]); i += 1
            out.append("<p>" + inline(" ".join(x.strip() for x in para), base) + "</p>")
    out.append("</body></html>")
    target = md_path.with_suffix(".html")
    target.write_text("\n".join(out), encoding="utf-8")
    print(target, target.stat().st_size)


if __name__ == "__main__":
    for arg in sys.argv[1:]:
        render(Path(arg).resolve())
