"""Local UI metadata. Never persist note text, search terms, or an index here."""
from hashlib import sha256
import json
from pathlib import Path
import sqlite3

from check_context import regular


class Preferences:
    def __init__(self, folder=None):
        self.path = None
        if folder is not None:
            folder = Path(folder)
            if not folder.is_absolute() or ".." in folder.parts or str(folder).startswith("\\\\"):
                raise ValueError("设置目录需要本机绝对路径")
            for parent in reversed(folder.parents):
                regular(parent, True)
            folder.mkdir(exist_ok=True)
            regular(folder, True)
            self.path = folder/"preferences-v1.sqlite3"
            if self.path.exists() or self.path.is_symlink():
                regular(self.path)
        self.db = sqlite3.connect(self.path or ":memory:", timeout=2)
        self.db.executescript("""
            PRAGMA trusted_schema=OFF;
            CREATE TABLE IF NOT EXISTS settings(
              space TEXT, name TEXT, value TEXT, PRIMARY KEY(space,name));
        """)
        self.space = "session"

    def bind(self, root):
        self.space = self.library_key(root)

    @staticmethod
    def library_key(root):
        return sha256(str(root).casefold().encode()).hexdigest()

    def get(self, name, default, global_=False, *, root=None):
        space = self.space if root is None else self.library_key(root)
        row = self.db.execute("SELECT value FROM settings WHERE space=? AND name=?",
                              ("all" if global_ else space, name)).fetchone()
        if row:
            try:
                value = json.loads(row[0])
                if type(value) is type(default):
                    return value
            except (ValueError, RecursionError):
                pass
        return default

    def set(self, name, value, global_=False):
        self.set_many({name: value}, global_)

    def set_many(self, values, global_=False):
        """Commit one organization action as a single transaction."""
        with self.db:
            self.db.executemany("INSERT OR REPLACE INTO settings VALUES (?,?,?)",
                                [("all" if global_ else self.space, name, json.dumps(value, ensure_ascii=False))
                                 for name,value in values.items()])

    def toggle(self, name, key):
        items = self.get(name, [])
        if key in items:
            items.remove(key)
        else:
            items.append(key)
        self.set(name, items)
        return key in items

    def remember(self, key, position=None):
        if not key or not self.get("history", True):
            return
        recent = self.get("recent", {})
        # Saving a scroll offset must not count an automatic preview as a visit,
        # reinsert an erased entry or reorder history just because the UI redrew.
        if position is not None:
            if key in recent and recent[key] != position:
                recent[key] = position
                self.set("recent", recent)
            return
        old = recent.pop(key, 0)
        recent = {key: old, **recent}
        self.set("recent", dict(list(recent.items())[:100]))

    def clear_recent(self):
        self.set("recent", {})

    def close(self):
        self.db.close()
