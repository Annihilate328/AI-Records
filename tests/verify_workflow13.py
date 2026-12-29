"""Opt-in Windows acceptance check across installed Codex skills and the Qt app.

Run with .venv/Scripts/python.exe -I -B -X utf8 tests/verify_workflow13.py.
No existing conversation or knowledge library is needed.
"""
import os
from pathlib import Path
import subprocess
import sys
import tempfile

PROJECT = Path(__file__).resolve().parents[1]


def archive_flow():
    os.environ["DISCUSSION_TEST_INSTALLED"] = "1"
    sys.path.insert(0, str(PROJECT / "tests"))
    from test_v13 import Continuation, fixture
    from associations import list_links
    from check_context import inspect_session
    from server import handler

    home = Path(os.environ.get("CODEX_HOME") or Path.home() / ".codex")
    assert fixture.SCRIPTS == home / "skills/save-discussion/scripts"
    case = Continuation()
    case.setUp()
    try:
        f = case.f
        a = f.thread, f.file
        assert case.first["version"] == 1
        draft = case.draft(case.command(), "每轮专注 25 分钟，再复盘。")
        draft["materials"][0] = "专注时长 25 分钟"
        second = f.archive(draft)
        assert second["version"] == 2 and second["incremental"]
        assert case.prep(case.command(discussion=""))["operation"] == "无变化"

        key = case.another("追加 每日复习计划")
        b = f.thread, f.file
        assert not case.prep(key)["markdown"]
        draft = case.draft(key, "周末复盘已完成。")
        draft.update(kind="讨论", steps=[], materials=[], pending=[],
                     history=[dict(stage="已采纳", detail="下周做一次回忆测试。")])
        third = f.archive(draft)
        assert third["version"] == 3 and third["parent_id"] == second["record_id"]
        f.thread, f.file = a
        key = case.command()
        ready = case.prep(key)
        assert ready["since_record"] == second["record_id"]
        assert ready["parent"]["version"] == 3 and ready["prior_user_messages"] == 1

        def snapshots(root):
            return {p.relative_to(root): p.read_bytes() for p in root.glob("????-??/*.md")}

        original = snapshots(f.root)
        assert len(original) == 3
        # Only the parent can provide the disposable, generated test library.
        qt = PROJECT / "build/runtime/Scripts/python.exe"
        subprocess.run([str(qt), "-I", "-B", "-X", "utf8", __file__, "--qt"],
                       input=f"{f.root}\n{third['record_id']}\n{second['conversation']}\n",
                       encoding="utf8", check=True, timeout=45)
        restored = f.root.parent / "restored"
        assert snapshots(f.root) == original == snapshots(restored)
        marker = Path(".discussion-links") / f"removed-{second['record_id']}.md"
        assert (f.root / marker).read_bytes() == (restored / marker).read_bytes()
        case.root = f.root = restored
        assert case.prep(key)["operation"] == "新建"
        assert len(list_links(restored, case.key)) == 1
        f.thread, f.file = b
        assert case.prep(case.command())["parent"]["version"] == 3
        f.thread, f.file = a
        again = case.command("续存 《专注阅读 · 每日复习计划》")
        fourth = f.archive(case.draft(again, "按计划更新 25 分钟练习，周末复盘并自测。"))
        assert fourth["version"] == 4 and len(list_links(restored, case.key)) == 2
        case.turn("$find-discussion 版本 " + case.key)
        key = inspect_session(f.home, f.thread, action="find").key
        result = handler("list_versions", {"activation": key}, restored, f.home)
        assert result.structuredContent["total"] == 4
        assert result.structuredContent["latest_id"] == fourth["record_id"]
        print("PASS   已安装 Skill、跨对话续存、桌面关联、备份恢复和版本回读")
    finally:
        case.doCleanups()


def desktop_flow():
    sys.path[:0] = [str(PROJECT), str(PROJECT / "skills/save-discussion/scripts")]
    from unittest.mock import patch
    from zipfile import ZipFile
    from PySide6.QtCore import QThreadPool, Qt
    from PySide6.QtWidgets import QApplication
    from desk.window import Window, Preferences
    from desk.link_dialog import LinkDialog
    from desk import exports

    root = Path(input()).resolve(strict=True)
    latest, marker = input(), input()
    assert root.parent.parent == Path(tempfile.gettempdir()).resolve()
    assert root.parent.name.startswith("归档 v01 ") and root.name == "测试资料库"
    app = QApplication([])
    app.setStyle("Fusion")
    w = Window(root, Preferences())
    w.setAttribute(Qt.WA_DontShowOnScreen)
    w.show()
    assert len(w.shelf.docs) == 3 and not w.shelf.broken and len(w.shelf.groups) == 1
    w.locate(w.shelf.docs[latest])
    app.processEvents()
    pane = w.pane
    assert pane.doc.version == 3 and "周末复盘" in pane.view.toPlainText()
    pane.tabs.setCurrentIndex(1)
    assert "回忆测试" in pane.view.toPlainText()
    pane.tabs.setCurrentIndex(2)
    pane.a.setCurrentIndex(0)
    pane.compare()
    assert all(x in pane.view.toPlainText() for x in ("V1 → V3", "30 分钟", "25 分钟"))
    pane.show_links(pane.doc.topic_id)
    dialog = w.findChild(LinkDialog)

    def settle():
        for _ in range(5):
            if dialog.request is None:
                return
            assert QThreadPool.globalInstance().waitForDone(3000)
            app.processEvents()
        raise AssertionError("Link dialog did not finish")

    settle()
    assert dialog.items.count() == 2
    dialog.items.setCurrentRow(next(i for i in range(2) if marker in dialog.items.item(i).text()))
    with patch("desk.link_dialog.tell", return_value=False):
        dialog.remove.click()
    assert dialog.items.count() == 2
    with patch("desk.link_dialog.tell", return_value=True):
        dialog.remove.click()
    settle()
    assert dialog.items.count() == 1 and marker not in dialog.items.item(0).text()
    dialog.close()
    copy = root.parent / "copy.md"
    exports.export(w.shelf, pane.doc, copy, standard=True)
    standard = copy.read_text("utf8")
    assert not any(key in standard for key in ("source_thread:", "source_checkpoint:", "record_id:"))
    backup = root.parent / "notes.zip"
    exports.backup(w.shelf, backup)
    with ZipFile(backup) as archive:
        assert len(archive.namelist()) == 4 and archive.testzip() is None
        archive.extractall(root.parent / "restored")
    w.close()


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("Run without -O so all assertions are checked.")
    if sys.argv[1:] == ["--qt"]:
        desktop_flow()
    elif len(sys.argv) == 1:
        archive_flow()
    else:
        raise SystemExit("No arguments expected.")
