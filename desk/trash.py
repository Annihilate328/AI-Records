"""Library-local recycle bin. Only the Windows no-replace rename moves originals."""
from collections import defaultdict
from contextlib import ExitStack, closing
from datetime import datetime
from hashlib import sha256
from pathlib import Path
from uuid import uuid4
import json
import os
import re

from check_context import regular, Refused
from revisions import exclusive
from desk import files11
from desk.shelf import Shelf

BIN = ".ar-trash"
META = "batch.json"
MAX_MANIFEST = 8_000_000
DIGEST = re.compile("[a-f0-9]{64}")


def location(root, create=False):
    files11._folder(root, root)
    path = root / BIN
    if create:
        path.mkdir(exist_ok=True)
    regular(path, True)
    return path


def batches(root):
    try:
        base = location(root)
    except FileNotFoundError:
        return []
    return sorted(p.name for p in base.iterdir() if files11.ID.fullmatch(p.name))


def read_batch(root, key):
    if not files11.ID.fullmatch(key):
        raise ValueError("回收站编号异常")
    folder = location(root) / key
    regular(folder, True)
    meta = folder / META
    if regular(meta).st_size > MAX_MANIFEST:
        raise ValueError("清单过大")
    data = json.loads(meta.read_text("utf8"))
    rows = data["files"]
    if not isinstance(rows, list) or not rows or not isinstance(data["time"], str):
        raise ValueError("清单异常")
    seen = set()
    for row in rows:
        rel = Path(row["path"])
        if (rel.anchor or ".." in rel.parts or rel.suffix.lower() != ".md" or rel in seen
                or not files11.ID.fullmatch(row["topic"]) or not files11.ID.fullmatch(row["record"])
                or not DIGEST.fullmatch(row["digest"]) or not isinstance(row["title"], str)
                or type(row["version"]) is not int or row["version"] < 1
                or (row.get("parent") is not None and not DIGEST.fullmatch(row["parent"]))):
            raise ValueError("回收站路径或版本异常")
        for part in rel.parts:
            files11._component(part)
        seen.add(rel)
    if {p.name for p in folder.iterdir()} != {META, *(f"{i}.bin" for i in range(len(rows)))}:
        raise ValueError("操作中断或文件缺失，请保留回收站并核对清单。")
    return data


def check_file(p, row):
    if regular(p).st_size > files11.MAX_BYTES or sha256(p.read_bytes()).hexdigest() != row["digest"]:
        raise ValueError("文件已变化，操作停止。")


def move(src, dst):
    regular(src)
    if os.path.lexists(dst):
        raise ValueError("原位置已有文件，未覆盖。请先处理冲突。")
    if os.name == "nt":
        src.rename(dst)
    else:
        os.link(src, dst)
        src.unlink()


def lock(stack, root, rows):
    for topic in sorted({r["topic"] for r in rows}):
        stack.enter_context(exclusive(root, topic))
    for parent, topic in sorted({((root/r["path"]).parent, r["topic"]) for r in rows}):
        files11._folder(root, parent)
        stack.enter_context(files11._exclusive(parent/f".desk-{topic}.lock"))


def validate(root, rows, *, recycling=False):
    by_topic = defaultdict(list)
    for row in rows:
        by_topic[row["topic"]].append((row["version"], root/row["path"], row["digest"], row["record"]))
    with closing(Shelf(root)) as disk:
        if recycling:
            if disk.view.issues:
                raise Refused("请先核对合并清单，未移入回收站。")
            if any(disk.view.linked(topic) for topic in by_topic):
                raise Refused("选中的资料包含已合并或关联的主题，请先撤销对应关系。")
        for topic, expected in by_topic.items():
            tail = disk.groups.get(topic, [])[-len(expected):]
            actual = [(d.version, d.path, d.digest, d.record_id) for d in tail]
            if topic in disk.broken or actual != sorted(expected):
                raise ValueError("版本已变化或存在分叉，请刷新并核对历史。")


def recycle(root, docs):
    rows = [dict(path=d.path.relative_to(root).as_posix(), digest=d.digest,
                 topic=d.topic_id, record=d.record_id, parent=d.parent_sha256, title=d.title, version=d.version) for d in docs]
    if not rows:
        raise ValueError("请选择资料")
    payload = json.dumps(dict(time=datetime.now().isoformat(timespec="seconds"), files=rows),
                         ensure_ascii=False).encode()
    if len(payload) > MAX_MANIFEST:
        raise ValueError("请分批移入回收站")
    with ExitStack() as stack:
        files11._folder(root, root)
        stack.enter_context(exclusive(root, "ar-merges"))
        lock(stack, root, rows)
        validate(root, rows, recycling=True)
        folder = location(root, True)/uuid4().hex
        folder.mkdir()
        meta = folder/META
        owned = None
        try:
            with meta.open("xb") as stream:
                owned = os.fstat(stream.fileno())
                stream.write(payload)
                stream.flush()
                os.fsync(stream.fileno())
            if not os.path.samestat(owned, regular(meta)) or meta.read_bytes() != payload:
                raise ValueError("回收站清单写入后核对失败，未移动原件。")
            with ExitStack() as rollback:
                for i, row in enumerate(rows):
                    src, dst = root/row["path"], folder/f"{i}.bin"
                    check_file(src, row)
                    move(src, dst)
                    rollback.callback(move, dst, src)
                    check_file(dst, row)
                rollback.pop_all()
        except Exception:
            # Keep the manifest if even one original could not be moved back.
            if owned and list(folder.iterdir()) == [meta] and os.path.samestat(owned, regular(meta)):
                meta.unlink()
                folder.rmdir()
            raise
        return folder.name


def finish(root, key, expected, purge=False):
    base = location(root)
    with files11._exclusive(base/".manage.lock"):
        data = read_batch(root, key)
        if data != expected:
            raise ValueError("清单已变化，请重新打开回收站。")
        folder = base/key
        rows = data["files"]
        pairs = [(folder/f"{i}.bin", root/r["path"]) for i,r in enumerate(rows)]
        for (src, _), row in zip(pairs, rows, strict=True):
            check_file(src, row)
        if purge:
            # A later batch may need this exact parent to be restored first.
            missing = {(r["topic"], r["digest"]) for r in rows}
            versions = {(r["topic"], r["version"]) for r in rows}
            for other in batches(root):
                if other == key:
                    continue
                for r in read_batch(root, other)["files"]:
                    # Without a parent digest, preserve every candidate predecessor.
                    if ((r["topic"], r.get("parent")) in missing or
                            (not r.get("parent") and (r["topic"], r["version"] - 1) in versions)):
                        raise ValueError("另一批历史版本依赖这批资料。请先处理较高版本，或先恢复本批。")
            for src, _ in pairs:
                src.unlink()
        else:
            with ExitStack() as stack:
                for _, dst in pairs:
                    files11._folder(root, dst.parent, create=True)
                    if os.path.lexists(dst):
                        raise ValueError("原位置已有文件，未覆盖。请先处理冲突。")
                lock(stack, root, rows)
                with ExitStack() as rollback:
                    for src, dst in pairs:
                        move(src, dst)
                        rollback.callback(move, dst, src)
                    validate(root, rows)
                    rollback.pop_all()
        (folder/META).unlink()
        folder.rmdir()
