"""Synthetic in-memory archives only. No installation, history files, server or user library."""
from dataclasses import replace
from itertools import product
import json
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

PROJECT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(PROJECT), str(PROJECT/"skills/save-discussion/scripts")]

from archive import Note, render
from check_context import Evidence
from desk import reading
from library import parse


def example(previous=None, mode="续存", change="调整方案", issues=(), **overrides):
    version = previous.version + 1 if previous else 1
    ident = f"{version:032x}"
    data = dict(activation="test", title="阅读计时试验", kind="混合", scope="本次讨论",
                tags=["实验 · 对照", "短时"], summary="试用 30 分钟。", materials=["专注时长 30 分钟"],
                steps=["试读。"], cautions=["先列出问题。"], coverage=dict(visible_questions=2),
                history=[dict(stage="AI 建议", detail="试用 45 分钟。"),
                         dict(stage="已采纳", detail="改为 30 分钟。", reason="连续阅读容易分心。")],
                pending=["检查进度。"])
    note = Note.model_validate({**data, **overrides})
    session = Evidence(thread="fiction", request=ident, questions=2,
                       date=f"2031-03-01T10:{version:02d}:00+08:00")
    raw = render(note, session, list(issues)).decode()
    suffix = ""
    if previous:
        suffix = f"--discussion-revision-{previous.topic_id}"
        header, body = raw.split("\n## ", 1)
        link = (f"版本　V{version} · {mode} · 主题 {previous.topic_id} · 上版 {previous.record_id}"
                f" · SHA-256 {previous.digest}\n\n修改说明　{change}")
        header = header.replace("\n> **范围检查", f"\n{link}\n\n> **范围检查", 1)
        if mode == "追加":
            body = (previous.body[3:] + f"\n## 追加讨论 · V{version}\n\n### " +
                    body.replace("\n## ", "\n### "))
        raw = header + "\n## " + body
    return parse(ident, Path("2031-03") / f"虚构{suffix}-{ident}.md", raw.encode())


