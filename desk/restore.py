"""Restore a historical snapshot or one Markdown subtree as an immutable revision."""
from __future__ import annotations

from collections import Counter
from datetime import datetime
from hashlib import sha256
from pathlib import Path
from uuid import uuid4

import archive
import library
import revisions
from check_context import Refused
from desk import files11, portable
from desk.comparison import sections
from desk.shelf import local, warnings

SAMPLES = Path(__file__).resolve().parent / "samples"


def writable(shelf, demo=False):
    return not demo and not shelf.root.is_relative_to(SAMPLES)


def _key(path):
    return tuple((level, library.normalize(title)) for level, title in path)


def choices(source, latest):
    """Use structural paths for recurring headings in appended discussions."""
    old, new = sections(source.body), sections(latest.body)
    labels = Counter(library.normalize(p.label) for p in old)
    targets = Counter(_key(p.path) for p in new)
    names = {library.normalize(p.title) for p in new}
    return [p for p in old if p.title and labels[library.normalize(p.label)] == 1
            and (targets[_key(p.path)] == 1 or (
                library.normalize(p.title) not in names
                and (len(p.path) == 1 or targets[_key(p.path[:-1])] == 1)))]


def _unique(parts, section, *, required=True):
    if isinstance(section, str):
        matches = [s for s in parts if library.normalize(section) == library.normalize(s.title)]
    else:
        matches = [s for s in parts if _key(s.path) == _key(section)]
    if len(matches) > 1 or (required and not matches):
        raise Refused("找不到唯一章节，标题可能重复或已改变。请核对原件。")
    return matches[0] if matches else None


def _replace(source, latest, section):
    old, new = sections(source), sections(latest)
    part = _unique(old, section)
    if not part.title:
        raise Refused("无标题章节无法单独恢复。")
    target = _unique(new, section, required=False)
    if target:
        if _key(target.path) != _key(part.path):
            raise Refused("两版的章节层级不同，请核对原件。")
        start, end = target.start, target.end
    else:
        # Deleted sections return at the end of the same unambiguous parent.
        if any(library.normalize(p.title) == library.normalize(part.title) for p in new):
            raise Refused("同名章节的层级或位置已变化，请核对原件。")
        parent = part.path[:-1]
        start = end = _unique(new, parent).end if parent else len(latest)
    newline = "\r\n" if "\r\n" in latest else "\n"
    replacement = source[part.start:part.end]
    if target and _content(replacement) == _content(latest[start:end]):
        raise Refused("所选章节与最新版相同，未创建重复版本。")
    if start and not target:
        replacement = (newline if latest[:start].endswith("\n") else newline*2) + replacement
    if end < len(latest) and not replacement.endswith(("\n", "\r")):
        replacement += newline
    body = latest[:start] + replacement + latest[end:]
    # An open fence or a different heading level must never swallow adjacent sections.
    expected = ([s.path for s in new if s.start < start] +
                [s.path for s in old if part.start <= s.start < part.end] +
                [s.path for s in new if s.start >= end])
    if [s.path for s in sections(body)] != expected:
        raise Refused("无法安全保留相邻章节，请检查章节层级或未闭合的代码块。")
    return body, part.title


def _content(body):
    return body.replace("\r\n", "\n").rstrip("\n")


def _identity(doc):
    return doc.topic_id, doc.record_id, doc.version, doc.path, doc.digest


def _read_pair(shelf, source, latest):
    chain = shelf.groups.get(latest.topic_id)
    if (not chain or latest.topic_id in shelf.broken or _identity(chain[-1]) != _identity(latest)
            or not 1 <= source.version < latest.version
            or _identity(chain[source.version-1]) != _identity(source)):
        raise Refused("请选择同一主题中可核对的历史版本，并刷新到最新版本。")
    return shelf.pair(latest.topic_id, source.version-1, latest.version-1)


