"""Exercise the installed binary using only bundled examples and disposable notes."""
import json
import os
import shutil
import sys
import tempfile
import traceback
import time
from zipfile import ZipFile
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QPushButton

from check_context import regular
from archive import record_header
from associations import list_links
from desk import editor, exports, files11, restore, window
from desk.link_dialog import LinkDialog
from desk.importer import Importer, prompt
from desk.widgets import ASSETS
from desk.theme import palette
from desk.window import Window, SAMPLES, Preferences


def run(app, output):
    files11._local(output)
    for p in reversed(output.parents):
        regular(p,True)
    output.mkdir()
    results = {"version":app.applicationVersion(),"frozen":bool(getattr(sys,"frozen",False)),
               "platform":app.platformName(),"checks":[],"errors":[]}

    def check(name, condition):
        if not condition:
            raise AssertionError(name)
        results["checks"].append(name)

    def grab(w, name):
        app.processEvents()
        pix = w.grab()
        pix = pix.scaledToWidth(w.width(),Qt.SmoothTransformation)
        check(name,pix.save(str(output/(name+".png"))))

    sys.excepthook = lambda *exc: results["errors"].append("".join(traceback.format_exception(*exc)))
    editor.tell = lambda *args: results["errors"].append(str(args[2]))
    try:
        from datetime import datetime, timedelta, timezone
        from zoneinfo import ZoneInfo
        from importlib.resources import files
        for key, expected in (("Australia/Sydney", (11, 10)), ("Asia/Shanghai", (8, 8))):
            region, city = key.split("/")
            resource = files("tzdata.zoneinfo." + region).joinpath(city)
            # Exercise packaged data even if a system IANA database is available.
            with resource.open("rb") as stream:
                bundled = ZoneInfo.from_file(stream, key=key)
            check("tzdata " + key, all(
                datetime(2026, month, 15, tzinfo=timezone.utc).astimezone(zone).utcoffset()
                == timedelta(hours=hours)
                for zone in (bundled, ZoneInfo(key))
                for month, hours in zip((1, 7), expected, strict=True)
            ))
        with tempfile.TemporaryDirectory(prefix="ai-desk-") as temp:
            root = Path(temp)/"notes"
            shutil.copytree(SAMPLES,root)
            from desk.welcome import Welcome
            from desk.integration import BUNDLE, resources
            check("integration payload",all((BUNDLE/rel).is_file() for rel in resources()))
            wizard=Welcome(Path("C:/Documents/AI Records"))
            wizard.setAttribute(Qt.WA_DontShowOnScreen)
            wizard.show()
            grab(wizard,"setup")
            wizard.path.setText(str(Path(temp)/"新建资料库"))
            wizard.start.click()
            check("create library",wizard.root.is_dir())
            w = Window(SAMPLES,Preferences(),True)
            w.setAttribute(Qt.WA_DontShowOnScreen)
            w.resize(1360,860)
            w.show()
            app.processEvents()
            p = w.pane
            check("Chinese title","专注阅读" in p.title.text())
            check("embedded archive",w.notes.count()==8 and p.doc.version==3 and "25 分钟" in p.view.toPlainText())
            grab(w,"library")
            p.visit()
            w.show_home()
            check("home overview", w.on_home and len(w.home.updates) == 6 and w.last_read().version == 3)
            grab(w,"home")
            w.filter()
            check("brand palette",palette(False).accent in w.styleSheet() and (ASSETS/"check.svg").is_file())
            w.toggle_dark()
            grab(w,"dark")
            check("night palette",palette(True).accent in w.styleSheet() and w.dark)
            w.resize(980,590)
            w.filter("混合")
            check("simple navigation",not w.filters_open and w.nav.count()<11)
            w.toggle_filters()
            for _ in range(3):
                app.processEvents()
            rects = [w.nav.itemAt(i).widget().geometry() for i in range(w.nav.count())
                     if w.nav.itemAt(i).widget()]
            check("compact navigation",len(rects)==5 and all(a.bottom()<b.top() for a,b in zip(rects,rects[1:],strict=False)))
            check("unified panel",w.filter_panel.isVisible() and w.folder.isVisible() and
                  w.filter_panel.scroll.horizontalScrollBar().maximum()==0)
            grab(w,"filter-compact")
            w.filter_panel.buttons["讨论"].click()
            check("type union",{d.kind for d in w.matches}=={"讨论","混合"})
            w.filter_panel.buttons["多版本"].click()
            check("facet intersection",w.matches and all(len(w.shelf.groups[d.topic_id])>1
                  and d.kind in ("讨论","混合") for d in w.matches))
            w.browse("收藏")
            check("retain filters across scopes",w.mode=="收藏" and w.filters=={"混合","讨论","多版本"} and not w.matches)
            w.clear_filters()
            check("clear within scope",w.mode=="收藏" and not w.filters and not w.matches)
            w.browse()
            w.filter_panel.buttons["混合"].click()
            w.toggle_filters()
            app.processEvents()
            check("summary outside panel",w.conditions.isVisible() and not w.filter_panel.isVisible() and
                  w.filter_btn.text().endswith("1"))
            grab(w,"compact")
            w.resize(1360,860)
            w.filter()
            w.toggle_dark()
            p.tabs.setCurrentIndex(1)
            check("timeline","已采纳" in p.view.toPlainText())
            p.tabs.setCurrentIndex(2)
            p.a.setCurrentIndex(0)
            p.compare()
            check("V1 vs V3","30 分钟" in p.view.toPlainText() and "25 分钟" in p.view.toPlainText())
            check("side by side",p.side.isChecked() and not p.restore_button.isEnabled())
            grab(w,"compare")
            w.toggle_dark()
            check("preserve comparison","V1 → V3" in p.view.toPlainText())
            w.toggle_dark()
            p.version(0)
            check("active version","V1" in w.notes.currentItem().data(Qt.UserRole+1)[3])
            w.forget()
            w.filter("最近阅读")
            check("cleared history",w.notes.count()==0)
            w.filter()
            w.focus_reading()
            w.focus_query()
            check("search returns to list",w.middle.isVisible())
            w.query.setText("咖啡 93")
            w.list_notes()
            check("historical search",w.notes.count()==1 and p.doc.version==1)
            grab(w,"search")
            w.load(root)
            tutorials = w.shelf.search(mode="教程")
            project = [d.topic_id for d in tutorials]
            w.prefs.set("projects",{"生活技巧":project, "阅读计划":[w.matches[0].topic_id],
                                    "旅行摄影":[w.matches[2].topic_id]})
            w.open_project("生活技巧")
            w.filter_btn.click()
            w.filter_panel.buttons["教程"].click()
            check("filter inside project",len(w.matches)==len(project)==3 and w.project=="生活技巧")
            w.filter_panel.buttons["多版本"].click()
            check("narrow to revisions",len(w.matches)==1 and "咖啡" in p.doc.title)
            grab(w,"filters")
            w.filter_panel.done.click()
            check("chips and reading",w.chips.isVisible() and p.isVisible() and len(w.chips.items)==2)
            grab(w,"refined")
            w.reset_filters.click()
            check("project retained",len(w.matches)==3 and w.project=="生活技巧")
            w.prefs.set("projects",{})
            w.filter()
            ed = editor.Editor(w,w.shelf,False)
            ed.setAttribute(Qt.WA_DontShowOnScreen)
            ed.title.setText("整理阅读笔记")
            ed.tags.setText("阅读，方法")
            ed.folder.setCurrentText("学习")
            ed.body.setPlainText("## 第一轮阅读\n\n> 先记录能复述的结论，再补充证据。\n\n"
                                 "| 内容 | 状态 |\n|---|---|\n| 通读 | 完成 |\n| 复核 | 进行中 |\n\n"
                                 "## 复核清单\n\n- [x] 保留示例\n- [ ] 核对数据\n\n"
                                 "\x60\x60\x60python\nprint('检查完成')\n\x60\x60\x60")
            ed.render()
            ed.show()
            grab(ed,"editor")
            check("Markdown preview","☑" in ed.preview.toPlainText() and "检查完成" in ed.preview.toPlainText())
            ed.save()
            original = ed.saved.path.read_bytes()
            w.shelf.refresh()
            w.locate(ed.saved)
            revised = editor.Editor(w,w.shelf,False,p.doc,True)
            revised.body.appendPlainText("\n\n## 补充材料\n新增段落")
            revised.change.setText("补充材料")
            revised.save()
            check("incremental index",w.shelf.refresh()==(1,0) and w.shelf.refresh()==(0,0))
            w.locate(revised.saved)
            check("immutable edit",p.doc.version==2 and ed.saved.path.read_bytes()==original)
            w.toggle_dark()
            check("theme",w.dark and "新增段落" in p.view.toPlainText())
            dest = Path(temp)/"backup.zip"
            exports.backup(w.shelf,dest)
            with ZipFile(dest) as z:
                check("backup",len(z.namelist())==13 and z.testzip() is None)
            w.toggle_dark()
            w.load(Path(temp)/"我的资料库", startup=True)
            check("empty library",w.on_home and not w.home.updates and not w.shelf.root.exists())
            grab(w,"welcome")
            from desk import transfer
            request = "f"*24
            sample16 = (ASSETS/"example.md").read_text("utf8")
            packet = (f'<!-- AR:IMPORT version="1" destination="学习/阅读" action="save" request="{request}" -->\n'
                      +sample16+"\n"+transfer.END)
            _, draft16, _ = transfer.resolve(packet, request, None)
            check("AR clipboard packet",draft16.structured and draft16.tags[0]=="学习/阅读")
            file16 = Path(temp)/f"ar-{request}.md"
            file16.write_text(packet,encoding="utf8")
            ref = f'<!-- AR:FILE version="1" name="{file16.name}" -->'
            check("AR file packet",transfer.resolve(ref,request,temp)[1]==draft16)
            check("AR one-shot off by default", w.receiver.key is None)
            check("AR prompt",request in transfer.instruction(prompt(),request))
            recv=w.receiver
            w.load(wizard.root,startup=True)
            class TestClipboard:
                def __init__(self):
                    self.dataChanged=self
                def connect(self,fn):
                    self.listener=fn
                def disconnect(self,fn):
                    self.listener=None
                def setText(self,msg):
                    self.msg=msg
                def text(self):
                    return self.msg
            from desk import receiver
            class LocalApp:
                cb=TestClipboard()
                clipboard=staticmethod(lambda: LocalApp.cb)
                activeModalWidget=staticmethod(lambda: None)
            old_app, old_tray,old_copy=receiver.QApplication,receiver.QSystemTrayIcon,w.copy
            try:
                receiver.QApplication=LocalApp
                receiver.QSystemTrayIcon=type("NoTray",(),{"isSystemTrayAvailable":staticmethod(lambda:False)})
                w.copy=LocalApp.cb.setText
                w.prefs.set("ar_explained",True)
                recv.arm()
                check("fresh prompt",recv.key in LocalApp.cb.msg and recv.banner.isVisible() and LocalApp.cb.listener==recv.changed)
                msg=packet.replace(request,recv.key)
                LocalApp.cb.setText(msg.replace(transfer.END,""))
                recv.read()
                check("reject partial",recv.key and not w.shelf.docs)
                LocalApp.cb.setText(msg)
                recv.read()
                check("real receiver import",not recv.key and len(w.shelf.docs)==1 and LocalApp.cb.listener is None)
                w.show_home()
                recv.view.click()
                check("receipt returns to record",not w.on_home and w.pane.doc is not None)
                recv.arm()
                LocalApp.cb.setText(packet.replace(request,recv.key))
                recv.read()
                check("real receiver duplicate",len(w.shelf.docs)==1 and not recv.key)
                from desk import conversation, merging, portable
                seed = p.doc
                original = seed.path.read_bytes()
                p.archive_more.click()
                check("one-shot target",recv.target.record_id==seed.record_id
                      and recv.key in LocalApp.cb.msg and seed.record_id not in LocalApp.cb.msg)
                changed = packet.replace(request,recv.key).replace("通勤阅读计划","第二周 · 调整节奏").replace("20 分钟","25 分钟").replace("15 分钟","20 分钟")
                LocalApp.cb.setText(changed)
                recv.read()
                check("renamed revision",p.doc.version==2 and p.doc.title==seed.title
                      and p.doc.change=="第二周 · 调整节奏" and seed.path.read_bytes()==original)
                conversation.copy_ai(w,p.doc)
                check("continue with actual content","25 分钟" in LocalApp.cb.msg and seed.record_id not in LocalApp.cb.msg
                      and "$find-discussion" not in LocalApp.cb.msg)
                grab(w,"continue")
                p.archive_more.click()
                LocalApp.cb.setText(changed.replace(changed.split('request="')[1][:24],recv.key))
                recv.read()
                check("repeat renamed",len(w.shelf.docs)==2 and not recv.key)
                recv.dismiss()
                other=portable.save(w.shelf,portable.parse(sample16.replace("通勤阅读计划","周三阅读补充").replace("20 分钟","12 分钟").replace("15 分钟","7 分钟")))
                w.refresh()
                w.locate(w.shelf.groups[seed.topic_id][-1])
                join = conversation.JoinDialog(w,p.doc)
                join.setAttribute(Qt.WA_DontShowOnScreen)
                join.mode.setCurrentIndex(join.mode.findData("stage"))
                join.items.item(0).setCheckState(Qt.Checked)
                join.show()
                grab(join,"merge")
                join.apply.click()
                w.refresh()
                check("stage without replacing conclusion",len(w.matches)==1 and p.versions.count()==3
                      and p.doc.version==2 and p.doc.topic_id==seed.topic_id)
                p.version(2)
                check("stage visible","周三阅读补充" in p.warning.text() and p.title.text()==seed.title)
                p.tabs.setCurrentIndex(2)
                check("stage comparison","12 分钟" in p.view.toPlainText() and not p.restore_button.isVisible())
                grab(w,"stage")
                zipfile=Path(temp)/"relations.zip"
                exports.backup(w.shelf,zipfile)
                with ZipFile(zipfile) as saved:
                    check("relationship backup",".ar-merges/relations.json" in saved.namelist())
                undo=conversation.JoinDialog(w,p.doc,True)
                undo.items.item(0).setCheckState(Qt.Checked)
                undo.apply.click()
                w.refresh()
                check("separate again",len(w.matches)==2 and seed.path.read_bytes()==original)
                merging.merge(w.shelf,w.shelf.groups[seed.topic_id][-1],other)
                w.refresh()
                w.locate(other)
                check("one group and correct V3",p.versions.currentText().startswith("V3")
                      and len(w.shelf.search(filters={"多版本"}))==1)
                grab(w,"version-group")
                check("quoted search",not w.shelf.search('“3 分钟”') and w.shelf.search('"25 分钟"'))
                check("unknown external",len(w.shelf.search(mode="未核对"))==1 and not w.shelf.search(mode="部分可核对"))
            finally:
                recv.stop()
                receiver.QApplication,receiver.QSystemTrayIcon,w.copy=old_app,old_tray,old_copy
            w.load(Path(temp)/"我的资料库",startup=True)
            check("bundled prompt","format: ai-record/v1" in prompt())
            dialog = Importer(w)
            dialog.setAttribute(Qt.WA_DontShowOnScreen)
            dialog.show()
            dialog.open_file(ASSETS/"example.md")
            sample = dialog.raw.toPlainText()
            check("import preview",dialog.confirm.isEnabled() and "15 分钟" in dialog.preview.toPlainText()
                  and not w.shelf.root.exists())
            grab(dialog,"import")
            dialog.save()
            doc = dialog.saved
            check("external record",doc.scope=="外部导入" and doc.coverage=="unknown")
            w.load(w.shelf.root)
            check("reopen and search",w.shelf.search("通勤",tags=["阅读"])[0].record_id==doc.record_id
                  and "原对话未核验" in p.warning.text())
            grab(w,"record")
            p.tabs.setCurrentIndex(1)
            check("decision history","已采纳" in p.view.toPlainText() and "45 分钟" in p.view.toPlainText())
            grab(w,"decisions")
            again = Importer(w)
            again.populate("\x60\x60\x60markdown\n"+sample+"\n\x60\x60\x60")
            check("AI response wrapper",again.draft.structured)
            check("duplicate",len(again.copies)==1 and again.confirm.text()=="打开已有记录")
            again.raw.setPlainText(sample.replace("20 分钟","22 分钟").replace("15 分钟","17 分钟"))
            again.render()
            check("explicit parent",again.relation.count()==2 and again.relation.currentIndex()==-1 and not again.confirm.isEnabled())
            again.setAttribute(Qt.WA_DontShowOnScreen)
            again.show()
            check("simple preview",again.raw_frame.isHidden() and again.decision.isVisible())
            check("single decision",again.relation.isHidden() and again.independent.isVisible()
                  and again.continue_button.isVisible())
            grab(again,"import-decision")
            again.continue_button.click()
            again.raw.appendPlainText("复核阅读时长。")
            again.render()
            check("keep revision after edits",again.relation.currentData().record_id==doc.record_id)
            again.save()
            w.shelf.refresh()
            w.locate(again.saved)
            p.tabs.setCurrentIndex(2)
            check("external revision",p.doc.version==2 and "22 分钟" in p.view.toPlainText()
                  and doc.path.read_text(encoding="utf-8")==doc.markdown)
            chapter = restore.restore(w.shelf, doc, again.saved, "当前结论")
            w.shelf.refresh()
            check("restore section",chapter.version==3 and "复核阅读时长" in chapter.body
                  and "20 分钟" in chapter.body)
            whole = restore.restore(w.shelf, doc, chapter)
            w.shelf.refresh()
            check("restore snapshot",whole.version==4 and whole.body==doc.body and
                  len(list(w.shelf.family(doc.topic_id)))==4)
            # Exercise real link storage, the asynchronous dialog and a restored
            # backup with a synthetic archive in a disposable library.
            sandbox = Path(temp)/"links"
            folder = sandbox/"2026-12"
            folder.mkdir(parents=True)
            ident = "c"*32
            note = folder/f"复习计划-{ident}.md"
            head = record_header(record_id=ident, title="专注阅读 · 每日复习计划", kind="讨论",
                                 tags=["学习"], date="2026-12-24T16:23:00+11:00", scope="本次讨论",
                                 source="Codex", source_thread="b049de7a" * 8, source_checkpoint="e"*64)
            blob = "\n".join(head+["", "> **范围检查 · 未发现明显缺口**", "", "## 当前结论", "第二周进行复盘。"]).encode()
            note.write_bytes(blob)
            w.load(sandbox)
            w.locate(w.shelf.docs[ident])
            copied = []
            original_copy, w.copy = w.copy, copied.append
            p.continue_button.click()
            check("one click continuation", copied==["$find-discussion 继续讨论 "+ident])
            copied.clear()
            menu = w.note_menu()
            for item in menu.actions()[:2]:
                item.trigger()
            check("continue and summary",copied==["$find-discussion 继续讨论 "+ident,
                                                   "## 当前结论\n第二周进行复盘。"])
            copied.clear()
            home = Path(temp)/"测试 Codex"
            skill = home/"skills/save-discussion/SKILL.md"
            old_home, old_tell = window.codex_home, window.tell
            messages = []
            try:
                window.codex_home = lambda: home
                window.tell = lambda _, title, detail: messages.append(detail)
                w.copy_save_command()
                check("missing skill leaves clipboard alone", not copied and len(messages)==1
                      and "安装" in messages[0])
                skill.parent.mkdir(parents=True)
                skill.touch()
                w.copy_save_command()
                check("copy local save command", copied==[
                    f"[$save-discussion]({skill.as_posix()}) 请按链接中的本机技能整理并保存本次讨论。"])
            finally:
                window.codex_home, window.tell = old_home, old_tell
                w.copy = original_copy
            dialog = LinkDialog(w, p.doc)
            dialog.setAttribute(Qt.WA_DontShowOnScreen)
            dialog.show()

            def settle():
                until = time.monotonic()+6
                while dialog.request and time.monotonic() < until:
                    app.processEvents()
                    time.sleep(.01)
                if dialog.request:
                    raise AssertionError("link dialog timeout")

            settle()
            dialog.items.setCurrentRow(0)
            check("conversation link",dialog.items.count()==1 and dialog.remove.isEnabled())
            grab(dialog,"links")
            dialog.load(("b049de7a"*8,ident))
            settle()
            check("unlink without revision",not dialog.items.count() and not list_links(sandbox,ident)
                  and note.read_bytes()==blob)
            dialog.close()
            restored = Path(temp)/"restored"
            bundle = Path(temp)/"links.zip"
            exports.backup(w.shelf,bundle)
            with ZipFile(bundle) as z:
                z.extractall(restored)
            check("restore unlinked",list_links(restored,ident)==[] and
                  (restored/"2026-12"/note.name).read_bytes()==blob)
            w.show_home()
            (folder/"随记.md").write_text("# 随记\n\n确认自动刷新。", encoding="utf8")
            until = time.monotonic()+6
            while len(w.shelf.docs)<2 and time.monotonic()<until:
                app.processEvents()
                time.sleep(.02)
            check("watch active library", len(w.home.updates)==2 and len(w.shelf.search("确认自动刷新"))==1)
            prefs = Path(temp)/"desktop"
            check("enable projection", w.shelf.set_cache(prefs))
            w.close()
            w = Window(sandbox, Preferences(prefs), startup=True)
            check("cached startup", w.on_home and w.shelf.cache_hits==2)
            tasks = Path(temp)/"待办测试"
            tasks.mkdir()
            old = files11.new(tasks, tasks, "检查列表", "- [ ] 阅读第七章", [])
            w.load(tasks, startup=True)
            w.setAttribute(Qt.WA_DontShowOnScreen)
            w.show()
            app.processEvents()

            def pending_buttons():
                return [b for b in w.home.findChildren(QPushButton)
                        if b.isVisible() and b.text().startswith("待验证")]

            check("pending on home", len(pending_buttons()) == 1)
            pending_buttons()[0].click()
            check("pending opens latest", w.latest.isChecked() and w.pane.doc.record_id == old.record_id)
            files11.revise(tasks,old,"- [x] 阅读第七章","完成阅读")
            w.refresh()
            check("completed hidden",w.notes.count()==0)
            w.show_home()
            app.processEvents()
            check("pending cleared",not pending_buttons() and not w.latest.isChecked())
            w.filter("待验证")
            check("pending history retained",w.pane.doc.record_id==old.record_id and
                  "[ ] 阅读第七章" in old.path.read_text("utf8"))
            from desk import trash, trash_ui
            chain = w.shelf.groups[old.topic_id]
            from desk.organize import Organizer, RecordForm
            w.prefs.set("projects",{"读书":[]})
            w.open_project("读书")
            check("empty project",not w.matches and w.start.text()=="加入资料" and w.add_members.isEnabled())
            picker = Organizer(w,"add","读书")
            picker.mark(True)
            picker.apply_button.click()
            check("project keeps historical query",w.project=="读书" and w.filters=={"待验证"}
                  and w.pane.doc.record_id==old.record_id)
            w.clear_filters()
            check("add project member",len(w.matches)==1 and w.pane.doc.version==2 and w.remove_members.isEnabled())
            form = RecordForm(w,w.pane.doc)
            form.new_name.setText("学习")
            form.tags.setText("课程")
            form.favorite.setChecked(True)
            form.apply_button.click()
            check("organize record",w.projects()["学习"]==[old.topic_id] and old.topic_id in w.prefs.get("starred",[])
                  and w.extra_tags[old.topic_id]==["课程"])
            picker = Organizer(w,"remove","读书")
            picker.mark(True)
            picker.apply_button.click()
            check("remove from one group",not w.matches and w.projects()["学习"]==[old.topic_id]
                  and len(w.shelf.docs)==2 and not trash.batches(tasks))
            w.open_project("学习")
            picker = Organizer(w,"batch")
            picker.operation.setCurrentIndex(picker.operation.findData("unstar"))
            picker.mark(True)
            picker.apply_button.click()
            check("batch organize",old.topic_id not in w.prefs.get("starred",[]))
            check("recycle menu", bool(trash_ui.entries(w, w.pane.doc)))
            before = {d.path:d.path.read_bytes() for d in chain}
            key = trash.recycle(tasks,chain)
            w.refresh(True)
            check("trash excluded", not w.shelf.docs and not w.shelf.search("阅读"))
            trash.finish(tasks,key,trash.read_batch(tasks,key))
            w.refresh(True)
            check("restore bytes", all(p.read_bytes()==b for p,b in before.items()) and len(w.shelf.docs)==2)
            key = trash.recycle(tasks,[chain[-1]])
            trash.finish(tasks,key,trash.read_batch(tasks,key),True)
            w.refresh(True)
            check("purge latest", not trash.batches(tasks) and list(w.shelf.docs)==[old.record_id])
            w.close()
            app.processEvents()
            from desktop import practice_window
            old_home = os.environ.get("CODEX_HOME")
            practice = practice_window(Path(temp)/"preview")
            try:
                check("isolated practice window",practice.practice and len(practice.shelf.docs)==2
                      and practice.shelf.root.parent==Path(temp)/"preview")
                practice.choose()
                practice.integration()
                check("practice blocks install and switch","练习" in practice.statusBar().currentMessage())
            finally:
                practice.close()
                if old_home is None:
                    os.environ.pop("CODEX_HOME",None)
                else:
                    os.environ["CODEX_HOME"]=old_home
            check("sample originals",all((root/p.relative_to(SAMPLES)).read_bytes()==p.read_bytes()
                                         for p in SAMPLES.rglob("*.md")))
    except Exception:
        results["errors"].append(traceback.format_exc())
    with (output/"verify.json").open("x",encoding="utf-8") as stream:
        json.dump(results,stream,ensure_ascii=False,indent=2)
    return int(bool(results["errors"]))
