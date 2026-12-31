"""Version-aware reading, navigation and explicit clipboard actions."""
from pathlib import Path
from dataclasses import replace
from html import escape
import re
import sqlite3

from PySide6.QtCore import QEvent, Qt, QSignalBlocker
from PySide6.QtWidgets import (QCheckBox, QComboBox, QDialog, QFrame, QMenu, QSizePolicy, QTabBar,
                               QVBoxLayout)

from check_context import Refused
from revisions import history
from desk import formatting as fmt, restore, merging, conversation, reading
from desk.conversation import marker, subtitle
from desk.editor import tell
from desk.link_dialog import LinkDialog, can_manage_links
from desk.shelf import Stale, local, warnings
from desk.widgets import Reader, box, btn, clear_layout, icon, label

CHATGPT_SOURCE = re.compile(r"https://chatgpt\.com/c/[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}")

def combo(items=()):
    c = QComboBox()
    c.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
    c.setMinimumContentsLength(3)
    c.addItems(items)
    return c


def popup(button, actions):
    menu = QMenu(button)

    def fill(parent, entries):
        for item in entries:
            if item is None:
                parent.addSeparator()
                continue
            name, callback = item
            name = name.replace("&", "&&")
            if isinstance(callback, list):
                fill(parent.addMenu(name), callback)
            else:
                action = parent.addAction(name)
                action.triggered.connect(lambda checked=False, f=callback: f())

    fill(menu, actions)
    menu.exec(button.mapToGlobal(button.rect().bottomLeft()))
    menu.deleteLater()


