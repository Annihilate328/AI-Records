"""Synthetic ai-record/v1 imports, manual saves and cross-format history."""
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

import yaml

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_v01 as fixture
from check_context import Refused, inspect_session
from library import has_record_header, import_record, load, parse
from revisions import history
from server import handler


class Archive12(unittest.TestCase):
    def setUp(self):
        self.session = fixture.Session()
        self.session.setUp()
        self.addCleanup(self.session.doCleanups)
        self.root = self.session.root

    def publish(self, title="通勤阅读计划", minutes=20, **kw):
        body = (f"## 当前结论\n\n阅读 {minutes} 分钟。\n\n## 讨论历程\n\n"
                "1. **AI 建议** 45 分钟。\n2. **已采纳** 缩短。\n   - 依据 通勤时间有限。\n"
                "\n## 附加章节\n\n| 甲 | 乙 |\n|---|---|\n| x | y |\n")
        args = dict(title=title, kind="混合", tags=["学习", "通勤"], source="外部示例", date="2025-10-11",
                    body=body, fingerprint=sha256((title + body).encode()).hexdigest())
        return import_record(self.root, **{**args, **kw})

    def tool(self, name, activation, **kw):
        response = handler(name, dict(activation=activation, **kw), self.root, self.session.home)
        self.assertFalse(response.isError, response.content)
        return response.structuredContent

    def find(self, name, prompt, **kw):
        self.session.make("$find-discussion " + prompt, count=0)
        key = inspect_session(self.session.home, self.session.thread, action="find").key
        return self.tool(name, key, **kw)

    def revise(self, parent, mode="续存"):
        self.session.make(f"$save-discussion {mode} {parent.record_id}")
        record = fixture.data(self.session.probe().key)
        prep = self.tool("prepare_revision", record["activation"])
        self.assertEqual(prep["parent"]["coverage"], parent.coverage)
        record["revision"] = dict(parent_token=prep["parent_token"], change="更新时长")
        if mode == "追加":
            self.assertEqual(prep["markdown"], "")
        else:
            self.assertIn(parent.title, prep["markdown"])
        saved = self.session.archive(record)
        return load(saved["record_id"], Path(saved["path"]))

    def test_generated_header_and_roundtrip(self):
        for kind in ["讨论", "教程", "混合"]:
            with self.subTest(kind=kind):
                self.session.make("$save-discussion 新建" + kind)
                record = fixture.data(self.session.probe().key)
                record.update(kind=kind, tags=["true", "A · B", "#选定", "2025-01-01", '"引号"'])
                if kind == "教程":
                    record["history"] = []
                elif kind == "讨论":
                    record.update(materials=[], steps=[])
                saved = self.session.archive(record)
                doc = load(saved["record_id"], Path(saved["path"]))
                fields = yaml.safe_load(doc.markdown.split("\n---\n")[0])
                self.assertEqual(fields["format"], "ai-record/v1")
                self.assertEqual((fields["kind"], fields["title"], fields["tags"]),
                                 (kind, doc.title, record["tags"]))
                self.assertEqual(fields["source"], "Codex")
                self.assertEqual(fields["record_id"], doc.record_id)
                self.assertEqual(doc.coverage, "no_obvious_gap")
                self.assertTrue(has_record_header(doc.markdown))
                self.assertTrue(doc.body.startswith("## 当前结论\n"))
                self.assertNotIn("activation", doc.markdown)

    def test_scoped_requests_cannot_widen(self):
        for text, flag, valid in [
            ("只保存最终教程", "tutorial_only", dict(kind="教程", scope="指定片段", history=[], pending=[])),
            ("只整理关于时间选择的讨论", "fragment_only", dict(kind="讨论", scope="指定片段", materials=[], steps=[])),
            ("保留完整的讨论历程", "require_history", {})]:
            with self.subTest(text=text):
                self.session.make("$save-discussion " + text)
                evidence = self.session.probe()
                self.assertTrue(evidence.report()[flag])
                record = fixture.data(evidence.key)
                invalid = dict(kind="教程", history=[]) if flag == "require_history" else {}
                with self.assertRaises(Refused):
                    self.session.archive({**record, **invalid})
                saved = self.session.archive({**record, **valid})
                doc = load(saved["record_id"], Path(saved["path"]))
                self.assertEqual("## 讨论历程" in doc.body, flag != "tutorial_only")
                self.assertEqual("## 操作步骤" in doc.body, flag != "fragment_only")

    def test_external_lookup_and_unknown_coverage(self):
        doc = self.publish()
        self.assertEqual(doc.scope, "外部导入")
        self.assertEqual((doc.source, doc.source_date), ("外部示例", "2025-10-11"))
        self.assertIn("原对话未核验", doc.markdown)
        self.assertTrue(doc.body.startswith("## 当前结论\n"))
        self.assertIn("| x | y |", doc.body)
        hit = self.find("search_notes", "通勤 #学习", keywords=["通勤"], tags=["学习"])["results"][0]
        self.assertEqual((hit["coverage"], hit["record_id"]), ("unknown", doc.record_id))
        seen = self.find("read_note", doc.record_id[:8], record_id=doc.record_id[:8])
        self.assertEqual(seen["markdown"], doc.markdown)
        self.assertEqual(seen["coverage"], "unknown")

    def test_external_history_and_snapshot(self):
        first = self.publish()
        extra = self.publish(minutes=21)
        self.assertNotEqual(first.topic_id, extra.topic_id)
        second = self.publish(minutes=25, parent=first)
        self.assertEqual(second.parent_sha256, first.digest)
        self.assertEqual(second.topic_id, first.topic_id)
        self.assertEqual((second.version, second.coverage), (2, "unknown"))
        with self.assertRaises(Refused):
            self.publish(minutes=30, parent=first)
        with self.assertRaises(Refused):
            self.publish(title="不同标题", parent=second)
        third = self.revise(second)
        self.assertEqual((third.version, third.coverage), (3, "partial"))
        self.assertIn("原对话未核验", third.markdown)
        result = self.find("compare_versions", "对比 " + third.record_id)
        self.assertIn("原对话未核验", result["diff"])
        self.assertIn("阅读 25 分钟", result["diff"])
        self.assertEqual(first.path.read_bytes(), first.markdown.encode())

    def test_external_append_and_legacy_cross_version(self):
        external = self.publish("通勤阅读: 规划")
        appended = self.revise(external, "追加")
        self.assertEqual(appended.title, external.title)
        self.assertEqual(appended.coverage, "partial")
        self.assertTrue(appended.body.startswith(external.body))
        self.assertIn("## 追加讨论 · V2", appended.body)
        blob = (fixture.PROJECT/"docs/example.md").read_bytes()
        key = blob.decode().split("记录编号 \x60")[1][:32]
        path = self.root/"2026-12"/f"原件-{key}.md"
        path.parent.mkdir(exist_ok=True)
        path.write_bytes(blob)
        old = load(key, path)
        self.assertTrue(has_record_header(old.markdown))
        updated = self.revise(old)
        self.assertIn("format: ai-record/v1", updated.markdown)
        self.assertEqual(updated.parent_sha256, old.digest)
        self.assertEqual(path.read_bytes(), blob)
        rows = self.find("list_versions", "版本 " + key)["versions"]
        self.assertEqual([d["version"] for d in rows], [1, 2])
        self.assertIn("diff", self.find("compare_versions", "对比 " + updated.record_id))

    def test_single_file_concurrent_and_repeat(self):
        def attempt(_):
            try:
                return self.publish()
            except Refused:
                return None
        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(attempt, range(2)))
        self.assertEqual(sum(bool(result) for result in results), 1)
        with self.assertRaisesRegex(Refused, "相同"):
            self.publish()
        self.assertEqual(len(list(self.root.rglob("*.md"))), 1)
        self.assertFalse(list(self.root.rglob("*.lock")))
        self.assertFalse(list(self.root.rglob("*.part")))

    def test_changed_parent_refused_before_rename(self):
        first = self.publish()
        def alter(_):
            first.path.write_bytes(first.markdown.encode() + b"\n")
        with patch("archive.os.fsync", side_effect=alter), self.assertRaises(Refused):
            self.publish(minutes=27, parent=first)
        self.assertEqual(list(self.root.rglob("*.md")), [first.path])
        self.assertFalse(list(self.root.rglob("*.part")))
        self.assertEqual(len(history(self.root, first.record_id)[0]), 1)

    def test_import_boundaries_and_header_damage(self):
        for malformed in [dict(date="2026-02-29"), dict(fingerprint="../path"), dict(source="x\ny"),
                          dict(title=" "), dict(tags=["x"*101]), dict(body="## 当前结论\n\n## 待验证\nx"),
                          dict(body="## 当前结论\n" + "超"*800000), dict(kind="其他")]:
            with self.subTest(key=list(malformed)), self.assertRaises(ValueError):
                self.publish(**malformed)
        self.assertFalse(self.root.exists())
        portable = "---\nformat: ai-record/v1\ntitle: 外部资料\nkind: 讨论\n---\n## 当前结论\n\n尚未决定。"
        self.assertFalse(has_record_header(portable))
        doc = self.publish(title="../示例: 文档", source="", date="")
        self.assertEqual(doc.path.parent.parent, self.root)
        self.assertNotIn(":", doc.path.name)
        self.assertFalse(doc.path.name.startswith("."))
        for old, new in [("原对话未核验", "未发现明显缺口"), ("ai-record/v1", "ai-record/v0"),
                         ("format:", "title:"), ("tags: ", "tags: !!python/object "),
                         ("记录编号", "用户编号"), ("record_id:", "x:")]:
            altered = doc.markdown.replace(old, new)
            self.assertTrue(has_record_header(altered))
            with self.assertRaises(ValueError):
                parse(doc.record_id, doc.path, altered.encode())


if __name__ == "__main__":
    unittest.main()
