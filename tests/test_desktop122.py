"""UI regressions for the red theme and reading/import interactions. Synthetic notes only."""
from importlib.util import find_spec
from itertools import pairwise
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
import sys
import unittest

if not find_spec("PySide6"):
    raise unittest.SkipTest("Use the desktop environment for Qt")

BASE = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(BASE), str(BASE/"skills/save-discussion/scripts")]
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication
from desk import files11, portable
from desk.importer import Importer
from desk.theme import palette
from desk.widgets import ASSETS
from desk.window import Window, Preferences, SAMPLES

SAMPLE = (ASSETS/"example.md").read_text(encoding="utf8")
FENCE = "\x60"*3


class InteractionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
        cls.app.setStyle("Fusion")

    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))/"库"
        self.w = Window(self.root, Preferences())
        self.addCleanup(self.w.close)
        self.w.setAttribute(Qt.WA_DontShowOnScreen)
        self.w.resize(980,590)
        self.w.show()
        self.flush()

    def flush(self):
        for _ in range(3):
            self.app.processEvents()

    def test_small_sidebar_reflows_after_filters_and_theme(self):
        w = self.w
        w.load(SAMPLES,True)
        w.toggle_filters()
        for action in (w.toggle_dark, lambda:w.filter("讨论"), w.toggle_dark, lambda:w.tag("学习")):
            action()
            self.flush()
            rects = [w.nav.itemAt(i).widget().geometry() for i in range(w.nav.count())
                     if w.nav.itemAt(i).widget()]
            self.assertEqual(len(rects),5)
            self.assertTrue(w.filter_panel.isVisible())
            self.assertEqual(w.filter_panel.scroll.horizontalScrollBar().maximum(),0)
            self.assertTrue(all(a.bottom()<b.top() for a,b in pairwise(rects)))
            self.assertGreaterEqual(w.nav.parentWidget().height(),rects[-1].bottom())

    def test_both_themes_and_text_contrast(self):
        def luminance(hex_color):
            def lin(val):
                s = int(val,16)/255
                return s/12.92 if s<=.04045 else ((s+.055)/1.055)**2.4
            r,g,b = (lin(hex_color[i:i+2]) for i in (1,3,5))
            return .2126*r+.7152*g+.0722*b
        w = self.w
        w.load(SAMPLES,True)
        for dark in (False, True):
            if dark:
                w.toggle_dark()
            theme = palette(dark)
            self.assertIn(theme.coral, w.styleSheet())
            self.assertIn(theme.panel.lower(), w.pane.view.toHtml().lower())
            self.assertNotIn("@accent", w.styleSheet())
            for ink,bg in ((theme.accent, theme.active),(theme.accent,theme.bg),
                           (theme.ink,theme.hit),("#ffffff",theme.button),(theme.muted,theme.panel)):
                low,high = sorted([luminance(ink),luminance(bg)])
                self.assertGreaterEqual((high+.05)/(low+.05),4.5,(ink,bg))

    def test_erased_history_is_not_recreated_by_a_redraw(self):
        w = self.w
        d=files11.new(self.root,self.root,"游记","第一天",[])
        w.refresh()
        w.locate(d)
        self.assertIn(d.record_id,w.prefs.get("recent",{}))
        w.forget()
        w.toggle_dark()
        w.refresh()
        w.filter("最近阅读")
        self.assertEqual(w.notes.count(),0)
        self.assertEqual(w.prefs.get("recent",{}),{})
        w.first()
        self.flush()
        QTest.mouseClick(w.pane.view.viewport(),Qt.LeftButton)
        w.filter("最近阅读")
        self.assertEqual(w.pane.doc.record_id,d.record_id)
        w.history()
        self.assertEqual(w.prefs.get("recent",{}),{})
        self.assertIn("已关闭",w.welcome.text())

    def test_switch_version_updates_selected_summary_and_restores_search_result(self):
        w=self.w
        w.load(SAMPLES,True)
        p=w.pane
        self.assertEqual(p.doc.version,3)
        first=w.notes.currentItem()
        p.version(0)
        values=first.data(Qt.UserRole+1)
        self.assertIn("V1",values[3])
        self.assertIn("30 分钟",values[1])
        w.notes.setCurrentRow(1)
        self.assertEqual(first.data(Qt.UserRole+1)[3],"V3")
        w.query.setText("咖啡 93")
        w.list_notes()
        self.assertEqual(p.doc.version,1)
        self.assertTrue(p.view.extraSelections())
        self.assertFalse(p.view.textCursor().hasSelection())

    def test_resize_and_theme_keep_the_chosen_pair(self):
        w=self.w
        w.load(SAMPLES,True)
        p=w.pane
        p.tabs.setCurrentIndex(2)
        p.a.setCurrentIndex(0)
        p.only.setChecked(False)
        p.compare()
        w.toggle_dark()
        w.scale(1)
        self.assertEqual((p.a.currentIndex(),p.b.currentIndex()),(0,2))
        self.assertFalse(p.only.isChecked())
        p.b.setCurrentIndex(0)
        p.compare()
        self.assertIn("两个不同",p.view.toPlainText())

    def test_focus_search_returns_to_results_and_keeps_hidden_sidebar(self):
        w=self.w
        w.load(SAMPLES,True)
        w.toggle_rail()
        w.focus_reading()
        self.assertTrue(w.middle.isHidden())
        w.focus_query()
        self.assertTrue(w.middle.isVisible())
        self.assertTrue(w.rail.isHidden())
        w.focus_reading()
        w.filter()
        self.assertTrue(w.middle.isVisible())

    def test_wrapped_markdown_duplicate_and_inner_code(self):
        record=SAMPLE+"\n## 例子\n\n"+FENCE+"py\nprint('ok')\n"+FENCE+"\n"
        long_fence=FENCE+"\x60"
        wrapped=long_fence+"markdown\n"+record+long_fence
        draft=portable.parse(wrapped)
        self.assertTrue(draft.structured)
        self.assertIn("围栏",draft.notice)
        self.assertIn(FENCE+"py", draft.body)
        self.assertEqual(draft.fingerprint,portable.parse(record).fingerprint)
        self.assertFalse(portable.parse(FENCE+"py\nprint('ok')\n"+FENCE).structured)
        self.assertFalse(portable.parse(wrapped+"\n更多文字").structured)
        self.assertFalse(portable.parse(wrapped+"\n"+wrapped).structured)
        self.assertFalse(portable.parse(FENCE+"md\n# 普通文件\n"+FENCE).structured)

    def test_revision_intent_survives_preview_and_rechecks_parent(self):
        s = self.w.shelf
        doc = portable.save(s,portable.parse(SAMPLE))
        s.refresh()
        dialog = Importer(self.w)
        dialog.populate(SAMPLE+"\n第一次修改")
        dialog.relation.setCurrentIndex(1)
        dialog.raw.appendPlainText("追加说明")
        dialog.render()
        self.assertEqual(dialog.confirm.text(),"保存新版本")
        self.assertEqual(dialog.relation.currentData().record_id,doc.record_id)
        dialog.save()
        self.assertEqual(dialog.saved.version,2)
        self.assertEqual(dialog.saved.parent_id,doc.record_id)

    def test_changed_title_never_keeps_old_parent(self):
        s = self.w.shelf
        portable.save(s,portable.parse(SAMPLE))
        s.refresh()
        dialog = Importer(self.w)
        dialog.populate(SAMPLE+"修改")
        dialog.relation.setCurrentIndex(1)
        dialog.raw.setPlainText(SAMPLE.replace("通勤阅读计划","整理读书笔记"))
        dialog.render()
        self.assertIsNone(dialog.relation.currentData())
        self.assertIn("关联已失效",dialog.state.text())
        dialog.save()
        self.assertEqual(dialog.saved.version,1)

    def test_removed_duplicate_refreshes_preview_before_retry(self):
        w = self.w
        doc = portable.save(w.shelf,portable.parse(SAMPLE))
        w.refresh()
        dialog = Importer(w)
        dialog.populate(SAMPLE)
        self.assertTrue(dialog.copies)
        doc.path.rename(self.root.parent/"已移走.md")
        with patch("desk.importer.tell") as message:
            dialog.save()
            message.assert_called_once()
        self.assertFalse(dialog.copies)
        self.assertIsNone(dialog.saved)
        self.assertTrue(dialog.confirm.isEnabled())
        w.refresh()
        self.assertEqual(w.notes.count(),0)
