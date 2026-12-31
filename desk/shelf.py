"""Incremental in-memory desktop search with an optional disposable launch cache."""
from __future__ import annotations

from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from pathlib import Path
import re
import sqlite3

from check_context import Refused, regular
from library import Document, VERSION_FILE, display, normalize
from desk import changes, files11, index14, reading

LOCAL = "本地笔记"
_PHRASE = re.compile(r'"([^"]+)"|“([^”]+)”')


def search_terms(query):
    """Preserve contiguous phrases. Unpaired quotes are literal while typing."""
    terms = []
    query = normalize(query)
    pos = 0
    for match in _PHRASE.finditer(query):
        terms.extend(query[pos:match.start()].split())
        phrase = (match[1] or match[2]).strip()
        terms.append(phrase or match[0])
        pos = match.end()
    terms.extend(query[pos:].split())
    unique = list(dict.fromkeys(terms))
    if len(unique) > 24 or "\0" in query:
        raise ValueError("请减少搜索词")
    return unique


def hit_label(doc, latest, number=None):
    version = number(doc) if number else doc.version
    if doc.record_id != latest.record_id:
        newest = number(latest) if number else latest.version
        return f"命中 V{version} · 最新 V{newest}"
    return f"V{version}"


class Stale(Exception):
    """The indexed file is missing or has changed."""


def valid_chain(docs):
    for i, doc in enumerate(docs):
        if doc.version != i+1 or (i and (doc.parent_id != docs[i-1].record_id
                                        or doc.parent_sha256 != docs[i-1].digest)):
            return False
    return True


def warnings(doc):
    head = doc.markdown.partition("\n## ")[0]
    return [display(s[4:]) for s in head.splitlines() if s.startswith("> - ")]


def local(doc):
    return doc.scope == LOCAL


def fingerprint(path, stat=None):
    stat = stat or regular(path)
    return stat.st_size, stat.st_mtime_ns, stat.st_ctime_ns, stat.st_dev, stat.st_ino


def broken_family(path):
    marker = VERSION_FILE.search(path.name) or re.search(r"--desk-([a-f0-9]{32})-v\d+\.md$", path.name)
    return marker[1] if marker else None


def searchable(doc):
    result = []
    first = ""
    pending = False
    for line in doc.body.splitlines():
        line = line.strip()
        if not line:
            continue
        if re.match(r"^#{1,6} ", line):
            line = line.lstrip("# ")
        elif not first and not line.startswith(("\x60\x60\x60", "|", "---", "![")):
            first = line[:160]
        if line == "待验证" or "**待验证**" in line or line.startswith("- [ ]"):
            pending = True
        result.append(line.replace("**", ""))
    text = " ".join(result)
    if not local(doc):
        first, text = display(first), display(text)
    return first, normalize(" ".join([doc.title, *doc.tags, doc.change, text])), pending


