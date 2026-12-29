"""Exercise the desktop shortcut with a disposable Codex home and clipboard."""
from importlib.util import find_spec
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

if not find_spec("PySide6"):
    raise unittest.SkipTest("Use the dedicated desktop runtime")

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT/"skills/save-discussion/scripts")]
from PySide6.QtWidgets import QApplication
from check_context import COMMANDS
from desk.window import Preferences, SAMPLES, Window


class SaveMenuTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.profile = Path(self.enterContext(TemporaryDirectory()))
        self.home = self.profile/"本机 Codex"
        self.enterContext(patch.object(Path, "home", return_value=self.profile))
        self.enterContext(patch.dict(os.environ, CODEX_HOME=str(self.home)))
        self.clipboard = self.enterContext(patch.object(QApplication, "clipboard"))
        self.tell = self.enterContext(patch("desk.window.tell"))
        self.popup = self.enterContext(patch("desk.window.popup"))
        self.w = Window(SAMPLES, Preferences(), True, startup=True)
        self.addCleanup(self.w.close)

    def menu_action(self):
        self.w.settings.click()
        button, entries = self.popup.call_args.args
        self.assertIs(button, self.w.settings)
        actions = dict(entry for entry in entries if entry)
        self.assertIn("复制 AI 整理指令", actions)
        return actions["复制保存讨论指令"]

    def install(self, home):
        skill = home/"skills/save-discussion/SKILL.md"
        skill.parent.mkdir(parents=True)
        skill.write_text("仅用于占位，不能复制到剪贴板。", encoding="utf8")
        return skill

    def assert_copied(self, skill):
        expected = f"[$save-discussion]({skill.as_posix()}) 请按链接中的本机技能整理并保存本次讨论。"
        self.clipboard.return_value.setText.assert_called_once_with(expected)
        self.assertIsNotNone(COMMANDS["save"].match(expected))
        self.assertIn("原 Codex 对话", self.w.statusBar().currentMessage())
        self.tell.assert_not_called()

    def test_menu_is_lazy_and_reads_no_content(self):
        self.assertIn("V1.6.2", self.w.windowTitle())
        with patch("desk.window.codex_home") as home:
            action = self.menu_action()
            home.assert_not_called()
        self.clipboard.assert_not_called()
        skill = self.install(self.home)
        with patch.object(Path, "open", side_effect=AssertionError("unexpected read")):
            action()
        self.assert_copied(skill)

    def test_default_profile_in_reading_view(self):
        del os.environ["CODEX_HOME"]
        skill = self.install(self.profile/".codex")
        self.w.filter()
        self.menu_action()()
        self.assert_copied(skill)

    def test_missing_custom_install_never_falls_back_or_writes(self):
        self.install(self.profile/".codex")
        self.menu_action()()
        self.assertFalse(self.home.exists())
        self.clipboard.assert_not_called()
        self.assertIn("安装与维护", self.tell.call_args.args[2])

    def test_reject_special_characters_and_nonlocal_paths_before_stat(self):
        action = self.menu_action()
        with patch("desk.window.regular") as regular:
            for path in ("relative", r"\\server\share", str(self.home/".."/"other"),
                         str(self.home/"x) [link](y"), str(self.home/"x\nnext"),
                         str(self.home/"x\u2028next"), str(self.home/"x%29")):
                with self.subTest(path=path):
                    os.environ["CODEX_HOME"] = path
                    self.tell.reset_mock()
                    action()
                    self.tell.assert_called_once()
                    regular.assert_not_called()
                    self.clipboard.assert_not_called()

    def test_directory_and_hard_link_are_not_skill_files(self):
        skill = self.home/"skills/save-discussion/SKILL.md"
        skill.mkdir(parents=True)
        action = self.menu_action()
        action()
        skill.rmdir()
        target = self.profile/"unrelated.txt"
        target.touch()
        skill.hardlink_to(target)
        action()
        self.assertEqual(self.tell.call_count, 2)
        self.clipboard.assert_not_called()


if __name__ == "__main__":
    unittest.main()
