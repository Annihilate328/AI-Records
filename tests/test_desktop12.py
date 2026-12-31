"""Exercise actual Qt import controls and cross-format storage using only fictional files."""
from importlib.util import find_spec
from pathlib import Path
from tempfile import TemporaryDirectory
import sys
import unittest
from unittest.mock import patch

if not find_spec("PySide6"):
    raise unittest.SkipTest("Run with the Qt build environment")

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT/"skills/save-discussion/scripts")]
from PySide6.QtCore import QMimeData, QUrl, Qt, QPointF
from PySide6.QtGui import QDropEvent, QDragEnterEvent
from PySide6.QtWidgets import QApplication
from check_context import Refused
from library import MAX_BYTES, load
from desk import exports, formatting, portable
from desk.importer import Importer, dropped_file, prompt
from desk.preferences import Preferences
from desk.window import Window, SAMPLES
from desk.widgets import ASSETS

SAMPLE = (ASSETS/"example.md").read_text(encoding="utf8")


class ImportTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.folder = Path(self.enterContext(TemporaryDirectory()))
        self.root = self.folder/"资料"
        self.w = Window(self.root, Preferences())
        self.w.setAttribute(Qt.WA_DontShowOnScreen)
        self.w.show()
        self.addCleanup(self.w.close)
        self.s = self.w.shelf

    def test_prompt_and_paste_are_explicit(self):
        with patch("desk.importer.QApplication") as qt:
            dialog = Importer(self.w)
            qt.clipboard.assert_not_called()
            cb = qt.clipboard.return_value
            dialog.copy_prompt()
            cb.setText.assert_called_once_with(prompt())
            self.assertIn("ai-record/v1", prompt())
            cb.text.return_value = SAMPLE
            dialog.paste()
            self.assertTrue(dialog.confirm.isEnabled())
            self.assertIn("20 分钟", dialog.preview.toPlainText())
            self.assertFalse(self.root.exists())
            dialog.reject()
            self.assertFalse(self.root.exists())

    def test_drop_dialog_and_demo_guard(self):
        path = self.folder/"阅读.md"
        path.write_text(SAMPLE,encoding="utf-8")
        mime = QMimeData()
        mime.setUrls([QUrl.fromLocalFile(str(path))])
        args = Qt.CopyAction, mime, Qt.LeftButton, Qt.NoModifier
        dialog = Importer(self.w)
        dialog.show()
        enter = QDragEnterEvent(QPointF(5.25,5.5), *args)
        self.assertEqual(enter.position(),QPointF(5.25,5.5))
        dialog.dragEnterEvent(enter)
        self.assertTrue(enter.isAccepted())
        dialog.dropEvent(QDropEvent(QPointF(5,5), *args))
        self.assertEqual(dialog.draft.title,"通勤阅读计划")
        dialog.save()
        self.assertEqual(dialog.saved.coverage,"unknown")
        self.assertEqual(path.read_text(encoding="utf-8"), SAMPLE)
        with patch.object(self.w,"import_note") as launch:
            self.w.dropEvent(QDropEvent(QPointF(5,5), *args))
            self.app.processEvents()
            launch.assert_called_once_with(path)
        self.w.load(SAMPLES,True)
        self.assertFalse(self.w.acceptDrops())
        self.assertTrue(self.w.commands.isHidden())
        self.assertTrue(self.w.trash_btn.isHidden())
        mime.setUrls([QUrl("https://example.invalid/file.md")])
        self.assertIsNone(dropped_file(mime))
        mime.setUrls([QUrl.fromLocalFile(str(path))]*2)
        self.assertIsNone(dropped_file(mime))

    def test_duplicate_after_reload_and_filename_independence(self):
        a = portable.save(self.s, portable.parse(SAMPLE))
        self.w.load(self.root)
        dialog = Importer(self.w)
        dialog.populate("\ufeff"+SAMPLE.replace("\n","\r\n").rstrip())
        self.assertEqual(dialog.confirm.text(),"打开已有记录")
        dialog.save()
        self.assertEqual(dialog.saved.record_id,a.record_id)
        self.assertEqual(len(list(self.root.rglob("*.md"))),1)
        self.assertEqual(load(a.record_id,a.path),a)
        self.assertEqual(len(portable.duplicates(self.w.shelf,portable.parse(a.markdown)).copies),1)

    def test_cancel_receiver_preview_finishes_receipt_without_saving(self):
        from test_transfer16 import packet
        w, receiver = self.w, self.w.receiver
        w.prefs.set("ar_explained", True)

        def cancel():
            self.assertEqual(receiver.receipt[2], "等待确认")
            return 0

        with (patch.object(QApplication, "clipboard"),
              patch("desk.receiver.QSystemTrayIcon.isSystemTrayAvailable", return_value=False),
              patch.object(receiver, "show"), patch.object(Importer, "exec", side_effect=cancel) as preview):
            receiver.arm()
            receiver.receive(packet(receiver.key, "preview"))
            preview.assert_called_once()
        self.assertIsNone(receiver.key)
        self.assertEqual(receiver.receipt[2:4], ("未保存", "已取消导入。"))
        self.assertFalse(list(self.root.rglob("*.md")))

    def test_copy_uses_markdown_line_boundaries(self):
        body = "前言\u2028补充\r\n## 当前结论\r\n甲\u2028乙\r\n## 讨论历程\r\n保留在原文。"
        reader = formatting.Markdown(self.root, self.root)
        reader.render(body)
        self.assertEqual(reader.sections[0][1], "## 当前结论\r\n甲\u2028乙")
        draft = portable.parse(SAMPLE)
        doc = portable.save(self.s, draft)
        doc.body = body
        result = formatting.selection_text(doc, "成果")
        self.assertIn("甲\u2028乙", result)
        self.assertNotIn("保留在原文", result)
        reader = formatting.Markdown(self.root, self.root)
        html = reader.render("# 当前结论\n不能隐藏正文")
        self.assertIn("不能隐藏正文", formatting.record_html(html, reader.sections, "混合", False))

    def test_overlapping_titles_default_separate_and_choose_revision(self):
        d = portable.save(self.s, portable.parse(SAMPLE))
        before = d.path.read_bytes()
        self.s.refresh()
        other = Importer(self.w)
        other.populate(SAMPLE.replace("20 分钟","18 分钟"))
        self.assertEqual(other.relation.count(),2)
        self.assertIsNone(other.relation.currentData())
        self.assertFalse(other.confirm.isEnabled())
        other.independent.click()
        other.save()
        self.assertNotEqual(other.saved.topic_id,d.topic_id)
        self.s.refresh()
        revision = Importer(self.w)
        revision.populate(SAMPLE.replace("20 分钟","24 分钟"))
        self.assertEqual(revision.relation.count(),3)
        for i in [1,2]:
            if revision.relation.itemData(i).record_id==d.record_id:
                revision.relation.setCurrentIndex(i)
        self.assertEqual(revision.confirm.text(),"保存新版本")
        revision.save()
        self.assertEqual(revision.saved.parent_id,d.record_id)
        self.assertEqual(before,d.path.read_bytes())
        self.w.load(self.root)
        self.w.locate(revision.saved)
        p = self.w.pane
        self.assertIn("未核验",p.warning.text())
        p.tabs.setCurrentIndex(2)
        self.assertIn("24 分钟",p.view.toPlainText())
        self.assertNotIn("未发现明显缺口",p.view.toPlainText())

    def test_stale_parent_and_no_implicit_retarget(self):
        d = portable.save(self.s,portable.parse(SAMPLE))
        incoming = portable.parse(SAMPLE+"修改\n")
        portable.save(self.s, portable.parse(SAMPLE+"其他版本\n"),d)
        with self.assertRaisesRegex(ValueError,"已变化"):
            portable.save(self.s,incoming,d)
        self.assertEqual(len(list(self.root.rglob("*.md"))),2)

    def test_spoofed_fields_extra_sections_and_inert_files(self):
        fake = "record_id: bogus\ntopic_id: abc\npath: ../out.md\ncoverage: no_obvious_gap\n"
        content = SAMPLE.replace("title:",fake+"title:")+"\n## 附录\n\n![图片](test.png)\n"
        data = portable.parse(content)
        self.assertIn("忽略",data.notice)
        d = portable.save(self.s,data)
        self.assertNotIn("bogus",d.markdown)
        self.assertEqual(d.scope,"外部导入")
        self.assertTrue(d.path.is_relative_to(self.root))
        self.assertEqual(d.coverage,"unknown")
        self.assertNotIn("../out",d.markdown)
        self.w.load(self.root)
        self.assertIn("附录",self.w.pane.view.toPlainText())
        self.assertFalse(self.w.pane.view.paths)
        self.assertEqual(self.w.shelf.search(mode="外部导入")[0].record_id,d.record_id)

    def test_loose_standard_note_and_copy_modes(self):
        self.root.mkdir()
        file = self.root/"随便改名.md"
        file.write_bytes(SAMPLE.replace("\n","\r\n").encode("utf8"))
        self.w.refresh()
        p = self.w.pane
        self.assertTrue(p.doc.portable)
        self.assertEqual(p.tabs.tabText(1),"决策历程")
        self.assertIn("未核验",p.warning.text())
        p.tabs.setCurrentIndex(1)
        self.assertIn("45 分钟",p.view.toPlainText())
        self.assertIn("用户希望",p.view.toPlainText())
        self.assertNotIn("45 分钟",formatting.selection_text(p.doc,"成果"))
        self.assertIn("45 分钟",formatting.selection_text(p.doc,"背景"))
        self.assertEqual(file.read_text(encoding="utf-8"),SAMPLE)

    def test_three_kinds_and_partial_headers(self):
        for kind,title in (("教程","目标与做法"),("讨论","结论与进展"),("混合","当前结论")):
            dialog = Importer(self.w)
            dialog.populate(SAMPLE.replace("混合",kind))
            self.assertIn(title,dialog.preview.toPlainText())
        for content in (SAMPLE.replace("v1","v5"),SAMPLE.replace("kind: 混合",""),
                        SAMPLE.replace("## 当前结论","## 结论"),SAMPLE.replace("title: 通勤阅读计划","")):
            note = portable.parse(content)
            self.assertFalse(note.structured)
            self.assertIn("普通笔记",note.notice)

    def test_reject_bad_input_keep_editor(self):
        dialog = Importer(self.w)
        for text in ["", "bad\0data", "---\nkind: 教程\n---\n", "---\nformat: ai-record/v1\n",
                     "a"*(MAX_BYTES+1), SAMPLE.replace("tags:","title: 重复\ntags:")]:
            with self.assertRaises(ValueError):
                portable.parse(text)
        dialog.raw.setPlainText("---\ntags: [&tag a, *tag]\n---\n正文")
        dialog.render()
        self.assertFalse(dialog.confirm.isEnabled())
        self.assertIn("tag",dialog.raw.toPlainText())
        self.assertFalse(self.root.exists())

    def test_plain_md_no_implicit_skill_and_utf8_file_limits(self):
        first = portable.parse("# 一个标题\n\n普通内容")
        d = portable.save(self.s,first)
        self.assertEqual(d.scope,"本地笔记")
        self.assertEqual(d.path.parent,self.root)
        with self.assertRaises(ValueError):
            portable.save(self.s,first)
        p = self.folder/"bad.md"
        p.write_bytes(b"\xff")
        with self.assertRaises(ValueError):
            portable.from_file(p)
        p.write_bytes(b"x"*(MAX_BYTES+1))
        with self.assertRaises(Refused):
            portable.from_file(p)

    def test_fenced_code_is_not_a_decision(self):
        code = "\x60\x60\x60md\n## 讨论历程\n1. **已采纳** 伪造案例\n\x60\x60\x60\n"
        text = SAMPLE.replace("## 操作步骤",code+"\n## 操作步骤")
        d = portable.save(self.s, portable.parse(text))
        self.s.refresh()
        self.assertFalse(any("伪造案例" in e["text"] for e in self.s.events(d.topic_id)))
        self.assertIn(code.strip(),formatting.selection_text(d,"成果"))

    def test_export_classic_archive_to_v1_and_reimport(self):
        self.w.load(SAMPLES,True)
        doc = self.w.pane.doc
        p = self.folder/"导出.md"
        exports.export(self.w.shelf,doc,p,standard=True)
        text = portable.from_file(p)
        self.assertNotIn(doc.record_id,text)
        self.assertTrue(portable.parse(text).structured)
        self.w.load(self.root)
        sent = portable.save(self.w.shelf,portable.parse(text))
        self.assertEqual(sent.coverage,"unknown")
        self.assertIn("25 分钟",sent.body)
