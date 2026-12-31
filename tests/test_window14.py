"""V1.4 native library interactions, restricted to disposable fictional notes."""
from importlib.util import find_spec
from pathlib import Path
import shutil
import sys
from tempfile import TemporaryDirectory
from time import monotonic
import unittest
from unittest.mock import patch

if not find_spec("PySide6"):
    raise unittest.SkipTest("Use the dedicated desktop runtime")

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT/"skills/save-discussion/scripts")]
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QPushButton
from desk import files11
from desk.editor import Editor
from desk.window import Window, SAMPLES, Preferences


class LibraryTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
        cls.app.setStyle("Fusion")

    def setUp(self):
        self.temp = Path(self.enterContext(TemporaryDirectory()))
        self.root = self.temp/"资料"
        shutil.copytree(SAMPLES, self.root)

    def window(self, startup=False, demo=False, persistent=False):
        prefs = Preferences(self.temp/"设置" if persistent else None)
        self.w = Window(self.root, prefs, demo, startup=startup)
        self.addCleanup(self.w.close)
        self.w.setAttribute(Qt.WA_DontShowOnScreen)
        self.w.resize(980, 590)
        self.w.show()
        self.app.processEvents()
        return self.w

    def wait(self, condition):
        end = monotonic()+5
        while not condition() and monotonic()<end:
            QTest.qWait(50)
        self.assertTrue(condition())

    def menu(self):
        menu = self.w.note_menu()
        return {a.text(): a for a in menu.actions()}

    def home_actions(self, mode):
        self.app.processEvents()
        return [b for b in self.w.home.findChildren(QPushButton)
                if b.isVisible() and b.text().startswith(mode+"  ")]

    def click_pending(self, mode):
        name = "对话有缺口" if mode == "部分可核对" else mode
        button, = self.home_actions(name)
        self.assertEqual(button.text(), f"{name}  1  →")
        QTest.mouseClick(button, Qt.LeftButton)
        self.assertFalse(self.w.on_home)
        self.assertEqual(self.w.filters, {mode})
        self.assertTrue(self.w.latest.isChecked())
        self.assertTrue(self.w.conditions.isVisible())
        self.assertIn("只查最新版", [t for _, _, t in self.w.active_conditions()])
        self.assertEqual(self.w.notes.count(), 1)

    def test_home_refresh_completed_checklist_and_history(self):
        self.root = self.temp/"复习库"
        old = files11.new(self.root, self.root, "复习计划", "- [ ] 每周温习", [])
        original = old.path.read_bytes()
        w = self.window(startup=True, persistent=True)
        self.assertEqual(len(self.home_actions("待验证")), 1)
        done = files11.revise(self.root, old, "- [x] 每月温习", "已完成")
        self.wait(lambda: done.record_id in w.shelf.docs)
        self.assertTrue(w.on_home)
        self.assertFalse(self.home_actions("待验证"))
        w.filter("待验证")
        self.assertFalse(w.latest.isChecked())
        self.assertEqual(w.pane.doc.record_id, old.record_id)
        w.show_home()
        active = files11.new(self.root, self.root, "预习计划", "- [ ] 预习", [])
        self.wait(lambda: active.record_id in w.shelf.docs)
        w.query.setText("每周")  # Click before the pending search timer fires.
        self.click_pending("待验证")
        self.assertFalse(w.query.text())
        self.assertFalse(w.timer.isActive())
        self.assertEqual(w.pane.doc.record_id, active.record_id)
        w.latest.click()
        self.assertCountEqual([d.record_id for d in w.matches], [old.record_id, active.record_id])
        w.latest.click()
        completed = files11.revise(self.root, active, "- [x] 预习", "完成")
        self.wait(lambda: completed.record_id in w.shelf.docs)
        self.assertEqual(w.notes.count(), 0)
        self.assertIsNone(w.pane.doc)
        w.reset_filters.click()
        self.assertFalse(w.latest.isChecked())
        self.assertFalse(w.mode)
        self.assertTrue(w.conditions.isHidden())
        w.query.setText("每周")
        self.wait(lambda: w.pane.doc and w.pane.doc.record_id == old.record_id)
        self.assertEqual(old.path.read_bytes(), original)

    def test_home_partial_coverage_counts_only_current_versions(self):
        self.root = self.temp/"讨论库"
        folder = self.root/"2030-01"
        folder.mkdir(parents=True)
        old, current, other = "a"*32, "b"*32, "c"*32
        raw = (f"# 虚构归档\n\n**讨论** · 2030-01-01T00:00:00+08:00 · Codex · 本次讨论\n\n"
               f"记录编号 `{old}`\n\n标签　阅读\n\n> **范围检查 · 部分可核对**\n\n## 当前结论\n\n试读。\n")
        first = folder/f"试读-{old}.md"
        first.write_text(raw, encoding="utf-8")
        digest = files11.read(self.root, first).digest
        link = f"版本　V2 · 续存 · 主题 {old} · 上版 {old} · SHA-256 {digest}\n\n修改说明　补充\n\n"
        second = folder/f"试读--discussion-revision-{old}-{current}.md"
        second.write_text(raw.replace(old, current).replace("> **", link+"> **")
                          .replace("部分可核对", "未发现明显缺口"), encoding="utf-8")
        (folder/f"另篇-{other}.md").write_text(raw.replace(old, other), encoding="utf-8")
        w = self.window(startup=True)
        self.assertFalse(w.shelf.errors)
        with patch("desk.window.tell") as report:
            w.health()
        self.assertIn("各主题最新版中，1 个有对话缺口，0 个未核对，0 个包含待验证事项", report.call_args.args[2])
        self.click_pending("部分可核对")
        self.assertEqual(w.pane.doc.record_id, other)
        w.latest.click()
        self.assertCountEqual([d.record_id for d in w.matches], [old, other])
        w.latest.click()
        w.show_home()
        self.assertFalse(w.latest.isChecked())
        w.filter("部分可核对")
        self.assertEqual(w.notes.count(), 2)

    def test_home_startup_navigation_and_resume(self):
        w = self.window(startup=True, persistent=True)
        self.assertTrue(w.home.isVisible())
        self.assertFalse(w.pane.doc)
        self.assertFalse(w.notes.count())
        self.assertEqual(len(w.home.updates), 6)
        self.assertEqual(w.home.updates[0].version, 3)
        self.assertFalse(w.prefs.get("recent", {}))
        w.home.start_mode.activated.emit(1)
        w.toggle_dark()
        self.app.processEvents()
        self.assertTrue(w.home.isVisible())
        self.assertEqual(w.home.horizontalScrollBar().maximum(), 0)
        first = next(b for b in w.home.findChildren(QPushButton) if b.isVisible()
                     and b.accessibleName().startswith("专注阅读"))
        QTest.mouseClick(first, Qt.LeftButton)
        w.pane.version(0)
        old = w.pane.doc
        w.load(self.root, startup=True)
        self.assertEqual(w.pane.doc.record_id, old.record_id)
        self.assertEqual(w.notes.count(), 8)
        w.forget()
        w.startup()
        self.assertTrue(w.home.isVisible())
        w.focus_query()
        self.assertTrue(w.middle.isVisible())
        w.show_home()
        w.query.setText("咖啡 93")
        w.list_notes()
        self.assertEqual(w.pane.doc.version, 1)
        w.show_home()
        w.filter("待验证")
        self.assertEqual(w.notes.count(), len(w.shelf.search(mode="待验证")))

    def test_simple_filters_and_shortcuts(self):
        w = self.window()
        self.assertFalse(w.filters_open)
        self.assertFalse(w.folder.isVisible())
        self.assertTrue(w.conditions.isHidden())
        self.assertLess(w.nav.count(), 11)
        w.toggle_filters()
        self.app.processEvents()
        self.assertLess(w.nav.count(), 11)
        self.assertEqual(len(w.filter_panel.buttons), 9)
        self.assertIn('未核对', w.filter_panel.buttons)
        self.assertTrue(w.folder.isVisible())
        w.filter("讨论")
        w.query.setText("阅读")
        w.tag("学习")
        w.toggle_filters()
        self.assertTrue(w.reset_filters.isVisible())
        w.reset_filters.click()
        self.assertEqual(w.query.text(), "阅读")
        self.assertEqual(w.tags, set())
        self.assertEqual(w.mode, "")
        self.assertFalse(w.latest.isVisible())
        self.assertFalse(w.filters)
        self.assertEqual(w.notes.count(), len(w.shelf.search("阅读")))
        w.query.clear()
        w.list_notes()
        self.assertTrue(w.conditions.isHidden())
        with patch("desk.window.popup") as menu:
            w.options()
        actions = {k:v for k,v in filter(None,menu.call_args.args[1])}
        self.assertLessEqual(len(actions),9)
        self.assertNotIn("资料库管理",actions)
        with patch("desk.window.popup") as menu:
            w.library_menu()
        library = dict(filter(None,menu.call_args.args[1]))
        self.assertIn("完整重建索引",dict(filter(None,library["更多操作"])))
        self.assertIn("清空阅读历史",dict(filter(None,actions["阅读设置"])))

    def test_empty_home_offers_four_paths_no_empty_stats(self):
        w = self.window()
        missing = self.temp/"未建库"
        w.load(missing, startup=True)
        self.app.processEvents()
        controls = [b.text() for b in w.home.findChildren(QPushButton) if b.isVisible()]
        self.assertEqual(len(controls),4)
        self.assertIn("复制归档提示词", controls)
        self.assertIn("导入 Markdown", controls)
        self.assertIn("打开已有资料库", controls)
        self.assertTrue(any("体验示例库" in t for t in controls))
        self.assertFalse(missing.exists())

    def test_menu_on_history_uses_latest_and_selected_version(self):
        w = self.window()
        newest = w.pane.doc
        w.pane.version(0)
        old = w.pane.doc
        menu = self.menu()
        with patch.object(w, "copy") as copy:
            menu["复制继续讨论指令"].trigger()
            copy.assert_called_with("$find-discussion 继续讨论 "+newest.record_id)
            menu["复制最新结论"].trigger()
            text = copy.call_args.args[0]
            self.assertIn("25 分钟", text)
            self.assertIn("第二周复盘", text)
            self.assertNotIn("45 分钟", text)
            menu["复制完整 Markdown"].trigger()
            copy.assert_called_with(old.markdown)
            with patch("desk.actions.QInputDialog.getItem", side_effect=lambda *a: (a[3][0],True)):
                menu["复制指定章节…"].trigger()
            self.assertIn("30 分钟", copy.call_args.args[0])
            self.assertNotIn("讨论历程", copy.call_args.args[0])
        with patch("desk.actions.QDesktopServices.openUrl", return_value=True) as opened:
            menu["打开所在位置"].trigger()
            self.assertEqual(Path(opened.call_args.args[0].toLocalFile()), old.path.parent)
        self.assertTrue(menu["对话关联"].isEnabled())
        self.assertIn("加入专题", menu)
        self.assertTrue(menu["导出标准副本  ·  AI Record v1"].isEnabled())
        menu["历史版本"].menu().actions()[0].trigger()
        self.assertEqual(w.pane.doc.record_id, newest.record_id)

    def test_local_labels_can_be_mixed_with_fulltext_and_original_tags(self):
        w = self.window(persistent=True)
        doc = w.pane.doc
        original = doc.path.read_bytes()
        with patch("desk.actions.QInputDialog.getText", return_value=("阶段评估，计划", True)):
            self.menu()["管理标签…"].trigger()
        self.assertEqual(doc.path.read_bytes(), original)
        w.load(self.root)
        self.assertIn("阶段评估", w.pane.meta.text())
        w.tag("学习")
        w.tag("阶段评估")
        w.query.setText("阶段评估 第二周复盘")
        w.list_notes()
        self.assertEqual(w.notes.count(), 1)
        self.assertEqual(w.pane.doc.record_id, doc.record_id)
        w.load(SAMPLES/"2026-12")
        self.assertTrue(w.demo)
        self.assertFalse(w.watch.poll.isActive())
        self.assertFalse(w.shelf.cache_enabled)
        self.assertFalse(w.extra_tags)
        self.assertFalse(self.menu()["复制继续讨论指令"].isEnabled())

    def test_context_menu_targets_clicked_row_and_stale_actions_do_nothing(self):
        w = self.window()
        previous = self.menu()
        second = w.notes.item(1)
        with patch.object(w, "note_menu") as popup:
            w.notes.customContextMenuRequested.emit(w.notes.visualItemRect(second).center())
            popup.return_value.exec.assert_called_once()
        self.assertEqual(w.pane.doc.record_id, second.data(Qt.UserRole))
        with patch.object(w, "copy") as copy:
            previous["复制完整 Markdown"].trigger()
            copy.assert_not_called()
        w.pane.doc.path.unlink()
        w.refresh(automatic=True)
        self.assertIsNone(w.pane.doc)
        self.assertIn("不可用", w.welcome.text())
        w.notes.setCurrentRow(0)
        self.assertIsNotNone(w.pane.doc)

    def test_cache_setting_scoped_to_library(self):
        w = self.window(persistent=True)
        self.assertTrue(w.shelf.cache_enabled)
        w.toggle_cache()
        self.assertFalse(w.shelf.cache_enabled)
        w.load(self.temp/"其他")
        self.assertTrue(w.shelf.cache_enabled)
        w.load(self.root)
        self.assertFalse(w.shelf.cache_enabled)
        w.toggle_cache()
        self.assertTrue(w.shelf.cache_enabled)

    def test_recursive_watch_preserves_history_and_defers_during_edit(self):
        w = self.window()
        if sys.platform == "win32":
            self.assertTrue(w.watch.handle)
        w.pane.version(0)
        old = w.pane.doc
        editor = Editor(w, w.shelf, False)
        editor.setAttribute(Qt.WA_DontShowOnScreen)
        editor.show()
        editor.body.setPlainText("草稿")
        with patch.object(w, "refresh", wraps=w.refresh) as refresh:
            doc = files11.new(self.root, self.root/"新增"/"子目录", "新文", "正文", [])
            QTest.qWait(1100)
            self.assertNotIn(doc.record_id, w.shelf.docs)
            self.assertEqual(editor.body.toPlainText(),"草稿")
            editor.hide()
            self.wait(lambda: doc.record_id in w.shelf.docs)
            self.assertEqual(refresh.call_count, 1)
        self.assertEqual(w.pane.doc.record_id,old.record_id)
        w.show_home()
        doc.path.write_text("# 更新标题\n新内容", encoding="utf-8")
        self.wait(lambda: any(d.title=="更新标题" for d in w.home.updates))
        self.assertTrue(w.home.isVisible())
        doc.path.unlink()
        self.wait(lambda: doc.record_id not in w.shelf.docs)
        w.load(SAMPLES, True)
        self.assertIsNone(w.watch.handle)
        self.assertFalse(w.watch.settle.isActive())

    def test_watch_missing_root_does_not_create_it(self):
        self.root = self.temp/"尚未建立"
        w = self.window(startup=True)
        self.assertFalse(self.root.exists())
        self.assertIsNone(w.watch.handle)
        doc = files11.new(self.root, self.root, "标题", "正文", [])
        self.wait(lambda: doc.record_id in w.shelf.docs)
        self.assertTrue(w.on_home)
