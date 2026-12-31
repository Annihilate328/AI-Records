"""Compile the per-user Windows installer with .NET Framework SDK components."""
from pathlib import Path
import hashlib,os,subprocess
base=Path(__file__).resolve().parents[1]
dest=base/"release/v167"
work=base/"build/setup"
work.mkdir(exist_ok=True,parents=True)
desktop=dest/"AI知识库.exe"
remove=work/"Uninstall.exe"
setup=dest/"AI-Records-Setup-v1.6.7-Windows-x64.exe"
def sha(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()

def compile_setup(out,extra,unhash=""):
    constants=work/"Payload.cs"
    constants.write_text('class Payload {public const string AppHash="'+sha(desktop)+'",UnHash="'+unhash+'";}',encoding="ascii")
    compiler=Path(os.environ["SystemRoot"])/"Microsoft.NET/Framework64/v4.0.30319/csc.exe"
    subprocess.run([str(compiler),"/nologo","/target:winexe","/optimize+","/platform:x64",
        "/codepage:65001","/r:System.Windows.Forms.dll","/r:System.Drawing.dll","/r:Microsoft.CSharp.dll",
        "/win32icon:"+str(base/"build/desktop/AIRecords.ico"),"/out:"+str(out),
        *extra,str(base/"setup/Setup.cs"),str(constants)],cwd=work,check=True)
compile_setup(remove,["/define:UNINSTALL"])
compile_setup(setup,["/resource:"+str(desktop)+",desktop","/resource:"+str(remove)+",remove"],sha(remove))
print(sha(setup),setup)
