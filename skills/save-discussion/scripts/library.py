"""Read original and ai-record/v1 archives. Publish user-confirmed external imports."""
from __future__ import annotations

from collections import Counter
from contextlib import nullcontext
from dataclasses import dataclass
from datetime import date as calendar_date, datetime
from html import unescape
from pathlib import Path
from typing import Annotated, Literal
import hashlib
import hmac
import json
import os
import re
import unicodedata
from uuid import uuid4

from pydantic import Field, StringConstraints, model_validator

from archive import Strict, directory, plain, publish, record_header
from check_context import Refused, regular, verify, _sign, title_only

MONTH = re.compile(r"\d{4}-(?:0[1-9]|1[0-2])")
NAME = re.compile(r".+-([a-f0-9]{32})\.md")
META = re.compile(r"\*\*(教程|讨论|混合)\*\* · ([^ ]+) · Codex · (本次讨论|仅配方|指定片段)")
COVER = re.compile(r"> \*\*范围检查 · (部分可核对|未发现明显缺口)\*\*.*")
VERSION = re.compile(r"版本　V([1-9][0-9]{0,8}) · (续存|追加) · 主题 ([0-9a-f]{32}) · 上版 ([0-9a-f]{32}) · SHA-256 ([0-9a-f]{64})")
VERSION_FILE = re.compile(r"--discussion-revision-([0-9a-f]{32})-[0-9a-f]{32}\.md$")
MAX_BYTES = 2 * 1024 * 1024
EXTERNAL = "外部导入"
REPORTED_GAP = "> **范围检查 · 部分可核对**　外部导入，已报告内容缺口，原对话未独立核验。"
CHATGPT_SOURCE = re.compile(r"https://chatgpt\.com/c/[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}")


def is_chatgpt_source(source):
    return bool(CHATGPT_SOURCE.fullmatch(source or ""))


UNVERIFIED = "> **范围检查 · 原对话未核验**　仅导入 Markdown，未读取原始对话。"
Term = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)]
Activation = Annotated[str, Field(min_length=1, max_length=110)]


class Search(Strict):
    activation: Activation
    keywords: list[Term] = Field(default_factory=list, max_length=10,
        description="从本轮用户指令提取原词，每个词一项。各词均需命中。")
    tags: list[Term] = Field(default_factory=list, max_length=8,
        description="用户指定的完整标签，不含 #，全部精确匹配。")
    kind: Literal["教程", "讨论", "混合"] | None = None
    order: Literal["relevance", "recent"] = "relevance"
    offset: int = Field(default=0, ge=0)
    limit: int = Field(default=5, ge=1, le=10)

    @model_validator(mode="after")
    def check_filter(self):
        if not self.keywords and not self.tags and not self.kind:
            raise ValueError("empty filters")
        return self


class Read(Strict):
    activation: Activation
    record_id: str = Field(pattern=r"^[a-fA-F0-9]{8,32}$",
        description="当前消息明确给出的编号或唯一前缀，或本轮搜索返回的完整编号。")
    selection: str | None = Field(default=None, pattern=r"^[a-f0-9]{32}$",
        description="通过搜索选取时必填本轮该结果的 selection，按用户明确给出的编号读取可省略。")
    offset: int = Field(default=0, ge=0)
    limit: int = Field(default=8000, ge=100, le=12000)
    expected_sha256: str | None = Field(default=None, pattern=r"^[a-f0-9]{64}$",
        description="继续读取后续片段时必填第一页的 sha256。")


def normalize(text: str) -> str:
    return " ".join(unicodedata.normalize("NFKC", text).casefold().split())


def display(text: str) -> str:
    # Reverse just the escapes emitted by archive.plain, once.
    return unescape(re.sub(r"\\([\\\[\]*_~!#|])", r"\1", text))


def _check_folder(folder: Path):
    for parent in reversed(folder.parents):
        regular(parent, True)
    regular(folder, True)


