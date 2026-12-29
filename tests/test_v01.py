"""No real conversations, model calls or user library. All sessions are synthetic."""
import asyncio
from datetime import datetime
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
import uuid

import yaml
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

PROJECT = Path(__file__).resolve().parents[1]
SKILL = PROJECT / "skills" / "save-discussion"
if "--installed" in sys.argv or os.environ.get("DISCUSSION_TEST_INSTALLED") == "1":
    if "--installed" in sys.argv:
        sys.argv.remove("--installed")
    SKILL = Path(os.environ.get("CODEX_HOME") or Path.home()/".codex") / "skills/save-discussion"
SCRIPTS = SKILL / "scripts"
sys.path.insert(0, str(SCRIPTS))
from archive import Note, directory, publish, save
from check_context import Refused, inspect_session
from server import handler

STAMP = "2026-12-12T08:00:00+00:00"
PY = [sys.executable, "-I", "-B", "-X", "utf8"]
FIRST = "专注阅读怎样安排时间？"
LAST = "时间太长，改成三十分钟。隔周自测以后再试。"
ASK = "$save-discussion 总结并保存这次讨论。"


def data(key):
    return dict(activation=key, title="专注阅读 · 每日复习计划", kind="混合", scope="本次讨论",
                summary="每轮专注阅读 30 分钟，合上书复述要点。", tags=["学习", "专注阅读"],
                materials=["专注时长 30 分钟", "阅读卡片"], steps=["读完后写下三个要点。"],
                history=[dict(stage="AI 建议", detail="最初建议每轮阅读 45 分钟。"),
                         dict(stage="已采纳", detail="改为 30 分钟。", reason="时间过长容易分心。")],
                pending=["隔周自测的效果待验证。"],
                coverage=dict(visible_questions=2, first_anchor="专注阅读", last_anchor="时间太长"))


