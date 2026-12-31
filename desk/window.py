"""Native library. Observe the current folder only while its window is open."""
from html import escape
import os
from pathlib import Path
import re
import sqlite3

from PySide6.QtCore import Qt, QTimer, QSignalBlocker, QUrl
from PySide6.QtGui import QShortcut, QIcon, QDesktopServices
from PySide6.QtWidgets import (QApplication, QFileDialog, QInputDialog,
                               QMainWindow, QScrollArea, QLineEdit, QLayout, QSizePolicy,
                               QSplitter, QStackedWidget)

from check_context import Refused, codex_home, regular
from desk import organize, trash_ui, actions, exports, files11
from desk.editor import Editor, tell
from desk.filters import ConditionStrip, Refinements, FACETS, caption
from desk.home import Home
from desk.importer import Importer, dropped_file, prompt
from desk.pane import Pane, combo, popup
from desk.preferences import Preferences
from desk.shelf import Shelf, Stale, local
from desk.receiver import Receiver
from desk.watch import LibraryWatch
from desk.widgets import ASSETS, ListDelegate, NoteList, box, btn, clear_layout, css, icon, label, named, svg_pix

SAMPLES = Path(__file__).resolve().parent/"samples"
DEFAULT = Path(r"E:\AI Records")
FAILURES = (OSError, Refused, ValueError, sqlite3.Error, Stale, OverflowError, RecursionError)


