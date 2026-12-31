import sys
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

BASE = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(BASE),str(BASE/"skills/save-discussion/scripts")]
from desk import transfer, portable
from desk.shelf import Shelf

KEY = "a"*24


def packet(key=KEY, action="save"):
    return f"""<!-- AR:IMPORT version="1" destination="学习/阅读" action="{action}" request="{key}" -->
---
format: ai-record/v1
title: "阅读练习"
kind: 混合
tags: ["通勤"]
source: "示例 AI"
---

# 阅读练习

## 当前结论

每天读十分钟。

## 整理范围

虚构资料
<!-- AR:END -->"""


class Protocol(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))

    def test_reject(self):
        for a,b in [('学习/阅读','../test'),('学习/阅读','C:/x'),('save','delete'),
                    ('AR:END','AR:IMPORT'),(KEY,'b'*24),('source:', 'record_id:'),
                    ('当前结论','摘要'),('混合','笔记')]:
            with self.subTest(a=a), self.assertRaises(ValueError):
                transfer.parse_packet(packet().replace(a,b), KEY)

    def test_packet_header_checked_once_even_with_wrapper(self):
        from desk import files11
        with patch.object(files11,"_front",wraps=files11._front) as parse_header:
            note = transfer.parse_import("~~~markdown\n"+packet()+"\n~~~", "普通")
        self.assertTrue(note.structured)
        parse_header.assert_called_once()
        for invalid in (packet().replace("每天读十分钟。",""),
                        packet().replace("title:", "path: forbidden\ntitle:"),
                        packet().replace("AR:END","broken")):
            with self.assertRaises(ValueError):
                transfer.parse_import(invalid,"普通")

    def test_wrapped_fields_are_validated_after_unwrapping(self):
        header,body=packet().split("\n",1)
        body=body.replace("title:","path: forbidden\ntitle:").replace(transfer.END,"~~~\n"+transfer.END)
        with self.assertRaisesRegex(ValueError,"不支持的字段"):
            transfer.parse_packet(header+"\n~~~markdown\n"+body)

    def test_file(self):
        (self.root/f'ar-{KEY}.md').write_text(packet(),encoding='utf8')
        line = f'<!-- AR:FILE version="1" name="ar-{KEY}.md" -->'
        self.assertEqual(transfer.resolve(line,KEY,self.root)[1].title,"阅读练习")
        for wrong in [line.replace("ar-", "../ar-"), line.replace(KEY,"c"*24), line+" extra"]:
            with self.assertRaises(ValueError):
                transfer.resolve(wrong,KEY,self.root)

    def test_index(self):
        shelf = Shelf(self.root)
        self.addCleanup(shelf.close)
        a,_=transfer.parse_packet(packet())
        b,_=transfer.parse_packet("~~~markdown\n"+packet("f"*24)+"\n~~~")
        self.assertEqual(a.fingerprint,b.fingerprint)
        doc=portable.save(shelf,a)
        shelf.refresh()
        self.assertEqual(shelf.search("学习/阅读")[0].record_id,doc.record_id)
        self.assertNotIn("AR:IMPORT",doc.markdown)
        self.assertNotIn(KEY,doc.markdown)
        self.assertTrue(portable.duplicates(shelf,b).copies)
        newer,_=transfer.parse_packet(packet().replace("十分钟","十二分钟"))
        self.assertEqual(portable.save(shelf,newer,doc).version,2)

try:
    from PySide6.QtWidgets import QApplication
except ImportError:
    QApplication = None


