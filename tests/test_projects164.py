"""Project membership, batch organization and isolated desktop preferences."""
from importlib.util import find_spec
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

if not find_spec("PySide6"):
    raise unittest.SkipTest("Use the desktop runtime")

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT/"skills/save-discussion/scripts")]
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QInputDialog
from desk import files11, trash
from desk.organize import Organizer
from desk.window import Preferences, Window


class ProjectTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.temp = Path(self.enterContext(TemporaryDirectory()))
        self.root = self.temp/"旧库"
        self.settings = self.temp/"偏好"
        a = files11.new(self.root, self.root/"本地", "野餐", "准备餐具", ["周末"])
        self.first = a
        self.latest = files11.revise(self.root, a, "准备餐具和遮阳伞", "补充物品")
        self.other = files11.new(self.root, self.root, "游泳", "毛巾", [])
        self.originals = self.snapshot()
        self.w = None
        self.addCleanup(self.close_window)
        self.open_window()

    def snapshot(self):
        return {p.relative_to(self.root): p.read_bytes() for p in self.root.rglob("*.md")}

    def close_window(self):
        if self.w:
            self.w.close()
            self.w = None

    def open_window(self, startup=False):
        self.close_window()
        self.w = Window(self.root, Preferences(self.settings), startup=startup)
        self.w.setAttribute(Qt.WA_DontShowOnScreen)
        self.w.resize(980, 590)
        self.w.show()
        self.app.processEvents()

    def create(self, name):
        with patch.object(QInputDialog, "getText", return_value=(name, True)):
            self.w.create_project()

    def select_all(self, dialog):
        for i in range(dialog.items.count()):
            dialog.items.item(i).setCheckState(Qt.Checked)
        self.assertTrue(dialog.apply_button.isEnabled())

    def test_home_create_empty_and_discover_actions(self):
        w = self.w
        w.show_home()
        self.create("出游")
        self.assertFalse(w.on_home)
        self.assertEqual(w.project, "出游")
        self.assertEqual(w.projects(), {"出游": []})
        self.assertFalse(w.matches)
        self.assertTrue(w.project_bar.isVisible())
        self.assertTrue(w.add_members.isEnabled())
        self.assertTrue(w.start.isVisible())
        with patch.object(Organizer, "exec", return_value=0) as opened:
            w.start.click()
            w.add_members.click()
            self.assertEqual(opened.call_count, 2)
        self.assertFalse(w.projects()["出游"])
        w.filter()
        self.assertFalse(w.project_bar.isVisible())
        self.assertEqual(len(w.matches), 2)
        self.assertEqual(self.snapshot(), self.originals)

    def test_sidebar_creation_never_silently_adds_the_open_note(self):
        self.w.locate(self.other)
        self.create("空专题")
        self.assertEqual(self.w.projects(), {"空专题": []})
        self.assertEqual(self.w.project, "空专题")
        self.w.filter()
        self.w.locate(self.first)
        with patch.object(QInputDialog, "getText", return_value=("新建并加入", True)):
            self.w.add_project()
        self.assertEqual(self.w.projects()["新建并加入"], [self.first.topic_id])
        self.w.filter(project="新建并加入")
        self.assertEqual(self.w.pane.doc.record_id, self.latest.record_id)
        self.w.project_toggle("新建并加入")
        self.assertEqual(self.w.projects()["新建并加入"], [])
        self.assertFalse(self.w.matches)
        self.assertEqual(self.snapshot(), self.originals)

    def test_legacy_group_rename_restart_and_delete_only_the_group(self):
        w = self.w
        ids = [self.first.topic_id, self.other.topic_id]
        w.prefs.set("projects", {"出游": ids, "运动": [self.other.topic_id]})
        w.prefs.set("starred", [self.first.topic_id])
        w.filter(project="出游")
        with patch.object(QInputDialog, "getText", return_value=("运动", True)), \
                patch("desk.window.tell"):
            w.rename_project("出游")
        self.assertEqual(w.projects(), {"出游": ids, "运动": [self.other.topic_id]})
        with patch.object(QInputDialog, "getText", return_value=("假期", True)):
            w.rename_project("出游")
        self.assertEqual(w.project, "假期")
        self.open_window(startup=True)
        w = self.w
        self.assertEqual(w.projects(), {"假期": ids, "运动": [self.other.topic_id]})
        w.filter(project="假期")
        with patch("desk.window.tell", return_value=False):
            w.remove_project("假期")
        self.assertEqual(w.projects()["假期"], ids)
        with patch("desk.window.tell", return_value=True):
            w.remove_project("假期")
        self.assertEqual(w.projects(), {"运动": [self.other.topic_id]})
        self.assertEqual(w.prefs.get("starred", []), [self.first.topic_id])
        self.assertFalse(trash.batches(self.root))
        self.assertEqual(self.snapshot(), self.originals)

    def test_member_picker_uses_whole_library_and_tracks_versions_once(self):
        w = self.w
        self.create("假期")
        add = Organizer(w, "add", "假期")
        self.assertEqual(add.items.count(), 2)
        self.assertFalse(add.apply_button.isEnabled())
        add.query.setText("野餐")
        QTest.qWait(250)
        hits = [add.items.item(i) for i in range(add.items.count()) if not add.items.item(i).isHidden()]
        self.assertEqual(len(hits), 1)
        hits[0].setCheckState(Qt.Checked)
        add.apply_button.click()
        self.assertEqual(w.projects()["假期"], [self.first.topic_id])
        self.assertEqual([d.record_id for d in w.matches], [self.latest.record_id])
        self.assertTrue(w.remove_members.isEnabled())
        with patch.object(Organizer, "exec", return_value=0) as opened:
            w.remove_members.click()
            opened.assert_called_once()
        rest = Organizer(w, "add", "假期")
        self.assertEqual(rest.items.count(), 1)
        self.select_all(rest)
        rest.reject()
        self.assertEqual(w.projects()["假期"], [self.first.topic_id])
        remove = Organizer(w, "remove", "假期")
        self.assertEqual(remove.items.count(), 1)
        self.select_all(remove)
        remove.apply_button.click()
        self.assertEqual(w.projects()["假期"], [])
        self.assertFalse(w.matches)
        self.assertFalse(trash.batches(self.root))
        self.assertEqual(self.snapshot(), self.originals)

    def test_batch_favorite_is_idempotent_and_survives_reopening(self):
        w = self.w
        w.prefs.set("starred", [self.first.topic_id])
        for _ in range(2):
            dialog = Organizer(w, "batch")
            index = dialog.operation.findData("star")
            self.assertGreaterEqual(index, 0)
            dialog.operation.setCurrentIndex(index)
            self.select_all(dialog)
            dialog.apply_button.click()
        self.open_window()
        self.w.filter("收藏")
        self.assertCountEqual(self.w.prefs.get("starred", []), [self.first.topic_id, self.other.topic_id])
        self.assertEqual(len(self.w.matches), 2)
        self.assertEqual(self.snapshot(), self.originals)

    def test_restore_rejoins_renamed_group_with_original_versions(self):
        w = self.w
        w.prefs.set("projects", {"草稿": [self.first.topic_id]})
        w.filter(project="草稿")
        key = trash.recycle(self.root, [self.first, self.latest])
        w.refresh(True)
        self.assertFalse(w.matches)
        with patch.object(QInputDialog, "getText", return_value=("行程", True)):
            w.rename_project("草稿")
        trash.finish(self.root, key, trash.read_batch(self.root, key))
        w.refresh(True)
        self.assertEqual(w.project, "行程")
        self.assertEqual([d.record_id for d in w.matches], [self.latest.record_id])
        self.assertEqual(self.snapshot(), self.originals)

    def test_stale_picker_cannot_modify_another_library(self):
        w = self.w
        self.create("同名")
        add = Organizer(w, "add", "同名")
        self.select_all(add)
        second = self.temp/"第二个库"
        files11.new(second, second, "游泳", "泳镜", [])
        w.load(second)
        self.create("同名")
        with patch("desk.organize.tell", create=True):
            add.apply_button.click()
        self.assertEqual(w.projects(), {"同名": []})
        w.load(self.root)
        self.assertEqual(w.projects(), {"同名": []})
        self.assertEqual(self.snapshot(), self.originals)

    def test_text_click_and_record_form(self):
        from desk.organize import RecordForm
        w = self.w
        w.filter()
        w.locate(self.first)
        self.w.prefs.set("projects", {"运动":[], "书单":[self.first.topic_id]})
        dialog = RecordForm(w,w.pane.doc)
        dialog.setAttribute(Qt.WA_DontShowOnScreen)
        dialog.show()
        self.app.processEvents()
        for i in [0,1]:
            QTest.mouseClick(dialog.items.viewport(),Qt.LeftButton,
                             pos=dialog.items.visualItemRect(dialog.items.item(i)).center())
        self.assertEqual(dialog.items.item(0).checkState(),Qt.Checked)
        self.assertEqual(dialog.items.item(1).checkState(),Qt.Unchecked)
        dialog.new_name.setText("亲子")
        dialog.favorite.setChecked(True)
        dialog.tags.setText("推荐，户外")
        dialog.apply_button.click()
        key = self.first.topic_id
        self.assertEqual(w.projects(),{"运动":[key],"书单":[],"亲子":[key]})
        self.assertEqual(w.extra_tags[key],["推荐","户外"])
        self.assertEqual(w.prefs.get("starred",[]),[key])
        self.assertIn("亲子",w.pane.memberships.text())
        self.assertEqual(self.snapshot(),self.originals)

    def test_batch_organize_search_and_new_group(self):
        w = self.w
        d = Organizer(w,"batch")
        d.query.setText("野餐")
        d.select_all.click()
        d.query.setText("游泳")
        self.assertIn("筛选外 1 条",d.summary.text())
        self.assertFalse(d.apply_button.isEnabled())
        d.value.setText("出游")
        d.apply_button.click()
        self.assertEqual(w.projects(),{"出游":[self.first.topic_id]})
        for action in ["tag","untag","add","remove","star","unstar"]:
            d = Organizer(w,"batch")
            d.operation.setCurrentIndex(d.operation.findData(action))
            d.select_all.click()
            if action in ("tag","untag"):
                d.value.setText("户外")
            self.assertTrue(d.apply_button.isEnabled())
            d.apply_button.click()
            if action in ("tag","untag"):
                self.assertEqual(len(w.shelf.search("户外",extra_tags=w.extra_tags)),2 if action=="tag" else 0)
            elif action in ("add","remove"):
                self.assertEqual(len(w.projects()["出游"]),2 if action=="add" else 0)
            else:
                self.assertEqual(len(w.prefs.get("starred",[])),2 if action=="star" else 0)
        self.assertEqual(self.snapshot(),self.originals)

    def test_cancel_or_stale_edits_never_partially_apply(self):
        from desk.organize import RecordForm
        w = self.w
        for change in ["cancel","conflict","stale"]:
            d = RecordForm(w,w.pane.doc)
            d.favorite.setChecked(True)
            d.new_name.setText("阅读")
            d.tags.setText("清单")
            if change=="cancel":
                d.reject()
            else:
                if change=="conflict":
                    w.prefs.set("projects",{"出行":[]})
                else:
                    w.pane.doc.path.write_text("另一个编辑器的改动",encoding="utf8")
                with patch("desk.organize.tell") as msg:
                    d.apply_button.click()
                    msg.assert_called_once()
                d.reject()
            self.assertNotIn("阅读",w.projects())
            self.assertFalse(w.prefs.get("starred",[]))
            self.assertFalse(w.prefs.get("extra_tags",{}))

    def test_project_actions_and_search_reset(self):
        from PySide6.QtWidgets import QPushButton
        w = self.w
        self.create("阅读 & 写作")
        w.add_members.setFocus()
        with patch("desk.window.popup") as menu:
            w.project_actions.click()
            actions = dict(e for e in menu.call_args.args[1] if e)
            self.assertIn("重命名专题…",actions)
            self.assertIn("删除专题…",actions)
            button = next(x for x in w.rail.findChildren(QPushButton) if x.accessibleName()=="管理专题 阅读 & 写作")
            button.click()
            self.assertEqual(menu.call_count,2)
        w.prefs.set("projects",{"阅读 & 写作":[self.first.topic_id]})
        w.query.setText("查无此词")
        w.list_notes()
        self.assertEqual(w.start.text(),"查看整个专题")
        w.start.click()
        self.assertEqual(w.project,"阅读 & 写作")
        self.assertEqual(len(w.matches),1)
        next(a for a in w.note_menu().actions() if a.text()=="移出当前专题").trigger()
        self.assertFalse(w.matches)
        self.assertTrue(self.first.path.exists())

    def test_second_window_deletes_or_changes_group(self):
        w = self.w
        key = self.first.topic_id
        w.prefs.set("projects",{"周末":[key]})
        w.open_project("周末")
        other = Preferences(self.settings)
        self.addCleanup(other.close)
        other.bind(self.root)
        remove = next(a for a in w.note_menu().actions() if a.text()=="移出当前专题")
        other.set("projects",{"周末":[]})
        remove.trigger()
        self.assertEqual(w.projects(),{"周末":[]})
        other.set("projects",{"假日":[key]})
        w.refresh(True)
        self.assertFalse(w.matches)
        self.assertFalse(w.pane.doc)
        self.assertFalse(w.project_bar.isVisible())
        self.assertIn("改名",w.welcome.text())
        self.assertEqual(w.projects(),{"假日":[key]})
        self.assertEqual(self.snapshot(),self.originals)

    def test_fresh_tags_and_stale_reading_menu(self):
        from desk.organize import RecordForm
        w = self.w
        w.locate(self.first)
        w.prefs.set("projects",{"计划":[]})
        w.prefs.set("extra_tags",{self.first.topic_id:["其他窗口"]})
        form = RecordForm(w,w.pane.doc)
        self.assertEqual(form.tags.text(),"其他窗口")
        form.reject()
        with patch("desk.pane.popup") as menu:
            w.pane.more_menu()
        add = dict(e for e in menu.call_args.args[1] if e)["专题"][1][1]
        w.locate(self.other)
        add()
        self.assertFalse(w.projects()["计划"])

    def test_first_import_into_empty_project(self):
        w = self.w
        root = self.temp/"空白资料库"
        w.load(root)
        self.create("秋游")
        self.assertEqual(w.start.text(),"导入并加入专题")
        with patch("desk.window.Importer") as importer:
            dialog = importer.return_value
            dialog.saved = files11.new(root,root,"枫叶","郊游",[])
            dialog.exec.return_value = 1
            dialog.copies = []
            w.start.click()
        self.assertEqual(w.project,"秋游")
        self.assertEqual(w.projects()["秋游"],[dialog.saved.topic_id])
        self.assertEqual(w.pane.doc.topic_id,dialog.saved.topic_id)

    def test_quick_tags_read_fresh_preferences_and_preserve_concurrent_edits(self):
        w = self.w
        w.locate(self.first)
        key = self.first.topic_id
        other = Preferences(self.settings)
        self.addCleanup(other.close)
        other.bind(self.root)
        other.set("extra_tags", {key: ["刚保存"]})
        newer = {key: ["刚保存"], self.other.topic_id: ["另一窗口"]}

        def changed(*_args, **_kwargs):
            other.set("extra_tags", newer)
            return "覆盖", True

        action = next(a for a in w.note_menu().actions() if a.text() == "管理标签…")
        with patch.object(QInputDialog, "getText", side_effect=changed) as prompt:
            action.trigger()
        self.assertEqual(prompt.call_args.kwargs["text"], "刚保存")
        self.assertEqual(w.prefs.get("extra_tags", {}), newer)
        self.assertIn("标签已变化", w.statusBar().currentMessage())
        self.assertEqual(self.snapshot(), self.originals)
