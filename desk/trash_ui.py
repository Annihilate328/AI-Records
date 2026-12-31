"""Explicit desktop actions for recyclable Markdown batches."""
from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QDialog, QVBoxLayout, QHBoxLayout, QPushButton,
                               QListWidget, QListWidgetItem, QPlainTextEdit)
from check_context import Refused
from desk import trash
from desk.editor import tell
from desk.theme import palette
from desk.shelf import Stale
from desk.widgets import label

ERRORS = (OSError, ValueError, Refused, Stale, KeyError, TypeError, RecursionError, OverflowError)


def summary(rows):
    return f"{len({r['topic'] for r in rows})} 个主题 · {len(rows)} 份文件"


def changed(w, message):
    w.refresh(True)
    w.notice(message)


def remove(w, docs):
    if w.demo or not docs:
        return False
    shelf = w.shelf
    groups = {}
    for d in docs:
        groups.setdefault(d.topic_id, []).append(d)
    lines = []
    for chain in groups.values():
        first, last = chain[0], chain[-1]
        scope = f"V{first.version}" + (f" 至 V{last.version}" if len(chain)>1 else "")
        lines.append(f"{first.title}  ·  {scope}  ·  {first.path.relative_to(shelf.root)}")
    detail = f"将移走 {len(groups)} 个主题中的 {len(docs)} 份文件，可从回收站整批恢复。"
    if any(d.version > 1 for d in docs):
        detail += "\n为保持版本连续，所选版本之后的所有版本也会一并移走。"
    if not tell(w, "移入回收站？", detail+"\n\n"+"\n".join(lines[:8])+
                ("\n其余见批量选择列表" if len(lines)>8 else ""), True):
        return False
    if w.shelf is not shelf:
        return False
    try:
        trash.recycle(shelf.root, docs)
    except ERRORS as exc:
        w.refresh(True)
        tell(w, "请核对文件", str(exc) or "操作未完成，请检查回收站。")
        return False
    changed(w, f"已移入回收站 · {len(docs)} 份文件，可在侧栏底部的回收站中恢复")
    return True


def entries(w, doc):
    if w.demo or doc.topic_id in w.shelf.broken or doc.record_id not in w.shelf.docs:
        return []
    if w.shelf.view.linked(doc.topic_id):
        return [("移入回收站前须先撤销合并…", lambda: tell(w, "保留合并资料", "从更多操作选择「管理合并…」，撤销关联后再移走原主题。"))]
    chain = tuple(w.shelf.groups[doc.topic_id])
    if doc.digest != w.shelf.docs[doc.record_id].digest:
        return []
    result = []
    if doc.version > 1:
        label = (f"仅移走最新版 V{doc.version}…" if doc.record_id == chain[-1].record_id else
                 f"移走 V{doc.version} 至 V{chain[-1].version}…")
        result.append((label, lambda: remove(w, chain[doc.version-1:])))
    result.append(("整个主题移入回收站…" if len(chain)>1 else "移入回收站…",
                   lambda: remove(w, chain)))
    return result


def panel(w, title, subtitle):
    dialog = QDialog(w)
    dialog.setWindowTitle(title)
    dialog.resize(680, 480)
    layout = QVBoxLayout(dialog)
    layout.setContentsMargins(20, 20, 20, 20)
    layout.setSpacing(12)
    prompt = label(subtitle)
    prompt.setWordWrap(True)
    layout.addWidget(prompt)
    items = QListWidget()
    colors = palette(w.dark)
    items.setStyleSheet(f"""
        QListWidget {{ border:1px solid {colors.border}; border-radius:8px; padding:4px; }}
        QListWidget::item {{ padding:10px 8px; border-radius:5px; }}
        QListWidget::item:selected {{ background:{colors.active}; color:{colors.ink}; }}
    """)
    items.setTextElideMode(Qt.ElideMiddle)
    items.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
    layout.addWidget(items, 2)
    buttons = QHBoxLayout()
    layout.addLayout(buttons)
    close = QPushButton("关闭")
    close.clicked.connect(dialog.reject)
    buttons.addStretch()
    buttons.addWidget(close)
    close.setDefault(True)
    return dialog, items, buttons


