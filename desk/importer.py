"""Explicit, preview-first import into the active library. No background clipboard access."""
from html import escape
from pathlib import Path
import sqlite3

from PySide6.QtCore import Qt, QTimer, QSignalBlocker
from PySide6.QtWidgets import (QApplication, QComboBox, QDialog, QFileDialog, QPlainTextEdit,
                               QPushButton, QSizePolicy, QSplitter, QVBoxLayout, QLineEdit, QListWidget)

from check_context import Refused
from desk import portable, transfer, merging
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


class TargetPicker(QDialog):
    """Only an explicit selection can join an unrelated title to an existing series."""
    def __init__(self, owner):
        super().__init__(owner)
        from library import normalize
        self.setWindowTitle("选择已有记录")
        self.resize(620,440)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(20,20,20,20)
        layout.setSpacing(12)
        layout.addWidget(label("选择要继续归档的主记录","heading"))
        help_text = label("原主题标题保持不变，导入标题用作版本说明。仅列出版本正常的标准外部记录。绑定原 ChatGPT 链接的资料请用 Codex 更新。","meta")
        help_text.setWordWrap(True)
        layout.addWidget(help_text)
        self.search = QLineEdit()
        self.search.setPlaceholderText("搜索主标题、平台、主记录或最新版编号")
        layout.addWidget(self.search)
        self.results = QListWidget()
        layout.addWidget(self.results,1)
        bar,row = box(True,space=8)
        self.count = label("","meta")
        row.addWidget(self.count,1)
        row.addWidget(btn("取消",self.reject))
        self.choose = btn("选用此记录",self.accept,"mainAction")
        row.addWidget(self.choose)
        layout.addWidget(bar)
        shelf = owner.shelf
        view = shelf.view
        self.candidates = sorted((chain[-1] for chain in shelf.groups.values()
                                  if portable.eligible(shelf,chain[-1],view)),
                                 key=lambda d:view.latest(d.topic_id).date,reverse=True)
        for doc in self.candidates:
            latest = view.latest(doc.topic_id)
            self.results.addItem(f"{doc.title}   ·   V{view.number(latest)}   ·   {doc.source or '来源未知'}   ·   {doc.record_id[:8]}")
            item = self.results.item(self.results.count()-1)
            item.setToolTip(escape(item.text()+" · 最新版 "+latest.record_id[:8]))
            item.setData(Qt.UserRole,normalize(" ".join((doc.title,doc.source,doc.record_id,latest.record_id))))
        def filter_items(text):
            words = normalize(text).split()
            self.results.setCurrentRow(-1)
            count = 0
            for i in range(self.results.count()):
                item = self.results.item(i)
                fields = item.data(Qt.UserRole)
                shown = all(term in fields for term in words)
                item.setHidden(not shown)
                count += shown
            self.count.setText(f"{count} 条可选" if count else "没有匹配的主记录")
            self.choose.setEnabled(False)
        self.search.textChanged.connect(filter_items)
        self.results.currentRowChanged.connect(lambda i:self.choose.setEnabled(i>=0))
        self.results.itemDoubleClicked.connect(lambda _:self.accept())
        for b in self.findChildren(QPushButton):
            b.setAutoDefault(False)
        filter_items("")
        self.search.setFocus()

    def selected(self):
        i = self.results.currentRow()
        if i >= 0 and not self.results.item(i).isHidden():
            return self.candidates[i]


