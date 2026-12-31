"""Library overview assembled from the open shelf and its local reading history."""
from heapq import nlargest
from html import escape

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QHBoxLayout, QLabel, QScrollArea, QSizePolicy

from desk.pane import combo
from desk.filters import caption
from desk.widgets import box, btn, clear_layout, icon, label


class ElidedLabel(QLabel):
    def __init__(self, text, name):
        super().__init__()
        self.full = text
        self.setTextFormat(Qt.PlainText)
        self.setObjectName(name)
        self.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)

    def resizeEvent(self, event):
        self.setText(self.fontMetrics().elidedText(self.full, Qt.ElideRight, self.width()))
        super().resizeEvent(event)


class Home(QScrollArea):
    def __init__(self, window):
        super().__init__()
        self.win = window
        self.setObjectName("home")
        self.setWidgetResizable(True)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        canvas, self.main = box(name="homeCanvas", margins=(24, 14, 24, 14), space=10)
        self.setWidget(canvas)

    def entry(self, doc, resume=False):
        w = self.win
        from desk.conversation import marker
        text = marker(w.shelf.view, doc)
        title = w.shelf.view.title(doc)
        button = btn("", lambda: w.locate(doc), "homeTile" if resume else "homeRow")
        button.setAccessibleName(("继续阅读  " if resume else "") + f"{title}  {text}")
        button.setToolTip(escape(doc.title))
        button.setMinimumHeight(52 if resume else 44)
        button.setMaximumHeight(76 if resume else 68)
        button.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        row = QHBoxLayout(button)
        row.setContentsMargins(12, 0, 12, 0)
        row.setSpacing(12)
        symbol = {"讨论":"chat", "教程":"book", "混合":"layers"}.get(doc.kind, "note")
        glyph = label("", "" if resume else "homeIcon")
        glyph.setPixmap(icon("time" if resume else symbol, w.dark, selected=True).pixmap(18, 18))
        glyph.setFixedSize(36, 36)
        glyph.setAlignment(Qt.AlignCenter)
        row.addWidget(glyph)
        if resume:
            row.addWidget(ElidedLabel(title, "homeTitle"), 1)
            row.addWidget(label(text, "meta"))
            row.addWidget(label("继续阅读  →", "homeCount"))
        else:
            body, lines = box(name="homeText", space=1)
            lines.addWidget(ElidedLabel(title, "homeTitle"))
            detail = f"{doc.kind}   ·   {text}     {w.shelf.summary(doc) or doc.path.name}"
            lines.addWidget(ElidedLabel(detail, "meta"))
            row.addWidget(body, 1, Qt.AlignVCenter)
            row.addWidget(label(doc.date.strftime("%Y.%m.%d"), "meta"))
        for i in range(row.count()):
            row.itemAt(i).widget().setAttribute(Qt.WA_TransparentForMouseEvents)
        return button

    def empty(self):
        w = self.win
        issues = len(w.shelf.errors)
        self.main.addStretch(2)
        mark = label()
        mark.setPixmap(icon("alert" if issues else "book", w.dark, selected=True).pixmap(36, 36))
        self.main.addWidget(mark, 0, Qt.AlignCenter)
        title = f"{issues} 项需要核对" if issues else "从第一份资料开始"
        self.main.addWidget(label(title, "heading"), 0, Qt.AlignCenter)
        hint = ("当前资料库没有可读文件。请查看异常详情，或打开其他资料库。" if issues else
                "把提示词发给 AI，再复制回复中的代码块，资料就会保存到这里。")
        self.main.addWidget(label(hint, "meta"), 0, Qt.AlignCenter)
        self.main.addSpacing(6)
        bar, row = box(True, "homeText", space=10)
        if issues:
            row.addWidget(btn("查看异常", w.health, "mainAction"))
        else:
            row.addWidget(btn("复制归档提示词", w.receiver.arm, "mainAction"))
            row.addWidget(btn("导入 Markdown", w.import_note))
        row.addWidget(btn("打开已有资料库", w.choose))
        self.main.addWidget(bar, 0, Qt.AlignCenter)
        self.main.addWidget(btn("体验示例库  →", w.examples, "flat"), 0, Qt.AlignCenter)
        self.main.addStretch(3)

    def pending(self):
        w, s = self.win, self.win.shelf
        actions = [(name, count, lambda key=name: w.open_pending(key))
                   for name, count in w.pending_counts().items()]
        actions.append(("文件异常", len(s.errors), w.health))
        if any(n for _, n, _ in actions):
            frame, row = box(True, "homeText", space=10)
            row.addWidget(label("待处理", "meta"))
            for name, count, slot in actions:
                if count:
                    row.addWidget(btn(f"{caption(name)}  {count:,}  →", slot, "flat"))
            row.addStretch()
            self.main.addWidget(frame)

    def rebuild(self):
        w, s = self.win, self.win.shelf
        clear_layout(self.main)
        head, row = box(True, name="homeHeading", space=4)
        title = "示例库" if w.demo else (s.root.name or "资料库")
        name = ElidedLabel(title, "heading")
        name.setMinimumWidth(62)
        name.setMaximumWidth(min(210, 28 * len(title)))
        name.setToolTip(escape(title))
        row.addWidget(name, 1)
        if s.groups:
            row.addSpacing(12)
            starred = set(w.prefs.get("starred", [])) & s.groups.keys()
            counts = (("主题", len({s.view.owner(k) for k in s.groups}), w.filter),
                      ("文件", len(s.docs), w.health),
                      ("收藏", len({s.view.owner(k) for k in starred}), lambda: w.filter("收藏")),
                      ("多版本", len(s.search(mode="多版本")), lambda: w.filter("多版本")))
            for name, count, slot in counts:
                row.addWidget(btn(f"{count:,} {name}", slot, "flat"))
        row.addStretch()
        row.addWidget(label("启动时", "meta"))
        self.start_mode = combo(["打开首页", "继续上次阅读"])
        self.start_mode.setMinimumWidth(138)
        self.start_mode.setCurrentIndex(int(w.prefs.get("resume", False)))
        self.start_mode.setToolTip("按资料库保存。没有阅读记录时显示首页。")
        self.start_mode.activated.connect(lambda i: w.set_resume(bool(i)))
        row.addWidget(self.start_mode)
        self.main.addWidget(head)

        self.updates = nlargest(6, (s.view.latest(k) for k in s.groups if s.view.owner(k)==k),
                                key=lambda d: (d.date, d.record_id))
        if not self.updates:
            self.empty()
            return
        last = w.last_read()
        if last:
            strip, line = box(True, "homeStats", margins=(3, 3, 3, 3))
            line.addWidget(self.entry(last, resume=True))
            strip.setMaximumHeight(84)
            self.main.addWidget(strip, 1)
        recent, rows = box(name="homeCard", margins=(10, 6, 10, 8), space=0)
        title, line = box(True, margins=(12, 0, 6, 0))
        title.setMaximumHeight(40)
        line.addWidget(label("最近更新", "subhead"))
        line.addStretch()
        line.addWidget(btn("查看全部  →", w.filter, "flat"))
        rows.addWidget(title)
        for doc in self.updates:
            rows.addWidget(self.entry(doc))
        recent.setMaximumHeight(56 + 68*len(self.updates))
        self.main.addWidget(recent, len(self.updates))
        self.pending()
        self.main.addStretch(0)
