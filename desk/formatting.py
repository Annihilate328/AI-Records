"""Render Markdown to the restricted HTML subset supported by Qt rich text."""
from __future__ import annotations

from html import escape
from itertools import pairwise
import re
from urllib.parse import unquote, urlsplit

from markdown_it import MarkdownIt
from pygments import highlight
from pygments.formatters.html import HtmlFormatter
from pygments.lexers.data import JsonLexer
from pygments.lexers.javascript import JavascriptLexer
from pygments.lexers.python import PythonLexer
from pygments.lexers.shell import BashLexer
from pygments.lexers.sql import SqlLexer

from check_context import regular, Refused
from desk.shelf import local
from desk import comparison, files11, reading
from desk.theme import palette

LEXERS = {"py": PythonLexer, "python": PythonLexer, "json": JsonLexer, "js": JavascriptLexer,
          "javascript": JavascriptLexer, "sql": SqlLexer, "sh": BashLexer, "bash": BashLexer}
PICTURES = {".png", ".jpg", ".jpeg", ".webp", ".bmp", ".gif"}
FILES = PICTURES | {".pdf", ".txt", ".csv", ".md", ".markdown", ".docx", ".xlsx", ".pptx"}


def attachment(root, folder, raw, image=False):
    """Resolve only explicitly relative, regular files under the open library."""
    try:
        u = urlsplit(raw)
        path = unquote(u.path, errors="strict")
        if (u.netloc or u.scheme or u.query or not path or "\\" in path or ":" in path or
                path.startswith("/") or any(ord(c) < 32 for c in path)):
            return None
        relative = folder.relative_to(root)
        parts = list(relative.parts)
        for name in path.split("/"):
            if name == "..":
                if not parts:
                    return None
                parts.pop()
            elif name not in ("", "."):
                files11._component(name)
                parts.append(name)
        dest = root.joinpath(*parts)
        if dest.suffix.lower() not in (PICTURES if image else FILES):
            return None
        files11._folder(root, dest.parent)
        info = regular(dest)
        if files11._visible(dest, info) and info.st_size <= 16 * 1024 * 1024:
            return dest
    except (OSError, ValueError, Refused):
        return None
    return None


def plain(text):
    return escape(str(text)).replace("\n", "<br>")


def table(rows, shade, edge):
    return (f'<table width="100%" cellspacing="0" cellpadding="10" bgcolor="{shade}" '
            f'border="0" style="border:1px solid {edge}"><tr><td>{rows}</td></tr></table>')


def style(size, dark):
    theme = palette(dark)
    ink, secondary, accent, panel, edge = theme.ink, theme.muted, theme.accent, theme.panel, theme.border
    return f"""
    body {{color:{ink}; font-family:'Microsoft YaHei UI'; font-size:{size}px}}
    p {{margin-top:5px; margin-bottom:10px; line-height:145%}}
    li {{margin-bottom:6px; line-height:140%}}
    ul,ol {{margin-top:6px; margin-bottom:12px; margin-left:12px}}
    h1,h2,h3,h4,h5,h6 {{color:{ink};font-weight:600;margin:18px 0 9px 0}}
    h1 {{font-size:{size+7}px}} h2 {{font-size:{size+4}px}} h3 {{font-size:{size+2}px}}
    h4,h5,h6 {{font-size:{size}px;color:{accent}}}
    blockquote {{background-color:{panel};color:{accent};margin:9px 0 9px 16px}}
    pre,code {{font-family:'Consolas';font-size:{size-1}px;background-color:{panel}}}
    pre {{margin:9px 0 12px 0}}
    th,td {{border:1px solid {edge};padding:7px;vertical-align:middle}}
    th {{background-color:{panel};color:{accent}}}
    .muted {{color:{secondary};font-size:{size-2}px}}
    a {{color:{accent}}}
    .sub {{color:{secondary};font-size:{size-1}px;margin:0 0 12px 0}}
    """