class Importer(QDialog):
    def __init__(self, win, *, target=None):
        super().__init__(win)
        self.win = win
        self.initial_target = target
        self.explicit = None
        self.target_stamps = {}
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
        self.decision_title = label("发现同名资料","category")
        choices.addWidget(self.decision_title)
        self.relation = QComboBox()
        self.relation.setPlaceholderText("请选择保存方式…")
        self.relation.setMinimumWidth(220)
        self.relation.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
        self.relation.currentIndexChanged.connect(self.choose_relation)
        choices.addWidget(self.relation,1)
        self.continue_button=btn("续存此主题",lambda:self.relation.setCurrentIndex(1))
        choices.addWidget(self.continue_button)
        self.compare=btn("查看差异",self.diff)
        choices.addWidget(self.compare)
        self.independent=btn("另存为独立主题",lambda:self.relation.setCurrentIndex(0))
        choices.addWidget(self.independent)
        self.info = label("", "meta")
        self.info.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        row.addWidget(self.info, 1)
        self.pick_button=btn("选择已有记录…",self.pick_target)
        row.addWidget(self.pick_button)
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

    def pick_target(self):
        if not self.draft or not self.draft.structured or self.timer.isActive() or self.copies:
            return
        try:
            picker = TargetPicker(self)
            if picker.exec() and (doc:=picker.selected()):
                self.bind_target(doc)
            picker.deleteLater()
        except (*ERRORS, Stale):
            tell(self,"请核对资料库","无法选择已有记录，请关闭预览、刷新后重试。")

    def bind_target(self,doc):
        self.explicit = doc
        self.target_stamps.clear()
        self.parent_choice = (doc.record_id,doc.digest)
        self.render()

    def diff(self):
        import difflib
        doc=self.relation.currentData()
        if not doc and self.relation.count()==2:
            doc=self.relation.itemData(1)
        if not doc or not self.draft:
            tell(self,"选择对比版本","请先选择要续存的记录。")
            return
        try:
            view = self.shelf.view
            old=self.shelf.current(view.latest(doc.topic_id))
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
            lines=difflib.unified_diff(old.body.splitlines(),self.draft.body.splitlines(),fromfile=f"V{view.number(old)}",tofile="本次导入",lineterm="")
            text.setPlainText("\n".join(lines) or "正文一致，请核对标签和来源。")
        layout.addWidget(btn("返回预览",dialog.accept))
        dialog.exec()
        dialog.deleteLater()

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
        self.explicit = None
        self.target_stamps.clear()
        self.parent_choice = None
        self.raw.setPlainText(text)
        if self.initial_target is not None:
            target,self.initial_target = self.initial_target,None
            self.bind_target(target)
        else:
            self.render()
        if self.draft and not self.raw_frame.isHidden():
            self.toggle_raw()

    def modified(self):
        self.confirm.setEnabled(False)
        self.pick_button.setEnabled(False)
        self.timer.start(230)

    def choose_relation(self, *_):
        d = self.relation.currentData()
        self.parent_choice = (d.record_id, d.digest) if d else None
        self.describe_target()
        self.action()
        self.confirm.setEnabled(bool(self.draft) and self.relation.currentIndex()>=0 and not self.timer.isActive())

    def describe_target(self):
        doc = self.relation.currentData()
        if not self.draft:
            return
        if doc:
            detail = "主标题将保留。请确认新内容是完整新版，历史原件会保留。"
            if doc.source != self.draft.source:
                detail = f"来源变化（{doc.source or '未知'} → {self.draft.source or '未知'}），请核实目标与完整内容。"
            self.state.setText(f"继续归档至《{doc.title}》 · {doc.record_id[:8]}\n{detail}")
        else:
            self.state.setText(self.default_status)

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
        self.pick_button.hide()
        self.action()
        self.info.setText("确认前不会写入文件")
        text = self.raw.toPlainText()
        if not text.strip():
            self.parent_choice = None
            self.state.setText("支持 AI Record v1 和普通笔记。每次导入一份 UTF-8 文件，最大 2 MiB。")
            self.preview.setPlainText("")
            return
        try:
            d = transfer.parse_import(text, self.fallback)
            selected = self.explicit
            if not selected and self.parent_choice:
                previous = self.shelf.docs.get(self.parent_choice[0])
                if previous and previous.digest==self.parent_choice[1] and previous.title==d.title:
                    selected = previous
            matches = portable.duplicates(self.shelf,d,target=selected)
            self.copies, parents = matches.copies, matches.parents
            if self.copies:
                status = "这份内容已在资料库中。可以直接打开，无需重复保存。"
                if self.explicit and self.shelf.view.owner(self.copies[0].topic_id)!=self.explicit.topic_id:
                    status = "此内容已存在于其他主题。未写入所选主题，打开原记录核对。"
            else:
                if d.structured and merging.PROTECTED.match(d.source.strip()):
                    raise ValueError("副本含原 ChatGPT 链接。请在文件头把 source 改成平台名称，原链接主题请在 Codex 中更新。")
                status = "标准记录  ·  "+d.kind+"  ·  外部导入，原对话未核验。" if d.structured else ""
                status += d.notice
                if d.structured:
                    self.pick_button.show()
                    self.pick_button.setEnabled(True)
                if self.explicit:
                    if not d.structured:
                        raise ValueError("继续归档需要标准记录。请恢复有效格式或取消导入。")
                    parents = [portable.check_target(self.shelf,self.explicit,
                                                       self.target_stamps.get(self.explicit.record_id))]
                if parents:
                    view = self.shelf.view
                    heading = "已选目标" if self.explicit else "可能是同一讨论" if matches.hints else "发现同名资料"
                    with QSignalBlocker(self.relation):
                        self.relation.addItem("另存为独立主题", None)
                        self.relation.setCurrentIndex(-1)
                        for p in parents:
                            stamp = portable.target_stamp(self.shelf,p,view)
                            self.target_stamps.setdefault(p.record_id,stamp)
                            n = view.number(view.latest(p.topic_id))
                            caption = f"V{n} → V{n+1}   ·   {p.record_id[:8]}   ·   {p.title}"
                            self.relation.addItem(caption,p)
                            self.relation.setItemData(self.relation.count()-1,escape(caption),Qt.ToolTipRole)
                            if self.parent_choice == (p.record_id, p.digest):
                                self.relation.setCurrentIndex(self.relation.count()-1)
                    single = len(parents)==1 and not self.explicit
                    self.continue_button.setVisible(single)
                    self.independent.setVisible(single)
                    self.relation.setVisible(not single)
                    self.decision_title.setText(heading)
                    self.decision_title.setToolTip(escape(self.relation.itemText(1)) if single else "")
                    if single:
                        status = "候选主题   "+self.relation.itemText(1)+"\n"+status
                    self.decision.show()
                    if matches.hints:
                        status += "  对话标记仅供参考，请核对来源、目标和差异。"
                    status += "  续存保留历史，另存会创建独立主题。"
                elif matches.same_title or matches.hints:
                    status += "  找到相似资料，但无法直接续存，请先核对原件。"
                if self.parent_choice and self.relation.currentData() is None:
                    status += "  原关联已失效，请确认是否另存为独立主题。"
                    self.parent_choice = None
            self.state.setText(status)
            self.default_status = status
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
            self.describe_target()
            self.action()
            self.confirm.setEnabled(not parents or bool(self.copies) or self.relation.currentIndex()>=0)
        except (*ERRORS,Stale) as exc:
            if self.raw_frame.isHidden():
                self.toggle_raw()
            self.state.setText(str(exc) or "请核对文件和版本，关闭预览并刷新资料库。")
            self.preview.setPlainText("请修改左侧的内容后再导入。")

    def save(self):
        if self.timer.isActive() or not self.draft or not self.confirm.isEnabled():
            return
        try:
            if self.win.demo or self.win.shelf is not self.shelf:
                tell(self,"已停止导入","资料库已切换，请重新预览。")
                self.reject()
                return
            self.reindexed = True
            if self.copies:
                self.shelf.refresh()
                if self.copies[0].record_id not in self.shelf.docs:
                    raise Stale
                self.saved = self.shelf.current(self.copies[0])
            else:
                target = self.relation.currentData()
                self.saved = portable.save(self.shelf, self.draft, target,
                                           expected=self.target_stamps.get(target.record_id) if target else None)
        except (*ERRORS, Stale) as exc:
            self.render()
            tell(self, "请核对导入结果", str(exc) or "文件已变化，请刷新后重试。")
            return
        self.accept()
