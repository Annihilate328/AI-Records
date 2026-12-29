@echo off
setlocal DisableDelayedExpansion
chcp 65001 >nul
set "AR_SOURCE=%~dp0"
echo AI Records 1.6.1
echo 安装到当前用户目录，并创建开始菜单快捷方式。升级前请关闭 AI Records。
choice /C YN /M "Install AI Records"
if errorlevel 2 exit /b 0
powershell.exe -NoProfile -Command ^
 "$ErrorActionPreference='Stop'; function ReadDigest($path){$h=[Security.Cryptography.SHA256]::Create();$f=[IO.File]::OpenRead($path);try{[BitConverter]::ToString($h.ComputeHash($f)).Replace('-','')}finally{$f.Dispose();$h.Dispose()}}; $src=Join-Path $env:AR_SOURCE 'AI知识库.exe'; $hash='a74b7d29adcf3009cca2ba9e08be4700c44d8bd1fe952862401f38b2fd13e227';" ^
 "if((ReadDigest $src) -ne $hash){throw 'Invalid application. Extract the official ZIP first.'};" ^
 "$dir=Join-Path $env:LOCALAPPDATA 'Programs\AI Records'; $dest=Join-Path $dir 'AI知识库.exe'; $link=Join-Path ([Environment]::GetFolderPath('Programs')) 'AI Records.lnk';" ^
 "$ws=[Activator]::CreateInstance([type]::GetTypeFromProgID('WScript.Shell')); $sc=$ws.CreateShortcut($link); if((Test-Path -LiteralPath $link) -and $sc.TargetPath -ne $dest){throw 'Shortcut already in use'};" ^
 "if((Test-Path -LiteralPath $dest) -and !(Test-Path -LiteralPath $link) -and (ReadDigest $dest) -ne $hash){throw 'Existing installation needs manual review'};" ^
 "[IO.Directory]::CreateDirectory($dir) | Out-Null; $tmp=Join-Path $dir ([IO.Path]::GetRandomFileName());" ^
 "try{[IO.File]::Copy($src,$tmp); if((ReadDigest $tmp) -ne $hash){throw 'Copy failed'}; if(Test-Path -LiteralPath $dest){if((ReadDigest $dest) -ne $hash){[IO.File]::Replace($tmp,$dest,$dest+'.bak')}}else{[IO.File]::Move($tmp,$dest)}; $sc.TargetPath=$dest; $sc.WorkingDirectory=$dir; $sc.Save(); if(!(Test-Path -LiteralPath $link)){throw 'Shortcut failed'}; [Console]::WriteLine($dest)}finally{if(Test-Path -LiteralPath $tmp){Remove-Item -LiteralPath $tmp}}"
if errorlevel 1 (
 echo 安装未完成。请确认已完整解压、退出程序并检查上方提示。
 pause
 exit /b 1
)
echo 已安装。请在开始菜单搜索 AI Records。
pause
