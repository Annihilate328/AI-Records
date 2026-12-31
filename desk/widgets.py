"""Native controls, theme and an inert Qt text reader."""
from __future__ import annotations

from pathlib import Path
import os
from html import escape

from PySide6.QtCore import QAbstractListModel, QModelIndex, Qt, QByteArray, QRect, QSize, QUrl, QBuffer, QIODevice
from PySide6.QtGui import (QColor, QFont, QFontMetrics, QIcon, QImage, QImageReader,
                           QPainter, QPixmap, QTextDocument, QTextCursor, QTextCharFormat)
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import (QFrame, QHBoxLayout, QLabel, QListView, QPushButton, QSizePolicy,
                               QStyledItemDelegate, QStyle, QTextBrowser, QVBoxLayout, QWidget)

from check_context import regular, Refused
from desk import formatting as fmt
from desk.theme import LIGHT, palette

ASSETS = Path(__file__).parent/"assets"
ICONS = {
"trash":"M3 6H21M9 6V3H15V6M5 6L6 21H18L19 6M10 10V17M14 10V17",
"filter":"M3 5H21L14 13V19L10 21V13Z",
"home":"M3 10L12 3L21 10V21H15V14H9V21H3Z",
"import":"M12 3V15M7 10L12 15L17 10M4 15V20H20V15",
"book":"M12 6C8 4 5 4 2 4V18Q8 18 12 20Q16 18 22 18V4Q16 4 12 6V20",
"all":"M4 4H10V10H4ZM14 4H20V10H14ZM4 14H10V20H4ZM14 14H20V20H14Z",
"folder":"M3 6Q3 4 5 4H10L13 7H19Q21 7 21 9V18Q21 20 19 20H5Q3 20 3 18ZM3 10H21",
"star":"M12 3L14.8 9L21.5 9.6L16.5 14L18 21L12 17.5L6 21L7.5 14L2.5 9.6L9.2 9Z",
"time":"M3 11A9 9 0 1 1 5 18M3 5V11H9M12 7V12L16 14",
"add":"M5 12H19M12 5V19","more":"M4 12h1M11 12h1M18 12h1",
"tag":"M4 4H12L21 13L13 21L4 12ZM9 8A1 1 0 1 1 7 8A1 1 0 1 1 9 8",
"hash":"M10 3L6 21M17 3L13 21M4 9H21M3 15H20",
"search":"M16 16L21 21M18 10.5A7.5 7.5 0 1 1 3 10.5A7.5 7.5 0 1 1 18 10.5",
"refresh":"M4 11A8 8 0 0 1 18 7L20 10M20 5V10H15M20 13A8 8 0 0 1 6 17L4 14M4 19V14H9",
"alert":"M21 12A9 9 0 1 1 3 12A9 9 0 1 1 21 12M12 8V12M12 16h.1",
"copy":"M8 8H20V21H8ZM15 5V3H3V15H5",
"edit":"M4 15L16 3L21 8L9 20L3 21ZM13 6L18 11M14 21H21",
"compare":"M8 3L4 7L8 11M4 7H20M16 13L20 17L16 21M20 17H4",
"done":"M4 12A8 8 0 1 0 13 4M4 7L8 11L17 2",
"layers":"M12 3L22 8L12 13L2 8ZM2 12L12 17L22 12M2 16L12 21L22 16",
"note":"M5 3H14L19 8V21H5ZM14 3V9H19M9 13H15M9 17H14",
"left":"M9 6L3 12L9 18M3 12H21",
"chat":"M5 17L3 21L9 19H16Q21 19 21 14V9Q21 4 16 4H8Q3 4 3 9V14Q3 16 5 17M8 10H16M8 14H12",
"moon":"M20 15A9 9 0 0 1 8 4A9 9 0 1 0 20 15Z","menu":"M4 6H20M4 12H20M4 18H20",
}


