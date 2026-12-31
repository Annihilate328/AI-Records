using System;
using System.IO;
using System.Drawing;
using System.Reflection;
using System.Security.Cryptography;
using System.Windows.Forms;
using System.Diagnostics;
using Microsoft.Win32;
using System.Collections.Generic;
[assembly: AssemblyVersion("1.6.7.0")]
[assembly: AssemblyFileVersion("1.6.7.0")]
[assembly: AssemblyProduct("AI Records")]
[assembly: AssemblyTitle("AI Records · 当前用户安装")]
class Setup : Form {
    const string Key=@"Software\Microsoft\Windows\CurrentVersion\Uninstall\AIRecordsDesktop";
    const string App="AI知识库.exe", Remove="Uninstall.exe";
#if !UNINSTALL
    // One table for upgrade checks and disposable installer verification.
    static readonly Dictionary<string,string[]> Releases=new Dictionary<string,string[]> {
        {"166",new[]{"3754a605ce6e626e0f4c9dc3565f2a95b04f8975960bbfffb5f1b336e7635e57",
                      "72b889c267261a2ffd59101e92daf3ddf91498bfdc69696b107cfacf9a2ea5a5"}},
        {"165r",new[]{"5027732afa22b3d92da44a0a0db5f523824f1b3a3f0694aa02dacb51548eb574",
                      "7763b4764140bffc3fd34c26c2f8a1983a05a53f13373379d70ba35328488925"}},
        {"165",new[]{"791fe9f2465a06fb056e8f36cdcd24f566542a3aa725ab0dc86a263ed5bb2188",
                      "cbe748c8e6d420ff93ee3be482c5f438fdd7fe394f0acc4b0f326f25084de0b8"}},
        {"164",new[]{"58b9162f31bc62722bd3e79650f7132021e07bdcb37883aa2adb7559d49bcb01",
                      "414b1b61091274b752cb6aabdf3ffdc46ff0b8c72722e6eaf813d12d4f92a6a1"}},
        {"163",new[]{"63686a14598bbd2fb5dec1aa9df48cd052583ebac11a4f3a7a4d700da8f8c26c",
                      "63ab7151809682ffac7b2b8c976d7aef25bcf60ed8d1365fa951275ed86ca472"}},
        {"162",new[]{"3cc257454ec807a6e4cb59f84c41695d6c4296e99071e1f4e1a7da44a51ed9c5",
                      "d5b386aca632a3c158b0a891a7b48c5d5cbbfda3367ba0fe08fcd417fedbaf1c"}},
    };
    const string Old="a74b7d29adcf3009cca2ba9e08be4700c44d8bd1fe952862401f38b2fd13e227";
    static bool KnownPair(string app,string remove) {
        if(app==Payload.AppHash)return remove==null||remove==Payload.UnHash;
        if(app==Old)return remove==null||remove==Releases["162"][1]||remove==Releases["163"][1];
        foreach(var pair in Releases.Values)
            if(app==pair[0])return remove==null||remove==pair[1];
        return false;
    }
#endif
    static string lab=null;
    static string Home(Environment.SpecialFolder kind) {
        return lab==null ? Environment.GetFolderPath(kind) : Path.Combine(lab,kind.ToString());
    }
    static string Standard {get{return Path.Combine(Home(Environment.SpecialFolder.LocalApplicationData),"Programs","AI Records");}}
    static string Last {
        get {
            if(lab!=null) return File.Exists(Path.Combine(lab,"install.txt")) ? File.ReadAllText(Path.Combine(lab,"install.txt")) : null;
            using(var key=Registry.CurrentUser.OpenSubKey(Key))
                return key==null?null:key.GetValue("InstallLocation") as string;
        }
    }
    static string Hash(string file) {
        using(var input=File.OpenRead(file))
        using(var sha=SHA256.Create())
            return BitConverter.ToString(sha.ComputeHash(input)).Replace("-","").ToLowerInvariant();
    }
    static void SafeFolder(string path) {
        if(!Path.IsPathRooted(path)||path.StartsWith(@"\\")||Path.GetFullPath(path)!=path||new DirectoryInfo(path).Parent==null)
            throw new IOException("请选择本机磁盘中的专用文件夹。");
        if(new DriveInfo(Path.GetPathRoot(path)).DriveType!=DriveType.Fixed)
            throw new IOException("请使用本机固定磁盘。");
        for(var d=new DirectoryInfo(path);d!=null;d=d.Parent)
            if(d.Exists && (d.Attributes & FileAttributes.ReparsePoint)!=0)
                throw new IOException("安装路径不能包含链接。");
    }
    static void Check(bool ok,string error){if(!ok)throw new IOException(error);}
    static string Link(bool desktop) {
        return Path.Combine(Home(desktop?Environment.SpecialFolder.DesktopDirectory:Environment.SpecialFolder.Programs),"AI Records.lnk");
    }
    static void Shortcut(string exe,bool desk,bool save) {
        string file=Link(desk);
        if(!save&&!File.Exists(file))return;
        if(save)Directory.CreateDirectory(Path.GetDirectoryName(file));
        dynamic ws=Activator.CreateInstance(Type.GetTypeFromProgID("WScript.Shell"));
        dynamic lnk=ws.CreateShortcut(file);
        if(File.Exists(file)&&!String.Equals(lnk.TargetPath,exe,StringComparison.OrdinalIgnoreCase)) {
            if(save)throw new IOException("同名快捷方式指向其他程序，请先确认。");
            return;
        }
        if(!save){File.Delete(file);return;}
        lnk.TargetPath=exe;
        lnk.WorkingDirectory=Path.GetDirectoryName(exe);
        lnk.Save();
    }
    static void Uninstall(string dir) {
        SafeFolder(dir);
        Check(Last==dir,"当前目录与安装记录不一致，未移除。");
        string exe=Path.Combine(dir,App);
        string un=Path.Combine(dir,Remove);
        if(File.Exists(exe))Check(Hash(exe)==Payload.AppHash,"主程序已改变，未移除。");
        if(File.Exists(exe)) File.Delete(exe);
        Shortcut(exe,false,false);Shortcut(exe,true,false);
        if(lab!=null)File.Delete(Path.Combine(lab,"install.txt"));
        else Registry.CurrentUser.DeleteSubKey(Key,false);
        if(File.Exists(un)) {
            if(lab!=null)File.Delete(un);
            else {
                // Move the running uninstaller away without touching any user files.
                try { File.Move(un,Path.Combine(Path.GetTempPath(),Guid.NewGuid().ToString()+".exe")); }
                catch(IOException) {}
            }
        }
        try{Directory.Delete(dir,false);}catch(IOException){}
    }
#if !UNINSTALL
    static void Extract(string resource,string dest,string expected) {
        using(var src=Assembly.GetExecutingAssembly().GetManifestResourceStream(resource))
        using(var target=File.Open(dest,FileMode.CreateNew,FileAccess.Write))src.CopyTo(target);
        Check(Hash(dest)==expected,"安装文件校验失败，请重新下载。");
    }
    static void Install(string dir,bool menu,bool desktop) {
        SafeFolder(dir);
        string exe=Path.Combine(dir,App),un=Path.Combine(dir,Remove);
        Check(Last==null||dir==Last,"请先卸载已有版本，或使用原目录升级。");
        string appHash=File.Exists(exe)?Hash(exe):null;
        bool known=KnownPair(appHash,null);
        Check(appHash==null||known,"已有程序来源不明或已被修改，请选择其他目录。");
        if(File.Exists(un)) {
            string unHash=Hash(un);
            Check(appHash==null ? unHash==Payload.UnHash : KnownPair(appHash,unHash),
                  "卸载程序与已有版本不匹配，请核对安装目录。");
        }
        Check(!Directory.Exists(dir)||known||Last==dir||Directory.GetFileSystemEntries(dir).Length==0,"请为程序选择空文件夹，勿安装到资料库中。");
        Directory.CreateDirectory(dir);
        var backups=new Dictionary<string,string>();
        string stage=Path.Combine(dir,Guid.NewGuid().ToString("N"));
        Directory.CreateDirectory(stage);
        bool success=false;
        try {
            Extract("desktop",Path.Combine(stage,App),Payload.AppHash);
            Extract("remove",Path.Combine(stage,Remove),Payload.UnHash);
            foreach(string p in new[]{exe,un,Link(false),Link(true)}) {
                string copy=null;
                if(File.Exists(p)) {
                    copy=Path.Combine(stage,Guid.NewGuid().ToString("N"));
                    File.Copy(p,copy);
                }
                backups.Add(p,copy);
            }
            foreach(string p in new[]{exe,un}) {
                var item=Path.Combine(stage,Path.GetFileName(p));
                if(File.Exists(p))File.Replace(item,p,null);else File.Move(item,p);
            }
            Check(Hash(exe)==Payload.AppHash&&Hash(un)==Payload.UnHash,"安装校验失败。");
            Shortcut(exe,false,menu);Shortcut(exe,true,desktop);
            if(lab!=null)File.WriteAllText(Path.Combine(lab,"install.txt"),dir);
            else using(var key=Registry.CurrentUser.CreateSubKey(Key)) {
                key.SetValue("DisplayName","AI Records");
                key.SetValue("DisplayVersion","1.6.7");
                key.SetValue("DisplayIcon",exe);
                key.SetValue("InstallLocation",dir);
                key.SetValue("UninstallString","\""+un+"\"");
                key.SetValue("NoModify",1);
                key.SetValue("NoRepair",1);
            }
            success=true;
        } finally {
            if(!success)foreach(var pair in backups) {
                if(pair.Value==null){if(File.Exists(pair.Key))File.Delete(pair.Key);}
                else if(!File.Exists(pair.Key)||Hash(pair.Key)!=Hash(pair.Value))File.Copy(pair.Value,pair.Key,true);
            }
            foreach(string file in Directory.GetFiles(stage)) File.Delete(file);
            Directory.Delete(stage,false);
        }
    }
    TextBox folder=new TextBox();
    CheckBox desk=new CheckBox(),menu=new CheckBox(),launch=new CheckBox();
    Button install=new Button();
    Label state=new Label();
    T Add<T>(T control,string caption,int x,int y,int w,int h) where T:Control {
        control.Text=caption;control.SetBounds(x,y,w,h);Controls.Add(control);return control;
    }
    public Setup() {
        Text="安装 AI Records";StartPosition=FormStartPosition.CenterScreen;
        Font=new Font("Microsoft YaHei UI",10);BackColor=Color.White;
        AutoScaleMode=AutoScaleMode.Dpi;ClientSize=new Size(614,432);
        MaximizeBox=false;FormBorderStyle=FormBorderStyle.FixedDialog;
        Icon=Icon.ExtractAssociatedIcon(Application.ExecutablePath);
        var color=Color.FromArgb(171,23,79);
        Add(new Label(),"AI Records    /    1.6.7",30,28,530,44).Font=new Font(Font.FontFamily,19,FontStyle.Bold);
        Add(new Label(),"安装到当前 Windows 账户。首次打开时再选择资料库。",32,85,553,30);
        Add(new Label(),"程序位置",32,134,250,25).ForeColor=color;
        string path=Last??Standard;
        bool upgrade=Last!=null||File.Exists(Path.Combine(path,App));
        Add(folder,path,32,164,446,34);folder.ReadOnly=true;folder.TabStop=false;
        var browse=Add(new Button(),"更改…",489,160,91,34);
        browse.Enabled=Last==null;
        browse.Click+=delegate {
            using(var dialog=new FolderBrowserDialog()) {
                dialog.Description="选择安装位置，自动创建 AI Records 子目录";
                if(dialog.ShowDialog()==DialogResult.OK)
                    folder.Text=Path.Combine(dialog.SelectedPath,"AI Records");
            }
        };
        Add(menu,"创建开始菜单快捷方式",32,217,245,32).Checked=true;
        Add(desk,"创建桌面快捷方式",307,217,260,32).Checked=File.Exists(Link(true));
        Add(launch,"完成后打开 AI Records",32,256,375,32).Checked=true;
        Add(state,upgrade?"已检测到现有版本。请先关闭程序，资料库会保留。":"无需管理员权限。可在 Windows 设置中卸载。",32,307,550,45);
        var cancel=Add(new Button(),"取消",315,361,100,42);
        cancel.Click+=delegate { Close(); };
        CancelButton=cancel;
        Add(install,upgrade?"升级或修复":"安装",430,361,150,42);
        ActiveControl=install;
        install.FlatStyle=FlatStyle.Flat;install.BackColor=color;install.ForeColor=Color.White;
        install.Click+=delegate {
            try {
                install.Enabled=false;UseWaitCursor=true;state.Text="正在校验并安装…";Refresh();
                Install(folder.Text,menu.Checked,desk.Checked);
                state.Text="安装成功";Refresh();
                if(launch.Checked)Process.Start(Path.Combine(folder.Text,App));
                else MessageBox.Show("安装成功，程序位于\n"+folder.Text,Text);
                Close();
            }catch(Exception e){state.Text="未完成。请关闭运行中的程序并检查安装目录。";MessageBox.Show(e.Message,Text);}
            finally{install.Enabled=true;UseWaitCursor=false;}
        };
    }
#endif
    [STAThread] static int Main(string[] args) {
        Application.EnableVisualStyles();
        try {
#if UNINSTALL
            if(MessageBox.Show("卸载桌面应用和快捷方式？\n将保留 Markdown、设置与可选的 Codex 集成。","卸载 AI Records",MessageBoxButtons.YesNo,MessageBoxIcon.Question,MessageBoxDefaultButton.Button2)==DialogResult.Yes)
                Uninstall(Path.GetDirectoryName(Application.ExecutablePath));
#else
            if(args.Length==1&&args[0]=="--verify") {
                lab=Path.Combine(Path.GetTempPath(),"AR-check-"+Guid.NewGuid().ToString("N"));
                Directory.CreateDirectory(lab);
                using(var form=new Setup()) {
                    form.StartPosition=FormStartPosition.Manual;
                    form.Location=new Point(-20000,-20000);
                    form.ShowInTaskbar=false;
                    form.folder.Text=@"C:\Users\Example\AppData\Local\Programs\AI Records";
                    form.Show();
                    Application.DoEvents();
                    form.Refresh();
                    using(var image=new Bitmap(form.Width,form.Height)) {
                        form.DrawToBitmap(image,new Rectangle(0,0,image.Width,image.Height));
                        image.Save(Path.Combine(lab,"setup.png"),System.Drawing.Imaging.ImageFormat.Png);
                    }
                }
                foreach(var pair in Releases.Values) {
                    Check(KnownPair(pair[0],pair[1]),"upgrade pair");
                    Check(!KnownPair(pair[0],"unrelated"),"mismatched files");
                }
                Directory.CreateDirectory(Standard);
                var unFixture=Path.Combine(Environment.CurrentDirectory,"previous-remove.exe");
                var note=Path.Combine(Standard,"example.md");
                string prior=null;
                foreach(string version in Releases.Keys) {
                    if(!File.Exists("previous-"+version+".exe"))continue;
                    Check(prior==null,"请只提供一个旧版本。");
                    prior=version;
                }
                string scenario="conflict protection, fresh install";
                if(prior!=null||File.Exists(unFixture)) {
                    Check(prior!=null&&File.Exists(unFixture),"请提供一份旧版程序和对应的卸载程序。");
                    File.Copy("previous-"+prior+".exe",Path.Combine(Standard,App));
                    File.Copy(unFixture,Path.Combine(Standard,Remove));
                    Check(Hash(Path.Combine(Standard,App))==Releases[prior][0]
                          &&Hash(Path.Combine(Standard,Remove))==Releases[prior][1],"旧版升级测试文件校验失败。");
                    File.WriteAllText(Path.Combine(lab,"install.txt"),Standard);
                    File.WriteAllText(note,"sample");
                    scenario="upgrade "+prior;
                }
                else {
                    File.WriteAllText(Path.Combine(Standard,App),"unrelated");
                    bool refused=false;
                    try {Install(Standard,true,true);} catch(IOException) {refused=true;}
                    Check(refused&&File.ReadAllText(Path.Combine(Standard,App))=="unrelated","conflict");
                    File.Delete(Path.Combine(Standard,App));
                }
                Install(Standard,true,true);
                Check(Hash(Path.Combine(Standard,App))==Payload.AppHash&&Hash(Path.Combine(Standard,Remove))==Payload.UnHash,"payload");
                Check(File.Exists(Link(true))&&File.Exists(Link(false)),"shortcut");
                if(prior!=null)Check(File.ReadAllText(note)=="sample","preserve on upgrade");
                else File.WriteAllText(note,"sample");
                Install(Standard,true,false);
                Check(!File.Exists(Link(true))&&File.Exists(Link(false)),"upgrade");
                var info=new ProcessStartInfo(Path.Combine(Standard,App),"--verify \""+Path.Combine(lab,"checks")+"\"");
                info.UseShellExecute=false;
                info.EnvironmentVariables["LOCALAPPDATA"]=Home(Environment.SpecialFolder.LocalApplicationData);
                using(var child=Process.Start(info)) {
                    Check(child.WaitForExit(120000)&&child.ExitCode==0,"application verification failed");
                }
                Uninstall(Standard);
                Check(!File.Exists(Link(false))&&!File.Exists(Path.Combine(Standard,App))&&File.ReadAllText(note)=="sample","uninstall");
                File.WriteAllText(Path.Combine(lab,"PASSED"),scenario+", repair, verify, uninstall, preserve");
            } else if(args.Length==0)Application.Run(new Setup());
            else return 2;
#endif
            return 0;
        }catch(Exception e) {
            if(lab!=null)File.WriteAllText(Path.Combine(lab,"error.txt"),e.ToString());
            else MessageBox.Show(e.Message,"AI Records");
            return 1;
        }
    }
}
