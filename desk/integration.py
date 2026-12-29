"""Optional, user-initiated setup. Never launch a command taken from a TOML file."""
import os
import shutil
import subprocess
import sys
import tomllib
from pathlib import Path

from PySide6.QtCore import QThread,Signal
from PySide6.QtWidgets import QDialog,QVBoxLayout,QPlainTextEdit
from check_context import codex_home,regular,Refused
from desk.editor import tell
from desk.widgets import label,btn,box

NAMES=("save-discussion","find-discussion")
BUNDLE=Path(__file__).resolve().parents[1]
if getattr(sys,"frozen",False):
    BUNDLE=BUNDLE/"integration"


def resources():
    for name in ["manage.py","skill_status.py","requirements.txt"]:
        yield Path(name)
    for name in NAMES:
        for p in (BUNDLE/"skills"/name).rglob("*"):
            if p.is_file() and p.suffix in (".py",".md",".yaml"):
                yield p.relative_to(BUNDLE)


def managed():
    return Path(os.environ["LOCALAPPDATA"])/"AIRecordsDesk"/"Codex-1.5.0"


def settings(home):
    f=home/"config.toml"
    if not f.exists():
        return {}
    regular(f)
    with f.open("rb") as stream:
        data=tomllib.load(stream)
    servers=data.get("mcp_servers",{})
    if not isinstance(servers,dict):
        raise ValueError("MCP 配置格式异常")
    cfg=servers.get("discussion_archive",{})
    if not isinstance(cfg,dict):
        raise ValueError("归档配置格式异常")
    return cfg


def library(cfg):
    args=cfg.get("args",[])
    if isinstance(args,list) and args.count("--root")==1:
        i=args.index("--root")+1
        if i<len(args) and isinstance(args[i],str) and Path(args[i]).is_absolute():
            return Path(args[i])


def interpreter():
    return managed()/".venv/Scripts/python.exe"


def inspect_setup(root):
    home=codex_home()
    cfg=settings(home)
    folder=library(cfg)
    owned=bool(cfg) and cfg.get("command")==str(interpreter())
    lines=["桌面资料库    "+str(root),"Codex 资料库    "+str(folder or "未配置或无法识别")]
    if folder:
        lines.append("资料库一致" if folder==root else "资料库不同。请用 Ctrl + O 切换到 Codex 资料库再查找。")
    lines.append("Codex CLI    "+("已找到" if shutil.which("codex") else "未找到"))
    lines.append("Python    "+("已找到解释器入口" if shutil.which("python") else "未找到"))
    for name in NAMES:
        lines.append("$"+name+"    "+("已找到文件" if (home/"skills"/name/"SKILL.md").is_file() else "未找到"))
    lines.append("MCP    "+("已禁用" if cfg.get("enabled") is False else
        "桌面版管理" if owned else "外部安装，请在原工程自检或卸载" if cfg else "未注册"))
    return "\n".join(lines),owned,folder,bool(cfg)


def stage():
    target=managed()
    for parent in reversed([target,*target.parents]):
        if parent.exists():
            regular(parent,True)
    target.mkdir(exist_ok=True,parents=True)
    for rel in resources():
        dst=target/rel
        for p in reversed(dst.parents):
            if p.exists():
                regular(p,True)
        dst.parent.mkdir(exist_ok=True,parents=True)
        data=(BUNDLE/rel).read_bytes()
        if dst.exists():
            regular(dst)
            if dst.read_bytes()!=data:
                raise ValueError("本机集成文件已修改，请核对："+str(rel))
        else:
            with dst.open("xb") as f:
                f.write(data)