def symbol(name, color=LIGHT.muted, filled=False):
    fill = color if filled else "none"
    path = ICONS[name]
    svg = f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24"><path d="{path}" fill="{fill}" stroke="{color}" stroke-linejoin="round" stroke-linecap="round" stroke-width="1.8"/></svg>'
    return svg_pix(QByteArray(svg.encode()), 36, 36)


def svg_pix(source, w, h):
    pix = QPixmap(w, h)
    pix.fill(Qt.transparent)
    p = QPainter(pix)
    QSvgRenderer(source).render(p)
    p.end()
    return pix


def icon(name, dark=False, filled=False, *, selected=False):
    colors = palette(dark)
    color = colors.accent if selected or filled else colors.muted
    return QIcon(symbol(name, color, filled))


def named(obj, name):
    obj.setObjectName(name)
    return obj


def label(text="", name=""):
    obj = named(QLabel(), name)
    obj.setTextFormat(Qt.PlainText)
    obj.setText(text)
    return obj


def btn(text, slot=None, name=""):
    b = named(QPushButton(text), name)
    b.setCursor(Qt.PointingHandCursor)
    if slot:
        b.clicked.connect(lambda _=False: slot())
    return b


def box(horizontal=False, name="", margins=(0,0,0,0), space=0):
    frame = named(QFrame(),name)
    layout = QHBoxLayout(frame) if horizontal else QVBoxLayout(frame)
    layout.setContentsMargins(*margins)
    layout.setSpacing(space)
    return frame, layout


def clear_layout(layout):
    while layout.count():
        item = layout.takeAt(0)
        if item.widget():
            item.widget().hide()
            item.widget().deleteLater()


