"""Reversible desktop grouping. Never change an archive, its identity or its history.

A relation joins two *physical* version families at their respective current tips.
The top-level list is in the user's merge order. A new main revision follows the
children anchored to the previous revision. A stage never replaces a conclusion.
"""
from __future__ import annotations

from collections import defaultdict
from contextlib import ExitStack
import json
import os
import re
from uuid import uuid4

from archive import readback
from check_context import Refused, regular
from library import Document, EXTERNAL
from revisions import exclusive
from desk import files11


FOLDER = ".ar-merges"
FILE = "relations.json"
FORMAT = "ai-record/merges-v1"
LIMIT = 4 * 1024 * 1024
MODES = ("version", "stage", "related")
PROTECTED = re.compile(r"https?://(?:www\.)?chatgpt\.com/c/", re.I)
MISSING = "合并关系所需的原件缺失、已变化或来源不适用。请恢复原件后刷新。"
INVALID = "合并清单格式、关联顺序或编号异常，请核对备份。"


def eligible(shelf, topic):
    """Only managed external imports, never notes or URL-bound host snapshots."""
    chain = shelf.groups.get(topic)
    return bool(chain and topic not in shelf.broken and chain[0].record_id == topic
                and all(d.scope == EXTERNAL and not d.source_thread
                        and not PROTECTED.match(d.source.strip()) for d in chain))


def _read(root):
    files11._folder(root, root)
    folder = root / FOLDER
    path = folder / FILE
    try:
        owner = regular(folder, True)
        before = regular(path)
    except FileNotFoundError:
        return None
    if before.st_size > LIMIT:
        raise Refused(INVALID)
    with path.open("rb") as f:
        if not os.path.samestat(before, os.fstat(f.fileno())):
            raise Refused(INVALID)
        data = f.read(LIMIT + 1)
    after = regular(path)
    if (not os.path.samestat(owner, regular(folder, True))
            or not os.path.samestat(before, after)
            or before.st_mtime_ns != after.st_mtime_ns or before.st_size != len(data)):
        raise Refused("读取期间合并清单发生变化，请刷新。")
    return data


def _encoded(rows):
    # Only identifiers, digests and the relation type. No paths, titles or text.
    data = json.dumps([FORMAT, rows], separators=(",", ":")).encode("ascii")
    if len(data) > LIMIT:
        raise Refused("合并清单已达容量上限，请减少关联数量。")
    return data


def _rows(data):
    if data is None:
        return []
    try:
        payload = json.loads(data.decode("ascii"))
    except (ValueError, RecursionError):
        raise Refused(INVALID) from None
    if (not isinstance(payload, list) or len(payload) != 2 or payload[0] != FORMAT
            or not isinstance(payload[1], list)):
        raise Refused(INVALID)
    for row in payload[1]:
        if (not isinstance(row, list) or len(row) != 7 or not all(isinstance(x, str) for x in row)
                or not all(files11.ID.fullmatch(row[i]) for i in (0, 1, 3, 4))
                or not all(re.fullmatch("[0-9a-f]{64}", row[i]) for i in (2, 5))
                or row[6] not in MODES):
            raise Refused(INVALID)
    return payload[1]


class View:
    """Project shelf metadata for display. Pass physical documents to all writes."""

    def __init__(self, shelf, rows, issues=()):
        self._groups = shelf.groups
        # Keep an immutable snapshot for previews that outlive a refresh.
        self._snapshot = tuple(tuple(row) for row in rows)
        self.issues = list(issues)
        self._parents, self._modes, self._chains = {}, {}, {}
        self._numbers, self._latest = {}, {}
        self._children = defaultdict(list)
        insertions = defaultdict(list)
        anchors = {}
        checked = set()
        for main, aid, ahash, child, bid, bhash, mode in rows:
            if main == child or main in self._parents or child in self._parents or child in self._children:
                raise Refused(INVALID)
            for topic, tip, digest in ((main, aid, ahash), (child, bid, bhash)):
                d = shelf.docs.get(tip)
                if (not d or d.topic_id != topic or d.digest != digest
                        or (topic not in checked and not eligible(shelf, topic))):
                    raise Refused(MISSING)
                checked.add(topic)
            if shelf.docs[aid].version < anchors.get(main, 0):
                raise Refused(INVALID)
            anchors[main] = shelf.docs[aid].version
            self._parents[child] = main
            self._children[main].append(child)
            self._modes[child] = mode
            if mode != "related":
                insertions[aid].append(child)

        for main in self._children:
            chain = self._chains[main] = []
            for doc in self._groups[main]:
                chain.append(doc)
                for child in insertions.get(doc.record_id, ()):
                    chain.extend(self._groups[child])
            counts = {True: 0, False: 0}
            for doc in chain:
                stage = self.mode(doc.topic_id) == "stage"
                counts[stage] += 1
                self._numbers[doc.record_id] = counts[stage]
                if not stage:
                    self._latest[main] = doc

    def parent(self, topic):
        return self._parents.get(topic, topic)

    def owner(self, topic):
        return topic if self.mode(topic) == "related" else self.parent(topic)

    def mode(self, topic):
        return self._modes.get(topic, "")

    def linked(self, topic):
        return topic in self._parents or topic in self._children

    def children(self, primary):
        return list(self._children.get(primary, ()))

    def chain(self, topic):
        key = self.owner(topic)
        return list(self._chains.get(key, self._groups[key]))

    def title(self, doc):
        return self._groups[self.owner(doc.topic_id)][-1].title

    def members(self, topic):
        key = self.owner(topic)
        return (key, *(k for k in self._children.get(key, ()) if self.mode(k) != "related"))

    def contains(self, ids, topic):
        return any(k in ids for k in self.members(topic))

    def owners(self, ids):
        return {self.owner(k) for k in ids}

    def labels(self, values, topic):
        return list(dict.fromkeys(t for k in self.members(topic) for t in values.get(k, ())))

    def number(self, doc):
        return self._numbers.get(doc.record_id, doc.version)

    def latest(self, topic):
        key = self.owner(topic)
        return self._latest.get(key, self._groups[key][-1])

    def collapse(self, hits, latest=False, *, recent=None):
        """Keep the best *matching* item. Never substitute a non-matching tip."""
        best = {}
        for doc in hits:
            key = self.owner(doc.topic_id)
            if latest and self.latest(key).record_id != doc.record_id:
                continue
            rank = (-recent[doc.record_id] if recent is not None else
                    (self.mode(doc.topic_id) != "stage", self.number(doc)))
            if key not in best or rank > best[key][0]:
                best[key] = rank, doc
        return [doc for _, doc in best.values()]