class Window(QMainWindow):
    def __init__(self, root, prefs, demo=False, *, startup=False):
        super().__init__()
        demo = demo or Path(root).is_relative_to(SAMPLES)
        self.shelf = None
        self.watch = LibraryWatch(self)
        self.on_home = False
        self.filters_open = False
        self.manual_split = False
        self.matches = []
        self.mode = self.project = ""
        self.tags = set()
        self.filters = set()
        self.projects_expanded = True
        self.demo = demo
        self.real = prefs
        self.session = Preferences()
        self.prefs = self.session if demo else prefs
        self.previous = root if not demo else None
        self.dark = self.prefs.get("dark", False, True)
        self.size_px = 16
        self.setMinimumSize(980, 590)
        self.resize(1360, 860)
        self.logo = QIcon()
        for size in (16, 20, 24, 32, 38, 40, 48, 64, 76, 96, 128, 192, 256):
            self.logo.addPixmap(svg_pix(str(ASSETS/"icon.svg"), size, size))
        self.setWindowIcon(self.logo)
        frame, main = box()
        self.setCentralWidget(frame)
        bar, row = box(True, "bar", (20,12,18,12), 11)
        self.hamburger = btn("", self.toggle_rail, "flat")
        self.hamburger.setToolTip("显示或收起侧栏")
        row.addWidget(self.hamburger)
        logo = label()
        logo.setPixmap(self.logo.pixmap(38,38))
        row.addWidget(logo)
        row.addWidget(label("知识资料库", "brand"))
        row.addSpacing(17)
        self.query = named(QLineEdit(),"search")
        self.query.setAcceptDrops(False)
        self.query.setPlaceholderText("搜索资料      Ctrl + K")
        self.query.setToolTip("搜索标题、正文、标签或编号")
        self.query.setMaxLength(500)
        self.query.setMaximumWidth(580)
        self.query.setMinimumWidth(200)
        self.query.setClearButtonEnabled(True)
        self.search_icon = self.query.addAction(QIcon(), QLineEdit.LeadingPosition)
        self.timer = QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.timeout.connect(self.list_notes)
        self.query.textChanged.connect(lambda: self.timer.start(170))
        self.query.textEdited.connect(self.reveal_results)
        self.query.returnPressed.connect(self.list_notes)
        QShortcut("Escape",self.query,activated=self.query.clear,context=Qt.WidgetShortcut)
        row.addWidget(self.query, 3)
        self.filter_btn = btn("筛选", self.toggle_filters, "filterButton")
        self.filter_btn.setToolTip("筛选当前范围内的资料")
        self.filter_btn.setCheckable(True)
        row.addWidget(self.filter_btn)
        row.addStretch(1)
        self.demo_badge = label("只读示例", "meta")
        row.addWidget(self.demo_badge)
        self.commands = btn("归档 ▾", self.archive_commands, "mainAction")
        self.receiver = Receiver(self)
        self.commands.setToolTip("复制归档 Prompt、导入 Markdown 或使用 Codex")
        row.addWidget(self.commands)
        self.new = btn("＋  新建笔记", self.new_note)
        row.addWidget(self.new)
        self.settings = btn("", self.options, "flat")
        self.settings.setToolTip("显示与阅读设置")
        self.settings.setAccessibleName("更多设置")
        row.addWidget(self.settings)
        main.addWidget(bar)
        main.addWidget(self.receiver.banner)
        self.split = QSplitter(Qt.Horizontal)
        self.split.setHandleWidth(1)
        self.split.setChildrenCollapsible(False)
        self.sidebar()
        self.center()
        self.pages = QStackedWidget()
        self.pane = Pane(self)
        self.pages.addWidget(self.pane)
        intro, col = box(margins=(42,25,42,25), space=18)
        col.addStretch()
        illustration = label()
        illustration.setPixmap(self.logo.pixmap(96,96))
        col.addWidget(illustration)
        self.welcome = label("", "heading")
        col.addWidget(self.welcome)
        self.instructions = label("")
        self.instructions.setWordWrap(True)
        col.addWidget(self.instructions)
        buttons, row = box(True,space=10)
        self.start = btn("", self.first, "mainAction")
        row.addWidget(self.start)
        row.addWidget(btn("打开文件夹", self.choose))
        self.samples = btn("体验示例", self.examples)
        row.addWidget(self.samples)
        row.addStretch()
        col.addWidget(buttons)
        col.addStretch()
        self.pages.addWidget(intro)
        self.home = Home(self)
        self.pages.addWidget(self.home)
        self.right = QStackedWidget()
        # Four checked type buttons must fit even with wider fallback fonts.
        self.right.setMinimumWidth(424)
        self.right.addWidget(self.pages)
        self.filter_panel = Refinements(self)
        self.latest = self.filter_panel.latest
        self.folder = self.filter_panel.folder
        self.right.addWidget(self.filter_panel)
        QShortcut("Escape", self.filter_panel, activated=self.toggle_filters,
                  context=Qt.WidgetWithChildrenShortcut)
        self.split.addWidget(self.right)
        self.split.setSizes([190,316,854])
        self.split.setStretchFactor(2,1)
        self.split.splitterMoved.connect(self.split_resized)
        main.addWidget(self.split,1)
        self.statusBar().setSizeGripEnabled(False)
        for seq, slot in (("Ctrl+K", self.focus_query), ("Ctrl+N", self.new_note),
                          ("Ctrl+I", self.import_note), ("Ctrl+Shift+V", lambda:self.import_note(paste=True)),
                          ("Ctrl+O", self.choose), ("F5", self.refresh),
                          ("Ctrl+=", lambda:self.scale(1)), ("Ctrl+-", lambda:self.scale(-1)),
                          ("Ctrl+B", self.toggle_rail), ("Alt+Home", self.show_home)):
            QShortcut(seq, self, activated=slot)
        QShortcut("Ctrl+Shift+P",self,activated=self.receiver.arm)
        self.load(root, demo, startup=startup)
        screen = self.screen().availableGeometry()
        self.resize(min(1360,screen.width()-32), min(860,screen.height()-48))

    def split_resized(self, *_):
        self.manual_split = True

    def fit_columns(self):
        if self.manual_split or self.middle.isHidden() or self.rail.isHidden():
            return
        side, items = (164, 256) if self.width() < 1140 else (190, 316)
        self.split.setSizes([side, items, max(360, self.width()-side-items-2)])

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if hasattr(self, "middle"):
            self.fit_columns()

    def sidebar(self):
        self.rail, rail = box(name="rail")
        self.rail.setMinimumWidth(158)
        self.rail.setMaximumWidth(310)
        scroll = named(QScrollArea(),"railScroll")
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        contents, self.nav = box(name="railContents", margins=(12,13,12,10), space=3)
        # On rebuild Qt adds children before showing them. Let the live layout
        # recompute height instead of freezing the pre-show minimum size.
        self.nav.setSizeConstraints(QLayout.SetNoConstraint, QLayout.SetMinimumSize)
        scroll.setWidget(contents)
        rail.addWidget(scroll, 1)
        foot, row = box(name="railFoot",margins=(10,8,10,10),space=4)
        self.trash_btn = btn("  回收站", lambda: trash_ui.manage(self), "nav")
        row.addWidget(self.trash_btn)
        self.source = btn("", self.library_menu, "nav")
        self.source.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)
        self.source.setAccessibleName("资料库管理")
        row.addWidget(self.source)
        rail.addWidget(foot)
        self.split.addWidget(self.rail)

    def center(self):
        self.middle, col = box()
        self.middle.setMinimumWidth(238)
        self.middle.setMaximumWidth(520)
        frame, top = box(margins=(18,14,14,9),space=6)
        block, row = box(True,space=6)
        self.section = label("", "subhead")
        self.section.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        row.addWidget(self.section,1)
        self.order = combo(["最近更新","最早更新","按标题"])
        self.order.setFixedWidth(102)
        self.order.setAccessibleName("排列顺序")
        self.order.activated.connect(lambda: self.list_notes())
        row.addWidget(self.order)
        top.addWidget(block)
        self.project_bar, row = box(True,name="projectBar",space=4)
        self.add_members = btn("加入资料",lambda:self.organize("add", self.project))
        self.remove_members = btn("移出资料",lambda:self.organize("remove", self.project))
        self.remove_members.setToolTip("从当前专题移出，保留原件")
        self.project_actions = btn("管理 ▾",lambda:self.project_menu(self.project_actions,self.project),"flat")
        self.project_actions.setAccessibleName("专题管理")
        self.project_actions.setToolTip("重命名或删除专题")
        row.addWidget(self.add_members,1)
        row.addWidget(self.remove_members,1)
        row.addWidget(self.project_actions)
        top.addWidget(self.project_bar)
        self.conditions, lines = box(space=5)
        self.chips = ConditionStrip(self)
        lines.addWidget(self.chips)
        summary, row = box(True, space=4)
        self.count = label("", "meta")
        row.addWidget(self.count)
        row.addStretch()
        self.reset_filters = btn("清除筛选", self.clear_filters, "flat")
        row.addWidget(self.reset_filters)
        lines.addWidget(summary)
        top.addWidget(self.conditions)
        col.addWidget(frame)
        self.notes = NoteList()
        self.notes.setMouseTracking(True)
        self.notes.setUniformItemSizes(True)
        self.notes.setVerticalScrollMode(NoteList.ScrollPerPixel)
        self.notes.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.delegate = ListDelegate(self.notes)
        self.notes.setItemDelegate(self.delegate)
        self.notes.selectionModel().currentChanged.connect(self.selected)
        self.notes.clicked.connect(self.visit_selected)
        self.notes.activated.connect(self.visit_selected)
        self.notes.setContextMenuPolicy(Qt.CustomContextMenu)
        self.notes.customContextMenuRequested.connect(self.context_menu)
        self.notes.setToolTip("右键可复制、导出或整理当前资料")
        col.addWidget(self.notes, 1)
        self.organize_bar, row = box(True, margins=(16,5,12,7))
        self.result_count = label("", "meta")
        self.batch_btn = btn("批量整理…",lambda:self.organize("batch",self.project),"flat")
        self.batch_btn.setToolTip("批量管理专题、收藏和本机标签")
        row.addWidget(self.result_count,1)
        row.addWidget(self.batch_btn)
        col.addWidget(self.organize_bar)
        self.split.addWidget(self.middle)

    def projects(self):
        return self.prefs.get("projects", {})

    def navigation(self):
        state = (self.on_home, self.mode, self.project, self.dark,
                 self.projects_expanded, tuple(self.projects()))
        if getattr(self,"nav_state",None) == state:
            return
        self.nav_state = state
        clear_layout(self.nav)
        def link(text, sym, selected, slot):
            b = btn("  "+text.replace("&","&&"),slot,"navCurrent" if selected else "nav")
            b.setIcon(icon(sym,self.dark,selected=selected))
            b.setSizePolicy(QSizePolicy.Ignored,QSizePolicy.Fixed)
            b.setFixedHeight(35)
            self.nav.addWidget(b)
        link("首页", "home", self.on_home, self.show_home)
        for title,sym,value in [("全部资料","all",""),("最近阅读","time","最近阅读"),("我的收藏","star","收藏")]:
            link(title, sym, not self.on_home and not self.project and self.mode == value,
                 lambda scope=value: self.browse(scope))
        self.nav.addSpacing(11)
        section, line = box(True, name="projectRow")
        expand = btn("我的专题   "+("▾" if self.projects_expanded else "▸"),self.toggle_projects,"groupTitle")
        expand.setToolTip("收起专题" if self.projects_expanded else "展开专题")
        line.addWidget(expand,1)
        create = btn("", self.create_project, "flat")
        create.setIcon(icon("add", self.dark))
        create.setFixedWidth(30)
        create.setAccessibleName("新建专题")
        create.setToolTip("新建专题")
        line.addWidget(create)
        self.nav.addWidget(section)
        for key in (self.projects() if self.projects_expanded else ()):
            frame, row = box(True,name="projectRow",space=1)
            entry = btn("  "+key.replace("&","&&"),lambda name=key:self.open_project(name),
                        "navCurrent" if self.project==key else "nav")
            entry.setIcon(icon("folder",self.dark,selected=self.project==key))
            entry.setFixedHeight(35)
            entry.setSizePolicy(QSizePolicy.Ignored,QSizePolicy.Fixed)
            entry.setToolTip(escape(key))
            more = btn("",name="flat")
            more.setIcon(icon("more",self.dark))
            more.setFixedWidth(28)
            more.setAccessibleName("管理专题 "+key)
            more.setToolTip("加入、移出资料，重命名或删除专题")
            more.clicked.connect(lambda _, anchor=more,name=key:self.project_menu(anchor,name))
            entry.setContextMenuPolicy(Qt.CustomContextMenu)
            entry.customContextMenuRequested.connect(lambda _, anchor=entry,name=key:self.project_menu(anchor,name))
            row.addWidget(entry,1)
            row.addWidget(more)
            self.nav.addWidget(frame)
        self.nav.addStretch()

    def toggle_projects(self):
        self.projects_expanded = not self.projects_expanded
        self.navigation()

    def toggle_filters(self):
        if self.on_home:
            self.browse()
        self.reveal_results()
        self.show_filters(not self.filters_open)

    def show_filters(self, visible):
        self.filters_open = visible
        self.filter_btn.setChecked(visible)
        self.right.setCurrentWidget(self.filter_panel if visible else self.pages)
        if visible:
            self.filter_panel.begin()
        self.update_conditions()

    def reset_conditions(self):
        self.filters.clear()
        self.tags.clear()
        self.folder.setCurrentIndex(0)
        self.latest.setChecked(False)

    def clear_filters(self):
        self.reset_conditions()
        self.filter_panel.search.clear()
        self.list_notes()

    def toggle_condition(self, key):
        if key in ("部分可核对", "未核对"):
            self.filters.discard("未核对" if key == "部分可核对" else "部分可核对")
        self.filters.symmetric_difference_update([key])
        self.list_notes()

    def active_conditions(self):
        values = [("facet", k, caption(k)) for k in FACETS if k in self.filters]
        values.extend(("tag", tag, "#"+tag) for tag in sorted(self.tags))
        folder = self.folder.currentData()
        if folder:
            values.append(("folder",folder,"目录 · "+folder))
        if self.latest.isChecked():
            values.append(("latest","","只查最新版"))
        return values

    def remove_condition(self, kind, key):
        if kind == "facet":
            self.filters.discard(key)
        elif kind == "tag":
            self.tags.discard(key)
        elif kind == "folder":
            self.folder.setCurrentIndex(0)
        elif kind == "latest":
            self.latest.setChecked(False)
        self.list_notes()

    def update_conditions(self):
        items = self.active_conditions()
        self.filter_btn.setText(f"筛选  {len(items)}" if items else "筛选")
        self.chips.sync(items)
        self.conditions.setVisible(bool(items))
        self.reset_filters.setVisible(bool(items) and not self.filters_open)
        self.count.setText(f"{len(self.matches)} 条资料" if self.matches else "没有匹配的资料")
        self.result_count.setVisible(not items)
        if self.filters_open:
            self.filter_panel.sync()

    def load(self, root, demo=False, *, startup=False):
        demo = demo or Path(root).is_relative_to(SAMPLES)
        root = SAMPLES if demo else Path(root)
        prefs = self.session if demo else self.real
        self.receiver.stop(reset=True)
        self.watch.stop()
        try:
            if not demo:
                self.watch.start(root)
            if prefs.path and prefs.get("cache", True, root=root):
                shelf = Shelf(root, cache_dir=prefs.path.parent)
            else:
                shelf = Shelf(root)
        except FAILURES:
            self.watch.stop()
            if self.shelf and not self.demo:
                self.watch.start(self.shelf.root)
                self.watch.settle.start(400)
            raise
        self.leave_home()
        if self.shelf:
            self.pane.remember()
            self.pane.doc = None
            self.notes.model().reset_rows(None, [], ())
            self.shelf.close()
            self.matches = []
        self.shelf = shelf
        self.demo = demo
        self.prefs = prefs
        self.prefs.bind(root)
        self.dark = self.prefs.get("dark", False, True)
        self.size_px = max(12,min(24,self.prefs.get("size",16,True)))
        if not demo:
            self.previous = root
        self.setWindowTitle("知识资料库   ·   "+("示例库" if demo else str(root))+"   |   V1.6.6")
        self.projects_expanded = True
        self.nav_state = None
        self.demo_badge.setVisible(demo)
        self.trash_btn.setVisible(not demo)
        self.commands.setVisible(not demo)
        self.setAcceptDrops(not demo)
        self.new.setText(("返回资料库" if self.previous else "打开资料库") if demo else "＋  新建笔记")
        self.appearance()
        self.reset()
        self.update_folders()
        self.filter_panel.begin()
        if startup:
            self.startup()
        else:
            self.list_notes()

    def last_read(self):
        if self.prefs.get("history", True):
            return next((self.shelf.docs[k] for k in self.prefs.get("recent", {}) if k in self.shelf.docs), None)

    def startup(self):
        last = self.last_read() if self.prefs.get("resume", False) else None
        if last:
            self.locate(last)
        else:
            self.show_home()

    def set_resume(self, enabled):
        self.prefs.set("resume", enabled)
        if self.on_home:
            self.home.start_mode.setCurrentIndex(int(enabled))
        if enabled and not self.prefs.get("history", True):
            self.notice("阅读历史已关闭，重新开启并阅读后即可继续上次阅读。")

    def show_home(self):
        self.pane.remember()
        self.pane.doc = None
        if not self.on_home:
            self.reveal_results()
            self.reset()
            self.middle.hide()
            self.matches = []
            self.notes.model().reset_rows(None, [], ())
            self.on_home = True
        self.query.setPlaceholderText("搜索全部资料      Ctrl + K")
        self.pages.setCurrentWidget(self.home)
        self.statusBar().clearMessage()
        self.navigation()
        self.home.rebuild()

    def leave_home(self):
        if self.on_home:
            self.on_home = False
            self.middle.show()
            self.fit_columns()
        else:
            self.reveal_results()

    def note_menu(self):
        return actions.note_menu(self)

    def context_menu(self, pos):
        item = self.notes.indexAt(pos)
        if not item.isValid():
            return
        self.notes.setCurrentIndex(item)
        if self.pane.doc:
            menu = self.note_menu()
            menu.exec(self.notes.viewport().mapToGlobal(pos))
            menu.deleteLater()

    def appearance(self):
        self.setStyleSheet(css(self.dark))
        for control,name in [(self.search_icon,"search"),(self.hamburger,"menu"),(self.source,"folder"),
                             (self.filter_btn,"filter"), (self.trash_btn,"trash"),
                             (self.settings,"more")]:
            control.setIcon(icon(name,self.dark))
        self.delegate.dark = self.dark

    def update_tags(self):
        self.extra_tags = {k: tags for k, tags in self.prefs.get("extra_tags", {}).items()
                           if isinstance(tags, list) and all(isinstance(t,str) for t in tags)}
        self.tag_counts = self.shelf.tags.copy()
        for key, tags in self.extra_tags.items():
            if key in self.shelf.groups:
                original = {t for d in self.shelf.groups[key] for t in d.tags}
                self.tag_counts.update(set(tags) - original)

    def update_folders(self):
        self.update_tags()
        current = self.folder.currentData()
        self.folder.clear()
        self.folder.addItem("所有文件夹","")
        for folder in sorted(self.shelf.folders):
            self.folder.addItem(folder,folder)
        if current and self.folder.findData(current)<0:
            # A watched folder can become empty. Do not silently broaden the query.
            self.folder.addItem(current+"（无资料）",current)
        self.folder.setCurrentIndex(max(0,self.folder.findData(current)))
        n = len(self.shelf.errors)
        self.source.setText((f"  资料库 · {n}" if n else "  资料库")+"   ▾")
        self.source.setIcon(icon("alert" if n else "folder", self.dark, selected=bool(n)))
        note = f" · {n} 项文件异常" if n else " · 切换与管理"
        self.source.setToolTip(escape(("示例库" if self.demo else str(self.shelf.root))+note))

    def reset(self):
        self.mode = self.project = ""
        self.reset_conditions()
        self.query.clear()
        self.timer.stop()
        self.show_filters(False)

    def browse(self, mode="", project=""):
        """Change the browsing scope, preserving keywords and all refinements."""
        self.reveal_results()
        self.mode, self.project = mode, project
        self.list_notes()

    def filter(self, mode="", project=""):
        """Direct shortcuts, including the home page, start a fresh search."""
        if mode in FACETS:
            self.filters = {mode}
            self.list_notes()
        else:
            if not mode and not project:
                self.reset()
            self.browse(mode, project)

    def pending_counts(self):
        return {mode: len(self.shelf.search(mode=mode, latest=True))
                for mode in ("待验证", "部分可核对", "未核对")}

    def open_pending(self, mode):
        self.reset()
        self.latest.setChecked(True)
        self.filter(mode)

    def tag(self, key):
        if not key:
            self.tags.clear()
        else:
            self.tags.symmetric_difference_update([key])
        self.list_notes()

    def list_notes(self, keep=False, target=None, follow_latest=False, *, retain_view=False, automatic=False):
        self.timer.stop()
        if self.on_home:
            if keep:
                self.show_home()
                return
            self.leave_home()
        self.pane.remember()
        old = self.pane.doc if keep else None
        self.pane.doc = None
        favorites = self.prefs.get("starred", [])
        projects = self.projects()
        topics = projects.get(self.project,[]) if self.project else favorites if self.mode=="收藏" else None
        recent = self.prefs.get("recent", {}) if self.mode=="最近阅读" else None
        self.order.setEnabled(recent is None)
        try:
            matches = self.shelf.search(self.query.text(), self.mode, self.tags, self.folder.currentData(),
                                        topics, recent, self.latest.isChecked(), self.order.currentText(),
                                        extra_tags=self.extra_tags, filters=self.filters)
        except (ValueError, sqlite3.Error):
            matches = []
            self.notice("请减少关键词或调整搜索内容。")
        scope = self.project or ("我的收藏" if self.mode=="收藏" else self.mode) or "全部资料"
        self.section.setText(scope)
        prompt = scope if len(scope) <= 9 else "当前专题"
        self.query.setToolTip('空格分隔的词可分散出现。用双引号查连续短语，例如 “3 个要点”。')
        self.query.setPlaceholderText("搜索"+prompt+"      Ctrl + K")
        self.section.setToolTip(f"{escape(self.section.text())} · {len(matches)} 个主题")
        self.order.setVisible(recent is None)
        self.navigation()
        self.matches = matches
        self.project_bar.setVisible(self.project in projects)
        members = set(topics or ()) & self.shelf.groups.keys() if self.project else set()
        self.add_members.setEnabled(len(self.shelf.view.owners(members))<len(self.shelf.view.owners(self.shelf.groups)))
        self.remove_members.setEnabled(bool(members))
        self.organize_bar.setVisible(bool(matches))
        self.result_count.setText(f"{len(matches)} 条资料")
        self.update_conditions()
        owner = self.shelf.view.owner
        wanted = target or old
        row = next((i for i, d in enumerate(matches) if owner(d.topic_id) == owner(wanted.topic_id)), 0) if wanted else 0
        lost = bool(automatic and old and old.record_id not in self.shelf.docs)
        with QSignalBlocker(self.notes.selectionModel()):
            self.notes.model().reset_rows(self.shelf, matches, favorites)
            if matches and not lost:
                self.notes.setCurrentRow(row)
        if lost:
            self.blank(True)
            self.welcome.setText("正在阅读的版本已不可用")
            self.instructions.setText("文件可能已移走或暂时无法读取。请检查原件，或在列表中选择其他资料。")
            return
        if not matches:
            self.blank()
            return
        selected = matches[row]
        if target and owner(selected.topic_id) == owner(target.topic_id):
            selected = target
        elif old and not follow_latest and old.record_id in self.shelf.docs and owner(selected.topic_id) == owner(old.topic_id):
            selected = self.shelf.docs[old.record_id]
        if retain_view and old and selected.record_id == old.record_id:
            self.pane.doc = old
            self.notes.preview(old)
            return
        self.show_doc(selected, self.pane.tabs.currentIndex() if old and old.topic_id==selected.topic_id else 0,
                      visit=target is not None)

    def visit_selected(self, item):
        if self.pane.doc and item == self.notes.currentItem():
            if self.filters_open:
                self.show_filters(False)
            self.pane.visit()

    def selected(self, item, previous):
        if item.isValid():
            self.notes.preview(None)
            self.show_doc(self.shelf.docs[item.data(Qt.UserRole)])

    def show_doc(self, meta, tab=0, *, visit=True):
        self.pane.remember()
        try:
            d = self.shelf.current(meta)
        except Stale:
            self.pane.doc = None
            self.blank(True)
            return
        self.pages.setCurrentIndex(0)
        self.pane.open(d,tab)
        extra = self.shelf.view.labels(self.extra_tags,d.topic_id)
        if extra:
            tags = "本机标签    "+"    ".join("#"+t for t in extra)
            self.pane.meta.setText(self.pane.meta.text()+"     "+tags)
            self.pane.meta.setToolTip(self.pane.meta.toolTip()+"<br>"+escape(tags))
        # A filter can find an old version. Show the version being read on the
        # selected row, retaining the original search hit when leaving this row.
        self.notes.preview(d)
        if visit:
            self.pane.visit()
        self.statusBar().clearMessage()
        from desk.conversation import marker
        self.pane.title.setToolTip(escape(f"{d.path.relative_to(self.shelf.root)}  ·  {marker(self.shelf.view,d)}"))

    def locate(self, d):
        self.reset()
        self.list_notes(target=d)

    def blank(self, stale=False):
        self.pages.setCurrentIndex(1)
        self.stale = stale
        self.statusBar().clearMessage()
        self.samples.setVisible(not self.demo and not self.project)
        if stale:
            title, body, action = "原件发生了变化", "请刷新资料库后再打开，未写入任何更改。", "刷新"
        elif self.project and self.project not in self.projects():
            title,body,action = "专题已改名或删除","请从侧栏重新选择专题。","查看全部资料"
        elif self.shelf.groups and (not self.project or not self.project_empty()) and self.active_conditions():
            title,body,action = "当前范围内没有匹配的资料","可以移除部分条件，或清除筛选并保留搜索词。","清除筛选"
        elif self.shelf.groups and (not self.project or not self.project_empty()) and self.query.text():
            title,body = "没有匹配的资料","请尝试其他关键词，或清空搜索查看当前范围。"
            action = "查看整个专题" if self.project else "清空搜索"
        elif self.project and self.shelf.groups:
            if self.project_empty():
                title,body,action = "专题里还没有资料","从资料库中挑选已有资料。一条资料可以同时加入多个专题。","加入资料"
            else:
                title,body,action = "专题中没有匹配的资料","清除搜索和筛选后，查看此专题中的全部资料。","查看整个专题"
        elif self.mode == "最近阅读" and not self.prefs.get("recent", {}):
            if self.prefs.get("history", True):
                title, body, action = "还没有阅读记录", "打开一篇资料阅读后，会在这里显示。", "查看全部资料"
            else:
                title, body, action = "阅读历史已关闭", "可在右上角菜单中重新开启阅读历史。", "查看全部资料"
        elif self.project and not self.shelf.errors:
            title,body,action = "资料库中还没有资料","先导入一份 Markdown，保存后会加入当前专题。","导入并加入专题"
        elif self.mode == "收藏" and self.shelf.docs:
            title, body, action = "还没有收藏资料", "在阅读页点收藏，之后就能在这里找到它。", "查看全部资料"
        elif self.shelf.docs:
            title, body, action = "没有匹配的资料", "试试其他关键词，或清除分类、标签与目录筛选。", "查看全部资料"
        elif self.shelf.errors:
            title, body, action = "有文件需要核对", "暂时没有可读的 Markdown。打开概览查看原因。", "查看概览"
        else:
            title, body, action = ("从一份 Markdown 开始", "把 .md 文件拖到窗口，或按 Ctrl + Shift + V 粘贴内容。\n"
                                   "导入页面提供可复制的 AI 整理指令。\n\n"
                                   "从「归档」复制 Prompt 发给 AI，再复制回复代码块即可保存。", "导入 Markdown")
        self.welcome.setText(title)
        self.instructions.setText(body)
        self.start.setText(action)

    def first(self):
        if self.stale:
            self.refresh()
        elif self.project and self.project not in self.projects():
            self.filter()
        elif self.shelf.groups and (not self.project or not self.project_empty()) and self.active_conditions():
            self.clear_filters()
        elif self.shelf.groups and (not self.project or not self.project_empty()) and self.query.text():
            self.query.clear()
            self.list_notes()
        elif self.project and self.shelf.groups:
            if self.project_empty():
                self.organize("add",self.project)
            else:
                self.open_project(self.project)
        elif self.project and not self.shelf.errors:
            self.import_note(join=self.project)
        elif self.shelf.docs or self.mode == "最近阅读":
            self.filter()
        elif self.shelf.errors:
            self.health()
        else:
            self.import_note()


    def notice(self, msg):
        self.statusBar().showMessage("  "+msg,5000)

    def copy(self, text):
        QApplication.clipboard().setText(text)
        self.notice(f"已复制 {len(text)} 个字符")

    def integration(self):
        if getattr(self,"practice",False):
            self.notice("独立练习模式不安装或更改 Codex 组件。")
            return
        from desk.integration import Integration
        Integration(self).exec()

    def archive_commands(self):
        first = [("停止接收",self.receiver.cancel),None] if self.receiver.key else []
        popup(self.commands, first + [
            ("复制归档提示词    Ctrl + Shift + P",self.receiver.arm),
            ("文件备用 · 复制下载提示词",lambda:self.receiver.arm(True)),
            ("上次归档结果",self.receiver.show_result),
            None, ("粘贴 Markdown    Ctrl + Shift + V",lambda:self.import_note(paste=True)),
            ("预览并导入 Markdown    Ctrl + I", self.import_note),
            None, ("Codex 手动技能", [
                ("复制指定 ChatGPT 对话归档指令", self.copy_chatgpt),
                ("复制保存当前讨论指令", self.copy_save_command),
                ("复制查找历史指令", lambda: self.copy("$find-discussion ")),
                ("安装与检测…",self.integration)]),
            None,
            ("查看调用条件与保存位置", self.archive_status)])

    def archive_status(self):
        try:
            folder = codex_home() / "skills"
            states = []
            for name in ("save-discussion", "find-discussion"):
                path = folder / name / "SKILL.md"
                try:
                    files11._local(path)
                    for parent in reversed(path.parents):
                        regular(parent, True)
                    regular(path)
                    state = "已找到技能文件"
                except (OSError, Refused, ValueError):
                    state = "未找到可用文件"
                states.append(f"{name}　{state}")
            detail = "\n".join(states)
        except (OSError, Refused, ValueError, RuntimeError):
            detail = "无法检查技能目录，请核对 CODEX_HOME 与本机安装。"
        tell(self, "调用条件与保存位置",
             f"桌面当前资料库\n{self.shelf.root}\n\n{detail}\n\n"
             "桌面只能检查本机文件。技能和 ChatGPT 历史能否在本轮使用，请在本机 Codex 核对。"
             "无法读取时，可用 AI 整理指令生成 Markdown 再导入。\n\n"
             "复制指令不会保存。发送后请核对回执中的文件路径和版本，若与当前库不同，请按 Ctrl + O 打开对应目录。")

    def copy_chatgpt(self, source=""):
        self.copy("$save-discussion 保存ChatGPT对话 " + source)
        hint = "核对原对话链接" if source else "补上链接或准确标题"
        self.notice(f"已复制指令，请在本机 Codex {hint}后发送。保存位置以回执为准。")

    def copy_save_command(self):
        try:
            skill = codex_home()/"skills/save-discussion/SKILL.md"
            files11._local(skill)
            link = skill.as_posix()
            # Keep the selector on one line, within the manual command parser's limit.
            if len(link) > 1024 or any(
                not re.fullmatch(r"[\w. -]+|[\w-]{1,6}~[1-9][0-9]{0,5}(?:\.[\w-]{1,3})?", part)
                or part.endswith((" ", "."))
                or (os.name == "nt" and os.path.isreserved(part)) for part in skill.parts[1:]
            ):
                raise Refused("技能路径包含特殊字符或过长。")
            for parent in reversed(skill.parents):
                regular(parent, True)
            regular(skill)
        except (OSError, Refused, ValueError, RuntimeError):
            tell(self, "未复制保存讨论指令",
                 "未找到可用的本机 save-discussion 技能。请按项目 README 的“安装与维护”在本机安装并重启 Codex。\n"
                 "若已安装，请检查 CODEX_HOME 是否指向本机绝对目录，路径中请避免特殊字符。剪贴板未更改。")
            return
        self.copy(f"[$save-discussion]({link}) 请按链接中的本机技能整理并保存本次讨论。")
        self.notice("已复制保存讨论指令，请回到原 Codex 对话粘贴并发送。")

    def focus_query(self):
        if self.on_home:
            self.filter()
        self.reveal_results()
        self.query.setFocus()
        self.query.selectAll()

    def toggle_rail(self):
        if self.middle.isHidden() and not self.on_home:
            self.reveal_results()
            self.rail.show()
            return
        self.rail.setVisible(not self.rail.isVisible())

    def toggle_dark(self):
        self.dark = not self.dark
        self.prefs.set("dark",self.dark,True)
        self.appearance()
        self.update_folders()
        self.list_notes(True)

    def scale(self, delta):
        self.size_px = max(12,min(24,self.size_px+delta))
        self.prefs.set("size",self.size_px,True)
        self.list_notes(True)

    def options(self):
        resume = self.prefs.get("resume",False)
        actions = []
        if not self.on_home:
            actions.append(("返回首页    Alt + Home",self.show_home))
        if self.demo:
            actions += [("复制保存讨论指令",self.copy_save_command),
                        ("复制 AI 整理指令",lambda:self.copy(prompt()))]
        if actions:
            actions.append(None)
        if not self.on_home and self.pane.doc:
            actions.append(("结束专注阅读" if self.middle.isHidden() else "专注阅读",self.focus_reading))
        actions.append(("切换浅色模式" if self.dark else "切换深色模式",self.toggle_dark))
        reading = [("启动时打开首页" if resume else "启动时继续上次阅读",lambda:self.set_resume(not resume)),
                   ("增大正文字号    Ctrl + =",lambda:self.scale(1)),
                   ("减小正文字号    Ctrl + -",lambda:self.scale(-1)),
                   ("显示或隐藏侧栏    Ctrl + B",self.toggle_rail), None,
                   ("关闭阅读历史" if self.prefs.get("history",True) else "开启阅读历史",self.history),
                   ("清空阅读历史",self.forget)]
        actions.append(("阅读设置",reading))
        actions.append(("关于 AI Records",self.about))
        popup(self.settings,actions)

    def about(self):
        profile = self.shelf
        capabilities = "全文索引" if profile.fts else "普通检索"
        tell(self,"关于 AI Records",
             "AI Records · Windows 桌面版 V1.6.6\n文件版本 1.6.6.0\n"
             "随包 Codex 手动组件协议 V1.5.0\n\n"
             f"当前资料库　{profile.root}\n"
             f"检索方式　{capabilities}　·　需核对 {len(profile.errors)} 项\n"
             "「归档 → 查看调用条件与保存位置」可检查本机安装。"
             "能否访问对话取决于当前 Codex 会话。")

    def library_menu(self):
        switch = ("切换资料库    Ctrl + O", self.choose)
        overview = ("资料库概览与异常" if self.shelf.errors else "资料库概览", self.health)
        if self.demo:
            items = [("返回资料库", self.examples), switch] if self.previous else [
                ("打开资料库    Ctrl + O", self.choose)]
            popup(self.source, [*items, None, overview])
            return

        more = [("复制资料库路径", lambda: self.copy(str(self.shelf.root))),
                ("刷新    F5", self.refresh), None,
                ("完整重建索引", lambda: self.refresh(True))]
        if self.prefs.path:
            more.append(("关闭并清除此库的索引缓存" if self.shelf.cache_enabled else
                         "启用本地索引缓存", self.toggle_cache))
        popup(self.source, [switch, ("打开所在文件夹", self.open_library_folder),
                            ("备份 Markdown 到 ZIP", self.backup), None,
                            overview, ("更多操作", more)])

    def open_library_folder(self):
        root = self.shelf.root
        if not root.is_dir() or not QDesktopServices.openUrl(QUrl.fromLocalFile(str(root))):
            self.notice("未能打开资料库文件夹，请确认目录仍然存在。")

    def toggle_cache(self):
        if self.demo or not self.prefs.path:
            return
        enable = not self.shelf.cache_enabled
        ok = self.shelf.set_cache(self.prefs.path.parent if enable else None)
        self.prefs.set("cache", enable and ok)
        self.update_folders()
        if ok:
            self.notice("已启用本地索引缓存" if enable else "已关闭并清除此库的索引缓存")
        else:
            self.notice("无法启用索引缓存。" if enable else "已关闭索引缓存，未能确认清除结果。")

    def focus_reading(self):
        if self.on_home:
            return
        if self.filters_open:
            self.show_filters(False)
        if self.middle.isHidden():
            self.reveal_results()
        else:
            self.rail_before_focus = not self.rail.isHidden()
            self.middle.hide()
            self.rail.hide()

    def reveal_results(self):
        if self.middle.isHidden() and not self.on_home:
            self.middle.show()
            self.rail.setVisible(getattr(self, "rail_before_focus", True))

    def history(self):
        enabled = not self.prefs.get("history",True)
        self.prefs.set("history",enabled)
        if not enabled:
            self.prefs.clear_recent()
        self.list_notes(keep=True)

    def forget(self):
        self.prefs.clear_recent()
        if self.on_home:
            self.show_home()
        elif self.mode=="最近阅读":
            self.pane.doc = None
            self.list_notes()
        self.notice("已清空阅读历史")

    def choose(self):
        if getattr(self,"practice",False):
            self.notice("独立练习模式仅使用练习资料库。")
            return
        path = QFileDialog.getExistingDirectory(self,"打开 Markdown 资料库", "",
                QFileDialog.ShowDirsOnly | QFileDialog.DontResolveSymlinks)
        if path:
            try:
                self.load(Path(path), startup=True)
                self.prefs.set("root",path,True)
            except FAILURES as exc:
                tell(self,"无法打开资料库",str(exc))

    def examples(self):
        try:
            if not self.demo:
                self.load(SAMPLES,True,startup=True)
            elif self.previous:
                self.load(self.previous, startup=True)
            else:
                self.choose()
        except FAILURES as exc:
            tell(self,"无法打开资料库",str(exc))

    def health(self):
        s = self.shelf
        pending = self.pending_counts()
        message = ["示例资料库" if self.demo else str(s.root),
                   "示例只读" if self.demo else "自动刷新    ·    "+("本地索引缓存" if s.cache_enabled else "内存索引"), "",
                   f"{len({s.view.owner(k) for k in s.groups})} 个主题，{len(s.docs)} 份 Markdown，{len(self.tag_counts)} 个标签",
                   f"{len(s.search(mode='多版本'))} 个多版本主题",
                   f"各主题最新版中，{pending['部分可核对']} 个有对话缺口，{pending['未核对']} 个未核对，{pending['待验证']} 个包含待验证事项",
                   "", f"需核对 {len(s.errors)} 项" if s.errors else "本次扫描未发现异常", *s.errors[:25]]
        if len(s.errors)>25:
            message.append("仅列出前 25 项")
        tell(self,"资料库概览", "\n".join(message))

    def refresh(self, force=False, *, automatic=False):
        try:
            old = self.pane.doc
            errors = self.shelf.errors
            follow = bool(old and old.topic_id in self.shelf.groups and self.pane.is_latest())
            previous_view = self.shelf.view
            chain = self.shelf.groups.get(old.topic_id) if old else None
            broken = bool(old and old.topic_id in self.shelf.broken)
            n, removed = self.shelf.refresh(force, automatic=automatic)
            relationships_changed = previous_view._snapshot != self.shelf.view._snapshot
            if automatic and not n and not removed and not relationships_changed and errors == self.shelf.errors:
                return
            self.update_folders()
            retain = bool(automatic and old and not relationships_changed
                          and chain == self.shelf.groups.get(old.topic_id)
                          and broken == (old.topic_id in self.shelf.broken))
            self.list_notes(keep=True,follow_latest=follow,retain_view=retain,automatic=automatic)
            if old and old.record_id not in self.shelf.docs:
                self.notice("原件已移走或无法读取。请核对文件及资料库概览。")
            else:
                prefix = "自动刷新" if automatic else "已处理"
                self.notice(f"{prefix} {n} 份文件，移除 {removed} 条索引，需核对 {len(self.shelf.errors)} 项")
        except FAILURES as exc:
            if automatic:
                self.notice("无法自动刷新，请检查当前资料库后按 F5 重试。")
            else:
                tell(self,"无法刷新",str(exc))

    def dragEnterEvent(self, event):
        if not self.demo and dropped_file(event.mimeData()):
            event.acceptProposedAction()

    def dropEvent(self, event):
        path = dropped_file(event.mimeData())
        if not self.demo and path:
            event.acceptProposedAction()
            QTimer.singleShot(0, self, lambda:self.import_note(path))

    def import_note(self, path=None, paste=False, *, raw=None, join="", target=None):
        if self.demo:
            return
        shelf = self.shelf
        self.receiver.stop()
        dialog = Importer(self, target=target) if target else Importer(self)
        if raw is not None:
            dialog.populate(raw)
        elif path:
            dialog.open_file(path)
        elif paste:
            dialog.paste()
        if dialog.exec() and dialog.saved:
            try:
                self.shelf.refresh()
                self.update_folders()
                saved = self.shelf.docs[dialog.saved.record_id]
                projects = self.projects()
                if join and self.shelf is shelf and join in projects:
                    projects[join] = organize.membership(projects[join],[saved.topic_id],True)
                    self.prefs.set("projects",projects)
                    self.reset()
                    self.open_project(join)
                else:
                    self.locate(saved)
                self.receiver.saved(dialog.saved,"已打开" if dialog.copies else "已归档")
                self.notice(("已打开   " if dialog.copies else "已保存   ")+str(dialog.saved.path))
            except (*FAILURES, KeyError):
                self.receiver.report("需要核对","请刷新资料库并核对原件。")
                tell(self,"请核对资料库","未能刷新索引，请核对文件。\n"+str(dialog.saved.path))
        else:
            if dialog.reindexed:
                self.refresh()
                self.receiver.report("需要核对","未确认导入结果，请核对原件后再试。")
            else:
                self.receiver.report("未保存","已取消导入。")
        dialog.deleteLater()

    def new_note(self):
        if self.demo:
            self.examples()
        else:
            self.edit()

    def edit(self, existing=False, duplicate=False):
        if self.demo:
            return
        try:
            original = self.shelf.current(self.pane.doc) if existing or duplicate else None
        except Stale:
            tell(self,"请先刷新","原件已变化，请按 F5 刷新后重试。")
            return
        revision = bool(existing and local(original) and self.pane.is_latest())
        editor = Editor(self,self.shelf,self.dark,original,revision,self.folder.currentData())
        if editor.exec() and editor.saved:
            try:
                self.shelf.refresh()
                self.update_folders()
                self.locate(self.shelf.docs[editor.saved.record_id])
                self.notice("已保存   "+str(editor.saved.path))
            except (*FAILURES, KeyError):
                tell(self,"文件已写入","未能刷新索引，请核对文件。\n"+str(editor.saved.path))
        editor.deleteLater()

    def project_empty(self):
        return not self.shelf.groups.keys() & set(self.projects().get(self.project,[]))

    def open_project(self,name):
        if name in self.projects():
            self.browse(project=name)

    def project_menu(self,anchor,name):
        if name not in self.projects():
            return
        entries = [("加入资料…",lambda:self.organize("add",name)),
                   ("移出资料…",lambda:self.organize("remove",name)),
                   None, ("重命名专题…",lambda:self.rename_project(name)),
                   ("删除专题…",lambda:self.remove_project(name))]
        popup(anchor,entries)

    def organize(self,action,project=""):
        if action!="batch" and project not in self.projects():
            return
        dialog = organize.Organizer(self,action,project)
        dialog.exec()
        dialog.deleteLater()

    def edit_record(self):
        if self.pane.doc:
            dialog = organize.RecordForm(self,self.pane.doc)
            dialog.exec()
            dialog.deleteLater()

    def project_name(self,old="",join=False):
        title = "重命名专题" if old else "新建专题并加入" if join else "新建专题"
        text,ok = QInputDialog.getText(self,title,"专题名称（最多 30 字）",text=old)
        if not ok or text.strip()==old:
            return
        try:
            return organize.valid_name(text,self.projects())
        except ValueError as exc:
            tell(self,"请检查专题名称",str(exc))

    def create_project(self):
        name = self.project_name()
        if name:
            self.prefs.set("projects",{**self.projects(),name:[]})
            self.projects_expanded = True
            self.reset()
            self.open_project(name)

    def add_project(self):
        doc = self.pane.doc
        name = self.project_name(join=True)
        if name and doc and self.pane.doc is doc:
            self.project_toggle(name)

    def project_toggle(self,name,expected=None,adding=None):
        doc = self.pane.doc
        if not doc or (expected is not None and doc is not expected):
            self.notice("当前资料已变化，请重新选择。")
            return
        try:
            self.shelf.current(doc)
        except Stale:
            self.notice("资料已变化，请刷新后再整理。")
            return
        projects = self.projects()
        ids = projects.get(name,[])
        if adding is not None and (name not in projects or adding == self.shelf.view.contains(ids,doc.topic_id)):
            self.list_notes(keep=True)
            self.notice("专题成员已变化，已刷新列表。")
            return
        adding = not self.shelf.view.contains(ids,doc.topic_id)
        projects[name] = organize.grouped_membership(self.shelf.view,ids,[doc.topic_id],adding)
        self.prefs.set("projects",projects)
        self.list_notes(keep=True)
        self.notice(("已加入专题「" if adding else "已移出专题「")+name+"」")

    def rename_project(self,name):
        if name not in self.projects():
            return
        new = self.project_name(name)
        if new and name in self.projects():
            self.prefs.set("projects",{new if k==name else k:v for k,v in self.projects().items()})
            if self.project==name:
                self.project = new
            self.list_notes(keep=True)
            self.notice("专题已重命名为「"+new+"」")

    def remove_project(self,name=None):
        name = name or self.project
        projects = self.projects()
        if name not in projects:
            return
        shelf = self.shelf
        n = len(projects[name])
        if not tell(self,"删除专题？",f"将删除专题「{name}」和 {n} 条分组关系。\n所有原件、历史版本、收藏和其他专题都会保留。",True):
            return
        if self.shelf is not shelf or self.projects()!=projects:
            self.notice("资料库或分组已变化，请重新选择。")
            return
        del projects[name]
        self.prefs.set("projects",projects)
        if self.project==name:
            self.filter()
        else:
            self.list_notes(keep=True)
        self.notice("已删除专题「"+name+"」，资料已保留。")

    def export(self, standard=False):
        name = "标准记录.md" if standard else "正文.md"
        path, _ = QFileDialog.getSaveFileName(self,"导出到资料库外的新文件",name,"Markdown (*.md)",
                                              options=QFileDialog.DontConfirmOverwrite)
        if path:
            try:
                exports.export(self.shelf,self.pane.doc,Path(path),standard=standard)
                self.notice("标准副本已导出" if standard else "正文已导出")
            except FAILURES as exc:
                tell(self,"导出未完成",str(exc) or "请刷新后重试。")

    def backup(self):
        if self.demo:
            return
        path,_ = QFileDialog.getSaveFileName(self,"备份正文、历史和合并关系，不含附件、回收站、收藏及专题","知识库备份.zip","ZIP (*.zip)",
                                             options=QFileDialog.DontConfirmOverwrite)
        if path:
            try:
                n = exports.backup(self.shelf,Path(path))
                self.notice(f"已备份 {n} 份 Markdown 及合并关系，不含附件、回收站、收藏及专题。")
            except FAILURES as exc:
                tell(self,"备份未完成",str(exc) or "请刷新后重试。")
            self.update_folders()
            self.list_notes(True)

    def closeEvent(self, event):
        self.receiver.stop(reset=True)
        self.watch.stop()
        self.timer.stop()
        self.pane.remember()
        self.session.close()
        self.real.close()
        self.shelf.close()
        super().closeEvent(event)
