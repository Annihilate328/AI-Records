"""Validation, coverage and exclusive publication of one readable note per invocation."""
from __future__ import annotations

import hashlib
import json
import os
import re
import unicodedata
from pathlib import Path
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, field_validator, model_validator

from check_context import Evidence, RECEIPT, Refused, regular, verify

Text = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=6000)]
Short = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)]
Items = Annotated[list[Text], Field(max_length=100)]


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class Change(Strict):
    stage: Literal["初始方案", "AI 建议", "用户要求", "已采纳", "已放弃", "待验证"]
    detail: Text
    reason: Text | None = None


class Coverage(Strict):
    visible_questions: int | None = Field(ge=0, description="能独立数清的此前用户消息数，不含保存指令。不确定用 null。")
    first_anchor: str = Field(default="", max_length=40, description="首条用户发言的非敏感原文片段，仅在内存中核对。")
    last_anchor: str = Field(default="", max_length=40, description="保存指令前最后一条用户发言的非敏感原文片段。")
    gaps: Items = Field(default_factory=list, description="发现的上下文缺口，不含原文。")


class Revision(Strict):
    parent_token: str = Field(pattern=r"^[a-f0-9]{32}$", description="本轮 prepare_revision 返回的上版凭据。")
    continuation: str | None = Field(default=None, pattern=f"^{RECEIPT}$")
    change: Short = Field(description="这次修改了什么，依据不明时不推测原因。")

    @field_validator("change")
    @classmethod
    def valid_change(cls, value):
        if not plain(value):
            raise ValueError("empty change")
        return value


class Note(Strict):
    activation: str = Field(min_length=1, max_length=110, description="仅来自本轮手动调用后 check_context.py 的 activation。")
    title: Short
    kind: Literal["教程", "讨论", "混合"]
    scope: Literal["本次讨论", "仅配方", "指定片段"]
    tags: list[Short] = Field(default_factory=list, max_length=12)
    summary: Text = Field(description="最终做法、结论或当前进展，未决定写尚未决定。")
    materials: Items = Field(default_factory=list)
    steps: Items = Field(default_factory=list)
    cautions: Items = Field(default_factory=list)
    history: list[Change] = Field(default_factory=list, max_length=100)
    pending: Items = Field(default_factory=list)
    coverage: Coverage
    revision: Revision | None = Field(default=None, description="prepare_revision 确认本轮续存或追加时必填。")

    @field_validator("title")
    @classmethod
    def filename_safe(cls, value):
        if re.search(r'[\x00-\x1f\x7f-\x9f/\\<>:"|?*\u2028-\u202e\u2066-\u2069]', value) or value in {".", ".."}:
            raise ValueError("invalid title")
        return value

    @model_validator(mode="after")
    def consistent(self):
        if self.scope == "仅配方":
            if (self.kind != "教程" or not self.materials or self.history
                    or self.pending or self.steps or self.cautions):
                raise ValueError("recipe fields")
        if self.kind in ("讨论", "混合") and not self.history:
            raise ValueError("missing history")
        if self.kind in ("教程", "混合") and not (self.materials or self.steps):
            raise ValueError("missing tutorial")
        if any(re.search(r"[\x00-\x1f\x7f-\x9f\u2028\u2029]", tag) for tag in self.tags):
            raise ValueError("invalid tags")
        if len(self.model_dump_json().encode("utf-8")) > 192 * 1024:
            raise ValueError("size")
        return self


def coverage(note: Note, session: Evidence) -> list[str]:
    issues = sorted(session.issues)
    review = note.coverage
    if review.visible_questions != session.questions:
        issues.append("可见用户消息数与本机记录不一致或无法核对")
    for label, quote, text in [("首条", review.first_anchor, session.first),
                               ("末条", review.last_anchor, session.last)]:
        anchor = quote.strip()
        if not anchor or len(anchor) < min(len(text), 4) or anchor not in text:
            issues.append(f"未核实{label}用户发言")
    issues.extend(review.gaps)
    return list(dict.fromkeys(issues))


def plain(text: str) -> str:
    """Keep generated entries on one line and prevent active Markdown/HTML embeds."""
    value = " ".join(text.split())
    value = "".join(c for c in value if unicodedata.category(c) != "Cc")
    value = value.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
    return re.sub(r"([\\\[\]*_~!#|])", r"\\\1", value)


