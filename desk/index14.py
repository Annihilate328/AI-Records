"""Disposable, per-library projection of Markdown for faster desktop launches.

The cache never supplies a file path for reading/writing an original. Its records
are only considered for ordinary files the current scan has already accepted.
"""
from __future__ import annotations

from dataclasses import fields
from datetime import datetime
from hashlib import sha256
import json
import os
from pathlib import Path
import sqlite3

from check_context import Refused, regular
from library import Document
from desk import files11

# Bump when the parser or searchable projection changes.
SCHEMA = 2
APP_ID = 0x41495234
META = tuple(f.name for f in fields(Document) if f.name not in {"body", "markdown", "path", "date"})
ERRORS = (OSError, sqlite3.Error, ValueError, TypeError, KeyError, OverflowError, Refused, RecursionError)


def _digest(key, payload):
    return sha256(key.encode("utf8") + b"\0" + payload).digest()


def _pack(row, content):
    stamp, doc, summary, pending = row
    return json.dumps((stamp, doc.date.isoformat(), [getattr(doc, k) for k in META],
                       summary, pending, content), ensure_ascii=False, separators=(",", ":")).encode()


def _unpack(path, payload):
    stamp, date, values, summary, pending, content = json.loads(payload)
    if (len(stamp) != 5 or not all(type(n) is int for n in stamp)
            or not isinstance(summary, str) or type(pending) is not bool or not isinstance(content, str)):
        raise ValueError("invalid projection")
    doc = Document(path=path, date=datetime.fromisoformat(date), markdown="", body="",
                   **dict(zip(META, values, strict=True)))
    if (doc.date.tzinfo is None or not isinstance(doc.title, str)
            or not files11.ID.fullmatch(doc.record_id) or not files11.ID.fullmatch(doc.topic_id)
            or not isinstance(doc.tags, list) or not all(isinstance(t, str) for t in doc.tags)
            or type(doc.version) is not int or doc.version < 1):
        raise ValueError("invalid metadata")
    return (tuple(stamp), doc, summary, pending), content


class Projection:
    def __init__(self, folder, root):
        folder, root = Path(folder), Path(root)
        files11._local(folder)
        files11._local(root)
        if folder.is_relative_to(root):
            raise Refused("索引缓存不能放在资料库内。")
        for parent in reversed(folder.parents):
            regular(parent, True)
        folder.mkdir(exist_ok=True)
        regular(folder, True)
        self.root = root
        self.space = sha256(os.path.normcase(str(root)).encode()).hexdigest()
        self.path = folder / "library-index.sqlite3"
        for suffix in ("", "-journal", "-wal", "-shm"):
            item = self.path.with_name(self.path.name + suffix)
            if os.path.lexists(item):
                regular(item)
                if suffix:
                    raise Refused("索引缓存正在维护，暂用内存索引。")
        fresh = not self.path.exists()
        if fresh:
            # Reserve a new file without ever replacing an existing DB.
            self.path.touch(exist_ok=False)
        self.owner = regular(self.path)
        self.db = sqlite3.connect(self.path, timeout=.25)
        try:
            self.db.setlimit(sqlite3.SQLITE_LIMIT_LENGTH, 32*1024*1024)
            self.db.execute("PRAGMA trusted_schema=OFF")
            if not fresh and self.db.execute("PRAGMA application_id").fetchone()[0] != APP_ID:
                raise Refused("已有其他数据库，使用内存索引。")
            self.db.execute("PRAGMA journal_mode=MEMORY")
            self.db.execute("PRAGMA temp_store=MEMORY")
            self.db.execute("PRAGMA secure_delete=ON")
            if fresh:
                self.db.execute(f"PRAGMA application_id={APP_ID}")
                self.db.execute(f"PRAGMA user_version={SCHEMA}")
                self.db.execute("""CREATE TABLE records(
                    space TEXT, name TEXT, data BLOB NOT NULL, digest BLOB NOT NULL,
                    PRIMARY KEY(space, name)) WITHOUT ROWID""")
            elif self.db.execute("PRAGMA user_version").fetchone()[0] != SCHEMA:
                raise Refused("缓存版本不匹配，使用内存索引。")
        except Exception:
            self.db.close()
            raise
        self.names = None

    def close(self):
        self.db.close()

    def _check(self):
        for parent in reversed(self.path.parents):
            regular(parent, True)
        if not os.path.samestat(self.owner, regular(self.path)):
            raise Refused("缓存位置已变化。")

    def read(self, paths):
        self._check()
        self.names = set()
        known = {p.relative_to(self.root).as_posix(): p for p in paths}
        for name, payload, digest in self.db.execute(
                "SELECT name,data,digest FROM records WHERE space=?", (self.space,)):
            self.names.add(name)
            path = known.get(name)
            if path is None:
                continue
            try:
                if _digest(self.space+name, payload) == digest:
                    yield path, _unpack(path, payload)
            except ERRORS:
                # A bad row is rebuilt from the original by the caller.
                continue

    def update(self, cache, changed):
        self._check()
        # Enabling the cache on an already open shelf bypasses read(). Retire
        # records deleted while the cache was unavailable, even for an empty shelf.
        if self.names is None:
            self.names = {name for name, in self.db.execute(
                "SELECT name FROM records WHERE space=?", (self.space,))}
        names = {p.relative_to(self.root).as_posix() for p in cache}
        stale = self.names - names
        if not stale and not changed:
            return

        def updates():
            for path, text in changed.items():
                if path in cache:
                    name = path.relative_to(self.root).as_posix()
                    payload = _pack(cache[path], text)
                    yield self.space, name, payload, _digest(self.space+name, payload)

        with self.db:
            self.db.executemany("DELETE FROM records WHERE space=? AND name=?",
                                ((self.space, name) for name in stale))
            self.db.executemany("INSERT OR REPLACE INTO records VALUES(?,?,?,?)", updates())
        self.names = names

    def clear(self):
        self._check()
        with self.db:
            self.db.execute("DELETE FROM records WHERE space=?", (self.space,))
        self.names = set()
