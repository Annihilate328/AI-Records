"""Synthetic continuity checks. All clipboard, preferences and library state are private to each case."""
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from test_transfer16 import packet, KEY
from desk import merging, portable, transfer
from desk.shelf import Shelf
from library import import_record

try:
    from PySide6.QtWidgets import QApplication
except ImportError:
    QApplication = None


def reply(key=KEY, title="阅读练习", hint="", minutes=10, action="save"):
    text = packet(key, action).replace("阅读练习",title).replace("十分钟",f"{minutes} 分钟")
    return text.replace("title:",f'thread_hint: "{hint}"\ntitle:') if hint else text


def draft(**kwargs):
    return transfer.parse_packet(reply(**kwargs))[0]


class ParentChecks(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.s = Shelf(self.root)
        self.addCleanup(self.s.close)

    def test_hint_is_optional_and_inert(self):
        hint = "b"*24
        self.assertEqual(draft().fingerprint,draft(hint=hint).fingerprint)
        for malformed in ["d"*32,KEY,"../path","X"*24]:
            with self.subTest(hint=malformed),self.assertRaises(ValueError):
                draft(hint=malformed)
        old = portable.save(self.s,draft(hint=hint))
        self.s.refresh()
        unrelated = draft(title="体育课",hint=hint,minutes=45)
        choices = portable.duplicates(self.s,unrelated).parents
        self.assertEqual([d.record_id for d in choices],[old.record_id])
        separate = portable.save(self.s,unrelated)
        self.assertFalse(separate.thread_hint)
        self.assertNotEqual(old.topic_id,separate.topic_id)
        self.assertNotIn(hint,portable.export_record(old).decode())

    def test_old_chain_and_renamed_revision(self):
        old = portable.save(self.s,draft())
        before = old.path.read_bytes()
        incoming = draft(title="第二周阅读汇总",hint="2"*24,minutes=16)
        new = portable.save(self.s,incoming,old)
        self.assertEqual((new.title,new.change,new.version,new.parent_id),
                         (old.title,incoming.title,2,old.record_id))
        self.assertEqual(new.thread_hint,"2"*24)
        self.assertEqual(old.path.read_bytes(),before)
        with self.assertRaisesRegex(ValueError,"已经在资料库"):
            portable.save(self.s,incoming,new)
        with self.assertRaisesRegex(ValueError,"已变化"):
            portable.save(self.s,draft(minutes=30),old)

    def test_link_bound_source_keeps_one_chain(self):
        url = "https://chatgpt.com/c/00000000-aaaa-4bbb-8ccc-000000000001"
        old = import_record(self.root,title="阅读练习",kind="讨论",tags=[],body="## 当前结论\n\n读书",
                             source=url,date="",fingerprint="b"*64)
        self.s.refresh()
        self.assertFalse(portable.duplicates(self.s,draft()).parents)
        with self.assertRaises(ValueError):
            portable.save(self.s,draft(),old)
        with self.assertRaisesRegex(ValueError,"原 ChatGPT 链接"):
            portable.save(self.s,portable.parse(portable.export_record(old).decode()))
        self.assertEqual(len(list(self.root.rglob("*.md"))),1)

    def test_undo_merge_does_not_duplicate_a_secondary_hint(self):
        main = portable.save(self.s,draft())
        hint = "d"*24
        child = portable.save(self.s,draft(title="补充",minutes=13,hint=hint))
        self.s.refresh()
        merging.merge(self.s,main,child)
        self.s.refresh()
        incoming = draft(title="整理进展",minutes=19,hint=hint)
        self.assertEqual(portable.duplicates(self.s,incoming).hints,{main.topic_id})
        new = portable.save(self.s,incoming,main)
        self.assertFalse(new.thread_hint)
        self.s.refresh()
        merging.undo(self.s,child)
        self.s.refresh()
        self.assertEqual(portable.duplicates(self.s,draft(hint=hint)).hints,{child.topic_id})

    def test_merged_revision_requires_current_physical_owner(self):
        old = portable.save(self.s,draft())
        self.s.refresh()
        expected = portable.target_stamp(self.s,old)
        child = portable.save(self.s,draft(title="补充一",minutes=13,hint="d"*24))
        self.s.refresh()
        view = merging.merge(self.s,old,child)
        self.assertEqual(view.latest(old.topic_id).record_id,child.record_id)
        self.s.refresh()
        self.assertEqual(portable.duplicates(self.s,draft(hint="d"*24)).hints,{old.topic_id})
        with self.assertRaisesRegex(ValueError,"合并关系已变化"):
            portable.save(self.s,draft(minutes=20),old,expected=expected)
        with self.assertRaises(ValueError):
            portable.save(self.s,draft(minutes=20),child)
        new = portable.save(self.s,draft(title="更新",minutes=20),old)
        self.s.refresh()
        self.assertEqual(merging.load(self.s).number(new),3)


@unittest.skipUnless(QApplication,"desktop runtime")
class Activities(unittest.TestCase):
    def setUp(self):
        from desk.window import Window, Preferences
        self.app = QApplication.instance() or QApplication([])
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.clip = self.enterContext(patch.object(QApplication,"clipboard")).return_value
        self.enterContext(patch("desk.receiver.QSystemTrayIcon.isSystemTrayAvailable",return_value=False))
        self.enterContext(patch("desk.receiver.tell",side_effect=AssertionError("unexpected dialog")))
        self.w = Window(self.root,Preferences())
        self.addCleanup(self.w.close)
        self.w.prefs.set("ar_explained",True)
        self.r = self.w.receiver
        self.s = self.w.shelf
        self.old = portable.save(self.s,draft())
        self.w.refresh()

    def test_receiver_binds_local_topic_without_copying_identity(self):
        self.r.arm(target=self.old)
        key,hint = self.r.key,self.r.hint
        prompt = self.clip.setText.call_args.args[0]
        self.assertIn(f'thread_hint: "{hint}"',prompt)
        self.assertNotIn(self.old.record_id,prompt)
        self.assertNotIn(self.old.title,prompt)
        self.assertNotIn(str(self.root),prompt)
        self.r.again.click()
        self.assertEqual((self.r.key,self.r.hint),(key,hint))
        self.r.receive(reply(key,"新进展",hint,14))
        self.assertEqual(len(self.s.groups),1)
        latest = self.s.groups[self.old.topic_id][-1]
        self.assertEqual((latest.version,latest.change),(2,"新进展"))
        self.assertEqual(self.r.receipt[2],"已更新版本")
        self.r.dismiss()
        self.assertFalse(self.r.receipt[-1].body)
        with patch("desk.receiver.QDialog.exec",return_value=1),patch.object(self.w,"locate") as locate:
            self.r.show_result()
            self.assertEqual(locate.call_args.args[0].record_id,latest.record_id)
        self.r.arm(target=latest)
        self.r.receive(reply(self.r.key,"新进展",hint,14))
        self.assertIn("未重复保存",self.r.receipt[2])
        self.assertEqual(len(self.s.docs),2)
        self.r.arm(target=latest)
        self.r.receive(reply(self.r.key,"换个标题但未改正文",hint,14))
        self.assertIn("未重复保存",self.r.receipt[2])
        self.assertEqual(len(self.s.docs),2)

    def test_pane_to_targeted_file_and_cross_topic_duplicate(self):
        self.w.locate(self.old)
        self.w.pane.archive_more.click()
        self.assertEqual(self.r.target.record_id,self.old.record_id)
        key = self.r.key
        with patch("desk.receiver.tell",return_value=True):
            self.r.arm(True,target=self.old)
        self.assertNotEqual(key,self.r.key)
        self.r.receive(reply(key,"上一份",minutes=31))
        self.assertTrue(self.r.key)
        folder = Path(self.enterContext(TemporaryDirectory()))
        key = self.r.key
        (folder/f"ar-{key}.md").write_text(reply(key,"周末计划",self.r.hint,24),encoding="utf8")
        with patch("desk.receiver.QStandardPaths.writableLocation",return_value=str(folder)):
            self.r.receive(f'<!-- AR:FILE version="1" name="ar-{key}.md" -->')
        self.assertEqual(self.s.groups[self.old.topic_id][-1].change,"周末计划")
        second = portable.save(self.s,draft(title="另一主题",minutes=46))
        self.r.arm(target=second)
        with patch.object(self.w,"import_note") as preview:
            self.r.receive(reply(self.r.key))
            self.assertEqual(preview.call_args.kwargs["target"].record_id,second.record_id)
        self.assertEqual(len(self.s.groups[second.topic_id]),1)

    def test_replay_manual_as_written_with_changed_title(self):
        from desk.importer import Importer
        chapter = Path(__file__).resolve().parents[1]/"docs/manual/capture.md"
        text = chapter.read_text(encoding="utf8").split("```markdown\n",1)[1].split("\n```",1)[0]
        first = portable.save(self.s,portable.parse(text))
        self.w.refresh()
        dlg = Importer(self.w)
        dlg.populate(text.replace("10 分钟","12 分钟"))
        dlg.continue_button.click()
        dlg.save()
        self.assertEqual(dlg.saved.version,2)
        self.w.refresh()
        dlg = Importer(self.w)
        dlg.populate(text.replace("午间阅读练习","第二周调整").replace("10 分钟","15 分钟"))
        def pick(dialog):
            dialog.search.setText("午间阅读")
            choices = [i for i in range(dialog.results.count()) if not dialog.results.item(i).isHidden()]
            self.assertEqual(len(choices),1)
            dialog.results.setCurrentRow(choices[0])
            return 1
        with patch("desk.importer.TargetPicker.exec",new=pick):
            dlg.pick_button.click()
        self.assertIn("V2 → V3",dlg.relation.currentText())
        self.assertEqual(dlg.confirm.text(),"保存新版本")
        dlg.confirm.click()
        self.w.refresh()
        self.assertEqual(len(self.s.search("午间阅读练习")),1)
        self.assertEqual((dlg.saved.title,dlg.saved.change),(first.title,"第二周调整"))
        for n,doc in zip((10,12,15),self.s.family(first.topic_id),strict=True):
            self.assertIn(f"{n} 分钟",doc.body)

    def test_ordinary_hint_opens_preview_without_preselection(self):
        from desk.importer import Importer
        self.r.arm()
        hint = self.r.hint
        self.r.receive(reply(self.r.key,"练习二",hint,20))
        self.r.arm()
        with patch.object(self.w,"import_note") as preview:
            self.r.receive(reply(self.r.key,"另一种标题",hint,30))
        self.assertEqual(len(self.s.docs),2)
        self.assertIsNone(preview.call_args.kwargs["target"])
        dlg = Importer(self.w)
        dlg.populate(preview.call_args.kwargs["raw"])
        self.assertFalse(dlg.confirm.isEnabled())
        self.assertIn("标记",dlg.state.text())
        dlg.continue_button.click()
        dlg.save()
        self.assertEqual((dlg.saved.title,dlg.saved.version),("练习二",2))

    def test_picker_searches_latest_id_but_binds_primary(self):
        from desk.importer import Importer,TargetPicker
        child=portable.save(self.s,draft(title="阶段二",minutes=25))
        self.s.refresh()
        merging.merge(self.s,self.old,child)
        self.w.refresh()
        picker=TargetPicker(Importer(self.w))
        for doc in (self.old,child):
            picker.search.setText(doc.record_id)
            self.assertFalse(picker.results.item(0).isHidden())
            self.assertFalse(picker.choose.isEnabled())
            picker.results.setCurrentRow(0)
            self.assertEqual(picker.selected().record_id,self.old.record_id)

    def test_preview_on_conflict_or_partial(self):
        self.r.arm(target=self.old)
        with patch.object(self.w,"import_note") as preview:
            self.r.receive(reply(self.r.key,"更新","d"*24,20))
            self.assertEqual(preview.call_args.kwargs["target"].record_id,self.old.record_id)
            self.r.arm(target=self.old)
            self.r.receive(reply(self.r.key,"局部内容",self.r.hint,20,"preview"))
            self.assertEqual(preview.call_count,2)
        self.assertEqual(len(self.s.docs),1)

    def test_user_selects_unrelated_title_in_preview(self):
        from desk.importer import Importer,TargetPicker
        other = portable.save(self.s,draft(title="另一计划",minutes=9))
        self.w.refresh()
        dlg = Importer(self.w)
        dlg.populate(reply(title="读书周报",minutes=45))
        self.assertFalse(dlg.pick_button.isHidden())
        picker = TargetPicker(dlg)
        picker.search.setText(self.old.record_id[:8])
        self.assertFalse(picker.choose.isEnabled())
        indexes = [i for i in range(picker.results.count()) if not picker.results.item(i).isHidden()]
        self.assertEqual(len(indexes),1)
        picker.results.setCurrentRow(indexes[0])
        self.assertTrue(picker.choose.isEnabled())
        dlg.bind_target(picker.selected())
        self.assertIn(self.old.title,dlg.state.text())
        self.assertNotIn(other.record_id,dlg.state.text())
        dlg.save()
        self.assertEqual((dlg.saved.title,dlg.saved.change),(self.old.title,"读书周报"))

    def test_stale_parent_cannot_implicitly_switch_to_another_record(self):
        self.r.arm(target=self.old)
        portable.save(self.s,draft(minutes=60),self.old)
        with patch("desk.receiver.tell") as warning:
            self.r.receive(reply(self.r.key,"外部修改后",self.r.hint,50))
            warning.assert_called_once()
        self.assertEqual(len(self.s.docs),2)
        self.assertEqual(self.r.receipt[2],"需要核对")

    def test_modal_timeout_and_switch(self):
        self.r.arm(target=self.old)
        with patch.object(QApplication,"activeModalWidget",return_value=True):
            self.r.receive(reply(self.r.key,"修改时",self.r.hint,16))
        self.assertEqual(self.r.receipt[2],"尚未保存")
        self.assertEqual(len(self.s.docs),1)
        self.r.arm(target=self.old)
        self.r.expire()
        self.assertEqual(self.r.receipt[2],"接收超时")
        self.r.arm(target=self.old)
        key = self.r.key
        other = Path(self.enterContext(TemporaryDirectory()))
        self.w.load(other)
        self.r.receive(reply(key,"跨库",minutes=33))
        self.assertFalse(self.w.shelf.docs)
        self.assertIsNone(self.r.receipt)
        self.assertIsNone(self.r.target)
