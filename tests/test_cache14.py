"""Isolated startup, indexing and notification checks. No personal settings."""
from contextlib import closing
import os
from pathlib import Path
import struct
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

BASE = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(BASE), str(BASE/"skills/save-discussion/scripts")]
from desk import changes, files11
from desk.preferences import Preferences
from desk.shelf import Shelf, Stale


class Cache(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.temp = Path(temp.name)
        self.root, self.settings = self.temp/"notes", self.temp/"settings"
        self.settings.mkdir()
        self.root.mkdir()
        self.index = self.settings/"library-index.sqlite3"
        self.note = self.root/"日程.md"
        self.note.write_text("## 当前结论\n\n周末骑车。\n\n- [ ] 检修", encoding="utf8")

    def open(self):
        return closing(Shelf(self.root, self.settings))

    def test_warm_reopens_original_and_detects_stale(self):
        with self.open() as s:
            self.assertTrue(s.cache_enabled)
            self.assertEqual(s.cache_hits, 0)
            self.assertEqual(s.search("骑车", mode="待验证")[0].path, self.note)
        with patch.object(files11, "read", wraps=files11.read) as read, self.open() as s:
            self.assertEqual(s.cache_hits, 1)
            doc, = s.search("周末")
            self.assertFalse(doc.markdown)
            read.assert_not_called()
            self.assertIn("检修", s.current(doc).markdown)
            read.assert_called_once()
            self.note.write_text("每天步行三公里", encoding="utf8")
            with self.assertRaises(Stale):
                s.current(doc)
            self.assertEqual(s.refresh(automatic=True), (1, 0))
            self.assertEqual(s.search("周末"), [])
        with self.open() as s:
            self.assertEqual(s.cache_hits, 1)
            self.assertEqual(s.search("步行")[0].path, self.note)

    def test_rename_delete_and_force(self):
        with self.open() as s:
            dest = self.root/"改期.md"
            self.note.rename(dest)
            self.assertEqual(s.refresh(automatic=True), (1, 1))
            self.assertEqual(s.search("周末")[0].path, dest)
            self.assertEqual(s.refresh(True), (1, 0))
            dest.unlink()
            self.assertEqual(s.refresh(automatic=True), (0, 1))
        with self.open() as s:
            self.assertFalse(s.docs)
            self.assertEqual(s.projection.db.execute("SELECT count(*) FROM records").fetchone(), (0,))

    def test_corrupt_cache_row_rebuilt(self):
        with self.open() as s, s.projection.db as db:
            db.execute("UPDATE records SET data=?", (b"bad",))
        with self.open() as s:
            self.assertEqual(s.cache_hits, 0)
            self.assertTrue(s.search("周末"))
        with self.open() as s:
            self.assertEqual(s.cache_hits, 1)

    def test_isolation_and_clear(self):
        other = self.temp/"other"
        other.mkdir()
        (other/self.note.name).write_text("第二个资料库", encoding="utf8")
        with closing(Shelf(other, self.settings)) as s:
            self.assertFalse(s.search("周末"))
        with self.open() as s:
            self.assertFalse(s.search("第二个"))
            self.assertTrue(s.set_cache(None))
            self.assertFalse(s.cache_enabled)
            self.assertTrue(s.search("骑车"))
        with closing(Shelf(other, self.settings)) as s:
            self.assertEqual(s.cache_hits, 1)
        with self.open() as s:
            self.assertEqual(s.cache_hits, 0)

    def test_disabled_reenable_and_unknown_database(self):
        with closing(Shelf(self.root)) as s:
            self.assertFalse(self.index.exists())
            self.assertFalse(s.set_cache(self.root))
            self.assertTrue(s.set_cache(self.settings))
        with self.open() as s:
            self.assertEqual(s.cache_hits, 1)
        self.index.write_bytes(b"unrelated")
        with self.open() as s:
            self.assertFalse(s.cache_enabled)
            self.assertTrue(s.search("周末"))
        self.assertEqual(self.index.read_bytes(), b"unrelated")

    def test_reject_shared_files(self):
        with self.open() as s:
            self.assertTrue(s.cache_enabled)
        os.link(self.index, self.temp/"copied.db")
        os.link(self.note, self.temp/"shared.md")
        with self.open() as s:
            self.assertFalse(s.cache_enabled)
            self.assertFalse(s.docs)
            self.assertTrue(s.errors)

    def test_reenable_removes_stale_text_from_this_library_only(self):
        other = self.temp/"other"
        other.mkdir()
        (other/self.note.name).write_text("其他库", encoding="utf8")
        for root in (other, self.root):
            with closing(Shelf(root, self.settings)) as s:
                self.assertTrue(s.cache_enabled)
        self.note.unlink()
        with closing(Shelf(self.root)) as s:
            self.assertTrue(s.set_cache(self.settings))
            rows = s.projection.db.execute("SELECT space FROM records").fetchall()
            self.assertEqual(len(rows), 1)
            self.assertNotIn((s.projection.space,), rows)
        with closing(Shelf(other, self.settings)) as s:
            self.assertEqual(s.cache_hits, 1)

    def test_unreadable_preference_does_not_hide_other_settings(self):
        with closing(Preferences(self.settings)) as prefs:
            prefs.bind(self.root)
            prefs.set_many({"recent": {}, "starred": ["valid"]})
            with prefs.db:
                prefs.db.execute("UPDATE settings SET value=NULL WHERE name='recent'")
            self.assertEqual(prefs.get("recent", {}), {})
            self.assertEqual(prefs.get("starred", []), ["valid"])

    def test_never_creates_missing_root(self):
        with closing(Shelf(self.temp/"missing", self.settings)) as s:
            self.assertFalse(s.root.exists())
            self.assertFalse(s.docs)

    def test_extra_tags_and_history(self):
        with self.open() as s:
            d = s.current(s.search("周末")[0])
            files11.revise(self.root, d, "改为徒步", "调整运动方式")
            s.refresh()
            labels = {d.topic_id:["计划"]}
            self.assertEqual(s.search("计划 骑车", extra_tags=labels)[0].version, 1)
            self.assertFalse(s.search("计划 骑车", latest=True, extra_tags=labels))
            self.assertEqual(s.search(tags=["计划"], extra_tags=labels)[0].version, 2)
            self.assertFalse(s.search("计划 徒步 骑车", extra_tags=labels))
            self.assertFalse(s.search("计划"))

    def test_change_hints_are_conservative(self):
        def hint(name, action):
            name = name.encode("utf-16-le")
            return changes.parse(self.root, struct.pack("<III",0,action,len(name))+name, set())
        self.assertEqual(hint(self.note.name, 3), {self.note})
        self.assertIsNone(hint("无法识别", 2))
        self.assertIsNone(hint("../notes.md", 3))
        self.assertIsNone(changes.parse(self.root, b"", set()))
        self.assertIsNone(changes.parse(self.root, b"partial", set()))

    def test_one_changed_path_no_traversal(self):
        with self.open() as s:
            self.note.write_text("局部变化", encoding="utf8")
            with patch.object(s.changes, "take", return_value={self.note}), \
                    patch.object(files11, "scan", side_effect=AssertionError):
                self.assertEqual(s.refresh(automatic=True), (1, 0))
                self.assertTrue(s.search("局部变化"))

    def test_manual_refresh_uses_change_hint_even_with_unchanged_timestamps(self):
        with self.open() as s:
            before = self.note.stat()
            self.note.write_bytes(self.note.read_bytes().replace("骑车".encode(), "散步".encode()))
            os.utime(self.note, ns=(before.st_atime_ns, before.st_mtime_ns))
            with patch.object(s.changes, "take", return_value={self.note}):
                self.assertEqual(s.refresh(), (1, 0))
            self.assertTrue(s.search("散步"))
            self.assertFalse(s.search("骑车"))

    def test_delayed_notification_reads_but_does_not_reindex_previous_save(self):
        with self.open() as s:
            new = self.root/"下一版.md"
            new.write_text("更新计划",encoding="utf8")
            with patch.object(s.changes,"take",return_value={new,self.note}), \
                 patch.object(files11,"read",wraps=files11.read) as read:
                self.assertEqual(s.refresh(),(1,0))
                self.assertEqual(read.call_count,2)
                self.assertEqual(s.refresh(automatic=True),(0,0))
                self.assertEqual(read.call_count,4)
                self.assertEqual(s.refresh(True),(2,0))
            self.assertEqual(len(s.search("更新计划")),1)
