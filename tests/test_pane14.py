"""Reading pane controls and clipboard commands in an isolated fictional library."""
from importlib.util import find_spec
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
import sys
import unittest

if not find_spec("PySide6"):
    raise unittest.SkipTest("Use the desktop environment for Qt")

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "skills/save-discussion/scripts")]
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication
from desk import files11, restore
from desk.window import Preferences, SAMPLES, Window


class ReadingPaneTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
        cls.app.setStyle("Fusion")

    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        month = self.root / "2026-12"
        month.mkdir()
        for src in (SAMPLES / month.name).glob("专注阅读*.md"):
            (month / src.name).write_bytes(src.read_bytes())
        self.w = Window(self.root, Preferences())
        self.w.setAttribute(Qt.WA_DontShowOnScreen)
        self.w.resize(980, 590)
        self.w.show()
        self.addCleanup(self.w.close)
        self.p = self.w.pane
        self.app.processEvents()

    def test_continue_from_history_and_refuse_unseen_new_tip(self):
        p, w = self.p, self.w
        latest = p.doc
        p.version(0)
        self.assertTrue(p.continue_button.isVisible())
        with patch.object(w, "copy") as copy:
            p.continue_button.click()
            copy.assert_called_once_with("$find-discussion 继续讨论 " + latest.record_id)
            self.assertEqual(p.doc.version, 1)
            restore.restore(w.shelf, p.doc, latest)
            p.continue_button.click()
            self.assertEqual(copy.call_count, 1)
            self.assertIn("刷新", w.statusBar().currentMessage())

    def test_refuse_changed_displayed_or_latest_file_and_demo(self):
        p, w = self.p, self.w
        p.version(0)
        with patch.object(w, "copy") as copy:
            for doc in (p.doc, p.chain()[-1]):
                data = doc.path.read_bytes()
                doc.path.write_bytes(data + b"\n")
                p.continue_button.click()
                doc.path.write_bytes(data)
            w.load(SAMPLES, True)
            self.assertTrue(p.continue_button.isHidden())
            p.copy_continuation()
            copy.assert_not_called()

    def test_compact_reading_and_single_version_note(self):
        p, w = self.p, self.w
        self.assertTrue(p.toc.isVisible())
        self.assertTrue(p.tools.isHidden())
        self.assertLess(p.tabs.geometry().right(), p.toc.geometry().left())
        self.assertLess(p.continue_button.geometry().right(), p.continue_button.parentWidget().width())
        p.toc.setCurrentIndex(1)
        with patch("desk.pane.popup") as menu, patch.object(w, "copy") as copy:
            p.copy_menu()
            dict(item for item in menu.call_args.args[1] if item)["复制本节"]()
            copy.assert_called_once_with(p.sections[1][1])
        d = files11.new(self.root, self.root, "短记", "本地示例", [])
        w.refresh()
        w.locate(d)
        for widget in (p.versions, p.continue_button, p.toc, p.tools):
            self.assertTrue(widget.isHidden())
        self.assertTrue(p.edit.isVisible())
        self.assertEqual([p.tabs.isTabVisible(i) for i in range(4)], [True, False, False, True])
        p.tabs.setCurrentIndex(3)
        self.assertEqual(p.view.toPlainText(), d.markdown)

    def test_old_reading_menus_never_retarget_after_version_switch(self):
        p, w = self.p, self.w
        with (patch("desk.pane.popup") as popup, patch.object(w, "copy") as copy,
              patch.object(w, "edit") as edit, patch.object(w, "export") as export):
            p.more_menu()
            more = dict(filter(None, popup.call_args.args[1]))
            p.copy_menu()
            commands = dict(filter(None, popup.call_args.args[1]))
            p.version(0)
            more["另存为独立笔记"]()
            dict(more["导出"])["正文 Markdown"]()
            commands["复制 Markdown 正文"]()
            dict(commands["复制 Codex 指令"])["查找当前版"]()
            copy.assert_not_called()
            edit.assert_not_called()
            export.assert_not_called()
            self.assertIn("刷新", w.statusBar().currentMessage())