def check_root(root: Path):
    if not root.is_absolute() or ".." in root.parts or str(root).startswith("\\\\"):
        raise Refused("资料库必须是本机绝对目录。")
    _check_folder(root)


def candidates(root: Path, prefix: str = "") -> tuple[list[tuple[str, Path]], int]:
    try:
        check_root(root)
    except FileNotFoundError:
        return [], 0
    files = []
    skipped = 0
    for month in root.iterdir():
        if not MONTH.fullmatch(month.name):
            continue
        try:
            regular(month, True)
            for path in month.iterdir():
                match = NAME.fullmatch(path.name)
                if match and match[1].startswith(prefix):
                    files.append((match[1], path))
        except (OSError, Refused):
            skipped += 1
    return files, skipped


@dataclass
class Document:
    path: Path
    record_id: str
    title: str
    date: datetime
    kind: str
    scope: str
    tags: list[str]
    coverage: str
    body: str
    markdown: str
    digest: str
    topic_id: str
    version: int = 1
    mode: str = "初版"
    parent_id: str | None = None
    parent_sha256: str | None = None
    change: str = ""
    fingerprint: str = ""
    source: str = ""
    source_date: str = ""
    portable: bool = False
    notice: str = ""
    source_thread: str = ""
    source_checkpoint: str = ""
    thread_hint: str = ""

    def metadata(self):
        return dict(record_id=self.record_id, title=self.title, date=self.date.isoformat(),
                    topic_id=self.topic_id, version=self.version, mode=self.mode,
                    kind=self.kind, scope=self.scope, tags=self.tags, coverage=self.coverage)


def load(record_id: str, path: Path, *, header_only=False) -> Document:
    _check_folder(path.parent)
    before = regular(path)
    if before.st_size > MAX_BYTES:
        raise ValueError("size")
    with path.open("rb") as stream:
        if not os.path.samestat(before, os.fstat(stream.fileno())):
            raise ValueError("changed")
        # The routing index needs only the preamble. Reopen and verify the
        # chosen family with full reads before authorizing a revision.
        length = before.st_size
        if header_only:
            # Stop at the coverage line. Ambiguous topics need no body bytes.
            parts = []
            length = 0
            while length < min(before.st_size, 65536):
                line = stream.readline(65536 - length)
                if not line or not line.endswith(b"\n"):
                    raise ValueError("missing coverage")
                parts.append(line)
                length += len(line)
                if line.startswith("> **范围检查".encode()):
                    break
                if line.startswith(b"## "):
                    raise ValueError("missing coverage")
            blob = b"".join(parts)
        else:
            blob = stream.read(length)
    after = regular(path)
    if (not os.path.samestat(before, after) or before.st_mtime_ns != after.st_mtime_ns
            or after.st_size != before.st_size or len(blob) != length):
        raise ValueError("changed")
    if header_only:
        end = blob.find("\n> **范围检查".encode())
        end = blob.find(b"\n", end+1) if end >= 0 else -1
        if end < 0:
            raise ValueError("missing coverage")
        blob = blob[:end+1] + b"\n## index\n"
    return parse(record_id, path, blob)


def has_record_header(text: str) -> bool:
    """Recognize managed files before considering a fallback to editable notes."""
    prefix = text[:8192].removeprefix("\ufeff").replace("\r\n", "\n").partition("\n## ")[0]
    return ("\n记录编号 \x60" in prefix or "\n> **范围检查 · " in prefix
            or (prefix.startswith("---") and "\nrecord_id:" in prefix.partition("\n---\n")[0]))


def _label(value) -> bool:
    return (isinstance(value, str) and bool(value.strip()) and len(value) <= 100
            and not re.search(r"[\x00-\x1f\x7f-\x9f\u2028\u2029\ud800-\udfff]", value))


def _check_import(source, date, fingerprint):
    if ((source != "" and not _label(source)) or not isinstance(date, str)
            or (date and (len(date) != 10 or calendar_date.fromisoformat(date).isoformat() != date))
            or not isinstance(fingerprint, str) or not re.fullmatch("[0-9a-f]{64}", fingerprint)):
        raise ValueError("来源、日期或导入摘要不符合要求。")


