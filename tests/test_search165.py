"""Combined shelf filters against a temporary library of fictional records."""
from contextlib import closing
from hashlib import sha256
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT/"skills/save-discussion/scripts")]
from desk import files11, portable
from desk.shelf import Shelf


class CombinedSearch(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(TemporaryDirectory()))
        self.first, self.last = "a" * 32, "b" * 32
        jan, mar = root/"2025-01", root/"2025-03"
        jan.mkdir()
        mar.mkdir()
        old = (f"# A 远足\n\n**讨论** · 2025-01-05T12:00:00+00:00 · Codex · 本次讨论\n\n"
               f"记录编号 `{self.first}`\n\n标签　山路 · 徒步\n\n"
               "> **范围检查 · 部分可核对**\n\n## 当前结论\n\n松林入口\n- [ ] 核实坡度\n").encode()
        (jan/f"远足-{self.first}.md").write_bytes(old)
        (mar/f"远足--discussion-revision-{self.first}-{self.last}.md").write_text(
            f"# A 远足\n\n**教程** · 2025-03-05T12:00:00+00:00 · Codex · 本次讨论\n\n"
            f"记录编号 `{self.last}`\n\n标签　河岸 · 徒步\n\n"
            f"版本　V2 · 续存 · 主题 {self.first} · 上版 {self.first} · SHA-256 {sha256(old).hexdigest()}\n\n"
            "修改说明　调整路线\n\n> **范围检查 · 未发现明显缺口**\n\n## 当前结论\n\n石桥入口\n",
            encoding="utf8")
        (root/"装备.md").write_text(
            "---\ntitle: C 装备\ndate: 2025-02-01\ntags: [徒步]\n---\n- [ ] 备水\n", encoding="utf8")
        (root/"交通.md").write_text(
            "---\nformat: ai-record/v1\ntitle: B 交通\ndate: 2025-04-01\nkind: 混合\n"
            "tags: [徒步]\n---\n## 当前结论\n\n- [ ] 确认车次\n", encoding="utf8")
        self.s = self.enterContext(closing(Shelf(root)))
        self.assertFalse(self.s.errors)
        self.note, = self.ids("装备")
        self.bus, = self.ids("交通")

    def ids(self, *args, **kwargs):
        return [d.record_id for d in self.s.search(*args, **kwargs)]

    def test_kinds_are_alternatives_and_statuses_intersect(self):
        selected = frozenset({"讨论", "混合", "笔记", "待验证"})
        self.assertEqual(self.ids(filters=selected), [self.bus, self.note, self.first])
        self.assertEqual(self.ids(filters=selected | {"部分可核对"}), [self.first])
        self.assertEqual(self.ids(filters=selected | {"多版本"}), [self.first])
        self.assertEqual(self.ids(filters=selected | {"外部导入"}), [self.bus])
        self.assertEqual(self.ids(filters=selected | {"外部导入", "部分可核对"}), [])

    def test_conditions_cannot_be_pooled_across_revisions(self):
        conditions = {"讨论", "教程", "多版本", "待验证", "部分可核对"}
        self.assertEqual(self.ids("入口", filters=conditions), [self.first])
        self.assertEqual(self.ids("入口", filters=conditions, latest=True), [])
        for options in (dict(q="石桥"), dict(tags=["河岸"]), dict(folder="2025-03"),
                        dict(q="松林 石桥"), dict(tags=["山路", "河岸"])):
            with self.subTest(options=options):
                self.assertEqual(self.ids(filters=conditions, **options), [])
        self.assertEqual(self.ids(filters={"教程", "待验证"}), [])
        self.assertEqual(self.ids(filters={"教程", "部分可核对"}), [])
        self.assertEqual(self.ids(filters={"教程", "讨论", "多版本"}), [self.last])

    def test_topic_tags_keywords_and_scope(self):
        options = dict(filters={"讨论", "笔记", "待验证"}, topics={self.first, self.note},
                       tags=["徒步", "WEEKEND"], extra_tags={self.first: ["Ｗｅｅｋｅｎｄ"]})
        self.assertEqual(self.ids("weekend 松林", folder="2025-01", **options), [self.first])
        self.assertEqual(self.ids("weekend 石桥", **options), [])
        self.assertEqual(self.ids("weekend 松林 石桥", **options), [])
        self.assertEqual(self.ids("weekend", **options), [self.first])
        self.assertEqual(self.ids(filters={"待验证"}, topics={self.note}), [self.note])
        self.assertEqual(self.ids(filters={"待验证"}, topics=set()), [])

    def test_external_import_with_multiple_versions(self):
        def draft(kind, text):
            return portable.parse(f"---\nformat: ai-record/v1\ntitle: 车票\nkind: {kind}\n"
                                  f"tags: [交通]\n---\n## 当前结论\n\n{text}\n")
        old = portable.save(self.s, draft("教程", "- [ ] 预约座位"))
        new = portable.save(self.s, draft("讨论", "已购票"), old)
        self.s.refresh()
        options = {"外部导入", "多版本"}
        self.assertEqual(self.ids(filters=options), [new.record_id])
        self.assertEqual(self.ids(filters=options | {"待验证"}), [old.record_id])
        self.assertEqual(self.ids(filters=options | {"讨论", "待验证"}), [])
        self.assertEqual(self.ids("预约", filters=options, latest=True), [])

    def test_portable_source_is_checked_per_revision(self):
        original = self.s.current(self.s.docs[self.bus])
        plain = files11.revise(self.s.root, original, "步行到站", "改为普通笔记")
        self.s.refresh()
        self.assertFalse(self.s.errors)
        self.assertEqual(self.ids("步行"), [plain.record_id])
        selected = {"外部导入", "混合", "多版本"}
        self.assertEqual(self.ids(filters=selected), [self.bus])
        self.assertEqual(self.ids("步行", filters=selected), [])
        self.assertEqual(self.ids(filters=selected, latest=True), [])

    def test_recent_honors_read_order_and_matching_revision(self):
        recent = [self.first, self.bus, self.last]
        selected = {"讨论", "教程", "笔记", "混合"}
        self.assertEqual(self.ids(recent=recent, filters=selected), [self.first, self.bus])
        self.assertEqual(self.ids(recent=recent, filters=selected, latest=True), [self.bus, self.last])
        self.assertEqual(self.ids(recent=recent, filters={"教程", "混合"}), [self.bus, self.last])
        self.assertEqual(self.ids(recent=[self.last], filters={"待验证"}), [])
        self.assertEqual(self.ids(recent=[], filters=selected), [])

    def test_order_and_legacy_mode(self):
        selected = {"讨论", "笔记", "混合", "教程"}
        self.assertEqual(self.ids(filters=selected), [self.bus, self.last, self.note])
        self.assertEqual(self.ids(filters=selected, order="最早更新"), [self.note, self.last, self.bus])
        self.assertEqual(self.ids(filters=selected, order="按标题"), [self.last, self.bus, self.note])
        for value in selected | {"多版本", "部分可核对", "待验证", "外部导入"}:
            with self.subTest(value=value):
                self.assertEqual(self.ids("", value), self.ids(filters={value}))
        self.assertEqual(self.ids("", "多版本", ["徒步"], filters={"待验证"}), [self.first])
        self.assertEqual(self.ids(mode="教程", filters={"笔记"}), [self.last, self.note])
