"""Optional, user-initiated setup. Never launch a command taken from a TOML file."""
import os
from hashlib import sha256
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


# Keep the existing Python environment and MCP command. Stage a new
# complete bundle beside a verified previous one, never replace local edits.
_PREVIOUS = {
    "manage.py": "f2beaed80005f88dc49c940ec45ffa98b1c83122f3dd847b3d104429c4b864d4",
    "skill_status.py": "eaa5397604554e8334b3d8daa71db033bc0f5488e75be3d2f694b3c57bf9a7f7",
    "requirements.txt": "f723ddab27f620b594b6bd2e6e757c36b6f7f6e544c170285feab6698e01f6f2",
    "skills/find-discussion/SKILL.md": "175c2d0e085775fcb14fa40ea564ad3ea9ee6e5a5b1527a51a31b52d7caa3497",
    "skills/find-discussion/agents/openai.yaml": "e109f4eb6cd91154c2661868f009a847f3b13cf19221b269b041d186f9d6c967",
    "skills/save-discussion/SKILL.md": "0b87d8c1a0e46edb011a33d3a1150367a5215b8a2376dfe0a541a608942372d8",
    "skills/save-discussion/agents/openai.yaml": "3985bfdf4d92d6ba7b38e3cd3364206a1cfe9a7322a9e4ee5a7fc39dc5dda910",
    "skills/save-discussion/scripts/archive.py": "7adc355ff3f98f78ace19aa09839f0ae0dc8aa8b33fb03a6abb7cb89672e1b1c",
    "skills/save-discussion/scripts/associations.py": "57e37aecda513a51dd10b5ae5e11d63e49866ab874aebfc05c9c920f4a156a66",
    "skills/save-discussion/scripts/chatgpt_import.py": "866abb5d77a3dfc4e92623c3176bb0838121526bd260490505461254db55efc5",
    "skills/save-discussion/scripts/check_context.py": "8063c81b93938a93292dc5ea3a0a65cb21427db1591c522017d9a5724d595841",
    "skills/save-discussion/scripts/library.py": "5dd13886c39beb416e78fc8b8c841f344776d6c3384b69af5112e4ad2a6cbe98",
    "skills/save-discussion/scripts/revisions.py": "524072081144c525344938ff6ca7d223d2d2a2647cb4b2737bc7f3f9ba7a9ab9",
    "skills/save-discussion/scripts/sections.py": "803c08c34dc3a77f1e535299ad82ba6450fe727a503c243baaa0207553bec405",
    "skills/save-discussion/scripts/server.py": "2e650e9cbbee2bc3233dfbd107c6a2d9768da1ea61dd7fa3ab9fd5084c168255",
    "skills/save-discussion/scripts/topics.py": "12297ebbb11073533c815efba2448e7ea3ad108d0798b628b70ecc5cc318ac27"
}


def payload_dir():
    target = managed()
    old = target/"manage.py"
    if not old.exists():
        return target
    regular(old)
    if sha256(old.read_bytes().replace(b"\r\n",b"\n")).hexdigest() != _PREVIOUS["manage.py"]:
        return target
    for rel, digest in _PREVIOUS.items():
        file = target/rel
        for folder in reversed(file.parents):
            regular(folder,True)
        regular(file)
        if sha256(file.read_bytes().replace(b"\r\n",b"\n")).hexdigest() != digest:
            raise ValueError("旧版本机集成有改动，请先核对："+rel)
    return target/"component-166"


def stage():
    target=payload_dir()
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
            payload=payload_dir()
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
                self.command(python,"-I","-m","pip","install","-r",payload/"requirements.txt")
            cmd=[python,"-I","-B","-X","utf8",payload/"manage.py"]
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
