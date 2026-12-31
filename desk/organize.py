"""Organize entire topics using only the current library's local preferences."""
from html import escape
import sqlite3

from PySide6.QtCore import Qt, QSignalBlocker, QEvent
from PySide6.QtWidgets import (QCheckBox, QComboBox, QDialog, QHBoxLayout, QLineEdit,
                               QListWidget, QListWidgetItem, QVBoxLayout, QStyledItemDelegate)
from desk import files11
from desk.editor import tell
from desk.shelf import Stale
from desk.theme import palette
from desk.widgets import ASSETS, btn, label


def valid_name(text, projects):
    name = text.strip()
    if not name or len(name) > 30:
        raise ValueError("专题名称需要 1 至 30 个字。")
    if name in projects:
        raise ValueError("专题名称已使用，请换一个名称。")
    return name


def membership(existing, keys, include):
    if include:
        return list(dict.fromkeys([*existing, *keys]))
    removing = set(keys)
    return [key for key in existing if key not in removing]


def grouped_membership(view, existing, keys, include):
    # Reading through an alias must not migrate preferences on merge or undo.
    # Only an explicit change writes a new membership on the primary.
    if include:
        ids = [view.owner(k) for k in keys if not view.contains(existing,k)]
    else:
        ids = [m for k in keys for m in view.members(k)]
    return membership(existing, ids, include)


def replace_tags(view, existing, key, tags):
    """Apply one explicit edit to a whole group, keeping unrelated tags intact."""
    extra = dict(existing)
    for member in view.members(key):
        extra.pop(member, None)
    if tags:
        extra[view.owner(key)] = tags
    return extra


def choice(parent, text, key, checked=False, tip=""):
    item = QListWidgetItem(text, parent)
    item.setData(Qt.UserRole, key)
    item.setCheckState(Qt.Checked if checked else Qt.Unchecked)
    item.setToolTip(escape(tip or text))


def rows(items):
    return (items.item(i) for i in range(items.count()))


class CheckRow(QStyledItemDelegate):
    def editorEvent(self,event,model,option,index):
        if event.type()==QEvent.MouseButtonRelease and event.button()==Qt.LeftButton:
            checked = index.data(Qt.CheckStateRole)==Qt.Checked.value
            return model.setData(index, Qt.Unchecked if checked else Qt.Checked, Qt.CheckStateRole)
        return super().editorEvent(event,model,option,index)


class Form(QDialog):
    def __init__(self, w, title):
        super().__init__(w)
        self.win, self.shelf = w, w.shelf
        self.view = w.shelf.view
        self.original = {k:w.prefs.get(k,v) for k,v in
                         [("projects",{}), ("starred",[]), ("extra_tags",{})]}
        self.setWindowTitle(title)
        self.col = QVBoxLayout(self)
        self.col.setContentsMargins(22,20,22,18)
        self.col.setSpacing(10)
        self.items = QListWidget()
        self.items.setItemDelegate(CheckRow(self.items))
        self.items.setUniformItemSizes(True)
        self.items.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.items.setTextElideMode(Qt.ElideMiddle)
        self.items.setSelectionMode(QListWidget.NoSelection)
        c = palette(w.dark)
        self.items.setStyleSheet(f"""
            QListWidget {{ border:1px solid {c.border}; border-radius:8px; padding:4px; }}
            QListWidget::item {{ padding:9px 6px; border-radius:5px; }}
            QListWidget::item:hover {{ background:{c.hover}; }}
            QListWidget::indicator {{ width:15px; height:15px; border:1px solid {c.muted}; border-radius:4px; }}
            QListWidget::indicator:checked {{ background:{c.button}; border-color:{c.button};
                image:url("{(ASSETS/'check.svg').as_posix()}"); }}
        """)
        self.apply_button = btn("保存",self.save,"mainAction")
        self.apply_button.setDefault(True)

    def footer(self):
        row = QHBoxLayout()
        self.summary = label("", "meta")
        row.addWidget(self.summary,1)
        row.addWidget(btn("取消",self.reject))
        row.addWidget(self.apply_button)
        self.col.addLayout(row)

    def save(self):
        w = self.win
        try:
            if w.shelf is not self.shelf:
                self.reject()
                return
            if self.view._snapshot != self.shelf.view._snapshot:
                raise Stale
            changes, docs, notice = self.plan()
            for name in changes:
                old = self.original[name]
                if w.prefs.get(name, type(old)()) != old:
                    raise Stale
            for d in docs:
                self.shelf.current(d)
            w.prefs.set_many(changes)
        except Stale:
            tell(self,"资料已更新","原件或分组已变化，未保存。请关闭窗口，刷新后再整理。")
            return
        except (ValueError,sqlite3.Error,OSError) as exc:
            tell(self,"无法保存",str(exc))
            return
        self.accept()
        w.update_tags()
        if getattr(self,"action",None)=="add" and self.project==w.project:
            w.open_project(self.project)
        else:
            w.list_notes(keep=True)
        w.notice(notice)


