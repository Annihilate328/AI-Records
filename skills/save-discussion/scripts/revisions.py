"""Explicit topic operations. A revision is a new Markdown file, never a patch to its parent."""
from __future__ import annotations

from collections import Counter
from contextlib import contextmanager
import difflib
from hashlib import sha256
import hmac
import json
import os
from pathlib import Path
import re

from pydantic import Field

from archive import Note, Strict, coverage, plain, render, store
from check_context import Evidence, RECEIPT, Refused, _sign, regular, verify
from library import (Activation, Document, MAX_BYTES, VERSION_FILE, candidates, load,
                     is_chatgpt_source, title_only)

ID = r"[a-fA-F0-9]{8,32}"
PAGE = 8000


class Window(Strict):
    activation: Activation
    offset: int = Field(default=0, ge=0)
    expected_sha256: str | None = Field(default=None, pattern=r"^[a-f0-9]{64}$",
        description="继续翻页须传第一段返回的 sha256。目标由本轮指令与已核实的关联决定。")


class Prepare(Window):
    outline: bool = Field(default=False, description="优先传 true，仅取章节目录和局部更新凭据。完整续存传 false。")
    continuation: str | None = Field(default=None, pattern=f"^{RECEIPT}$",
        description="可选，同一会话最近一次明确继续讨论所获的回执。")


def page(query: Window, items, digest: str, size=PAGE):
    if (query.offset or query.expected_sha256) and query.expected_sha256 != digest:
        raise Refused("续读缺少原摘要或内容已变动，请重新核对。")
    if query.offset and query.offset >= len(items):
        raise Refused("翻页位置超出范围。")
    end = query.offset + size
    return items[query.offset:end], dict(sha256=digest, offset=query.offset,
                                        next_offset=end if end < len(items) else None)


def resolve(paths, prefix: str) -> tuple[str, Path]:
    matches = [(key, path) for key, path in paths if key.startswith(prefix.lower())]
    if len(matches) != 1:
        raise Refused("未找到唯一记录，请用查找功能核对编号或使用更长前缀。")
    return matches[0]


def checked(key, path) -> Document:
    try:
        return load(key, path)
    except (ValueError, OSError, Refused, OverflowError):
        raise Refused("版本文件无法核实，请检查格式、编号及是否为普通文件。") from None


def history(root: Path, prefix: str, second: str | None = None, *, verify_record=None):
    """Read only the chosen family. File names locate it, headers and parent digests verify it."""
    paths, skipped = candidates(root)
    if skipped:
        raise Refused("部分月份无法核实，不能确定版本关系。")
    key, path = resolve(paths, prefix)
    other = resolve(paths, second)[0] if second else None
    marker = VERSION_FILE.search(path.name)
    topic = marker[1] if marker else key
    counts = Counter(k for k, _ in paths)
    chain = []
    for ident, file in paths:
        link = VERSION_FILE.search(file.name)
        if ident == topic or link and link[1] == topic:
            if counts[ident] != 1:
                raise Refused("存在重复记录编号，请先核查原件。")
            doc = checked(ident, file)
            if doc.topic_id != topic:
                raise Refused("版本主题与原件不一致。")
            if verify_record is not None:
                verify_record(doc)
            # Keep metadata for validation, not a full copy of every growing snapshot.
            if ident != key and ident != other:
                doc.body = doc.markdown = ""
            chain.append(doc)
    chain.sort(key=lambda d: d.version)
    for i, doc in enumerate(chain):
        if doc.version != i+1 or (i and (doc.parent_id != chain[i-1].record_id
                                        or doc.parent_sha256 != chain[i-1].digest)):
            raise Refused("版本缺失、分叉或上版内容已变化，无法确认版本关系。")
    indexed = {d.record_id: d for d in chain}
    if other and other not in indexed:
        raise Refused("只能对比同一主题的两个版本。")
    return chain, indexed[key], indexed.get(other)


def require_independent(root, topic):
    """Guard physical-only writers without importing Qt or scanning unrelated bodies.

    The desktop owns the merge manifest. Even expired anchors must reserve both
    topic IDs until the user resolves the relationship in the desktop app.
    """
    folder = root / ".ar-merges"
    path = folder / "relations.json"
    limit = 4 * 1024 * 1024
    try:
        try:
            owner = regular(folder, True)
            before = regular(path)
        except FileNotFoundError:
            return
        if before.st_size > limit:
            raise ValueError
        with path.open("rb") as stream:
            if not os.path.samestat(before, os.fstat(stream.fileno())):
                raise ValueError
            data = stream.read(limit + 1)
        after = regular(path)
        if (not os.path.samestat(owner, regular(folder, True)) or not os.path.samestat(before, after)
                or before.st_size != len(data) or before.st_mtime_ns != after.st_mtime_ns):
            raise ValueError
        payload = json.loads(data.decode("ascii"))
        if (not isinstance(payload, list) or len(payload) != 2 or payload[0] != "ai-record/merges-v1"
                or not isinstance(payload[1], list)):
            raise ValueError
        mains, children = set(), set()
        for row in payload[1]:
            if (not isinstance(row, list) or len(row) != 7 or not all(isinstance(x, str) for x in row)
                    or not all(re.fullmatch("[0-9a-f]{32}", row[i]) for i in (0, 1, 3, 4))
                    or not all(re.fullmatch("[0-9a-f]{64}", row[i]) for i in (2, 5))
                    or row[6] not in ("version", "stage", "related")
                    or row[0] == row[3] or row[0] in children or row[3] in children or row[3] in mains):
                raise ValueError
            mains.add(row[0])
            children.add(row[3])
    except (OSError, ValueError, RecursionError, Refused):
        raise Refused("合并清单损坏或无法核对，请在桌面资料库概览中检查。未写入新版。") from None
    if topic in mains or topic in children:
        raise Refused("此主题已合并或关联。请在桌面使用「继续归档」，或在「管理合并」撤销关联后重试。")


