"""An opt-in, one-reply clipboard receiver owned by one library window."""
from html import escape
from dataclasses import replace
from datetime import datetime
from secrets import token_hex
from time import monotonic
from PySide6.QtCore import QObject, QStandardPaths, QTimer, Qt
from PySide6.QtWidgets import QApplication, QSystemTrayIcon, QMenu, QDialog, QVBoxLayout

from desk.widgets import box, btn, label
from PySide6.QtWidgets import QSizePolicy
from desk import portable, transfer
from desk.editor import tell
from desk.importer import prompt, ERRORS
from desk.shelf import Stale
from library import MAX_BYTES, normalize


class Receiver(QObject):
    def __init__(self, win):
        super().__init__(win)
        self.win = win
        self.key = None
        self.target = None
        self.expected = None
        self.hint = ""
        self.receipt = None
        self.tray = None
        self.timer = QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.timeout.connect(self.expire)
        self.pending = QTimer(self)
        self.pending.setSingleShot(True)
        self.pending.timeout.connect(self.read)
        self.banner,row=box(True,"bar",(22,10,22,10),10)
        self.title=label("","category")
        self.detail=label("")
        self.detail.setWordWrap(True)
        self.detail.setSizePolicy(QSizePolicy.Ignored,QSizePolicy.Preferred)
        self.clock=label("","brand")
        self.again=btn("重新复制",lambda:self.arm(self.file,target=self.target))
        self.manual=btn("手动导入",win.import_note)
        self.last=None
        self.view=btn("查看记录",self.open_record)
        self.folder=btn("打开所在位置",lambda:self.open_record(True))
        self.cancel_button=btn("停止接收",self.cancel,"flat")
        for widget in (self.title,self.detail,self.clock,self.again,self.manual,self.view,self.folder,self.cancel_button):
            row.addWidget(widget,1 if widget is self.detail else 0)
        self.banner.hide()
        self.tick=QTimer(self)
        self.tick.timeout.connect(self.countdown)
        self.disappear=QTimer(self)
        self.disappear.setSingleShot(True)
        self.disappear.timeout.connect(self.dismiss)

    def saved(self,doc,status):
        view = self.win.shelf.view
        version = ("阶段 " if view.mode(doc.topic_id)=="stage" else "V")+str(view.number(doc))
        if status=="已归档" and doc.version>1:
            status = "已更新版本"
        if status=="已打开":
            status = "已存在，未重复保存"
        self.last=replace(doc,body="",markdown="")
        message = f"{doc.title}  ·  {version}"
        self.report(status,message+"\n"+str(doc.path),self.last)
        self.update_banner(status,message+"  ·  "+doc.path.parent.name,10)
        return f"{status} · {message}\n{doc.path}"

    def report(self,status,message,doc=None):
        # Current window and current library only. Never retain a clipboard payload.
        self.receipt = (self.win.shelf,datetime.now().strftime("%H:%M:%S"),status,message,doc)

    def show_result(self):
        if not self.receipt or self.receipt[0] is not self.win.shelf:
            tell(self.win,"上次归档结果","本次打开资料库后还没有归档结果。")
            return
        shelf,when,status,message,doc = self.receipt
        dialog = QDialog(self.win)
        dialog.setWindowTitle("上次归档结果")
        dialog.resize(530,210)
        layout = QVBoxLayout(dialog)
        layout.setContentsMargins(22,22,22,22)
        layout.setSpacing(12)
        layout.addWidget(label(status+"  ·  "+when,"heading"))
        detail = label(message)
        detail.setWordWrap(True)
        detail.setTextInteractionFlags(Qt.TextSelectableByMouse)
        layout.addWidget(detail,1)
        bar,row = box(True,space=10)
        row.addStretch()
        if doc:
            row.addWidget(btn("查看记录",dialog.accept,"mainAction"))
            row.addWidget(btn("打开所在位置",lambda:dialog.done(2)))
        row.addWidget(btn("关闭",dialog.reject))
        layout.addWidget(bar)
        choice = dialog.exec()
        dialog.deleteLater()
        if doc and choice in (1,2) and shelf is self.win.shelf:
            self.open_record(choice==2,doc)

    def open_record(self,folder=False,doc=None):
        from desk import actions
        doc = doc or self.last
        if doc is None:
            return
        try:
            doc=self.win.shelf.current(doc)
        except (*ERRORS,Stale):
            if not self.key:
                self.dismiss()
            self.win.notice("原件已变化，请刷新资料库。")
            return
        if folder:
            actions.folder(self.win,doc)
        else:
            self.win.reveal_results()
            self.win.locate(doc)

    def dismiss(self):
        self.last=None
        self.banner.hide()
        if self.tray and not self.key:
            self.tray.hide()

    def countdown(self):
        if self.key:
            remain=max(0,int(self.deadline-monotonic()+0.999))
            if not remain:
                self.expire()
            else:
                self.clock.setText(f"{remain//60:02d}:{remain%60:02d}")

    def update_banner(self,title,detail,seconds=0):
        self.disappear.stop()
        self.title.setText(title)
        self.detail.setText(detail)
        self.detail.setToolTip(escape(detail))
        self.banner.show()
        self.again.setVisible(bool(self.key))
        self.clock.setVisible(bool(self.key))
        self.manual.setVisible(not seconds)
        self.view.setVisible(bool(seconds))
        self.folder.setVisible(bool(seconds))
        self.cancel_button.setText("停止接收" if self.key else "关闭")
        if seconds:
            self.disappear.start(seconds*1000)

    def waiting(self):
        step="先下载原名文件，再复制定位指令" if self.file else "复制回复代码块"
        destination = "续存至《"+self.target.title+"》" if self.target else "保存至  "+str(self.shelf.root)
        self.update_banner("等待文件" if self.file else "等待回复",
            "① 提示词已复制    ② 发到 AI 原对话    ③ "+step+"\n"+destination)
        self.countdown()

    def arm(self, file=False, *, target=None):
        w = self.win
        if w.demo:
            return
        expected = None
        if target:
            try:
                w.shelf.refresh()
                target = portable.check_target(w.shelf,target)
                expected = portable.target_stamp(w.shelf,target)
                target = replace(target,body="",markdown="")
            except (*ERRORS,Stale) as exc:
                w.notice(str(exc) or "主记录已变化，请刷新并重新选择。")
                return
        if self.key and monotonic() < self.deadline:
            if self.file == file and expected==self.expected and self.shelf is w.shelf:
                w.copy(transfer.instruction(prompt(),self.key,file,hint=self.hint,continuing=bool(target)))
                self.waiting()
                w.notice("已再次复制本次提示词，原请求仍然有效。")
                return
            if not tell(w, "切换接收方式或目标", "切换后原提示词将失效。确定切换？", True):
                return
        self.stop()
        if not w.prefs.get("ar_explained", False):
            if not tell(w, "接收一次 AI 归档",
                        f"将复制一条专用 Prompt。接下来 15 分钟内，AR 会检查新复制的文本，"
                        f"只将带本次请求码的完整记录自动保存到：\n{w.shelf.root}\n\n"
                        "普通复制内容不记录、不上传。继续归档将为指定记录新增版本。普通归档遇到同名或历史标记会先预览。文件模式只查找下载目录中指定的本次文件。"
                        "可从归档菜单或托盘停止，关窗即停。确定开始？", True):
                return
            w.prefs.set("ar_explained", True)
        key = token_hex(12)
        self.target = target
        self.expected = expected
        self.hint = (target.thread_hint if target else "") or token_hex(12)
        message = transfer.instruction(prompt(),key,file,hint=self.hint,continuing=bool(target))
        w.copy(message)
        self.key = key
        self.file = file
        self.shelf = w.shelf
        self.deadline = monotonic()+900
        self.timer.start(900000)
        self.tick.start(1000)
        self.waiting()
        QApplication.clipboard().dataChanged.connect(self.changed)
        w.commands.setText("等待文件 ▾" if file else "等待回复 ▾")
        w.commands.setToolTip("15 分钟内接收一次，点击可停止\n"+str(w.shelf.root))
        if QSystemTrayIcon.isSystemTrayAvailable():
            if not self.tray:
                self.tray = QSystemTrayIcon(w.logo,w)
                self.menu = QMenu(w)
                self.menu.addAction("打开 AI Records", self.show)
                self.menu.addAction("停止接收",self.cancel)
                self.tray.setContextMenu(self.menu)
                self.tray.messageClicked.connect(self.show)
                self.tray.activated.connect(self.activate)
            self.tray.setToolTip("AI Records | 正在接收一次")
            self.tray.show()
        w.notice("已复制提示词，发给 AI 后"+("先下载文件，再复制定位指令" if file else "复制回复代码块")+"。15 分钟内有效。")

    def activate(self, reason):
        if reason == QSystemTrayIcon.Trigger:
            self.show()

    def show(self):
        if self.win.isMinimized():
            self.win.showNormal()
        self.win.raise_()
        self.win.activateWindow()

    def stop(self, *, reset=False):
        if reset:
            self.receipt = None
        self.target = None
        self.hint = ""
        self.expected = None
        self.last=None
        self.disappear.stop()
        self.tick.stop()
        self.banner.hide()
        if self.key:
            QApplication.clipboard().dataChanged.disconnect(self.changed)
            self.pending.stop()
            self.timer.stop()
            self.key = None
            self.shelf = None
            self.win.commands.setText("归档 ▾")
            self.win.commands.setToolTip("复制归档 Prompt、导入 Markdown 或使用 Codex")
        if self.tray:
            self.tray.hide()

    def notify(self, message):
        self.win.notice(message)
        if self.tray:
            self.tray.setToolTip("AI Records | 正在接收一次" if self.key else "AI Records | 已停止接收")
            self.tray.show()
            self.tray.showMessage("AI Records",message)

    def cancel(self):
        active=self.key
        self.stop()
        if not active:
            return
        self.report("已停止接收","本次没有写入。可重新发起或手动导入。")
        self.win.notice("已停止接收")

    def expire(self):
        self.stop()
        self.report("接收超时","本次没有写入。可用 Ctrl+I 手动导入。")
        self.update_banner("接收超时","可手动导入已有结果，或重新发起归档。")
        self.notify("本次接收已超时。可用 Ctrl+I 手动导入。")

    def changed(self):
        self.pending.start(120)

    def read(self):
        if not self.key:
            return
        if monotonic() >= self.deadline:
            self.expire()
            return
        self.receive(QApplication.clipboard().text())

    def receive(self,text):
        if not self.key or monotonic()>=self.deadline:
            return
        if ("<!-- AR:END -->" in text[-80:] or "format: ai-record/v1" in text[:320]) and self.key not in text[:240]:
            self.report("尚未保存","本次请求未匹配，请复制本次完整回复。")
            self.update_banner("未匹配本次请求","请复制含开头与结束标记的完整回复，或手动导入。")
            return
        if text.lstrip().startswith("<!-- AR:") and self.key not in text[:240]:
            self.report("尚未保存","本次请求未匹配，请复制本次完整回复。")
            self.update_banner("请求不匹配","请复制本次 AI 回复，或手动导入旧结果。")
            return
        if not text.lstrip().startswith(("<!-- AR:", "\x60\x60\x60", "~~~")) or self.key not in text[:240]:
            return
        if self.file and '<!-- AR:FILE' in text[:64]:
            downloads = QStandardPaths.writableLocation(QStandardPaths.DownloadLocation)
        else:
            downloads = None
        try:
            if len(text)>MAX_BYTES:
                raise ValueError("内容超过上限，请精简后手动导入。")
            raw,draft,action = transfer.resolve(text,self.key,downloads)
        except (*ERRORS, TypeError) as e:
            self.report("尚未保存",str(e)+" 可重新复制完整回复。")
            self.update_banner("尚未保存",str(e)+" 可重新复制完整回复。")
            self.notify("未保存，请重新复制完整结果或拖入文件。"+str(e))
            return
        shelf = self.shelf
        target,expected,hint = self.target,self.expected,self.hint
        self.stop()
        w = self.win
        if w.demo or shelf is not w.shelf:
            return
        if QApplication.activeModalWidget():
            message = "窗口正在编辑，未保存。请用 Ctrl+I 手动导入并核对目标。"
            self.report("尚未保存",message)
            self.update_banner("尚未保存",message)
            self.notify(message)
            return
        try:
            shelf.refresh()
            copies,parents = portable.duplicates(shelf,draft,target=target)
            same = any(normalize(d.title)==normalize(draft.title) for d in shelf.docs.values())
            if target:
                portable.check_target(shelf,target,expected)
            mismatch = draft.thread_hint and draft.thread_hint!=hint
            if target:
                mismatch = mismatch or normalize(draft.source)!=normalize(target.source)
                mismatch = mismatch or any(p.topic_id!=target.topic_id for p in parents)
            if (action=="preview" or (target and copies and shelf.view.owner(copies[0].topic_id)!=target.topic_id)
                    or (not copies and (mismatch or shelf.errors or shelf.broken
                                        or (not target and (same or parents))))):
                self.show()
                self.report("等待确认","当前尚未保存，请核对导入预览。")
                w.import_note(raw=raw,target=target)
                return
            if copies:
                saved = shelf.current(copies[0])
                status = "已存在，未重复保存"
            else:
                saved = portable.save(shelf,draft,target,expected=expected)
                status = "已归档"
            shelf.refresh()
            doc = shelf.current(shelf.docs[saved.record_id])
            if doc.digest != saved.digest:
                raise Stale
            w.update_folders()
            w.reveal_results()
            w.locate(doc)
            self.notify(self.saved(doc,status))
        except (*ERRORS, Stale, KeyError) as e:
            self.show()
            self.report("需要核对",str(e) or "请刷新并核对原件，勿重复操作。")
            tell(w,"请核对归档结果","请刷新并核对原件，勿重复操作。\n"+str(e))
