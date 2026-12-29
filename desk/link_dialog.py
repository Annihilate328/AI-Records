"""Manage one topic's local associations without loading conversation content."""
from functools import partial
from pathlib import Path

from PySide6.QtCore import QObject, QThreadPool, Qt, Signal, Slot
from PySide6.QtWidgets import QDialog, QListWidget, QPushButton, QVBoxLayout

import associations
from check_context import Refused
from desk.editor import tell
from desk.shelf import local
from desk.theme import palette
from desk.widgets import box, btn, icon, label

SAMPLES = Path(__file__).resolve().parent / "samples"


def can_manage_links(win, doc):
    return (doc is not None and not win.demo and not local(doc) and win.shelf.root != SAMPLES
            and doc.topic_id not in win.shelf.broken)


class _Request(QObject):
    """The worker holds only a snapshot of the target, never the live shelf or UI."""
    finished = Signal(object)

    def run(self, root, topic, target):
        try:
            if target:
                associations.unlink(root, topic, *target)
                result = True
            else:
                result = associations.list_links(root, topic)
        except (Refused, OSError, ValueError, OverflowError, RecursionError):
            result = None
        self.finished.emit(result)


class LinkDialog(QDialog):
    def __init__(self, win, doc):
        super().__init__(win)
        self.win, self.doc, self.root = win, doc, win.shelf.root
        self.request = None
        self.writing = False
        self.links = []
        self.setAttribute(Qt.WA_DeleteOnClose)
        self.setWindowTitle("对话关联")
        self.setMinimumSize(540, 360)
        self.resize(600, 430)
        main = QVBoxLayout(self)
        main.setContentsMargins(22, 20, 22, 18)
        main.setSpacing(12)
        top, row = box(True, space=10)
        row.addWidget(label("对话关联", "heading"))
        row.addStretch()
        self.refresh = btn("刷新", self.load, "flat")
        self.refresh.setIcon(icon("refresh", win.dark))
        row.addWidget(self.refresh)
        main.addWidget(top)
        title = label(doc.title, "subhead")
        title.setWordWrap(True)
        main.addWidget(title)
        main.addWidget(label(f"主题 {doc.topic_id[:8]}   ·   包含所有版本   ·   仅显示对话的匿名标记", "meta"))
        self.state = label("", "alert")
        self.state.setWordWrap(True)
        main.addWidget(self.state)
        self.items = QListWidget()
        self.items.setAccessibleName("关联的对话及最后保存记录")
        colors = palette(win.dark)
        self.items.setStyleSheet(
            "QListWidget::item {padding:10px;border-radius:6px;}"
            f"QListWidget::item:selected {{background:{colors.active};color:{colors.accent};}}")
        self.items.itemSelectionChanged.connect(self.select)
        main.addWidget(self.items, 1)
        hint = label("要建立或恢复关联，请在原对话里用资料标题续存。\n$save-discussion 续存 资料标题", "meta")
        hint.setTextInteractionFlags(Qt.TextSelectableByMouse)
        main.addWidget(hint)
        bottom, row = box(True, space=10)
        self.remove = btn("解除所选关联…", self.confirm, "mainAction")
        self.dismiss = btn("关闭", self.reject)
        row.addWidget(self.remove)
        row.addStretch()
        row.addWidget(self.dismiss)
        main.addWidget(bottom)
        for button in self.findChildren(QPushButton):
            button.setAutoDefault(False)
        self.load()

    def reject(self):
        if not self.writing:
            super().reject()

    def select(self):
        self.remove.setEnabled(self.request is None and bool(self.items.selectedItems()))

    def load(self, target=None, *, removed=False):
        if self.request is not None:
            return
        self.links = []
        self.items.clear()
        self.remove.setEnabled(False)
        if not can_manage_links(self.win, self.doc) or self.win.shelf.root != self.root:
            self.state.setText("当前主题不可用，请关闭窗口并刷新资料库。")
            return
        self.writing = target is not None
        self.removed = removed
        self.dismiss.setEnabled(not self.writing)
        self.refresh.setEnabled(False)
        status = "正在解除关联…" if self.writing else "正在核对关联…"
        self.state.setText("已解除关联，正在刷新列表…" if removed else status)
        self.request = _Request()
        self.request.finished.connect(self.complete, Qt.QueuedConnection)
        QThreadPool.globalInstance().start(partial(self.request.run, self.root, self.doc.topic_id, target))

    @Slot(object)
    def complete(self, result):
        self.request = None
        writing, self.writing = self.writing, False
        self.dismiss.setEnabled(True)
        self.refresh.setEnabled(True)
        if result is None:
            if self.removed:
                self.state.setText("已解除关联，但未能更新列表。请刷新后核对。")
            else:
                self.state.setText("未能确认解除结果，请刷新关联并核对后再试。" if writing else
                                   "无法核对关联，请检查资料库权限及原件，刷新后再试。")
        elif writing:
            self.load(removed=True)
            self.win.notice("已解除对话关联，所有版本的正文均已保留。")
        else:
            self.links = result
            for link in self.links:
                date = link["date"][:16].replace("T", " ")
                self.items.addItem(f"对话 {link['thread_key'][:12]}     ·     最后保存 V{link['version']}     ·     {date}")
            if self.removed:
                remaining = f"还关联 {len(self.links)} 个对话。" if self.links else "本主题暂无其他关联。"
                self.state.setText("已解除关联，所有版本均已保留。" + remaining)
            else:
                self.state.setText(f"已关联 {len(self.links)} 个对话。选择一项可单独解除，保留所有版本。" if self.links else
                                   "本主题暂无对话关联。旧版保存和外部导入不会自动建立关联。")

    def confirm(self):
        selection = self.items.selectedItems()
        if self.request is not None or len(selection) != 1:
            return
        item = selection[0]
        link = self.links[self.items.row(item)]
        detail = (f"解除以下对话与《{self.doc.title}》（主题 {self.doc.topic_id[:8]}）的关联？\n\n{item.text()}\n\n"
                  "所有版本的正文都会保留。此对话下次默认保存时，如无其他关联会新建主题，"
                  "否则按剩余关联处理。之后可按标题续存，重新建立关联。")
        if tell(self, "解除对话关联", detail, True):
            self.load((link["thread_key"], link["record_id"]))
