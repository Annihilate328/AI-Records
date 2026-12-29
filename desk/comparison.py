"""Markdown section boundaries and bounded, ordered before/after comparisons."""
from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, replace
from itertools import chain, zip_longest
import re

from markdown_it import MarkdownIt

from desk import reading


@dataclass(frozen=True)
class Section:
    path: tuple[tuple[int, str], ...]
    start: int
    end: int

    @property
    def title(self):
        return self.path[-1][1]

    @property
    def label(self):
        return " / ".join(name for _, name in self.path)


def sections(text):
    """Return character offsets into the original text, including descendant headings.

    MarkdownIt counts CRLF as one line. str.splitlines would also split on unrelated
    Unicode separators, which can put the replacement in the wrong paragraph.
    """
    if len(text) > 700_000 or text.count("|") > 16000:
        raise ValueError("长文已暂停分节，请查看原件或恢复整版。")
    offsets = [0, *(m.end() for m in re.finditer(r"\r\n?|\n", text))]
    if len(offsets) > 30001:
        raise ValueError("正文超过三万行，请查看原件或恢复整版。")
    tokens = MarkdownIt("commonmark", {"maxNesting": 40}).enable(["table", "strikethrough"]).parse(text)
    stack, result = [], []
    for i, token in enumerate(tokens):
        if token.type != "heading_open" or token.level:
            continue
        level = int(token.tag[1:])
        name = tokens[i+1].content.strip()
        if len(name) > 256:
            raise ValueError("章节标题过长，请查看原件或恢复整版。")
        start = offsets[token.map[0]]
        while stack and stack[-1][0] >= level:
            _, index = stack.pop()
            prev = result[index]
            result[index] = Section(prev.path, prev.start, start)
        path = result[stack[-1][1]].path if stack else ()
        stack.append((level, len(result)))
        result.append(Section((*path, (level, name)), start, len(text)))
    return result


def _chunks(doc):
    info = ["标题　" + doc.title, "类型　" + doc.kind, *("标签　" + t for t in doc.tags)]
    managed = doc.scope != "本地笔记"
    if managed:
        info = [text for _, text in reading.metadata_lines(doc)]
    if doc.source:
        info.append("来源　" + doc.source)
    if doc.source_date:
        info.append("来源日期　" + doc.source_date)
    yield (), "记录信息", info
    parts = sections(doc.body)
    intro = doc.body[:parts[0].start] if parts else doc.body
    if intro:
        yield ((0, ""),), "正文", intro.splitlines()
    for i, part in enumerate(parts):
        end = parts[i+1].start if i+1 < len(parts) else len(doc.body)
        raw = doc.body[part.start:end]
        if managed and raw.startswith(("## ", "### ")):
            # Compare a decision and its rationale as one item, as in the timeline.
            # Don't count blank separators or the Markdown heading as extra edits.
            items = [reading.item_text(item) for _, _, item in reading._entries(replace(doc, body=raw))
                     if item is not None]
            if not items and end < part.end:
                continue  # A container heading is included in every child's label.
            lines = items or ["空章节"]
        else:
            # In local Markdown a change in indentation or syntax can alter the result.
            lines = raw.splitlines()
        yield part.path, part.label or "无标题章节", lines


def _pairs(a, b):
    """Pair replacements only within the same run between two equal anchors."""
    x = y = 0
    for i, j in chain(reading._alignment(a, b), [(len(a), len(b))]):
        yield from zip_longest(a[x:i], b[y:j])
        if i < len(a):
            yield a[i], b[j]
        x, y = i+1, j+1


@dataclass
class Block:
    label: str
    counts: Counter
    rows: list


def compare(left, right, changes_only=True):
    """Compute exact counts before capping display rows. A replacement counts once."""
    before, after = list(_chunks(left)), list(_chunks(right))
    paths = [c[0] for c in before], [c[0] for c in after]
    blocks, totals = [], Counter()
    remaining = reading.MAX_DIFF_ROWS
    x = y = 0
    for i, j in chain(reading._alignment(*paths), [(len(before), len(after))]):
        groups = [(name, rows, []) for _, name, rows in before[x:i]]
        groups.extend((name, [], rows) for _, name, rows in after[y:j])
        if i < len(before):
            groups.append((before[i][1], before[i][2], after[j][2]))
        x, y = i+1, j+1
        for name, a, b in groups:
            if changes_only and a == b:
                continue
            counts, rows = Counter(), []
            for old, new in _pairs(a, b):
                if old == new:
                    if changes_only:
                        continue
                else:
                    counts["added" if old is None else "removed" if new is None else "modified"] += 1
                if remaining:
                    rows.append((old, new))
                    remaining -= 1
                else:
                    totals["hidden"] += 1
            totals.update(counts)
            if counts:
                totals["changed_blocks"] += 1
            if rows:
                blocks.append(Block(name, counts, rows))
    return totals, blocks


def fragments(a, b, budget):
    """Mark differing spans. Fall back to common edges on very long/repetitive rows."""
    start = 0
    end_a, end_b = len(a), len(b)
    while start < min(end_a, end_b) and a[start] == b[start]:
        start += 1
    while start < min(end_a, end_b) and a[end_a-1] == b[end_b-1]:
        end_a -= 1
        end_b -= 1
    before, after = a[start:end_a], b[start:end_b]
    work = len(before) * len(after)
    common = ()
    if 0 < work <= min(30_000, budget[0]):
        budget[0] -= work
        common = reading._alignment(before, after)
    x = y = 0
    yield False, a[:start], b[:start]
    for i, j in chain(common, [(len(before), len(after))]):
        if x != i or y != j:
            yield True, before[x:i], after[y:j]
        if i < len(before):
            yield False, before[i], after[j]
        x, y = i+1, j+1
    yield False, a[end_a:], b[end_b:]