class Session(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory(prefix="归档 v01 ")
        self.addCleanup(temp.cleanup)
        self.home = Path(temp.name) / "codex"
        self.root = Path(temp.name) / "测试资料库"
        self.thread = str(uuid.UUID(int=(int(datetime.fromisoformat(STAMP).timestamp()*1000) << 80)
                                    | (7 << 76) | (2 << 62) | 2))
        self.file = self.home / "sessions/2026/12/12" / f"rollout-2026-12-12T08-00-00-{self.thread}.jsonl"
        self.file.parent.mkdir(parents=True)
        self.make()

    def write(self, obj):
        with self.file.open("a", encoding="utf-8") as stream:
            stream.write(json.dumps({"timestamp": STAMP, **obj}, ensure_ascii=False)+"\n")

    def event(self, kind, **payload):
        self.write(dict(type="event_msg", payload=dict(type=kind, **payload)))

    def make(self, command=ASK, count=2, compacted=False, first=FIRST):
        self.file.write_bytes(b"")
        self.write(dict(type="session_meta", payload={"id": self.thread}))
        for i in range(count):
            self.event("task_started", turn_id=f"turn-{i}")
            msg = first if i == 0 else LAST if i == count-1 else f"中间问题{i}"
            self.event("user_message", message=msg)
            self.event("agent_message", phase="final_answer", message="初版 45 分钟。" if not i else "减到 30 分钟。")
            self.event("task_complete")
        if compacted:
            self.write(dict(type="compacted", payload={"message": "敏感摘要，不应被转录"}))
        self.event("task_started", turn_id=f"turn-{count}")
        self.event("user_message", message=command)

    def probe(self):
        return inspect_session(self.home, self.thread)

    def archive(self, record):
        return save(Note.model_validate(record), root=self.root, home=self.home)

    def test_explicit_policy(self):
        cfg = yaml.safe_load((SKILL/"agents/openai.yaml").read_text(encoding="utf-8"))
        self.assertIs(cfg["policy"]["allow_implicit_invocation"], False)
        self.assertTrue(cfg["interface"]["default_prompt"].startswith("$save-discussion "))

    def test_manual_only(self):
        for text in ["保存本次讨论", "总结并保存", "之前发过 $save-discussion", "$save-discussion-fake",
                     "举例：$save-discussion 保存", "$save-discussion 不要保存", "$save-discussion 如何使用",
                     "引用\n$save-discussion", "$save-discussion 只总结不保存", "我的讨论"]:
            self.make(text)
            self.event("agent_message", message=ASK)
            with self.subTest(text=text), self.assertRaises(Refused):
                self.probe()
        self.assertFalse(self.root.exists())

    def test_manual_forms(self):
        for text in ["$save-discussion", "  "+ASK, "[$save-discussion](C:/Test/SKILL.md) 存档"]:
            self.make(text)
            self.assertEqual(self.probe().questions, 2)

    def test_only_active_request(self):
        record = data(self.probe().key)
        self.event("task_complete")
        with self.assertRaises(Refused):
            self.archive(record)
        self.event("task_started", turn_id="new")
        self.event("user_message", message=ASK)
        with self.assertRaises(Refused):
            self.archive(record)
        self.assertFalse(self.root.exists())

    def test_cancel_after_probe(self):
        record = data(self.probe().key)
        self.event("user_message", message="等一下，取消")
        with self.assertRaises(Refused):
            self.archive(record)

    def test_absent_or_damaged(self):
        self.make(count=0)
        with self.assertRaises(Refused):
            self.probe()
        self.make()
        self.file.write_bytes(self.file.read_bytes() + b"{")
        with self.assertRaises(Refused):
            self.probe()
        self.make()
        self.file.write_text(self.file.read_text("utf-8").replace(self.thread, "different"), "utf-8")
        with self.assertRaises(Refused):
            self.probe()

    def test_integrity_and_retry(self):
        record = data(self.probe().key)
        result = self.archive(record)
        self.assertEqual(result["coverage"], "no_obvious_gap")
        file = Path(result["path"])
        self.assertEqual(result["sha256"], hashlib.sha256(file.read_bytes()).hexdigest())
        text = file.read_text("utf-8")
        self.assertIn("30 分钟", text)
        self.assertNotIn("45 分钟", text.split("## 讨论历程")[0])
        self.assertIn("45 分钟", text.split("## 讨论历程")[1])
        self.assertIn("隔周自测", text.split("## 待验证")[1])
        for secret in [FIRST, LAST, ASK, self.thread, record["activation"]]:
            self.assertNotIn(secret, text)
        self.assertEqual(self.archive(record)["status"], "already_saved")
        for changed in [dict(title="换标题"), dict(summary="改内容")]:
            with self.assertRaises(Refused):
                self.archive({**record, **changed})
        self.assertEqual(len(list(self.root.rglob("*.*"))), 1)
        self.assertEqual(file.read_text("utf-8"), text)
        file.write_text("用户已修改", encoding="utf-8")
        with self.assertRaises(Refused):
            self.archive(record)
        self.assertEqual(file.read_text("utf-8"), "用户已修改")

    def test_new_explicit_request_same_title(self):
        old = self.archive(data(self.probe().key))
        self.event("agent_message", phase="final_answer", message="已保存")
        self.event("task_complete")
        self.event("task_started", turn_id="next")
        self.event("user_message", message="$save-discussion 新建")
        new = self.archive(data(self.probe().key))
        self.assertNotEqual(old["path"], new["path"])
        self.assertTrue(Path(old["path"]).exists())

    def test_compaction_long_and_gaps(self):
        self.make(count=40, compacted=True)
        checked = self.probe()
        self.assertTrue(checked.long)
        self.assertEqual(checked.answers, 40)
        record = data(checked.key)
        record["coverage"].update(last_anchor="这个不在原文", gaps=["最初时长未确认"])
        result = self.archive(record)
        self.assertEqual(result["coverage"], "partial")
        self.assertIn("检测到上下文压缩", result["warnings"])
        text = Path(result["path"]).read_text("utf-8")
        for fragment in ["部分可核对", "压缩", "不一致", "末条", "最初时长", "40 条"]:
            self.assertIn(fragment, text)
        self.assertNotIn("敏感摘要", text)
        self.assertNotIn("这个不在原文", text)

    def test_long_without_compaction(self):
        self.make(count=27)
        record = data(self.probe().key)
        record["coverage"]["visible_questions"] = 27
        result = self.archive(record)
        self.assertTrue(result["long"])
        self.assertEqual(result["coverage"], "no_obvious_gap")

    def test_missing_answer_rollback_and_unverified_anchors(self):
        self.event("turn_aborted")
        self.event("thread_rolled_back")
        self.event("task_started", turn_id="repeat")
        self.event("user_message", message=ASK)
        request = data(self.probe().key)
        request["coverage"] = dict(visible_questions=None)
        response = self.archive(request)
        self.assertEqual(response["coverage"], "partial")
        message = "|".join(response["warnings"])
        for hint in ("回退", "中断", "最终答复", "首条", "末条"):
            self.assertIn(hint, message)

    def test_long_single_question(self):
        self.make(count=1, first="长"*40000)
        self.assertTrue(self.probe().long)

    def test_tutorial_and_selected_scope(self):
        record = data(self.probe().key)
        record.update(kind="教程", scope="指定片段", history=[], pending=[],
                      steps=["选书", "计时"], cautions=["标明阅读时间。"])
        text = Path(self.archive(record)["path"]).read_text("utf-8")
        for fragment in ["指定片段", "1. 选书", "2. 计时", "注意事项"]:
            self.assertIn(fragment, text)
        self.assertNotIn("讨论历程", text)

    def test_discussion_unresolved(self):
        record = data(self.probe().key)
        record.update(kind="讨论", summary="尚未决定", materials=[], steps=[],
                      history=[dict(stage="待验证", detail="要不要试隔周自测？")])
        output = Path(self.archive(record)["path"]).read_text("utf-8")
        self.assertIn("尚未决定", output)
        self.assertNotIn("操作步骤", output)

    def test_only_recipe(self):
        self.make("$save-discussion 只保存最终配方，不保存讨论")
        record = data(self.probe().key)
        with self.assertRaises(Refused):
            self.archive(record)
        record.update(kind="教程", scope="仅配方", history=[], steps=[], pending=[])
        text = Path(self.archive(record)["path"]).read_text("utf-8")
        self.assertIn("专注时长 30 分钟", text)
        self.assertNotIn("讨论历程", text)
        self.assertNotIn("隔周自测", text)

    def test_payload_boundary(self):
        record = data(self.probe().key)
        for changes in [dict(title="../越界"), dict(title="C:\\外部"), dict(path="secret.txt"),
                        dict(activation="fake"), dict(title="  "), dict(scope="仅配方"), dict(history=[]),
                        dict(tags=["\n"]), dict(summary="a"*6001)]:
            result = handler("save_note", {**record, **changes}, self.root, self.home)
            self.assertTrue(result.isError, changes.keys())
            self.assertNotIn("secret.txt", result.content[0].text)
        self.assertFalse(self.root.exists())

    def test_no_session_reads_without_valid_activation(self):
        key = self.probe().key
        other = key[:-1] + ("0" if key[-1] != "0" else "1")
        with patch("check_context.locate") as locate, self.assertRaises(Refused):
            self.archive(data(other))
        locate.assert_not_called()
        self.assertFalse(self.root.exists())

    def test_no_active_embeds(self):
        record = data(self.probe().key)
        record["summary"] = "<img src='fake'> ![track](https://example.org)"
        text = Path(self.archive(record)["path"]).read_text("utf-8")
        self.assertNotIn("<img", text)
        self.assertNotIn("![track]", text)

    def test_io_failure_and_unconfirmed(self):
        record = data(self.probe().key)
        with patch("archive.os.fsync", side_effect=OSError):
            self.assertTrue(handler("save_note", record, self.root, self.home).isError)
        self.assertFalse(list(self.root.rglob("*.md")))
        self.assertFalse(list(self.root.rglob("*.part")))
        import archive
        old_reader = archive.readback
        def interrupt(path, expected):
            if path.suffix == ".md":
                raise OSError()
            old_reader(path, expected)
        with patch("archive.readback", side_effect=interrupt):
            self.assertTrue(handler("save_note", record, self.root, self.home).isError)
        self.assertEqual(self.archive(record)["status"], "already_saved")

    def test_link_rejected(self):
        folder = directory(self.root, "2026-12")
        source = self.home/"private.txt"
        source.write_bytes(b"private")
        os.link(source, folder/"t-1234.md")
        with self.assertRaises(Refused):
            publish(folder, "t", "1234", b"private")
        self.assertEqual(source.read_bytes(), b"private")

    def test_busy_slot(self):
        folder = directory(self.root, "2026-12")
        slot = folder/".1234.part"
        slot.write_text("existing", "utf-8")
        with self.assertRaises(Refused):
            publish(folder, "t", "1234", b"data")
        self.assertEqual(slot.read_text("utf-8"), "existing")

    def test_stdio_real_process(self):
        result = subprocess.run([*PY, str(SCRIPTS/"check_context.py"), "--mcp-version", "1.5.0"], capture_output=True,
                                env={**os.environ, "CODEX_HOME": str(self.home),
                                     "CODEX_THREAD_ID": self.thread}, check=True, timeout=15)
        self.assertNotIn(FIRST, result.stdout.decode("utf-8"))
        key = json.loads(result.stdout)["activation"]
        asyncio.run(self.stdio(key))

    async def stdio(self, key):
        params = StdioServerParameters(command=PY[0], args=[*PY[1:], str(SCRIPTS/"server.py"),
                                       "--root", str(self.root), "--home", str(self.home)])
        async with stdio_client(params) as (reader, writer):
            async with ClientSession(reader, writer) as client:
                await client.initialize()
                tools = (await client.list_tools()).tools
                self.assertCountEqual([t.name for t in tools if not t.annotations.readOnlyHint],
                                      ["save_note", "save_patch"])
                self.assertTrue((await client.call_tool("save_note", {})).isError)
                self.assertFalse(self.root.exists())
                for status in ("saved", "already_saved"):
                    result = await client.call_tool("save_note", data(key))
                    self.assertFalse(result.isError, result.content)
                    self.assertEqual(result.structuredContent["status"], status)
                    self.assertTrue(Path(result.structuredContent["path"]).is_file())
                self.assertEqual(len(list(self.root.rglob("*.md"))), 1)


if __name__ == "__main__":
    unittest.main()
