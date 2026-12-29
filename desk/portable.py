"""Portable AI Record v1. Never infer conversation verification or ancestry from a download."""
from dataclasses import dataclass
from datetime import date, datetime
from hashlib import sha256
from pathlib import Path
import re

from library import MAX_BYTES

FORMAT = "ai-record/v1"
KINDS = ("教程", "讨论", "混合")
FIRST = re.compile(r"\A\s*(?:#(?!#)[ \t]+[^\n]+\n\s*)?(## 当前结论[ \t]*\n[\s\S]*)")
HEADER = re.compile(r"^##[ \t]+", re.M)
RESERVED = {"record_id", "topic_id", "parent_id", "desk_revision", "version", "coverage",
            "parent_sha256", "fingerprint", "scope", "path", "destination", "verified",
            "source_thread", "source_checkpoint"}


@dataclass(frozen=True)
class Draft:
    title: str
    kind: str
    tags: list[str]
    body: str
    fingerprint: str
    source: str = ""
    date: str = ""
    notice: str = ""
    digest: str = ""

    @property
    def structured(self):
        return self.kind in KINDS


def normalize(raw):
    text = raw.removeprefix("\ufeff").replace("\r\n", "\n").replace("\r", "\n")
    if "\0" in text or not text.strip() or len(text.encode("utf-8")) > MAX_BYTES:
        raise ValueError("请提供非空的 UTF-8 Markdown，最大 2 MiB。")
    return text


def fingerprint(text):
    return sha256(text.rstrip("\n").encode("utf-8")).hexdigest()


def unwrap_record(text):
    """Remove one complete AI answer wrapper only if it contains a v1 document."""
    first, sep, rest = text.strip().partition("\n")
    opening = re.fullmatch(r"(\x60{3,}|~{3,})[ \t]*(?:markdown|md)?[ \t]*", first, re.I)
    if not opening or not sep:
        return text
    inner, sep, last = rest.rpartition("\n")
    if not sep or last.strip() != opening[1] or not inner.startswith("---\n"):
        return text
    # A second block after the first closing fence must remain part of the note.
    closing = re.compile(r"^ {0,3}" + opening[1][0] + "{"+str(len(opening[1]))+r",}[ \t]*$", re.M)
    if closing.search(inner):
        return text
    from desk.files11 import _front
    fields, _ = _front(inner)
    return inner+"\n" if fields.get("format")==FORMAT else text


def inspect_fields(fields, body):
    """Return visible body plus an explanation for notes without a usable v1 schema."""
    if fields.get("format") != FORMAT:
        return body, "不支持的文档格式版本，按普通笔记阅读。" if "format" in fields else ""
    if not isinstance(fields.get("title"), str) or not fields["title"].strip():
        return body, "缺少 title，按普通笔记阅读。"
    if fields.get("kind") not in KINDS:
        return body, "kind 应为教程、讨论或混合，按普通笔记阅读。"
    match = FIRST.fullmatch(body.replace("\r\n","\n").replace("\r","\n"))
    if not match or not HEADER.split(match[1], maxsplit=2)[1].partition("\n")[2].strip():
        return body, "正文应从非空的“## 当前结论”开始，按普通笔记阅读。"
    if len(fields["title"]) > 100:
        return body, "标准记录的标题最多 100 字，按普通笔记阅读。"
    return "## 当前结论\n"+match[1].partition("\n")[2], ""


def source_date(value):
    if isinstance(value, datetime):
        value = value.date()
    if isinstance(value, date):
        return value.isoformat()
    if not value:
        return ""
    if not isinstance(value, str):
        raise ValueError("请使用 YYYY-MM-DD 格式的日期。")
    try:
        return datetime.fromisoformat(value.strip()).date().isoformat()
    except ValueError:
        raise ValueError("请使用 YYYY-MM-DD 格式的日期。") from None


