import io
import json
import os
from pathlib import Path
import sys
import unittest
from unittest.mock import patch
from uuid import uuid4
import test_v01 as fixture
from chatgpt_import import BASE, import_selected, main, target
from check_context import Refused, inspect_session
from library import load


class Selected(unittest.TestCase):
    def setUp(self):
        self.s = fixture.Session()
        self.s.setUp()
        self.addCleanup(self.s.doCleanups)
        self.s.root.mkdir()
        self.key = str(uuid4())
        self.url = BASE + self.key
        self.page = dict(thread=self.key, kind="chatgpt", order="newest_first", cursor=None,
                         next=None, more=False, turns=[str(uuid4())])
        self.data = dict(thread_id=self.key, title="虚构的阅读安排", tags=["阅读"], answers=1,
                         pages=[self.page], body="## 当前结论\n\n读一章", gaps="图片不可见")

    def save(self):
        return import_selected(self.s.root, self.url, **self.data)

    def test_binding(self):
        self.s.make("$save-discussion 保存ChatGPT对话 " + self.url, count=0)
        selection, checkpoint = target(self.s.home, self.s.thread)
        self.assertEqual(selection, self.url)
        self.assertTrue(checkpoint)
        with self.assertRaises(Refused):
            inspect_session(self.s.home, self.s.thread)
        for cmd in ("保存ChatGPT对话 x", "$save-discussion", "$save-discussion 保存ChatGPT对话 x 仅预览"):
            self.s.make(cmd)
            with self.assertRaises(Refused):
                target(self.s.home, self.s.thread)

    def invoke(self):
        args = ["-I", "-B", "-X", "utf8", str(fixture.SCRIPTS/"server.py"),
                "--root", str(self.s.root), "--home", str(self.s.home)]
        config = (f"[mcp_servers.discussion_archive]\ncommand = {json.dumps(sys.executable)}\n"
                  f"args = {json.dumps(args)}\n")
        (self.s.home/"config.toml").write_text(config, encoding="utf8")

        with (patch.dict(os.environ, CODEX_HOME=str(self.s.home), CODEX_THREAD_ID=self.s.thread),
              patch.object(sys, "argv", ["chatgpt_import.py", "--save", "1.5.0"]),
              patch.object(sys, "stdin", io.StringIO(json.dumps(self.data)))):
            return main()

    def test_cancellation_before_publication_keeps_original(self):
        self.s.make("$save-discussion 保存ChatGPT对话 " + self.url, count=0)
        original = Path(self.invoke()["path"])
        before = original.read_bytes()
        self.assertEqual(self.invoke()["status"], "已有记录")
        self.page["turns"].insert(0, str(uuid4()))

        def cancel(_):
            self.s.event("user_message", message="取消保存")

        with patch("archive.os.fsync", side_effect=cancel) as staged, self.assertRaises(Refused):
            self.invoke()
        staged.assert_called_once()
        self.assertEqual(original.read_bytes(), before)
        self.assertEqual([f for f in self.s.root.rglob("*") if f.is_file()], [original])

    def test_later_command_with_same_url_cannot_finish_prior_import(self):
        message = "$save-discussion 保存ChatGPT对话 " + self.url
        self.s.make(message, count=0)

        def repeat(_):
            self.s.event("turn_aborted")
            self.s.event("task_started", turn_id="next-turn")
            self.s.event("user_message", message=message)

        with patch("archive.os.fsync", side_effect=repeat), self.assertRaisesRegex(Refused, "请求已变化"):
            self.invoke()
        self.assertFalse(any(f.is_file() for f in self.s.root.rglob("*")))
        self.assertEqual(self.invoke()["status"], "新增")

    def test_missing_library_refused_before_lock(self):
        self.s.root.rmdir()
        with self.assertRaisesRegex(Refused, "资料库"):
            self.save()
        self.assertFalse(self.s.root.exists())

    def test_retry_and_extend(self):
        one = self.save()
        self.assertEqual(self.save()["record_id"], one["record_id"])
        self.page["turns"].insert(0, str(uuid4()))
        self.data["title"] = "改名"
        two = self.save()
        self.assertEqual(two["version"], 2)
        doc = load(two["record_id"], Path(two["path"]))
        self.assertEqual(doc.parent_id, one["record_id"])
        self.assertIn("部分可核对", doc.body)
        self.page["turns"].pop()
        with self.assertRaises(Refused):
            self.save()

    def test_pages(self):
        first = dict(self.page, turns=[str(uuid4())], more=True)
        first["next"] = first["turns"][0]
        self.data["pages"].insert(0, first)
        with self.assertRaises(Refused):
            self.save()
        self.page["cursor"] = first["next"]
        self.assertEqual(self.save()["version"], 1)

    def test_reject(self):
        for field, bad in (("thread", str(uuid4())), ("kind", "codex"), ("more", True),
                           ("turns", self.page["turns"] * 2)):
            old = self.page[field]
            self.page[field] = bad
            with self.assertRaises(Refused):
                self.save()
            self.page[field] = old
        self.assertFalse(list(self.s.root.iterdir()))
