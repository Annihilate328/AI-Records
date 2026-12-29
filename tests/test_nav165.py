"""Navigation and filter controls over disposable fictional libraries."""
from importlib.util import find_spec
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

if not find_spec("PySide6"):
    raise unittest.SkipTest("Use the desktop runtime")

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "skills/save-discussion/scripts")]
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QInputDialog, QPushButton
from desk import files11, portable
from desk.window import Preferences, Window


class NavigationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.temp = Path(self.enterContext(TemporaryDirectory()))
        root = self.root = self.temp / "甲库"
        folder = root / "巡查"
        self.north = files11.new(root, folder, "北线", "- [ ] 营地清点", ["山地"])
        self.done = files11.revise(root, self.north, "- [x] 营地清点完毕", "完成")
        south = files11.new(root, folder, "南线", "营地草图", ["山地"])
        self.todo = files11.revise(root, south, "- [ ] 营地测量", "增加任务")
        self.gear = files11.new(root, root, "物品清单", "营地帐篷", [])
        self.river = files11.new(root, root, "河岸", "溪流", [])
        prefs = Preferences(self.temp / "设置")
        prefs.bind(root)
        prefs.set_many({
            "projects": {"徒步": [self.north.topic_id, self.gear.topic_id, self.river.topic_id]},
            "starred": [self.todo.topic_id, self.gear.topic_id, self.river.topic_id],
            "recent": {d.record_id: 0 for d in (self.done, self.todo, self.north, self.gear)},
            "extra_tags": {self.north.topic_id: ["北坡"]},
        })
        self.w = Window(root, prefs)
        self.addCleanup(self.w.close)
        self.w.setAttribute(Qt.WA_DontShowOnScreen)
        self.w.resize(980, 590)
        self.w.show()
        self.app.processEvents()

    def click(self, button):
        self.app.processEvents()
        self.assertTrue(button.isVisible() and button.isEnabled(), button.text())
        QTest.mouseClick(button, Qt.LeftButton)
        self.app.processEvents()

    def sidebar(self, label):
        self.app.processEvents()
        buttons = [b for b in self.w.rail.findChildren(QPushButton) if b.isVisible()
                   and (label in b.text() or b.accessibleName() == label)]
        self.assertEqual(len(buttons), 1, label)
        return buttons[0]

    def criteria(self, *labels):
        if not self.w.filters_open:
            self.click(self.w.filter_btn)
        self.assertTrue(self.w.filter_panel.isVisible())
        for label in labels:
            self.click(self.w.filter_panel.buttons[label])

    def choose_folder(self, name):
        folder = self.w.folder
        index = folder.findData(name)
        self.assertGreater(index, 0)
        folder.setCurrentIndex(index)
        folder.activated.emit(index)

    def hits(self, *records):
        w = self.w
        self.assertCountEqual([d.record_id for d in w.matches], [d.record_id for d in records])
        self.assertEqual(w.notes.count(), len(records))
        if records:
            self.assertIn(w.pane.doc.record_id, [d.record_id for d in records])
        else:
            self.assertIsNone(w.pane.doc)

    def test_sidebar_switches_scope_without_dropping_search_or_filters(self):
        w = self.w
        self.criteria("笔记", "待验证", "多版本")
        self.choose_folder("巡查")
        w.tag("山地")
        self.click(w.filter_btn)
        w.query.setText("营地")
        for label, mode, project, expected in (
            ("徒步", "", "徒步", [self.north]),
            ("收藏", "收藏", "", [self.todo]),
            ("最近阅读", "最近阅读", "", [self.todo, self.north]),
            ("全部资料", "", "", [self.todo, self.north]),
        ):
            with self.subTest(scope=label):
                self.click(self.sidebar(label))
                self.assertEqual((w.mode, w.project), (mode, project))
                self.assertEqual(w.query.text(), "营地")
                self.assertEqual(w.filters, {"笔记", "待验证", "多版本"})
                self.assertEqual(w.folder.currentData(), "巡查")
                self.assertEqual(w.tags, {"山地"})
                self.assertEqual(w.project_bar.isVisible(), bool(project))
                self.hits(*expected)

    def test_collapsed_chips_and_clear_keep_favorite_scope_and_query(self):
        w = self.w
        w.browse("收藏")
        w.query.setText("营地")
        self.criteria("待验证")
        self.choose_folder("巡查")
        w.tag("山地")
        self.click(w.latest)
        self.click(w.filter_btn)
        self.assertFalse(w.filter_panel.isVisible())
        self.hits(self.todo)
        self.assertIn("4", w.filter_btn.text())
        chip, = [b for b in w.conditions.findChildren(QPushButton, "filterChip")
                 if b.isVisible() and "山地" in b.text() and "×" in b.text()]
        self.click(chip)
        self.assertFalse(w.tags)
        self.assertEqual(w.filters, {"待验证"})
        self.assertTrue(w.latest.isChecked())
        self.assertEqual(w.folder.currentData(), "巡查")
        self.click(w.reset_filters)
        self.assertEqual((w.mode, w.query.text()), ("收藏", "营地"))
        self.assertFalse(w.filters or w.tags or w.folder.currentData() or w.latest.isChecked())
        self.hits(self.todo, self.gear)
        self.criteria()
        self.assertFalse(any(b.isChecked() for b in w.filter_panel.buttons.values()))

    def test_empty_result_recovery_distinguishes_search_from_filters_in_project(self):
        w = self.w
        w.open_project("徒步")
        w.query.setText("营地")
        self.criteria("待验证")
        w.tag("北坡")
        self.hits(self.north)
        self.click(w.latest)
        self.click(w.filter_btn)
        self.hits()
        self.click(w.reset_filters)
        self.assertEqual((w.project, w.query.text()), ("徒步", "营地"))
        self.hits(self.done, self.gear)
        w.query.setText("查无此词")
        w.list_notes()
        self.hits()
        self.click(w.start)
        self.assertEqual((w.project, w.query.text()), ("徒步", ""))
        self.hits(self.done, self.gear, self.river)

    def test_recent_uses_read_revision_order_and_never_records_previews(self):
        w = self.w
        before = list(w.prefs.get("recent", {}))
        w.browse("最近阅读")
        self.assertFalse(w.order.isVisible())
        self.assertEqual([d.record_id for d in w.matches], before[:2] + before[3:])
        self.criteria("待验证")
        self.assertEqual([d.record_id for d in w.matches], [self.todo.record_id, self.north.record_id])
        self.click(w.latest)
        self.hits(self.todo)
        self.click(w.filter_btn)
        self.click(w.reset_filters)
        self.assertEqual(w.mode, "最近阅读")
        self.assertEqual(list(w.prefs.get("recent", {})), before)
        w.forget()
        self.hits()
        self.assertIn("没有阅读记录", w.welcome.text())
        w.history()
        self.assertIn("已关闭", w.welcome.text())

    def test_home_pending_resets_stale_query_and_only_shows_latest(self):
        w = self.w
        w.open_project("徒步")
        self.criteria("多版本")
        w.tag("北坡")
        w.show_home()
        self.app.processEvents()
        pending, = [b for b in w.home.findChildren(QPushButton)
                    if b.isVisible() and b.text().startswith("待验证")]
        self.assertIn("1", pending.text())
        w.query.setText("北线")
        self.click(pending)
        self.assertFalse(w.on_home or w.timer.isActive() or w.query.text() or w.tags)
        self.assertEqual((w.project, w.mode), ("", ""))
        self.assertTrue(w.latest.isChecked())
        self.assertEqual(w.filters, {"待验证"})
        self.hits(self.todo)
        self.criteria()
        self.click(w.latest)
        self.hits(self.north, self.todo)

    def test_kind_union_and_status_intersection_require_a_single_matching_revision(self):
        w = self.w
        header = "---\nformat: ai-record/v1\ntitle: 线路评审\nkind: 讨论\n---\n## 当前结论\n\n"
        old = portable.save(w.shelf, portable.parse(header + "北坡备选"))
        current = portable.save(w.shelf, portable.parse(header + "- [ ] 检查南坡"), old)
        w.refresh(True)
        self.criteria("笔记", "讨论", "多版本", "待验证")
        self.hits(self.north, self.todo, current)
        self.criteria("外部导入")
        self.hits(current)
        w.query.setText("北坡")
        w.list_notes()
        self.hits()
        self.criteria("待验证")
        self.hits(old)
        self.click(w.latest)
        self.hits()

    def test_switch_library_resets_transient_state_even_with_matching_paths(self):
        w = self.w
        second = self.temp / "乙库"
        twin = files11.new(second, second / "巡查", "北线", "无关记录", [])
        self.assertEqual(twin.topic_id, self.north.topic_id)
        w.open_project("徒步")
        self.criteria("多版本")
        self.choose_folder("巡查")
        w.tag("北坡")
        self.click(w.latest)
        w.query.setText("营地")
        w.load(second)
        self.app.processEvents()
        self.assertFalse(w.mode or w.project or w.filters_open or w.query.text() or w.timer.isActive())
        self.assertFalse(w.folder.currentData() or w.filters or w.tags or w.latest.isChecked())
        self.assertFalse(w.extra_tags or w.projects() or w.prefs.get("recent", {}))
        self.hits(twin)
        w.browse("收藏")
        self.hits()
        w.load(self.root)
        w.browse("收藏")
        self.hits(self.todo, self.gear, self.river)
        self.assertIn("徒步", w.projects())

    def test_project_heading_toggles_without_changing_current_document(self):
        w = self.w
        self.click(self.sidebar("徒步"))
        doc = w.pane.doc.record_id
        self.click(self.sidebar("我的专题"))
        self.assertFalse(any(b.isVisible() and "徒步" in b.text()
                             for b in w.rail.findChildren(QPushButton)))
        self.assertEqual(w.pane.doc.record_id, doc)
        self.click(self.sidebar("我的专题"))
        self.assertTrue(self.sidebar("徒步").isEnabled())
        with patch.object(QInputDialog, "getText", return_value=("徒步计划", True)):
            self.click(self.sidebar("新建专题"))
        self.assertEqual(w.project, "徒步计划")
        self.assertEqual(w.projects()[w.project], [])

    def test_many_conditions_and_searchable_tags(self):
        w = self.w
        labels = [f"路线参考资料 {i:02}" for i in range(28)] + ["讨论", "标记 & 归类"]
        w.prefs.set("extra_tags", {self.north.topic_id: labels})
        w.update_tags()
        self.criteria()
        panel = w.filter_panel
        self.assertEqual(len(panel.tag_buttons), 12)
        self.click(panel.more)
        self.assertEqual(len(panel.tag_buttons), len(labels)+1)
        panel.search.setText(" & ")
        self.assertEqual(list(panel.tag_buttons), ["标记 & 归类"])
        self.click(panel.tag_buttons["标记 & 归类"])
        self.hits(self.done)
        panel.search.clear()
        w.tags.update(labels[:9])
        w.tag("讨论")
        self.assertNotIn("讨论", w.filters)
        self.click(panel.done)
        self.assertTrue(w.chips.more.isVisible())
        self.assertLessEqual(w.chips.height(), 56)
        with patch("desk.filters.popup") as menu:
            self.click(w.chips.more)
        entries = menu.call_args.args[1]
        self.assertTrue(entries)
        n = len(w.tags)
        entries[0][1]()
        self.assertEqual(len(w.tags), n-1)
        self.hits(self.done)
        self.click(w.reset_filters)
        self.assertFalse(w.tags)
        self.hits(self.done, self.todo, self.gear, self.river)

    def test_missing_directory_does_not_expand_to_whole_library(self):
        w = self.w
        self.criteria()
        self.choose_folder("巡查")
        self.hits(self.done, self.todo)
        (self.root/"巡查").rename(self.root/"转存")
        w.refresh(True)
        self.assertEqual(w.folder.currentData(),"巡查")
        self.hits()
        self.click(w.filter_panel.clear)
        self.assertEqual(len(w.matches), 4)
        self.assertFalse(w.folder.currentData())

    def test_home_open_filter_click_result_and_escape(self):
        w = self.w
        w.show_home()
        self.criteria("笔记")
        self.assertFalse(w.on_home)
        self.assertTrue(w.middle.isVisible())
        self.click(w.filter_panel.done)
        self.assertTrue(w.pane.isVisible())
        self.criteria()
        index = w.notes.model().index(1, 0)
        QTest.mouseClick(w.notes.viewport(), Qt.LeftButton, pos=w.notes.visualRect(index).center())
        self.assertTrue(w.pane.isVisible())
        self.assertFalse(w.filters_open)
        self.assertEqual(w.filters, {"笔记"})
        w.query.setText("营地")
        w.list_notes()
        QTest.keyClick(w.query, Qt.Key_Escape)
        self.app.processEvents()
        self.assertEqual(w.filters, {"笔记"})

    def test_narrow_filter_pane_keeps_all_buttons_and_long_tag_visible(self):
        w = self.w
        long_tag = "长标签与特殊字符 & " + "专题"*18
        w.prefs.set("extra_tags",{self.north.topic_id:[long_tag]})
        w.update_tags()
        self.criteria("教程", "讨论", "混合", "笔记")
        w.split.setSizes([260,330,392])
        self.app.processEvents()
        panel = w.filter_panel
        self.assertEqual(panel.scroll.horizontalScrollBar().maximum(), 0)
        self.assertTrue(all(b.text().startswith("✓") for b in list(panel.buttons.values())[:4]))
        self.assertTrue(panel.tag_buttons[long_tag].text().endswith("…"))
        self.click(panel.tag_buttons[long_tag])
        self.hits(self.done)
        self.click(panel.done)
        self.assertFalse(w.filters_open)
        self.assertTrue(w.chips.isVisible())

    def test_archive_and_library_menus_keep_import_and_maintenance_actions(self):
        w = self.w
        with patch("desk.window.popup") as popup:
            w.archive_commands()
            archive = dict(filter(None, popup.call_args.args[1]))
            w.library_menu()
            library = dict(filter(None, popup.call_args.args[1]))
        self.assertIn("Codex 手动技能", archive)
        self.assertTrue(any("预览并导入 Markdown" in key for key in archive))
        paste, = [action for key, action in archive.items()
                  if "粘贴 Markdown" in key and "Ctrl+Shift+V" in key.replace(" ", "")]
        with patch.object(w, "import_note") as importer:
            paste()
            importer.assert_called_once_with(paste=True)
        self.assertEqual(len(library), 5)
        for label in ("切换资料库", "打开所在文件夹", "资料库概览", "备份", "更多操作"):
            self.assertTrue(any(label in key for key in library), label)
        more = dict(filter(None, library["更多操作"]))
        self.assertIn("复制资料库路径", more)
        self.assertIn("完整重建索引", more)
        self.assertTrue(any("索引缓存" in key for key in more))
        self.assertTrue(any("刷新" in key for key in more))
        self.assertTrue(self.sidebar("回收站").isEnabled())

    def test_library_menu_keeps_record_actions_in_the_list_and_handles_errors(self):
        w = self.w
        w.browse()
        menu = w.note_menu()
        self.assertIn("批量删除…", [a.text() for a in menu.actions()])
        menu.deleteLater()
        with patch("desk.window.popup") as popup, patch.object(w, "refresh") as refresh:
            w.library_menu()
            library = dict(filter(None, popup.call_args.args[1]))
            more = dict(filter(None, library["更多操作"]))
            self.assertFalse(any("删除" in label or "示例" in label for label in (*library, *more)))
            more["完整重建索引"]()
            refresh.assert_called_once_with(True)
            with patch.object(w, "copy") as copy:
                more["复制资料库路径"]()
                copy.assert_called_once_with(str(self.root))
            with patch.object(w.shelf, "errors", ["bad.md"]):
                w.library_menu()
                self.assertIn("资料库概览与异常", dict(filter(None, popup.call_args.args[1])))

    def test_readonly_sample_library_has_no_write_or_maintenance_items(self):
        w = self.w
        w.examples()
        self.assertTrue(w.demo)
        with patch("desk.window.popup") as popup:
            w.library_menu()
            actions = dict(filter(None, popup.call_args.args[1]))
            self.assertEqual(list(actions), ["返回资料库", "切换资料库    Ctrl + O", "资料库概览"])
            with patch.object(w, "previous", None):
                w.library_menu()
                self.assertEqual(list(dict(filter(None, popup.call_args.args[1]))),
                                 ["打开资料库    Ctrl + O", "资料库概览"])
            actions["返回资料库"]()
        self.assertFalse(w.demo)
        self.assertEqual(w.shelf.root, self.root)
