"""Native window checks use disposable roots and no personal preferences."""
from importlib.util import find_spec
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from zipfile import ZipFile

if not find_spec("PySide6"):
    raise unittest.SkipTest("Native GUI suite runs in the dedicated desktop environment")

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT),str(ROOT/"skills/save-discussion/scripts")]
from PySide6.QtCore import Qt, QUrl
from PySide6.QtGui import QImage, QTextDocument
from PySide6.QtWidgets import QApplication
from check_context import Refused
from desk import exports, files11, formatting as fmt
from desk.editor import Editor
from desk.preferences import Preferences
from desk.shelf import Shelf, Stale
from desk.window import Window, SAMPLES


class DesktopTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
        cls.app.setStyle("Fusion")

    def setUp(self):
        self.temp = Path(self.enterContext(TemporaryDirectory(prefix="windows-demo-")))
        self.root = self.temp/"测试库"
        self.root.mkdir()

    def make(self, filename="记录.md", text="# 睡前阅读\n\n- [x] 第一章\n- [ ] 第二章"):
        p = self.root/filename
        p.parent.mkdir(exist_ok=True,parents=True)
        p.write_text(text,encoding="utf-8")
        return p

    def window(self,demo=False):
        w = Window(self.root,Preferences(self.temp/"settings"),demo)
        self.addCleanup(w.close)
        w.setAttribute(Qt.WA_DontShowOnScreen)
        w.resize(1180,750)
        w.show()
        self.app.processEvents()
        return w

    def shelf(self):
        s = Shelf(self.root)
        self.addCleanup(s.close)
        return s

    def test_plain_and_yaml_search(self):
        self.make()
        self.make("子目录/旅行.md","---\ntitle: 富士山\ntags: [摄影, 旅行]\n---\n带着 35mm 镜头去旅行")
        s = self.shelf()
        self.assertEqual(len(s.search("35MM 富士",folder="子目录",tags=["摄影","旅行"])),1)
        self.assertFalse(s.search("睡前",folder="子目录"))
        self.assertEqual(s.search("章",mode="待验证")[0].title,"睡前阅读")
        self.assertEqual(s.search(s.search()[0].record_id[:10])[0],s.search()[0])
        self.assertFalse(s.search('OR "a" *'))
        self.assertFalse(s.errors)

    def test_incremental_index_removes_stale(self):
        p = self.make()
        s = self.shelf()
        first = s.search()[0]
        with patch.object(files11,"read",wraps=files11.read) as read:
            self.assertEqual(s.refresh(),(0,0))
            read.assert_not_called()
            p.write_text("# 相册\n替换原文和标题",encoding="utf-8")
            self.assertRaises(Stale,s.current,first)
            self.assertEqual(s.refresh(),(1,0))
            self.assertFalse(s.search("睡前阅读"))
            self.assertIn("相册",s.search("替换原文")[0].title)
            p.unlink()
            self.assertEqual(s.refresh(),(0,1))
            self.assertFalse(s.search("替换原文"))

    def test_refresh_follows_latest_and_respects_historical_view(self):
        d = files11.new(self.root,self.root,"测试","旧内容",[])
        w = self.window()
        second = files11.revise(self.root,d,"第二版","补充")
        w.refresh()
        self.assertEqual(w.pane.doc.record_id,second.record_id)
        w.pane.version(0)
        files11.revise(self.root,second,"第三版","补充")
        w.refresh()
        self.assertEqual(w.pane.doc.record_id,d.record_id)
        w.filter("最近阅读")
        self.assertEqual(w.pane.doc.record_id,d.record_id)

    def test_large_documents_open_as_source(self):
        self.make(text="长文\n"*14000)
        w = self.window()
        self.assertIn("长文已暂停",w.pane.view.toPlainText())
        w.pane.tabs.setCurrentIndex(3)
        self.assertEqual(w.pane.view.toPlainText().count("长文"),14000)

    def test_bad_file_survives_and_recovers(self):
        p = self.make(text="---\ninvalid: [\n---\n")
        s = self.shelf()
        self.assertEqual(len(s.errors),1)
        self.assertFalse(s.docs)
        p.write_text("恢复",encoding="utf-8")
        s.refresh()
        self.assertFalse(s.errors)
        self.assertEqual(len(s.docs),1)

    def test_relative_resources_and_raw_markup(self):
        note = self.make()
        self.make("x.png","fake")
        self.make("run.exe","dummy")
        (self.temp/"y.png").write_bytes(b"outside")
        renderer = fmt.Markdown(self.root,self.root)
        html = renderer.render('<img src="https://outside.invalid"> ![禁止](../y.png) '
            '![路径](%2e%2e/y.png) ![远程](//host/x.png) ![a](x.png) [文件](记录.md) '
            '[执行](run.exe) [网络](https://example.invalid) [脚本](javascript:alert)')
        self.assertEqual(set(renderer.files.values()),{self.root/"x.png",note})
        self.assertIn("&lt;img",html)
        self.assertNotIn('href="https:',html)
        for bad in ("/x.png","//host/x.png","%5c%5chost%5cx.png","x.png:stream",
                    "C:/x.png","file:///x.png","../y.png",".hidden/foo.png"):
            self.assertIsNone(fmt.attachment(self.root,self.root,bad))

    def test_render_ordinary(self):
        self.make(text="# 标题\n## 数据\n|A|B|\n|-|-|\n|1|2|\n\n- [x] 完成\n- [ ] 后续\n\n"
                       "\x60\x60\x60python\nprint(42)\n\x60\x60\x60")
        w = self.window()
        self.assertEqual(w.pane.title.text(),"标题")
        self.assertIn("☑ 完成",w.pane.view.toPlainText())
        self.assertIn("print(42)",w.pane.view.toPlainText())
        self.assertEqual(len(w.pane.sections),2)
        self.assertIn("<table",w.pane.view.toHtml())
        w.pane.toc.setCurrentIndex(1)
        with patch.object(w,"copy") as copy:
            w.pane.copy_section()
            self.assertTrue(copy.call_args[0][0].startswith("## 数据"))

    def test_actual_image_and_link(self):
        pic = QImage(15,9,QImage.Format_ARGB32)
        pic.fill(Qt.green)
        self.assertTrue(pic.save(str(self.root/"x.png")))
        self.make(text="# 入口\n![图](x.png)\n[转到](peer.md)")
        self.make("peer.md","# 第二份笔记")
        w = self.window()
        w.locate(w.shelf.search("入口")[0])
        doc = w.pane.view
        img = doc.loadResource(QTextDocument.ImageResource,QUrl("picture:0"))
        self.assertEqual(img.width(),15)
        self.assertTrue(doc.loadResource(QTextDocument.ImageResource,QUrl("file:///none.png")).isNull())
        doc.anchorClicked.emit(QUrl("localnote:1"))
        self.assertEqual(w.pane.doc.title,"第二份笔记")

    def test_demo_and_archived_history(self):
        w = self.window(True)
        self.assertTrue(w.pane.edit.isHidden())
        self.assertEqual(len(w.shelf.docs),11)
        self.assertEqual(w.pane.doc.version,3)
        w.pane.tabs.setCurrentIndex(1)
        self.assertIn("已采纳",w.pane.view.toPlainText())
        w.pane.follow(QUrl("version:1"))
        self.assertEqual(w.pane.doc.version,1)
        w.pane.tabs.setCurrentIndex(2)
        w.pane.b.setCurrentIndex(2)
        w.pane.compare()
        text = w.pane.view.toPlainText()
        self.assertIn("30 分钟",text)
        self.assertIn("25 分钟",text)
        w.query.setText("咖啡 93")
        w.list_notes()
        self.assertEqual(w.pane.doc.version,1)
        w.latest.setChecked(True)
        w.list_notes()
        self.assertEqual(w.notes.count(),0)
        w.filter()
        self.assertEqual(w.notes.count(),8)

    def test_editor_save_and_conflict(self):
        w = self.window()
        self.assertEqual(w.pages.currentIndex(),1)
        e = Editor(w,w.shelf,False)
        e.title.setText("学习笔记")
        e.folder.setCurrentText("读书")
        e.body.setPlainText("## 方法\n第一个例子")
        e.save()
        self.assertEqual(e.saved.path.parent,self.root/"读书")
        original = e.saved.path.read_bytes()
        w.refresh()
        newer = Editor(w,w.shelf,False,w.pane.doc,True)
        newer.body.setPlainText("## 方法\n第二个例子")
        newer.change.setText("替换例子")
        newer.save()
        self.assertEqual(e.saved.path.read_bytes(),original)
        with patch("desk.editor.tell") as tell:
            stale = Editor(w,w.shelf,False,w.pane.doc,True)
            stale.body.setPlainText("临时草稿")
            stale.save()
            tell.assert_called_once()
            self.assertEqual(stale.body.toPlainText(),"临时草稿")
            self.assertFalse(stale.saved)
        w.refresh()
        self.assertEqual(len(w.shelf.docs),2)
        self.assertEqual(w.shelf.events(e.saved.topic_id)[1]["text"],"替换例子")
        w.locate(newer.saved)
        w.pane.tabs.setCurrentIndex(2)
        self.assertIn("第二个例子",w.pane.view.toPlainText())

    def test_state_is_separate(self):
        p = self.make(text="private-body-not-in-settings")
        original = p.read_bytes()
        w = self.window()
        w.pane.favorite()
        w.project_toggle("读书")
        w.filter("收藏")
        self.assertEqual(w.notes.count(),1)
        w.filter(project="读书")
        self.assertEqual(w.notes.count(),1)
        w.history()
        self.assertEqual(w.prefs.get("recent",{}),{})
        w.toggle_dark()
        self.assertTrue(w.dark)
        self.assertNotIn(original,w.prefs.path.read_bytes())
        pref = Preferences(self.temp/"settings")
        self.addCleanup(pref.close)
        pref.bind(self.root)
        self.assertEqual(pref.get("starred",[]),[w.pane.doc.topic_id])
        pref.bind(self.temp/"other")
        self.assertFalse(pref.get("starred",[]))
        self.assertEqual(p.read_bytes(),original)

    def test_broken_revision_disables_cross_version_actions(self):
        d = files11.new(self.root,self.root,"题目","旧内容",[])
        files11.revise(self.root,d,"新内容","说明")
        d.path.write_text("外部修改",encoding="utf-8")
        w = self.window()
        self.assertIn(d.topic_id,w.shelf.broken)
        self.assertFalse(w.pane.tabs.isTabEnabled(2))
        self.assertFalse(w.pane.tabs.isTabEnabled(1))
        self.assertRaises(Refused,list,w.shelf.family(d.topic_id))

    def test_comparison_detects_stale_intermediate_without_refresh(self):
        a = files11.new(self.root,self.root,"读书笔记","原文",[])
        b = files11.revise(self.root,a,"修订","二版")
        files11.revise(self.root,b,"新文","三版")
        w = self.window()
        w.pane.tabs.setCurrentIndex(2)
        w.pane.a.setCurrentIndex(0)
        w.pane.compare()
        self.assertIn("V1 → V3",w.pane.view.toPlainText())
        b.path.write_bytes(b.path.read_bytes()+b"\n")
        w.pane.compare()
        self.assertIn("原件已变化",w.pane.view.toPlainText())
        self.assertNotIn("V1 → V3",w.pane.view.toPlainText())

    def test_resolution_and_theme(self):
        self.make()
        w = self.window()
        w.resize(980,590)
        for dark in [False,True]:
            if dark:
                w.toggle_dark()
            self.app.processEvents()
            self.assertGreater(w.pane.view.height(),150)
            self.assertLess(w.pane.copy.geometry().right(),w.pane.width())
        w.focus_reading()
        self.assertTrue(w.middle.isHidden())
        w.focus_reading()
        self.assertTrue(w.middle.isVisible())

    def test_backup_and_export(self):
        a = self.make("a/记录.md","---\ntitle: 自定义\n---\n备份")
        s = self.shelf()
        target = self.temp/"副本.md"
        exports.export(s,s.search()[0],target)
        self.assertEqual(target.read_bytes(),"备份".encode())
        self.assertRaises(FileExistsError,exports.export,s,s.search()[0],target)
        self.assertRaises(Refused,exports.export,s,s.search()[0],self.root/"副本.md")
        dest = self.temp/"files.zip"
        self.assertRaises(Refused,exports.backup,s,self.root/"files.zip")
        self.assertEqual(exports.backup(s,dest),1)
        with ZipFile(dest) as z:
            self.assertEqual(z.read("a/记录.md"),a.read_bytes())
        self.assertRaises(FileExistsError,exports.backup,s,dest)
        self.make("broken.md","---\nx: [\n---\n")
        self.assertRaises(Refused,exports.backup,s,self.temp/"bad.zip")
        self.assertFalse((self.temp/"bad.zip").exists())
