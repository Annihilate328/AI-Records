"""Only synthetic sessions and temporary Markdown libraries, in source and installed runs."""
import asyncio
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import patch
from pathlib import Path
import sys
import unittest
import uuid

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_v01 as fixtures
from check_context import Refused, inspect_session
from library import load
from server import handler


class Revisions(unittest.TestCase):
    def setUp(self):
        f = self.f = fixtures.Session()
        f.setUp()
        self.addCleanup(f.doCleanups)
        self.root = f.root
        self.note = f.archive(fixtures.data(f.probe().key))
        self.original = Path(self.note["path"])
        self.bytes = self.original.read_bytes()
        self.key = self.note["record_id"]
        self.prefix = self.key[:8]
        # All later calls come from another conversation.
        f.thread = str(uuid.UUID(int=uuid.UUID(f.thread).int+1))
        f.file = f.file.with_name(f"rollout-2026-12-12T09-00-00-{f.thread}.jsonl")

    def start(self, command, **kw):
        self.f.make(command, **kw)
        return self.f.probe().key

    def find(self, text):
        self.f.make("$find-discussion " + text, count=0)
        return inspect_session(self.f.home, self.f.thread, action="find").key

    def call(self, method, activation, error=False, **kw):
        result = handler(method, dict(activation=activation, **kw), self.root, self.f.home)
        self.assertEqual(bool(result.isError), error, result.content)
        return result.structuredContent

    def draft(self, mode="续存", ident=None, **kw):
        proof = self.start(f"$save-discussion {mode} {ident or self.prefix}", **kw)
        ready = self.call("prepare_revision", proof)
        data = fixtures.data(proof)
        if mode == "续存":
            self.assertIn("30 分钟", ready["markdown"])
            data.update(summary="试读后改为 25 分钟。", materials=["专注时长 25 分钟", "阅读卡片"])
            data["history"].append(dict(stage="已采纳", detail="改用 25 分钟。"))
        else:
            self.assertEqual(ready["markdown"], "")
            data.update(kind="讨论", summary="完成一轮自测。", materials=[], steps=[], pending=[],
                        history=[dict(stage="待验证", detail="再试隔周自测。")])
        data["revision"] = dict(parent_token=ready["parent_token"], change="复习" if mode == "续存" else "自测")
        return data

    def new(self, *args, **kw):
        return self.f.archive(self.draft(*args, **kw))

    def test_same_title_stays_independent(self):
        other = self.f.archive(fixtures.data(self.start("$save-discussion 另存一份")))
        self.assertNotEqual(other["topic_id"], self.key)
        self.assertEqual(other["version"], 1)
        for key in (self.key, other["record_id"]):
            row = self.call("list_versions", self.find("版本 " + key))
            self.assertEqual((row["total"], row["latest_id"]), (1, key))
        self.call("compare_versions", self.find("对比 "+self.prefix+" "+other["record_id"]), error=True)

    def test_snapshot_append_timeline_and_retrieval(self):
        v2 = self.new()
        v3 = self.new("追加", v2["record_id"][:10].upper())
        self.assertEqual(self.bytes, self.original.read_bytes())
        base = load(v2["record_id"], Path(v2["path"]))
        latest = load(v3["record_id"], Path(v3["path"]))
        self.assertTrue(latest.body.startswith(base.body))
        self.assertEqual((latest.kind, latest.title, latest.tags), ("混合", base.title, base.tags))
        self.assertIn("## 追加讨论 · V3", latest.body)
        self.assertIn("再试隔周自测", latest.body)
        self.assertNotIn("再试隔周自测", base.body)
        self.assertNotIn("占位", latest.body)
        proof = self.find("版本 " + v2["record_id"])
        timeline = self.call("list_versions", proof)
        self.assertEqual(timeline["topic_id"], self.key)
        self.assertEqual(timeline["latest_id"], v3["record_id"])
        self.assertEqual([r["version"] for r in timeline["versions"]], [1, 2, 3])
        self.assertEqual([r["change"] for r in timeline["versions"]], ["", "复习", "自测"])
        self.assertNotIn("markdown", timeline)
        result = self.call("search_notes", self.find("专注阅读"), keywords=["专注阅读"], order="recent")
        self.assertEqual([r["version"] for r in result["results"]], [3, 2, 1])
        read = self.call("read_note", self.find(self.prefix), record_id=self.prefix)
        self.assertEqual(read["markdown"].encode(), self.bytes)

    def test_compare_forward_reverse_and_adjacent(self):
        second = self.new()["record_id"]
        diff = self.call("compare_versions", self.find("对比 "+second))
        self.assertIn("-- 专注时长 30 分钟", diff["diff"])
        self.assertIn("+- 专注时长 25 分钟", diff["diff"])
        self.assertNotIn("SHA-256", diff["diff"])
        self.assertEqual(diff["after_change"], "复习")
        back = self.call("compare_versions", self.find("对比 "+second+" "+self.key))
        self.assertIn("+- 专注时长 30 分钟", back["diff"])
        for invalid in ("对比 "+self.prefix, "对比 "+self.key+" "+self.prefix, "对比 "+second+" 只要标题"):
            self.call("compare_versions", self.find(invalid), error=True)

    def test_partial_is_inherited(self):
        second = self.new(compacted=True)
        third = self.new("追加", second["record_id"])
        self.assertEqual(third["coverage"], "partial")
        self.assertTrue(any("上版" in warning for warning in third["warnings"]))
        timeline = self.call("list_versions", self.find("版本 "+self.prefix+" 只列出标题"))
        self.assertTrue(all(not r["change"] for r in timeline["versions"]))
        self.assertEqual(timeline["versions"][-1]["coverage"], "partial")

    def test_revision_requires_exact_command(self):
        with self.assertRaises(Refused):
            self.start("$save-discussion 追加 "+self.key+"？")
        with self.assertRaises(Refused):
            self.start("$save-discussion 追加 "+self.key+" 不要")
        for phrase in ["续存", "追加 "+self.key[:7], "续存 另一份无关资料",
                       "续存 "+self.prefix+" "+self.key, "请续存 "+self.key]:
            proof = self.start("$save-discussion " + phrase)
            self.call("prepare_revision", proof, error=True)
            with self.assertRaises(Refused):
                self.f.archive(fixtures.data(proof))
        proof = self.start("$save-discussion 续存 "+self.key)
        with self.assertRaises(Refused):
            self.f.archive(fixtures.data(proof))
        plain = self.start("$save-discussion")
        self.assertEqual(self.call("prepare_revision", plain)["operation"], "新建")
        named = self.start("$save-discussion 续存 专注阅读")
        self.assertEqual(self.call("prepare_revision", named)["parent"]["record_id"], self.key)
        self.assertEqual(list(self.root.rglob("*.md")), [self.original])

    def test_modes_cannot_borrow_authority(self):
        draft = self.draft()
        auth = draft["activation"]
        self.call("compare_versions", auth, error=True)
        self.call("list_versions", auth, error=True)
        for text in ("版本 "+self.key, "对比 "+self.key):
            read = self.find(text)
            self.call("prepare_revision", read, error=True)
            self.call("read_note", read, error=True, record_id=self.key)
            self.call("search_notes", read, error=True, keywords=[text[:2]])
        draft["activation"] = self.start("$save-discussion")
        with self.assertRaises(Refused):
            self.f.archive(draft)
        draft["activation"] = self.start("$save-discussion 追加 " + self.prefix)
        with self.assertRaises(Refused):
            self.f.archive(draft)
        self.f.event("task_complete")
        self.call("prepare_revision", draft["activation"], error=True)

    def test_retry_conflict_and_old_parent(self):
        payload = self.draft()
        first = self.f.archive(payload)
        self.assertEqual(self.f.archive(payload)["status"], "already_saved")
        payload["summary"] = "另一个内容"
        with self.assertRaises(Refused):
            self.f.archive(payload)
        self.assertEqual(len(list(self.root.rglob("*.md"))), 2)
        stale = self.start("$save-discussion 追加 "+self.key)
        self.call("prepare_revision", stale, error=True)
        self.assertEqual(first["parent_id"], self.key)
        self.assertEqual(self.original.read_bytes(), self.bytes)

    def test_changed_parent_and_busy_lock(self):
        data = self.draft()
        slot = self.root / f".{self.key}.lock"
        slot.write_bytes(b"busy")
        with self.assertRaises(Refused):
            self.f.archive(data)
        self.assertEqual(slot.read_bytes(), b"busy")
        slot.unlink()
        self.original.write_bytes(self.bytes+b"\n")
        with self.assertRaises(Refused):
            self.f.archive(data)
        self.assertFalse(slot.exists())
        self.assertEqual(len(list(self.root.rglob("*.md"))), 1)

    def test_cancel_preview_and_limit_in_natural_language(self):
        for text in ("请取消保存", "请仅预览", "先别存", "请勿写入", "请不要再保存", "取消本次操作",
                     "请不要把这次讨论保存到本机", "请勿将本次内容写入文件", "刚才说错了，先不处理",
                     "麻烦别把配方写下来", "请 不 要 替 我 保存本次记录", "请不要把这次内容写到本地"):
            with self.subTest(text=text), self.assertRaises(Refused):
                self.start("$save-discussion " + text)
        for text in ("请取消查找 卡片", "请勿查找 卡片", "别搜 卡片", "请仅预览", "卡片 请勿读取资料库",
                     "请勿访问本机资料库，只列出标题", "卡片 请不要在本机查找正文", "卡片 请别打开资料库"):
            with self.subTest(text=text), self.assertRaises(Refused):
                self.find(text)
        for text in ("仅需标题", "请勿展示正文", "只需要列出标题", "不含正文", "只看标题", "不要给出摘要",
                     "只给标题", "只显示记录标题", "请仅给出匹配到的记录标题", "请不要把任何正文内容展示给我",
                     "仅返回记录名", "标题就够了", "只想看一下记录的名称", "请省略这份记录的正文"):
            proof = self.find("专注阅读 卡片 "+self.key+" "+text)
            with self.subTest(text=text):
                item = self.call("search_notes", proof, keywords=["专注阅读"])["results"][0]
                self.assertNotIn("selection", item)
                self.assertEqual(item["snippet"], "")
                self.assertEqual(self.call("search_notes", proof, keywords=["卡片"])["total"], 0)
                self.call("read_note", proof, record_id=self.key, error=True)

    def test_delimiter_is_part_of_tag(self):
        tags = ["咖啡 · 学习", "&#183; & ·"] + [str(i)+" · a · b · c · d" for i in range(10)]
        data = self.draft()
        data["tags"] = tags
        new = self.f.archive(data)
        row = self.call("search_notes", self.find(tags[0]), tags=[tags[0]])["results"][0]
        self.assertEqual(row["tags"], tags)
        appended = self.new("追加", new["record_id"])
        self.assertEqual(load(appended["record_id"], Path(appended["path"])).tags, tags)

    def test_last_moment_cancellation_or_parent_edit(self):
        import archive
        for case in ("new", "revision", "edit"):
            with self.subTest(case=case):
                data = fixtures.data(self.start("$save-discussion 新文档")) if case == "new" else self.draft()
                def interrupt(stream):
                    if case == "edit":
                        self.original.write_bytes(self.bytes+b"\n")
                    else:
                        self.f.event("user_message", message="取消保存")
                with patch.object(archive.os, "fsync", side_effect=interrupt), self.assertRaises(Refused):
                    self.f.archive(data)
                self.assertEqual(list(self.root.rglob("*.md")), [self.original])
                for suffix in ("*.part", "*.lock"):
                    self.assertFalse(list(self.root.rglob(suffix)))

    def test_unreadable_render_is_not_published(self):
        data = self.draft()
        import revisions
        render = revisions.render
        def broken(*a, **kw):
            return render(*a, **kw).replace("记录编号".encode(), b"BROKEN")
        with patch("revisions.render", side_effect=broken), self.assertRaises(Refused):
            self.f.archive(data)
        self.assertEqual(list(self.root.rglob("*.md")), [self.original])

    def test_concurrent_writers_never_fork(self):
        one = self.draft()
        self.f.thread = str(uuid.UUID(int=uuid.UUID(self.f.thread).int+1))
        self.f.file = self.f.file.with_name(f"rollout-2026-12-12T10-00-00-{self.f.thread}.jsonl")
        two = self.draft("追加")
        with ThreadPoolExecutor(max_workers=2) as pool:
            jobs = [pool.submit(handler, "save_note", draft, self.root, self.f.home) for draft in (one, two)]
            results = [job.result() for job in jobs]
        self.assertEqual(sum(not result.isError for result in results), 1)
        timeline = self.call("list_versions", self.find("版本 "+self.key))
        self.assertEqual(timeline["total"], 2)
        self.assertEqual(self.original.read_bytes(), self.bytes)
        self.assertFalse(list(self.root.glob("*.lock")))

    def test_version_digest_and_fork(self):
        second = self.new()
        path = Path(second["path"])
        proof = self.find("版本 "+self.key)
        cursor = self.call("list_versions", proof)
        with path.open("ab") as stream:
            stream.write(b"\n")
        self.call("list_versions", proof, error=True, offset=1, expected_sha256=cursor["sha256"])
        duplicate_id = "a"*32
        copy = path.with_name(path.name.replace(second["record_id"], duplicate_id))
        copy.write_bytes(path.read_bytes().replace(second["record_id"].encode(), duplicate_id.encode()))
        self.call("list_versions", proof, error=True)
        self.call("prepare_revision", self.start("$save-discussion 追加 "+second["record_id"]), error=True)

    def test_tamper_gap_and_duplicate(self):
        second = self.new()
        latest = self.new("追加", second["record_id"])
        second_path = Path(second["path"])
        proof = self.find("版本 " + self.key)
        self.original.write_bytes(self.bytes+b"\n")
        self.call("list_versions", proof, error=True)
        self.original.write_bytes(self.bytes)
        duplicate = self.original.with_name("copy-"+self.key+".md")
        duplicate.write_bytes(self.bytes)
        self.call("list_versions", proof, error=True)
        duplicate.unlink()
        second_path.unlink()
        self.call("list_versions", proof, error=True)
        self.call("compare_versions", self.find("对比 "+latest["record_id"]), error=True)

    def test_ambiguous_and_malformed_target(self):
        fake = self.prefix + "0"*24
        file = self.original.with_name("another-"+fake+".md")
        file.write_bytes(self.bytes.replace(self.key.encode(), fake.encode()))
        self.call("prepare_revision", self.start("$save-discussion 追加 "+self.prefix), error=True)
        second = self.new(ident=self.key)
        Path(second["path"]).write_bytes(b"broken")
        self.call("prepare_revision", self.start("$save-discussion 追加 "+self.key), error=True)
        self.assertEqual(self.original.read_bytes(), self.bytes)

    def test_recipe_only_and_append_scope(self):
        proof = self.start("$save-discussion 追加 "+self.prefix+" 仅配方")
        self.call("prepare_revision", proof, error=True)
        proof = self.start("$save-discussion 续存 "+self.key+" 仅配方")
        base = self.call("prepare_revision", proof)
        self.assertEqual(base["markdown"], "")
        data = fixtures.data(proof)
        data.update(revision=dict(parent_token=base["parent_token"], change="配方调整"))
        with self.assertRaises(Refused):
            self.f.archive(data)
        data.update(kind="教程", scope="仅配方", steps=[], history=[], pending=[], summary="一轮")
        new = self.f.archive(data)
        self.assertNotIn("讨论历程", Path(new["path"]).read_text(encoding="utf-8"))

    def test_long_parent_and_diff_paging(self):
        large = fixtures.data(self.start("$save-discussion 长配方"))
        large["steps"] = ["甲"*5000, "乙"*5000]
        root = self.f.archive(large)
        proof = self.start("$save-discussion 续存 "+root["record_id"])
        first = self.call("prepare_revision", proof)
        self.assertIsNone(first["parent_token"])
        self.call("prepare_revision", proof, error=True, offset=first["next_offset"])
        last = self.call("prepare_revision", proof, offset=first["next_offset"], expected_sha256=first["sha256"])
        self.assertEqual((first["markdown"]+last["markdown"]).encode(), Path(root["path"]).read_bytes())
        data = fixtures.data(proof)
        data["revision"] = dict(parent_token=last["parent_token"], change="缩短")
        new = self.f.archive(data)
        proof = self.find("对比 "+new["record_id"])
        diff = self.call("compare_versions", proof)
        self.assertIsNotNone(diff["next_offset"])
        self.call("compare_versions", proof, error=True, offset=diff["next_offset"], expected_sha256="0"*64)
        rest = self.call("compare_versions", proof, offset=diff["next_offset"], expected_sha256=diff["sha256"])
        self.assertIn("乙"*5000, diff["diff"]+rest["diff"])

    def test_real_revision_stdio(self):
        asyncio.run(self.stdio())

    async def stdio(self):
        params = StdioServerParameters(command=fixtures.PY[0], args=[*fixtures.PY[1:],
            str(fixtures.SCRIPTS/"server.py"), "--root", str(self.root), "--home", str(self.f.home)])
        async with stdio_client(params) as (r,w):
            async with ClientSession(r,w) as client:
                info = await client.initialize()
                self.assertEqual(info.serverInfo.version, "1.5.0")
                proof = self.start("$save-discussion 追加 " + self.prefix)
                ready = await client.call_tool("prepare_revision", dict(activation=proof))
                data = fixtures.data(proof)
                data["summary"] = "补充第一周试读反馈。"
                data["revision"] = dict(parent_token=ready.structuredContent["parent_token"], change="试做")
                saved = await client.call_tool("save_note", data)
                self.assertFalse(saved.isError, saved.content)
                latest = saved.structuredContent["record_id"]
                result = await client.call_tool("list_versions", dict(activation=self.find("版本 "+self.prefix)))
                self.assertEqual(result.structuredContent["latest_id"], latest)
                diff = await client.call_tool("compare_versions", dict(activation=self.find("对比 "+latest)))
                self.assertIn("追加讨论", diff.structuredContent["diff"])


if __name__ == "__main__":
    unittest.main()