class Markdown:
    def __init__(self, root, folder, dark=False, allow_files=True):
        self.root, self.folder = root, folder
        self.dark = dark
        self.allow_files = allow_files
        self.files = {}
        self.sections = []
        self.md = MarkdownIt("commonmark", {"html": False, "maxNesting": 40,
                                            "breaks": True}).enable(["table", "strikethrough"])
        self.md.renderer.rules.update(
            image=self.image, link_open=self.link, link_close=lambda *_: "</a>",
            fence=self.code, table_open=lambda *_:'<table width="100%" cellpadding="7" cellspacing="0">',
            s_open=lambda *_:"<s>", s_close=lambda *_:"</s>")

    def resource(self, ref, image=False):
        if self.allow_files and len(self.files)<100:
            path = attachment(self.root, self.folder, ref, image)
            if path:
                key = ("picture:" if image else "localnote:")+str(len(self.files))
                self.files[key] = path
                return key
        return ""

    def image(self, tokens, i, *_):
        t = tokens[i]
        key = self.resource(t.attrGet("src") or "", True)
        alt = escape(t.content or "图片")
        if key:
            return f'<img src="{key}" alt="{alt}">'
        return f'<span class="muted">[图片未加载 · {alt}]</span>'

    def link(self, tokens, i, *_):
        key = self.resource(tokens[i].attrGet("href") or "")
        return f'<a href="{key}">' if key else '<a>'

    def code(self, tokens, i, *_):
        t = tokens[i]
        info = t.info.split(maxsplit=1)
        language = info[0].casefold() if info else ""
        code = escape(t.content)
        if language in LEXERS and len(t.content) <= 30000:
            fmt = HtmlFormatter(nowrap=True, noclasses=True, style="monokai" if self.dark else "default")
            code = highlight(t.content, LEXERS[language](), fmt)
        return f"<pre>{code}</pre>"

    def render(self, body, title=""):
        if (len(body)>350000 or body.count("\n")>12000 or body.count("|")>8000
                or max(map(len,body.splitlines()), default=0)>50000):
            raise ValueError("长文已暂停排版。切换到“原件”可以直接阅读完整 Markdown。")
        env = {}
        tokens = self.md.parse(body, env)
        offsets = comparison.line_offsets(body)
        starts = []
        for i, t in enumerate(tokens):
            if t.type == "heading_open" and t.level == 0:
                heading = tokens[i+1].content.strip()
                index = len(starts)
                starts.append((heading, offsets[t.map[0]]))
                if i == 0 and t.tag == "h1" and heading == title:
                    for token in tokens[i:i+3]:
                        token.hidden = True
                    tokens[i+1].children = []
                else:
                    t.attrSet("id", f"section{index}")
            if t.type == "inline" and t.children and t.children[0].type == "text":
                child = t.children[0]
                child.content = re.sub(r"^\[([xX ])\] ", lambda m:"☐ " if m[1]==" " else "☑ ", child.content)
        for i, (name, start) in enumerate(starts):
            end = starts[i+1][1] if i+1<len(starts) else len(body)
            self.sections.append((name, body[start:end].strip()))
        return self.md.renderer.render(tokens, self.md.options, env)


def record_html(html, sections, kind, dark):
    """Keep source order and the renderer's anchor IDs, including custom sections."""
    if not sections or sections[0][0] not in reading.SUMMARIES:
        return html
    panel, ink = palette(dark).panel, palette(dark).accent
    parts = re.split(r'(?=<h[1-6] id="section\d+">)', html)
    if len(parts) != len(sections)+1 or not parts[1].startswith("<h2 "):
        return html
    for i, (name, _) in enumerate(sections):
        if i == 0:
            title = {"教程":"目标与做法", "讨论":"结论与进展"}.get(kind, name)
            content = parts[1].partition("</h2>")[-1]
            parts[1] = table(f'<a name="section0"></a><b style="color:{ink}">{plain(title)}</b>'
                             +content, panel, panel)
        elif name in ("注意事项", "待验证"):
            color = "#f3bc82" if dark else "#99591e"
            parts[i+1] = parts[i+1].replace("<h2 ", f'<h2 style="color:{color}" ', 1)
        elif (kind in ("教程","混合") and name in ("材料与条件", "操作步骤")) or (
                kind in ("讨论","混合") and name == "讨论历程"):
            parts[i+1] = parts[i+1].replace("<h2 ", f'<h2 style="color:{ink}" ', 1)
    return "".join(parts)


def selection_text(doc, mode, view=None):
    """Only use the chosen document. Never promote a suggestion to a conclusion."""
    if local(doc) and not doc.portable:
        return doc.body
    from desk.conversation import marker
    data = [f"# {view.title(doc)} · {marker(view,doc)}" if view else f"# {doc.title} · V{doc.version}"]
    if doc.coverage == "partial":
        data.append("仅整理可核实部分，上下文存在缺口。")
    if doc.coverage == "unknown":
        data.append("外部资料，原对话未核验。")
    if mode == "成果":
        # Preserve Markdown, including examples, indentation and tables. A heading in
        # a code block or quotation must not switch sections or promote a decision.
        offsets = comparison.line_offsets(doc.body)
        tokens = MarkdownIt("commonmark").parse(doc.body)
        markers = [(offsets[t.map[0]], tokens[i+1].content.strip())
                   for i, t in enumerate(tokens)
                   if t.type == "heading_open" and t.level == 0 and t.tag in ("h1", "h2")]
        markers.append((len(doc.body), ""))
        for (start, title), (end, _) in pairwise(markers):
            if title in reading.SUMMARIES | {"材料与条件", "操作步骤", "注意事项"}:
                data.append(doc.body[start:end].strip())
    else:
        data.append(doc.body.strip())
    return "\n\n".join(data)


