"""Rebuild conversation links from managed Markdown. Never read conversation logs here."""
from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from hashlib import sha256
from pathlib import Path
import re

from archive import directory, publish, readback
from check_context import Refused, regular, title_only
from library import candidates, load, normalize
from revisions import ID, exclusive, history, page

UNLINKS = ".discussion-links"


def _marker(record_id):
    return f"# 已解除对话关联\n\n截至记录 `{record_id}`。保留该主题的所有历史版本。\n".encode()


def _removed(root, record_id):
    folder = root / UNLINKS
    try:
        regular(folder, True)
    except FileNotFoundError:
        return False
    file = folder / f"removed-{record_id}.md"
    try:
        regular(file)
    except FileNotFoundError:
        return False
    readback(file, _marker(record_id))
    return True


def export_unlinks(root, records):
    """Only back up known, verified markers. Do not copy arbitrary hidden files."""
    for record_id in records:
        if re.fullmatch(ID, record_id) and _removed(root, record_id):
            yield f"{UNLINKS}/removed-{record_id}.md", _marker(record_id)


def _links(root, family):
    # A newer explicit save can relink one conversation. A removal must never
    # make an older version of that conversation active again.
    last = {d.source_thread: d for d in family if d.source_thread}
    return {key: d for key, d in last.items() if not _removed(root, d.record_id)}


def list_links(root: Path, topic_id: str) -> list[dict]:
    if not re.fullmatch("[a-f0-9]{32}", topic_id):
        raise Refused("主题编号无效。")
    family = history(root, topic_id)[0]
    if family[0].topic_id != topic_id:
        raise Refused("主题已变化，请刷新。")
    links = _links(root, family)
    return [dict(thread_key=k, version=d.version, record_id=d.record_id,
                 title=d.title, date=d.date.isoformat())
            for k, d in sorted(links.items(), key=lambda item: -item[1].version)]


def unlink(root: Path, topic_id: str, thread_key: str, record_id: str):
    """Append an immutable local revocation without invalidating parent hashes."""
    def confirm(_dest=None):
        if not any(x["thread_key"] == thread_key and x["record_id"] == record_id
                   for x in list_links(root, topic_id)):
            raise Refused("关联已变化，请重新打开对话关联。")

    confirm()
    with exclusive(root, topic_id):
        confirm()
        folder = directory(root, UNLINKS)
        publish(folder, "removed", record_id, _marker(record_id), before_publish=confirm)


def _index(root, request):
    paths, skipped = candidates(root)
    if skipped:
        raise Refused("资料库有不可读的月份，无法可靠定位主题。")
    groups = defaultdict(list)
    seen = set()
    for ident, path in paths:
        if ident in seen:
            raise Refused("记录编号重复，请先核对资料库。")
        seen.add(ident)
        # Idempotent replay resolves against the same parent, not its own output.
        if ident == request:
            continue
        try:
            doc = load(ident, path, header_only=True)
        except (OSError, ValueError, OverflowError, Refused):
            raise Refused("归档头无法核实，未自动选择主题。请核对原件或明确指定记录编号。") from None
        doc.markdown = doc.body = ""
        groups[doc.topic_id].append(doc)
    for family in groups.values():
        family.sort(key=lambda item: item.version)
        if any(d.version != i+1 or (i and d.parent_id != family[i-1].record_id)
               for i, d in enumerate(family)):
            raise Refused("主题版本缺失或分叉，请先核对原件。")
    return groups


@dataclass(frozen=True)
class Route:
    operation: str
    record_id: str = ""
    choices: tuple = ()
    anchor: str = ""
    boundary: str = ""

    @property
    def target(self):
        return (self.operation, self.record_id) if self.record_id else None


def _command(session):
    text = session.instruction.rstrip("。！!").strip()
    if not re.search("续存|追加", text):
        # Explicit new documents and restricted extracts do not read an old body.
        if (re.match(r"^(?:另存|新建|新文档|另建)", text) or session.recipe_only
                or session.tutorial_only or session.fragment_only or session.require_history
                or re.search(r"仅|只|片段", text)):
            return "新建", ""
        return "自动", ""
    match = re.fullmatch(r"(续存|追加)(?:[ \t]+([^\r\n]{1,120}))?", text)
    if not match:
        raise Refused("请使用“续存”或“追加”，可在后面指定标题或编号。")
    name = (match[2] or "").strip()
    if session.recipe_only:
        name = re.sub(r"(?:^|\s+)(?:仅配方|只保存最终配方)$", "", name)
    if (re.fullmatch("[a-fA-F0-9]{5,7}", name) or re.match(rf"{ID}\s+", name)
            or len(name) > (102 if name.startswith("《") else 101 if name.startswith("#") else 100)
            or (name.startswith("#") and not name[1:].strip())):
        raise Refused("请指定一个明确的标题、标签或至少八位的唯一编号。")
    return match[1], name


def named(latest, name, exact_only=False):
    literal = re.fullmatch(r"《([^《》]{1,100})》", name)
    key = normalize(literal[1] if literal else name)
    matches = [d for d in latest if normalize(d.title) == key]
    if not literal and not exact_only and (not matches or key.startswith("#")):
        matches = [d for d in latest if
                   (not key.startswith("#") and len(key) >= 2 and key in normalize(d.title))
                   or key.removeprefix("#").strip() in map(normalize, d.tags)]
    return matches


