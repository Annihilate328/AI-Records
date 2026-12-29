<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/ai-records-dark.svg">
    <img src="docs/ai-records.svg" width="300" alt="AI Records">
  </picture>
</p>

<h1 align="center">把 AI 对话存成随时能查的 Markdown</h1>

<p align="center">在原对话里让 AI 整理，复制一次结果，保存到自己的电脑。<br>以后可以离线搜索、对比版本，也可以用其他编辑器打开原件。</p>

<p align="center"><strong><a href="https://github.com/Annihilate328/AI-Records/releases/download/v1.6.4/AI-Records-Setup-v1.6.4-Windows-x64.exe">下载 Windows 安装器</a></strong>　·　<a href="https://github.com/Annihilate328/AI-Records/releases/download/v1.6.4/AI-Records-Desktop-v1.6.4-Windows-x64.exe">免安装版</a>　·　<a href="https://github.com/Annihilate328/AI-Records/releases/tag/v1.6.4">发行说明与校验值</a></p>

<p align="center">Windows x64 · 正式版 V1.6.4 · 桌面版无需 Python 或 Codex</p>

![搜索“咖啡 水温”，在右侧阅读找到的记录](docs/releases/v1.6.2/found.png)

[第一次归档](#第一次归档) · [查找与续存](#查找与续存) · [专题与资料整理](#专题与资料整理) · [删除与恢复](#删除与恢复) · [手动导入](#手动导入) · [Codex 技能](#codex-技能) · [备份与迁移](#备份与迁移)

> **V1.6.4 新增**　直接在专题里加入、移出资料，或批量整理收藏和本机标签。[查看更新说明](docs/releases/v1.6.4/README.md)

## 第一次归档

**先选好存放资料的文件夹。** 安装后打开「AI 知识库」，创建资料库或选择已有的 Markdown 文件夹。程序会读取子目录，建议单独建一个文件夹，和程序安装目录分开放。以后按 `Ctrl + O` 可以换库。

只想看看效果？首次启动点「先体验示例库」，按 `Ctrl + K` 搜索 `咖啡 93`。示例库只读，保存自己的对话前请切回个人资料库。

### 1. 在 AI Records 复制提示词

打开目标资料库，点 **复制归档提示词**，或按 `Ctrl + Shift + P`。首次使用时确认接收范围。顶部会显示目标资料库和剩余时间，保持程序运行即可。

### 2. 回到要保存的原对话

粘贴整段提示词并发送。普通 ChatGPT 对话可以直接用这一步，无需改自定义指令或安装插件。AI 会根据它能看到的内容整理出 Markdown，长对话中的早期决定和图片细节请特别核对。

### 3. 复制 AI 回复中的代码块

核对内容后，点**代码块右上角的复制按钮**，保留从 `AR:IMPORT` 到 `AR:END` 的完整内容。无需再粘贴。回到 AI Records 查看保存结果，如果出现预览，确认保存方式即可。

**怎么确认保存成功？** 阅读页会显示刚保存的记录。点「打开所在位置」可以看到按月份存放的 `.md` 文件。AI 回复中的分类会成为标签。

<details>
<summary>查看首次选库、等待接收和保存成功的界面</summary>

![选择或创建资料库](docs/releases/v1.6.2/setup.png)
![等待接收时确认目标位置和剩余时间](docs/releases/v1.6.2/waiting.png)
![保存后的阅读页](docs/releases/v1.6.2/saved.png)

</details>

## 查找与续存

按 `Ctrl + K`，输入还记得的几个词，例如 `咖啡 水温`。多个词需要出现在同一版本里。想找上次修改前的数据，取消勾选「仅最新版」，打开结果后切换历史版本查看差异。

继续聊完后，再按上面的步骤归档一次。假设上次记录的是 92°C，这次调整到了 90°C，可以这样处理。

| 这次的内容 | 选择 | 保存结果 |
| --- | --- | --- |
| 和上次完全相同 | 直接打开已有记录 | 保留一份 |
| 同一份配方，水温有调整 | 「查看差异」→「保存为新版本」→「保存新版本」 | 两版都能查到 |
| 标题相同，实际是另一款咖啡 | 「另存为独立主题」→「确认另存」 | 两个主题分别管理 |

若出现多个同名候选，先按编号和版本核对目标。拿不准时可以取消，原文件保持不变。

<details>
<summary>查看同名记录的保存选项</summary>

![对照已有记录，选择续存或另存](docs/releases/v1.6.2/choice.png)

</details>

## 专题与资料整理

专题是资料库里的分组。一条资料可以属于多个专题，同一主题的所有版本共用专题归属。整理分组、收藏或本机标签时，原始 Markdown 保持不变。

| 想做什么 | 从哪里操作 |
| --- | --- |
| 建一个空专题 | 点侧栏「新建专题」，输入名称。不会自动加入当前阅读的资料 |
| 加入已有资料 | 打开专题 →「加入资料」。可在全库中搜索，勾选一条或多条后确认。已有成员会自动排除 |
| 移出资料 | 打开专题 →「移出资料」，或右键记录选「移出当前专题」。其他专题、原文件和历史版本都保留 |
| 重命名或删除专题 | 选「管理 ▾」或侧栏专题旁的「…」。删除专题只会解除该组的关联，不会把资料送进回收站 |
| 一次整理一条资料 | 点阅读页标题旁的「整理」。可修改收藏、勾选多个专题、创建专题或修改本机标签 |
| 批量整理 | 在资料列表底部点击「批量整理」，选择操作后勾选资料。全选只勾选当前结果，换关键词会保留此前的勾选。用「清空勾选」重新选择 |

本机标签可以参与搜索。移除本机标签不会删除写在原件中的标签。分组和收藏按资料库路径分别保存，单独复制 Markdown 不会迁移这些设置。

<details>
<summary>查看专题、单条和批量整理界面</summary>

![在专题中加入和移出资料](docs/releases/v1.6.4/projects.png)
![管理单条记录的所属专题、收藏和本机标签](docs/releases/v1.6.4/record.png)
![筛选结果中的批量整理](docs/releases/v1.6.4/batch.png)

</details>

## 删除与恢复

在记录列表中右键，或打开阅读页的「更多」。删除前会显示涉及的主题、版本范围和文件数，默认选中「取消」。

| 想保留什么 | 怎么操作 |
| --- | --- |
| 整个主题都不再需要 | 选「移入回收站」或「整个主题移入回收站」 |
| 只想撤掉最新版 | 打开最新版，选「仅移走最新版」 |
| 共四版，只保留前两版 | 打开 V3，选「移走 V3 至 V4」。后续版本依赖前版校验，不能单独抽掉中间一版 |
| 清理多个主题 | 先搜索或筛选，右键「批量删除」，勾选主题。每个勾选项包含全部版本 |

**误删后怎么找回？** 打开侧栏「回收站」，按时间选中批次，核对下方的文件清单，点「恢复到原位置」。恢复按整批执行，遇到同名文件时停止，不会覆盖。分几次移走的历史版本，请从低版本开始恢复。

回收站不会定时清空。选择「彻底删除」并确认后，整批文件无法从应用恢复。外部附件、导出副本和已有备份仍会保留。

<details>
<summary>查看批量选择和回收站界面</summary>

![批量选择时核对主题和文件数](docs/releases/v1.6.3/batch.png)
![选中回收站批次，核对版本与原路径](docs/releases/v1.6.3/trash.png)

</details>

## 手动导入

已有 Markdown 文件可以直接拖进窗口。要从剪贴板导入，按 `Ctrl + I`，粘贴后检查预览再确认。单次文件上限为 2 MiB。[查看 Markdown 示例](desk/assets/example.md)

<details>
<summary>复制后没有入库、回复太长或搜不到旧记录？</summary>

| 遇到的情况 | 可以这样处理 |
| --- | --- |
| 复制后没反应 | 查看顶部是否还在等待。重新复制本次回复的完整代码块。重复复制提示词不会延长 15 分钟的接收时间 |
| 已超时，或 AI 漏了标记 | 用 `Ctrl + I` 手动导入。若传输标记残缺，去掉首尾传输注释，保留 Markdown 正文和文件头 |
| 回复太长，代码块被截断 | 在「归档」里选「文件备用」，将生成的 Markdown 按原名下载到系统下载目录，再复制单行 `AR:FILE` 指令。若文件改过名，直接拖入预览 |
| 搜不到旧记录 | 核对当前资料库，点「全部资料」清除筛选，取消「仅最新版」。在外部改过文件时按 `F5` 刷新 |

</details>

## Codex 技能

<details>
<summary>可选安装 · 在本机 Codex 中保存和查找讨论</summary>

如果经常在本机 Codex 里工作，可以选装两个手动技能。普通 ChatGPT 对话继续使用[归档提示词](#第一次归档)。

准备好 Python 3.14 和 Codex CLI，打开目标资料库，选择「… → Codex 集成 → 安装或修复」。安装会联网下载依赖并注册本地 MCP。完成后完全退出并重启 Codex，在新对话里先运行自检。

| 在本机 Codex 输入 | 用途 |
| --- | --- |
| `$find-discussion 自检` | 检查当前会话能否使用技能 |
| `$save-discussion` | 保存当前讨论 |
| `$find-discussion 手冲咖啡 仅结论` | 从已保存的记录中查找结论 |
| `$find-discussion 继续讨论 手冲咖啡` | 找回上下文并继续讨论 |

桌面切库不会自动修改 Codex 的保存位置。两边结果不一致时，先在集成面板核对资料库路径。[安装、修复与移除技能](docs/codex.md)

</details>

## 备份与迁移

- **日常备份**　打开「… → 资料库管理 → 备份全部 Markdown 到 ZIP」。这份备份不含回收站。
- **换电脑或换硬盘**　退出程序，复制整个资料库，包括附件和隐藏目录。回收站位于库内的 `.ar-trash`。重新打开程序，按 `Ctrl + O` 选择新目录。
- **隐私**　只有主动开启接收后，程序才会在 15 分钟内检查新复制的文本。普通文本不会保存或上传。接收成功、切库、关闭程序或手动停止都会结束接收。发送给 AI 的内容由对应服务处理。
- **本机数据**　Markdown、回收站、备份和搜索缓存均为明文。索引与偏好位于 `%LOCALAPPDATA%\AIRecordsDesk`，可在「资料库管理」关闭并清除当前库的索引缓存。

<details>
<summary>安装位置、离线包、校验、升级与卸载</summary>

安装器只为当前用户安装。默认程序目录为 `%LOCALAPPDATA%\Programs\AI Records`，可改到其他本机固定磁盘。升级前先备份资料库、退出旧版，选择原安装位置。

需要手册和示例时，下载 [Windows 完整 ZIP](https://github.com/Annihilate328/AI-Records/releases/download/v1.6.4/AI-Records-v1.6.4-Windows-x64.zip)，全部解压后运行安装器或 `AI知识库.exe`。GitHub 自动打包的 Source code 仅含源码。

当前安装器未签名。下载后可在 PowerShell 运行以下命令，并与[同版 SHA256SUMS.txt](https://github.com/Annihilate328/AI-Records/releases/download/v1.6.4/SHA256SUMS.txt) 对照。

```powershell
Get-FileHash .\AI-Records-Setup-v1.6.4-Windows-x64.exe -Algorithm SHA256
```

卸载前若不再使用 Codex 技能，先从集成面板移除。安装版可从 Windows「设置 → 应用 → 安装的应用」卸载，免安装版退出后移走 EXE 即可。资料库和偏好会保留。

</details>

[桌面操作与构建手册](docs/desktop.md) · [Codex 集成指南](docs/codex.md) · [全部发行版本](https://github.com/Annihilate328/AI-Records/releases)
