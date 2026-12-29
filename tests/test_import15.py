import unittest
from uuid import uuid4
import test_v01 as fixture
from chatgpt_import import BASE, import_selected, target
from check_context import Refused, inspect_session
from library import load
from pathlib import Path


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
        self.assertEqual(target(self.s.home, self.s.thread), self.url)
        with self.assertRaises(Refused):
            inspect_session(self.s.home, self.s.thread)
        for cmd in ("保存ChatGPT对话 x", "$save-discussion", "$save-discussion 保存ChatGPT对话 x 仅预览"):
            self.s.make(cmd)
            with self.assertRaises(Refused):
                target(self.s.home, self.s.thread)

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
