"""Exercise the V0.1 format and V0.2 across different synthetic Codex threads."""
from pathlib import Path
import asyncio
import hashlib
import json
import os
import subprocess
import sys
import unittest
import uuid
from unittest.mock import patch

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
import yaml

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_v01 as fixtures

from check_context import Refused, inspect_session
from library import Read, Search, read, search
from server import handler

BASE = fixtures.PROJECT
PY = fixtures.PY


class Retrieval(unittest.TestCase):
    def setUp(self):
        fixture = self.f = fixtures.Session()
        fixture.setUp()
        self.addCleanup(fixture.doCleanups)
        self.home, self.root = fixture.home, fixture.root
        self.initial = fixture.probe().key
        self.note = fixture.archive(fixtures.data(self.initial))
        self.file = Path(self.note["path"])
        self.ident = self.note["record_id"]
        self.writer_file = fixture.file
        self.f.thread = str(uuid.UUID(int=uuid.UUID(fixture.thread).int+1))
        self.f.file = self.writer_file.with_name(f"rollout-2026-12-12T09-00-00-{self.f.thread}.jsonl")
        self.start()

    def start(self, phrase="专注阅读 复习 #学习 混合", *, count=0):
        self.f.make("$find-discussion " + phrase, count=count)
        self.key = inspect_session(self.home, self.f.thread, action="find").key

    def query(self, **kwargs):
        return search(Search(activation=self.key, **kwargs), root=self.root, home=self.home)

    def open_note(self, key=None, **kwargs):
        return read(Read(activation=self.key, record_id=key or self.ident, **kwargs),
                    root=self.root, home=self.home)

    def additional(self, *, key=None, title=None, date="2025-11", body=None):
        key = key or uuid.uuid4().hex
        folder = self.root/date
        folder.mkdir(exist_ok=True)
        text = (body if body is not None else self.file.read_text(encoding="utf-8"))
        text = text.replace(self.ident, key).replace("2026-12-12", date+"-12")
        if title:
            text = text.replace("专注阅读 · 每日复习计划", title)
        target = folder / f"示例-{key}.md"
        target.write_bytes(text.encode("utf-8"))
        return target

    def test_find_policy_and_fresh_chat(self):
        cfg = fixtures.SKILL.parent/"find-discussion/agents/openai.yaml"
        self.assertIs(yaml.safe_load(cfg.read_text("utf-8"))["policy"]["allow_implicit_invocation"], False)
        self.assertEqual(self.query(keywords=["专注阅读"])["total"], 1)
        with self.assertRaises(Refused):
            self.f.probe()

    def test_keyword_tag_and_kind(self):
        result = self.query(keywords=["专注阅读", "复习"], tags=["学习"], kind="混合")
        self.assertEqual(result["total"], 1)
        item = result["results"][0]
        self.assertIn("标签", item["matched_sections"])
        self.assertIn("标题", item["matched_sections"])
        self.assertNotIn("markdown", item)
        self.assertEqual(self.open_note(selection=item["selection"])["markdown"], self.file.read_text("utf-8"))
        self.start("学习 专注阅读 教程")
        self.assertEqual(self.query(tags=["学习","专注阅读"])["total"], 1)
        self.assertEqual(self.query(tags=["学"])["total"], 0)
        self.assertEqual(self.query(kind="教程")["total"], 0)
        self.assertEqual(self.query(keywords=["学习","教程"])["total"], 0)

    def test_normalization_and_meaning(self):
        self.start("４５ 分钟 阅读卡片 隔周自测")
        old = self.query(keywords=["45 分钟"])["results"][0]
        self.assertEqual(old["matched_sections"], ["讨论历程"])
        self.assertIn("45 分钟", old["snippet"])
        self.assertEqual(self.query(keywords=["阅读卡片"])["results"][0]["matched_sections"], ["材料与条件"])
        self.assertEqual(self.query(keywords=["隔周自测"])["results"][0]["matched_sections"], ["待验证"])

    def test_old_archive_bytes_and_partial_warning(self):
        # The published samples came from the same deterministic V0.1 fixture.
        # Keep the historical library separate from this run's copy of that id.
        self.root = self.home.parent / "V0.1"
        folder = self.root / "2026-12"
        folder.mkdir(parents=True)
        for name in ["example.md", "partial-example.md"]:
            blob = (BASE/"docs"/name).read_bytes()
            key = blob.decode().split("记录编号 "+chr(96))[1][:32]
            target = folder / ("示例-" + key + ".md")
            target.write_bytes(blob)
            self.start(key.upper())
            result = self.open_note(key.upper())
            status = "partial" if name.startswith("partial") else "no_obvious_gap"
            self.assertEqual(result["coverage"], status)
            self.assertEqual(result["sha256"], hashlib.sha256(blob).hexdigest())
            self.assertEqual(target.read_bytes(), blob)

    def test_direct_id_and_ambiguous_prefix(self):
        prefix = self.ident[:8]
        self.start("读 " + prefix)
        self.assertEqual(self.open_note(prefix)["record_id"], self.ident)
        self.additional(key=prefix+"a"*24)
        with self.assertRaisesRegex(Refused, "不唯一"):
            self.open_note(prefix)
        self.start(self.ident)
        self.assertEqual(self.open_note()["record_id"], self.ident)

    def test_no_library_creation_or_edits(self):
        empty = self.home.parent/"uncreated"
        result = search(Search(activation=self.key, keywords=["专注阅读"]), root=empty, home=self.home)
        self.assertEqual(result["total"], 0)
        self.assertFalse(empty.exists())
        stat = self.file.stat()
        self.writer_file.unlink()  # No previous session files are needed to retrieve a note.
        item = self.query(tags=["学习"])["results"][0]
        self.open_note(selection=item["selection"])
        self.assertEqual(self.file.stat().st_mtime_ns, stat.st_mtime_ns)
        self.assertEqual(list(self.root.rglob("*.*")), [self.file])

    def test_first_turn_restrictions_and_cancellation(self):
        for phrase in ["普通查找 专注阅读", "引文 $find-discussion 专注阅读", "$find-discussion",
                       "$find-discussion 取消", "$find-discussion 不要读取", "$find-discussion-extra 学习"]:
            self.f.make(phrase, count=0)
            with self.subTest(phrase=phrase), self.assertRaises(Refused):
                inspect_session(self.home, self.f.thread, action="find")
        self.f.make("[$find-discussion](C:/skill/SKILL.md) 专注阅读", count=0)
        self.key = inspect_session(self.home, self.f.thread, action="find").key
        self.assertEqual(self.query(keywords=["专注阅读"])["total"], 1)
        self.f.event("user_message", message="取消")
        with self.assertRaises(Refused):
            self.query(keywords=["专注阅读"])

    def test_cross_authority_and_unauthorized_conditions(self):
        with patch("library.candidates") as scan:
            with self.assertRaises(Refused):
                self.query(keywords=["无关资料"])
            with self.assertRaises(Refused):
                self.open_note()
            self.assertTrue(handler("search_notes", dict(activation=self.initial, keywords=["讨论"]),
                                    self.root, self.home).isError)
            scan.assert_not_called()
        with patch("archive.publish") as publish:
            self.assertTrue(handler("save_note", fixtures.data(self.key), self.root, self.home).isError)
            publish.assert_not_called()

    def test_private_titles_only(self):
        self.start("只列出标题 专注阅读 卡片 " + self.ident)
        result = self.query(keywords=["专注阅读"])
        self.assertTrue(result["title_only"])
        self.assertNotIn("selection", result["results"][0])
        self.assertEqual(self.query(keywords=["卡片"])["total"], 0)
        with self.assertRaises(Refused):
            self.open_note()

    def test_stale_selection_wrong_target_and_paging(self):
        other = self.additional()
        item = self.query(keywords=["专注阅读"], order="recent")["results"][0]
        ticket = item["selection"]
        first = self.open_note(selection=ticket, limit=100)
        self.assertEqual(first["next_offset"], 100)
        rest = self.open_note(selection=ticket, offset=100, expected_sha256=first["sha256"])
        self.assertEqual(first["markdown"]+rest["markdown"], self.file.read_text("utf-8"))
        with self.assertRaises(Refused):
            self.open_note(selection=ticket, offset=100)
        with self.assertRaises(Refused):
            self.open_note(other.stem[-32:], selection=ticket)
        self.file.write_bytes(self.file.read_bytes() + b"\nchange")
        with self.assertRaises(Refused):
            self.open_note(selection=ticket)
        self.start(self.ident)
        with self.assertRaises(Refused):
            self.open_note(offset=100, expected_sha256=first["sha256"])

    def test_ranking_and_pages(self):
        old = self.additional(title="阅读卡片制作")
        self.start("阅读卡片")
        one = self.query(keywords=["阅读卡片"], limit=1)
        self.assertEqual(one["results"][0]["record_id"], old.stem[-32:])
        two = self.query(keywords=["阅读卡片"], offset=one["next_offset"], limit=1)
        self.assertEqual(two["results"][0]["record_id"], self.ident)
        self.assertIsNone(two["next_offset"])
        self.assertEqual(self.query(keywords=["阅读卡片"], order="recent")["results"][0]["record_id"], self.ident)
        self.assertEqual(self.query(keywords=["阅读卡片"], offset=9)["results"], [])

    def test_bad_documents_skipped(self):
        extra = self.additional()
        extra.write_bytes(b"broken\xff")
        self.additional(body="私人无关文件")
        self.additional().write_bytes(b"x" * (2*1024*1024+1))
        outside = self.home/"elsewhere.md"
        outside.write_text("秘密", "utf-8")
        os.link(outside, extra.parent/("links-"+"c"*32+".md"))
        (self.root/"notes.md").write_bytes(self.file.read_bytes())
        result = self.query(tags=["学习"])
        self.assertEqual((result["skipped"], result["total"]), (4,1))
        self.assertNotIn("秘密", json.dumps(result, ensure_ascii=False))

    def test_duplicate_and_mismatched_id(self):
        self.additional(key=self.ident)
        self.assertEqual(self.query(tags=["学习"])["total"], 0)
        self.start(self.ident)
        with self.assertRaises(Refused):
            self.open_note()
        wrong = "1"*32
        self.additional(key=wrong).write_bytes(self.file.read_bytes())
        self.start(wrong)
        with self.assertRaises(Refused):
            self.open_note(wrong)

    def test_bound_inputs(self):
        for method, args in [
            ("search_notes", {}), ("search_notes", {"tags":[""]}), ("search_notes", {"limit":11,"tags":["学习"]}),
            ("search_notes", {"keywords":["学习"],"root":"C:/"}),
            ("read_note", {"record_id":"../secret"}), ("read_note", {"record_id":"x"*32}),
            ("read_note", {"record_id":self.ident, "limit":1000000}),
        ]:
            result = handler(method, dict(activation=self.key, **args), self.root, self.home)
            self.assertTrue(result.isError)
            self.assertNotIn("secret", result.content[0].text)

    def test_fresh_chat_over_stdio(self):
        scripts = fixtures.SCRIPTS
        proc = subprocess.run([*PY, str(scripts/"check_context.py"), "--find", "--mcp-version", "1.5.0"], check=True,
                               env={**os.environ,"CODEX_HOME":str(self.home),"CODEX_THREAD_ID":self.f.thread},
                               capture_output=True, timeout=15)
        proof = json.loads(proc.stdout)
        self.assertEqual(proof, {"activation":self.key,"operation":"find"})
        asyncio.run(self.stdio(scripts))

    async def stdio(self, scripts):
        params = StdioServerParameters(command=PY[0], args=[*PY[1:], str(scripts/"server.py"),
                                       "--root", str(self.root), "--home", str(self.home)])
        async with stdio_client(params) as (r,w):
            async with ClientSession(r,w) as client:
                await client.initialize()
                flags = {t.name:t.annotations.readOnlyHint for t in (await client.list_tools()).tools}
                self.assertEqual(flags, {"save_note":False,"search_notes":True,"read_note":True,
                                         "prepare_revision":True,"list_versions":True,"compare_versions":True,
                                         "read_topic":True,"read_sections":True,"save_patch":False,
                                         "check_version":True,"locate_skill":True})
                resp = await client.call_tool("search_notes", dict(activation=self.key,keywords=["复习","专注阅读"]))
                self.assertFalse(resp.isError, resp.content)
                found = resp.structuredContent["results"][0]
                result = await client.call_tool("read_note", dict(activation=self.key,record_id=found["record_id"],
                                                                 selection=found["selection"]))
                self.assertFalse(result.isError, result.content)
                self.assertEqual(result.structuredContent["sha256"], self.note["sha256"])
                self.assertIn("30 分钟", result.structuredContent["markdown"])
                self.f.event("task_complete")
                self.assertTrue((await client.call_tool("search_notes",
                                 dict(activation=self.key, keywords=["复习"]))).isError)


if __name__ == "__main__":
    unittest.main()