def _labels(title, kind, tags):
    if (not _label(title) or kind not in ("教程", "讨论", "混合") or not isinstance(tags, list)
            or len(tags) > 12 or not all(map(_label, tags))):
        raise ValueError("标题或类型无效，标签最多 12 个，每项最多 100 字。")


def _managed_header(head: str, record_id: str):
    # Only the desktop and local archive writer emit these headers. The portable
    # input reader accepts regular YAML and never imports local identity fields.
    yaml_text, sep, preamble = head.partition("\n---\n")
    if not sep or len(yaml_text) > 8192 or not yaml_text.startswith("---\nformat: ai-record/v1\n"):
        raise ValueError("record header")
    fields = {}
    for line in yaml_text.split("\n")[2:]:
        key, delim, raw = line.partition(": ")
        if not delim or key in fields:
            raise ValueError("record field")
        try:
            fields[key] = json.loads(raw)
        except RecursionError:
            raise ValueError("record field") from None
    expected = {"title", "kind", "tags", "scope", "date", "source", "record_id"}
    external = fields.get("scope") == EXTERNAL
    if external:
        expected |= {"source_date", "fingerprint"}
    elif "source_thread" in fields:
        expected |= {"source_thread", "source_checkpoint"}
        if any(not isinstance(fields.get(k), str) or not re.fullmatch("[0-9a-f]{64}", fields[k])
               for k in ("source_thread", "source_checkpoint")):
            raise ValueError("invalid conversation link")
    if (fields.keys() != expected or fields["record_id"] != record_id
            or not isinstance(fields["date"], str)):
        raise ValueError("record identity")
    _labels(fields["title"], fields["kind"], fields["tags"])
    lines = preamble.splitlines()
    if lines[:3] != ["# " + plain(fields["title"]), "", f"记录编号 \x60{record_id}\x60"]:
        raise ValueError("record preamble")
    checks = [line for line in lines[3:] if line.startswith("> **范围检查")]
    if len(checks) != 1:
        raise ValueError("record coverage")
    if external:
        _check_import(fields["source"], fields["source_date"], fields["fingerprint"])
        if checks not in ([UNVERIFIED], [REPORTED_GAP]):
            raise ValueError("external coverage")
        fields["coverage"] = "partial" if checks == [REPORTED_GAP] else "unknown"
        hints = [s.partition("　")[2] for s in lines if s.startswith("对话标记　")]
        if hints:
            if len(hints) != 1 or not re.fullmatch("[a-f0-9]{24}", hints[0]):
                raise ValueError("对话标记无效。")
            fields["thread_hint"] = hints[0]
    else:
        warning = COVER.fullmatch(checks[0])
        if (not warning or fields["source"] != "Codex"
                or fields["scope"] not in ("本次讨论", "仅配方", "指定片段")):
            raise ValueError("record scope")
        fields["coverage"] = "partial" if warning[1] == "部分可核对" else "no_obvious_gap"
    fields["date"] = datetime.fromisoformat(fields["date"])
    return fields, lines


def _legacy_header(head: str, record_id: str):
    lines = head.splitlines()
    if len(lines) < 8 or not lines[0].startswith("# ") or lines[4] != f"记录编号 \x60{record_id}\x60":
        raise ValueError("format")
    stamp = META.fullmatch(lines[2])
    warning = next((COVER.fullmatch(s) for s in lines[6:] if s.startswith("> **范围检查")), None)
    if not stamp or not warning:
        raise ValueError("metadata")
    tags = [display(tag) for tag in lines[6][3:].split(" · ")] if lines[6].startswith("标签　") else []
    title = display(lines[0][2:])
    if not title.strip() or len(title) > 100 or len(tags) > 32 or any(len(tag) > 100 for tag in tags):
        raise ValueError("metadata")
    return dict(title=title, kind=stamp[1], date=datetime.fromisoformat(stamp[2]), scope=stamp[3],
                tags=tags, source="Codex", record_id=record_id,
                coverage="partial" if warning[1] == "部分可核对" else "no_obvious_gap"), lines