def parse(raw, fallback="导入的笔记"):
    from desk.files11 import _front, _tags, _label
    original = normalize(raw)
    text = unwrap_record(original)
    fields, body = _front(text)
    preamble, sep, rest = body.partition("\n## ")
    if "\n记录编号 \x60" in preamble or "\n> **范围检查 · " in preamble:
        if not (sep and fields.get("format") == FORMAT and "record_id" in fields):
            raise ValueError("这是归档原件。请直接打开原资料库，或从原资料库导出标准副本。")
        # Only keep public document fields. Never transplant a local verification statement.
        body = "## " + rest
    if text.startswith("---\n") and not fields and body == text and re.search(r"(?m)^format:", text):
        raise ValueError("文件头缺少结束的 ---，请先补全。")
    if not body.strip():
        raise ValueError("文件只有标题信息，请补充正文。")
    heading = re.search(r"(?m)^#\s+([^\n]+)", body)
    title = _label(fields.get("title") or (heading[1] if heading else fallback))
    tags = _tags(fields.get("tags"))
    content, notice = inspect_fields(fields, body)
    stamp = fingerprint(text)
    digest = sha256(text.encode("utf-8")).hexdigest()
    if fields.get("format") != FORMAT or notice:
        return Draft(title, "笔记", tags, body, stamp, notice=notice or "普通 Markdown，保存为本地笔记。", digest=digest)
    if len(tags) > 12:
        raise ValueError("标准记录最多 12 个标签。")
    source = _label(fields["source"], 100) if fields.get("source") else ""
    skipped = RESERVED.intersection(fields)
    hints = []
    if text != original:
        hints.append("已去掉外层代码围栏。")
    if skipped:
        hints.append("忽略原文件中的编号、路径、版本或核验声明。")
    return Draft(title, fields["kind"], tags, content, stamp, source, source_date(fields.get("date")),
                 " ".join(hints), digest)


def from_file(path: Path):
    from desk.files11 import read_text
    if path.suffix.lower() != ".md":
        raise ValueError("请选择一个 .md 文件。")
    text, _, _ = read_text(path.parent, path)
    return text


def export_record(doc):
    from desk.files11 import _encode
    from desk.shelf import warnings
    if doc.scope == "本地笔记" and not doc.portable:
        raise ValueError("普通笔记请使用正文导出。")
    body = re.sub(r"\A## (?:目标与做法|结论与进展)(?=\r?\n)", "## 当前结论", doc.body)
    if doc.coverage == "partial":
        body += "\n\n## 整理范围\n\n仅部分内容可核对。\n" + "\n".join("- "+x for x in warnings(doc))
    fields = dict(format=FORMAT, title=doc.title, kind=doc.kind, tags=doc.tags,
                  date=doc.source_date or doc.date.date().isoformat())
    if doc.source:
        fields["source"] = doc.source
    data = _encode(fields, body)
    if not parse(data.decode()).structured:
        raise ValueError("缺少标准章节，请使用正文导出。")
    return data


def duplicates(shelf, draft):
    copies = []
    parents = []
    for doc in shelf.docs.values():
        if draft.fingerprint in (doc.fingerprint, doc.digest) or draft.digest == doc.digest:
            copies.append(doc)
        elif (draft.structured and doc.scope == "外部导入" and doc.title == draft.title
              and doc.topic_id not in shelf.broken
              and doc.record_id == shelf.groups[doc.topic_id][-1].record_id):
            parents.append(doc)
    return copies, parents


def save(shelf, draft, parent=None):
    from desk import files11
    from library import import_record
    shelf.refresh()
    copies, parents = duplicates(shelf, draft)
    if copies:
        raise ValueError("该文件已经在资料库中，请打开已有记录。")
    if parent and not any((d.record_id, d.digest) == (parent.record_id, parent.digest) for d in parents):
        raise ValueError("所选版本已变化，请重新选择。")
    root = shelf.root
    if draft.structured:
        files11._folder(root, root, create=True)
        return import_record(root, title=draft.title, kind=draft.kind, tags=draft.tags,
                             body=draft.body, source=draft.source, date=draft.date,
                             fingerprint=draft.fingerprint, parent=parent)
    return files11.new(root, root, draft.title, draft.body, draft.tags, fingerprint=draft.fingerprint)