def record_header(*, record_id, title, kind, tags, date, scope, source, **fields) -> list[str]:
    """Emit the small JSON-compatible subset of YAML used by managed ai-record/v1 files."""
    metadata = dict(record_id=record_id, title=title, kind=kind,
                    tags=list(dict.fromkeys(tags)), date=date, scope=scope, source=source, **fields)
    return ["---", "format: ai-record/v1",
            *(key + ": " + json.dumps(value, ensure_ascii=False) for key, value in metadata.items()),
            "---", f"# {plain(title)}", "", f"记录编号 \x60{record_id}\x60"]


def render_head(note, session: Evidence, issues: list[str], *, document_kind=None):
    status = "部分可核对" if issues else "未发现明显缺口"
    size = "长对话" if session.long else "常规对话"
    link = dict(source_thread=session.thread_key, source_checkpoint=session.checkpoint) if session.checkpoint else {}
    lines = record_header(record_id=session.request, title=note.title, kind=document_kind or note.kind,
                          tags=note.tags, date=session.date, source="Codex", scope=note.scope, **link)
    span = "上次保存后新增" if session.incremental else "保存前有"
    if session.resumed:
        span = "继续讨论后新增"
    lines += ["", f"> **范围检查 · {status}**　{size}，{span} {session.questions} 条用户消息。",
              "> 根据当前可见内容整理，未附聊天全文。"]
    lines += [f"> - {plain(issue)}" for issue in issues]
    return "\n".join(lines) + "\n"


HEADINGS = dict(summary="当前结论", materials="材料与条件", steps="操作步骤",
                cautions="注意事项", history="讨论历程", pending="待验证")


def render_section(name, value):
    lines = ["## " + HEADINGS[name], ""]
    if name == "summary":
        lines.append(plain(value))
    elif name == "history":
        for i, change in enumerate(value, 1):
            lines.append(f"{i}. **{change.stage}**　{plain(change.detail)}")
            if change.reason:
                lines.append("   - 依据　" + plain(change.reason))
    else:
        for i, item in enumerate(value, 1):
            prefix = f"{i}." if name == "steps" else "-"
            lines.append(f"{prefix} {plain(item)}")
    return "\n".join(lines) + "\n"


def render(note: Note, session: Evidence, issues: list[str], *, document_kind=None) -> bytes:
    head = render_head(note, session, issues, document_kind=document_kind)
    body = [render_section(name, value) for name in HEADINGS if (value := getattr(note, name))]
    return "\n".join([head, *body]).encode("utf-8")


def directory(root: Path, month: str) -> Path:
    if not root.is_absolute() or ".." in root.parts or str(root).startswith("\\\\"):
        raise Refused("资料库必须是本机绝对目录。")
    for path in reversed(root.parents):
        regular(path, True)
    for path in [root, root / month]:
        path.mkdir(exist_ok=True)
        regular(path, True)
    return root / month


def readback(file: Path, expected: bytes):
    info = regular(file)
    if info.st_size == len(expected):
        with file.open("rb") as fp:
            if os.path.samestat(info, os.fstat(fp.fileno())) and fp.read(len(expected) + 1) == expected:
                if os.path.samestat(info, regular(file)):
                    return
    raise Refused("文件已变化或回读不一致，不能确认保存成功。")


