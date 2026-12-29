"""Windows entry point for the local Markdown library."""
from pathlib import Path
import argparse
import os
import sys

HERE = Path(__file__).resolve().parent
if not getattr(sys, "frozen", False):
    sys.path[:0] = [str(HERE), str(HERE/"skills"/"save-discussion"/"scripts")]

from PySide6.QtWidgets import QApplication, QFileDialog
from desk.window import Window, SAMPLES, DEFAULT, FAILURES
from desk.preferences import Preferences
from desk.editor import tell


def main():
    parser = argparse.ArgumentParser()
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--demo",action="store_true")
    mode.add_argument("--root",type=Path)
    mode.add_argument("--verify",type=Path,metavar="NEW_DIRECTORY")
    args = parser.parse_args()
    app = QApplication(["AI知识库"])
    app.setApplicationName("AI 知识资料库")
    app.setApplicationVersion("1.6.5")
    app.setStyle("Fusion")
    if args.verify:
        from desk.verify import run
        return run(app,args.verify.absolute())

    def error(kind, value, trace):
        tell(app.activeWindow(),"操作未完成",str(value) if isinstance(value,FAILURES)
             else "请保留草稿并检查文件，必要时关闭后重试。")
    sys.excepthook = error
    if args.demo:
        prefs, root = Preferences(), SAMPLES
    else:
        try:
            prefs = Preferences(Path(os.environ["LOCALAPPDATA"])/"AIRecordsDesk")
        except (*FAILURES,KeyError):
            prefs = Preferences()
            tell(None,"临时会话","无法访问本机设置。收藏、专题与阅读设置仅在本次会话生效。")
        fallback = DEFAULT if Path(DEFAULT.anchor).is_dir() else Path.home()/"AI Records"
        previous=prefs.get("root","",True)
        if args.root or previous:
            root=args.root or Path(previous)
        elif prefs.path and prefs.db.execute("SELECT 1 FROM settings LIMIT 1").fetchone() and fallback.is_dir():
            root=fallback
        else:
            from desk.welcome import Welcome
            dialog=Welcome()
            if not dialog.exec():
                return 0
            args.demo=dialog.demo
            root=SAMPLES if dialog.demo else dialog.root
            if not args.demo:
                prefs.set("root",str(root),True)
    while True:
        try:
            window = Window(root,prefs,args.demo,startup=True)
            break
        except FAILURES as exc:
            tell(None,"无法打开资料库",str(exc))
            if args.demo:
                return 1
            choice = QFileDialog.getExistingDirectory(None,"请选择本机 Markdown 文件夹")
            if not choice:
                return 1
            root = Path(choice)
            prefs.set("root",choice,True)
    window.show()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