def load(shelf):
    """A damaged manifest must never hide records or be silently overwritten."""
    try:
        return View(shelf, _rows(_read(shelf.root)))
    except FileNotFoundError:
        if not shelf.docs and not os.path.lexists(shelf.root):
            return View(shelf, [])
        return View(shelf, [], ["读取期间资料已变化，已按原主题显示。"])
    except (OSError, ValueError, Refused) as exc:
        detail = str(exc) if isinstance(exc, Refused) else "合并清单不可读。"
        return View(shelf, [], [detail + " 已按原主题显示。"])


def export(shelf):
    """Include only the validated relationships when backing up this shelf."""
    rows = _rows(_read(shelf.root))
    View(shelf, rows)
    return [(f"{FOLDER}/{FILE}", _encoded(rows))] if rows else []


def _publish(root, old, data):
    folder = root / FOLDER
    folder.mkdir(exist_ok=True)
    owner = regular(folder, True)
    path = folder / FILE
    stage = folder / f".{uuid4().hex}.part"
    staged = None
    try:
        with stage.open("xb") as f:
            staged = os.fstat(f.fileno())
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        if _read(root) != old or not os.path.samestat(owner, regular(folder, True)):
            raise Refused("合并清单已变化，请刷新后重试。")
        readback(stage, data)
        if not os.path.samestat(staged, regular(stage)):
            raise Refused("合并临时文件已变化，请刷新后重试。")
        os.replace(stage, path)
    finally:
        if (staged and os.path.lexists(stage) and os.path.samestat(owner, regular(folder, True))
                and os.path.samestat(staged, regular(stage))):
            stage.unlink()
    if _read(root) != data:
        raise Refused("未能确认合并结果，请刷新核对，勿重复操作。")


def _edit(shelf, main, others, mode, expected):
    children = [others] if isinstance(others, Document) else list(others)
    selection = children if main is None else [main, *children]
    if not children or mode not in MODES:
        raise Refused("请选择要处理的资料和合并方式。")
    if any(not isinstance(d, Document) or not files11.ID.fullmatch(d.topic_id) for d in selection):
        raise Refused("请从本资料库选择有效的主题。")
    ids = {d.topic_id for d in selection}
    if len(ids) != len(selection):
        raise Refused("请勿选择重复主题。")
    root = shelf.root
    preview = expected if expected is not None else shelf.view
    files11._folder(root, root)
    with ExitStack() as stack:
        stack.enter_context(exclusive(root, "ar-merges"))
        old = _read(root)
        rows = _rows(old)
        if preview.issues or preview._snapshot != tuple(tuple(row) for row in rows):
            raise Refused("预览后合并关系已变化，请刷新并重新选择。")
        for topic in sorted(ids):
            stack.enter_context(exclusive(root, topic))
        shelf.refresh(True)
        view = shelf.view
        if view.issues or view._snapshot != preview._snapshot:
            raise Refused("核对原件时合并关系已变化，请刷新后重试。")
        for doc in selection:
            topic = doc.topic_id
            if not eligible(shelf, topic):
                raise Refused("仅可合并版本完整、未绑定 ChatGPT 原链接的外部导入主题。")
            tip = shelf.groups[topic][-1]
            if (doc.path, doc.digest, doc.record_id) != (tip.path, tip.digest, tip.record_id):
                raise Refused("资料已变化，请刷新后重新选择最新版。")
        if main is None:
            if any(not view.mode(topic) for topic in ids):
                raise Refused("请在已合并的副记录中选择要撤销的关联。")
            rows = [row for row in rows if row[3] not in ids]
        else:
            if view.mode(main.topic_id) or any(view.linked(d.topic_id) for d in children):
                raise Refused("不能重复或嵌套合并，请先撤销已有关系。")
            rows.extend([main.topic_id, main.record_id, main.digest,
                         d.topic_id, d.record_id, d.digest, mode] for d in children)
        result = View(shelf, rows)
        _publish(root, old, _encoded(rows))
        shelf.view = result
        return result


def merge(shelf, main, others, mode="version", *, expected=None):
    """Atomically join one or several independent physical tips to main."""
    if main is None:
        raise Refused("请选择主记录。")
    return _edit(shelf, main, others, mode, expected)


def undo(shelf, others, *, expected=None):
    """Detach one or several secondary families, including any later versions."""
    return _edit(shelf, None, others, "version", expected)
