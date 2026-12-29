<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/ai-records-dark.svg">
    <img src="docs/ai-records.svg" width="316" alt="AI Records">
  </picture>
</p>

<h1 align="center">把 AI 对话整理成自己的知识库</h1>

<p align="center">Windows x64 · Markdown 原件 · 离线搜索 · 历史版本</p>
<p align="center"><a href="https://github.com/Annihilate328/AI-Records/releases/download/v1.6.1/AI-Records-Desktop-v1.6.1-Windows-x64.zip"><strong>下载 Windows 安装包</strong></a>　·　<a href="https://github.com/Annihilate328/AI-Records/releases/latest">全部下载与校验值</a>　·　<a href="docs/desktop.md">使用手册</a>　·　<a href="docs/codex.md">Codex 集成</a></p>

AI Records 帮你从长对话里留下值得回看的内容。比如，一周后再搜「咖啡 水温」，你能看到最后选了多少度，也可以翻回上一版，看看当时为什么改。每份记录都是本机的 Markdown 文件，可以直接用其他编辑器打开。

![资料库的列表、章节导航和正文阅读区](docs/library.png)

## 下载安装

| 你想做什么 | 下载哪个文件 | 怎么打开 |
| --- | --- | --- |
| 长期使用 | [Windows x64 完整 ZIP](https://github.com/Annihilate328/AI-Records/releases/download/v1.6.1/AI-Records-Desktop-v1.6.1-Windows-x64.zip) | 全部解压，双击 `Install.cmd`，确认后从开始菜单打开 AI Records |
| 先试试看 | [单文件 EXE](https://github.com/Annihilate328/AI-Records/releases/download/v1.6.1/AI-Records-Desktop-v1.6.1-Windows-x64.exe) | 直接运行，在右上角「…」选择「体验示例库」 |
| 需要 Codex 手动技能 | [源码与安装说明](docs/codex.md#安装与维护) | 另行安装两个 Skill 和本地 MCP |

桌面版无需 Python、Codex 或管理员权限。当前版本未签名。请从本仓库下载，可用 PowerShell 的 `Get-FileHash` 对照发布页的 `SHA256SUMS.txt` 核实文件。GitHub 自动提供的 Source code 压缩包不含桌面程序。

## 第一次归档

1. **选资料库**　按 `Ctrl + O` 选择专门保存笔记的文件夹。AR 会递归读取其中的 Markdown，建议从空文件夹开始。
2. **发提示词**　点「复制归档提示词」或按 `Ctrl + Shift + P`。将整段文字粘贴到 ChatGPT 或其他 AI 的原对话并发送。保持 AR 打开，可以最小化。
3. **复制回复**　检查内容，点击回复代码块的复制按钮。AR 收到完整结果后显示保存记录。同名不同内容会先进入预览，方便你选择续存或另存。

![首次打开空库时的操作入口](docs/releases/v1.6.1/welcome.png)

**找不到记录？** 以 AR 的保存提示为准。接收窗口有效期为 15 分钟。若 AI 漏了首尾标记，按 `Ctrl + I` 粘贴 Markdown 手动预览。长文也可在「归档」中选择文件备用，先按原名下载到系统下载目录，再复制 AI 给出的定位指令。

## 找回上次讨论

- **全文查找**　按 `Ctrl + K` 搜索关键词，用标签、类型或「仅最新版」缩小范围。
- **比较版本**　在阅读页打开「版本对比」，对照两次讨论的结论和步骤。恢复时会保留旧版本。
- **继续讨论**　安装可选的 Codex 技能后，在 Codex 发送 `$find-discussion 每日复习计划 仅结论`，讨论结束后发送 `$save-discussion`。普通 ChatGPT 对话使用上面的提示词流程。

## 数据与隐私

- 原件按月份存为 Markdown。默认位置为 `E:\AI Records`，没有 E 盘时使用用户主目录下的 `AI Records`。桌面更换资料库不会自动修改 Codex 的保存位置。
- AR 不后台采集聊天。主动接收期间会检查新复制的文本，匹配本次请求后处理。成功接收、切库或关闭窗口即停止。AI 可能遗漏早期消息和附件，请核查重要内容。
- Markdown、备份和本机检索缓存均为明文。可在「… → 资料库管理」关闭并清除当前库索引。使用外部 AI 或 Codex 时，发送的内容由对应服务处理。

## 升级与卸载

升级前备份整个资料库，退出程序，再运行新版安装脚本。安装目录为 `%LOCALAPPDATA%\Programs\AI Records`，与资料库分开。卸载时删除安装目录和开始菜单中的 AI Records 快捷方式即可。偏好和索引位于 `%LOCALAPPDATA%\AIRecordsDesk`，按需单独清理。请保留自己的资料库。

[桌面操作与构建](docs/desktop.md) · [Codex 安装与卸载](docs/codex.md#安装与维护) · [Markdown 样例](desk/assets/example.md) · [发布验证](docs/releases/v1.6.1/README.md)