def css(dark):
    sheet = """
QWidget {font:14px 'Microsoft YaHei UI'; background-color:@bg; color:@ink;}
QLabel {background:transparent;border:0px;}
QFrame {border:0px;}
#bar {border-bottom:1px solid @border;}
#rail,#railContents,#railScroll,#railScroll>QWidget>QWidget {background:@rail;}
#projectRow {background:@rail;}
#projectBar QPushButton {padding:6px 5px;}
#railFoot {background:@rail;border-top:1px solid @border;}
#brand {font-size:19px;font-weight:700;}
#heading {font-size:25px;font-weight:650;}
#subhead {font-size:17px;font-weight:600;}
#meta,#tip,#category {font-size:12px;color:@muted;}
#category {font-weight:600;padding:5px 8px 2px 8px;}
#alert {background:@active;color:@accent;padding:7px 12px;border-radius:6px;font-size:13px;}
#homeCanvas,#homeHeading {background:@rail;}
#homeStats {background:@panel;border:1px solid @outline;border-radius:13px;}
#homeCard {background:@bg;border:1px solid @border;border-radius:13px;}
#homeTitle {font-weight:600;font-size:15px;}
#homeCount {font-size:14px;font-weight:600;color:@accent;}
#homeText {background:transparent;}
#homeIcon {background:@panel;padding:9px;border-radius:10px;}
QPushButton#homeTile,QPushButton#homeRow {padding:0px;background:transparent;border:1px solid transparent;border-radius:8px;}
QPushButton#homeTile:hover {background:@active;}
QPushButton#homeRow:hover {background:@hover;}
QPushButton#homeTile:focus,QPushButton#homeRow:focus {border:1px solid @outline;}
QPushButton,QToolButton {border:1px solid @border;border-radius:7px;padding:6px 11px;background:@bg;font-size:13px;}
QPushButton:hover,QToolButton:hover,QListView::item:hover {background:@hover;}
QPushButton:disabled {color:@muted;background:@rail;}
QPushButton:focus,QComboBox:focus {border:1px solid @coral;}
QPushButton#mainAction {background:@button;color:white;border:1px solid @button;padding:7px 14px;font-weight:600;}
QPushButton#mainAction:hover {background:#941443;border-color:#941443;}
QPushButton#mainAction:pressed {background:#7B143D;}
QPushButton#mainAction:disabled {background:@rail;color:@muted;border:1px solid @border;}
QPushButton#nav,QPushButton#navCurrent {text-align:left;border:0px;background:transparent;padding:8px 10px;font-size:14px;}
QPushButton#nav:hover,QPushButton#flat:hover {background:@hover;}
QPushButton#navCurrent {background:@active;color:@accent;font-weight:600;}
QPushButton#flat {background:transparent;border:0px;padding:6px 7px;}
QPushButton#groupTitle {text-align:left;background:transparent;color:@muted;border:0px;font-size:13px;font-weight:600;padding:6px 8px;}
QPushButton#groupTitle:hover {background:@hover;color:@ink;}
#filterHead {border-bottom:1px solid @border;}
#filterFoot {border-top:1px solid @border;}
#filterLabel {color:@muted;font-size:13px;}
QPushButton#filterButton {padding:8px 12px;}
QPushButton#filterButton:checked {border-color:@accent;color:@accent;}
QPushButton#facet {background:@rail;padding:5px 8px;border:1px solid @border;}
QPushButton#facet:hover {background:@hover;border-color:@outline;}
QPushButton#facet:checked {background:@active;color:@accent;border-color:@outline;font-weight:600;}
QPushButton#filterChip {background:@active;color:@accent;border:1px solid transparent;font-size:12px;padding:2px 6px;}
QPushButton#filterChip:hover {border-color:@outline;}
QPushButton#facet:focus,QPushButton#filterChip:focus,QPushButton#groupTitle:focus {border:1px solid @coral;}
QLineEdit,QPlainTextEdit,QComboBox {border:1px solid @border;padding:6px 9px;border-radius:7px;}
QTextBrowser,QLineEdit,QPlainTextEdit,QComboBox {selection-background-color:@button;selection-color:white;}
QLineEdit#search {background:@rail;padding:8px 11px;border-radius:9px;}
QLineEdit#search:focus,QLineEdit:focus,QPlainTextEdit:focus {border-color:@coral;}
QPlainTextEdit {font:15px 'Consolas','Microsoft YaHei UI';padding:12px;}
QComboBox {font-size:13px;padding-right:15px;}
QComboBox::drop-down {border:0px; width:20px;}
QComboBox::down-arrow {image:url("@arrow"); width:11px;height:11px;}
QComboBox QAbstractItemView {padding:4px;selection-background-color:@active;selection-color:@accent;outline:0;}
QComboBox QAbstractItemView::item {min-height:28px;}
QListView,QScrollArea,QTextBrowser {border:0px;outline:none;}
QCheckBox {font-size:13px;color:@muted;padding:2px;}
QCheckBox::indicator {border:1px solid @muted;border-radius:3px;width:12px;height:12px;}
QCheckBox::indicator:checked {background-color:@button;border-color:@button;image:url("@check");}
QSplitter::handle {background:@border;}
QScrollBar:vertical {border:0px;width:9px;background:transparent;}
QScrollBar::handle:vertical {background:@border;min-height:32px;border-radius:4px;}
QScrollBar::add-line:vertical,QScrollBar::sub-line:vertical {height:0;}
QScrollBar::add-page:vertical,QScrollBar::sub-page:vertical {background:transparent;}
QTabBar {font-size:14px;}
QTabBar::tab {padding:9px 12px;margin-right:5px;border-bottom:2px solid transparent;color:@muted;}
QTabBar::tab:selected {border-bottom:2px solid @coral;color:@accent;font-weight:600;}
QTabBar::tab:disabled {color:@muted;border-bottom:2px solid transparent;}
#tabsRow {border-bottom:1px solid @border;}
QMenu {background:@bg;border:1px solid @border;padding:5px;}
QMenu::item {padding:7px 23px 7px 14px;border-radius:5px;}
QMenu::item:selected {background:@active;color:@accent;}
QMenu::separator {height:1px;background:@border;margin:5px 6px;}
QStatusBar,QStatusBar QLabel {color:@muted;font-size:12px;}
QStatusBar {border-top:1px solid @border;}
QToolTip {background:@bg;color:@ink;border:1px solid @border;padding:4px;}
"""
    for key, value in vars(palette(dark)).items():
        sheet = sheet.replace("@"+key, value)
    return sheet.replace("@arrow",(ASSETS/"down.svg").as_posix()).replace("@check",(ASSETS/"check.svg").as_posix())


