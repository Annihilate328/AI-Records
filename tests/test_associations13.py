"""Offscreen interaction tests with a temporary copy of the fictional reading plan."""
from importlib.util import find_spec
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import get_ident
from unittest.mock import Mock, patch
import sys
import unittest

if not find_spec("PySide6"):
    raise unittest.SkipTest("Use the desktop environment for Qt")

BASE = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(BASE), str(BASE / "skills/save-discussion/scripts")]
from PySide6.QtCore import QThreadPool, Qt
from PySide6.QtWidgets import QApplication
import associations
from archive import record_header
from check_context import Refused
from desk import files11
from desk.link_dialog import LinkDialog
from desk.theme import palette
from desk.window import Preferences, SAMPLES, Window


class LinkDialogTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
        cls.app.setStyle("Fusion")

    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory())) / "资料库"
        month = self.root / "2026-12"
        month.mkdir(parents=True)
        for src in (SAMPLES / month.name).glob("专注阅读*.md"):
            (month / src.name).write_bytes(src.read_bytes())
        self.w = Window(self.root, Preferences())
        self.w.setAttribute(Qt.WA_DontShowOnScreen)
        self.w.show()
        self.addCleanup(self.w.close)
        self.p = self.w.pane
        self.topic = self.p.doc.topic_id
        self.links = [dict(thread_key=key*64, record_id=d.record_id, version=d.version,
                           date=d.date.isoformat(), title=d.title)
                      for key, d in zip("ab", self.p.chain()[1:])]
        self.api = Mock()
        self.api.list_links.return_value = self.links
        self.enterContext(patch("desk.link_dialog.associations", self.api))

    def menu(self):
        with patch("desk.pane.popup") as popup:
            self.p.more_menu()
        return dict(entry for entry in popup.call_args.args[1] if entry)

    def flush(self, dialog):
        for _ in range(4):
            self.assertTrue(QThreadPool.globalInstance().waitForDone(3000))
            self.app.processEvents()
            if dialog.request is None:
                return
        self.fail("worker did not finish")

    def launch(self):
        self.menu()["对话关联"]()
        dialog = self.w.findChild(LinkDialog)
        self.assertIsNotNone(dialog)
        self.addCleanup(dialog.close)
        self.flush(dialog)
        return dialog

    def test_history_shows_whole_topic_and_only_unlinks_confirmed_row(self):
        self.w.toggle_dark()
        self.p.version(0)
        originals = {doc.path: doc.path.read_bytes() for doc in self.p.chain()}
        d = self.launch()
        self.api.list_links.assert_called_once_with(self.root, self.topic)
        self.assertIn(palette(True).accent, d.items.styleSheet())
        self.assertFalse(d.remove.isEnabled())
        self.assertEqual(d.items.count(), 2)
        row = d.items.item(1).text()
        self.assertIn("b"*12, row)
        self.assertNotIn("b"*64, row)
        self.assertIn("V3", row)
        self.assertIn("2026-12-24", row)
        d.items.setCurrentRow(1)
        with patch("desk.link_dialog.tell", return_value=False) as confirm:
            d.remove.click()
            self.assertIn(row, confirm.call_args.args[2])
            self.assertIn("新建主题", confirm.call_args.args[2])
            self.assertTrue(confirm.call_args.args[3])
        self.api.unlink.assert_not_called()
        self.api.list_links.return_value = self.links[:1]
        with patch("desk.link_dialog.tell", return_value=True):
            d.remove.click()
            self.assertFalse(d.remove.isEnabled())
            self.assertFalse(d.refresh.isEnabled())
            d.reject()
            self.assertTrue(d.isVisible())
            self.flush(d)
        self.api.unlink.assert_called_once_with(self.root, self.topic, "b"*64, self.links[1]["record_id"])
        self.assertEqual(d.items.count(), 1)
        self.assertFalse(d.remove.isEnabled())
        self.assertEqual(self.p.doc.version, 1)
        self.assertEqual(originals, {path: path.read_bytes() for path in originals})

    def test_real_unlink_persists_after_refresh_without_changing_markdown(self):
        ident = "d"*32
        path = self.root / "2026-12" / f"临时资料-{ident}.md"
        header = record_header(record_id=ident, title="临时资料", kind="讨论", tags=[],
                               date="2026-12-25T14:02:03+11:00", scope="本次讨论", source="Codex",
                               source_thread="c"*64, source_checkpoint="e"*64)
        original = "\n".join(header + ["", "> **范围检查 · 未发现明显缺口**", "", "## 当前结论", "示例"]).encode()
        path.write_bytes(original)
        self.w.refresh()
        self.w.locate(self.w.shelf.docs[ident])
        self.api.list_links.side_effect = associations.list_links
        self.api.unlink.side_effect = associations.unlink
        d = self.launch()
        self.assertEqual(d.items.count(), 1)
        d.items.setCurrentRow(0)
        with patch("desk.link_dialog.tell", return_value=True):
            d.remove.click()
            self.flush(d)
        self.assertIn("已解除关联", d.state.text())
        self.assertEqual(d.items.count(), 0)
        self.w.refresh()
        self.assertEqual(associations.list_links(self.root, ident), [])
        self.assertEqual(path.read_bytes(), original)
        self.assertEqual(self.w.shelf.errors, [])

    def test_unavailable_for_sample_local_or_broken_chain(self):
        old_action = self.menu()["对话关联"]
        self.p.chain()[1].path.unlink()
        self.w.refresh()
        self.assertIn(self.topic, self.w.shelf.broken)
        self.assertNotIn("对话关联", self.menu())
        old_action()
        note = files11.new(self.root, self.root, "独立笔记", "虚构内容", [])
        self.w.refresh()
        self.w.locate(note)
        self.assertNotIn("对话关联", self.menu())
        self.w.load(SAMPLES, True)
        self.assertNotIn("对话关联", self.menu())
        old_action()
        self.api.list_links.assert_not_called()
        self.api.unlink.assert_not_called()

    def test_read_error_and_empty_legacy_topic_are_distinct(self):
        self.api.list_links.side_effect = Refused("private detail")
        d = self.launch()
        self.assertIn("无法核对", d.state.text())
        self.assertNotIn("private", d.state.text())
        self.assertFalse(d.remove.isEnabled())
        threads = []
        self.api.list_links.side_effect = lambda *_: threads.append(get_ident()) or []
        d.refresh.click()
        self.flush(d)
        self.assertNotEqual(threads, [get_ident()])
        self.assertIn("暂无", d.state.text())
        self.assertFalse(d.remove.isEnabled())
        self.api.unlink.assert_not_called()

    def test_rejected_unlink_clears_stale_selection(self):
        d = self.launch()
        self.api.unlink.side_effect = ValueError("private detail")
        d.items.setCurrentRow(0)
        with patch("desk.link_dialog.tell", return_value=True):
            d.remove.click()
            self.flush(d)
        self.assertIn("刷新", d.state.text())
        self.assertNotIn("private", d.state.text())
        self.assertEqual(d.items.count(), 0)
        self.assertFalse(d.remove.isEnabled())
        d.refresh.click()
        self.flush(d)
        self.assertEqual(d.items.count(), 2)
        self.assertFalse(d.remove.isEnabled())

    def test_refresh_after_unlink_fails_without_inviting_another_write(self):
        d = self.launch()
        d.items.setCurrentRow(0)
        self.api.list_links.side_effect = OSError("private detail")
        with patch("desk.link_dialog.tell", return_value=True):
            d.remove.click()
            self.flush(d)
        self.api.unlink.assert_called_once()
        self.assertIn("已解除关联", d.state.text())
        self.assertIn("未能更新列表", d.state.text())
        self.assertNotIn("private", d.state.text())
        self.assertFalse(d.remove.isEnabled())
