"""Only synthetic data in disposable local directories. No user profile or live service."""
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from hashlib import sha256
import os
from pathlib import Path
import shutil
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import yaml

PROJECT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(PROJECT), str(PROJECT/"skills/save-discussion/scripts")]

from check_context import Refused
from desk import files11 as files


ERRORS = (ValueError, Refused, OSError)


class FileTests(unittest.TestCase):
    def setUp(self):
        self.temp = Path(self.enterContext(TemporaryDirectory(prefix="合成笔记 ")))
        self.root = self.temp/"库"
        self.root.mkdir()

    def put(self, name, text):
        path = self.root/name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(text.encode() if isinstance(text, str) else text)
        return path

    def read(self, path):
        return files.read(self.root, path)

    def create(self, title="茶点", body="# 方案\n\n材料 *一杯*\n"):
        return files.new(self.root, self.root, title, body, ["烘焙", "下午茶"])

    def test_recursive_scan_ignores_hidden_and_non_markdown(self):
        wanted = [self.put("A.MD", "甲"), self.put("笔记/月份/乙.md", "乙")]
        for name in (".git/README.md", ".env.md", ".obsidian/test.md", "node_modules/a.md", "data.txt"):
            path = self.put(name, "无关")
            with self.assertRaises(ERRORS):
                self.read(path)
        self.assertEqual(files.scan(self.root), (sorted(wanted), []))

    def test_plain_fallback_full_source_and_path_identity(self):
        text = "# 记录题目\r\n\r\n[a](other.md) & <tag>\r\n"
        path = self.put("深层/笔记.md", b"\xef\xbb\xbf"+text.encode())
        doc = self.read(path)
        self.assertEqual((doc.markdown, doc.body), (text, text))
        self.assertEqual(doc.digest, sha256(path.read_bytes()).hexdigest())
        self.assertEqual((doc.title, doc.kind, doc.scope, doc.coverage),
                         ("记录题目", "笔记", "本地笔记", "unknown"))
        self.assertRegex(doc.record_id, "^[0-9a-f]{32}$")
        self.assertEqual(doc.record_id, doc.topic_id)
        self.assertIsNotNone(doc.date.tzinfo)
        path.write_bytes("正文变化".encode())
        updated = self.read(path)
        self.assertEqual(updated.title, "笔记")
        self.assertEqual(updated.record_id, doc.record_id)
        self.assertNotEqual(updated.digest, doc.digest)
        other = self.read(self.put("笔记.md", text))
        self.assertNotEqual(other.record_id, doc.record_id)

    def test_optional_yaml_and_unknown_fields_survive_revision(self):
        source = ("---\r\ntitle: 一份笔记\r\ndate: 2032-04-01\r\ntype: 试验\r\n"
                  "tags: [标签甲, 'a · b']\r\nextra: {units: 3, variants: [甲, 乙]}\r\n"
                  "version: 26\r\n---\r\n# 内文标题\r\n结论\r\n")
        doc = self.read(self.put("导入.md", source))
        self.assertEqual((doc.title, doc.kind, doc.date.date().isoformat()), ("一份笔记", "试验", "2032-04-01"))
        self.assertEqual(doc.tags, ["标签甲", "a · b"])
        self.assertEqual(doc.version, 1)
        self.assertEqual(doc.markdown, source)
        self.assertEqual(doc.body, "# 内文标题\r\n结论\r\n")
        update = files.revise(self.root, doc, "新版", "提示修改")
        data = yaml.safe_load(update.markdown.split("---\n")[1])
        self.assertEqual(data["extra"], {"units": 3, "variants": ["甲", "乙"]})
        self.assertEqual(data["version"], 26)
        self.assertEqual((update.title, update.tags, update.kind), (doc.title, doc.tags, doc.kind))
        self.assertEqual(doc.path.read_bytes(), source.encode())

    def test_iso_datetime_and_comma_separated_tags(self):
        raw = "---\ndate: '2031-02-01T02:03:04+05:00'\nkind: 配方\ntags: 茶, 咖啡，牛奶\n...\n内容"
        doc = self.read(self.put("清单.md", raw))
        self.assertEqual(doc.date.isoformat(), "2031-02-01T02:03:04+05:00")
        self.assertEqual(doc.tags, ["茶", "咖啡", "牛奶"])
        self.assertEqual(doc.body, "内容")

    def test_reject_malformed_and_dangerous_yaml(self):
        for front in ("title: [bad", "title: 甲\ntitle: 乙", "tags: [a, {a: b}]",
                      "data: &x [甲]\ncopy: *x", "data: !!python/object/new:tuple []",
                      'data: !!int ""', "data: !!bool x", "data: !!timestamp x",
                      "date: 2034-99-99", "a: "+"["*80+"1"+"]"*80,
                      "desk_revision: {version: 3}", "a: "+"x"*70000):
            with self.subTest(prefix=front[:50]), self.assertRaises(ERRORS):
                self.read(self.put("导入.md", f"---\n{front}\n---\n正文"))

    def test_new_creates_missing_root_and_nested_directories(self):
        self.root = self.temp/"新库"
        self.assertEqual(files.scan(self.root), ([], []))
        self.assertFalse(self.root.exists())
        sub = self.root/"草稿"/"五月"
        doc = files.new(self.root, sub, "标题: #***", "---\n正文", ["a", "a", "b"])
        self.assertEqual(doc.path.parent, sub)
        self.assertEqual(doc.title, "标题: #***")
        self.assertEqual(doc.tags, ["a", "b"])
        self.assertEqual(doc.body, "---\n正文")
        self.assertEqual(self.read(doc.path), doc)
        self.assertEqual(files.scan(self.root), ([doc.path], []))

    def test_duplicate_title_never_replaces_or_links(self):
        a = self.create()
        original = a.path.read_bytes()
        b = self.create(body="第二个独立主题")
        self.assertNotEqual(a.path, b.path)
        self.assertNotEqual(a.topic_id, b.topic_id)
        self.assertEqual(a.path.read_bytes(), original)
        self.assertEqual(len(files.scan(self.root)[0]), 2)

    def test_three_versions_and_reopen_after_copying_whole_library(self):
        a = self.create()
        b = files.revise(self.root, a, "第二版", "减量")
        c = files.revise(self.root, b, "第三版", "试吃")
        self.assertEqual([a.version, b.version, c.version], [1, 2, 3])
        self.assertEqual(len({a.record_id, b.record_id, c.record_id}), 3)
        self.assertEqual((c.parent_id, c.parent_sha256, c.mode, c.change),
                         (b.record_id, b.digest, "修订", "试吃"))
        self.assertEqual((b.parent_id, b.parent_sha256), (a.record_id, a.digest))
        copy = self.temp/"副本"
        shutil.copytree(self.root, copy)
        for doc in (a, b, c):
            self.assertEqual(doc.topic_id, a.record_id)
            self.assertEqual(self.read(doc.path), doc)
            path = copy/doc.path.name
            self.assertEqual(files.read(copy, path), replace(doc, path=path))
        self.assertEqual(len(list(self.root.iterdir())), 3)

    def test_stale_modified_or_missing_parent_stops_revision(self):
        a = self.create()
        b = files.revise(self.root, a, "第二版", "修改")
        c = files.revise(self.root, b, "第三版", "修改")
        with self.assertRaises(ERRORS):
            files.revise(self.root, a, "旧版分支", "冲突")
        original = b.path.read_bytes()
        b.path.write_bytes(original + b"changed")
        with self.assertRaises(ERRORS):
            files.revise(self.root, c, "新", "修改")
        b.path.unlink()
        with self.assertRaises(ERRORS):
            files.revise(self.root, c, "新", "修改")
        self.assertEqual(set(self.root.iterdir()), {a.path, c.path})

    def test_duplicate_branch_or_copied_header_is_rejected(self):
        doc = self.create()
        second = files.revise(self.root, doc, "新版", "修改")
        copy = self.put("拷贝-"+second.path.name, second.markdown)
        with self.assertRaises(ERRORS):
            self.read(copy)
        with self.assertRaises(ERRORS):
            files.revise(self.root, second, "新", "修改")
        self.assertEqual(self.read(second.path), second)

    def test_revision_origin_is_tied_to_the_initial_relative_path(self):
        doc = self.create()
        second = files.revise(self.root, doc, "新版", "修改")
        self.assertIn("origin: 茶点.md", second.markdown)
        second.path.write_bytes(second.markdown.replace("origin: 茶点.md", "origin: 别的.md").encode())
        with self.assertRaises(ERRORS):
            self.read(second.path)
        with self.assertRaises(ERRORS):
            files.revise(self.root, doc, "错误分支", "修改")

    def test_revision_uses_the_requested_path_and_disk_metadata(self):
        doc = self.create()
        second = files.revise(self.root, doc, "新版", "修改")
        with self.assertRaises(ERRORS):
            files.revise(self.root, replace(second, path=doc.path), "冲突", "修改")
        old = replace(second, title="缓存标题", tags=[], markdown="", body="")
        after = files.revise(self.root, old, "第三版", "调整")
        self.assertEqual((after.title, after.tags), (doc.title, doc.tags))

    def test_external_edit_before_and_during_write_is_retained(self):
        doc = self.create()
        doc.path.write_bytes(b"changed")
        with self.assertRaises(ERRORS):
            files.revise(self.root, doc, "内容", "修改")
        fresh = self.read(doc.path)
        flush = os.fsync

        def interrupt(fd):
            flush(fd)
            doc.path.write_bytes(b"changed again")

        with patch.object(os, "fsync", side_effect=interrupt), self.assertRaises(ERRORS):
            files.revise(self.root, fresh, "内容", "修改")
        self.assertEqual(doc.path.read_bytes(), b"changed again")
        self.assertEqual(list(self.root.iterdir()), [doc.path])

    def test_concurrent_revisions_never_fork(self):
        doc = self.create()

        def attempt(i):
            try:
                return files.revise(self.root, doc, f"内容 {i}", "修改")
            except ERRORS:
                return None

        with ThreadPoolExecutor(max_workers=4) as pool:
            results = list(pool.map(attempt, range(6)))
        saved, = [d for d in results if d is not None]
        self.assertEqual(saved.version, 2)
        self.assertEqual(set(self.root.iterdir()), {doc.path, saved.path})

    def test_links_are_not_read_or_revised(self):
        doc = self.create()
        outside = self.temp/"别名.md"
        os.link(doc.path, outside)
        self.assertEqual(files.scan(self.root)[0], [])
        self.assertTrue(files.scan(self.root)[1])
        with self.assertRaises(ERRORS):
            self.read(doc.path)
        with self.assertRaises(ERRORS):
            files.revise(self.root, doc, "替换", "修改")
        self.assertEqual(doc.path.read_bytes(), outside.read_bytes())

    def test_directory_link_is_not_followed(self):
        target = self.temp/"外部"
        target.mkdir()
        (target/"private.md").write_bytes(b"fixture")
        link = self.root/"跳转"
        if os.name == "nt":
            # Windows junctions exercise the reparse-point check without admin privileges.
            import _winapi
            _winapi.CreateJunction(str(target), str(link))
            self.assertTrue(link.is_junction())
        else:
            link.symlink_to(target, target_is_directory=True)
        self.assertFalse(files.scan(self.root)[0])
        for folder in (link, link/"子文件夹"):
            with self.assertRaises(ERRORS):
                files.new(self.root, folder, "越界", "文本", [])
        with self.assertRaises(ERRORS):
            self.read(link/"private.md")
        with self.assertRaises(ERRORS):
            files.scan(link)
        self.assertEqual([p.name for p in target.iterdir()], ["private.md"])

    def test_absolute_local_paths_only(self):
        for root in (Path("relative"), Path(r"\\server.invalid\share"), self.root/".."):
            with self.assertRaises(ERRORS):
                files.scan(root)
        for folder in (self.temp, self.root/".."/"越界", Path("子目录"), self.root/".secret"):
            with self.assertRaises(ERRORS):
                files.new(self.root, folder, "不允许", "内容", [])
        for title in ("../转移", r"..\转移", "\0", "..", ""):
            with self.assertRaises(ERRORS):
                self.create(title)
        self.assertEqual(list(self.root.iterdir()), [])

    @unittest.skipUnless(os.name == "nt", "Windows drive and stream rules")
    def test_mapped_drive_and_alternate_stream_paths(self):
        import ctypes
        with patch.object(ctypes.windll.kernel32, "GetDriveTypeW", return_value=4):
            with self.assertRaises(Refused):
                files.scan(self.root)
        with self.assertRaises(Refused):
            files.new(self.root, self.root/"folder:ads", "新建", "正文", [])
        with self.assertRaises(Refused):
            self.read(self.root/"data.txt:stream.md")

    def test_late_destination_conflict_preserves_other_file(self):
        flush = os.fsync
        path = self.root/"茶点.md"

        def conflict(fd):
            flush(fd)
            path.write_bytes(b"unrelated")

        with patch.object(os, "fsync", side_effect=conflict), self.assertRaises(ERRORS):
            self.create()
        self.assertEqual(list(self.root.iterdir()), [path])
        self.assertEqual(path.read_bytes(), b"unrelated")

    def test_existing_lock_is_retained(self):
        doc = self.create()
        lock = self.put(f".desk-{doc.topic_id}.lock", "另一进程")
        with self.assertRaises(Refused):
            files.revise(self.root, doc, "新版", "修改")
        self.assertEqual(lock.read_bytes(), "另一进程".encode())
        self.assertEqual(files.scan(self.root), ([doc.path], []))

    def test_bad_encoding_size_and_failed_flush(self):
        for data in (b"bad\xff", b"bad\0", b"x"*(files.MAX_BYTES+1)):
            with self.assertRaises(ERRORS):
                self.read(self.put("异常.md", data))
        with self.assertRaises(ERRORS):
            self.create(body="多"*files.MAX_BYTES)
        with patch.object(os, "fsync", side_effect=OSError), self.assertRaises(OSError):
            self.create()
        self.assertEqual([p.name for p in self.root.iterdir()], ["异常.md"])

    def test_native_archive_and_revision_are_read_only(self):
        a, b = "a"*32, "b"*32
        raw = (f"# 虚构归档\n\n**讨论** · 2030-01-01T00:00:00+08:00 · Codex · 本次讨论\n\n"
               f"记录编号 \x60{a}\x60\n\n> **范围检查 · 部分可核对**\n> - 仅测试\n\n## 当前结论\n\n未定。\n")
        first = self.read(self.put(f"2030-01/旧版-{a}.md", raw))
        link = f"版本　V2 · 续存 · 主题 {a} · 上版 {a} · SHA-256 {first.digest}\n\n修改说明　补充\n\n"
        second = self.read(self.put(f"2030-01/旧版--discussion-revision-{a}-{b}.md",
                                    raw.replace(a, b).replace("> **", link+"> **")))
        self.assertEqual((first.record_id, first.coverage), (a, "partial"))
        self.assertEqual((second.version, second.parent_id, second.mode), (2, a, "续存"))
        for doc in (first, second, replace(first, scope="本地笔记")):
            with self.assertRaises(ERRORS):
                files.revise(self.root, doc, "不允许", "修改")
        with self.assertRaises(ERRORS):
            self.read(self.put("重命名归档.md", raw))
        self.assertEqual(first.path.read_bytes(), raw.encode())


if __name__ == "__main__":
    unittest.main()
