"""Refine the current scope without changing the sidebar selection."""
from html import escape

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QCheckBox, QFrame, QGridLayout, QLineEdit,
                               QPushButton, QScrollArea, QSizePolicy, QVBoxLayout, QWidget)
from desk.pane import combo, popup
from desk.widgets import box, btn, clear_layout, label

KINDS = ("教程", "讨论", "混合", "笔记")
FACETS = (*KINDS, "外部导入", "待验证", "部分可核对", "未核对", "多版本")


def caption(key):
    return {"部分可核对": "对话有缺口", "多版本": "有历史版本"}.get(key, key)


class Option(QPushButton):
    """Make selection visible without relying on the palette alone."""
    def __init__(self, text, callback, *, tag=False):
        super().__init__()
        self.full = text
        self.tag = tag
        self.setObjectName("facet")
        self.setCursor(Qt.PointingHandCursor)
        self.setCheckable(True)
        self.setMinimumHeight(32)
        self.setAccessibleName(("标签 " if tag else "")+text)
        self.toggled.connect(self.render)
        self.clicked.connect(lambda: callback())
        self.render()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if self.tag:
            self.render()

    def render(self):
        text = ("✓ " if self.isChecked() else "")+self.full
        if self.tag:
            text = self.fontMetrics().elidedText(text, Qt.ElideRight, max(1, self.width()-26))
        self.setText(text.replace("&", "&&"))