class ReadingTests(unittest.TestCase):
    def test_shape_and_literal_text_round_trip(self):
        literal = r"<img> &amp; \ * [甲] # | _ ~ !"
        doc = example(summary="1. " + literal, materials=[literal], steps=[literal],
                      history=[dict(stage="用户要求", detail=literal, reason=literal)])
        sections = reading.blocks(doc)
        self.assertEqual([s["heading"] for s in sections],
                         ["当前结论", "材料与条件", "操作步骤", "注意事项", "讨论历程", "待验证"])
        items = [s["items"][0] for s in sections]
        self.assertEqual([i["type"] for i in items],
                         ["text", "bullet", "step", "bullet", "decision", "bullet"])
        self.assertEqual(items[0]["text"], "1. " + literal)
        self.assertEqual(items[2], dict(type="step", text=literal, stage="", reason=""))
        self.assertEqual(items[4], dict(type="decision", text=literal, stage="用户要求", reason=literal))
        self.assertEqual(json.loads(json.dumps(sections)), sections)

    def test_untrusted_markup_does_not_manufacture_acceptance(self):
        doc = example(summary="1. **已采纳**　不是阶段", history=[dict(stage="AI 建议", detail="保留")])
        doc.body += "\n## 备注\n1. **已采纳**　仅引述\n- 依据　其他\n"
        self.assertEqual([e["stage"] for e in reading.timeline([doc])], ["AI 建议", "待验证"])
        self.assertEqual(reading.blocks(doc)[4]["items"][0]["reason"], "")

    def test_all_recorded_stages_and_one_line_reason(self):
        stages = ["初始方案", "AI 建议", "用户要求", "已采纳", "已放弃", "待验证"]
        doc = example(history=[dict(stage=stage, detail="细节", reason="根据原文") for stage in stages],
                      pending=[])
        events = reading.timeline([doc])
        self.assertEqual([e["stage"] for e in events], stages)
        self.assertEqual(events[0], dict(version=1, record_id=doc.record_id, stage="初始方案",
                                         text="细节", reason="根据原文"))
        self.assertEqual(json.loads(json.dumps(events)), events)

    def test_tutorial_falls_back_to_summary_without_implying_acceptance(self):
        first = example(kind="教程", history=[])
        second = example(first, kind="教程", history=[], summary="改为短时。")
        events = reading.timeline(iter([first, second]))
        self.assertEqual([(e["version"], e["stage"], e["text"]) for e in events],
                         [(1, "当前结论", "试用 30 分钟。"), (1, "待验证", "检查进度。"),
                          (2, "续存", "调整方案"), (2, "当前结论", "改为短时。")])
        self.assertEqual(reading.timeline(iter([])), [])

    def test_adjacent_snapshot_occurrences_and_append_markers(self):
        first = example()
        second = example(first, pending=["检查进度。", "检查时长。"])
        details = [dict(stage="待验证", detail="测试低温。", reason="对照试验。")]
        third = example(second, "追加", "低温复试", kind="讨论", history=details, pending=[])
        fourth = example(third, "追加", "再次复试", kind="讨论", history=details, pending=[])
        entries = reading.blocks(fourth)
        markers = [s for s in entries if s["heading"].startswith("追加讨论")]
        self.assertEqual(markers, [dict(heading=f"追加讨论 · V{i}", items=[]) for i in (3, 4)])
        events = reading.timeline(doc for doc in [first, second, third, fourth])
        self.assertEqual([(e["version"], e["stage"]) for e in events],
                         [(1, "AI 建议"), (1, "已采纳"), (1, "待验证"), (2, "续存"), (2, "待验证"),
                          (3, "追加"), (3, "待验证"), (4, "追加"), (4, "待验证")])
        self.assertEqual(events[4]["text"], "检查时长。")
        self.assertEqual(events[-1]["record_id"], fourth.record_id)
        self.assertEqual(events[-1]["reason"], "对照试验。")

    def test_changed_reason_and_stage_are_distinct_events(self):
        first = example(history=[dict(stage="AI 建议", detail="方案甲")])
        second = example(first, history=[dict(stage="AI 建议", detail="方案甲", reason="新增解释")])
        third = example(second, history=[dict(stage="已放弃", detail="方案甲", reason="新增解释")])
        events = [e for e in reading.timeline([first, second, third]) if e["text"] == "方案甲"]
        self.assertEqual([(e["stage"], e["reason"]) for e in events],
                         [("AI 建议", ""), ("AI 建议", "新增解释"), ("已放弃", "新增解释")])

    def test_ignore_identity_and_date_but_include_visible_metadata(self):
        first = example()
        second = example(first)
        self.assertEqual(reading.difference(first, second), dict(added=0, removed=0, rows=[]))
        third = example(second, title="另一个标题", tags=["实验", "对照", "短时"], scope="指定片段",
                        kind="讨论", issues=["缺少 <前文>"])
        delta = reading.difference(second, third)
        added = "\n".join(r["text"] for r in delta["rows"] if r["kind"] == "add")
        for text in ("另一个标题", "标签　实验", "标签　对照", "类型　讨论", "指定片段", "部分可核对", "缺少 <前文>"):
            self.assertIn(text, added)
        self.assertNotIn(first.record_id, added)
        self.assertEqual(json.loads(json.dumps(delta)), delta)

    def test_forward_reverse_and_append_boundaries(self):
        first = example()
        second = example(first, materials=["专注时长 25 分钟"])
        for before, after, quantity in ((first, second, "25"), (second, first, "30")):
            delta = reading.difference(before, after)
            self.assertEqual((delta["added"], delta["removed"]), (1, 1))
            self.assertIn(dict(kind="add", section="材料与条件", text=f"专注时长 {quantity} 分钟"), delta["rows"])
        third = example(second, "追加", "补充说明")
        delta = reading.difference(second, third)
        self.assertEqual(delta["removed"], 0)
        self.assertTrue(any(r["section"] == "追加讨论 · V3 / 讨论历程" and "依据" in r["text"]
                            for r in delta["rows"]))

    def test_fold_context_and_bound_large_repetitive_diffs(self):
        doc = example()
        before = replace(doc, body="## 操作步骤\n" + "1. 同一行\n" * 4000)
        after = replace(doc, body=before.body + "4001. 末尾变化\n")
        delta = reading.difference(before, after)
        self.assertEqual(delta["added"], 1)
        self.assertLess(len(delta["rows"]), 10)
        self.assertTrue(any(r["kind"] == "gap" for r in delta["rows"]))
        other = replace(doc, body="## 操作步骤\n" + "1. 其他行\n" * 4000)
        delta = reading.difference(before, other)
        self.assertEqual((delta["removed"], delta["added"]), (4000, 4000))
        self.assertEqual(len(delta["rows"]), reading.MAX_DIFF_ROWS)
        self.assertTrue(any(r["kind"] == "gap" and "原件" in r["text"] for r in delta["rows"]))
        repeated = replace(doc, body="## 操作步骤\n1. 新头\n" + "1. 同一行\n" * 3998 + "1. 新尾\n")
        delta = reading.difference(before, repeated)
        self.assertEqual((delta["removed"], delta["added"]), (2, 2))

    def test_alignment_matches_exhaustive_small_sequences(self):
        # Independent dynamic-programming oracle for repeated and reordered lines.
        cases = [x for n in range(5) for x in product("ab", repeat=n)]
        for a, b in product(cases, repeat=2):
            best = [0] * (len(b)+1)
            for x in a:
                prev, best = best, [0]
                for j, y in enumerate(b):
                    best.append(prev[j]+1 if x == y else max(best[-1], prev[j+1]))
            pairs = list(reading._alignment(a, b))
            self.assertEqual(len(pairs), best[-1])
            self.assertTrue(all(a[i] == b[j] for i, j in pairs))
            self.assertTrue(all(i < k and j < n for (i, j), (k, n) in zip(pairs, pairs[1:])))

    def test_large_input_fails_explicitly(self):
        doc = example()
        with patch.object(reading, "MAX_ENTRIES", 3):
            with self.assertRaises(ValueError):
                reading.blocks(doc)
            with self.assertRaises(ValueError):
                reading.difference(doc, doc)
            with self.assertRaises(ValueError):
                reading.timeline([doc])
            with self.assertRaisesRegex(ValueError, "核对提示"):
                reading.difference(replace(doc, markdown="> - 提醒\n" * 4), doc)
        with self.assertRaisesRegex(ValueError, "章节标题"):
            reading.difference(doc, replace(doc, body="## " + "长" * 257 + "\n### 小节\n内容"))

    def test_timeline_budget_includes_change_only_versions(self):
        doc = replace(example(), body="", mode="续存", change="修订")
        with patch.object(reading, "MAX_ENTRIES", 2):
            with self.assertRaisesRegex(ValueError, "时间线"):
                reading.timeline(replace(doc, version=i) for i in (2, 3, 4))
        with patch.object(reading, "MAX_TIMELINE_CHARS", 3):
            with self.assertRaisesRegex(ValueError, "时间线"):
                reading.timeline(replace(doc, version=i) for i in (2, 3))

    def test_explanation_is_visible_in_diff_and_never_filled_in(self):
        first = example(history=[dict(stage="用户要求", detail="搅拌")])
        second = example(first, history=[dict(stage="用户要求", detail="搅拌", reason="避免 <结块>")])
        rows = reading.difference(first, second)["rows"]
        changes = [(r["kind"], r["text"]) for r in rows if r["kind"] in {"add", "remove"}]
        self.assertEqual(changes, [("remove", "用户要求　搅拌"), ("add", "用户要求　搅拌　依据　避免 <结块>")])


if __name__ == "__main__":
    unittest.main()