class Organizer(Form):
    """Select from all nonmembers, the project, or the current search results."""
    def __init__(self, w, action, project=""):
        title = {"add":"加入资料", "remove":"移出资料", "batch":"批量整理"}[action]
        super().__init__(w, title)
        self.resize(660,520)
        self.action, self.project = action, project
        projects = self.original["projects"]
        self.col.addWidget(label((project if action!="batch" else title),"subhead"))
        self.hint = label({
            "add":"从全部资料选择。已在此专题中的资料不会重复列出。",
            "remove":"只移出此专题。原件、历史版本和其他专题均保留。",
            "batch":"从当前结果中勾选资料。每条包括同一主题的全部版本。",
        }[action],"meta")
        self.col.addWidget(self.hint)
        if action=="batch":
            self.batch_controls(projects)
        self.query = QLineEdit()
        self.query.setClearButtonEnabled(True)
        self.query.setPlaceholderText("搜索标题、正文、标签或编号")
        self.query.setAccessibleName("筛选待整理的资料")
        self.col.addWidget(self.query)
        tools = QHBoxLayout()
        self.select_all = btn("全选当前结果",lambda:self.mark(True),"flat")
        tools.addWidget(self.select_all)
        tools.addWidget(btn("清空勾选",lambda:self.mark(False),"flat"))
        tools.addStretch()
        self.total = label("", "meta")
        tools.addWidget(self.total)
        self.col.addLayout(tools)
        self.items.setAccessibleName("勾选资料")
        self.col.addWidget(self.items,1)
        self.empty = label("", "meta")
        self.col.addWidget(self.empty)
        self.footer()
        members = self.view.owners(projects.get(project,[]))
        self.docs = {}
        source = w.matches if action=="batch" else w.shelf.search()
        for doc in source:
            key = self.view.owner(doc.topic_id)
            if action!="batch" and (key in members) != (action=="remove"):
                continue
            self.docs[key] = doc
            detail = f"{self.view.title(doc)}    ·    {doc.date:%Y-%m-%d}    ·    {self.view.number(self.view.latest(key))} 版"
            folder = doc.path.parent.relative_to(w.shelf.root)
            if folder.parts:
                detail += f"    ·    {folder}"
            detail += f"    ·    {key[:8]}"
            choice(self.items,detail,key,tip=detail+"\n"+str(doc.path.relative_to(w.shelf.root)))
        self.query.textChanged.connect(self.search)
        self.items.itemChanged.connect(self.update_count)
        if action=="batch":
            self.controls()
        self.search()
        self.query.setFocus()

    def batch_controls(self, projects):
        self.operation = QComboBox()
        self.operation.setAccessibleName("整理方式")
        for key, text in [("add","加入专题"),("remove","移出专题"),("star","加入收藏"),
                          ("unstar","取消收藏"),("tag","添加本机标签"),("untag","移除本机标签")]:
            if key!="remove" or projects:
                self.operation.addItem(text,key)
        self.target = QComboBox()
        self.target.setAccessibleName("目标专题")
        self.target.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
        for name in projects:
            self.target.addItem(name,name)
        self.target.addItem("＋ 新建专题…",None)
        if self.project in projects:
            self.target.setCurrentIndex(self.target.findData(self.project))
        self.value = QLineEdit()
        self.value.setClearButtonEnabled(True)
        row = QHBoxLayout()
        row.addWidget(self.operation)
        row.addWidget(self.target,1)
        row.addWidget(self.value,1)
        self.col.addLayout(row)
        self.operation.currentIndexChanged.connect(self.controls)
        self.target.currentIndexChanged.connect(self.controls)
        self.value.textChanged.connect(self.update_count)

    def controls(self):
        op = self.operation.currentData()
        self.hint.setText({
            "remove":"只移出所选专题，保留原件、历史版本和其他专题。",
            "untag":"仅移除指定的本机标签，Markdown 原件中的标签会保留。",
            "tag":"为每个主题的全部版本添加本机标签，保留已有标签。",
        }.get(op,"从当前结果中勾选资料。每条包括同一主题的全部版本。"))
        self.target.setVisible(op in ("add","remove"))
        self.target.model().item(self.target.count()-1).setEnabled(op=="add")
        if op=="remove" and self.target.currentData() is None:
            self.target.setCurrentIndex(0)
        creating = op=="add" and self.target.currentData() is None
        self.value.setVisible(creating or op in ("tag","untag"))
        self.value.setPlaceholderText("新专题名称" if creating else "多个标签用逗号分隔")
        self.value.setAccessibleName(self.value.placeholderText())
        self.value.clear()
        self.update_count()

    def search(self):
        q = self.query.text().strip()
        try:
            keys = {self.view.owner(d.topic_id) for d in self.shelf.search(q,extra_tags=self.win.extra_tags)} if q else self.docs
            msg = ("没有匹配的资料，请换个关键词。" if q else
                   "所有资料都已加入此专题。" if self.action=="add" and self.shelf.groups else
                   "暂无可选资料。")
        except (ValueError,sqlite3.Error):
            keys, msg = set(), "请缩短搜索内容。"
        for item in rows(self.items):
            item.setHidden(item.data(Qt.UserRole) not in keys)
        self.empty.setText(msg)
        self.update_count()

    def mark(self,checked):
        with QSignalBlocker(self.items):
            for item in rows(self.items):
                if not checked or not item.isHidden():
                    item.setCheckState(Qt.Checked if checked else Qt.Unchecked)
        self.update_count()

    def update_count(self):
        total = n = hidden = 0
        for item in rows(self.items):
            total += not item.isHidden()
            if item.checkState()==Qt.Checked:
                n += 1
                hidden += item.isHidden()
        self.total.setText(f"当前结果 {total} 条")
        self.select_all.setEnabled(bool(total))
        self.empty.setVisible(not total)
        self.summary.setText(f"已勾选 {n} 条" + (f"（筛选外 {hidden} 条）" if hidden else ""))
        batch = self.action=="batch"
        self.apply_button.setText(self.operation.currentText() if batch else self.windowTitle())
        self.apply_button.setEnabled(n>0 and (not batch or self.value.isHidden() or bool(self.value.text().strip())))

    def plan(self):
        op = self.operation.currentData() if self.action=="batch" else self.action
        keys = [i.data(Qt.UserRole) for i in rows(self.items) if i.checkState()==Qt.Checked]
        if not keys:
            raise ValueError("请先勾选资料。")
        if op in ("add","remove"):
            projects = dict(self.original["projects"])
            target = self.target.currentData() if self.action=="batch" else self.project
            if target is None:
                target = valid_name(self.value.text(),projects)
            projects[target] = grouped_membership(self.view,projects.get(target,[]),keys,op=="add")
            changes = {"projects":projects}
        elif op in ("star","unstar"):
            changes = {"starred":grouped_membership(self.view,self.original["starred"],keys,op=="star")}
        else:
            tags = files11._tags(self.value.text())
            if not tags:
                raise ValueError("请填写本机标签。")
            extra = dict(self.original["extra_tags"])
            for k in (keys if op=="tag" else [m for key in keys for m in self.view.members(key)]):
                labels = files11._tags(membership(extra.get(k,[]),tags,op=="tag"))
                if labels:
                    extra[k] = labels
                else:
                    extra.pop(k,None)
            changes = {"extra_tags":extra}
        different = any(value!=self.original[k] for k,value in changes.items())
        message = f"{self.apply_button.text()}完成 · 已处理 {len(keys)} 条资料" if different else "所选资料无需更改"
        return changes,[self.docs[k] for k in keys],message


