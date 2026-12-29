"""Conversation association and incremental save regressions. Synthetic local turns only."""
import asyncio
from pathlib import Path
import sys
import unittest
from unittest.mock import patch
import uuid

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_v01 as fixture
from associations import list_links, unlink
from check_context import Refused
from library import load
from server import handler


class Continuation(unittest.TestCase):
    def setUp(self):
        f = self.f = fixture.Session()
        f.setUp()
        self.addCleanup(f.doCleanups)
        self.root = f.root
        f.make("$save-discussion")
        self.first = f.archive(fixture.data(f.probe().key))
        self.file = Path(self.first["path"])
        self.key = self.first["record_id"]
        self.old = self.file.read_bytes()
        self.count = 0

    def turn(self, msg):
        self.count += 1
        self.f.event("agent_message", phase="final_answer", message="已确认。")
        self.f.event("task_complete")
        self.f.event("task_started", turn_id=f"extra-{self.count}")
        self.f.event("user_message", message=msg)

    def command(self, command="", discussion="本周改为二十五分钟。"):
        if discussion:
            self.turn(discussion)
        self.turn("$save-discussion " + command)
        return self.f.probe().key

    def another(self, command):
        self.f.thread = str(uuid.UUID(int=uuid.UUID(self.f.thread).int+1))
        self.f.file = self.f.file.with_name(f"rollout-2026-12-12T10-00-00-{self.f.thread}.jsonl")
        self.f.make("$save-discussion " + command)
        return self.f.probe().key

    def prep(self, activation, *, error=False, **kwargs):
        result = handler("prepare_revision", dict(activation=activation, **kwargs), self.root, self.f.home)
        self.assertEqual(bool(result.isError), error, result.content)
        return result.structuredContent

    def draft(self, key, summary="更新为每轮二十五分钟。"):
        ready = self.prep(key)
        data = fixture.data(key)
        if ready["incremental"]:
            data["coverage"] = dict(visible_questions=1, first_anchor="本周改为", last_anchor="本周改为")
        data.update(summary=summary, revision=dict(change="调整时长", parent_token=ready["parent_token"]))
        return data

    def test_bare_saves_increment_and_replay(self):
        key = self.command()
        prep = self.prep(key)
        self.assertEqual((prep["operation"], prep["since_record"], prep["prior_user_messages"]),
                         ("续存", self.key, 1))
        self.assertIn("30 分钟", prep["markdown"])
        with self.assertRaises(Refused):
            self.f.archive(fixture.data(key))
        payload = self.draft(key)
        new = self.f.archive(payload)
        self.assertEqual(new["coverage"], "no_obvious_gap")
        self.assertTrue(new["incremental"])
        self.assertEqual((new["version"], new["parent_id"]), (2, self.key))
        self.assertEqual(self.f.archive(payload)["status"], "already_saved")
        self.assertEqual(self.file.read_bytes(), self.old)
        self.assertNotIn(self.f.thread, self.old.decode())
        self.assertNotIn("本周改为", Path(new["path"]).read_text("utf8"))
        self.assertEqual(new["conversation"], list_links(self.root, self.key)[0]["thread_key"][:12])
        third = self.f.archive(self.draft(self.command("续存"), "每天两轮。"))
        self.assertEqual((third["version"], third["parent_id"]), (3, new["record_id"]))

    def test_no_new_turn_duplicate_body_and_duplicate_append(self):
        key = self.command(discussion="")
        self.assertEqual(self.prep(key)["operation"], "无变化")
        self.assertEqual(self.f.archive(fixture.data(key))["status"], "unchanged")
        key = self.command("续存")
        draft = self.draft(key, fixture.data(key)["summary"])
        self.assertEqual(self.f.archive(draft)["status"], "unchanged")
        key = self.command("追加")
        self.assertEqual(self.prep(key)["markdown"], "")
        new = self.f.archive(self.draft(key))
        self.assertEqual(new["mode"], "追加")
        self.assertTrue(load(new["record_id"], Path(new["path"])).body.startswith(load(self.key, self.file).body))
        self.assertEqual(self.f.archive(self.draft(self.command("追加")))["status"], "unchanged")
        self.assertEqual(len(list(self.root.glob("*/*.md"))), 2)

    def test_other_chat_by_title_then_both_follow_latest(self):
        original = self.f.thread, self.f.file
        other = self.another("续存 每日复习计划")
        self.assertFalse(self.prep(other)["incremental"])
        other_record = self.f.archive(self.draft(other))
        self.f.thread, self.f.file = original
        key = self.command()
        ready = self.prep(key)
        self.assertEqual(ready["since_record"], self.key)
        self.assertEqual(ready["parent"]["record_id"], other_record["record_id"])
        newest = self.f.archive(self.draft(key, "今天改为两轮。"))
        links = list_links(self.root, self.key)
        self.assertEqual([row["version"] for row in links], [3, 2])
        self.assertEqual(newest["topic_id"], self.key)

    def test_no_cross_chat_guess_or_implicit_lookup(self):
        self.assertEqual(self.prep(self.another("")), {"operation": "新建", "prior_user_messages": 2})
        for action in ("续存", "追加", "追加 另一份计划"):
            key = self.command(action)
            self.prep(key, error=True)
            with self.assertRaises(Refused):
                self.f.archive(fixture.data(key))
        key = self.command("追加 #学习")
        self.assertEqual(self.prep(key)["parent"]["record_id"], self.key)
        self.turn("之前 $save-discussion 续存 学习 是什么意思")
        self.prep(key, error=True)
        with self.assertRaises(Refused):
            self.f.probe()
        self.assertEqual(list(self.root.rglob("*.md")), [self.file])

    def test_multi_topic_selection_never_guesses_or_returns_bodies(self):
        key = self.command("新建")
        self.assertEqual(self.prep(key)["operation"], "新建")
        self.f.archive(dict(fixture.data(key), title="通勤学习计划"))
        for name in ("", "续存", "追加 #学习", "续存 计划"):
            key = self.command(name)
            result = self.prep(key)
            self.assertEqual((result["operation"], result["total"]), ("选择", 2))
            self.assertNotIn("30 分钟", str(result))
            self.assertNotIn("parent_token", result)
            with self.assertRaises(Refused):
                self.f.archive(fixture.data(key))
        self.assertEqual(self.prep(self.command("续存 通勤学习计划"))["parent"]["title"], "通勤学习计划")

    def test_unlink_stale_dialog_relink_and_unchanged_originals(self):
        before = list_links(self.root, self.key)[0]
        new = self.f.archive(self.draft(self.command()))
        with self.assertRaises(Refused):
            unlink(self.root, self.key, before["thread_key"], before["record_id"])
        payload = self.draft(self.command(), "第二周计划。")
        unlink(self.root, self.key, before["thread_key"], new["record_id"])
        self.assertEqual(list_links(self.root, self.key), [])
        with self.assertRaises(Refused):
            self.f.archive(payload)
        self.assertEqual(self.prep(self.command())["operation"], "新建")
        self.prep(self.command("续存"), error=True)
        key = self.command("续存 每日复习计划")
        self.assertFalse(self.prep(key)["incremental"])
        self.assertEqual(self.f.archive(self.draft(key, "再次关联。"))["version"], 3)
        self.assertEqual(list_links(self.root, self.key)[0]["version"], 3)
        self.assertEqual(self.file.read_bytes(), self.old)

    def test_gaps_and_compaction(self):
        self.f.write(dict(type="compacted", payload={"message": "压缩后的模拟文本"}))
        key = self.command()
        self.assertTrue(self.prep(key)["incremental"])
        self.assertEqual(self.f.archive(self.draft(key))["coverage"], "partial")
        self.f.make("$save-discussion 续存", first="早期记录已经变化。")
        result = self.prep(self.f.probe().key, error=True)
        self.assertIn("保存位置", result["error"])
        self.assertEqual(len(list(self.root.rglob("*.md"))), 2)

    def test_short_update_keeps_long_session_warning(self):
        for i in range(25):
            self.turn(f"第{i+1}轮试读")
        first = self.command(discussion="")
        self.assertEqual(self.prep(first)["prior_user_messages"], 25)
        data = self.draft(first)
        data["coverage"] = dict(visible_questions=25, first_anchor="第1轮试", last_anchor="第25轮")
        self.assertTrue(self.f.archive(data)["long"])
        key = self.command()
        self.assertTrue(self.f.probe().long)
        saved = self.f.archive(self.draft(key, "今天安排为两轮。"))
        self.assertTrue(saved["long"])
        self.assertEqual(saved["coverage"], "no_obvious_gap")
        self.assertIn("长对话，上次保存后新增 1 条", Path(saved["path"]).read_text("utf8"))

    def test_only_prior_commands_cannot_be_archived(self):
        self.f.make("$save-discussion", count=0)
        for command in ("$save-discussion", "$find-discussion 学习", "$save-discussion 新建"):
            self.turn(command)
            with self.assertRaises(Refused):
                self.f.probe()
        self.assertEqual(list(self.root.rglob("*.md")), [self.file])

    def test_no_silent_fallback_on_changed_checkpoint(self):
        self.f.file.write_text(self.f.file.read_text("utf8").replace(fixture.FIRST, "另一个问题"), encoding="utf8")
        key = self.command()
        self.prep(key, error=True)
        with self.assertRaises(Refused):
            self.f.archive(fixture.data(key))
        self.assertEqual(self.file.read_bytes(), self.old)

    def test_late_cancellation_and_anchor_change(self):
        draft = self.draft(self.command())
        with patch("archive.os.fsync", side_effect=lambda *_: self.f.event("user_message", message="取消")):
            with self.assertRaises(Refused):
                self.f.archive(draft)
        self.assertEqual(list(self.root.rglob("*.md")), [self.file])

    def test_legacy_unlinked_markdown_by_title(self):
        legacy = b"".join(l for l in self.old.splitlines(keepends=True) if not l.startswith(b"source_"))
        self.file.write_bytes(legacy)
        self.assertFalse(list_links(self.root, self.key))
        self.assertEqual(self.prep(self.command())["operation"], "新建")
        key = self.command("续存 每日复习计划")
        self.assertEqual(self.f.archive(self.draft(key))["version"], 2)
        self.assertEqual(self.file.read_bytes(), legacy)
        self.assertEqual(self.prep(self.command())["parent"]["version"], 2)

    def test_literal_title_duplicate_titles_and_tag_scope(self):
        for title in ("周末购物清单", "周末购物清单草稿", "每日复习计划", "每日复习计划"):
            key = self.command("新建")
            self.f.archive(dict(fixture.data(key), title=title, tags=["归档"]))
        result = self.prep(self.another("续存 《周末购物清单》"))
        self.assertEqual(result["parent"]["title"], "周末购物清单")
        self.assertEqual(self.prep(self.command("续存 周末购物清单"))["parent"], result["parent"])
        self.prep(self.command("续存 购物清单"), error=True)
        self.assertEqual(self.prep(self.command("续存 每日复习计划"))["total"], 2)
        self.assertEqual(self.prep(self.command("追加 #归档"))["total"], 4)
        self.prep(self.command("续存 《周末购物》"), error=True)
        self.prep(self.command("续存 每日复习计划 只要标题"), error=True)

    def test_second_match_appears_before_publish(self):
        other = self.another("续存 每日复习计划")
        draft = self.draft(other)
        fake = "a"*32
        new_path = self.file.with_name(f"同名-{fake}.md")
        def another_topic(_):
            new_path.write_bytes(self.old.replace(self.key.encode(), fake.encode()))
        with patch("archive.os.fsync", side_effect=another_topic), self.assertRaises(Refused):
            self.f.archive(draft)
        self.assertEqual(self.prep(other)["operation"], "选择")
        self.assertFalse(list(self.root.rglob("*.part")))
        self.assertEqual(self.file.read_bytes(), self.old)

    def test_broken_chain_never_writes(self):
        self.f.archive(self.draft(self.command()))
        self.file.write_bytes(self.old + b"\n")
        key = self.command()
        self.prep(key, error=True)
        with self.assertRaises(Refused):
            self.f.archive(fixture.data(key))
        self.assertEqual(len(list(self.root.rglob("*.md"))), 2)

    def test_stdio_bare_continuation(self):
        key = self.command()
        async def run():
            params = StdioServerParameters(command=fixture.PY[0], args=[*fixture.PY[1:],
                str(fixture.SCRIPTS/"server.py"), "--root", str(self.root), "--home", str(self.f.home)])
            async with stdio_client(params) as (read, write):
                async with ClientSession(read, write) as client:
                    self.assertEqual((await client.initialize()).serverInfo.version, "1.5.0")
                    ready = (await client.call_tool("prepare_revision", {"activation":key})).structuredContent
                    data = fixture.data(key)
                    data.update(summary="真实本机进程，模拟对话。", revision=dict(
                        change="试读", parent_token=ready["parent_token"]))
                    result = await client.call_tool("save_note", data)
                    self.assertFalse(result.isError, result.content)
                    self.assertEqual(result.structuredContent["parent_id"], self.key)
        asyncio.run(run())
