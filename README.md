<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/ai-records-dark.svg">
    <img src="docs/ai-records.svg" width="316" alt="AI Records">
  </picture>
</p>

<h1 align="center">把 AI 对话整理成自己的知识库</h1>
<p align="center">Windows x64 · Markdown 原件 · 离线搜索 · 版本对比</p>
<p align="center"><a href="https://github.com/Annihilate328/AI-Records/releases/download/v1.6.2/AI-Records-Setup-v1.6.2-Windows-x64.exe"><strong>下载 Windows 安装器</strong></a>　·　<a href="docs/desktop.md">桌面手册</a>　·　<a href="docs/codex.md">Codex 集成</a>　·　<a href="docs/releases/v1.6.2/README.md">V1.6.2 更新说明</a></p>

讨论了十几轮，最后到底决定用多少度的水？在 AI Records 中搜索「咖啡 水温」，可以直接读到结论，也可以翻回旧版看当时为什么改。每份资料保存在自己的电脑上，用普通文本编辑器也能打开。

![从搜索结果阅读手冲咖啡记录](docs/releases/v1.6.2/found.png)

## 下载安装

[V1.6.2 正式版与校验值](https://github.com/Annihilate328/AI-Records/releases/tag/v1.6.2) · Windows x64。桌面版无需安装 Python、Codex 或浏览器插件。

| 使用方式 | 选择哪个文件 | 如何启动 |
| --- | --- | --- |
| 日常使用 | [下载图形安装器](https://github.com/Annihilate328/AI-Records/releases/download/v1.6.2/AI-Records-Setup-v1.6.2-Windows-x64.exe) | 双击，确认位置与快捷方式，点「安装」 |
| 先试用 | [下载免安装 EXE](https://github.com/Annihilate328/AI-Records/releases/download/v1.6.2/AI-Records-Desktop-v1.6.2-Windows-x64.exe) | 直接打开，首次使用可点「先体验示例库」 |
| 需要离线手册和示例 | [完整 ZIP](https://github.com/Annihilate328/AI-Records/releases/download/v1.6.2/AI-Records-v1.6.2-Windows-x64.zip) | 全部解压，在文件夹内运行安装器或 `AI知识库.exe` |

GitHub 自动生成的 Source code 包不含程序。当前构建未签名，请核对来源。可在下载目录的 PowerShell 中运行 `Get-FileHash .\AI-Records-Setup-v1.6.2-Windows-x64.exe`，将 SHA-256 与同一版本的 `SHA256SUMS.txt` 比对。若系统阻止运行，请先检查文件来源和本机安全策略。

![安装位置和快捷方式](docs/releases/v1.6.2/installer.png)

安装只针对当前用户。默认位置为 `%LOCALAPPDATA%\Programs\AI Records`，可改到本机固定磁盘的专用目录。升级前请先退出旧版并备份资料库。已有资料的用户在首次引导中选原文件夹，不要把程序安装进资料库。

## 第一次归档

### 1. 选择资料库

新用户可直接创建「文档」下的 AI Records 文件夹，也可以浏览并选择已有目录。程序会递归读取其中的 Markdown，请使用专用文件夹。用 `Ctrl + O` 可以切换资料库。

![首次启动选择资料库](docs/releases/v1.6.2/setup.png)

### 2. 把提示词发给 AI

在首页点「复制归档提示词」或按 `Ctrl + Shift + P`，首次使用时确认接收范围。切回原对话，粘贴并发送整段提示词。保持 AR 运行，可以最小化。顶部显示剩余时间、目标位置和下一步操作。

![等待 AI 回复](docs/releases/v1.6.2/waiting.png)

### 3. 复制 AI 回复里的代码块

检查 AI 整理的内容，点**回复代码块上的复制按钮**，保留开头的 `AR:IMPORT` 和结尾的 `AR:END`。无需把代码粘贴到其他地方。回到 AR 查看保存提示，或点「打开所在位置」核对 Markdown 原件。AI 可能遗漏早期讨论和图片，重要内容请自行核实。

![保存成功后的阅读界面](docs/releases/v1.6.2/saved.png)

## 查找历史和续存

按 `Ctrl + K` 搜索「咖啡 水温」，也可以搜索正文中的「柑橘」或分类「餐饮/咖啡」。这些词来自图中的虚构示例，自己的库请使用实际关键词。要试用内置示例，可在示例库搜「咖啡 93」。

**内容相同**时直接打开已有记录。**有可关联的同名外部记录**时，先核对预览，再选保存方式。

- 同一讨论有更新，选「保存为新版本」，再点下方「保存新版本」。如果有多个候选，请先在下拉框按编号和版本选取目标。
- 同名但内容无关，选「另存为独立主题」，再点「确认另存」。
- 不确定时先看「查看差异」。可用「查看原文」调整 Markdown。取消不会写入。

![同名讨论的两种保存方式](docs/releases/v1.6.2/choice.png)

例如第一版记录了 92°C，下一版改成 90°C。阅读页可以对比两个版本。若想查旧版独有的内容，请取消勾选「仅最新版」。

## 可选的 Codex 集成

已有 Python 3.14 和 Codex CLI 时，先打开目标资料库，再点「… → Codex 集成 → 安装或修复」。确认后会联网获取依赖并在本机注册两个手动技能和 MCP。完成后完全退出并重启 Codex。在本机 Codex 中分别发送以下指令。

| 目的 | 示例 |
| --- | --- |
| 核对技能 | `$find-discussion 自检` |
| 查找结论 | `$find-discussion 手冲咖啡水温实验 仅结论` |
| 继续讨论 | `$find-discussion 继续讨论 手冲咖啡水温实验` |
| 保存讨论 | `$save-discussion` |

普通 ChatGPT 对话用上面的提示词流程。面板能检查本机安装，当前对话是否加载仍需用自检确认。手动安装的旧集成由原工程维护，[详见说明](docs/codex.md)。

## 常见问题

| 遇到的问题 | 可以怎么做 |
| --- | --- |
| 复制后没有入库 | 看顶部是否在等待。请复制本次完整代码块，重新复制提示词不会重置 15 分钟计时。 |
| AI 漏了标记或等待超时 | 从提示栏点「手动导入」或按 `Ctrl + I`，粘贴并检查原文。若标记损坏，先去掉传输注释，保留完整 Markdown。 |
| 回复太长 | 在「归档」选择文件备用，按原名下载到系统下载目录，再复制单行定位指令。若文件改名，可拖入预览。单次上限 2 MiB。 |
| 桌面能搜到，Codex 找不到 | 先在集成面板对照两个路径。切换桌面资料库不会同步改写 Codex 配置。 |
| 想卸载 | 若不再使用技能，先在集成面板卸载本程序管理的技能，再到 Windows「设置 → 应用 → 安装的应用」卸载 AI Records。单文件版只需退出后移走 EXE。 |

## 隐私与备份

- 只有手动开启接收后才检查新复制的文本。成功接收、超时、切库、关闭或主动停止后结束。AR 不后台采集聊天。发给外部 AI 的内容由对应服务处理。
- 原件是 Markdown，缓存和备份也是明文。索引与偏好位于 `%LOCALAPPDATA%\AIRecordsDesk`。可从「… → 资料库管理」关闭并清除当前库的检索缓存。
- 卸载桌面版保留资料、偏好和独立 Codex 环境。迁移前请备份整个资料库，包含附件和隐藏目录。

[桌面操作与构建](docs/desktop.md) · [手动安装与移除技能](docs/codex.md#安装与维护) · [标准 Markdown](desk/assets/example.md)
