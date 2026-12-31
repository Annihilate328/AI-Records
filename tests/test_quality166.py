"""V1.6.6 desktop and designated ChatGPT regressions. Fictional data only."""
from contextlib import closing
from hashlib import sha256
from importlib.util import find_spec
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT/"tests"), str(ROOT/"skills/save-discussion/scripts")]
from chatgpt_import import BASE, import_selected
from check_context import Refused
from desk import files11
from desk.shelf import Shelf, hit_label, search_terms
from library import load
from revisions import Prepare, prepare


class Search166(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.old = files11.new(self.root, self.root, "通勤阅读计划", "3. 写下 3 个要点", ["练习", "周末"])
        self.tip = files11.revise(self.root, self.old, "3. 写下 2 个要点", "修订笔记")
        self.s = self.enterContext(closing(Shelf(self.root)))

    def test_handbook_phrase_matches_only_the_first_revision(self):
        for fts in {False, self.s.fts}:
            with self.subTest(fts=fts):
                self.s.fts = fts
                self.assertEqual(self.s.search("3 个要点")[0].version, 2)
                for q in ['"3 个要点"', "“3 个要点” 通勤", '通勤 "３   个要点"']:
                    hit, = self.s.search(q)
                    self.assertEqual(hit.record_id, self.old.record_id)
                    self.assertFalse(self.s.search(q, latest=True))
                    self.assertEqual(hit_label(hit, self.tip), "命中 V1 · 最新 V2")
                self.assertEqual(hit_label(self.tip, self.tip), "V2")
                self.assertEqual(hit_label(self.old, self.tip, lambda d: d.version+1), "命中 V2 · 最新 V3")
                self.assertFalse(self.s.search('修订笔记 "3 个要点"'))

    def test_phrases_do_not_join_distinct_fields(self):
        self.assertFalse(self.s.search('"通勤阅读计划 练习"'))
        self.assertFalse(self.s.search('"练习 周末"'))
        tags = {self.old.topic_id: ["中文", "作品", "甲 乙"]}
        self.assertFalse(self.s.search('“中文 作品”', extra_tags=tags))
        self.assertEqual(self.s.search('"甲 乙" “3 个要点”', extra_tags=tags)[0].version, 1)

    def test_terms_limits_and_literal_input(self):
        self.assertEqual(search_terms('阅读 “早上 15 分钟” 阅读 "Ａ B"'), ["阅读","早上 15 分钟","a b"])
        self.assertEqual(search_terms('早上 "练习'), ["早上", '"练习'])
        self.assertEqual(search_terms('""'), ['""'])
        for q in ("a\0b", " ".join(f'"第 {i} 条"' for i in range(25))):
            with self.assertRaises(ValueError):
                self.s.search(q)
        self.assertFalse(self.s.search('"OR *"'))
        self.assertFalse(self.s.search("“练习 3”"))
        self.assertEqual(len(self.s.search()), 1)

    def test_unknown_excludes_local_notes_and_includes_portable_files(self):
        (self.root/"卡片.md").write_text("---\nformat: ai-record/v1\ntitle: 卡片\nkind: 混合\n"
                                         "tags: []\n---\n## 当前结论\n\n通勤有座位。\n", encoding="utf8")
        self.s.refresh()
        self.assertEqual([x.title for x in self.s.search(mode="未核对")], ["卡片"])
        self.assertFalse(self.s.search(filters={"部分可核对"}))
        self.assertFalse(self.s.search(filters={"未核对", "笔记"}))

    @unittest.skipUnless(find_spec("PySide6"), "Use the desktop runtime")
    def test_phrase_highlight_and_filter_controls(self):
        from PySide6.QtCore import Qt
        from PySide6.QtWidgets import QApplication
        from desk.window import Preferences, Window
        app = QApplication.instance() or QApplication([])
        window = Window(self.root, Preferences())
        self.addCleanup(window.close)
        window.setAttribute(Qt.WA_DontShowOnScreen)
        window.resize(980, 590)
        window.show()
        window.query.setText("“3 个要点”")
        window.list_notes()
        app.processEvents()
        self.assertEqual(window.pane.doc.record_id, self.old.record_id)
        self.assertEqual(window.notes.item(0).data(Qt.UserRole+1)[3], "命中 V1 · 最新 V2")
        texts = [e.cursor.selectedText() for e in window.pane.view.extraSelections()]
        self.assertEqual(texts, ["3 个要点"])
        window.filter_btn.click()
        buttons = window.filter_panel.buttons
        for key in ("未核对", "部分可核对", "未核对"):
            buttons[key].click()
            self.assertEqual(window.filters, {key})
            self.assertEqual(window.notes.count(), 0)
        buttons["未核对"].click()
        self.assertEqual(window.notes.count(), 1)


class ChatGPT166(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.key = str(uuid4())
        self.url = BASE + self.key
        self.page = dict(thread=self.key, kind="chatgpt", order="newest_first", cursor=None,
                         next=None, more=False, turns=[str(uuid4())])
        self.data = dict(thread_id=self.key, title="虚构的旅行清单", tags=["装备"], answers=1,
                         pages=[self.page], body="## 当前结论\n\n带上地图", gaps="范围待核实")

    def save(self, **kwargs):
        return import_selected(self.root, self.url, **{**self.data, **kwargs})

    def test_same_turns_and_changed_summary_are_not_original_content_evidence(self):
        first = self.save()
        self.assertEqual(first["coverage"], "未核对")
        receipt = self.save(body="## 当前结论\n\n另一种总结", has_gap=True)
        self.assertEqual(receipt["record_id"], first["record_id"])
        self.assertEqual(receipt["comparison"], "未比对")
        self.assertIn("无法判断", receipt["notice"])
        self.assertIn("本轮报告", receipt["notice"])
        self.assertEqual(len(list(self.root.rglob("*.md"))), 1)

    def test_visible_hash_is_optional_and_never_replaces_existing_content(self):
        original = sha256(b"synthetic visible v1").hexdigest()
        changed = sha256(b"synthetic visible v2").hexdigest()
        first = self.save(visible_sha256=original, has_gap=False)
        for value, expected in ((original, "可见摘要相同"), (changed, "可见摘要不同"), (None, "未比对")):
            retry = self.save(visible_sha256=value)
            self.assertEqual(retry["comparison"], expected)
            self.assertEqual(retry["sha256"], first["sha256"])
            self.assertEqual(retry["status"], "已有记录")
        self.assertEqual(sha256(Path(first["path"]).read_bytes()).hexdigest(), first["sha256"])

    def test_third_and_later_versions_validate_every_footer_and_all_pages(self):
        one = self.save()
        turn = str(uuid4())
        self.page["cursor"] = turn
        self.data["pages"].insert(0, dict(self.page, next=turn, turns=[turn], more=True, cursor=None))
        for version in (2, 3, 4, 5):
            newest = self.data["pages"][0]
            if version > 2:
                newest["turns"].insert(0, str(uuid4()))
            result = self.save(answers=version, title="已改名", has_gap=False)
            self.assertEqual(result["version"], version)
            self.assertEqual(self.save(answers=version)["record_id"], result["record_id"])
            doc = load(result["record_id"], Path(result["path"]))
            self.assertEqual((doc.title, doc.topic_id), (self.data["title"], one["record_id"]))
        newest["turns"][1] = str(uuid4())
        with self.assertRaises(Refused):
            self.save()
        self.assertEqual(len(list(self.root.rglob("*.md"))), 5)

    def test_old_snapshot_and_gap_status_do_not_rely_on_free_text(self):
        first = self.save(gaps="部分可核对 · 早期内容缺失")
        path = Path(first["path"])
        old = path.read_bytes().replace("可见原文摘要 v1 / 未提供\n".encode(), b"")
        path.write_bytes(old)
        self.assertEqual(self.save()["comparison"], "未比对")
        self.page["turns"].insert(0, str(uuid4()))
        second = self.save(answers=2, has_gap=True, gaps="图片不可见")
        self.assertEqual(second["coverage"], "部分可核对")
        self.page["turns"].insert(0, str(uuid4()))
        self.assertEqual(self.save(answers=2, has_gap=False)["coverage"], "部分可核对")
        with closing(Shelf(self.root)) as shelf:
            self.assertFalse(shelf.errors)
            self.assertEqual(shelf.search(mode="未核对")[0].version, 1)
            self.assertFalse(shelf.search(mode="未核对", latest=True))
            self.assertEqual(shelf.search(filters={"外部导入", "部分可核对"})[0].version, 3)
            self.assertEqual(shelf.search(filters={"部分可核对"}, q="图片不可见")[0].version, 2)
        self.assertEqual(path.read_bytes(), old)

    def test_reject_bad_signals(self):
        for bad in (dict(visible_sha256="new"), dict(visible_sha256=23), dict(has_gap=1), dict(has_gap="no")):
            with self.assertRaises(Refused):
                self.save(**bad)
        self.assertFalse(list(self.root.iterdir()))

    def test_changed_snapshot_footer_blocks_both_retry_and_update(self):
        self.save()
        self.page["turns"].insert(0, str(uuid4()))
        path = Path(self.save(answers=2)["path"])
        altered = path.read_bytes().replace("来源快照 2 / ".encode(), "来源快照 1 / ".encode())
        path.write_bytes(altered)
        for add_turn in (False, True):
            if add_turn:
                self.page["turns"].insert(0, str(uuid4()))
            with self.assertRaisesRegex(Refused, "历史快照"):
                self.save()
        self.assertEqual(len(list(self.root.rglob("*.md"))), 2)
        self.assertEqual(path.read_bytes(), altered)

    def test_local_revision_and_append_blocked_without_disabling_chatgpt_updates(self):
        import test_v01 as fixture
        session = fixture.Session()
        session.setUp()
        self.addCleanup(session.doCleanups)
        first = self.save()
        for command in ("续存", "追加"):
            for prefix in (first["record_id"], self.data["title"]):
                session.make(f"$save-discussion {command} {prefix}")
                query = Prepare(activation=session.probe().key, outline=True)
                with self.assertRaisesRegex(Refused, "原 ChatGPT 链接"):
                    prepare(query, root=self.root, home=session.home)
        self.assertEqual(len(list(self.root.rglob("*.md"))), 1)
        self.page["turns"].insert(0, str(uuid4()))
        self.assertEqual(self.save()["version"], 2)