def parent(home, session, root, prefix):
    chain, base, _ = history(root, prefix)
    require_independent(root, base.topic_id)
    # All local full, append and section updates pass through this check, both
    # before exposing the base and during publication. Reading remains allowed.
    if any(is_chatgpt_source(doc.source) for doc in chain):
        raise Refused("原 ChatGPT 链接保留独立历史。请用原链接更新，或用 $save-discussion 新建 保存本机讨论。")
    existing = next((d for d in chain if d.record_id == session.request), None)
    if existing:
        if existing.parent_id != base.record_id:
            raise Refused("同一请求已关联其他版本。")
    elif chain[-1].record_id != base.record_id:
        raise Refused("目标已不是最新版，请用 $find-discussion 版本 编号 核对后重新指定。")
    token = _sign(home, f"revision:{session.request}:{session.checkpoint}:{session.incremental}:"
                       f"{session.questions}:{base.record_id}:{base.digest}", create=False)
    return base, token


def prepare(query: Prepare, *, root: Path, home: Path):
    from associations import route
    session = verify(home, query.activation)
    selected = route(session, root, home=home, continuation=getattr(query, "continuation", None))
    if selected.choices:
        digest = sha256(repr(selected.choices).encode()).hexdigest()
        options, cursor = page(query, selected.choices, digest, 12)
        return dict(operation="选择", candidates=list(options), total=len(selected.choices), **cursor)
    if not selected.target:
        if query.offset or query.expected_sha256:
            raise Refused("目标已变化，请重新确认。")
        return dict(operation=selected.operation, prior_user_messages=session.questions)
    mode, prefix = selected.target
    base, token = parent(home, session, root, prefix)
    info = dict(parent=base.metadata(), operation=mode, incremental=session.incremental,
                prior_user_messages=session.questions, warnings=sorted(session.issues),
                since_record=selected.anchor if session.incremental else None,
                boundary=selected.boundary if session.incremental else "")
    if getattr(query, "outline", False) and mode == "续存" and not session.recipe_only:
        from sections import outline
        if query.offset or query.expected_sha256:
            raise Refused("目录无需翻页，请重新确认范围。")
        return dict(**info, **outline(home, base, token))
    # Appending never needs the prior body in the model context.
    source = base.markdown if mode == "续存" and not session.recipe_only else ""
    fragment, cursor = page(query, source, base.digest)
    return dict(**info, parent_token=token if cursor["next_offset"] is None else None,
                markdown=fragment, **cursor)


@contextmanager
def exclusive(root: Path, topic: str):
    regular(root, True)
    slot = root / f".{topic}.lock"
    try:
        stream = slot.open("xb")
    except FileExistsError:
        raise Refused("该主题正在更新或上次中断，请先核查，未写入新版。") from None
    owned = os.fstat(stream.fileno())
    try:
        with stream:
            yield
    finally:
        if os.path.samestat(owned, regular(slot)):
            slot.unlink()


