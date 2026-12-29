"""V1.4 archive exercises. Synthetic Codex events and disposable libraries only."""
import asyncio
from hashlib import sha256
import json
from pathlib import Path
import shutil
import sys
import unittest
from unittest.mock import patch
import uuid

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_v01 as fixture
from check_context import inspect_session
from library import import_record, load
from server import handler


def advance(f, message):
    f.event("agent_message", phase="final_answer", message="确认。")
    f.event("task_complete")
    f.event("task_started", turn_id="synthetic-" + str(f.file.stat().st_size))
    f.event("user_message", message=message)


def benchmark():
    """Serialize every tool argument and corresponding MCP text exactly once."""
    f = fixture.Session()
    f.setUp()
    try:
        old = fixture.data(f.probe().key)
        old["steps"] = [f"第{i+1}轮复习前选一段短文，读完合上书复述三个要点，记录不确定之处。"
                        for i in range(45)]
        old["history"] = [dict(stage="待验证", detail=f"第{i+1}次试读后调整复习间隔，观察周末回忆情况。",
                               reason="对照当日学习记录与下一周自测结果，确认间隔是否合适。")
                          for i in range(100)]
        f.archive(old)
        other = f.root.with_name("局部资料库")
        shutil.copytree(f.root, other)
        advance(f, "结论补充每周复盘。")
        advance(f, "$save-discussion")
        key = f.probe().key
        review = dict(visible_questions=1, first_anchor="结论补充", last_anchor="结论补充")
        summary = old["summary"] + "每周复盘一次。"
        change = "在结论中明确复盘频率"
        logs = {"full": [], "patch": []}
        for mode, root in (("full", f.root), ("patch", other)):
            version = {"skill_version": "1.5.0"}
            response = handler("check_version", version, root, f.home)
            if response.isError or not response.structuredContent["compatible"]:
                raise AssertionError(response.content)
            logs[mode].append(dict(tool="check_version", request=json.dumps(version, ensure_ascii=False),
                                   response=response.content[0].text))

        def call(mode, tool, **kw):
            data = dict(kw, activation=key)
            response = handler(tool, data, f.root if mode == "full" else other, f.home)
            if response.isError:
                raise AssertionError(response.content)
            logs[mode].append(dict(tool=tool, request=json.dumps(data, ensure_ascii=False),
                                   response=response.content[0].text))
            return response.structuredContent

        whole = call("full", "prepare_revision")
        while whole["next_offset"] is not None:
            whole = call("full", "prepare_revision", offset=whole["next_offset"],
                         expected_sha256=whole["sha256"])
        full = call("full", "save_note", **dict(old, activation=key, summary=summary, coverage=review,
                    revision=dict(change=change, parent_token=whole["parent_token"])))
        catalog = call("patch", "prepare_revision", outline=True)
        piece = call("patch", "read_sections", outline_token=catalog["outline_token"], sections=["summary"])
        revised = call("patch", "save_patch", patch_token=piece["patch_token"], updates=dict(summary=summary),
                       coverage=review, change=change)
        if Path(full["path"]).read_bytes() != Path(revised["path"]).read_bytes():
            raise AssertionError("The two updates yielded different documents")
        return logs
    finally:
        f.doCleanups()


