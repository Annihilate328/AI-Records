"""Scoped reads on temporary copies of bundled records and synthetic conversations."""
from hashlib import sha256
from pathlib import Path
import shutil
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_archive14
from associations import _index
from check_context import Refused
from library import import_record, load
from sections import excerpts


class Sections141(unittest.TestCase):
    def setUp(self):
        self.case = test_archive14.Archive14()
        self.case.setUp()
        self.addCleanup(self.case.doCleanups)

    def test_all_sample_topics_and_receipts(self):
        case = self.case
        shutil.copytree(test_archive14.fixture.PROJECT / "desk/samples", case.root, dirs_exist_ok=True)
        originals = {p: p.read_bytes() for p in case.root.rglob("*.md")}
        latest = [group[-1] for group in _index(case.root, "").values()
                  if group[-1].record_id != case.ident]
        self.assertEqual(len(latest), 8)
        for item in latest:
            with self.subTest(topic=item.title):
                ident = item.record_id
                body = load(ident, item.path).body
                summary = body.partition("\n## ")[0].rstrip()
                limited = case.find(ident + " 仅结论")
                resume = case.find("继续讨论 " + ident)
                for result in (limited, resume):
                    self.assertEqual(result["record_id"], ident)
                    self.assertFalse(result["missing"])
                    self.assertIsNone(result["next_offset"])
                    self.assertIn(summary, result["markdown"])
                    if "### 结论与进展" in body:
                        extra = body.split("### 结论与进展")[1].split("\n### ")[0].strip()
                        self.assertIn("## 追加讨论 · V3\n\n### 结论与进展\n\n" + extra, result["markdown"])
                self.assertNotIn("continuation", limited)
                self.assertNotIn("## 讨论历程", limited["markdown"])
                self.assertTrue(resume["continuation"])
                self.assertEqual(case.find(ident + " 完整内容")["markdown"], body)
        self.assertEqual(originals, {p: p.read_bytes() for p in case.root.rglob("*.md")})

    def test_nested_steps_read_and_full_review(self):
        case = self.case
        steps = ("## 操作步骤\n\n### 准备\n\n1. 准备甲纸。\n\n#### 辅助\n\n先画线。"
                 "\n\n### 完成\n\n2. 写下乙文。")
        body = "## 当前结论\n\n纸面演练。\n\n" + steps + "\n\n## 待验证\n\n- 检查效果。\n"
        doc = import_record(case.root, title="纸面演练", kind="教程", tags=[], source="手记", date="",
                            body=body, fingerprint=sha256(body.encode()).hexdigest())
        result = case.find("继续讨论 " + doc.record_id + " 仅步骤")
        self.assertFalse(result["missing"])
        self.assertEqual(result["markdown"], steps)
        case.receipt(result)
        case.start()
        outline = case.call("prepare_revision", outline=True)
        self.assertTrue(outline["full_required"])
        self.assertNotIn("outline_token", outline)
        self.assertIn(body, case.call("prepare_revision")["markdown"])

    def test_legacy_update_keeps_appendix_and_rejects_duplicate_summary(self):
        case = self.case
        base = case.original.decode().replace("## 当前结论", "## 目标与做法")
        appendix = "## 追加讨论 · V2\n\n### 结论与进展\n\n保留追加的结论。\n"
        case.file.write_bytes((base + "\n" + appendix).encode())
        case.start()
        self.assertIn("## 目标与做法", case.read("summary")["markdown"])
        self.assertNotIn("保留追加", case.read("summary")["markdown"])
        draft = case.draft(summary="更新主结论。")
        case.file.write_bytes((base + "\n## 结论与进展\n\n第二份。\n").encode())
        self.assertTrue(case.call("prepare_revision", outline=True)["full_required"])
        case.call("save_patch", error=True, **draft)
        self.assertEqual(list(case.root.rglob("*.md")), [case.file])
        case.file.write_bytes((base + "\n" + appendix).encode())
        result = case.call("save_patch", **draft)
        doc = load(result["record_id"], Path(result["path"]))
        self.assertTrue(doc.body.startswith("## 当前结论\n\n更新主结论。"))
        self.assertTrue(doc.body.endswith(appendix))

    def test_nested_fields_cannot_select_an_unrelated_example(self):
        body = ("## 备注\n### 结论与进展\n示例结论\n#### 操作步骤\n示例步骤\n"
                "## 追加讨论 · V2\n### 附注\n#### 目标与做法\n示例目标\n"
                "### 操作步骤\n#### 当天\n按时出发\n### 待处理\n#### 晚上\n完成检查\n"
                "# 追加讨论 · V3\n### 操作步骤\n无效追加\n")
        self.assertEqual(excerpts(body, "仅结论"), "")
        self.assertEqual(excerpts(body, "仅步骤"), "## 追加讨论 · V2\n\n### 操作步骤\n#### 当天\n按时出发")
        self.assertEqual(excerpts(body, "待处理"), "## 追加讨论 · V2\n\n### 待处理\n#### 晚上\n完成检查")

    def test_fences_and_nested_examples_cannot_supply_decisions(self):
        for fence in ("~", "\x60"):
            with self.subTest(fence=fence):
                sample = (f"{fence*4}md\n{fence*3}\n## 操作步骤\n1. **已采纳** 示例\n"
                          f"- 依据 示例依据\n{fence*5}\n")
                body = ("## 决策历程\n" + sample + "1. **已采纳** 实际决定\n- 依据 实际理由\n"
                        "### 格式示例\n2. **已采纳** 示例决定\n## 附注\n不要读取\n")
                self.assertEqual(excerpts(body, "仅步骤"), "")
                self.assertEqual(excerpts(body, "决策历程"), body.split("## 附注")[0].rstrip())
                context = excerpts(body, "继续讨论")
                self.assertIn("实际决定", context)
                self.assertIn("实际理由", context)
                self.assertNotIn("示例", context)
                with self.assertRaises(Refused):
                    excerpts(body + fence*3, "决策历程")


if __name__ == "__main__":
    unittest.main()