def parse(record_id: str, path: Path, blob: bytes) -> Document:
    """Apply exactly the same document checks before publication and during retrieval."""
    if len(blob) > MAX_BYTES:
        raise ValueError("size")
    text = blob.decode("utf-8-sig").replace("\r\n", "\n")
    if "\x00" in text:
        raise ValueError("encoding")
    head, sep, body = text.partition("\n## ")
    if not sep:
        raise ValueError("format")
    reader = _managed_header if head.startswith("---\n") else _legacy_header
    meta, lines = reader(head, record_id)
    date = meta["date"]
    if date.tzinfo is None or date.strftime("%Y-%m") != path.parent.name:
        raise ValueError("date")
    doc = Document(path=path, body="## " + body, markdown=text, digest=hashlib.sha256(blob).hexdigest(),
                   topic_id=record_id, **meta)
    link = VERSION_FILE.search(path.name)
    fields = [s for s in lines if s.startswith("版本　")]
    if link or fields:
        match = VERSION.fullmatch(fields[0]) if len(fields) == 1 else None
        changes = [display(s[5:]) for s in lines if s.startswith("修改说明　")]
        if (not match or not link or link[1] != match[3] or int(match[1]) < 2
                or len(changes) != 1 or not 1 <= len(changes[0]) <= 100):
            raise ValueError("revision")
        doc.version, doc.mode, doc.topic_id = int(match[1]), match[2], match[3]
        doc.parent_id, doc.parent_sha256, doc.change = match[4], match[5], changes[0]
    return doc


def _check_duplicate(root, fingerprint):
    paths, skipped = candidates(root)
    if skipped:
        raise Refused("部分月份不可读，请核对后再导入。")
    needle = fingerprint.encode("ascii")
    for ident, path in paths:
        try:
            # Check only the bounded header under the import lock. Do not load
            # the body of every archive for each newly imported file.
            before = regular(path)
            with path.open("rb") as f:
                if not os.path.samestat(before, os.fstat(f.fileno())) or needle not in f.read(32768):
                    continue
            doc = load(ident, path)
        except (OSError, ValueError, Refused, OverflowError):
            continue  # An unreadable item cannot be a valid matching archive.
        if doc.fingerprint == fingerprint:
            raise Refused("相同的 Markdown 已导入，请刷新资料库。")