def _archive(root, source, latest, meta, body, change):
    topic = latest.topic_id

    def verify():
        revisions.require_independent(root, topic)
        family, tip, old = revisions.history(root, latest.record_id, source.record_id)
        if (_identity(old) != _identity(source) or _identity(tip) != _identity(latest)
                or family[-1].record_id != latest.record_id):
            raise Refused("版本已变化，请刷新后重新选择。")
        return family

    with revisions.exclusive(root, "ar-merges"), revisions.exclusive(root, topic):
        family = verify()
        stamp = datetime.now().astimezone().isoformat(timespec="seconds")
        key = uuid4().hex
        issues = list(dict.fromkeys(warnings(source) + warnings(latest)))
        fields = {}
        # A desktop restore is not a conversation checkpoint. Previous records
        # keep their links and revocations, including across an external import.
        if latest.scope == library.EXTERNAL:
            fields.update(source_date=meta.source_date, fingerprint=meta.fingerprint)
            if any(library.is_chatgpt_source(d.source) for d in family):
                raise Refused("指定链接的对话请按原链接更新，恢复内容可另存为笔记。")
            check = library.REPORTED_GAP if "partial" in (source.coverage, latest.coverage) else library.UNVERIFIED
            if source.source != latest.source:
                issues.append(f"历史版来源 {source.source or '未注明'}，上版来源 {latest.source or '未注明'}")
        else:
            if any(d.scope == library.EXTERNAL for d in family):
                issues.append("上版来自外部导入，原对话未核验")
            if source.scope == library.EXTERNAL:
                origin = " · ".join(item for item in (source.source, source.source_date) if item)
                issues.append(f"恢复内容来自外部导入的 V{source.version}　{origin}")
            partial = issues or "partial" in (source.coverage, latest.coverage)
            status = "部分可核对" if partial else "未发现明显缺口"
            check = f"> **范围检查 · {status}**　沿用历史记录的核对范围，恢复时未重新读取对话。"
        scope = latest.scope if meta.scope == library.EXTERNAL else meta.scope
        lines = archive.record_header(record_id=key, title=meta.title, kind=meta.kind,
                                      tags=meta.tags, date=stamp, scope=scope,
                                      source=meta.source if scope == library.EXTERNAL else "Codex", **fields)
        lines += ["", f"版本　V{latest.version+1} · 续存 · 主题 {topic} · 上版 {latest.record_id}"
                  f" · SHA-256 {latest.digest}", "", "修改说明　" + archive.plain(change), "", check]
        if latest.scope == library.EXTERNAL and latest.thread_hint:
            lines.insert(lines.index(check), "对话标记　" + latest.thread_hint)
        lines.extend("> - " + archive.plain(s) for s in dict.fromkeys(issues))
        data = "\n".join([*lines, "", body]).encode()
        if len(data) > library.MAX_BYTES:
            raise Refused("恢复后的归档超过 2 MiB，未保存。")
        digest = sha256(data).hexdigest()
        folder = archive.directory(root, stamp[:7])
        files11._folder(root, folder)

        def confirm(path):
            files11._folder(root, folder)
            try:
                doc = library.parse(key, path, data)
            except ValueError:
                raise Refused("恢复结果无法按归档格式回读，请核对标题、标签与原件。") from None
            if (doc.body != body or doc.topic_id != topic or doc.version != latest.version+1
                    or doc.parent_id != latest.record_id or doc.parent_sha256 != latest.digest):
                raise Refused("恢复结果与版本关系不一致，未发布。")
            verify()

        path, created = archive.publish(folder, meta.title, key, data,
                                         suffix="--discussion-revision-" + topic, before_publish=confirm)
        result = files11.read(root, path)
        if not created or result.digest != digest or result.record_id != key:
            raise Refused("写入后核对失败，请刷新并检查原件。")
        return result


def restore(shelf, source, latest, section=None, *, demo=False):
    """Use only re-read content. Recheck the same tip inside each writer's lock."""
    if not writable(shelf, demo) or latest.path.is_relative_to(SAMPLES):
        raise Refused("示例库只读，不能恢复版本。")
    source, latest = _read_pair(shelf, source, latest)
    meta = latest if section is not None or local(latest) else source
    if section is None:
        body, what = source.body, "整版"
    else:
        body, title = _replace(source.body, latest.body, section)
        what = "章节「" + " ".join(title.split())[:64] + "」"
    if (_content(body) == _content(latest.body)
            and (meta.title, meta.kind, meta.tags) == (latest.title, latest.kind, latest.tags)):
        raise Refused("所选内容与最新版相同，未创建重复版本。")
    change = f"从 V{source.version} 恢复{what}"
    if local(latest):
        fields, _ = files11._front(latest.markdown)
        if portable.inspect_fields(fields, body)[0] != body:
            raise Refused("恢复后正文无法原样保留，请核对文档格式。")
        return files11.revise(shelf.root, latest, body, change)
    return _archive(shelf.root, source, latest, meta, body, change)
