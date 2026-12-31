"""Explicit, version-aware commands for a library row."""
from PySide6.QtCore import QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import QInputDialog, QMenu

from check_context import Refused
from desk import comparison, files11, reading, conversation, organize, trash_ui
from desk.link_dialog import can_manage_links
from desk.shelf import Stale, local
from desk.widgets import icon


def conclusion(doc):
    """Extract a named summary, ignoring headings embedded in quotes, code or examples."""
    parts = []
    for section in comparison.sections(doc.body):
        if section.title not in reading.SUMMARIES:
            continue
        level = section.path[-1][0]
        if level <= 2 or (level == 3 and len(section.path)>1
                          and section.path[-2][1].startswith("追加讨论 · V")):
            parts.append(doc.body[section.start:section.end].strip())
    summary = "\n\n".join(parts)
    if summary and doc.coverage == "partial":
        summary = "仅部分对话可核对。\n\n"+summary
    elif summary and doc.coverage == "unknown" and (doc.portable or not local(doc)):
        summary = "外部资料，原对话未核验。\n\n"+summary
    return summary


def copy_summary(w, latest):
    text = conclusion(w.shelf.current(latest))
    if text:
        w.copy(text)
    else:
        w.notice("最新版中未找到明确的结论章节，剪贴板未更改。")


def copy_section(w, doc):
    sections = comparison.sections(doc.body)
    if not sections:
        w.notice("当前版本没有可复制的章节。")
        return
    choices = [f"{i+1:02}    {s.label[:60]}" for i, s in enumerate(sections)]
    version = conversation.marker(w.shelf.view, doc)
    name, ok = QInputDialog.getItem(w, "复制指定章节", f"{version}  ·  选择章节", choices, 0, False)
    if ok and name in choices:
        if w.pane.doc is not doc:
            raise Stale
        w.shelf.current(doc)
        section = sections[choices.index(name)]
        w.copy(doc.body[section.start:section.end].strip())


def folder(w, doc):
    if not QDesktopServices.openUrl(QUrl.fromLocalFile(str(doc.path.parent))):
        w.notice("未能打开所在文件夹。")


def manage_tags(w, doc):
    view = w.shelf.view
    original = w.prefs.get("extra_tags", {})
    current = view.labels(original, doc.topic_id)
    value, ok = QInputDialog.getText(w, "管理标签",
        "本机附加标签适用于这个主题的所有版本。用逗号分隔，留空可清除。\n"
        "原件中的标签会保留，附加标签仅保存在本机设置中。", text="，".join(current))
    if not ok:
        return
    tags = files11._tags(value)
    if current == tags:
        return
    if w.pane.doc is not doc or w.shelf.view is not view or w.prefs.get("extra_tags", {}) != original:
        w.notice("资料或标签已变化，请刷新后再整理。")
        return
    w.shelf.current(doc)
    updated = organize.replace_tags(view, original, doc.topic_id, tags)
    w.prefs.set("extra_tags", updated)
    w.update_tags()
    w.list_notes(keep=True)
    w.notice("本机标签已更新，原件未改动。")


def guarded(w, doc, slot):
    """Keep a menu action bound to the record shown when it was opened."""
    if isinstance(slot, list):
        return [(item[0], guarded(w, doc, item[1])) if item else None for item in slot]
    shelf = w.shelf

    def invoke():
        try:
            if w.shelf is not shelf or w.pane.doc is not doc:
                raise Stale
            shelf.current(doc)
            slot()
        except Stale:
            w.notice("原件已变化，请刷新后再操作。")
        except (ValueError, OSError, Refused, RecursionError, OverflowError) as exc:
            w.notice(str(exc) or "无法完成操作，请检查文件。")

    return invoke


def project_entries(w, doc):
    entries = [("新建专题并加入…", w.add_project)]
    for name, ids in w.projects().items():
        member = w.shelf.view.contains(ids, doc.topic_id)
        entries.append((("从专题移除    " if member else "加入    ")+name,
                        lambda key=name, add=not member: w.project_toggle(key, doc, add)))
    return entries


def merge_entries(w, doc):
    if w.demo:
        return []
    entries = []
    if w.pane.can_collect():
        entries.append(("合并记录…", lambda: conversation.join(w, doc)))
    if w.shelf.view.linked(doc.topic_id):
        entries.append(("管理合并…", lambda: conversation.join(w, doc, True)))
    return entries


def note_menu(w):
    menu = QMenu(w.notes)
    pane, shelf = w.pane, w.shelf
    doc = pane.doc
    if not doc:
        return menu
    chain = pane.chain()
    latest = shelf.view.latest(doc.topic_id)
    valid = doc.topic_id not in shelf.broken

    def add(parent, text, symbol, slot, enabled=True):
        action = parent.addAction(icon(symbol, w.dark), text.replace("&", "&&"))
        action.setEnabled(enabled)

        action.triggered.connect(guarded(w, doc, slot))
        return action

    if doc.scope in ("本地笔记","外部导入") and not w.demo:
        add(menu, "复制 AI 继续讨论提示词", "chat", lambda: conversation.copy_ai(w,doc))
        if pane.can_collect():
            add(menu, "继续归档", "add", lambda: conversation.arm(w, doc))
        if can_manage_links(w,doc) and not shelf.view.linked(doc.topic_id):
            add(menu, "复制 Codex 继续讨论指令", "chat", pane.copy_continuation)
    else:
        add(menu, "复制继续讨论指令", "chat", pane.copy_continuation, can_manage_links(w, doc))
    add(menu, "复制最新结论", "done", lambda: copy_summary(w, latest), valid)
    add(menu, "复制完整 Markdown", "copy", lambda: w.copy(doc.markdown))
    add(menu, "复制指定章节…", "book", lambda: copy_section(w, doc))
    menu.addSeparator()
    add(menu, "打开所在位置", "folder", lambda: folder(w, doc))
    versions = menu.addMenu(icon("time", w.dark), "历史版本")
    versions.menuAction().setVisible(len(chain)>1)
    for d in reversed(chain):
        title = conversation.marker(shelf.view,d)+f"    {d.date:%Y.%m.%d}" + ("    最新" if d is latest else "")
        entry = add(versions, title, "note", lambda item=d: w.show_doc(item))
        entry.setCheckable(True)
        entry.setChecked(d.record_id == doc.record_id)
    add(menu, "对话关联", "chat", lambda: pane.show_links(doc.topic_id), can_manage_links(w, doc))
    add(menu, "导出标准副本  ·  AI Record v1", "import", lambda: w.export(True), doc.portable or not local(doc))
    if local(doc) and not doc.portable:
        add(menu, "导出正文为 Markdown", "import", w.export)
    menu.addSeparator()
    for label, callback in merge_entries(w, doc):
        add(menu, label, "folder", callback)
    add(menu, "整理资料…", "tag", w.edit_record)
    if w.project:
        add(menu, "移出当前专题", "folder", lambda key=w.project: w.project_toggle(key,doc,False))
    projects = menu.addMenu(icon("folder", w.dark), "加入专题")
    for i, (label, callback) in enumerate(project_entries(w, doc)):
        add(projects, label, "folder" if i else "add", callback)
    add(menu, "管理标签…", "tag", lambda: manage_tags(w, doc))
    if not w.demo:
        menu.addSeparator()
        for label, callback in trash_ui.entries(w, doc):
            add(menu, label, "folder", callback)
        add(menu, "批量删除…", "folder", lambda: trash_ui.batch(w))
    return menu
