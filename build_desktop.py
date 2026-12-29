"""Build V1.6.5 from a separate Windows virtual environment."""
from pathlib import Path
from importlib.metadata import distribution
import os
import subprocess
import struct
import sys
from PySide6.QtWidgets import QApplication
from PySide6.QtGui import QPainter, QPixmap
from PySide6.QtCore import QBuffer, QIODevice, Qt
from PySide6.QtSvg import QSvgRenderer

ROOT = Path(__file__).resolve().parent
WORK = ROOT/"build"/"desktop"
OUT = ROOT/"release"/"v165"


def render_logo():
    """Rasterize the original SVG at each native Windows icon size."""
    renderer = QSvgRenderer(str(ROOT/"desk/assets/icon.svg"))
    if not renderer.isValid():
        raise RuntimeError("程序图标无效。")
    sizes = (16, 20, 24, 32, 40, 48, 64, 96, 128, 256)
    entries = bytearray(struct.pack("<HHH",0,1,len(sizes)))
    pixels = bytearray()
    for size in sizes:
        pix = QPixmap(size,size)
        pix.fill(Qt.transparent)
        painter = QPainter(pix)
        renderer.render(painter)
        painter.end()
        stream = QBuffer()
        stream.open(QIODevice.WriteOnly)
        if not pix.save(stream, "PNG"):
            raise RuntimeError("无法写入程序图标。")
        png = bytes(stream.data())
        offset = 6 + 16*len(sizes) + len(pixels)
        entries.extend(struct.pack("<BBBBHHII",size%256,size%256,0,0,1,32,len(png),offset))
        pixels.extend(png)
    path = WORK/"AIRecords.ico"
    path.write_bytes(entries+pixels)
    return path


def build():
    if os.name != "nt":
        raise SystemExit("请在 Windows 上构建。")
    WORK.mkdir(parents=True,exist_ok=True)
    app = QApplication([])
    icon = render_logo()
    version = WORK/"version.txt"
    version.write_text("""VSVersionInfo(
      ffi=FixedFileInfo(filevers=(1,6,5,1), prodvers=(1,6,5,0), mask=0x3f, flags=0x0,
                        OS=0x40004, fileType=0x1, subtype=0x0, date=(0,0)),
      kids=[StringFileInfo([StringTable('080404B0', [
        StringStruct('FileDescription', 'AI 知识资料库 · 本机 Markdown 阅读与整理'),
        StringStruct('ProductName', 'AI 知识资料库'),
        StringStruct('ProductVersion', '1.6.5'),
        StringStruct('FileVersion', '1.6.5.1'),
        StringStruct('OriginalFilename', 'AI知识库.exe')])]),
        VarFileInfo([VarStruct('Translation', [2052,1200])])])""",encoding="utf-8")
    cmd = [sys.executable, "-I", "-B", "-X", "utf8", "-m", "PyInstaller",
           "--onefile", "--windowed", "--noupx", "--noconfirm", "--clean",
           "--specpath",str(WORK),"--distpath",str(OUT),"--workpath",str(WORK/"work"),
           "--name","AI知识库","--icon",str(icon),"--version-file",str(version),
           "--paths",str(ROOT),"--paths",str(ROOT/"skills/save-discussion/scripts"),
           "--hidden-import","pygments.styles.default","--hidden-import","pygments.styles.monokai",
           "--exclude-module","tkinter","--exclude-module","PySide6.QtNetwork",
           "--exclude-module","PySide6.QtQml","--exclude-module","PySide6.QtQuick",
           "--log-level","WARN"]
    # PyInstaller's tzdata hook bundles the IANA database and its subpackages.
    # Include the license texts separately, without local pip installation metadata.
    tz = distribution("tzdata")
    for name in ("LICENSE", "LICENSE_APACHE"):
        license_file = next(p for p in tz.files if p.name == name and "licenses" in p.parts)
        cmd.extend(["--add-data",str(tz.locate_file(license_file))+";licenses/tzdata"])
    for file in [ROOT/"manage.py",ROOT/"skill_status.py",ROOT/"requirements.txt",
                 *sorted((ROOT/"skills").rglob("*"))]:
        if file.is_file() and file.suffix in (".md",".yaml",".py",".txt"):
            dest=(Path("integration")/file.relative_to(ROOT).parent).as_posix()
            cmd.extend(["--add-data",str(file)+";"+dest])
    for svg in ("icon","down","check"):
        cmd.extend(["--add-data",str(ROOT/f"desk/assets/{svg}.svg")+";desk/assets"])
    cmd.extend(["--add-data",str(ROOT/"desk/assets/record-prompt.txt")+";desk/assets"])
    cmd.extend(["--add-data",str(ROOT/"desk/assets/example.md")+";desk/assets"])
    samples = ROOT/"desk"/"samples"/"2026-12"
    files = sorted(samples.glob("*.md"))
    if len(files)!=11:
        raise ValueError("示例库应为 11 份 Markdown。")
    for path in files:
        cmd.extend(["--add-data",str(path)+";desk/samples/2026-12"])
    subprocess.run([*cmd,str(ROOT/"desktop.py")],cwd=ROOT,check=True)
    print(OUT/"AI知识库.exe")


if __name__ == "__main__":
    build()
