"""Post-merge operations and explicit migrations use only invented records."""
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
import unittest
import os

from test_target166 import draft, QApplication
from desk import merging, portable


@unittest.skipUnless(QApplication, "Qt desktop suite")
class Collection166(unittest.TestCase):
    def setUp(self):
        from desk.window import Preferences, Window
        self.qt = QApplication.instance() or QApplication([])
        self.temp = Path(self.enterContext(TemporaryDirectory()))
        self.w = Window(self.temp,Preferences())
        self.addCleanup(self.w.close)
        self.s = self.w.shelf
        self.a = portable.save(self.s,draft(title="阅读计划"))
        self.b = portable.save(self.s,draft(title="第二天",minutes=19))
        self.s.refresh()
        merging.merge(self.s,self.a,self.b)
        self.w.refresh()
        self.w.locate(self.b)

    def test_follow_group_after_another_revision(self):
        from desk.organize import RecordForm
        from desk.formatting import selection_text
        self.assertIn("# 阅读计划 · V2",selection_text(self.w.pane.doc,"成果",self.s.view))
        self.w.pane.favorite()
        self.assertEqual(self.w.prefs.get("starred",[]),[self.a.topic_id])
        ui = RecordForm(self.w,self.b)
        ui.new_name.setText("阅读小组")
        ui.tags.setText("通勤")
        ui.save()
        new = portable.save(self.s,draft(title="第三天",minutes=26),self.a)
        self.w.refresh()
        for ids in (self.w.prefs.get("starred",[]),self.w.projects()["阅读小组"],[self.b.topic_id]):
            hits = self.s.search(topics=ids,latest=True,tags=["通勤"],extra_tags=self.w.extra_tags)
            self.assertEqual([d.record_id for d in hits],[new.record_id])
        self.assertEqual(self.s.view.number(new),3)
        merging.undo(self.s,self.b)
        self.assertEqual(len(self.s.search()),2)
        self.assertEqual(self.w.prefs.get("starred",[]),[self.a.topic_id])

    def test_original_member_is_not_migrated_when_read(self):
        self.w.prefs.set("starred",[self.b.topic_id])
        self.w.locate(self.a)
        self.assertEqual(self.w.prefs.get("starred",[]),[self.b.topic_id])
        self.w.pane.favorite()
        self.assertEqual(self.w.prefs.get("starred",[]),[])

    def test_related_remains_separate(self):
        merging.undo(self.s,self.b)
        merging.merge(self.s,self.a,self.b,"related")
        self.assertEqual(self.s.view.members(self.b.topic_id),(self.b.topic_id,))
        self.assertEqual(len(self.s.search()),2)
        self.assertFalse(self.s.view.contains([self.a.topic_id],self.b.topic_id))

    def test_batch_explains_exclusions_before_selection(self):
        from desk import trash_ui
        from PySide6.QtWidgets import QDialog, QLabel, QListWidget
        other = portable.save(self.s, draft(title="独立笔记", minutes=32))
        self.w.refresh()
        with patch.object(QDialog, "exec", return_value=0):
            trash_ui.batch(self.w)
        dialog = next(d for d in self.w.findChildren(QDialog) if d.windowTitle() == "批量删除")
        self.assertIn("排除 1 个已合并", dialog.findChild(QLabel).text())
        items = dialog.findChild(QListWidget)
        self.assertEqual(items.count(), 1)
        self.assertIn(other.title, items.item(0).text())
        self.assertEqual(len(self.s.docs), 3)

    def test_stage_and_version_use_display_number_in_chapter_picker(self):
        for mode, name in (("version", "V2"), ("stage", "阶段 1")):
            if mode == "stage":
                merging.undo(self.s, self.b)
                merging.merge(self.s, self.a, self.b, mode)
                self.w.refresh()
                self.w.locate(self.b)
            action = next(a for a in self.w.note_menu().actions() if a.text() == "复制指定章节…")
            with patch("desk.actions.QInputDialog.getItem", return_value=("", False)) as picker:
                action.trigger()
            self.assertTrue(picker.call_args.args[2].startswith(name))

    def test_practice_keeps_own_profile_when_reopened(self):
        from desktop import practice_window
        with patch.dict(os.environ, {"LOCALAPPDATA":str(self.temp/"unused")}):
            for _ in range(2):
                w = practice_window(self.temp/"sandbox")
                try:
                    self.assertTrue(w.practice)
                    self.assertEqual(len(w.shelf.groups),2)
                    self.assertTrue(w.prefs.path.is_relative_to(self.temp/"sandbox"))
                    w.choose()
                    w.integration()
                    self.assertFalse((self.temp/"unused").exists())
                finally:
                    w.close()