class Pane(QFrame):
    def __init__(self, win):
        super().__init__()
        self.win = win
        self.doc = None
        self.setMinimumWidth(418)
        self.col = QVBoxLayout(self)
        self.col.setContentsMargins(22, 16, 22, 5)
        self.col.setSpacing(7)
        frame, row = box(True, space=5)
        self.title = label("", "heading")
        self.title.setWordWrap(True)
        self.title.setMaximumHeight(78)
        self.title.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        self.title.setTextInteractionFlags(Qt.TextSelectableByMouse)
        row.addWidget(self.title, 1)
        self.organize_btn = btn("整理",win.edit_record)
        self.organize_btn.setAccessibleName("整理资料")
        row.addWidget(self.organize_btn)
        self.star = btn("", self.favorite, "flat")
        self.star.setToolTip("收藏或取消收藏")
        self.star.setAccessibleName("收藏或取消收藏")
        row.addWidget(self.star)
        self.more = btn("", self.more_menu, "flat")
        self.more.setAccessibleName("更多操作")
        row.addWidget(self.more)
        self.col.addWidget(frame)
        frame, row = box(True, space=7)
        self.versions = combo()
        self.versions.setFixedWidth(100)
        self.versions.setAccessibleName("选择阅读版本")
        self.versions.activated.connect(self.version)
        row.addWidget(self.versions)
        self.kind = label("", "meta")
        row.addWidget(self.kind)
        self.meta = label("", "meta")
        self.meta.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        row.addWidget(self.meta, 1)
        self.edit = btn("编辑", lambda: win.edit(True))
        row.addWidget(self.edit)
        self.copy = btn("复制 ▾", self.copy_menu)
        row.addWidget(self.copy)
        self.archive_more = btn("继续归档", lambda: conversation.arm(win,self.doc), "mainAction")
        self.archive_more.setToolTip("复制本主题专用提示词，回到原对话发送。新标题只作为本次版本说明。")
        row.addWidget(self.archive_more)
        self.continue_button = btn("继续讨论 ▾", self.discuss)
        row.addWidget(self.continue_button)
        self.col.addWidget(frame)
        self.memberships = label("", "meta")
        self.memberships.setWordWrap(True)
        self.memberships.setMaximumHeight(40)
        self.col.addWidget(self.memberships)
        self.warning = label("", "alert")
        self.warning.setWordWrap(True)
        self.warning.setMaximumHeight(82)
        self.col.addWidget(self.warning)
        tabs, row = box(True, "tabsRow")
        self.tabs = QTabBar()
        self.tabs.setStyleSheet("QTabBar::tab {padding:8px 7px;margin-right:2px;}")
        self.tabs.setExpanding(False)
        for name in ("正文", "决策历程", "版本对比", "原件"):
            self.tabs.addTab(name)
        row.addWidget(self.tabs, 3)
        self.toc = combo()
        self.toc.setMinimumWidth(94)
        self.toc.setMaximumWidth(185)
        self.toc.setAccessibleName("章节导航")
        self.toc.activated.connect(self.jump)
        row.addWidget(self.toc, 1)
        self.col.addWidget(tabs)
        self.tools, self.row = box(True, space=8)
        self.col.addWidget(self.tools)
        self.view = Reader()
        self.view.viewport().installEventFilter(self)
        self.view.installEventFilter(self)
        self.view.verticalScrollBar().sliderPressed.connect(self.visit)
        self.col.addWidget(self.view, 1)
        self.tabs.currentChanged.connect(self.tab_change)
        self.view.anchorClicked.connect(self.follow)
        self.sections = []
        self.rendered_tab = -1

    def visit(self):
        if self.doc and self.win.prefs.get("history", True):
            recent = self.win.prefs.get("recent", {})
            if next(iter(recent), None) != self.doc.record_id:
                self.win.prefs.remember(self.doc.record_id)

    def eventFilter(self, obj, event):
        if event.type() in (QEvent.MouseButtonPress, QEvent.Wheel, QEvent.KeyPress):
            self.visit()
        return super().eventFilter(obj, event)

    def favorite(self):
        from desk.organize import grouped_membership
        w = self.win
        current = w.prefs.get("starred",[])
        w.prefs.set("starred",grouped_membership(w.shelf.view,current,[self.doc.topic_id],
                    not w.shelf.view.contains(current,self.doc.topic_id)))
        self.win.list_notes(keep=True)

    def more_menu(self):
        w = self.win
        doc = self.doc
        def current(callback):
            return lambda: callback() if self.doc is doc else w.notice("当前资料已变化，请重新选择。")
        projects = [("新建专题并加入…", current(w.add_project))]
        entries = [("整理资料…", current(w.edit_record)),("专题", projects)]
        if w.project:
            entries.insert(0, ("移出当前专题", lambda key=w.project:w.project_toggle(key,doc,False)))
        if can_manage_links(w, self.doc):
            topic = self.doc.topic_id
            entries.insert(0, ("对话关联", lambda: self.show_links(topic)))
        for project, keys in w.projects().items():
            projects.append((("移除   " if w.shelf.view.contains(keys,self.doc.topic_id) else "加入   ")+project,
                            lambda key=project,add=not w.shelf.view.contains(keys,doc.topic_id): w.project_toggle(key,doc,add)))
        if not w.demo:
            view = w.shelf.view
            if self.can_collect():
                entries.append(("继续归档 · 文件备用", current(lambda: conversation.arm(w,doc,True))))
            if merging.eligible(w.shelf, view.owner(doc.topic_id)) and not view.issues:
                entries.append(("合并记录…", current(lambda: conversation.join(w,doc))))
            if view.linked(doc.topic_id):
                entries.append(("管理合并…", current(lambda: conversation.join(w,doc,True))))
            entries += [None, ("另存为独立笔记", lambda: w.edit(False, True))]
            if self.can_restore():
                entries.append(("恢复历史版本或章节…", self.choose_restore))
        entries.append(None)
        if self.doc.portable or not local(self.doc):
            entries.append(("导出", [("正文 Markdown", w.export),
                                      ("标准副本  ·  AI Record v1", lambda: w.export(True))]))
        else:
            entries.append(("导出正文为 Markdown", w.export))
        entries.append(("复制文件相对路径", lambda: w.copy(str(self.doc.path.relative_to(w.shelf.root)))))
        from desk import trash_ui
        entries.extend(trash_ui.entries(w, self.doc))
        popup(self.more, entries)

    def show_links(self, topic):
        if can_manage_links(self.win, self.doc) and self.doc.topic_id == topic:
            LinkDialog(self.win, self.win.shelf.groups[topic][-1]).open()

    def can_collect(self):
        w = self.win
        return bool(self.doc and not w.demo and not w.shelf.view.issues and
                    merging.eligible(w.shelf, w.shelf.view.owner(self.doc.topic_id)))

    def discuss(self):
        d, w = self.doc, self.win
        if not d or w.demo:
            return
        if d.scope not in ("外部导入","本地笔记"):
            return self.copy_continuation()
        items = [("复制 AI 继续讨论提示词", lambda: conversation.copy_ai(w,d))]
        if CHATGPT_SOURCE.fullmatch(d.source):
            items.append(("打开原 ChatGPT 对话", lambda: conversation.open_source(w,d)))
        if can_manage_links(w,d) and not w.shelf.view.linked(d.topic_id):
            items.append(("复制 Codex 继续讨论指令", lambda: self.copy_latest(False,d)))
        popup(self.continue_button, items)

    def copy_continuation(self):
        self.copy_latest(False)

    def copy_latest(self, save, expected=None):
        w, doc = self.win, self.doc
        if expected is not None and expected is not doc:
            w.notice("阅读中的资料已变化，请重新选择。剪贴板未更改。")
            return
        if not can_manage_links(w, doc) or w.shelf.view.linked(doc.topic_id):
            return
        try:
            current = w.shelf.current(doc)
            latest = w.shelf.current(self.chain()[-1])
            # A new revision could have appeared before the next library refresh.
            family, seen, tip = history(w.shelf.root, current.record_id, latest.record_id)
            if (family[-1].record_id != latest.record_id or seen.digest != current.digest
                    or tip.digest != latest.digest or seen.path != current.path or tip.path != latest.path):
                raise Stale
        except (Stale, Refused, KeyError, OSError, ValueError, OverflowError, RecursionError):
            w.notice("无法确认最新版，请刷新资料库后重试。剪贴板未更改。")
            return
        if save:
            if CHATGPT_SOURCE.fullmatch(latest.source):
                w.copy_chatgpt(latest.source)
            else:
                w.copy("$save-discussion 续存 " + latest.record_id)
                w.notice(f"已复制 V{latest.version} 的续存指令，请在要保存的本机 Codex 对话中发送。")
            return
        w.copy("$find-discussion 继续讨论 " + latest.record_id)
        w.notice(f"已复制最新版 V{latest.version} 的继续讨论指令，粘贴到 Codex 对话即可。")

    def copy_menu(self):
        d = self.doc
        actions = [("复制 Markdown 正文", lambda: self.win.copy(d.body))]
        if can_manage_links(self.win, d) and not self.win.shelf.view.linked(d.topic_id):
            name = "复制原 ChatGPT 对话续存指令" if CHATGPT_SOURCE.fullmatch(self.chain()[-1].source) else "复制最新版续存指令"
            actions.insert(0, (name, lambda: self.copy_latest(True, d)))
        if self.sections and self.toc.currentIndex() >= 0:
            actions.insert(0, ("复制本节", self.copy_section))
        if self.view.textCursor().hasSelection():
            actions.insert(0, ("复制选中内容", self.view.copy))
        if not local(d) or d.portable:
            actions += [("复制当前成果", lambda: self.win.copy(fmt.selection_text(d, "成果", self.win.shelf.view))),
                        ("复制 AI 继续讨论提示词", lambda: conversation.copy_ai(self.win,d))]
            if not self.win.demo and not local(d) and not self.win.shelf.view.linked(d.topic_id):
                commands = [("查找当前版", lambda: self.win.copy("$find-discussion "+d.record_id))]
                if self.is_latest() and d.topic_id not in self.win.shelf.broken and not CHATGPT_SOURCE.fullmatch(d.source):
                    commands.append(("追加", lambda: self.win.copy("$save-discussion 追加 "+d.record_id)))
                actions += [None, ("复制 Codex 指令", commands)]
        popup(self.copy, actions)

    def chain(self):
        return self.win.shelf.view.chain(self.doc.topic_id)

    def is_latest(self):
        return self.win.shelf.view.latest(self.doc.topic_id).record_id == self.doc.record_id

    def remember(self):
        if self.doc and self.rendered_tab == 0 and not self.search_preview and self.win.prefs.get("history", True):
            self.win.prefs.remember(self.doc.record_id, self.view.verticalScrollBar().value())

    def version(self, index):
        if index >= 0:
            self.win.show_doc(self.chain()[index])

    def open(self, d, tab=0):
        w = self.win
        self.doc = d
        self.rendered_tab = -1
        chain = self.chain()
        self.kind.setText(d.kind[:10])
        self.kind.setVisible(d.kind not in ("教程", "讨论", "混合", "笔记") and len(chain)==1)
        self.versions.setVisible(len(chain) > 1)
        self.versions.clear()
        view = w.shelf.view
        tip = view.latest(d.topic_id)
        for v in chain:
            self.versions.addItem(marker(view,v)+("  最新" if v.record_id == tip.record_id else ""))
            self.versions.setItemData(self.versions.count()-1, escape(str(v.date)[:16]+"  "+(subtitle(view,v) or v.title)), Qt.ToolTipRole)
            if v.record_id == d.record_id:
                self.versions.setCurrentIndex(self.versions.count()-1)
        self.versions.setEnabled(len(chain)>1)
        self.title.setText(view.title(d))
        self.title.setToolTip(escape(d.title))
        date = d.date.strftime("%Y-%m-%d")
        details = [d.kind, date, d.mode, d.source, d.source_date, *["#"+t for t in d.tags]]
        self.meta.setText("   ".join([d.source_date or date, *["#"+t for t in d.tags]]))
        self.meta.setToolTip(escape(" · ".join(filter(None, details)))+"<br>"+escape(str(d.path.relative_to(w.shelf.root))))
        memberships = [name for name,ids in w.projects().items() if view.contains(ids,d.topic_id)]
        info = "所属专题    "+"、".join(memberships) if memberships else "尚未加入专题"
        self.organize_btn.setToolTip(escape(info)+"<br>管理专题、收藏和本机标签")
        self.memberships.setVisible(bool(memberships))
        self.memberships.setText(info)
        self.memberships.setToolTip(escape(info))
        self.star.setIcon(icon("star", w.dark, view.contains(w.prefs.get("starred", []),d.topic_id)))
        self.more.setIcon(icon("more", w.dark))
        self.more.setToolTip("对话关联、专题与导出" if can_manage_links(w, d) else "专题与导出")
        self.archive_more.setVisible(self.can_collect())
        codex = d.scope not in ("外部导入","本地笔记")
        self.continue_button.setVisible(not w.demo and (not local(d) or d.portable) and (not codex or can_manage_links(w,d)))
        self.continue_button.setText("继续讨论 · Codex" if codex else "继续讨论 ▾")
        self.continue_button.setToolTip("复制最新版的本机 Codex 指令" if codex else "复制所选版本的实际内容，带到任意 AI 对话")
        self.edit.setVisible(not w.demo and local(d) and self.is_latest())
        self.edit.setIcon(icon("edit", w.dark))
        bad = d.topic_id in w.shelf.broken
        self.edit.setEnabled(not (local(d) and bad and self.is_latest()))
        alerts = []
        if d.notice:
            alerts.append(d.notice)
        if d.scope == "外部导入" or d.portable:
            alerts.append(("外部导入" if not local(d) else "外部文件") + "  ·  原对话未核验")
        elif any(v.scope == "外部导入" for v in chain):
            alerts.append("早期版本来自外部导入，原对话未核验。")
        if bad:
            alerts.append("版本链需要核对，已暂停修订、历程和对比。")
        if d.coverage == "partial":
            alerts.append("仅部分对话可核对。"+" ".join(warnings(d))[:180])
        if view.linked(d.topic_id):
            alerts.append("已关联 · 在「更多 → 管理合并」中查看或撤销。")
        if view.mode(d.topic_id) == "stage":
            alerts.append("阶段记录，未替代最新完整版本。")
        elif not self.is_latest():
            alerts.append(f"当前为历史版本，最新版是 {marker(view,tip)}。")
        if subtitle(view,d):
            alerts.insert(0, subtitle(view,d))
        self.warning.setText("  ".join(alerts))
        self.warning.setVisible(bool(alerts))
        self.view.default_size = w.size_px
        self.view.dark = w.dark
        with QSignalBlocker(self.tabs):
            structured = d.portable or not local(d)
            self.tabs.setTabText(0, {"教程":"教程","讨论":"讨论","混合":"正文"}.get(d.kind,"正文")
                                 if structured else "正文")
            self.tabs.setTabText(1, "决策历程" if structured else "修订历程")
            for i, available in ((1, structured or len(chain)>1), (2, len(chain)>1)):
                self.tabs.setTabVisible(i, available)
                self.tabs.setTabEnabled(i, available and not bad)
            self.tabs.setCurrentIndex(tab if self.tabs.isTabEnabled(tab) else 0)
        self.tab_change()

    def tab_change(self):
        if not self.doc:
            return
        if self.rendered_tab >= 0:
            self.visit()
        self.remember()
        clear_layout(self.row)
        self.row.setSpacing(8)
        self.tools.show()
        self.toc.hide()
        self.toc.clear()
        self.sections = []
        self.view.setExtraSelections([])
        self.rendered_tab = self.tabs.currentIndex()
        self.search_preview = bool(self.win.query.text())
        try:
            if self.rendered_tab == 0:
                self.read()
            elif self.rendered_tab == 1:
                self.timeline()
            elif self.rendered_tab == 2:
                self.diff()
            else:
                self.tools.hide()
                self.view.paths = {}
                self.view.setPlainText(self.doc.markdown)
                self.view.verticalScrollBar().setValue(0)
        except (ValueError, Refused, Stale, RecursionError, OverflowError) as exc:
            self.view.display_html(fmt.plain(str(exc) or "原件已变化，请刷新后再试。"))

    def read(self):
        d, w = self.doc, self.win
        self.tools.hide()
        renderer = fmt.Markdown(w.shelf.root, d.path.parent, w.dark, allow_files=local(d) and not d.portable)
        html = renderer.render(d.body, d.title)
        self.sections = renderer.sections
        if d.portable or not local(d):
            html = fmt.record_html(html, self.sections, d.kind, w.dark)
        if self.sections:
            self.toc.setPlaceholderText("章节导航")
            self.toc.addItems([f"{i+1:02}    {s[0]}" for i,s in enumerate(self.sections)])
            self.toc.setCurrentIndex(-1)
            self.toc.setToolTip(f"跳转到章节 · 共 {len(self.sections)} 节")
            self.toc.setVisible(len(self.sections)>1 or self.sections[0][0] != d.title)
        self.view.display_html(html, renderer.files, w.shelf.root)
        self.view.highlight(w.query.text())
        if not w.query.text() and w.prefs.get("history", True):
            self.view.verticalScrollBar().setValue(w.prefs.get("recent", {}).get(d.record_id, 0))

    def jump(self, i):
        if not 0 <= i < len(self.sections):
            return
        self.visit()
        if i == 0 and self.sections[0][0] == self.doc.title:
            self.view.verticalScrollBar().setValue(0)
        else:
            self.view.scrollToAnchor(f"section{i}")

    def copy_section(self):
        i = self.toc.currentIndex()
        if 0 <= i < len(self.sections):
            self.win.copy(self.sections[i][1])

    def timeline(self):
        shelf = self.win.shelf
        if shelf.view.linked(self.doc.topic_id):
            # Timeline anchors need an ordinal even for stage-only entries.
            events = reading.timeline(replace(shelf.current(d),version=i)
                                      for i,d in enumerate(self.chain(),1))
        else:
            events = shelf.events(self.doc.topic_id)
        selector = combo(["全部阶段", *dict.fromkeys(e["stage"] for e in events)])
        self.tools.setVisible(selector.count()>2)
        if getattr(self,"stage_record",None) == self.doc.record_id:
            selector.setCurrentText(self.stage_name)
        selector.setMinimumWidth(145)
        self.row.addWidget(selector)
        count = label("", "meta")
        self.row.addWidget(count)
        self.row.addStretch()
        def update():
            stage = selector.currentText() if selector.currentIndex() else ""
            self.stage_record, self.stage_name = self.doc.record_id, selector.currentText()
            n = sum(1 for e in events if not stage or stage == e["stage"])
            count.setText(f"{n} / {len(events)} 条记录" if stage else f"共 {n} 条记录")
            self.view.display_html(fmt.timeline_html(events, stage, self.win.dark,
                                                       [marker(shelf.view,d) for d in self.chain()]))
        selector.activated.connect(update)
        update()

    def diff(self):
        items = [marker(self.win.shelf.view,d) for d in self.chain()]
        self.a, self.b = combo(items), combo(items)
        ids = [d.record_id for d in self.chain()]
        if getattr(self, "pair_record", None) == self.doc.record_id and all(k in ids for k in self.pair_ids):
            left, right = (ids.index(k) for k in self.pair_ids)
        else:
            right = max(1,self.versions.currentIndex())
            left = right-1
        self.a.setCurrentIndex(left)
        self.b.setCurrentIndex(right)
        self.only = QCheckBox("只看变化")
        self.only.setChecked(getattr(self, "changes_only", True))
        self.side = QCheckBox("并排")
        self.side.setChecked(getattr(self, "side_by_side", True))
        self.a.setAccessibleName("对比前版本")
        self.b.setAccessibleName("对比后版本")
        self.row.setSpacing(4)
        for picker in (self.a, self.b):
            picker.setMinimumContentsLength(2)
            picker.setMinimumWidth(60)
            picker.setMaximumWidth(92)
        for x in (self.a, label("→"), self.b, self.only, self.side):
            self.row.addWidget(x)
        self.row.addStretch()
        self.restore_button = btn("恢复…", self.choose_restore)
        self.restore_button.setToolTip("从历史版本恢复整版或单个章节，保存为新版本")
        self.row.addWidget(self.restore_button)
        self.restore_button.setVisible(self.can_restore())
        self.a.activated.connect(self.compare)
        self.b.activated.connect(self.compare)
        self.only.clicked.connect(self.compare)
        self.side.clicked.connect(self.compare)
        self.compare()

    def compare(self):
        self.restore_button.setEnabled(False)
        try:
            shelf = self.win.shelf
            if shelf.view.linked(self.doc.topic_id):
                chain = self.chain()
                x,y = (shelf.current(chain[i]) for i in (self.a.currentIndex(),self.b.currentIndex()))
            else:
                x,y = self.win.shelf.pair(self.doc.topic_id,self.a.currentIndex(),self.b.currentIndex())
            self.pair_record, self.pair_ids = self.doc.record_id, (x.record_id, y.record_id)
            self.a.setToolTip("对比前　"+marker(shelf.view,x))
            self.b.setToolTip("对比后　"+marker(shelf.view,y))
            self.changes_only = self.only.isChecked()
            self.side_by_side = self.side.isChecked()
            if x.record_id == y.record_id:
                self.view.display_html("<p>请选择两个不同的版本进行对比。</p>")
                return
            self.restore_button.setEnabled(self.can_restore())
            self.view.display_html(fmt.diff_html(x, y, self.changes_only, self.win.dark, self.side_by_side, labels=(marker(shelf.view,x),marker(shelf.view,y))))
        except (Stale, ValueError, Refused, RecursionError) as exc:
            self.view.display_html(fmt.plain(str(exc) or "原件已变化，请刷新后再试。"))

    def can_restore(self):
        shelf = self.win.shelf
        return (self.doc is not None and not shelf.view.linked(self.doc.topic_id)
                and not CHATGPT_SOURCE.fullmatch(self.doc.source) and restore.writable(shelf, self.win.demo)
                and self.doc.topic_id not in shelf.broken and len(shelf.groups.get(self.doc.topic_id, ())) > 1)

    def choose_restore(self):
        if not self.can_restore():
            return
        shelf, chain = self.win.shelf, self.chain()
        latest = chain[-1]
        selected = min(self.versions.currentIndex(), len(chain)-2)
        if self.rendered_tab == 2:
            selected = next((i for i in (self.a.currentIndex(), self.b.currentIndex())
                             if 0 <= i < len(chain)-1), selected)
        dialog = QDialog(self)
        dialog.setWindowTitle("恢复历史版本或章节")
        dialog.setFixedWidth(470)
        col = QVBoxLayout(dialog)
        col.setContentsMargins(22, 18, 22, 18)
        col.setSpacing(10)
        heading = label(latest.title, "subhead")
        heading.setWordWrap(True)
        col.addWidget(heading)
        col.addWidget(label("历史版本", "meta"))
        version = combo([f"V{d.version}    {d.date:%Y-%m-%d}    {d.change[:16]}" for d in chain[:-1]])
        version.setCurrentIndex(selected)
        col.addWidget(version)
        col.addWidget(label("恢复范围", "meta"))
        scope = combo()
        col.addWidget(scope)
        hint = label("", "meta")
        hint.setWordWrap(True)
        col.addWidget(hint)
        bottom, row = box(True, space=10)
        row.addStretch()
        cancel = btn("取消", dialog.reject)
        cancel.setDefault(True)
        row.addWidget(cancel)
        go = btn("下一步", dialog.accept, "mainAction")
        go.setAutoDefault(False)
        row.addWidget(go)
        col.addWidget(bottom)

        def update():
            scope.clear()
            scope.addItem("整版")
            go.setEnabled(False)
            try:
                old, current = shelf.pair(latest.topic_id, version.currentIndex(), len(chain)-1)
                go.setEnabled(True)
                options = restore.choices(old, current)
                for part in options:
                    scope.addItem("章节　" + part.label, part.path)
                    scope.setItemData(scope.count()-1, escape(part.label), Qt.ToolTipRole)
                hint.setText(f"以最新的 V{latest.version} 为基础生成 V{latest.version+1}，保留全部历史文件。"
                             "单章包含子节，已删除的章节会补到原父节末尾。无法区分的章节不列出。")
            except (Stale, Refused, KeyError, ValueError, RecursionError) as exc:
                hint.setText(str(exc) or "原件已变化，请刷新后再试。")
        version.currentIndexChanged.connect(update)
        update()
        if dialog.exec() and self.win.shelf is shelf and self.doc and self.doc.topic_id == latest.topic_id:
            self.restore_version(chain[version.currentIndex()], scope.currentData(), latest=latest)
        dialog.deleteLater()

    def restore_version(self, source, section=None, *, latest=None):
        if not self.can_restore():
            return
        w, shelf = self.win, self.win.shelf
        latest = latest or self.chain()[-1]
        if source.topic_id != latest.topic_id or latest.topic_id != self.doc.topic_id:
            return
        what = "整版" if section is None else "章节「" + (
            section if isinstance(section, str) else " / ".join(name for _, name in section)) + "」（含子节）"
        detail = (f"《{latest.title}》\n\n从 V{source.version} 恢复{what}，在最新的 V{latest.version} 之后"
                  f"新增 V{latest.version+1}。所有原件和对话关联均保留。")
        if section is None and not local(source):
            detail += f"\n\n沿用 V{source.version} 的标题、类型和标签。"
        if not tell(self, "确认恢复", detail, True) or self.win.shelf is not shelf:
            return
        try:
            saved = restore.restore(shelf, source, latest, section, demo=w.demo)
        except (OSError, Refused, Stale, ValueError, OverflowError, RecursionError) as exc:
            tell(self, "无法确认恢复", str(exc) or "原件已变化，请刷新后再试。")
            return
        try:
            shelf.refresh()
            w.update_folders()
            if saved.topic_id in shelf.broken or shelf.docs[saved.record_id].digest != saved.digest:
                raise Stale
            w.locate(shelf.docs[saved.record_id])
            w.notice(f"已恢复为 V{saved.version}　{saved.path}")
        except (OSError, Refused, Stale, ValueError, sqlite3.Error, KeyError, OverflowError, RecursionError):
            tell(self, "已写入新版本", "未能刷新索引，请核对文件。\n" + str(saved.path))

    def follow(self, url):
        key = url.toString()
        if self.rendered_tab == 1 and key.startswith("version:"):
            for i,d in enumerate(self.chain()):
                if key == f"version:{i+1}":
                    self.version(i)
                    return
        path = self.view.paths.get(key)
        if self.rendered_tab == 0 and key.startswith("localnote:") and isinstance(path, Path):
            peer = next((d for d in self.win.shelf.docs.values() if d.path == path), None)
            if peer:
                self.win.locate(peer)
            elif tell(self, "库内附件", f"{path}\n\n复制路径到剪贴板？", True):
                self.win.copy(str(path))
