"""Narrow read and update operations on a verified immutable parent."""
from __future__ import annotations

from dataclasses import dataclass
from hashlib import sha256
import hmac
import re
from typing import Literal

from pydantic import Field, model_validator

from archive import (HEADINGS, Change, Coverage, Items, Short, Strict, Text,
                     plain, render_head, render_section)
from check_context import RECEIPT, Refused, _sign, verify
from library import Activation, EXTERNAL
from revisions import Window, page, parent, save_revision

Section = Literal["summary", "materials", "steps", "cautions", "history", "pending"]
TOKEN = r"^[a-f0-9]{32}$"
FIELDS = {heading: field for field, heading in HEADINGS.items()}
ALIASES = {"目标与做法": "summary", "结论与进展": "summary",
           "决策历程": "history", "待处理": "pending"}
VIEWS = {"仅结论": {"summary"}, "仅步骤": {"steps"}, "决策历程": {"history"},
         "待处理": {"pending"}, "继续讨论": {"summary", "pending"}}


class ReadSections(Window):
    outline_token: str = Field(pattern=TOKEN)
    sections: list[Section] = Field(min_length=1, max_length=6,
        description="本次将改写的章节名，每项一次。不存在的章节可先读取空结果再添加。")
    continuation: str | None = Field(default=None, pattern=f"^{RECEIPT}$")
    page_token: str | None = Field(default=None, pattern=TOKEN)


class Updates(Strict):
    summary: Text | None = None
    materials: Items | None = None
    steps: Items | None = None
    cautions: Items | None = None
    history: list[Change] | None = Field(default=None, max_length=100)
    pending: Items | None = None

    @model_validator(mode="after")
    def supplied(self):
        if not self.model_fields_set or any(getattr(self, k) is None for k in self.model_fields_set):
            raise ValueError("missing update")
        if self.summary and not plain(self.summary):
            raise ValueError("empty summary")
        for key in self.model_fields_set - {"summary", "history"}:
            if any(not plain(item) for item in getattr(self, key)):
                raise ValueError("empty list entry")
        if any(not plain(c.detail) or c.reason and not plain(c.reason) for c in self.history or []):
            raise ValueError("empty history entry")
        return self


class Patch(Strict):
    activation: Activation
    patch_token: str = Field(pattern=TOKEN, description="本轮 read_sections 最后一页的章节凭据。")
    updates: Updates = Field(description="只提交所读章节的完整新值。省略的字段原样保留，空列表移除可选章节。")
    change: Short
    coverage: Coverage
    continuation: str | None = Field(default=None, pattern=f"^{RECEIPT}$")

    @model_validator(mode="after")
    def bounded(self):
        if not plain(self.change) or len(self.model_dump_json().encode()) > 192 * 1024:
            raise ValueError("invalid update")
        return self


@dataclass
class Block:
    level: int
    heading: str
    raw: str

    @property
    def field(self):
        return FIELDS.get(self.heading) or ALIASES.get(self.heading)


def markdown_lines(body):
    """Keep raw lines, masking fenced examples from heading and decision matching."""
    fence = ""
    for line in body.splitlines(keepends=True):
        text = line.rstrip("\r\n")
        if fence:
            if re.fullmatch(r" {0,3}" + fence[0] + "{%d,}" % len(fence) + r"[ \t]*", text):
                fence = ""
        elif marker := re.match(r" {0,3}(\x60{3,}|~{3,})", text):
            fence = marker[1]
        else:
            yield line, text
            continue
        yield line, ""
    if fence:
        raise Refused("章节的代码围栏未闭合，无法可靠分段。")


def blocks(body):
    """Keep the exact text of untouched sections, including any code samples."""
    start = 0
    level = 0
    heading = ""
    position = 0
    for line, text in markdown_lines(body):
        if match := re.fullmatch(r" {0,3}(#{1,6})(?:[ \t]+(.*))?", text):
            if start != position:
                yield Block(level, heading, body[start:position])
            level, heading, start = len(match[1]), (match[2] or "").strip(), position
        position += len(line)
    yield Block(level, heading, body[start:])


def decisions(raw):
    """Only take labelled entries and their own evidence, never an adjacent paragraph."""
    lines = [text for _, text in markdown_lines(raw)]
    for i, line in enumerate(lines):
        match = re.fullmatch(r"\d+[.、]\s*\*\*(已采纳|已放弃|用户要求|初始方案|待验证|AI 建议)\*\*\s*(.+)", line)
        if not match:
            continue
        detail = match[2].strip()
        if len(detail) > 180:
            detail = detail[:180] + "…"
        entry = f"- **{match[1]}**　{detail}"
        if i+1 < len(lines) and (reason := re.fullmatch(r"\s*-\s*依据[\s：:]+(.+)", lines[i+1])):
            evidence = reason[1].strip()
            entry += "\n  - 依据　" + evidence[:180] + ("…" if len(evidence) > 180 else "")
        yield match[1], entry


def excerpts(body, scope):
    groups, appendix = [], ""
    selected_level = 0
    adopted, discussion = [], []
    for block in blocks(body):
        # A selected section owns its descendants. Nested examples elsewhere
        # cannot independently qualify as fields, even if their titles match.
        if selected_level and block.level > selected_level:
            groups[-1].append(block.raw)
            continue
        selected_level = 0
        if block.level <= 2:
            appendix = block.heading if block.level == 2 and re.fullmatch(r"追加讨论 · V\d+", block.heading) else ""
        if block.level != 2 and not (block.level == 3 and appendix):
            continue
        if scope == "继续讨论" and block.field == "history":
            for stage, entry in decisions(block.raw):
                discussion.append(entry)
                if stage == "已采纳":
                    adopted.append(entry)
        if block.field in VIEWS[scope]:
            selected_level = block.level
            groups.append([block.raw])
            if appendix:
                groups[-1].insert(0, "## " + appendix + "\n\n")
    parts = ["".join(group).rstrip() for group in groups]
    if adopted or discussion:
        parts.append("## 关键讨论节选\n\n" + "\n".join((adopted or discussion)[-3:]))
    return "\n\n".join(parts)


