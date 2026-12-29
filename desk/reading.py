"""Read-only presentation of verified discussion archives. No file or network access."""
from __future__ import annotations

from bisect import bisect_left
from collections import Counter, defaultdict
from collections.abc import Iterable
from io import StringIO
from itertools import groupby
import re
from typing import NamedTuple

from library import Document, display


SUMMARIES = {"当前结论", "结论与进展", "目标与做法"}
DECISION = re.compile(r"\d+\.\s+\*\*(初始方案|AI 建议|用户要求|已采纳|已放弃|待验证)\*\*\s+(.+)")
REASON = re.compile(r"-\s+依据\s+(.+)")
STEP = re.compile(r"\d+\.\s+(.+)")
MAX_ENTRIES = 50_000
MAX_DIFF_ROWS = 2_000
MAX_PAIRS = 200_000
MAX_TIMELINE_CHARS = 8 * 1024 * 1024


class Item(NamedTuple):
    type: str
    text: str
    stage: str = ""
    reason: str = ""


def _entries(doc: Document):
    """Parse archive.render syntax before unescaping, so literal punctuation stays literal."""
    heading = ""
    pending = None
    fence = ""
    count = 0
    for raw in StringIO(doc.body):
        line = raw.strip()
        marker = re.match(r"^(\x60{3,}|~{3,})", line)
        literal = bool(fence or marker)
        if marker:
            if not fence:
                fence = marker[1]
            elif marker[1].startswith(fence) and line == marker[1]:
                fence = ""
        if pending:
            reason = None if literal else REASON.fullmatch(line)
            yield 0, heading, pending._replace(reason=display(reason[1])) if reason else pending
            pending = None
            if reason:
                continue
        if not line:
            continue
        count += 1
        if count > MAX_ENTRIES:
            raise ValueError("单份记录条目过多，请查看 Markdown 原件。")
        if literal:
            yield 0, heading, Item("code", raw.rstrip("\r\n"))
            continue
        if line.startswith(("## ", "### ")):
            hashes, _, title = line.partition(" ")
            heading = display(title.strip())
            yield len(hashes), heading, None
            continue
        if heading == "讨论历程" and (match := DECISION.fullmatch(line)):
            pending = Item("decision", display(match[2]), match[1])
            continue
        # A summary can itself begin with "- " or "1. ". It is always free text.
        if heading not in SUMMARIES and line.startswith("- "):
            item = Item("bullet", display(line[2:]))
        elif heading not in SUMMARIES and (match := STEP.fullmatch(line)):
            item = Item("step", display(match[1]))
        else:
            item = Item("text", display(line))
        yield 0, heading, item
    if pending:
        yield 0, heading, pending


def blocks(doc: Document) -> list[dict]:
    """Preserve empty append markers and the order of recurring subheadings."""
    result = []
    for level, heading, item in _entries(doc):
        if level or not result:
            result.append(dict(heading=heading or "正文", items=[]))
        if item is not None:
            result[-1]["items"].append(item._asdict())
    return result


def _events(doc: Document):
    decisions = []
    summary = []
    has_history = False
    for _, heading, item in _entries(doc):
        if item is None or item.type == "code":
            continue
        if item.type == "decision":
            decisions.append((item.stage, item.text, item.reason))
            has_history = True
        elif heading == "待验证":
            decisions.append(("待验证", item.text, ""))
        elif heading in SUMMARIES:
            summary.append(("当前结论", item.text, ""))
    if not has_history:
        yield from summary
    yield from decisions


def timeline(docs: Iterable[Document]) -> list[dict]:
    """Consume a verified chain in version order, retaining only the last snapshot's counts."""
    result = []
    remaining = MAX_TIMELINE_CHARS

    def emit(doc, stage, text, reason):
        nonlocal remaining
        remaining -= len(text) + len(reason)
        if len(result) >= MAX_ENTRIES or remaining < 0:
            raise ValueError("时间线内容过多，请分版本查看原件。")
        result.append(dict(version=doc.version, record_id=doc.record_id, stage=stage,
                           text=text, reason=reason))

    previous = Counter()
    for doc in docs:
        if doc.change:
            emit(doc, doc.mode, doc.change, "")
        current = Counter()
        for event in _events(doc):
            current[event] += 1
            # Match by occurrence as well as content. A repeated new decision may be intentional.
            if current[event] > previous[event]:
                emit(doc, *event)
        previous = current
    return result