class Refinements(QFrame):
    """Reading and filtering share the same space. The result list stays active."""
    def __init__(self, win):
        super().__init__()
        self.win = win
        self.buttons = {}
        self.tag_key = None
        self.limit = 12
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        head, row = box(True, "filterHead", (22, 13, 18, 12), 8)
        row.addWidget(label("筛选资料", "subhead"))
        row.addStretch()
        row.addWidget(btn("收起  ×", win.toggle_filters, "flat"))
        layout.addWidget(head)
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAsNeeded)
        body, col = box(margins=(22, 18, 22, 18), space=14)
        self.scroll.setWidget(body)
        layout.addWidget(self.scroll, 1)
        hint = label("类型可多选，符合其中一种即可。核对状态单选，其他条件需同时满足。", "meta")
        hint.setWordWrap(True)
        col.addWidget(hint)

        def group(name, keys=()):
            frame, line = box(True, space=7)
            title = label(name, "filterLabel")
            title.setFixedWidth(46)
            line.addWidget(title)
            for key in keys:
                control = Option(caption(key), lambda value=key: win.toggle_condition(value))
                self.buttons[key] = control
                line.addWidget(control)
            col.addWidget(frame)
            return line

        group("类型", KINDS).addStretch()
        group("来源", ("外部导入",)).addStretch()
        group("状态", ("待验证",)).addStretch()
        group("核对", ("部分可核对", "未核对")).addStretch()
        self.buttons["待验证"].setToolTip("包含待验证事项或未勾选的任务")
        self.buttons["部分可核对"].setToolTip("已报告可见内容有缺口，或只能核对部分对话")
        self.buttons["未核对"].setToolTip("外部记录未独立核对原文，未标记明确缺口。旧记录根据原有标记显示。")
        versions = group("版本", ("多版本",))
        self.latest = QCheckBox("只查最新版")
        self.latest.setToolTip("默认也查历史版本。同一条结果的所有条件均需在同一个版本中满足。")
        self.latest.clicked.connect(lambda: win.list_notes())
        versions.addWidget(self.latest)
        versions.addStretch()
        self.folder = combo()
        self.folder.setAccessibleName("按文件夹筛选")
        self.folder.setToolTip("包含子目录。新建笔记时默认使用所选文件夹。")
        self.folder.activated.connect(lambda: win.list_notes())
        group("目录").addWidget(self.folder, 1)
        self.search = QLineEdit()
        self.search.setPlaceholderText("查找标签 · 可多选")
        self.search.setAccessibleName("查找标签")
        self.search.setClearButtonEnabled(True)
        self.search.setMaxLength(150)
        self.search.textChanged.connect(self.find_tags)
        group("标签").addWidget(self.search, 1)
        tags_box = QWidget()
        self.grid = QGridLayout(tags_box)
        self.grid.setContentsMargins(53, 0, 0, 0)
        self.grid.setSpacing(6)
        col.addWidget(tags_box)
        self.more = btn("", self.show_more, "flat")
        col.addWidget(self.more)
        col.addStretch()
        foot, row = box(True, "filterFoot", (20, 12, 20, 12), 10)
        self.clear = btn("清除筛选", win.clear_filters, "flat")
        self.done = btn("", win.toggle_filters, "mainAction")
        row.addWidget(self.clear)
        row.addStretch()
        row.addWidget(self.done)
        layout.addWidget(foot)

    def begin(self):
        self.search.clear()
        self.limit = 12
        self.scroll.verticalScrollBar().setValue(0)
        self.sync()

    def sync(self):
        for key, control in self.buttons.items():
            control.setChecked(key in self.win.filters)
        self.clear.setEnabled(bool(self.win.active_conditions()))
        count = len(self.win.matches)
        self.done.setText(f"查看 {count} 条结果" if count else "返回列表")
        self.populate()

    def find_tags(self):
        self.limit = 12
        self.populate()

    def show_more(self):
        self.limit += 24
        self.populate()

    def populate(self):
        w = self.win
        query = self.search.text().strip().casefold()
        key = (w.tag_counts, self.limit, query)
        if self.tag_key == key:
            for name, button in self.tag_buttons.items():
                button.setChecked(name in w.tags)
            return
        self.tag_key = key
        self.tag_buttons = {}
        clear_layout(self.grid)
        tags = [tag for tag, count in w.tag_counts.most_common() if query in tag.casefold()]
        if not tags:
            self.grid.addWidget(label("没有匹配的标签" if query else "当前资料库暂无标签", "meta"), 0, 0, 1, 3)
        for i, tag in enumerate(tags[:self.limit]):
            button = Option(tag, lambda value=tag: w.tag(value), tag=True)
            button.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)
            button.setChecked(tag in w.tags)
            button.setToolTip(escape(tag))
            self.tag_buttons[tag] = button
            self.grid.addWidget(button, i//3, i%3)
        for col in range(3):
            self.grid.setColumnStretch(col, 1)
        self.more.setVisible(len(tags) > self.limit)
        self.more.setText(f"更多标签（还有 {max(0, len(tags)-self.limit)} 个）")


class ConditionStrip(QWidget):
    """Keep two lines at most. Overflow opens a menu of removable conditions."""
    def __init__(self, win):
        super().__init__()
        self.win = win
        self.items = []
        self.key = None
        self.more = btn("", self.expand, "filterChip")
        self.more.setParent(self)
        self.more.hide()
        self.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)

    def expand(self):
        popup(self.more, [(text+"    ×", lambda x=key: self.win.remove_condition(*x))
                          for key, text, b in self.items if b.isHidden()])

    def sync(self, conditions):
        key = (tuple(conditions), self.win.dark)
        if key == self.key:
            return
        self.key = key
        for _, _, button in self.items:
            button.hide()
            button.deleteLater()
        self.items = []
        for kind, value, text in conditions:
            token = (kind, value)
            b = btn("", lambda x=token: self.win.remove_condition(*x), "filterChip")
            b.setParent(self)
            b.setToolTip(escape("移除筛选 · "+text))
            b.setAccessibleName("移除筛选 "+text)
            self.items.append((token, text, b))
        self.arrange()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.arrange()

    def arrange(self):
        width = self.width()
        line = x = 0
        left = len(self.items)
        self.more.hide()
        for i, (_, text, button) in enumerate(self.items):
            button.ensurePolished()
            fm = button.fontMetrics()
            needed = min(width, fm.horizontalAdvance(text+"  ×")+21)
            if line == 0 and x and x+needed > width:
                line, x = 1, 0
            if line and x+needed+(65 if left > 1 else 0) > width:
                for _, _, other in self.items[i:]:
                    other.hide()
                self.more.setText(f"+{left}")
                self.more.setAccessibleName(f"查看其余 {left} 个筛选条件")
                self.more.setToolTip(escape("、".join(name for _, name, _ in self.items[i:])))
                self.more.setGeometry(x, 30, min(width-x, 60), 26)
                self.more.show()
                break
            shown = fm.elidedText(text, Qt.ElideRight, max(1, needed-21-fm.horizontalAdvance("  ×")))
            button.setText(shown.replace("&", "&&")+"  ×")
            button.setGeometry(x, line*30, needed, 26)
            button.show()
            x += needed+5
            left -= 1
        self.setFixedHeight(26+line*30 if self.items else 0)