def import_record(root: Path, *, title: str, kind: str, tags: list[str], body: str, source: str,
                  date: str, fingerprint: str, parent: Document | None = None,
                  revision_title: str = "", thread_hint: str = "", confirmed_gap: bool = False,
                  confirm_request=None) -> Document:
    """Publish a confirmed desktop preview. No external ID, location or verification is accepted."""
    from revisions import exclusive, history

    _labels(title, kind, tags)
    _check_import(source, date, fingerprint)
    if revision_title and not _label(revision_title):
        raise Refused("请使用一到一百字的版本标题。")
    if thread_hint and not re.fullmatch("[a-f0-9]{24}", thread_hint):
        raise Refused("无效的对话标记。")
    if type(confirmed_gap) is not bool or (confirmed_gap and not is_chatgpt_source(source)):
        raise Refused("无法核实缺口标记。")
    if (not isinstance(body, str) or "\x00" in body or "\r" in body or len(body) > MAX_BYTES
            or not body.startswith("## 当前结论\n") or not body.partition("\n## ")[0][len("## 当前结论"):].strip()):
        raise ValueError("请提供以“## 当前结论”开头、含可用结论或进展的正文。")
    stamp = datetime.now().astimezone().isoformat(timespec="seconds")
    key = uuid4().hex
    lines = record_header(record_id=key, title=title, kind=kind, tags=tags, date=stamp,
                          scope=EXTERNAL, source=source, source_date=date, fingerprint=fingerprint)
    suffix = ""
    if parent is not None:
        if (not isinstance(parent, Document) or parent.scope != EXTERNAL or parent.title != title
                or not re.fullmatch("[0-9a-f]{32}", parent.topic_id)
                or not re.fullmatch("[0-9a-f]{32}", parent.record_id)):
            raise Refused("只能为已选中的同名外部导入记录建立新版。")
        suffix = "--discussion-revision-" + parent.topic_id
        lines += ["", f"版本　V{parent.version + 1} · 续存 · 主题 {parent.topic_id} · 上版 {parent.record_id}"
                  f" · SHA-256 {parent.digest}", "", "修改说明　" + plain(revision_title or "导入新版 Markdown")]
        if not thread_hint:
            thread_hint = parent.thread_hint
    if thread_hint:
        lines += ["", "对话标记　" + thread_hint]

    def verify_parent():
        if parent is not None:
            chain, current, _ = history(root, parent.record_id)
            if (chain[-1].record_id != current.record_id or chain[0].scope != EXTERNAL
                    or current.topic_id != parent.topic_id or current.version != parent.version
                    or current.path != parent.path or current.digest != parent.digest
                    or current.title != title or current.scope != EXTERNAL):
                raise Refused("所选版本已变化或不再是最新的导入记录，请刷新后重选。")

    lines += ["", REPORTED_GAP if confirmed_gap else UNVERIFIED, "", body]
    data = "\n".join(lines).encode()
    if len(data) > MAX_BYTES:
        raise ValueError("加上本机记录信息后超出 2 MiB，请精简内容。")
    folder = directory(root, stamp[:7])
    owner = regular(folder, True)

    def confirm(dest):
        _check_folder(folder)
        if not os.path.samestat(owner, regular(folder, True)):
            raise Refused("资料目录已变动，请重新选择。")
        verify_parent()
        parse(key, dest, data)
        if confirm_request is not None:
            confirm_request()

    with exclusive(root, "import"), (exclusive(root, parent.topic_id) if parent else nullcontext()):
        _check_duplicate(root, fingerprint)
        verify_parent()
        dest, _ = publish(folder, title, key, data, suffix=suffix, before_publish=confirm)
        doc = load(key, dest)
        if doc.digest != hashlib.sha256(data).hexdigest():
            raise Refused("回读与预览不一致，请核对文件。")
        return doc


def version_query(instruction: str) -> bool:
    return bool(re.match(r"^(版本|对比)(?:\s|$)", instruction))


TOPIC_SCOPE = r"仅结论|仅步骤|决策历程|待处理|完整内容"


def topic_query(instruction: str) -> bool:
    return instruction.startswith("继续讨论") or bool(re.search(TOPIC_SCOPE, instruction))


def selection(home: Path, activation: str, doc: Document) -> str:
    return _sign(home, f"selection:{activation}:{doc.record_id}:{doc.digest}", create=False)


def match_document(doc: Document, terms: list[str], tags: set[str], kind: str | None, restricted: bool):
    labels = {normalize(tag) for tag in doc.tags}
    if kind and kind != doc.kind or not labels.issuperset(tags):
        return None
    found = {}
    title = normalize(doc.title)
    for term in terms:
        if term in title:
            found[term] = (5, "标题", "")
        elif any(term in tag for tag in labels):
            found[term] = (4, "标签", "")
    if len(found) != len(terms) and not restricted:
        heading = "正文"
        for line in doc.body.splitlines():
            if line.startswith(("## ", "### ")):
                heading = line.lstrip("# ")[:40]
                continue
            visible = display(line.strip())
            plain = normalize(visible)
            for term in terms:
                if term in found:
                    continue
                pos = plain.find(term)
                if pos >= 0:
                    start = max(0, pos - 24)
                    snippet = ("…" if start else "") + visible[start:start+125]
                    if len(visible) > start+125:
                        snippet += "…"
                    found[term] = (1 if heading in {"讨论历程", "待验证"} else 3, heading, snippet)
            if len(found) == len(terms):
                break
    if len(found) != len(terms):
        return None
    sections = list(dict.fromkeys((["标签"] if tags else []) + [x[1] for x in found.values()]))
    excerpt = next((v[2] for v in found.values() if v[2]), "")
    return sum(v[0] for v in found.values()), sections, excerpt


