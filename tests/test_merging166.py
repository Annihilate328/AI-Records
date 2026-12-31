"""Synthetic, temporary libraries only. Verify virtual joins against real Markdown."""
from contextlib import closing
from dataclasses import replace
from hashlib import sha256
import json
from pathlib import Path
import shutil
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT/"skills/save-discussion/scripts")]
from check_context import Refused
from desk import files11, merging, restore, trash
from desk.shelf import Shelf
from library import import_record
from revisions import exclusive, require_independent


class MergeTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(self.enterContext(TemporaryDirectory()))
        self.root = self.tmp / "练习库"
        self.root.mkdir()
        self.a = self.make("公园观鸟计划")
        self.b = self.make("周六燕子观察")
        self.c = self.make("周日灰鹭观察")
        self.s = self.enterContext(closing(Shelf(self.root)))
        self.path = self.root / merging.FOLDER / merging.FILE

    def make(self, subject, parent=None, source="ChatGPT"):
        return import_record(self.root, title=parent.title if parent else subject,
                             body="## 当前结论\n\n" + subject, kind="混合", tags=["观察"],
                             source=source, date="", fingerprint=sha256(subject.encode()).hexdigest(),
                             parent=parent)

    def originals(self):
        return {p: p.read_bytes() for p in self.root.rglob("*.md")}

    def test_batch_preserves_titles_hashes_and_search(self):
        before = self.originals()
        a, b, c = self.a, self.b, self.c
        v = merging.merge(self.s, a, [b, c])
        self.assertFalse(v.issues)
        self.assertEqual(v.children(a.topic_id), [b.topic_id, c.topic_id])
        self.assertEqual(v.title(b), a.title)
        self.assertEqual(v.owner(c.topic_id), a.topic_id)
        self.assertEqual([d.title for d in v.chain(b.topic_id)], [a.title, b.title, c.title])
        self.assertEqual([v.number(d) for d in v.chain(a.topic_id)], [1, 2, 3])
        self.assertEqual(v.latest(b.topic_id).record_id, c.record_id)
        self.assertEqual(v.collapse(self.s.search()), [self.s.docs[c.record_id]])
        self.assertEqual(v.collapse(self.s.search("燕子")), [self.s.docs[b.record_id]])
        self.assertEqual(v.collapse(self.s.search("燕子"), latest=True), [])
        self.assertEqual(v.collapse(self.s.search("灰鹭"), latest=True), [self.s.docs[c.record_id]])
        self.assertEqual(self.originals(), before)
        self.assertEqual(len(self.s.groups), 3)
        self.assertEqual([self.s.current(d).version for d in v.chain(a.topic_id)], [1, 1, 1])
        with closing(Shelf(self.root)) as fresh:
            reloaded = merging.load(fresh)
            self.assertEqual(reloaded.number(c), 3)
            one = merging.undo(fresh, b)
            self.assertEqual(len(one.collapse(fresh.search())), 2)
            self.assertEqual(one.number(c), 2)
            all_out = merging.undo(fresh, [c])
            self.assertEqual(len(all_out.collapse(fresh.search())), 3)
            self.assertEqual(merging.export(fresh), [])
        self.assertEqual(self.originals(), before)

    def test_stages_and_related_keep_conclusions(self):
        a, b, c = self.a, self.b, self.c
        merging.merge(self.s, a, b, "stage")
        v = merging.merge(self.s, a, c, "related")
        self.assertEqual(v.latest(b.topic_id).record_id, a.record_id)
        self.assertEqual(v.parent(c.topic_id), a.topic_id)
        self.assertEqual(v.owner(c.topic_id), c.topic_id)
        self.assertEqual(v.number(b), 1)
        self.assertTrue(all(v.linked(d.topic_id) for d in [a, b, c]))
        self.assertEqual({d.title for d in v.collapse(self.s.search())}, {a.title, c.title})
        self.assertEqual([d.title for d in v.collapse(self.s.search("燕子"))], [b.title])
        self.assertEqual(v.collapse(self.s.search("燕子"), latest=True), [])
        recent = {b.record_id: 0, a.record_id: 1}
        self.assertEqual(v.collapse([a, b], recent=recent), [b])
        self.assertEqual(v.collapse([a, b], latest=True, recent=recent), [a])
        self.assertEqual(v.title(c), c.title)
        self.assertEqual(len(v.chain(a.topic_id)), 2)
        self.assertEqual(merging.undo(self.s, [b, c]).children(a.topic_id), [])

    def test_combined_alias_tag_and_record_matches_one_revision(self):
        a, b, c = self.a, self.b, self.c
        merging.merge(self.s, a, [b, c])
        tags = {c.topic_id: ["春天 标记"]}
        for fts in {self.s.fts, False}:
            self.s.fts = fts
            for query in ('公园 "春天 标记" 燕子', "公园 " + b.record_id[:8], "公园 春天 燕子"):
                with self.subTest(fts=fts, query=query):
                    found, = self.s.search(query, extra_tags=tags)
                    self.assertEqual(found.record_id, b.record_id)
                    self.assertFalse(self.s.search(query, extra_tags=tags, latest=True))
            self.assertFalse(self.s.search("公园 春天 燕子 灰鹭", extra_tags=tags))
            self.assertFalse(self.s.search('“计划 春天” 燕子', extra_tags=tags))
            self.assertFalse(self.s.search("公园 燕子 " + c.record_id[:8], extra_tags=tags))

    def test_later_revisions_follow_join_and_survive_undo(self):
        a, b, c = self.a, self.b, self.c
        b2 = self.make("周六第二次记录", b)
        merging.merge(self.s, a, b2)
        a2 = self.make("工作日记录", a)
        self.s.refresh(True)
        v = merging.load(self.s)
        self.assertFalse(v.issues)
        self.assertEqual(v.latest(a.topic_id).record_id, a2.record_id)
        v = merging.merge(self.s, a2, c)
        self.assertEqual([d.record_id for d in v.chain(a.topic_id)],
                         [d.record_id for d in (a, b, b2, a2, c)])
        before = self.originals()
        v = merging.undo(self.s, [b2, c])
        self.assertEqual(v.number(a2), 2)
        self.assertEqual(v.number(b2), 2)
        self.assertEqual(before, self.originals())

    def test_reject_wrong_targets_modes_and_nested_joins(self):
        a, b, c = self.a, self.b, self.c
        note = files11.new(self.root, self.root, "笔记", "练习", [])
        host = self.make("指定链接", source="https://chatgpt.com/c/00000000-0000-4000-8000-000000000001")
        for other in (a, [], [b, b], [b, note], host, replace(b, path=self.tmp/"错库")):
            with self.subTest(other=type(other)), self.assertRaises(Refused):
                merging.merge(self.s, a, other)
            self.assertFalse(self.path.exists())
        self.assertRaises(Refused, merging.merge, self.s, a, b, "invalid")
        merging.merge(self.s, a, b)
        before = self.path.read_bytes()
        for x, y in ((b, c), (c, a), (c, b), (a, [c, b])):
            self.assertRaises(Refused, merging.merge, self.s, x, y)
        self.assertRaises(Refused, merging.undo, self.s, [b, c])
        self.assertEqual(before, self.path.read_bytes())

    def test_stale_before_commit_is_rejected(self):
        self.make("并发新版本", self.b)
        self.assertRaises(Refused, merging.merge, self.s, self.a, [self.c, self.b])
        self.assertFalse(self.path.exists())
        with exclusive(self.root, self.c.topic_id):
            self.assertRaises(Refused, merging.merge, self.s, self.a, self.c)
        self.assertFalse(self.path.exists())

    def test_stale_preview_cannot_detach_a_different_relationship(self):
        old = merging.merge(self.s, self.a, self.b)
        with closing(Shelf(self.root)) as second:
            merging.undo(second, self.b)
            merging.merge(second, self.c, self.b, "stage")
        self.assertRaises(Refused, merging.undo, self.s, self.b)
        self.s.refresh(True)
        self.assertRaises(Refused, merging.undo, self.s, self.b, expected=old)
        self.assertEqual(self.s.view.parent(self.b.topic_id), self.c.topic_id)
        self.assertEqual(self.s.view.mode(self.b.topic_id), "stage")

    def test_broken_anchor_shows_originals_and_refuses_export(self):
        merging.merge(self.s, self.a, self.b)
        self.b.path.write_bytes(self.b.path.read_bytes() + b"\n")
        self.s.refresh(True)
        v = merging.load(self.s)
        self.assertTrue(v.issues)
        self.assertEqual(len(v.collapse(self.s.search())), 3)
        self.assertRaises(Refused, merging.export, self.s)
        self.assertRaises(Refused, merging.merge, self.s, self.a, self.c)

    def test_corrupt_hidden_data_is_not_exported_or_overwritten(self):
        merging.merge(self.s, self.a, self.b)
        fmt, rows = json.loads(self.path.read_bytes())
        row = rows[0]
        for payload in (b"invalid", json.dumps([fmt, rows + rows]).encode(),
                        json.dumps([fmt, [row[:-1] + ["../folder"]]]).encode(),
                        json.dumps([fmt, [row[:3]+row[:3]+["stage"]]]).encode()):
            self.path.write_bytes(payload)
            self.assertTrue(merging.load(self.s).issues)
            self.assertRaises(Refused, merging.export, self.s)
            self.assertRaises(Refused, merging.merge, self.s, self.a, self.c)
            self.assertEqual(self.path.read_bytes(), payload)

    def test_interrupted_publication_keeps_prior_manifest(self):
        merging.merge(self.s, self.a, self.b)
        before = self.path.read_bytes()
        for target in ("os.replace", "os.fsync"):
            with patch("desk.merging."+target, side_effect=PermissionError()), self.assertRaises(PermissionError):
                merging.merge(self.s, self.a, self.c)
            self.assertEqual(self.path.read_bytes(), before)
            self.assertEqual(list(self.path.parent.iterdir()), [self.path])
            self.assertFalse(list(self.root.glob("*.lock")))

    def test_relocated_backup_includes_only_safe_relationships(self):
        self.assertFalse(merging.load(self.s).issues)
        self.assertFalse(self.path.parent.exists())
        merging.merge(self.s, self.a, self.b, "stage")
        (self.path.parent / "other.txt").write_text("other", encoding="utf-8")
        (name, data), = merging.export(self.s)
        self.assertNotIn(self.a.title.encode(), data)
        self.assertEqual(name, ".ar-merges/relations.json")
        moved = self.tmp / "恢复副本"
        shutil.copytree(self.root, moved, ignore=shutil.ignore_patterns(".ar-merges"))
        (moved / name).parent.mkdir()
        (moved / name).write_bytes(data)
        with closing(Shelf(moved)) as other:
            view = merging.load(other)
            self.assertEqual(view.mode(self.b.topic_id), "stage")
            self.assertFalse(view.issues)
            self.assertRaises(Refused, merging.undo, other, self.b)

    def test_recycle_requires_detaching_either_side(self):
        before = self.originals()
        v = merging.merge(self.s, self.a, self.b, "related")
        self.assertIs(self.s.view, v)
        for batch in ([self.a], [self.b], [self.c, self.b]):
            self.assertRaises(Refused, trash.recycle, self.root, batch)
        self.assertFalse(trash.batches(self.root))
        self.assertEqual(before, self.originals())
        merging.undo(self.s, self.b)
        key = trash.recycle(self.root, [self.b])
        self.assertFalse(self.b.path.exists())
        trash.finish(self.root, key, trash.read_batch(self.root, key))
        self.assertEqual(before, self.originals())

    def test_unreadable_or_busy_merge_blocks_recycle(self):
        before = self.originals()
        with exclusive(self.root, "ar-merges"):
            self.assertRaises(Refused, trash.recycle, self.root, [self.c])
        merging.merge(self.s, self.a, self.b)
        self.path.write_bytes(b"damaged")
        self.assertRaises(Refused, trash.recycle, self.root, [self.c])
        self.assertFalse(trash.batches(self.root))
        self.assertEqual(before, self.originals())

    def test_stale_restore_checks_disk_after_another_window_merges(self):
        new = self.make("观鸟更新", self.a)
        self.s.refresh(True)
        before = self.originals()
        with closing(Shelf(self.root)) as second:
            merging.merge(second, new, self.b)
            for section in (None, "当前结论"):
                with self.assertRaisesRegex(Refused, "管理合并"):
                    restore.restore(self.s, self.a, new, section)
            self.assertEqual(self.originals(), before)
            merging.undo(second, self.b)
            self.assertEqual(restore.restore(self.s, self.a, new).version, 3)

    def test_protect_stale_and_corrupt_manifest(self):
        merging.merge(self.s, self.a, self.b, "related")
        self.b.path.write_bytes(self.b.path.read_bytes()+b"\n")
        for doc in (self.a, self.b):
            self.assertRaisesRegex(Refused, "管理合并", require_independent, self.root, doc.topic_id)
        require_independent(self.root, self.c.topic_id)
        for broken in (b"damaged", b"[]", b'["ai-record/merges-v1",[[]]]'):
            self.path.write_bytes(broken)
            self.assertRaisesRegex(Refused, "合并清单", require_independent, self.root, self.c.topic_id)

    def test_codex_cannot_update_members_even_when_prepared_before_merge(self):
        import test_archive12
        from server import handler
        f = test_archive12.Archive12()
        f.setUp()
        self.addCleanup(f.doCleanups)
        a, b, c, d = [f.publish(name, i+10) for i, name in enumerate("甲乙丙丁")]
        f.session.make("$save-discussion 续存 " + a.record_id)
        record = test_archive12.fixture.data(f.session.probe().key)
        prep = f.tool("prepare_revision", record["activation"])
        record["revision"] = dict(parent_token=prep["parent_token"], change="核对计划")
        with closing(Shelf(f.root)) as shelf:
            merging.merge(shelf, a, b)
            merging.merge(shelf, c, d, "stage")
            with self.assertRaisesRegex(Refused, "管理合并"):
                f.session.archive(record)
            for mode in ("续存", "追加"):
                for doc in (a, b, c, d):
                    f.session.make(f"$save-discussion {mode} {doc.record_id}")
                    result = handler("prepare_revision", {"activation": f.session.probe().key},
                                     f.root, f.session.home)
                    self.assertTrue(result.isError)
                    self.assertIn("管理合并", result.structuredContent["error"])
            shelf.refresh(True)
            self.assertFalse(shelf.view.issues)
            self.assertEqual((len(shelf.search()), len(shelf.docs)), (2, 4))
            self.assertTrue(merging.export(shelf))
            merging.undo(shelf, b)
            self.assertEqual(f.revise(a).version, 2)
            shelf.refresh(True)
            self.assertEqual(shelf.view.mode(d.topic_id), "stage")
            self.assertFalse(shelf.view.issues)
