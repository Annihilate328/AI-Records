"""Bounded AR handoff. No network, arbitrary paths, commands or local identities."""
from dataclasses import replace
import json
import re
from pathlib import Path

from desk import portable

HEADER = re.compile(
    r'<!-- AR:IMPORT version="1" destination="([\w -]{1,24}(?:/[\w -]{1,24}){0,2})" '
    r'action="(save|preview)" request="([a-f0-9]{24}|manual)" -->')
FILE = re.compile(r'<!-- AR:FILE version="1" name="ar-([a-f0-9]{24})\.md" -->')
END = "<!-- AR:END -->"


def instruction(template, key, file=False, *, hint="", continuing=False):
    opening = f'<!-- AR:IMPORT version="1" destination="未分类" action="save" request="{key}" -->'
    if hint:
        # The hint has no authority. It never contains a local record ID or a file path.
        if not re.fullmatch("[0-9a-f]{24}",hint) or hint==key:
            raise ValueError("对话标记无效。")
        rule = ("本次继续归档。原样保留本次 thread_hint。title 写本版的简短更新标题。"
                "整理完整最新内容，保留有效的旧结论。若只能看到局部更新，将首行 action 改为 preview，"
                "在整理范围中写明缺口。" if continuing else
                "如果本对话中此前已有同一主题的归档回复且标记唯一，沿用该回复的 thread_hint。"
                "否则保留下方新标记。不要把 request 当作 thread_hint。")
        template = template.replace("不添加其他字段。", "保留 thread_hint，不添加其他字段。")
        template = template.replace("format: ai-record/v1", 'format: ai-record/v1\nthread_hint: "'+hint+'"',1)
        template = template.replace("\n---\n", "\n"+rule+"\n\n---\n",1)
    if file:
        lead = (f'生成一份可下载的 UTF-8 文件 ar-{key}.md。给出下载链接后，另用一个代码块只输出这行文件定位指令：\n'
                f'<!-- AR:FILE version="1" name="ar-{key}.md" -->\n'
                '下述内容全部放在文件内，不要将文件定位指令写入文件。若不能创建下载文件，改为直接输出以下完整内容的单个代码块。')
    else:
        lead = '仅输出一个 markdown 代码块，块外不写任何文字，内部不嵌套代码围栏。'
    return (lead + '\n第一行按下列注释填写，把未分类替换为合适的一至三级分类，如 美食/甜点。'
            '分类每级最多24字，仅用文字、数字或短横线。保留请求码。第二行开始写 --- 文件头。\n'
            + opening + '\n' + template + '\n最后单独一行原样写入结束标记，不能省略：\n' + END)


def unwrap(raw):
    text = portable.normalize(raw).strip()
    if text.startswith(('\x60\x60\x60', '~~~')):
        top, _, rest = text.partition('\n')
        fence = re.fullmatch(r'(\x60{3,}|~{3,})(?:markdown|md|text)?', top.strip(), re.I)
        body, _, last = rest.rpartition('\n')
        if fence and last == fence[1]:
            text = body.strip()
    return text


def parse_import(raw, fallback):
    """Manual imports always preview. An invalid AR envelope must never become a note."""
    text = unwrap(raw)
    if text.startswith("<!-- AR:"):
        return _packet(text, None)[0]
    return portable.parse(raw, fallback)


def parse_packet(raw, expected=None):
    return _packet(unwrap(raw), expected)


def _packet(text, expected):
    line, _, payload = text.partition('\n')
    m = HEADER.fullmatch(line)
    if not m or (expected and m[3] != expected):
        raise ValueError("AR 指令、分类或请求码不匹配。请复制本次完整代码块。")
    if not payload.endswith('\n'+END) or payload.count('<!-- AR:') != 1:
        raise ValueError("AR 内容不完整或包含多条指令，请检查结束标记。")
    text = payload[:-len(END)].rstrip()+'\n'
    draft = portable.parse(text, allowed_fields={'format','title','tags','kind','source','date','thread_hint'})
    if draft.thread_hint == m[3]:
        raise ValueError("对话标记误用了请求码，请修正或移除 thread_hint。")
    if not draft.structured or not draft.source or len(draft.tags) > 11:
        raise ValueError("请提供含来源、类型、标题和当前结论的标准记录，最多 11 个标签。")
    if "://" in draft.source or draft.source in {"当前 AI 平台名","当前AI平台名"} or draft.title=="实际主题":
        raise ValueError("请填写实际标题与 AI 平台名称，不要使用链接或模板占位符。")
    parts = [part.strip() for part in m[1].split('/')]
    if not all(parts):
        raise ValueError("分类不能为空。")
    category = '/'.join(parts)
    tags = list(dict.fromkeys([category, *draft.tags]))
    # Ignore transport identifiers and YAML layout when comparing repeat imports.
    stamp = portable.fingerprint(json.dumps([draft.title,draft.kind,sorted(tags),draft.source,
                                             draft.date,draft.body.rstrip()],ensure_ascii=False))
    return replace(draft,tags=tags,fingerprint=stamp,digest='',
                   notice='归档分类：'+category+'。'), m[2]


def resolve(raw, key, downloads):
    """Only the exact filename minted for this session, never an AI-supplied path."""
    text = unwrap(raw)
    match = FILE.fullmatch(text)
    if match:
        if match[1] != key or not downloads:
            raise ValueError("文件指令与本次请求不匹配。")
        path = Path(downloads)/f'ar-{key}.md'
        text = unwrap(portable.from_file(path))
    draft, action = _packet(text,key)
    return text, draft, action