@unittest.skipUnless(QApplication, "desktop runtime")
class Desktop(unittest.TestCase):
    def setUp(self):
        from desk.window import Window, Preferences
        self.app=QApplication.instance() or QApplication([])
        self.root=Path(self.enterContext(TemporaryDirectory()))
        self.w=Window(self.root,Preferences())
        self.addCleanup(self.w.close)
        self.w.prefs.set("ar_explained",True)
        self.enterContext(patch("desk.receiver.tell",side_effect=AssertionError("unexpected dialog")))
        self.r=self.w.receiver
        self.enterContext(patch("desk.receiver.QSystemTrayIcon.isSystemTrayAvailable",return_value=False))
        self.cb=self.enterContext(patch.object(QApplication,"clipboard")).return_value

    def feed(self,s):
        self.cb.text.return_value=s
        self.r.read()

    def test_prompt(self):
        self.r.arm()
        key=self.r.key
        self.assertIn(key,self.cb.setText.call_args.args[0])
        self.feed("普通文本")
        self.feed(packet())
        self.feed(packet(key).replace("AR:END","bad"))
        self.assertFalse(self.w.shelf.docs)
        self.feed(packet(key))
        self.assertIsNone(self.r.key)
        self.assertEqual(self.w.pane.doc.title,"阅读练习")
        self.assertEqual(len(self.w.shelf.docs),1)
        self.r.arm()
        self.feed(packet(self.r.key))
        self.assertEqual(len(self.w.shelf.docs),1)
        with patch.object(self.w,'import_note') as preview:
            self.r.arm()
            self.feed(packet(self.r.key).replace("十分钟","三分钟"))
            preview.assert_called_once()

    def test_file_prompt(self):
        self.r.arm(True)
        key=self.r.key
        downloads=Path(self.enterContext(TemporaryDirectory()))
        (downloads/f'ar-{key}.md').write_text(packet(key),encoding="utf8")
        with patch("desk.receiver.QStandardPaths.writableLocation",return_value=str(downloads)):
            self.feed(f'<!-- AR:FILE version="1" name="ar-{key}.md" -->')
        self.assertIsNone(self.r.key)
        self.assertEqual(self.w.pane.doc.title,"阅读练习")

    def test_repeat_prompt_keeps_request(self):
        self.r.arm()
        key, deadline = self.r.key, self.r.deadline
        self.r.arm()
        self.assertEqual((self.r.key, self.r.deadline), (key, deadline))
        self.assertIn(key, self.cb.setText.call_args.args[0])
        with patch("desk.receiver.tell", return_value=False):
            self.r.arm(True)
        self.assertEqual(self.r.key, key)
        self.feed(packet(key))
        self.assertEqual(len(self.w.shelf.docs), 1)

    def test_codex_submenu(self):
        with patch("desk.window.popup") as popup:
            self.w.archive_commands()
        menu = dict(i for i in popup.call_args.args[1] if i)
        commands = dict(menu["Codex 手动技能"])
        self.assertEqual(len(commands), 4)
        self.assertNotIn("查看调用条件与保存位置",menu)
        self.assertIn("安装与检测…",commands)
        commands["复制查找历史指令"]()
        self.cb.setText.assert_called_with("$find-discussion ")

    def test_cancel(self):
        self.r.arm()
        self.r.cancel()
        self.r.read()
        self.cb.text.assert_not_called()
        self.r.arm()
        self.r.deadline=0
        self.r.read()
        self.assertIsNone(self.r.key)
        self.r.arm()
        self.w.load(self.root)
        self.assertIsNone(self.r.key)

    def test_expired_delivery_stops_immediately(self):
        self.r.arm()
        self.r.deadline=0
        self.r.receive(packet(self.r.key))
        self.assertIsNone(self.r.key)
        self.assertFalse(self.r.tick.isActive())
        self.assertEqual(self.r.receipt[2],"接收超时")
        self.assertFalse(self.w.shelf.docs)

    def test_normalized_title_suggests_without_binding(self):
        from desk.importer import Importer
        self.r.arm()
        self.feed(packet(self.r.key).replace("阅读练习","Ａ  计划"))
        self.r.arm()
        incoming=packet(self.r.key).replace("阅读练习","a 计划").replace("十分钟","十二分钟")
        with patch.object(self.w,"import_note") as preview:
            self.feed(incoming)
            preview.assert_called_once()
        dlg=Importer(self.w)
        dlg.populate(incoming)
        self.assertEqual(dlg.relation.count(),2)
        self.assertTrue(dlg.relation.isHidden())
        self.assertFalse(dlg.confirm.isEnabled())
        self.assertFalse(dlg.continue_button.isHidden())
        self.assertFalse(dlg.independent.isHidden())
        self.assertEqual(len(self.w.shelf.docs),1)
        dlg.continue_button.click()
        dlg.save()
        self.assertEqual(dlg.saved.version,2)