class RecordForm(Form):
    def __init__(self,w,doc):
        super().__init__(w,"整理资料")
        self.doc = doc
        self.resize(520,470)
        title = label(self.view.title(doc),"subhead")
        title.setWordWrap(True)
        title.setMaximumHeight(66)
        title.setToolTip(escape(doc.title))
        self.col.addWidget(title)
        self.col.addWidget(label("按主题整理全部版本，只更新本机设置。","meta"))
        self.favorite = QCheckBox("收藏这条资料")
        self.favorite.setChecked(self.view.contains(self.original["starred"],doc.topic_id))
        self.col.addWidget(self.favorite)
        self.col.addWidget(label("所属专题 · 可多选"))
        self.items.setAccessibleName("所属专题")
        for name,ids in self.original["projects"].items():
            choice(self.items,name,name,self.view.contains(ids,doc.topic_id))
        self.col.addWidget(self.items,1)
        self.items.setVisible(bool(self.items.count()))
        self.new_name = QLineEdit()
        self.new_name.setPlaceholderText("输入新专题名称，保存时创建并加入")
        self.new_name.setAccessibleName("新专题名称")
        self.col.addWidget(self.new_name)
        self.tags = QLineEdit()
        self.before = "，".join(self.view.labels(self.original["extra_tags"],doc.topic_id))
        self.tags.setText(self.before)
        self.tags.setPlaceholderText("多个标签用逗号分隔")
        self.tags.setAccessibleName("本机标签")
        self.col.addWidget(label("本机标签 · 留空清除，原件标签保留"))
        self.col.addWidget(self.tags)
        self.footer()
        self.summary.setText("勾选加入，取消勾选移出" if self.items.count() else "可在上方创建首个专题")

    def plan(self):
        key = self.view.owner(self.doc.topic_id)
        projects = dict(self.original["projects"])
        for item in rows(self.items):
            name = item.data(Qt.UserRole)
            selected = item.checkState()==Qt.Checked
            if selected != self.view.contains(projects[name],key):
                projects[name] = grouped_membership(self.view,projects[name],[key],selected)
        if self.new_name.text().strip():
            projects[valid_name(self.new_name.text(),projects)] = [key]
        extra = self.original["extra_tags"]
        if self.tags.text()!=self.before:
            extra = replace_tags(self.view, extra, key, files11._tags(self.tags.text()))
        stars = grouped_membership(self.view,self.original["starred"],[key],self.favorite.isChecked())
        return {"projects":projects,"extra_tags":extra,"starred":stars},[self.doc],"资料整理已保存"
