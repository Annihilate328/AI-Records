"""Synthetic libraries only. Exercise both Qt entry points and disk behavior."""
from pathlib import Path
import json
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT/"skills/save-discussion/scripts")]
import test_restore14
from PySide6.QtCore import QTimer, Qt
from PySide6.QtWidgets import QApplication, QListWidget, QPushButton
from desk import files11, trash, trash_ui
from desk.window import Window, Preferences
from associations import list_links


class TrashTests(unittest.TestCase):
    archive = test_restore14.RestoreTests.archive

    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))/"隔离 库"
        self.a = files11.new(self.root, self.root/"子目录", "午餐", "野餐", [])
        self.b = files11.revise(self.root, self.a, "海边", "地点")
        self.c = files11.revise(self.root, self.b, "三明治", "菜单")
        self.other = files11.new(self.root, self.root, "其他", "科学", [])
        self.originals = {d.path:d.path.read_bytes() for d in [self.a,self.b,self.c,self.other]}

    def check_originals(self):
        self.assertEqual({p:p.read_bytes() for p in self.originals},self.originals)

    def test_suffix_and_continue(self):
        with self.assertRaises(ValueError):
            trash.recycle(self.root,[self.b])
        key = trash.recycle(self.root,[self.b,self.c])
        self.assertEqual(set(files11.scan(self.root)[0]),{self.a.path,self.other.path})
        trash.finish(self.root,key,trash.read_batch(self.root,key))
        self.check_originals()
        self.assertEqual(files11.revise(self.root,self.c,"继续","说明").version,4)

    def test_managed_links(self):
        one = self.archive("## 当前结论\n第一版",linked=True)
        two = self.archive("## 当前结论\n第二版",one)
        links = list_links(self.root,one.topic_id)
        self.assertTrue(links)
        key = trash.recycle(self.root,[one,two])
        self.assertFalse(one.path.exists())
        trash.finish(self.root,key,trash.read_batch(self.root,key))
        self.assertEqual(list_links(self.root,one.topic_id),links)

    def test_restore_conflict_no_overwrite(self):
        key = trash.recycle(self.root,[self.c,self.other])
        batch = trash.read_batch(self.root,key)
        self.other.path.write_text("新内容","utf8")
        with self.assertRaises(ValueError):
            trash.finish(self.root,key,batch)
        self.assertFalse(self.c.path.exists())
        self.assertEqual(self.other.path.read_text("utf8"),"新内容")
        trash.finish(self.root,key,batch,True)
        self.assertFalse(trash.batches(self.root))
        self.assertEqual(self.other.path.read_text("utf8"),"新内容")

    def test_rollback(self):
        move = trash.move
        def fail(src,dst):
            if src==self.other.path:
                raise PermissionError
            move(src,dst)
        with patch.object(trash,"move",fail), self.assertRaises(PermissionError):
            trash.recycle(self.root,[self.c,self.other])
        self.assertFalse(trash.batches(self.root))
        self.check_originals()

    def test_wrong_restore_order(self):
        k1 = trash.recycle(self.root,[self.c])
        k2 = trash.recycle(self.root,[self.b])
        with self.assertRaises(ValueError):
            trash.finish(self.root,k1,trash.read_batch(self.root,k1))
        self.assertFalse(self.c.path.exists())
        with self.assertRaises(ValueError):
            trash.finish(self.root,k2,trash.read_batch(self.root,k2),True)
        for key in (k2,k1):
            trash.finish(self.root,key,trash.read_batch(self.root,key))
        self.check_originals()

    def test_rollback_restores_other_originals_even_when_one_path_is_occupied(self):
        move = trash.move

        def conflict(src, dst):
            if src == self.a.path:
                self.b.path.write_bytes(b"replacement")
                raise PermissionError
            move(src, dst)

        with patch.object(trash, "move", conflict), self.assertRaises(ValueError):
            trash.recycle(self.root, [self.c, self.b, self.a])
        key, = trash.batches(self.root)
        folder = self.root/trash.BIN/key
        self.assertTrue((folder/trash.META).exists())
        self.assertEqual((folder/"1.bin").read_bytes(), self.originals[self.b.path])
        self.assertEqual(self.b.path.read_bytes(), b"replacement")
        self.assertEqual(self.c.path.read_bytes(), self.originals[self.c.path])
        self.assertEqual(self.a.path.read_bytes(), self.originals[self.a.path])

    def test_tampered(self):
        key = trash.recycle(self.root,[self.c])
        batch = trash.read_batch(self.root,key)
        folder = self.root/trash.BIN/key
        (folder/"0.bin").write_bytes(b"changed")
        for purge in (True,False):
            with self.assertRaises(ValueError):
                trash.finish(self.root,key,batch,purge)
        batch["files"][0]["path"]="../escape.md"
        (folder/trash.META).write_text(json.dumps(batch),"utf8")
        with self.assertRaises(ValueError):
            trash.read_batch(self.root,key)

    def test_manifest_write_failure_leaves_no_phantom_batch(self):
        with patch("desk.trash.os.fsync", side_effect=OSError), self.assertRaises(OSError):
            trash.recycle(self.root, [self.c])
        self.check_originals()
        self.assertEqual(trash.batches(self.root), [])

    def test_missing_parent_in_later_batch_blocks_permanent_deletion(self):
        child = trash.recycle(self.root, [self.c])
        parent = trash.recycle(self.root, [self.b])
        metadata = self.root/trash.BIN/child/trash.META
        partial = trash.read_batch(self.root, child)
        del partial["files"][0]["parent"]
        metadata.write_text(json.dumps(partial), encoding="utf8")
        with self.assertRaises(ValueError):
            trash.finish(self.root, parent, trash.read_batch(self.root, parent), purge=True)
        for key, doc in ((parent, self.b), (child, self.c)):
            self.assertEqual((self.root/trash.BIN/key/"0.bin").read_bytes(), self.originals[doc.path])
        for key in (parent, child):
            trash.finish(self.root, key, trash.read_batch(self.root, key))
        self.check_originals()

    def test_stale(self):
        self.other.path.write_text("外部更新","utf8")
        with self.assertRaises(ValueError):
            trash.recycle(self.root,[self.other])
        self.assertFalse(trash.batches(self.root))

    def test_ui(self):
        app = QApplication.instance() or QApplication([])
        w = Window(self.root,Preferences())
        self.addCleanup(w.close)
        w.prefs.set("starred",[self.a.topic_id])
        w.prefs.set("projects",{"出行":[self.a.topic_id]})
        w.filter("收藏")
        self.assertEqual(w.pane.doc.record_id,self.c.record_id)
        menu = w.note_menu()
        latest = next(a for a in menu.actions() if "仅移走" in a.text())
        with patch.object(trash_ui,"tell",return_value=False):
            latest.trigger()
        self.check_originals()
        self.enterContext(patch.object(trash_ui,"tell",return_value=True))
        latest.trigger()
        self.assertEqual(w.pane.doc.record_id,self.b.record_id)
        self.assertFalse(w.shelf.search("三明治"))
        def drive(button,select=False):
            dialog = app.activeModalWidget()
            try:
                items = dialog.findChild(QListWidget)
                if select:
                    for i in range(items.count()):
                        items.item(i).setCheckState(Qt.Checked)
                next(b for b in dialog.findChildren(QPushButton) if button in b.text()).click()
            finally:
                dialog.close()
        QTimer.singleShot(0,lambda:drive("恢复到原位置"))
        trash_ui.manage(w)
        self.assertTrue(w.shelf.search("三明治"))
        w.filter()
        QTimer.singleShot(0,lambda:drive("移入回收站",True))
        trash_ui.batch(w)
        self.assertFalse(w.shelf.docs)
        QTimer.singleShot(0,lambda:drive("恢复到原位置"))
        trash_ui.manage(w)
        self.check_originals()
        w.filter("", "出行")
        self.assertEqual(w.pane.doc.record_id,self.c.record_id)
        with patch("desk.pane.popup") as popup:
            w.pane.more_menu()
            next(e[1] for e in popup.call_args.args[1] if e and "整个主题" in e[0])()
        self.assertFalse(w.matches)
        QTimer.singleShot(0,lambda:drive("彻底删除"))
        trash_ui.manage(w)
        self.assertFalse(trash.batches(self.root))
        self.assertTrue(self.other.path.exists())
        self.assertFalse(w.projects()["出行"])
        self.assertFalse(w.prefs.get("starred",[]))