class Worker(QThread):
    log=Signal(str)
    def command(self,*args):
        env=dict(os.environ,PIP_DISABLE_PIP_VERSION_CHECK="1",PIP_NO_INPUT="1")
        proc=subprocess.run(list(map(str,args)),capture_output=True,timeout=360,
            creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0),cwd=managed(),env=env)
        if proc.returncode:
            msg=(proc.stdout+proc.stderr).decode("utf8","replace").strip()
            if "pip" in args:
                msg="依赖安装失败，请检查 Python 版本和网络后重试。"
            raise ValueError(msg[-600:] or "命令未成功执行")
        return proc.stdout.decode("utf8","replace").strip()

    def run(self):
        try:
            _,owned,folder,exists=inspect_setup(self.root)
            if exists and not owned:
                raise ValueError("外部安装须在原工程中管理。")
            if self.action!="install" and not (owned and folder):
                raise ValueError("没有可操作的本机集成。")
            stage()
            python=interpreter()
            if self.action=="install":
                if exists and folder!=self.root:
                    raise ValueError("现有资料库不同，请先核对，未更改注册。")
                if not shutil.which("codex"):
                    raise ValueError("请安装 Codex CLI，重启程序再试。")
                if not python.is_file():
                    base=shutil.which("python")
                    if not base:
                        raise ValueError("请先安装 Python 3.14 并加入 PATH。")
                    self.log.emit("正在建立专用 Python 环境…")
                    self.command(base,"-I","-m","venv",".venv")
                self.log.emit("正在安装依赖，可能需要几分钟…")
                self.command(python,"-I","-m","pip","install","-r","requirements.txt")
            cmd=[python,"-I","-B","-X","utf8","manage.py"]
            target=folder or self.root
            if self.action!="status":
                self.log.emit(self.command(*cmd,self.action,"--root",target))
            if self.action!="remove":
                self.log.emit("正在自检技能与 MCP…")
                self.log.emit(self.command(*cmd,"status","--probe","--root",target))
            self.ok=True
        except (OSError,KeyError,ValueError,Refused,subprocess.SubprocessError) as e:
            self.log.emit("操作未完成，请核对当前状态。\n"+str(e))


class Integration(QDialog):
    def __init__(self,w):
        super().__init__(w)
        self.root=w.shelf.root
        self.setWindowTitle("Codex 集成")
        self.resize(710,560)
        col=QVBoxLayout(self)
        col.setContentsMargins(24,22,24,20)
        col.setSpacing(14)
        col.addWidget(label("Codex 手动技能","heading"))
        hint=label("仅供本机 Codex 使用。需要 Python 3.14 和 Codex CLI。安装后重启 Codex，在新对话发送 $find-discussion 自检。","meta")
        hint.setWordWrap(True)
        col.addWidget(hint)
        self.status=label("")
        self.status.setWordWrap(True)
        col.addWidget(self.status)
        self.log=QPlainTextEdit()
        self.log.setReadOnly(True)
        self.log.setMaximumBlockCount(120)
        self.log.setPlaceholderText("文件存在不代表当前对话已加载。已由本程序安装的集成可以运行独立自检。")
        col.addWidget(self.log,1)
        self.bar,row=box(True,space=9)
        self.install=btn("安装或修复",lambda:self.begin("install"),"mainAction")
        self.probe=btn("运行自检",lambda:self.begin("status"))
        self.remove=btn("卸载集成",lambda:self.begin("remove"))
        for b in [self.install,self.probe,btn("刷新",self.refresh),self.remove]:
            row.addWidget(b)
        row.addStretch()
        row.addWidget(btn("关闭",self.reject))
        col.addWidget(self.bar)
        self.refresh()

    def refresh(self):
        try:
            text,owned,folder,exists=inspect_setup(self.root)
            self.status.setText(text)
            self.install.setEnabled(not exists or owned and folder==self.root)
            self.probe.setEnabled(bool(owned and folder))
            self.remove.setEnabled(bool(owned and folder))
        except (OSError,KeyError,ValueError,Refused) as e:
            self.status.setText("未能检查本机配置。"+str(e))
            for b in [self.install,self.probe,self.remove]:
                b.setEnabled(False)

    def begin(self,action):
        if action!="status":
            detail=("会联网安装 Python 依赖，并在本机 Codex 中注册两个手动技能和 MCP。\n目标资料库："+str(self.root)
                if action=="install" else "将移除本程序注册的两项技能和 MCP，保留记录、专用环境和设置。")
            if not tell(self,"确认操作",detail,True):
                return
        self.log.clear()
        self.bar.setEnabled(False)
        job=self.job=Worker(self)
        job.root=self.root
        job.action=action
        job.ok=False
        job.log.connect(self.log.appendPlainText)
        job.finished.connect(self.done_work)
        job.start()

    def done_work(self):
        self.bar.setEnabled(True)
        if self.job.ok:
            self.log.appendPlainText("操作完成。")
        self.refresh()

    def reject(self):
        if self.bar.isEnabled():
            super().reject()

    def closeEvent(self,event):
        if not self.bar.isEnabled():
            event.ignore()
        else:
            super().closeEvent(event)