class NoteRows(QAbstractListModel):
    """Keep only the search hits. Format the few rows the viewport requests."""
    def __init__(self, parent):
        super().__init__(parent)
        self.reset_rows(None, [], ())

    def reset_rows(self, shelf, rows, favorites):
        self.beginResetModel()
        self.shelf, self.rows, self.favorites = shelf, rows, shelf.view.owners(favorites) if shelf else set()
        self.preview = None
        self.endResetModel()

    def rowCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self.rows)

    def data(self, index, role):
        if not index.isValid() or index.row() >= len(self.rows):
            return
        hit = self.rows[index.row()]
        if role == Qt.UserRole:
            return hit.record_id
        view = self.shelf.view
        d = self.preview if self.preview and view.owner(self.preview.topic_id) == view.owner(hit.topic_id) else hit
        if role in (Qt.DisplayRole, Qt.AccessibleTextRole):
            return view.title(d)
        if role == Qt.UserRole+1:
            latest = view.latest(d.topic_id)
            version = f"V{view.number(d)}"
            if view.mode(d.topic_id) == "stage":
                version = f"阶段 {view.number(d)}"
            elif d.record_id != latest.record_id:
                from desk.shelf import hit_label
                version = hit_label(d,latest,view.number) if d.record_id == hit.record_id else version+" · 历史"
            return (view.title(d), self.shelf.summary(d) or d.path.name, d.kind, version,
                    d.date.strftime("%Y.%m.%d"), view.owner(d.topic_id) in self.favorites)


class NoteList(QListView):
    def __init__(self):
        super().__init__()
        self.setModel(NoteRows(self))
        self.setEditTriggers(QListView.NoEditTriggers)

    def count(self):
        return self.model().rowCount()

    def currentItem(self):
        return self.currentIndex()

    def currentRow(self):
        return self.currentIndex().row()

    def item(self, row):
        return self.model().index(row)

    def visualItemRect(self, item):
        return self.visualRect(item)

    def setCurrentRow(self, row):
        self.setCurrentIndex(self.model().index(row))

    def preview(self, doc):
        self.model().preview = doc
        self.viewport().update()


class ListDelegate(QStyledItemDelegate):
    def __init__(self, parent):
        super().__init__(parent)
        self.dark = False

    def sizeHint(self, option, index):
        return QSize(200,98)

    def paint(self, painter, option, index):
        painter.save()
        painter.setRenderHint(QPainter.Antialiasing)
        r = option.rect.adjusted(6, 3, -6, -3)
        selected = bool(option.state & QStyle.State_Selected)
        theme = palette(self.dark)
        painter.setClipRect(r)
        if selected or option.state & QStyle.State_MouseOver:
            painter.setBrush(QColor(theme.panel if selected else theme.hover))
            painter.setPen(QColor(theme.outline) if selected else Qt.NoPen)
            painter.drawRoundedRect(r.adjusted(1,1,-1,-1), 9,9)
        else:
            painter.setPen(QColor(theme.border))
            painter.drawLine(r.left()+12,r.bottom(),r.right()-12,r.bottom())
        title, desc, kind, version, date, star = index.data(Qt.UserRole+1)
        x = r.left()+14
        w = r.width()-28

        def write(text, y, px, color, bold=False, right=False, width=None):
            f = QFont("Microsoft YaHei UI")
            f.setPixelSize(px)
            f.setWeight(QFont.DemiBold if bold else QFont.Normal)
            painter.setFont(f)
            painter.setPen(QColor(color))
            a = Qt.AlignRight if right else Qt.AlignLeft
            available = width or w
            painter.drawText(QRect(x,r.top()+y,available,24), a|Qt.AlignVCenter,
                             QFontMetrics(f).elidedText(text, Qt.ElideRight, available))
        write(title,9,16,theme.accent if selected else theme.ink,True,width=w-25 if star else w)
        if star:
            painter.drawPixmap(x+w-19,r.top()+13,16,16,symbol("star",theme.accent,True))
        write(desc,35,13,theme.muted)
        detail = kind if version == "V1" else kind+"    "+version
        write(detail,59,12,theme.muted,width=w-86)
        write(date,59,12,theme.muted,right=True)
        painter.restore()


