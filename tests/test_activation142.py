"""Exercise old and current Codex event formats without accessing actual user sessions."""
from pathlib import Path
import shutil
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_v01 as fixture
from check_context import Refused, inspect_session
import server


class Activation142(unittest.TestCase):
    def setUp(self):
        self.case = f = fixture.Session()
        f.setUp()
        self.addCleanup(f.doCleanups)
        self.save = f.home/"skills/save-discussion/SKILL.md"
        self.find = f.home/"skills/find-discussion/SKILL.md"

    def message(self, turn, text, selector=None, *, user=True, phase=None, thread=None):
        f = self.case
        parts = [dict(type="text" if user else "Text", text=text)] if text else []
        if selector:
            parts.append(dict(type="skill", name=selector.parent.name, path=str(selector)))
        f.event("item_completed", thread_id=thread or f.thread, turn_id=turn,
                item=dict(type="UserMessage" if user else "AgentMessage", content=parts, phase=phase))

    def fresh(self, prior=2):
        f = self.case
        f.make(count=0)
        f.file.write_bytes(f.file.read_bytes().splitlines(keepends=True)[0])
        for i in range(prior):
            t = f"turn-{i}"
            f.event("task_started", turn_id=t)
            self.message(t,fixture.FIRST if not i else fixture.LAST)
            self.message(t,"正在整理",user=False,phase="commentary")
            self.message(t,"答复",user=False)
            f.event("task_complete", turn_id=t)
        f.event("task_started", turn_id="current")

    def test_current_selector_end_to_end(self):
        for text in ["$save-discussion",f"[$save-discussion]({self.save})", "",
                     f"[$保存本次讨论]({self.save.as_posix()}) 保存本次讨论"]:
            with self.subTest(text=text):
                self.fresh()
                self.message("current",text,self.save)
                proof = self.case.probe()
                self.assertEqual((proof.questions,proof.answers), (2,2))
                self.assertEqual(proof.dialogue,[fixture.FIRST,fixture.LAST])
        receipt = self.case.archive(fixture.data(proof.key))
        self.assertTrue(receipt["verified"])
        self.assertTrue(Path(receipt["path"]).is_file())

    def test_structured_find_first_turn(self):
        self.fresh(0)
        self.message("current",f"[$查找历史记录]({self.find}) 继续讨论 学习",self.find)
        proof = inspect_session(self.case.home, self.case.thread, action="find")
        self.assertEqual(proof.instruction, "继续讨论 学习")
        self.assertIsNotNone(proof.resume)
        with self.assertRaises(Refused):
            self.case.probe()

    def test_current_format_long_dialogue(self):
        self.fresh(20)
        self.message("current","$save-discussion")
        proof = self.case.probe()
        self.assertTrue(proof.long)
        self.assertEqual(proof.answers,20)

    def test_reject_mismatched_turn_and_thread(self):
        for turn,thread in [("older",None),("current","another-thread")]:
            self.fresh()
            self.message(turn,"$save-discussion",self.save,thread=thread)
            with self.assertRaises(Refused):
                self.case.probe()

    def test_no_authority_from_text_or_unrelated_picker(self):
        other = self.case.home/"other/save-discussion/SKILL.md"
        for text,selector in [
            ("保存本次讨论",None),("引用 $save-discussion",self.save),
            ("$save-discussion",other),("$save-discussion",self.find),
            (f"[$保存本次讨论]({other})",None),("$save-discussion 取消",self.save),
            (f"[$查找历史记录]({self.find}) 资料",self.save)]:
            self.fresh()
            self.message("current",text,selector)
            with self.subTest(text=text), self.assertRaises(Refused):
                self.case.probe()
        self.assertFalse(self.case.root.exists())
        self.assertFalse((self.case.home/"save-discussion.guard").exists())

    def test_diagnostic_never_issues_authority(self):
        for action in ["save","find"]:
            for cmd in ["自检","--check","自检一下","检查技能"]:
                self.fresh()
                self.message("current",f"${action}-discussion {cmd}")
                with self.assertRaisesRegex(Refused,"自检"):
                    inspect_session(self.case.home,self.case.thread,action=action)
        self.assertFalse((self.case.home/"save-discussion.guard").exists())
        self.assertFalse(self.case.root.exists())

    def test_old_and_new_turns_coexist_without_double_count(self):
        f = self.case
        f.make(command=fixture.LAST,count=1)
        self.message("turn-1",fixture.LAST)
        self.message("turn-1","答复",user=False)
        f.event("agent_message",message="答复")
        f.event("task_complete")
        f.event("task_started",turn_id="current")
        self.message("current","$save-discussion",self.save)
        proof = f.probe()
        self.assertEqual(proof.questions,2)
        self.assertEqual(proof.answers,2)
        self.assertEqual(proof.dialogue,[fixture.FIRST,fixture.LAST])

    def test_later_user_cancellation_stops_save(self):
        self.fresh()
        self.message("current","$save-discussion",self.save)
        data = fixture.data(self.case.probe().key)
        self.message("current","取消")
        with self.assertRaises(Refused):
            self.case.archive(data)
        self.assertFalse(self.case.root.exists())

    def test_assistant_tool_and_model_inputs_never_grant_permission(self):
        f=self.case
        self.fresh()
        self.message("current","$save-discussion",user=False)
        f.write(dict(type="response_item",payload=dict(role="user",type="message",content="$save-discussion")))
        f.event("item_completed",thread_id=f.thread,turn_id="current",
                item=dict(type="McpToolCall", content=[dict(type="text", text="$save-discussion")]))
        with self.assertRaises(Refused):
            f.probe()

    def test_locator_has_no_session_or_library_access(self):
        for name in server.ENTRY_HASHES:
            result = server.handler("locate_skill",{"name":name},None,None)
            body = result.structuredContent
            self.assertTrue(body["manual_only"])
            self.assertEqual(Path(body["skill_path"]),fixture.SCRIPTS.parents[1]/name/"SKILL.md")
            self.assertNotIn("activation",body)
        for args in [dict(name="../other"),dict(name="save-discussion",path="other"),{}]:
            self.assertTrue(server.handler("locate_skill",args,None,None).isError)

    def test_locator_rejects_missing_or_changed_files(self):
        root = self.case.home/"skills"
        name = "save-discussion"
        with patch.object(server,"SKILLS_DIR",root):
            def probe():
                return server.handler("locate_skill",dict(name=name),None,None).structuredContent
            self.assertEqual(probe()["status"],"missing")
            shutil.copytree(fixture.SCRIPTS.parent,root/name)
            self.assertEqual(probe()["status"],"ready")
            (root/name/"agents/openai.yaml").write_text("policy: {}",encoding="utf8")
            self.assertEqual(probe()["status"],"unverified")
            self.assertNotIn("skill_path",probe())
