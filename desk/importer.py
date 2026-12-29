"""Explicit, preview-first import into the active library. No background clipboard access."""
from html import escape
from pathlib import Path
import sqlite3

from PySide6.QtCore import Qt, QTimer, QSignalBlocker
from PySide6.QtWidgets import (QApplication, QComboBox, QDialog, QFileDialog, QPlainTextEdit,
                               QPushButton, QSizePolicy, QSplitter, QVBoxLayout)

from check_context import Refused
from desk import portable, transfer
from desk.editor import tell
from desk.shelf import Stale
from desk.formatting import Markdown, record_html
from desk.widgets import ASSETS, Reader, box, btn, icon, label

ERRORS = (OSError, ValueError, Refused, RecursionError, OverflowError, sqlite3.Error)


def prompt():
    return (ASSETS/"record-prompt.txt").read_text(encoding="utf-8")


def dropped_file(mime):
    urls = mime.urls()
    if len(urls) == 1 and urls[0].isLocalFile():
        path = Path(urls[0].toLocalFile())
        if path.is_absolute() and path.suffix.lower() == ".md":
            return path


class Importer(QDialog):
    def __init__(self, win):
        super().__init__(win)
        self.shelf = win.shelf
        self.dark = win.dark
        self.saved = None
        self.parent_choice = None
        self.reindexed = False
        self.fallback = "导入的笔记"
        self.setWindowTitle("导入 Markdown")
        self.setMinimumSize(760, 500)
        self.resize(1060, 730)
        self.setAcceptDrops(True)
        main = QVBoxLayout(self)
        main.setContentsMargins(24, 22, 24, 20)
        main.setSpacing(14)
        bar, row = box(True, space=10)
        row.addWidget(label("导入 Markdown", "heading"))
        row.addStretch()
        self.raw_toggle=btn("收起原文",self.toggle_raw)
        row.addWidget(self.raw_toggle)
        self.copy = btn("复制 AI 整理指令", self.copy_prompt, "flat")
        self.copy.setIcon(icon("copy", self.dark))
        row.addWidget(self.copy)
        row.addWidget(btn("选择文件", self.choose))
        row.addWidget(btn("粘贴文本", self.paste))
        main.addWidget(bar)
        self.state = label("", "alert")
        self.state.setWordWrap(True)
        self.state.setMaximumHeight(78)
        main.addWidget(self.state)
        split = QSplitter(Qt.Horizontal)
        self.raw = QPlainTextEdit()
        self.raw.setPlaceholderText(
            "拖入一份 .md 文件，或在这里粘贴 Markdown。\n\n"
            "在其他 AI 中使用\n\n"
            "1. 复制右上角的整理指令。\n"
            "2. 发到要整理的原对话。\n"
            "3. 把生成的文件或文字带回这里。")
        self.raw.setAcceptDrops(False)
        self.preview = Reader()
        self.preview.dark = self.dark
        self.preview.default_size = 15
        for name, child in (("Markdown 原文", self.raw), ("阅读预览", self.preview)):
            frame, col = box(margins=(2,0,2,0), space=8)
            col.addWidget(label(name, "category"))
            col.addWidget(child, 1)
            split.addWidget(frame)
        self.raw_frame=split.widget(0)
        split.setSizes([435, 565])
        main.addWidget(split, 1)
        dest = label("保存到   " + str(self.shelf.root), "meta")
        dest.setTextInteractionFlags(Qt.TextSelectableByMouse)
        dest.setToolTip(escape(str(self.shelf.root)))
        dest.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        main.addWidget(dest)
        footer, row = box(True, space=10)
        self.decision,choices=box(True,"bar",(8,8,8,8),10)
        main.insertWidget(2,self.decision)
        choices.addWidget(label("发现同名资料","category"))
        self.relation = QComboBox()
        self.relation.setPlaceholderText("请选择保存方式…")
        self.relation.setMinimumWidth(220)
        self.relation.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
        self.relation.currentIndexChanged.connect(self.choose_relation)
        choices.addWidget(self.relation,1)
        self.continue_button=btn("保存为新版本",lambda:self.relation.setCurrentIndex(1))
        choices.addWidget(self.continue_button)
        self.compare=btn("查看差异",self.diff)
        choices.addWidget(self.compare)
        self.independent=btn("另存为独立主题",lambda:self.relation.setCurrentIndex(0))
        choices.addWidget(self.independent)
        self.info = label("", "meta")
        self.info.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        row.addWidget(self.info, 1)
        row.addWidget(btn("取消", self.reject))
        self.confirm = btn("确认导入", self.save, "mainAction")
        row.addWidget(self.confirm)
        main.addWidget(footer)
        for b in self.findChildren(QPushButton):
            b.setAutoDefault(False)
        self.timer = QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.timeout.connect(self.render)
        self.raw.textChanged.connect(self.modified)
        self.render()
        self.raw.setFocus()

    def toggle_raw(self):
        self.raw_frame.setVisible(self.raw_frame.isHidden())
        self.raw_toggle.setText("查看原文" if self.raw_frame.isHidden() else "收起原文")

    def diff(self):
        import difflib
        doc=self.relation.currentData()
        if not doc and self.relation.count()==2:
            doc=self.relation.itemData(1)
        if not doc or not self.draft:
            tell(self,"选择对比版本","请先选择要续存的记录。")
            return
        try:
            old=self.shelf.current(doc)
        except (*ERRORS,Stale):
            tell(self,"版本变化","请关闭预览，刷新后重试。")
            return
        dialog=QDialog(self)
        dialog.setWindowTitle("对比正文 · − 原内容  /  + 新内容")
        dialog.resize(760,520)
        layout=QVBoxLayout(dialog)
        text=QPlainTextEdit()
        text.setReadOnly(True)
        layout.addWidget(text)
        if max(len(old.body),len(self.draft.body))>80000:
            text.setPlainText("长文分段显示，先是原文，再是新内容。\n\n"+old.body+"\n\n──── 新内容 ────\n"+self.draft.body)
        else:
            lines=difflib.unified_diff(old.body.splitlines(),self.draft.body.splitlines(),fromfile=f"V{old.version}",tofile="本次导入",lineterm="")
            text.setPlainText("\n".join(lines) or "正文一致，请核对标签和来源。")
        layout.addWidget(btn("返回预览",dialog.accept))
        dialog.exec()

    def copy_prompt(self):
        QApplication.clipboard().setText(prompt())
        self.copy.setText("已复制整理指令")
        QTimer.singleShot(2500, self, lambda: self.copy.setText("复制 AI 整理指令"))

    def dragEnterEvent(self, event):
        if dropped_file(event.mimeData()):
            event.acceptProposedAction()

    def dropEvent(self, event):
        path = dropped_file(event.mimeData())
        if path:
            event.acceptProposedAction()
            self.open_file(path)

    def choose(self):
        name, _ = QFileDialog.getOpenFileName(self, "导入 Markdown", "", "Markdown (*.md)",
                                              options=QFileDialog.DontResolveSymlinks)
        if name:
            self.open_file(Path(name))

    def open_file(self, path):
        try:
            self.populate(portable.from_file(path), path.stem)
        except UnicodeError:
            tell(self, "无法读取文件", "请先将文件另存为 UTF-8 编码。")
        except ERRORS as exc:
            tell(self, "无法读取文件", str(exc) or "请选择本机 UTF-8 Markdown 文件。")

    def paste(self):
        try:
            self.populate(QApplication.clipboard().text())
        except ERRORS as exc:
            tell(self, "无法粘贴", str(exc))

    def populate(self, text, fallback="导入的笔记"):
        text = portable.normalize(text)
        if self.raw.toPlainText().strip() and not tell(self, "替换原文", "用新内容替换当前原文？", True):
            return
        self.fallback = fallback
        self.parent_choice = None
        self.raw.setPlainText(text)
        self.render()
        if self.draft and not self.raw_frame.isHidden():
            self.toggle_raw()

    def modified(self):
        self.confirm.setEnabled(False)
        self.timer.start(230)

    def choose_relation(self, *_):
        d = self.relation.currentData()
        self.parent_choice = (d.record_id, d.digest) if d else None
        self.action()
        self.confirm.setEnabled(bool(self.draft) and self.relation.currentIndex()>=0 and not self.timer.isActive())

    def action(self, *_):
        self.confirm.setText("请先选择保存方式" if self.relation.count() and self.relation.currentIndex()<0 else
                             "打开已有记录" if self.copies else
                             "保存新版本" if self.relation.currentIndex() > 0 else ("确认另存" if self.relation.count() else "确认导入"))

    def render(self):
        self.timer.stop()
        self.confirm.setEnabled(False)
        self.copies = []
        self.draft = None
        with QSignalBlocker(self.relation):
            self.relation.clear()
        self.decision.hide()
        self.action()
        self.info.setText("确认前不会写入文件")
        text = self.raw.toPlainText()
        if not text.strip():
            self.parent_choice = None
            self.state.setText("支持 AI Record v1 和普通笔记。每次导入一份 UTF-8 文件，最大 2 MiB。")
            self.preview.setPlainText("")
            return
        try:
            packet = transfer.unwrap(text)
            if packet.startswith("<!-- AR:"):
                d, action = transfer.parse_packet(packet)
            else:
                d = portable.parse(text, self.fallback)
            self.copies, parents = portable.duplicates(self.shelf, d)
            if self.copies:
                status = "这份内容已在资料库中。可以直接打开，无需重复保存。"
            else:
                status = "标准记录  ·  "+d.kind+"  ·  外部导入，原对话未核验。" if d.structured else ""
                status += d.notice
                if parents:
                    with QSignalBlocker(self.relation):
                        self.relation.addItem("另存为独立主题", None)
                        self.relation.setCurrentIndex(-1)
                        for p in parents:
                            self.relation.addItem(f"保存新版本   V{p.version} → V{p.version+1}   ·   {p.record_id[:8]}", p)
                            if self.parent_choice == (p.record_id, p.digest):
                                self.relation.setCurrentIndex(self.relation.count()-1)
                    self.continue_button.setVisible(len(parents)==1)
                    self.decision.show()
                    status += "  续存保留历史，另存会创建独立主题。"
                if self.parent_choice and self.relation.currentData() is None:
                    status += "  原关联已失效，请确认是否另存为独立主题。"
                    self.parent_choice = None
            self.state.setText(status)
            meta = "   ·   ".join([x for x in [d.source, d.date, *["#"+tag for tag in d.tags]] if x])
            self.info.setText("无需改动已有文件" if self.copies else meta or ("按月份归档" if d.structured else "保存到根目录"))
            md = Markdown(self.shelf.root, self.shelf.root, self.dark, allow_files=False)
            try:
                html = md.render(d.body, d.title)
                if d.structured:
                    html = record_html(html, md.sections, d.kind, self.dark)
                self.preview.display_html("<h2>"+escape(d.title)+"</h2><p>"+escape(meta)+"</p>"+html)
            except ValueError:
                self.preview.setPlainText(d.title+"\n\n"+d.body)
            self.draft = d
            self.action()
            self.confirm.setEnabled(not parents or bool(self.copies) or self.relation.currentIndex()>=0)
        except ERRORS as exc:
            if self.raw_frame.isHidden():
                self.toggle_raw()
            self.state.setText(str(exc) or "请检查文档格式。")
            self.preview.setPlainText("请修改左侧的内容后再导入。")

    def save(self):
        if self.timer.isActive() or not self.draft or not self.confirm.isEnabled():
            return
        try:
            self.reindexed = True
            if self.copies:
                self.shelf.refresh()
                if self.copies[0].record_id not in self.shelf.docs:
                    raise Stale
                self.saved = self.shelf.current(self.copies[0])
            else:
                self.saved = portable.save(self.shelf, self.draft, self.relation.currentData())
        except (*ERRORS, Stale) as exc:
            self.render()
            tell(self, "请核对导入结果", str(exc) or "文件已变化，请刷新后重试。")
            return
        self.accept()