class Archive14(unittest.TestCase):
    def setUp(self):
        self.f = f = fixture.Session()
        f.setUp()
        self.addCleanup(f.doCleanups)
        self.root = f.root
        self.note = f.archive(fixture.data(f.probe().key))
        self.file = Path(self.note["path"])
        self.ident = self.note["record_id"]
        self.original = self.file.read_bytes()

    def another(self):
        f = self.f
        f.thread = str(uuid.UUID(int=uuid.UUID(f.thread).int+1))
        f.file = f.file.with_name(f"rollout-2026-12-12T10-00-00-{f.thread}.jsonl")

    def call(self, method, *, error=False, **kw):
        data = dict(kw, activation=self.key)
        result = handler(method, data, self.root, self.f.home)
        self.assertEqual(bool(result.isError), error, result.content)
        return result.structuredContent

    def find(self, name, fresh=True, error=False, **kw):
        if fresh:
            self.another()
            self.f.make("$find-discussion " + name, count=0)
        else:
            advance(self.f, "$find-discussion " + name)
        self.key = inspect_session(self.f.home, self.f.thread, action="find").key
        return self.call("read_topic", error=error, **kw)

    def start(self, command="", text="新结论每轮改为二十分钟。"):
        if text:
            advance(self.f, text)
        advance(self.f, "$save-discussion " + command)
        self.key = self.f.probe().key

    def read(self, *names, **kw):
        info = self.call("prepare_revision", outline=True, **kw)
        self.assertNotIn("markdown", info)
        self.assertNotIn("parent_token", info)
        return self.call("read_sections", outline_token=info["outline_token"], sections=list(names), **kw)

    def draft(self, **updates):
        result = self.read(*updates)
        return dict(patch_token=result["patch_token"], updates=updates, change="修订结论",
                    coverage=dict(visible_questions=1, first_anchor="新结论每", last_anchor="新结论每"))

    def receipt(self, data):
        self.f.write({"type":"response_item", "payload":{"type":"function_call_output",
            "output":json.dumps(data, ensure_ascii=False)}})

    def test_scoped_latest_no_borrowing(self):
        self.start()
        newest = self.call("save_patch", **self.draft(summary="最新版结论"))
        terms = {"仅结论":"最新版结论", "仅步骤":"三个要点", "决策历程":"最初建议", "待处理":"隔周自测"}
        for scope, needle in terms.items():
            row = self.find("每日复习计划 " + scope)
            self.assertEqual(row["record_id"], newest["record_id"])
            self.assertIn(needle, row["markdown"])
            self.assertNotIn("continuation", row)
            for other in set(terms.values()) - {needle}:
                self.assertNotIn(other, str(row))
            self.call("search_notes", error=True, keywords=["复习"])
            self.call("read_note", error=True, record_id=newest["record_id"])
            self.call("prepare_revision", error=True)
        all_text = self.find(newest["record_id"] + " 完整内容")["markdown"]
        self.assertTrue(all(term in all_text for term in terms.values()))
        self.assertNotIn("source_thread", all_text)
        self.find("继续讨论 " + self.ident, error=True)
        self.find("继续讨论 阅读 仅步骤 仅结论", error=True)
        self.find("继续讨论 阅读 只要标题", error=True)
        self.find("仅步骤", error=True)
        self.find("继续讨论 " + newest["record_id"][:10])

    def test_ambiguity_reads_only_headers(self):
        self.start("新建")
        self.f.archive(fixture.data(self.key))
        with patch("associations.load", wraps=load) as spy, patch("topics.history") as history:
            result = self.find("继续讨论 复习")
            self.assertEqual(result["total"], 2)
            self.assertTrue(all(k.kwargs["header_only"] for k in spy.call_args_list))
            history.assert_not_called()
        self.assertNotIn("continuation", result)
        self.assertNotIn("30 分钟", str(result))
        self.start()
        self.call("prepare_revision", error=True)
        self.call("save_note", error=True, **fixture.data(self.key))
        self.assertEqual(self.find("继续讨论 " + self.ident)["record_id"], self.ident)

    def test_continue_then_save_and_replay(self):
        found = self.find("继续讨论 《专注阅读 · 每日复习计划》")
        self.assertIn("隔周自测", found["markdown"])
        self.assertIn("时间过长容易分心", found["markdown"])
        self.assertIn("已采纳", found["markdown"])
        self.assertNotIn("最初建议", found["markdown"])
        self.receipt(found)
        self.start()
        ready = self.call("prepare_revision", outline=True)
        self.assertEqual((ready["boundary"], ready["prior_user_messages"]), ("继续讨论", 1))
        draft = self.draft(summary="试读每轮二十分钟。")
        revised = self.call("save_patch", **draft)
        self.assertEqual(revised["coverage"], "no_obvious_gap")
        self.assertEqual(revised["parent_id"], self.ident)
        self.assertEqual(self.call("save_patch", **draft)["status"], "already_saved")
        self.assertNotIn("resume14", Path(revised["path"]).read_text("utf8"))
        self.assertNotIn("新结论每轮", Path(revised["path"]).read_text("utf8"))
        self.start()
        self.assertEqual(self.call("prepare_revision", outline=True)["since_record"], revised["record_id"])

    def test_default_context_bounds_decisions_and_keeps_explicit_view_narrow(self):
        self.start()
        history = [dict(stage="已采纳", detail=f"决定{i}", reason=f"依据{i}") for i in range(7)]
        self.call("save_patch", **self.draft(history=history))
        context = self.find("继续讨论 复习")["markdown"]
        self.assertIn("依据4", context)
        self.assertNotIn("依据3", context)
        self.assertIn("决定6", context)
        self.assertEqual(context.count("已采纳"), 3)
        for scope in ("仅结论", "仅步骤", "待处理"):
            self.assertNotIn("依据", self.find("继续讨论 复习 " + scope)["markdown"])
        self.assertIn("依据0", self.find("复习 决策历程")["markdown"])
        self.start("续存 复习")
        self.call("save_patch", **self.draft(history=[dict(stage="AI 建议", detail="只是一项提议")]))
        self.assertIn("只是一项提议", self.find("继续讨论 复习")["markdown"])

    def test_only_explicit_completed_continue_can_link(self):
        self.find("复习 仅结论")
        self.start()
        self.assertEqual(self.call("prepare_revision")["operation"], "新建")
        first = self.find("继续讨论 复习")["continuation"]
        self.start()
        self.call("prepare_revision", error=True)
        self.assertEqual(self.call("prepare_revision", continuation=first)["parent"]["record_id"], self.ident)
        self.find("继续讨论 复习")
        self.start()
        self.call("prepare_revision", continuation=first, error=True)
        current = self.find("继续讨论 复习")["continuation"]
        self.f.event("turn_aborted")
        self.start()
        self.call("prepare_revision", continuation=current, error=True)
        self.receipt(self.find("继续讨论 复习"))
        self.start()
        self.file.write_bytes(self.original+b"\n")
        self.call("prepare_revision", error=True)

    def test_prior_receipt_and_checkpoint_edits(self):
        self.receipt(self.find("继续讨论 复习"))
        self.start()
        draft = self.draft(summary="更新")
        self.f.file.write_text(self.f.file.read_text("utf8").replace("继续讨论 复习", "继续讨论 阅读"), "utf8")
        self.call("save_patch", error=True, **draft)
        self.assertEqual(list(self.root.rglob("*.md")), [self.file])

    def test_forwarded_receipt_supersedes_earlier_choice(self):
        self.start("新建")
        other = self.f.archive(dict(fixture.data(self.key), title="第二个主题"))
        first = self.find("继续讨论 复习")
        self.receipt(first)
        advance(self.f, "这是关于复习的旧消息。")
        current = self.find("继续讨论 第二个主题", fresh=False)
        self.start()
        self.call("prepare_revision", continuation=first["continuation"], error=True)
        args = dict(continuation=current["continuation"])
        info = self.call("prepare_revision", outline=True, **args)
        self.assertTrue(info["warnings"])
        self.assertEqual(info["prior_user_messages"], 1)
        piece = self.read("summary", **args)
        result = self.call("save_patch", patch_token=piece["patch_token"], updates=dict(summary="进展"),
                           change="讨论进展", coverage=dict(visible_questions=None), **args)
        self.assertEqual(result["parent_id"], other["record_id"])
        self.start()
        self.call("prepare_revision", error=True, **args)

    def test_multi_topic_explicit_boundary(self):
        self.start("新建", text="第二个主题专供游泳。")
        other = self.f.archive(dict(fixture.data(self.key), title="游泳"))
        self.start()
        self.assertEqual(self.call("prepare_revision", outline=True)["operation"], "选择")
        self.start("续存 " + self.ident, text="")
        info = self.call("prepare_revision", outline=True)
        self.assertEqual((info["since_record"], info["prior_user_messages"]), (other["record_id"], 1))
        self.assertTrue(info["warnings"])
        revised = self.call("save_patch", **self.draft(summary="恢复阅读计划"))
        self.assertEqual(revised["topic_id"], self.ident)
        self.assertEqual(revised["coverage"], "partial")

    def test_replace_add_clear_preserve_and_noop(self):
        self.start()
        no_change = self.draft(summary=fixture.data(self.key)["summary"])
        self.assertEqual(self.call("save_patch", **no_change)["status"], "unchanged")
        draft = self.draft(summary="读二十分钟。\n## 改写历史", cautions=["计时"], pending=[])
        saved = self.call("save_patch", **draft)
        before = load(self.ident, self.file)
        after = load(saved["record_id"], Path(saved["path"]))
        self.assertEqual(after.parent_sha256, before.digest)
        self.assertEqual(self.file.read_bytes(), self.original)
        self.assertNotIn("## 待验证", after.body)
        self.assertIn("## 注意事项\n\n- 计时", after.body)
        self.assertNotIn("\n## 改写历史", after.body)
        self.assertIn(before.body.split("## 讨论历程")[1].split("## 待验证")[0].strip(), after.body)
        self.assertEqual(after.tags, before.tags)
        self.assertEqual(self.find("阅读 待处理")["missing"], True)

    def test_no_write_on_substitution_or_last_moment_changes(self):
        self.start()
        draft = self.draft(summary="更新")
        for updates in [dict(steps=["替换"]), dict(summary=None), {}, dict(title="注入"), dict(history=[]),
                        dict(summary="\x00")]:
            self.call("save_patch", error=True, **dict(draft, updates=updates))
        self.call("save_patch", error=True, **dict(draft, patch_token="a"*32))
        self.call("save_patch", error=True, **self.draft(history=[]))
        with patch("archive.os.fsync", side_effect=lambda *_: self.file.write_bytes(self.original+b"\n")):
            self.call("save_patch", error=True, **draft)
        self.call("save_patch", error=True, **draft)
        self.file.write_bytes(self.original)
        with patch("archive.os.fsync", side_effect=lambda *_: self.f.event("user_message", message="取消")):
            self.call("save_patch", error=True, **draft)
        self.assertEqual(list(self.root.rglob("*.md")), [self.file])
        self.assertFalse(list(self.root.rglob("*.part")))

    def test_import_and_appendix_retained(self):
        body = "## 当前结论\n\n旧结论\n\n## 讨论历程\n\n旧建议\n\n## 备注\n\n| 自由章节 |\n"
        old = import_record(self.root, title="园艺", kind="讨论", tags=[], source="手记", date="",
                            body=body, fingerprint=sha256(body.encode()).hexdigest())
        self.start("追加 " + old.record_id)
        data = fixture.data(self.key)
        info = self.call("prepare_revision", outline=True)
        self.assertEqual(info["markdown"], "")
        data.update(revision=dict(change="补记", parent_token=info["parent_token"]))
        newer = self.f.archive(data)
        self.start("续存 " + newer["record_id"])
        result = self.call("save_patch", **self.draft(summary="浇水"))
        doc = load(result["record_id"], Path(result["path"]))
        self.assertEqual(doc.coverage, "partial")
        self.assertIn("原对话未核验", doc.markdown)
        self.assertIn(load(newer["record_id"], Path(newer["path"])).body.split("旧结论")[1], doc.body)
        self.assertIn("三个要点", self.find("园艺 仅步骤")["markdown"])
        self.assertNotIn("自由章节", self.find("园艺 仅结论")["markdown"])

    def test_no_unsafe_fallback_and_signed_paging(self):
        self.file.write_bytes(self.original + "\n## 讨论历程\n\n重复\n".encode())
        self.start()
        self.assertTrue(self.call("prepare_revision", outline=True)["full_required"])
        self.assertIn("重复", self.call("prepare_revision")["markdown"])
        self.file.write_bytes(self.original + ("甲"*10000).encode())
        token = self.call("prepare_revision", outline=True)["outline_token"]
        args = dict(outline_token=token, sections=["pending"])
        page = self.call("read_sections", **args)
        self.assertNotIn("patch_token", page)
        self.assertNotIn("阅读卡片", page["markdown"])
        args.update(expected_sha256=page["sha256"], offset=page["next_offset"])
        self.call("read_sections", error=True, **args)
        args.update(page_token=page["page_token"])
        self.call("read_sections", error=True, **dict(args, offset=9000))
        self.assertIn("patch_token", self.call("read_sections", **args))
        self.start("续存 " + self.ident + " 仅配方")
        self.call("read_sections", error=True, **args)
        self.assertEqual(self.call("prepare_revision", outline=True)["markdown"], "")

    def test_benchmark_and_real_stdio(self):
        logs = benchmark()
        sizes = {mode:sum(len(row[k].encode()) for k in ("request", "response") for row in rows)
                 for mode, rows in logs.items()}
        self.assertLess(sizes["patch"], sizes["full"])
        self.start()
        async def check():
            params = StdioServerParameters(command=fixture.PY[0], args=[*fixture.PY[1:],
                str(fixture.SCRIPTS/"server.py"), "--root", str(self.root), "--home", str(self.f.home)])
            async with stdio_client(params) as (r, w):
                async with ClientSession(r, w) as client:
                    self.assertEqual((await client.initialize()).serverInfo.version, "1.5.0")
                    async def invoke(name, **kw):
                        response = await client.call_tool(name, dict(activation=self.key, **kw))
                        self.assertFalse(response.isError, response.content)
                        return response.structuredContent
                    catalog = await invoke("prepare_revision", outline=True)
                    result = await invoke("read_sections", sections=["summary"], outline_token=catalog["outline_token"])
                    new = await invoke("save_patch", patch_token=result["patch_token"], updates=dict(summary="新进展"),
                                       change="修订", coverage=dict(visible_questions=None))
                    self.find("继续讨论 " + new["record_id"])
                    self.assertIn("新进展", (await invoke("read_topic"))["markdown"])
        asyncio.run(check())


if __name__ == "__main__":
    if sys.argv[1:] == ["--benchmark"]:
        logs = benchmark()
        target = fixture.PROJECT/"build/archive14/benchmark.json"
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(json.dumps(logs, ensure_ascii=False, indent=2), encoding="utf8")
        print({mode: {k:sum(len(row[k].encode()) for row in rows) for k in ("request", "response")}
               for mode, rows in logs.items()})
    else:
        unittest.main()
