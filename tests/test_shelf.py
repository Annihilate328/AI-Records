"""Archive regressions against the desktop shelf, no GUI or server required."""
from contextlib import closing
import os
from pathlib import Path
import shutil
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT/"skills/save-discussion/scripts")]
from check_context import Refused
from desk.shelf import Shelf, Stale
from desk import exports, reading


class ArchiveShelf(unittest.TestCase):
    def setUp(self):
        self.temp = Path(self.enterContext(TemporaryDirectory(prefix="资料展示-")))
        self.root = self.temp/"合成资料"
        shutil.copytree(ROOT/"desk/samples",self.root)
        self.before = self.snapshot()
        self.s = self.enterContext(closing(Shelf(self.root)))
        self.plan = self.s.search("专注阅读")[0]
        self.topic = self.plan.topic_id
        self.first = self.s.docs[self.topic]

    def snapshot(self):
        return {p.relative_to(self.root):p.read_bytes() for p in self.root.rglob("*.md")}

    def test_in_memory_index(self):
        self.assertEqual((len(self.s.groups),len(self.s.docs),len(self.s.errors)),(8,11,0))
        self.assertEqual(len(self.s.search(mode="多版本")),2)
        self.assertEqual(self.s.conn.execute("pragma database_list").fetchone()[2],"")
        self.assertEqual(self.s.conn.execute("pragma temp_store").fetchone()[0],2)
        self.assertEqual(self.before,self.snapshot())

    def test_history_and_normalization(self):
        self.assertEqual(self.plan.version,3)
        found = self.s.search("咖啡 ９３")
        self.assertEqual(len(found),1)
        self.assertEqual((found[0].version,self.s.groups[found[0].topic_id][-1].version),(1,2))
        self.assertEqual(self.s.search(self.topic[:8].upper())[0].version,1)
        self.assertEqual(len(self.s.search("Ｐｙｔｈｏｎ")),1)
        self.assertEqual(len(self.s.search("复习","混合",["阅读","学习"])),2)
        self.assertEqual(len(self.s.search("拍摄","教程",["摄影"])),1)

    def test_all_filters_apply_to_one_revision(self):
        p = self.plan.path
        p.write_text(p.read_text(encoding="utf-8").replace("学习","测试标签"),encoding="utf-8")
        self.s.refresh(True)
        self.assertFalse(self.s.search("第二周复盘",tags=["学习"]))
        self.assertEqual(len(self.s.search("第二周复盘",tags=["测试标签"])),1)
        self.assertFalse(self.s.search(tags=["学习","测试标签"]))

    def test_search_literals(self):
        for q in ['" OR ""','***','_%"',"'); DROP TABLE notes;--",'NEAR(a b)']:
            self.assertFalse(self.s.search(q))
        for q in ["a\0b"," ".join(map(str,range(30)))]:
            self.assertRaises(ValueError,self.s.search,q)
        self.assertEqual(len(self.s.search()),8)

    def test_timeline_diff_reverse_and_source(self):
        events = self.s.events(self.topic)
        self.assertEqual(sum(e["stage"]=="初始方案" for e in events),1)
        self.assertTrue(any(e["stage"]=="已采纳" and e["reason"] for e in events))
        self.assertEqual(events[-1]["version"],3)
        a,b = self.s.pair(self.topic,0,2)
        self.assertIn("30 分钟",a.markdown)
        self.assertEqual(a.markdown,a.path.read_text(encoding="utf-8"))
        diff = reading.difference(a,b)
        self.assertTrue(any("25 分钟" in r["text"] and r["kind"]=="add" for r in diff["rows"]))
        self.assertEqual(reading.difference(b,a)["removed"],diff["added"])
        self.assertEqual(self.before,self.snapshot())

    def test_changed_and_missing(self):
        path = self.first.path
        path.write_bytes(path.read_bytes()+b"\n")
        self.assertRaises(Stale,self.s.current,self.first)
        self.assertRaises(Stale,self.s.events,self.topic)
        self.s.refresh()
        self.assertIn(self.topic,self.s.broken)
        self.assertRaises(Refused,self.s.pair,self.topic,0,2)
        path.unlink()
        self.s.refresh()
        self.assertIn(self.topic,self.s.broken)

    def test_archive_read_once_and_backup_preserves_original_bytes(self):
        note = self.root/"临时笔记.md"
        note.write_bytes(b"\xef\xbb\xbf# Notes\r\n\r\ntext\r\n")
        target = self.temp/"副本.zip"
        opened = []
        original = Path.open

        def track(path, *args, **kwargs):
            if path == self.first.path:
                opened.append(path)
            return original(path, *args, **kwargs)

        with patch.object(Path, "open", track):
            self.s.current(self.first)
            self.assertEqual(len(opened), 1)
            opened.clear()
            count = exports.backup(self.s, target)
            self.assertEqual(len(opened), 2)  # Forced refresh, then verified ZIP bytes.
        originals = self.snapshot()
        self.assertEqual(count, len(originals))
        with ZipFile(target) as backup:
            self.assertEqual({Path(p): backup.read(p) for p in backup.namelist()}, originals)

    def test_changed_source_aborts_backup_and_removes_only_incomplete_copy(self):
        target = self.temp/"副本.zip"
        refresh = self.s.refresh

        def change_after_scan(force):
            refresh(force)
            self.first.path.write_bytes(b"changed")

        with patch.object(self.s, "refresh", change_after_scan), self.assertRaises(Refused):
            exports.backup(self.s, target)
        self.assertFalse(target.exists())
        self.assertEqual(self.first.path.read_bytes(), b"changed")

    def test_interrupted_markdown_export_removes_partial_file(self):
        target = self.temp/"副本.md"
        with self.assertRaises(OSError), exports._create(target) as stream:
            stream.write(b"partial")
            raise OSError("write interrupted")
        self.assertFalse(target.exists())
        exports.export(self.s, self.first, target)
        self.assertEqual(target.read_bytes(), self.s.current(self.first).body.encode())

    def test_same_title_duplicate_and_hardlink(self):
        p = self.first.path
        key = "f"*32
        new = p.with_name("同名-"+key+".md")
        new.write_bytes(p.read_bytes().replace(self.topic.encode(),key.encode()))
        self.s.refresh()
        self.assertEqual(len(self.s.search("专注阅读")),2)
        shutil.copy(p,p.with_name("重复-"+self.topic+".md"))
        os.link(new,self.temp/"外部别名")
        self.s.refresh()
        self.assertNotIn(key,self.s.docs)
        self.assertNotIn(self.topic,self.s.docs)
        self.assertIn(self.topic,self.s.broken)