class Shelf:
    def __init__(self, root, cache_dir=None):
        self.root = Path(root)
        self.cache = {}
        self.docs = {}
        self.groups = {}
        self.errors = []
        self.broken = set()
        self.projection = None
        self.cache_hits = 0
        self._cold = True
        self.changes = changes.Changes(self.root)
        self.track_changes = not self.root.is_relative_to(Path(__file__).parent / "samples")
        self.conn = sqlite3.connect(":memory:")
        self.conn.executescript("""
            PRAGMA temp_store=MEMORY;
            CREATE TABLE notes (id TEXT PRIMARY KEY, content TEXT);
        """)
        try:
            self.conn.execute("CREATE VIRTUAL TABLE fulltext USING fts5(content, tokenize='trigram')")
            self.fts = True
        except sqlite3.OperationalError:
            self.fts = False
        try:
            if cache_dir is not None:
                self.set_cache(cache_dir)
            self.refresh()
        except Exception:
            self.close()
            raise

    @property
    def cache_enabled(self):
        return self.projection is not None

    def _disconnect_cache(self):
        if self.projection is not None:
            self.projection.close()
            self.projection = None

    def set_cache(self, cache_dir):
        try:
            if cache_dir is None:
                if self.projection:
                    self.projection.clear()
                    self._disconnect_cache()
                return True
            self._disconnect_cache()
            self.projection = index14.Projection(cache_dir, self.root)
            if not self._cold:
                rows = self.conn.execute("SELECT id,content FROM notes")
                self.projection.update(self.cache, {self.docs[k].path: v for k,v in rows})
            return True
        except index14.ERRORS:
            self._disconnect_cache()
            return False

    def close(self):
        self.changes.close()
        self._disconnect_cache()
        self.conn.close()
        self.cache.clear()
        self.docs.clear()
        self.groups.clear()

    def refresh(self, force=False, *, automatic=False):
        snapshots = {}
        hints = self.changes.take() if self.track_changes else None
        if automatic and not force and not self.errors and hints and len(hints) <= 64:
            try:
                for path in hints:
                    files11._folder(self.root, path.parent)
                    files11._component(path.name)
                    info = regular(path)
                    if not files11._visible(path, info):
                        raise ValueError
                    snapshots[path] = info
            except (OSError, Refused, ValueError):
                snapshots.clear()
        if snapshots:
            cache = self.cache.copy()
            paths, issues = list(snapshots), []
            for path in paths:
                cache.pop(path, None)
        else:
            paths, issues = files11.scan(self.root, snapshots=snapshots)
            cache = {}
        errors = list(issues)
        changed, suspects = {}, set()
        warm = {}
        if self._cold and self.projection and not force:
            try:
                warm = dict(self.projection.read(paths))
            except index14.ERRORS:
                self._disconnect_cache()
        self._cold = False
        hydrated, pending_paths = {}, []
        for path in paths:
            try:
                stamp = fingerprint(path, snapshots[path])
                old = self.cache.get(path)
                if not force and old and stamp == old[0] and not (automatic and hints and path in hints):
                    cache[path] = old
                    continue
                if path in warm and stamp == warm[path][0][0]:
                    cache[path], hydrated[path] = warm[path]
                    continue
                pending_paths.append((path, stamp))
            except (Refused, OSError, ValueError, OverflowError, RecursionError):
                errors.append(f"{path.name}　格式、权限或内容异常")
                suspects.add(broken_family(path))
        def parse(item):
            path, stamp = item
            try:
                doc = files11.read(self.root, path)
                if stamp != fingerprint(path):
                    raise ValueError
                summary, text, pending = searchable(doc)
                return (stamp, replace(doc, body="", markdown=""), summary, pending), text
            except (Refused, OSError, ValueError, OverflowError, RecursionError):
                return None

        # Only file reads run in the pool. Keep the UI and both SQLite connections
        # on their calling thread and cap the number of queued results.
        def consume(items):
            for (path, _), parsed in zip(pending_paths, items, strict=True):
                if parsed is None:
                    errors.append(f"{path.name}　格式、权限或内容异常")
                    suspects.add(broken_family(path))
                else:
                    cache[path], changed[path] = parsed
        if len(pending_paths) >= 64:
            with ThreadPoolExecutor(max_workers=8) as workers:
                consume(workers.map(parse, pending_paths, buffersize=16))
        else:
            consume(map(parse, pending_paths))
        docs, groups = {}, defaultdict(list)
        counts = Counter(row[1].record_id for row in cache.values())
        for path, (_, d, _, _) in list(cache.items()):
            if counts[d.record_id] != 1:
                errors.append(f"{path.name}　重复的记录编号")
                suspects.add(d.topic_id)
                del cache[path]
                continue
            docs[d.record_id] = d
            groups[d.topic_id].append(d)
        broken = set()
        for topic, versions in groups.items():
            versions.sort(key=lambda v: (v.version, v.date, v.record_id))
            if topic in suspects or not valid_chain(versions):
                errors.append(f"{versions[-1].title}　版本缺失、重复或上版摘要不符")
                broken.add(topic)

        if self.projection:
            try:
                self.projection.update(cache, changed)
            except index14.ERRORS:
                self._disconnect_cache()
        self.cache_hits = len(hydrated)
        changed.update(hydrated)
        removed = self.docs.keys() - docs.keys()
        updated = {d.record_id for _, d, _, _ in cache.values() if d.path in changed}
        with self.conn:
            for ident in removed | updated:
                if self.fts:
                    self.conn.execute("DELETE FROM fulltext WHERE rowid IN "
                                      "(SELECT rowid FROM notes WHERE id=?)", (ident,))
                self.conn.execute("DELETE FROM notes WHERE id=?", (ident,))
            for ident in updated:
                text = changed[docs[ident].path]
                result = self.conn.execute("INSERT INTO notes VALUES (?,?)", (ident, text))
                if self.fts:
                    self.conn.execute("INSERT INTO fulltext(rowid,content) VALUES(?,?)",
                                      (result.lastrowid, text))

        self.cache, self.docs, self.groups = cache, docs, dict(groups)
        self.errors, self.broken = errors, broken
        self.tags = Counter()
        self.folders = set()
        for chain in self.groups.values():
            self.tags.update({t for d in chain for t in d.tags if t})
        for folder in {d.path.parent for d in docs.values()}:
            parent = folder.relative_to(self.root)
            while parent != Path("."):
                self.folders.add(parent.as_posix())
                parent = parent.parent
        from desk import merging
        self.view = merging.load(self)
        self.errors.extend(self.view.issues)
        return len(updated), len(removed)

    def current(self, doc):
        try:
            actual = files11.read(self.root, doc.path)
        except (OSError, Refused, ValueError, OverflowError, RecursionError):
            raise Stale from None
        if actual.digest != doc.digest or actual.record_id != doc.record_id:
            raise Stale
        return actual

    def summary(self, doc):
        return self.cache[doc.path][2]

    def family(self, topic):
        if topic in self.broken:
            raise Refused("版本链异常，请先核对原件或完整重建索引。")
        for d in self.groups[topic]:
            yield self.current(d)

    def pair(self, topic, left, right):
        # Check every revision, but only retain the bodies of the requested two.
        pair = {i:doc for i,doc in enumerate(self.family(topic)) if i in (left,right)}
        return pair[left],pair[right]

    def events(self, topic):
        if not local(self.groups[topic][0]) or self.groups[topic][-1].portable:
            return reading.timeline(self.family(topic))
        events = []
        for d in self.family(topic):
            events.append(dict(version=d.version, record_id=d.record_id, stage=d.mode,
                               text=d.change or self.summary(d) or d.title, reason=""))
        return events

    def matching(self, words):
        if not words:
            return None
        condition, params = [], []
        for term in words:
            if self.fts and len(term) >= 3:
                clause = "rowid IN (SELECT rowid FROM fulltext WHERE fulltext MATCH ?)"
                params.append('"' + term.replace('"', '""') + '"')
            else:
                clause = "instr(content,?)>0"
                params.append(term)
            if re.fullmatch("[a-f0-9]{8,32}", term):
                clause = "(" + clause + " OR id LIKE ?)"
                params.append(term+"%")
            condition.append(clause)
        return {row[0] for row in self.conn.execute(
            "SELECT id FROM notes WHERE "+" AND ".join(condition), params)}

    def _phrases_match(self, doc, phrases, extra_tags):
        # The search index joins title, tags, change and body with spaces.
        # A quoted phrase must not straddle two of those independent fields.
        fields = [normalize(v) for v in (doc.title, *doc.tags, doc.change)]
        fields = [v for v in fields if v]
        start = len(" ".join(fields)) + 1
        fields.extend(normalize(t) for t in extra_tags.get(doc.topic_id, ()))
        owner = self.view.owner(doc.topic_id)
        if owner != doc.topic_id:
            fields.append(normalize(self.groups[owner][-1].title))
        remaining = [t for t in phrases if not any(t in field for field in fields)]
        if not remaining:
            return True
        row = self.conn.execute("SELECT content FROM notes WHERE id=?", (doc.record_id,)).fetchone()
        return bool(row and all(row[0].find(t, start) >= 0 for t in remaining))

    def search(self, q="", mode="", tags=(), folder="", topics=None,
               recent=None, latest=False, order="最近更新", extra_tags=None, *, filters=()):
        """Match any selected kind and all other conditions on one revision per topic."""
        selected = frozenset(filters) | {mode}
        kinds = selected.intersection(("教程", "讨论", "混合", "笔记"))
        words = search_terms(q)
        phrases = [word for word in words if " " in word]
        matches = self.matching(words)
        if topics is not None:
            topics = self.view.owners(topics)
        extra_tags = extra_tags or {}
        if extra_tags and self.view._snapshot:
            extra_tags = {k:self.view.labels(extra_tags,k) for k in self.groups}
        if matches is not None:
            # Extra tags apply to a topic, other keywords still have to match
            # a single revision (never combine the text of several revisions).
            for key, labels in extra_tags.items():
                if key not in self.groups or not labels:
                    continue
                labels = [normalize(label) for label in labels]
                missing = [word for word in words if not any(word in label for label in labels)]
                if len(missing) == len(words):
                    continue
                for item in self.groups[key]:
                    if not missing:
                        matches.add(item.record_id)
                        continue
                    row = self.conn.execute("SELECT content FROM notes WHERE id=?", (item.record_id,)).fetchone()
                    if row and all(word in row[0] or (re.fullmatch("[a-f0-9]{8,32}", word)
                                                      and item.record_id.startswith(word)) for word in missing):
                        matches.add(item.record_id)
        # An alias is a title of the group, never evidence that two bodies
        # contain all the words between them. Keep original text searchable.
        if words:
            for topic in self.groups:
                main = self.view.owner(topic)
                if main != topic:
                    title = normalize(self.groups[main][-1].title)
                    for item in self.groups[topic]:
                        if item.record_id not in matches:
                            row = self.conn.execute("SELECT content FROM notes WHERE id=?", (item.record_id,)).fetchone()
                            if row and all(t in title or t in row[0] for t in words):
                                matches.add(item.record_id)
        wanted = {normalize(t) for t in tags}
        hits = []
        pos = {k: i for i, k in enumerate(recent)} if recent is not None else {}
        for key, chain in self.groups.items():
            if topics is not None and key not in topics and self.view.owner(key) not in topics:
                continue
            if "多版本" in selected and self.view.number(self.view.latest(key)) < 2:
                continue
            versions = chain[-1:] if latest else chain
            candidates = (sorted(versions, key=lambda x:pos.get(x.record_id,len(pos)))
                          if recent is not None else reversed(versions))
            for d in candidates:
                if matches is not None and d.record_id not in matches:
                    continue
                if phrases and not self._phrases_match(d, phrases, extra_tags):
                    continue
                if folder and not d.path.is_relative_to(self.root/folder):
                    continue
                if "部分可核对" in selected and d.coverage != "partial":
                    continue
                external = d.scope == "外部导入" or d.portable
                if "未核对" in selected and (not external or d.coverage != "unknown"):
                    continue
                if "外部导入" in selected and not external:
                    continue
                if "待验证" in selected and not self.cache[d.path][3]:
                    continue
                if kinds and d.kind not in kinds:
                    continue
                if wanted and not wanted.issubset(normalize(t) for t in (*d.tags, *extra_tags.get(key, ()))):
                    continue
                if recent is not None and d.record_id not in recent:
                    continue
                hits.append(d)
                break
        hits = self.view.collapse(hits, latest, recent=pos if recent is not None else None)
        if recent is not None:
            hits.sort(key=lambda d: pos[d.record_id])
        elif order == "按标题":
            hits.sort(key=lambda d: normalize(self.view.title(d)))
        else:
            hits.sort(key=lambda d: (d.date, d.record_id), reverse=order!="最早更新")
        return hits