def metadata_lines(doc: Document):
    """Visible metadata, excluding link hashes and changing IDs."""
    meta = "记录信息"
    yield meta, "标题　" + doc.title
    for tag in doc.tags:
        yield meta, "标签　" + tag
    yield meta, "类型　" + doc.kind
    yield meta, "范围　" + doc.scope
    yield meta, "核对状态　" + {"partial":"部分可核对", "no_obvious_gap":"未发现明显缺口"}.get(doc.coverage,"原对话未核验")
    warnings = 0
    for line in StringIO(doc.markdown):
        if line.startswith("## "):
            break
        if line.startswith("> - "):
            warnings += 1
            if warnings > MAX_ENTRIES:
                raise ValueError("核对提示过多，请查看原件。")
            yield meta, "核对提示　" + display(line[4:].strip())


def item_text(item: Item):
    text = item.text
    if item.stage:
        text = f"{item.stage}　{text}"
    if item.reason:
        text += f"　依据　{item.reason}"
    return text


def _lines(doc: Document):
    """Visible metadata and section-aware content, excluding link hashes and changing IDs."""
    yield from metadata_lines(doc)
    parent = ""
    section = "正文"
    for level, heading, item in _entries(doc):
        if level:
            # A single edited heading can otherwise be copied into thousands of JSON rows.
            if len(heading) > 256:
                raise ValueError("章节标题过长，请查看原件。")
            if level == 2:
                parent = heading
            section = f"{parent} / {heading}" if level == 3 and parent else heading
            continue
        yield section, item_text(item)


def _alignment(left, right):
    """Match equal rows in order. Walk candidates backwards to use each left row once.

    This is the longest increasing subsequence of matching right-hand positions.
    Bound work for extremely repetitive input by pairing the nth copies in each list.
    """
    positions = defaultdict(list)
    for j in reversed(range(len(right))):
        positions[right[j]].append(j)
    repetitive = sum(len(positions.get(row, ())) for row in left) > MAX_PAIRS
    ends, paths = [], []
    for i, row in enumerate(left):
        candidates = positions.get(row)
        if not candidates:
            continue
        if repetitive:
            candidates = (candidates.pop(),)
        for j in candidates:
            k = bisect_left(ends, j)
            path = (i, j, paths[k-1] if k else None)
            if k == len(ends):
                ends.append(j)
                paths.append(path)
            elif ends[k] != j:
                ends[k], paths[k] = j, path
    path = paths[-1] if paths else None
    pairs = []
    while path:
        i, j, path = path
        pairs.append((i, j))
    return reversed(pairs)


def _diff(left, right):
    # Strip common edges first, especially for append-only snapshots.
    start = 0
    end_a, end_b = len(left), len(right)
    while start < min(end_a, end_b) and left[start] == right[start]:
        yield "context", *left[start]
        start += 1
    while start < min(end_a, end_b) and left[end_a-1] == right[end_b-1]:
        end_a -= 1
        end_b -= 1

    a, b = start, start
    for i, j in _alignment(left[start:end_a], right[start:end_b]):
        for row in left[a:start+i]:
            yield "remove", *row
        for row in right[b:start+j]:
            yield "add", *row
        yield "context", *left[start+i]
        a, b = start+i+1, start+j+1
    for row in left[a:end_a]:
        yield "remove", *row
    for row in right[b:end_b]:
        yield "add", *row
    for row in left[end_a:]:
        yield "context", *row


def difference(left: Document, right: Document) -> dict:
    """Diff in the selected direction. Counts include changes hidden by the display limit."""
    before, after = list(_lines(left)), list(_lines(right))
    if before == after:
        return dict(added=0, removed=0, rows=[])
    rows = []
    counts = Counter()
    for kind, group in groupby(_diff(before, after), key=lambda row: row[0]):
        run = list(group)
        counts[kind] += len(run)
        if kind == "context" and len(run) > 5:
            run = [*run[:2], ("gap", "", f"省略 {len(run)-4} 条未变内容"), *run[-2:]]
        rows.extend(run)
    if len(rows) > MAX_DIFF_ROWS:
        head = MAX_DIFF_ROWS // 2
        tail = MAX_DIFF_ROWS - head - 1
        hidden = len(rows) - head - tail
        rows = [*rows[:head], ("gap", "", f"另有 {hidden} 行未展示，请查看原件"), *rows[-tail:]]
    return dict(added=counts["add"], removed=counts["remove"],
                rows=[dict(kind=kind, text=text, section=section) for kind, section, text in rows])