def timeline_html(events, stage, dark, labels=None):
    result, last = [], None
    for e in events:
        if stage and e["stage"] != stage:
            continue
        if e["version"] != last:
            last = e["version"]
            title = labels[last-1] if labels and 0 < last <= len(labels) else f"V{last}"
            result.append(f'<h3><a href="version:{last}">{plain(title)}　查看该版</a></h3>')
        color = palette(dark).accent
        if e["stage"] in ("待验证", "已放弃"):
            color = "#e8ad70" if dark else "#a05b27"
        result.append(f'<p><b style="color:{color}">●　{plain(e["stage"])}</b>　{plain(e["text"])}</p>')
        if e["reason"]:
            result.append('<p class="sub">　　依据　'+plain(e["reason"])+'</p>')
    return "".join(result) or "<p>没有匹配的决策记录。</p>"


def _counts(stats):
    return "　".join(f"{label} {stats[key]}" for key, label in (
        ("modified", "修改"), ("added", "新增"), ("removed", "移除")) if stats[key])


def _visible(text):
    return plain(text).replace("\t", "    ").replace("  ", "&nbsp; ") or "空行"


def diff_html(left, right, changes_only, dark, side=True, labels=None):
    a_title,b_title = labels or (f"V{left.version}",f"V{right.version}")
    totals, blocks = comparison.compare(left, right, changes_only)
    if not totals["changed_blocks"]:
        return "<p>两版正文和对比范围内的内容一致。</p>"
    theme = palette(dark)
    out = [f'<p><b>{a_title} → {b_title}</b>　'
           f'{totals["changed_blocks"]} 节有变化　·　{_counts(totals)}</p>']
    if right.change:
        out.append(f'<p class="sub">{b_title} 修改说明　'+plain(right.change)+'</p>')

    removed = theme.panel, theme.accent, theme.hit, "−"
    added = (("#183634", "#88E3C7", "#176255", "+") if dark else
             ("#EFFAF6", "#14694D", "#ABEBD4", "+"))
    budget = [1_000_000]
    cols = 2 if side else 1
    out.append('<table width="100%" cellspacing="0" cellpadding="6">')
    if side:
        out.append(f'<tr><th width="50%">对比前　{a_title}</th>'
                   f'<th width="50%">对比后　{b_title}</th></tr>')

    def cell(text, colors):
        bg, fg, _, sign = colors
        return f'<td bgcolor="{bg}"><b style="color:{fg}">{sign}</b>　{text}</td>'

    def marked(text, colors):
        return (f'<b style="color:{theme.ink};background-color:{colors[2]}">{text}</b>'
                if text else "")

    for block in blocks:
        stats = _counts(block.counts) if block.counts else "无变化"
        out.append(f'<tr><td colspan="{cols}" bgcolor="{theme.rail}"><b>{plain(block.label)}</b>'
                   f'　<span class="muted">·　{stats}</span></td></tr>')
        for old, new in block.rows:
            if old == new:
                out.append(f'<tr><td colspan="{cols}"><span class="muted">{_visible(old)}</span></td></tr>')
                continue
            if old is not None and new is not None:
                a, b = [], []
                for changed, x, y in comparison.fragments(old, new, budget):
                    a.append(marked(plain(x), removed) if changed else plain(x))
                    b.append(marked(plain(y), added) if changed else plain(y))
                before = cell("".join(a) or "空行", removed)
                after = cell("".join(b) or "空行", added)
            else:
                before = cell(_visible(old), removed) if old is not None else ""
                after = cell(_visible(new), added) if new is not None else ""
            if side:
                out.extend(("<tr>", before or "<td></td>", after or "<td></td>", "</tr>"))
            else:
                out.extend("<tr>"+item+"</tr>" for item in (before, after) if item)
    out.append("</table>")
    if totals["hidden"]:
        out.append(f'<p>另有 {totals["hidden"]} 行未展示，请查看原件。统计已计入所有变化。</p>')
    return "".join(out)
