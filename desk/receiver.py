"""An opt-in, one-reply clipboard receiver owned by one library window."""
from html import escape
from secrets import token_hex
from time import monotonic
from PySide6.QtCore import QObject, QStandardPaths, QTimer
from PySide6.QtWidgets import QApplication, QSystemTrayIcon, QMenu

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
        self.again=btn("重新复制",lambda:self.arm(self.file))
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
        self.last=doc
        self.update_banner(status,f"{doc.title}  ·  V{doc.version}  ·  {doc.path.parent.name}",10)

    def open_record(self,folder=False):
        from desk import actions
        if self.last is None:
            return
        try:
            doc=self.win.shelf.current(self.last)
        except (*ERRORS,Stale):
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
        self.update_banner("等待文件" if self.file else "等待回复",
            "① 提示词已复制    ② 发到 AI 原对话    ③ "+step+"\n保存至  "+str(self.shelf.root))
        self.countdown()

    def arm(self, file=False):
        w = self.win
        if w.demo:
            return
        if self.key and monotonic() < self.deadline:
            if self.file == file:
                w.copy(transfer.instruction(prompt(), self.key, file))
                self.waiting()
                w.notice("已再次复制本次提示词，原请求仍然有效。")
                return
            if not tell(w, "切换接收方式", "切换后原提示词将失效。确定切换？", True):
                return
        self.stop()
        if not w.prefs.get("ar_explained", False):
            if not tell(w, "接收一次 AI 归档",
                        f"将复制一条专用 Prompt。接下来 15 分钟内，AR 会检查新复制的文本，"
                        f"只将带本次请求码的完整记录自动保存到：\n{w.shelf.root}\n\n"
                        "普通复制内容不记录、不上传。同名记录先预览。文件模式只查找下载目录中指定的本次文件。"
                        "可从归档菜单或托盘停止，关窗即停。确定开始？", True):
                return
            w.prefs.set("ar_explained", True)
        key = token_hex(12)
        message = transfer.instruction(prompt(),key,file)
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

    def stop(self):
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
        self.win.notice("已停止接收")

    def expire(self):
        self.stop()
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
            self.update_banner("未匹配本次请求","请复制含开头与结束标记的完整回复，或手动导入。")
            return
        if text.lstrip().startswith("<!-- AR:") and self.key not in text[:240]:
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
            self.update_banner("尚未保存",str(e)+" 可重新复制完整回复。")
            self.notify("未保存，请重新复制完整结果或拖入文件。"+str(e))
            return
        shelf = self.shelf
        self.stop()
        w = self.win
        if w.demo or shelf is not w.shelf or QApplication.activeModalWidget():
            self.notify("窗口正在切换或编辑，请用 Ctrl+I 手动导入。")
            return
        try:
            shelf.refresh()
            copies,_ = portable.duplicates(shelf,draft)
            same = any(normalize(d.title)==normalize(draft.title) for d in shelf.docs.values())
            if action=="preview" or (not copies and (same or shelf.errors or shelf.broken)):
                self.show()
                w.import_note(raw=raw)
                return
            if copies:
                saved = shelf.current(copies[0])
                status = "已存在，未重复保存"
            else:
                saved = portable.save(shelf,draft)
                status = "已归档"
            shelf.refresh()
            doc = shelf.current(shelf.docs[saved.record_id])
            if doc.digest != saved.digest:
                raise Stale
            w.update_folders()
            w.reveal_results()
            w.locate(doc)
            self.saved(doc,status)
            self.notify(f"{status} · V{doc.version} · {doc.title}\n{doc.path}")
        except (*ERRORS, Stale, KeyError) as e:
            self.show()
            tell(w,"请核对归档结果","请刷新并核对原件，勿重复操作。\n"+str(e))