def save_revision(note, session: Evidence, selected, *, root: Path, home: Path, partial=False):
    from associations import route
    revision = note if partial else note.revision
    continuation = revision.continuation
    mode, prefix = selected.target
    paths, skipped = candidates(root, prefix)
    if skipped:
        raise Refused("部分月份无法核实，不能确定版本关系。")
    ident, path = resolve(paths, prefix)
    link = VERSION_FILE.search(path.name)
    topic = link[1] if link else ident
    with exclusive(root, "ar-merges"), exclusive(root, topic):
        session = verify(home, note.activation)
        if route(session, root, home=home, continuation=continuation) != selected:
            raise Refused("关联或目标已变化，未写入。")
        base, token = parent(home, session, root, prefix)
        if base.topic_id != topic or (not partial and not hmac.compare_digest(token, revision.parent_token)):
            raise Refused("上版内容已变动或凭据与目标不符，未写入。")
        warnings = coverage(note, session)
        if (base.coverage == "unknown"
                or "> - 上版来自外部导入，原对话未核验" in base.markdown.partition("\n## ")[0]):
            warnings.append("上版来自外部导入，原对话未核验")
        elif base.coverage == "partial":
            warnings.append("上版存在未核实内容，请结合原件确认")
        if mode == "追加":
            if note.scope == "仅配方" or note.kind == "教程" or session.recipe_only:
                raise Refused("追加需要本次讨论历程，不能用于仅配方或纯教程。")
            # The managed importer validates labels. publish() always sanitizes
            # the resulting file name, including punctuation from an external title.
            if base.markdown.startswith("---\nformat: ai-record/v1\n"):
                note = note.model_copy(update={"title": base.title, "tags": base.tags})
            else:
                try:
                    note = Note.model_validate({**note.model_dump(), "title": base.title, "tags": base.tags})
                except ValueError:
                    raise Refused("无法安全沿用上版的标题或标签，请核对原件。") from None
        version = base.version + 1
        if partial:
            from sections import merge
            note, head, body = merge(revision, base, token, home, session, warnings)
            kind = note.kind
        else:
            kind = "混合" if mode == "追加" and base.kind != "讨论" else note.kind
            content = render(note, session, warnings, document_kind=kind).decode()
            head, body = content.split("\n## ", 1)
        link = (f"版本　V{version} · {mode} · 主题 {base.topic_id} · 上版 {base.record_id} · SHA-256 {base.digest}"
                f"\n\n修改说明　{plain(revision.change)}")
        head = head.replace("\n> **范围检查", f"\n{link}\n\n> **范围检查", 1)
        if mode == "追加":
            section = "### " + body.replace("\n## ", "\n### ")
            duplicate = (base.body.rstrip().endswith("\n\n" + section.rstrip())
                         or base.body.rstrip() == ("## " + body).rstrip())
            body = base.body[3:] + f"\n## 追加讨论 · V{version}\n\n" + section
        else:
            duplicate = (base.body.rstrip() == ("## " + body).rstrip()
                         and (base.title, base.kind, base.scope, base.tags)
                         == (note.title, kind, note.scope, list(dict.fromkeys(note.tags))))
        if duplicate:
            return dict(status="unchanged", verified=False, version=base.version,
                        reason="与上版内容相同，未创建重复版本。")
        data = (head + "\n## " + body).encode()
        if len(data) > MAX_BYTES:
            raise Refused("新版超出 2 MiB，请精简内容后续存。")
        def check_parent():
            if route(verify(home, note.activation), root, home=home, continuation=continuation) != selected:
                raise Refused("保存前关联或候选已变化，未发布。")
            current, current_token = parent(home, session, root, prefix)
            if current.path != base.path or not hmac.compare_digest(current_token, token):
                raise Refused("写入前上版已变化，未发布。")

        result = store(note, session, warnings, data, root, base.topic_id, version, home,
                       check_parent=check_parent)
        if partial:
            result["updated_sections"] = sorted(revision.updates.model_fields_set)
        return dict(**result, parent_id=base.record_id, mode=mode, change=revision.change)


def versions(query: Window, *, root: Path, home: Path):
    session = verify(home, query.activation, action="find")
    match = re.fullmatch(rf"版本\s+({ID})(?:\s+(?:只|仅)(?:列出|看)?标题)?[。]?", session.instruction)
    if not match:
        raise Refused("请用 $find-discussion 版本 编号 查看一个主题的版本。")
    chain, _, _ = history(root, match[1])
    latest = chain[-1]
    rows, cursor = page(query, chain, latest.digest, 20)
    restricted = title_only(session.instruction)
    return dict(total=len(chain), topic_id=latest.topic_id, latest_id=latest.record_id,
                versions=[dict(**d.metadata(), parent_id=d.parent_id,
                               change="" if restricted else d.change) for d in rows], **cursor)


def comparable(doc):
    status = {"partial": "部分可核对", "unknown": "原对话未核验", "no_obvious_gap": "未发现明显缺口"}
    return [f"标题　{doc.title}", f"标签　{' · '.join(doc.tags)}", f"类型　{doc.kind} · {doc.scope}",
            "核对范围　" + status[doc.coverage],
            *doc.body.splitlines()]


def compare(query: Window, *, root: Path, home: Path):
    session = verify(home, query.activation, action="find")
    match = re.fullmatch(rf"对比\s+({ID})(?:\s+({ID}))?[。]?", session.instruction)
    if not match:
        raise Refused("请用 $find-discussion 对比 编号，或指定同一主题的两个编号。")
    chain, left, right = history(root, match[1], match[2])
    if right is None:
        if left.version == 1:
            raise Refused("初版没有上一个版本可供对比。")
        previous = chain[left.version-2]
        left, right = checked(previous.record_id, previous.path), left
        if left.digest != previous.digest:
            raise Refused("读取时上版文件发生变化，请重新核对。")
    if left.record_id == right.record_id:
        raise Refused("请选择两个不同的版本。")
    before, after = comparable(left), comparable(right)
    delta = "\n".join(difflib.unified_diff(before, after, f"V{left.version}", f"V{right.version}",
                                           lineterm="", n=2))
    digest = sha256(f"{left.digest}:{right.digest}".encode()).hexdigest()
    diff, cursor = page(query, delta, digest)
    return dict(before=left.metadata(), after=right.metadata(), diff=diff, identical=not delta,
                after_change=right.change, **cursor)