def batch(w):
    if w.demo:
        return
    if w.shelf.view.issues:
        tell(w, "无法批量删除", "请先核对合并清单，未移入回收站。")
        return
    groups = [tuple(w.shelf.groups[d.topic_id]) for d in w.matches
              if d.topic_id not in w.shelf.broken and not w.shelf.view.linked(d.topic_id)]
    prompt = "勾选要移入回收站的主题，包含各自的全部版本。"
    excluded = len(w.matches) - len(groups)
    if excluded:
        prompt += f"已排除 {excluded} 个已合并、已关联或版本异常的主题，请先撤销关联或核对版本。"
    dialog, items, buttons = panel(w, "批量删除", prompt)
    for chain in groups:
        d = chain[-1]
        item = QListWidgetItem(f"{d.title}  ·  {len(chain)} 版  ·  {d.path.relative_to(w.shelf.root)}", items)
        item.setToolTip(item.text())
        item.setCheckState(Qt.Unchecked)
    action = QPushButton()
    action.setObjectName("mainAction")
    buttons.insertWidget(0, action)

    def selected():
        return [d for i, chain in enumerate(groups) if items.item(i).checkState()==Qt.Checked for d in chain]

    def update():
        docs = selected()
        action.setEnabled(bool(docs))
        action.setText(f"移入回收站（{len(docs)} 份文件）…")

    items.itemChanged.connect(update)
    action.clicked.connect(lambda: dialog.accept() if remove(w, selected()) else None)
    update()
    dialog.exec()
    dialog.deleteLater()


def forget_purged(w, rows):
    absent = {r["topic"] for r in rows} - w.shelf.groups.keys()
    records = {r["record"] for r in rows} - w.shelf.docs.keys()
    prefs = w.prefs
    prefs.set("recent", {k:v for k,v in prefs.get("recent", {}).items() if k not in records})
    if absent:
        prefs.set("starred", [t for t in prefs.get("starred", []) if t not in absent])
        prefs.set("projects", {k:[t for t in ids if t not in absent] for k,ids in w.projects().items()})
        prefs.set("extra_tags", {k:v for k,v in prefs.get("extra_tags", {}).items() if k not in absent})
        w.update_tags()


def manage(w):
    if w.demo:
        return
    root = w.shelf.root
    dialog, items, buttons = panel(w, "回收站", "按删除批次管理。恢复到原位置，遇到同名文件时停止。")
    preview = QPlainTextEdit()
    preview.setReadOnly(True)
    dialog.layout().insertWidget(2, preview, 1)
    restore, purge = QPushButton("恢复到原位置…"), QPushButton("彻底删除…")
    restore.setObjectName("mainAction")
    buttons.insertWidget(0, restore)
    buttons.insertWidget(1, purge)
    data = []

    def show(i):
        entry = data[i][1] if i >= 0 else None
        for button in (restore, purge):
            button.setEnabled(bool(entry))
        preview.setPlainText("\n".join(f"V{r['version']}  ·  {r['path']}" for r in entry["files"])
                             if entry else "请选择有效批次。异常批次已保留，请核对 .ar-trash 目录。")

    def reload():
        items.clear()
        data.clear()
        try:
            for key in trash.batches(root):
                try:
                    entry = trash.read_batch(root, key)
                except ERRORS:
                    entry = None
                data.append((key, entry))
        except ERRORS as exc:
            tell(dialog, "无法读取回收站", str(exc))
        data.sort(key=lambda pair: pair[1]["time"] if pair[1] else "", reverse=True)
        for key, entry in data:
            items.addItem(f"{entry['time'].replace('T',' ')}   {summary(entry['files'])}   {entry['files'][0]['title']}"
                          if entry else "异常批次 · "+key)
        items.setCurrentRow(0)
        show(items.currentRow())
        if not data:
            preview.setPlainText("回收站为空")

    def apply(permanent):
        key, entry = data[items.currentRow()]
        detail = summary(entry["files"])+"\n"+entry["files"][0]["title"]
        if not tell(dialog, "彻底删除？" if permanent else "恢复这批资料？",
                    detail+("\n整批文件将永久删除，无法撤销。" if permanent else "\n整批文件将恢复到原位置。"), True):
            return
        try:
            trash.finish(root, key, entry, permanent)
            if permanent:
                forget_purged(w, entry["files"])
            changed(w, "已彻底删除" if permanent else "已恢复到原位置")
        except ERRORS as exc:
            w.refresh(True)
            tell(dialog, "操作未完成，请核对回收站", str(exc))
        reload()

    items.currentRowChanged.connect(show)
    restore.clicked.connect(lambda: apply(False))
    purge.clicked.connect(lambda: apply(True))
    reload()
    dialog.exec()
    dialog.deleteLater()