def publish(folder: Path, title: str, key: str, data: bytes, *, suffix: str = "",
            before_publish=None) -> tuple[Path, bool]:
    # A deterministic staging file serializes competing writers, including title changes.
    owner = regular(folder, True)
    slot = folder / f".{key}.part"
    stem = re.sub(r'[\x00-\x1f/\\<>:"|?*\u202a-\u202e\u2066-\u2069]', "-", title[:50]).rstrip(". ")
    if not stem or stem.startswith(".") or (os.name == "nt" and os.path.isreserved(stem)):
        stem = "记录-" + stem
    dest = folder / f"{stem}{suffix}-{key}.md"
    try:
        stream = slot.open("xb")
    except FileExistsError:
        raise Refused("同一请求正在写入或有中断留下的临时文件，请先核查。") from None
    staged = os.fstat(stream.fileno())
    try:
        with stream:
            matches = list(folder.glob(f"*-{key}.md"))
            if matches:
                if len(matches) != 1 or matches[0].name != dest.name:
                    raise Refused("同一请求已有其他版本，已保留原件。")
                readback(dest, data)
                return dest, False
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        if before_publish:
            before_publish(dest)
        for parent in reversed(folder.parents):
            regular(parent, True)
        if not os.path.samestat(owner, regular(folder, True)) or not os.path.samestat(staged, regular(slot)):
            raise Refused("暂存文件或资料目录发生变化，未发布。")
        readback(slot, data)
        if os.name == "nt":
            os.rename(slot, dest)  # Windows fails if destination exists.
            stream = None
        else:
            os.link(slot, dest)  # Atomic no-replace on POSIX.
            slot.unlink()
            stream = None
        readback(dest, data)
        return dest, True
    finally:
        if (stream is not None and os.path.lexists(slot)
                and os.path.samestat(owner, regular(folder, True))
                and os.path.samestat(staged, regular(slot))):
            slot.unlink()


def save(note: Note, *, root: Path, home: Path) -> dict:
    from associations import route
    from revisions import save_revision

    session = verify(home, note.activation)
    if session.recipe_only and note.scope != "仅配方":
        raise Refused("用户只要求配方，请去掉讨论、步骤和待定项。")
    if session.tutorial_only and (note.kind != "教程" or note.scope != "指定片段"
                                  or note.history or note.pending or not note.steps):
        raise Refused("用户只要求最终教程，请用指定片段保留操作步骤，去掉讨论和待定项。")
    if session.fragment_only and (note.scope != "指定片段" or note.kind != "讨论"
                                  or note.materials or note.steps or note.cautions):
        raise Refused("请用指定片段仅整理用户点明的讨论，不附其他内容。")
    if session.require_history and not note.history:
        raise Refused("用户要求保留讨论历程，请核实可见范围并按时间整理。")
    selected = route(session, root, home=home, continuation=note.revision and note.revision.continuation)
    if selected.choices:
        raise Refused("匹配多个主题，请按标题或编号重新主动指定，未写入。")
    if selected.operation == "无变化":
        return dict(status="unchanged", verified=False, reason="上次保存后未发现新增讨论，未写入。")
    if selected.target or note.revision:
        if not selected.target or not note.revision:
            raise Refused("请先核实本轮目标与上版，未另建记录。")
        return save_revision(note, session, selected, root=root, home=home)

    def confirm_new():
        if route(verify(home, note.activation), root, home=home) != selected:
            raise Refused("写入前关联已变化，未新建。")

    warnings = coverage(note, session)
    data = render(note, session, warnings)
    return store(note, session, warnings, data, root, session.request, 1, home, check_parent=confirm_new)


def store(note, session, warnings, data, root, topic_id, version, home, *, check_parent=None):
    from library import parse

    def confirm(dest):
        try:
            doc = parse(session.request, dest, data)
        except (ValueError, OverflowError):
            raise Refused("新文档无法按档案格式读取，未发布。") from None
        if doc.topic_id != topic_id or doc.version != version:
            raise Refused("新文档的版本关系不一致，未发布。")
        if check_parent:
            check_parent()
        # A newer message, cancellation or completed turn invalidates the pending write.
        if verify(home, note.activation).checkpoint != session.checkpoint:
            raise Refused("讨论内容已变化，请重新核对。")

    folder = directory(root, session.date[:7])
    suffix = f"--discussion-revision-{topic_id}" if version > 1 else ""
    file, created = publish(folder, note.title, session.request, data, suffix=suffix, before_publish=confirm)
    return dict(status="saved" if created else "already_saved", verified=True,
                topic_id=topic_id, version=version,
                record_id=session.request, title=note.title, path=str(file), scope=note.scope,
                coverage="partial" if warnings else "no_obvious_gap", warnings=warnings,
                prior_user_messages=session.questions, long=session.long,
                conversation=session.thread_key[:12], incremental=session.incremental,
                bytes=len(data), sha256=hashlib.sha256(data).hexdigest())
