"""Choose a library before scanning any files on a fresh profile."""
from pathlib import Path
from PySide6.QtCore import QStandardPaths
from PySide6.QtWidgets import QDialog,QVBoxLayout,QFileDialog,QLineEdit
from desk.widgets import box,btn,css,label
from desk.editor import tell
from desk.files11 import _local
from check_context import regular,Refused


class Welcome(QDialog):
    def __init__(self, suggested=None):
        super().__init__()
        self.setWindowTitle("欢迎使用 AI Records")
        self.setStyleSheet(css(False))
        self.setMinimumWidth(570)
        self.demo=False
        self.root=None
        col=QVBoxLayout(self)
        col.setContentsMargins(32,30,32,26)
        col.setSpacing(16)
        col.addWidget(label("AI Records   /   首次使用","category"))
        col.addWidget(label("你的知识资料放在哪里？","heading"))
        col.addWidget(label("选择专用文件夹。这里的 Markdown 会加入本机搜索，包括子文件夹。"))
        col.addWidget(label("资料库位置","category"))
        bar,row=box(True,space=8)
        docs=QStandardPaths.writableLocation(QStandardPaths.DocumentsLocation)
        self.path=QLineEdit(str(suggested or Path(docs or Path.home())/"AI Records"))
        row.addWidget(self.path,1)
        row.addWidget(btn("浏览…",self.choose))
        col.addWidget(bar)
        col.addWidget(label("已有资料库？选择原文件夹即可。稍后按 Ctrl + O 可随时切换。","meta"))
        bar,row=box(True,space=10)
        row.addWidget(btn("先体验示例库",self.examples,"flat"))
        row.addStretch()
        self.start=btn("",self.save,"mainAction")
        row.addWidget(self.start)
        col.addWidget(bar)
        self.path.textChanged.connect(self.update_action)
        self.update_action()

    def update_action(self):
        p=Path(self.path.text().strip())
        try:
            _local(p)
            existing=p.is_dir()
        except (OSError,Refused,ValueError):
            existing=False
        self.start.setText("打开资料库" if existing else "创建并开始")

    def choose(self):
        folder=QFileDialog.getExistingDirectory(self,"选择专用资料库","",
            QFileDialog.ShowDirsOnly|QFileDialog.DontResolveSymlinks)
        if folder:
            self.path.setText(folder)

    def examples(self):
        self.demo=True
        self.accept()

    def save(self):
        path=Path(self.path.text().strip())
        try:
            if not path.is_absolute() or path.parent==path or ".." in path.parts:
                raise ValueError("请选择本机磁盘中的专用文件夹。")
            _local(path)
            for parent in reversed(path.parents):
                if parent.exists():
                    regular(parent,True)
            path.mkdir(parents=True,exist_ok=True)
            regular(path,True)
        except (OSError,ValueError,Refused) as e:
            tell(self,"无法打开资料库",str(e))
            return
        self.root=path
        self.accept()
