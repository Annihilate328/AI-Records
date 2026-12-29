"""Fictional Markdown archives and disposable Qt libraries only."""
from dataclasses import replace
from hashlib import sha256
from importlib.util import find_spec
from pathlib import Path
from shutil import copytree
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from uuid import uuid4

if not find_spec("PySide6"):
    raise unittest.SkipTest("Use the desktop environment for Qt")

BASE = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(BASE), str(BASE/"skills/save-discussion/scripts")]
from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import QApplication, QComboBox, QDialog, QMessageBox

import archive
import associations
import library
import revisions
from check_context import Refused
from desk import comparison, files11, formatting, restore
from desk.shelf import Shelf, Stale
from desk.theme import palette
from desk.window import Window, Preferences, SAMPLES


class RestoreTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))/"合成资料"
        self.root.mkdir()

    def shelf(self):
        shelf = Shelf(self.root)
        self.addCleanup(shelf.close)
        return shelf

    def archive(self, body, parent=None, *, missing=False, linked=False, title="通勤阅读"):
        stamp = "2026-01-02T13:09:07+11:00"
        key = uuid4().hex
        link = dict(source_thread="7"*64, source_checkpoint="8"*64) if linked else {}
        lines = archive.record_header(record_id=key, title=title, kind="讨论", tags=["交通"],
                                      date=stamp, scope="本次讨论", source="Codex", **link)
        suffix = ""
        if parent:
            suffix = "--discussion-revision-" + parent.topic_id
            lines += ["", f"版本　V{parent.version+1} · 续存 · 主题 {parent.topic_id} · 上版 {parent.record_id}"
                      f" · SHA-256 {parent.digest}", "", "修改说明　调整计划"]
        if missing:
            lines += ["", "> **范围检查 · 部分可核对**", "> - 缺少两条历史记录"]
        else:
            lines += ["", "> **范围检查 · 未发现明显缺口**"]
        data = "\n".join([*lines, "", body]).encode()
        path, _ = archive.publish(archive.directory(self.root, stamp[:7]), title, key, data, suffix=suffix)
        return library.load(key, path)

    def external(self, plan, parent=None):
        body = f"## 当前结论\n\n{plan}\n\n## 提醒\n\n今天{plan}\n"
        return library.import_record(self.root, title="阅读", kind="混合", tags=["随手记"],
                                     body=body, source="外部笔记", date="2024-10-05",
                                     fingerprint=sha256(body.encode()).hexdigest(), parent=parent)

    def test_local_restore_full_then_section_keeps_original_files(self):
        a = files11.new(self.root, self.root, "随记", "## 方案\r\n\r\n旧\r\n### 项目\r\n一\r\n## 备注\r\n首版", ["测试"])
        b = files11.revise(self.root, a, "## 方案\n新\n### 项目\n二\n## 备注\n最新版", "修订")
        originals = {d.path: d.path.read_bytes() for d in (a, b)}
        s = self.shelf()
        c = restore.restore(s, s.docs[a.record_id], s.docs[b.record_id])
        self.assertEqual((c.version, c.body, c.parent_sha256), (3, a.body, b.digest))
        s.refresh()
        d = restore.restore(s, b, c, "方案")
        self.assertEqual(d.body, "## 方案\n新\n### 项目\n二\n## 备注\r\n首版")
        self.assertEqual(d.parent_id, c.record_id)
        self.assertIn("V2", d.change)
        self.assertIn("方案", d.change)
        s.refresh()
        self.assertEqual(len(list(s.family(a.topic_id))), 4)
        self.assertRaises(Refused, restore.restore, s, b, d, "方案")
        for path, blob in originals.items():
            self.assertEqual(blob, path.read_bytes())

    def test_deleted_section_and_code_or_quotation_heading(self):
        body = "# 日记\n\n~~~\n## 目标\n~~~\n\n> ## 目标\n\n## 目标\n旧目标\n\n## 其他\n旧"
        a = files11.new(self.root, self.root, "日记", body, [])
        b = files11.revise(self.root, a, "# 日记\n\n## 其他\n新", "删除目标")
        c = restore.restore(self.shelf(), a, b, "目标")
        self.assertEqual(c.body, "# 日记\n\n## 其他\n新\n\n## 目标\n旧目标\n\n")

    def test_same_title_ambiguous_or_changed_structure_refused(self):
        a = files11.new(self.root, self.root, "备忘", "## 目标\n旧\n## 目标\n另一个", [])
        b = files11.revise(self.root, a, "## 目标\n新", "去重")
        self.assertEqual([], restore.choices(a, b))
        s = self.shelf()
        self.assertRaises(Refused, restore.restore, s, a, b, "目标")
        self.assertRaises(Refused, restore.restore, s, a, b, "不存在")
        with self.assertRaises(Refused):
            restore._replace("## 目标\n~~~\n未闭合", "## 目标\n新\n## 其他\n不要覆盖", "目标")
        with self.assertRaises(Refused):
            restore._replace("### 目标\n拟定", "## 目标\n新", "目标")
        self.assertEqual(2, len(list(self.root.glob("*.md"))))

    def test_managed_partial_links_and_newest_parent(self):
        a = self.archive("## 当前结论\n旧\n\n## 附件\n保留旧版\n", missing=True, linked=True)
        b = self.archive("## 当前结论\n新\n\n## 附件\n最新版\n", a, title="新计划")
        s = self.shelf()
        c = restore.restore(s, a, b, "当前结论")
        self.assertEqual(c.body, "## 当前结论\n旧\n\n## 附件\n最新版\n")
        self.assertEqual((c.title, c.parent_id, c.parent_sha256, c.coverage),
                         (b.title, b.record_id, b.digest, "partial"))
        self.assertIn("缺少两条历史记录", c.markdown)
        self.assertFalse(c.source_thread or c.source_checkpoint)
        self.assertEqual(associations.list_links(self.root, a.topic_id)[0]["record_id"], a.record_id)
        associations.unlink(self.root, a.topic_id, a.source_thread, a.record_id)
        s.refresh()
        d = restore.restore(s, a, c)
        self.assertEqual((d.version, d.title, d.body), (4, a.title, a.body))
        self.assertEqual(associations.list_links(self.root, a.topic_id), [])
        family, tip, _ = revisions.history(self.root, d.record_id)
        self.assertEqual((len(family), tip.digest), (4, sha256(d.path.read_bytes()).hexdigest()))
        self.assertRaises(Refused, restore.restore, s, b, c)

    def test_legacy_appendices_qualified_sections_and_reverse_comparison(self):
        copytree(SAMPLES, self.root, dirs_exist_ok=True)
        s = self.shelf()
        chain = next(v for v in s.groups.values() if len(v) == 3)
        old, tip = s.pair(chain[0].topic_id, 0, 2)
        stats, blocks = comparison.compare(old, tip)
        self.assertEqual(stats["modified"], 2)
        self.assertEqual(blocks[0].counts["modified"], 1)
        self.assertEqual(stats["added"], comparison.compare(tip, old)[0]["removed"])
        html = formatting.diff_html(old, tip, True, False)
        self.assertIn("追加讨论", html)
        self.assertNotIn("空行", html)
        section = next(p for p in restore.choices(old, tip) if p.title == "讨论历程")
        before = tip.path.read_bytes()
        result = restore.restore(s, old, tip, section.path)
        self.assertEqual((result.version, result.parent_sha256), (4, tip.digest))
        self.assertEqual(result.body.split("## 追加讨论")[1], tip.body.split("## 追加讨论")[1])
        self.assertEqual(before, tip.path.read_bytes())
        self.assertTrue(result.markdown.startswith("---\nformat: ai-record/v1"))

    def test_local_parent_changes_during_publication(self):
        a = files11.new(self.root, self.root, "本地", "第一版", [])
        b = files11.revise(self.root, a, "第二版", "修订")
        s = self.shelf()
        original = files11._publish
        def race(root, path, data, verify):
            a.path.write_bytes(a.path.read_bytes() + b"\n")
            return original(root, path, data, verify)
        with patch.object(files11, "_publish", side_effect=race):
            self.assertRaises(Refused, restore.restore, s, a, b)
        self.assertEqual(2, len(list(self.root.glob("*.md"))))

    def test_external_and_mixed_keep_source_warnings(self):
        a = self.external("读五页")
        b = self.external("读八页", a)
        s = self.shelf()
        c = restore.restore(s, a, b, "当前结论")
        self.assertIn("今天读八页", c.body)
        self.assertEqual((c.source, c.coverage, c.source_date), (b.source, "unknown", b.source_date))
        self.assertIn(library.UNVERIFIED, c.markdown)
        d = self.archive("## 当前结论\n新版", c, missing=True, linked=True)
        s.refresh()
        e = restore.restore(s, a, d)
        self.assertIn("原对话未核验", e.markdown)
        self.assertIn("缺少两条历史记录", e.markdown)
        self.assertEqual((e.coverage, e.body), ("partial", a.body))
        self.assertEqual(len(associations.list_links(self.root, a.topic_id)), 1)

    def test_refuse_demo_stale_duplicate_and_wrong_family(self):
        a = files11.new(self.root, self.root, "备忘", "旧", [])
        b = files11.revise(self.root, a, "新", "更新")
        other = files11.new(self.root, self.root, "其他", "无关主题", [])
        s = self.shelf()
        self.assertRaises(Refused, restore.restore, s, a, b, demo=True)
        self.assertRaises(Refused, restore.restore, s, other, b)
        self.assertRaises(Refused, restore.restore, s, b, b)
        c = files11.revise(self.root, b, "旧", "第三版")
        self.assertRaises(Refused, restore.restore, s, a, b)
        s.refresh()
        self.assertRaises(Refused, restore.restore, s, a, c)
        b.path.write_bytes(b.path.read_bytes() + b"\n")
        self.assertRaises(Stale, restore.restore, s, b, c)
        self.assertEqual(4, len(list(self.root.glob("*.md"))))
        self.assertFalse(restore.writable(type("Sample", (), {"root": SAMPLES})()))

    def test_managed_parent_rechecked_after_staging_and_lock_held(self):
        a = self.archive("## 当前结论\n旧\n")
        b = self.archive("## 当前结论\n新\n", a)
        s = self.shelf()
        with revisions.exclusive(self.root, a.topic_id):
            self.assertRaises(Refused, restore.restore, s, a, b)
        original = archive.publish
        def race(*args, **kwargs):
            check = kwargs.pop("before_publish")
            def confirm(dest):
                b.path.write_bytes(b.path.read_bytes() + b"\n")
                check(dest)
            return original(*args, **kwargs, before_publish=confirm)
        with patch.object(archive, "publish", side_effect=race):
            self.assertRaises(Refused, restore.restore, s, a, b)
        self.assertEqual(2, len(list(self.root.rglob("*.md"))))
        self.assertFalse(list(self.root.rglob("*.part")))

    def test_compare_local_counts_escaping_inline_and_limit(self):
        a = files11.new(self.root, self.root, "随记", "## 目标\n读30分钟\n## 其他\n保留", [])
        b = files11.revise(self.root, a, "## 目标\n读25分钟\n## 其他\n保留\n<img src='x'>", "修订")
        counts, blocks = comparison.compare(a, b)
        self.assertEqual((counts["modified"], counts["added"], counts["changed_blocks"]), (1, 1, 2))
        self.assertEqual(blocks[0].label, "目标")
        self.assertEqual(comparison.compare(b, a)[0]["removed"], 1)
        for dark in (False, True):
            html = formatting.diff_html(a, b, True, dark)
            self.assertIn(palette(dark).hit, html)
            self.assertIn(">30</b>分钟", html)
            self.assertNotIn("<img", html)
            self.assertNotIn("保留", html)
            self.assertIn("保留", formatting.diff_html(a, b, False, dark, False))
        many = replace(b, body="## 新章节\n" + "重复\n"*2200)
        stats, _ = comparison.compare(a, many)
        self.assertGreater(stats["hidden"], 0)
        self.assertGreaterEqual(stats["added"], 2200)


class PaneTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
        cls.app.setStyle("Fusion")

    def test_narrow_restore_cancel_then_select_section(self):
        root = Path(self.enterContext(TemporaryDirectory()))
        a = files11.new(root, root, "计划", "## 目标\n读30分钟\n## 其他\n以前", [])
        b = files11.revise(root, a, "## 目标\n读25分钟\n## 其他\n保留", "更新")
        w = Window(root, Preferences())
        self.addCleanup(w.close)
        w.setAttribute(Qt.WA_DontShowOnScreen)
        w.resize(980, 590)
        w.show()
        p = w.pane
        p.tabs.setCurrentIndex(2)
        for _ in range(3):
            self.app.processEvents()
        self.assertLess(p.restore_button.geometry().right(), p.tools.width())
        self.assertEqual(p.view.horizontalScrollBar().maximum(), 0)
        self.assertIn("对比前", p.view.toPlainText())
        p.side.click()
        self.assertNotIn("对比前", p.view.toPlainText())
        w.toggle_dark()
        self.assertFalse(p.side.isChecked())
        checks = []
        def cancel():
            msg = self.app.activeModalWidget()
            if isinstance(msg, QMessageBox):
                checks.append(msg.defaultButton().text())
                msg.reject()
        QTimer.singleShot(0, cancel)
        p.restore_version(a)
        self.assertEqual(checks, ["取消"])
        self.assertEqual(2, len(w.shelf.docs))

        def select():
            box = self.app.activeModalWidget()
            if isinstance(box, QDialog):
                scope = box.findChildren(QComboBox)[-1]
                scope.setCurrentIndex(1)
                box.accept()
        with patch("desk.pane.tell", return_value=True):
            QTimer.singleShot(0, select)
            p.restore_button.click()
        self.assertEqual(p.doc.version, 3)
        self.assertEqual(p.doc.parent_id, b.record_id)
        self.assertIn("读30分钟", p.doc.body)
        self.assertIn("保留", p.doc.body)
