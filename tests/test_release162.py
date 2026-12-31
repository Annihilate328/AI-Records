"""First launch, recovery and optional integration. No real home or system clipboard."""
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

try:
    from PySide6.QtWidgets import QApplication
except ImportError:
    raise unittest.SkipTest("Qt desktop runtime") from None

from test_transfer16 import packet
from desk.welcome import Welcome
from desk.window import Window,Preferences
from desk.importer import Importer
from desk.integration import Integration,managed,stage,inspect_setup
from desk import portable,transfer


class Release(unittest.TestCase):
    def setUp(self):
        self.app=QApplication.instance() or QApplication([])
        self.tmp=Path(self.enterContext(TemporaryDirectory()))
        self.home=self.tmp/"home"
        self.home.mkdir()
        self.enterContext(patch.dict(os.environ,LOCALAPPDATA=str(self.tmp),CODEX_HOME=str(self.home)))
        self.lib=self.tmp/"我的 资料"
        self.w=Window(self.lib,Preferences(),startup=True)
        self.addCleanup(self.w.close)
        self.w.prefs.set("ar_explained",True)
        self.enterContext(patch("desk.receiver.QSystemTrayIcon.isSystemTrayAvailable",return_value=False))
        self.clip=self.enterContext(patch.object(QApplication,"clipboard")).return_value

    def test_first_run_creates_only_selected_root(self):
        dlg=Welcome(self.lib)
        self.assertFalse(self.lib.exists())
        dlg.start.click()
        self.assertTrue(self.lib.is_dir())
        self.assertEqual(dlg.root,self.lib)
        self.assertEqual(Welcome(self.lib).start.text(),"打开资料库")

    def test_demo_no_create(self):
        dlg=Welcome(self.tmp/"missing")
        dlg.examples()
        self.assertTrue(dlg.demo)
        self.assertFalse((self.tmp/"missing").exists())

    def test_invalid_root(self):
        with patch("desk.welcome.tell") as tell:
            dlg=Welcome(Path("relative"))
            dlg.save()
            self.assertIsNone(dlg.root)
            tell.assert_called_once()

    def test_recovery(self):
        r=self.w.receiver
        r.arm()
        self.assertFalse(r.banner.isHidden())
        self.assertRegex(r.clock.text(),r"^\d\d:\d\d$")
        r.receive(packet("b"*24))
        self.assertIn("未匹配",r.title.text())
        r.receive(packet(r.key).replace("AR:END","broken"))
        self.assertEqual(r.title.text(),"尚未保存")
        self.assertFalse(self.w.shelf.docs)
        r.again.click()
        r.receive(packet(r.key))
        self.assertEqual(r.title.text(),"已归档")
        self.assertIsNone(r.key)
        self.w.load(self.lib)
        self.assertTrue(r.banner.isHidden())

    def test_expired_banner(self):
        r=self.w.receiver
        r.arm()
        r.deadline=0
        r.countdown()
        self.assertIsNone(r.key)
        self.assertEqual(r.title.text(),"接收超时")
        r.cancel_button.click()
        self.assertTrue(r.banner.isHidden())

    def test_compare_explicit_version(self):
        draft,_=transfer.parse_packet(packet())
        portable.save(self.w.shelf,draft)
        self.w.shelf.refresh()
        dlg=Importer(self.w)
        dlg.populate(packet().replace("十分钟","半小时"))
        self.assertTrue(dlg.raw_frame.isHidden())
        self.assertFalse(dlg.confirm.isEnabled())
        dlg.save()
        self.assertIsNone(dlg.saved)
        dlg.raw_toggle.click()
        self.assertFalse(dlg.raw_frame.isHidden())
        with patch("desk.importer.QDialog.exec",return_value=1) as compare:
            dlg.compare.click()
            compare.assert_called_once()
        dlg.continue_button.click()
        dlg.save()
        self.assertEqual(dlg.saved.version,2)

    def test_foreign_install(self):
        (self.home/"config.toml").write_text('[mcp_servers.discussion_archive]\ncommand="unused"\nargs=["--root","'+self.tmp.as_posix()+'"]','utf8')
        status,own,folder,exists=inspect_setup(self.lib)
        self.assertIn("资料库不同",status)
        self.assertEqual(folder,self.tmp)
        self.assertFalse(own)
        self.assertTrue(exists)
        panel=Integration(self.w)
        self.assertFalse(panel.install.isEnabled())
        self.assertFalse(panel.remove.isEnabled())
        self.assertFalse(managed().exists())

    def test_stage_does_not_overwrite(self):
        stage()
        p=managed()/"manage.py"
        p.write_text("local override","utf8")
        with self.assertRaises(ValueError):
            stage()
        self.assertEqual(p.read_text(),"local override")

    def test_checks_never_install_or_repair(self):
        from desk.integration import Worker
        worker=Worker()
        worker.root=self.lib
        with patch("desk.integration.inspect_setup",return_value=("",True,self.lib,True)), \
             patch.object(worker,"command",return_value="ok") as command:
            for action in ("status","remove"):
                worker.action=action
                worker.run()
                command.assert_not_called()
                self.assertFalse(managed().exists())
            self.assertEqual(stage(),managed())
            worker.action="status"
            worker.run()
            command.assert_called_once()
            self.assertIn("--probe",command.call_args.args)
            self.assertTrue(worker.ok)

    def test_install_validates_root_before_staging(self):
        from desk.integration import Worker
        worker=Worker()
        worker.root=self.lib
        worker.action="install"
        with patch("desk.integration.inspect_setup",return_value=("",True,self.tmp,True)), \
             patch.object(worker,"command") as command:
            worker.run()
            command.assert_not_called()
        self.assertFalse(managed().exists())

    def test_staging_checks_every_file_before_repair(self):
        target=stage()
        gap=target/"skill_status.py"
        gap.unlink()
        custom=target/"skills/find-discussion/SKILL.md"
        custom.write_text("自定义",encoding="utf8")
        for install in (True,False):
            with self.assertRaises(ValueError):
                stage(install=install)
            self.assertFalse(gap.exists())
            self.assertEqual(custom.read_text("utf8"),"自定义")