def choices(matches):
    return tuple(dict(title=d.title, version=d.version, date=d.date.isoformat(),
                      record_id=d.record_id) for d in sorted(matches, key=lambda d: d.record_id))


def options(query, matches):
    items = choices(matches)
    rows, cursor = page(query, items, sha256(repr(items).encode()).hexdigest(), 12)
    return dict(operation="选择", candidates=list(rows), total=len(items), **cursor)


def latest_save(session, root):
    """A successful save is a boundary. Failed commands do not move it."""
    if not session.marks:
        return None
    paths, skipped = candidates(root)
    if skipped:
        raise Refused("部分月份无法核实，无法确定整理范围。")
    active = {}
    for ident, path in paths:
        if ident in session.marks:
            if ident in active:
                raise Refused("保存位置对应多个文件，无法核实主题。")
            active[ident] = path
    for index, ident in reversed(list(enumerate(session.marks))):
        if ident in active:
            try:
                doc = load(ident, active[ident], header_only=True)
            except (ValueError, OSError, Refused, OverflowError):
                raise Refused("无法复核最近的保存位置，请核对原件。") from None
            if doc.source_thread == session.thread_key:
                return index, doc


def route(session, root: Path, *, home=None, continuation=None) -> Route:
    """Only this save command can authorize publication. A receipt narrows its target."""
    mode, name = _command(session)
    if mode == "新建":
        return Route("新建")
    literal = re.fullmatch(r"《([^《》]{1,100})》", name)
    exact_only = bool(literal)
    if title_only(session.instruction) and not literal:
        # A real title such as 周末购物清单 is not a request to list files.
        # Allow only an exact, unqualified title here, never a fuzzy lookup.
        if (not re.fullmatch(r".+(?:清单|列表|目录)", name)
                or re.search(r"只|仅|列出|展示|显示|返回|限制|不|勿|只给|标题|题名|文件名|元数据|正文", name)):
            raise Refused("本轮请求限制了正文访问，未读取上版。")
        exact_only = True
    if mode == "追加" and session.recipe_only:
        raise Refused("仅配方不能追加讨论，请改用续存。")
    last = latest_save(session, root)
    resume = session.resume if session.resume and (not last or last[0] < session.resume.saves) else None
    if continuation and (not resume or name):
        raise Refused("此继续讨论回执不适用于本轮目标。")
    explicit_id = re.fullmatch(ID, name)
    if explicit_id:
        family, chosen, _ = history(root, name)
        # Keep explicit IDs strict even when this conversation has other links.
        family = [d for d in family if d.record_id != session.request]
        if not family or family[-1].record_id != chosen.record_id:
            raise Refused("目标已不是最新版，请核对后重新指定。")
    else:
        groups = _index(root, session.request)
        latest = [chain[-1] for chain in groups.values()]
        if name:
            matches = named(latest, name, exact_only)
        elif resume:
            from topics import resumed_target
            matches = [resumed_target(home, root, session, groups, continuation)]
        else:
            matches = [d for d in latest if session.thread_key in _links(root, groups[d.topic_id])]
        if not matches:
            if mode == "自动":
                return Route("新建")
            raise Refused("没有匹配的资料。请指定已保存的标题或用“新建”另存，未写入。")
        if len(matches) > 1:
            return Route("选择", choices=choices(matches))
        chosen = matches[0]
        family = groups[chosen.topic_id]

    if mode == "自动":
        mode = "续存"
    previous = _links(root, family).get(session.thread_key)
    # Across topics never include older dialogue from the intervening topic.
    anchor = previous.record_id if previous else ""
    boundary = "上次保存" if previous else ""
    if resume:
        if "会话曾回退" in session.issues:
            raise Refused("会话曾回退，不能确定继续讨论的位置。")
        if not name and last and last[1].topic_id == chosen.topic_id and not previous:
            raise Refused("已解除该主题的关联，请按最新编号明确续存。")
        session.narrow(resume.position)
        session.resumed = True
        anchor, boundary = resume.request, "继续讨论"
        if name or session.resume_count > 1 or last and last[1].topic_id != chosen.topic_id:
            session.issues.add("会话可能涉及多个主题，仅核对最近一次继续讨论之后的相关发言")
    elif name and last and last[1].topic_id != chosen.topic_id and not _removed(root, last[1].record_id):
        recent = last[1]
        if "会话曾回退" in session.issues or not session.since(recent.record_id, recent.source_checkpoint):
            raise Refused("无法核实切换主题的位置，请重新继续讨论。")
        anchor, boundary = recent.record_id, "其他主题保存"
        session.issues.add("会话中有多个主题，仅核对最近一次保存之后与选定主题相关的发言")
    elif previous:
        if "会话曾回退" in session.issues or not session.since(previous.record_id, previous.source_checkpoint):
            if not name:
                raise Refused("无法核实上次保存位置，请检查会话回退或缺口，再按标题明确续存。")
            session.issues.add("上次保存位置无法核实，按当前可见范围重新整理")
            session.incremental = False
    if session.incremental and not session.questions:
        history(root, chosen.record_id)
        return Route("无变化", anchor=anchor, boundary=boundary)
    return Route(mode, chosen.record_id, anchor=anchor, boundary=boundary)