class Reader(QTextBrowser):
    def __init__(self):
        super().__init__()
        self.setOpenLinks(False)
        self.setOpenExternalLinks(False)
        self.setAcceptDrops(False)
        self.paths = {}
        self.root = None
        self.default_size = 16
        self.dark = False
        self.remaining = 0
        self.setContextMenuPolicy(Qt.NoContextMenu)

    def loadResource(self, kind, url):
        path = self.paths.get(url.toString())
        if (not path or url.scheme()!="picture" or not self.root or
                kind != QTextDocument.ImageResource or self.remaining <= 0):
            return QImage()
        try:
            path.relative_to(self.root)
            for p in reversed(path.parents):
                regular(p,True)
            info = regular(path)
            if info.st_size > 16*1024*1024:
                return QImage()
            with path.open("rb") as stream:
                if not os.path.samestat(info, os.fstat(stream.fileno())):
                    return QImage()
                data = stream.read(info.st_size+1)
            if len(data)!=info.st_size:
                return QImage()
            source = QBuffer()
            source.setData(data)
            source.open(QIODevice.ReadOnly)
            reader = QImageReader(source)
            if bytes(reader.format()) not in {b"png",b"jpeg",b"gif",b"bmp",b"webp"}:
                return QImage()
            size = reader.size()
            if size.isEmpty() or size.width()*size.height()>20000000:
                return QImage()
            if size.width()>540 or size.height()>450:
                size.scale(540,450,Qt.KeepAspectRatio)
                reader.setScaledSize(size)
            self.remaining -= size.width()*size.height()
            return reader.read()
        except (OSError, ValueError, Refused):
            return QImage()

    def display_html(self, html, files=None, root=None):
        self.paths = files or {}
        self.remaining = 6000000
        self.root = root
        # QTextDocument caches image resources by URL. Use a new document for each note.
        doc = QTextDocument(self)
        doc.setDocumentMargin(5)
        doc.setDefaultStyleSheet(fmt.style(self.default_size, self.dark))
        self.setDocument(doc)
        self.setHtml("<html><body>"+html+"</body></html>")
        self.verticalScrollBar().setValue(0)

    def highlight(self, query):
        hits = []
        doc = self.document()
        from desk.shelf import search_terms
        try:
            words = search_terms(query)
        except ValueError:
            words = []
        for word in words:
            cursor = QTextCursor(doc)
            while len(hits)<300:
                cursor = doc.find(word, cursor)
                if cursor.isNull():
                    break
                item = self.ExtraSelection()
                item.cursor = cursor
                item.format.setBackground(QColor(palette(self.dark).hit))
                item.format.setForeground(QColor(palette(self.dark).ink))
                hits.append(item)
        self.setExtraSelections(hits)
        if hits:
            cursor = QTextCursor(hits[0].cursor)
            cursor.clearSelection()
            self.setTextCursor(cursor)
            self.ensureCursorVisible()