def search(query: Search, *, root: Path, home: Path):
    session = verify(home, query.activation, action="find")
    if version_query(session.instruction):
        raise Refused("版本查询请使用 list_versions 或 compare_versions。")
    if topic_query(session.instruction):
        raise Refused("限定范围或继续讨论请使用 read_topic。")
    terms = list(dict.fromkeys(normalize(s) for s in query.keywords))
    tags = {normalize(tag) for tag in query.tags}
    instruction = normalize(session.instruction)
    if any(not s or s not in instruction for s in [*terms, *tags, *([query.kind] if query.kind else [])]):
        raise Refused("筛选条件必须来自本轮用户的查找指令。")
    restricted = title_only(instruction)
    paths, skipped = candidates(root)
    counts = Counter(key for key, _ in paths)
    results = []
    for key, path in paths:
        if counts[key] != 1:
            skipped += 1
            continue
        try:
            doc = load(key, path)
        except (OSError, ValueError, Refused, OverflowError):
            skipped += 1
            continue
        hit = match_document(doc, terms, tags, query.kind, restricted)
        if hit is None:
            continue
        score, sections, snippet = hit
        item = doc.metadata()
        item.update(matched_sections=sections, snippet=snippet)
        if not restricted:
            item["selection"] = selection(home, query.activation, doc)
        results.append((score if query.order == "relevance" else 0, doc.date, doc.version, key, item))
    results.sort(key=lambda row: row[:-1], reverse=True)
    end = query.offset + query.limit
    return dict(total=len(results), results=[row[-1] for row in results[query.offset:end]],
                next_offset=end if end < len(results) else None, skipped=skipped,
                title_only=restricted, order=query.order)


def read(query: Read, *, root: Path, home: Path):
    session = verify(home, query.activation, action="find")
    if version_query(session.instruction):
        raise Refused("本轮仅授权查看版本或差异。")
    if topic_query(session.instruction):
        raise Refused("本轮仅授权 read_topic 读取指定主题及范围。")
    if title_only(session.instruction):
        raise Refused("用户本轮只要求列出标题。")
    prefix = query.record_id.lower()
    if query.selection is None:
        ids = re.findall(r"(?<![0-9a-f])[0-9a-f]{8,32}(?![0-9a-f])", normalize(session.instruction))
        if prefix not in ids:
            raise Refused("请使用本轮明确指定的编号或搜索返回的选择凭据。")
    if query.offset and not query.expected_sha256:
        raise Refused("续读需要首段的文件摘要。")
    paths, skipped = candidates(root, prefix)
    if skipped:
        raise Refused("部分月份不可核实，无法唯一确定记录。")
    if not paths:
        raise Refused("没有找到对应编号的记录。")
    if len(paths) != 1:
        raise Refused("编号不唯一。请提供更长的编号，或核对重复的记录。")
    key, path = paths[0]
    try:
        doc = load(key, path)
    except (ValueError, OSError, Refused, OverflowError):
        raise Refused("记录不可读、格式损坏或身份不匹配。") from None
    if query.selection is not None and (prefix != key or
            not hmac.compare_digest(query.selection, selection(home, query.activation, doc))):
        raise Refused("候选记录已变化或不属于本轮查找，请重新检索。")
    if query.expected_sha256 and query.expected_sha256 != doc.digest:
        raise Refused("文件在读取期间发生变化，请重新查找。")
    if query.offset >= len(doc.markdown):
        raise Refused("读取位置超出记录范围。")
    end = query.offset + query.limit
    return dict(**doc.metadata(), path=str(path), sha256=doc.digest,
                markdown=doc.markdown[query.offset:end], offset=query.offset,
                next_offset=end if end < len(doc.markdown) else None)