def editable(base):
    if base.scope == "仅配方" or len(base.tags) > 12:
        raise Refused("请按原范围完整续存。")
    rows = list(blocks(base.body))
    fields = {}
    for i, block in enumerate(rows):
        if block.level == 2 and block.field:
            if block.field in fields or not block.raw.partition("\n")[2].strip():
                raise Refused("章节重复或无内容，无法局部修改。")
            if i+1 < len(rows) and rows[i+1].level > 2:
                raise Refused("章节包含子标题，请按完整上版核对。")
            fields[block.field] = block
    if not rows or rows[0].field != "summary" or "summary" not in fields:
        raise Refused("缺少可识别的当前结论。")
    return rows, fields


def ticket(home, parent_token, phase, fields=()):
    return _sign(home, f"sections:{phase}:{parent_token}:{','.join(sorted(fields))}", create=False)


def outline(home, base, token):
    try:
        rows, fields = editable(base)
    except Refused as exc:
        return dict(full_required=True, reason=str(exc))
    catalog = {k: dict(heading=v.heading, characters=len(v.raw),
                       lines=sum(bool(line.strip()) for line in v.raw.splitlines()[1:]))
               for k, v in fields.items()}
    return dict(outline=catalog, preserved_blocks=len(rows)-len(fields),
                outline_token=ticket(home, token, "outline"))


def authorize(query, root, home):
    from associations import route
    session = verify(home, query.activation)
    selected = route(session, root, home=home, continuation=query.continuation)
    if (selected.operation != "续存" or session.recipe_only or session.tutorial_only
            or session.require_history or session.fragment_only):
        raise Refused("本轮未选定可局部更新的唯一续存目标。")
    return session, selected


def read_sections(query: ReadSections, *, root, home):
    session, selected = authorize(query, root, home)
    base, token = parent(home, session, root, selected.record_id)
    if (len(set(query.sections)) != len(query.sections)
            or not hmac.compare_digest(query.outline_token, ticket(home, token, "outline"))):
        raise Refused("章节重复或目录凭据已失效。")
    _, fields = editable(base)
    names = sorted(query.sections)
    content = "\n".join(fields[k].raw for k in names if k in fields)
    digest = sha256(f"{base.digest}:{','.join(names)}".encode()).hexdigest()
    if query.offset and not hmac.compare_digest(query.page_token or "",
                                                ticket(home, token, str(query.offset), names)):
        raise Refused("续读须使用上一页的分页凭据。")
    text, cursor = page(query, content, digest)
    result = dict(sections=names, missing=[k for k in names if k not in fields], markdown=text, **cursor)
    if cursor["next_offset"] is not None:
        result["page_token"] = ticket(home, token, str(cursor["next_offset"]), names)
    else:
        result["patch_token"] = ticket(home, token, "patch", names)
    return result


@dataclass
class Inherited:
    activation: str
    title: str
    kind: str
    scope: str
    tags: list[str]
    coverage: Coverage


def merge(patch, base, token, home, session, warnings):
    names = patch.updates.model_fields_set
    if not hmac.compare_digest(patch.patch_token, ticket(home, token, "patch", names)):
        raise Refused("上版或章节已变化，或凭据与指定章节不符，未写入。")
    rows, fields = editable(base)
    updated = {key: getattr(patch.updates, key) for key in names}
    present = (fields.keys() - names) | {key for key, value in updated.items() if value}
    tutorial = {"materials", "steps"}
    if ((base.kind in {"讨论", "混合"} and "history" in names and "history" not in present)
            or (base.kind in {"教程", "混合"} and names & tutorial and not present & tutorial)
            or (base.kind == "教程" and "history" in names and updated["history"])
            or (base.kind == "讨论" and (present & tutorial) - fields.keys())):
        raise Refused("修改后章节与原记录类型不一致，请完整核对类型与内容。")
    order = {key: i for i, key in enumerate(HEADINGS)}
    for key in HEADINGS:
        if key in updated and key not in fields and updated[key]:
            at = next((i for i, row in enumerate(rows) if row.level != 2
                       or order.get(row.field, len(order)) > order[key]), len(rows))
            rows.insert(at, Block(2, HEADINGS[key], ""))
    parts = []
    for row in rows:
        if row.level == 2 and row.field in updated:
            if value := updated[row.field]:
                if parts and not parts[-1].endswith("\n\n"):
                    parts.append("\n" if parts[-1].endswith("\n") else "\n\n")
                parts.append(render_section(row.field, value) + ("" if row is rows[-1] else "\n"))
        else:
            parts.append(row.raw)
    body = "".join(parts)
    note = Inherited(patch.activation, base.title, base.kind,
                     "本次讨论" if base.scope == EXTERNAL else base.scope, base.tags, patch.coverage)
    return note, render_head(note, session, warnings), body[3:]


def save_patch(patch: Patch, *, root, home):
    session, selected = authorize(patch, root, home)
    return save_revision(patch, session, selected, root=root, home=home, partial=True)
