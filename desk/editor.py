"""Explicit writes only. Keep the editor and draft open on any validation failure."""
from pathlib import Path
import re

from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QKeySequence, QShortcut
from PySide6.QtWidgets import (QComboBox, QDialog, QLineEdit, QMessageBox, QPlainTextEdit,
                               QSplitter, QVBoxLayout)
from check_context import Refused
from desk import files11
from desk.formatting import Markdown
from desk.widgets import Reader, box, btn, label


def tell(parent, title, detail, confirm=False):
    msg = QMessageBox(parent)
    msg.setWindowTitle(title)
    msg.setTextFormat(Qt.PlainText)
    msg.setText(detail)
    msg.setIcon(QMessageBox.Question if confirm else QMessageBox.Information)
    yes = msg.addButton("确定" if confirm else "知道了", QMessageBox.AcceptRole)
    if confirm:
        msg.setDefaultButton(msg.addButton("取消", QMessageBox.RejectRole))
    msg.exec()
    return msg.clickedButton() is yes


class Editor(QDialog):
    def __init__(self, parent, shelf, dark, original=None, revision=False, folder=""):
        super().__init__(parent)
        self.setWindowTitle("编辑笔记" if revision else "新建 Markdown 笔记")
        self.setMinimumSize(780, 500)
        self.resize(1120, 730)
        self.root, self.base, self.saved = shelf.root, original if revision else None, None
        self.dirty = False
        main = QVBoxLayout(self)
        main.setContentsMargins(22, 18, 22, 18)
        main.setSpacing(12)
        top, row = box(True, space=10)
        self.title = QLineEdit()
        self.title.setPlaceholderText("笔记标题")
        self.title.setMaxLength(200)
        self.title.setReadOnly(revision)
        self.tags = QLineEdit()
        self.tags.setPlaceholderText("标签，用逗号分隔")
        self.tags.setReadOnly(revision)
        self.folder = QComboBox()
        self.folder.setEditable(True)
        self.folder.setMaximumWidth(250)
        self.folder.addItems([".", *sorted(shelf.folders)])
        self.folder.setCurrentText(folder or ".")
        self.folder.setEnabled(not revision)
        if original:
            self.title.setText(original.title + ("" if revision else " · 副本"))
            self.tags.setText("，".join(original.tags))
            self.folder.setCurrentText(original.path.parent.relative_to(shelf.root).as_posix())
        row.addWidget(self.title, 4)
        row.addWidget(self.tags, 3)
        row.addWidget(label("子目录", "meta"))
        row.addWidget(self.folder, 2)
        main.addWidget(top)
        hint = (f"将生成独立的 V{original.version+1} 文件，当前版本和历史文件保持原样。" if revision else
                "保存为 UTF-8 的 .md 文件。子目录可直接输入，点号表示资料库根目录。")
        main.addWidget(label(hint, "meta"))
        split = QSplitter(Qt.Horizontal)
        self.body = QPlainTextEdit()
        self.body.setPlaceholderText("在这里写 Markdown …")
        self.body.setAcceptDrops(False)
        self.body.setPlainText(original.body if original else "")
        self.preview = Reader()
        self.preview.dark = dark
        for title, widget in (("Markdown", self.body), ("实时预览", self.preview)):
            frame, col = box(margins=(7,0,7,0), space=8)
            col.addWidget(label(title, "category"))
            col.addWidget(widget)
            split.addWidget(frame)
        split.setSizes([510, 510])
        main.addWidget(split, 1)
        bottom, row = box(True, space=12)
        self.change = QLineEdit()
        self.change.setMaxLength(500)
        self.change.setPlaceholderText("写下本次修改的内容或理由，便于以后追溯")
        if revision:
            row.addWidget(self.change, 1)
        else:
            self.change.hide()
            row.addWidget(label("Ctrl + S   保存笔记", "meta"))
            row.addStretch()
        row.addWidget(btn("取消", self.reject))
        save = btn("保存新版本" if revision else "保存笔记", self.save, "mainAction")
        row.addWidget(save)
        for b in bottom.findChildren(type(save)):
            b.setAutoDefault(False)
        main.addWidget(bottom)
        self.timer = QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.timeout.connect(self.render)
        for signal in (self.title.textChanged, self.body.textChanged, self.tags.textChanged,
                       self.folder.currentTextChanged, self.change.textChanged):
            signal.connect(self.modified)
        QShortcut(QKeySequence.Save, self, activated=self.save)
        self.render()
        (self.body if original else self.title).setFocus()

    def modified(self):
        self.dirty = True
        self.timer.start(230)

    def destination(self):
        folder = Path(self.folder.currentText().strip() or ".")
        if folder.anchor or ".." in folder.parts or ":" in str(folder):
            raise ValueError("请填写库内相对子目录。")
        return self.root/folder

    def render(self):
        try:
            renderer = Markdown(self.root, self.destination(), self.preview.dark)
            body = self.body.toPlainText()
            if len(body) > 150000:
                self.preview.setPlainText("长文已暂停实时预览，保存后可在阅读器查看。")
                return
            html = renderer.render(body)
            self.preview.display_html(html, renderer.files, self.root)
        except (OSError, ValueError, Refused, RecursionError):
            self.preview.setPlainText("暂时无法预览，请检查子目录和 Markdown 格式。")

    def save(self):
        try:
            text = self.body.toPlainText()
            if self.base:
                self.saved = files11.revise(self.root, self.base, text, self.change.text().strip() or "修订正文")
            else:
                tags = [s.strip() for s in re.split("[,，;；]", self.tags.text()) if s.strip()]
                self.saved = files11.new(self.root, self.destination(), self.title.text(), text, tags)
        except (OSError, ValueError, Refused, RecursionError, OverflowError) as exc:
            tell(self, "保存未完成", str(exc) or "请检查文件格式和目录权限。")
            return
        self.dirty = False
        self.accept()

    def reject(self):
        if not self.dirty or tell(self, "放弃草稿", "还有内容未保存。确定放弃本次修改？", True):
            super().reject()
