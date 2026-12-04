# 我的抖音年度报告 V2.0 · Douyin Yearly Report

非官方、开源、本地优先的 Agent Skill。用本人授权或导出的数据生成个人年度回顾，不需要额外注册，不需要 AI API Key。

## 一句话安装 + 一句话使用

**安装**（在任意支持 Agent Skills 的 AI 工具里，对 AI 输入）：

```
安装 https://github.com/paipiange/douyin-yearly-report
```

AI 会自动把本仓库装到该工具的 skills 目录；也可手动安装：

```sh
# macOS / Linux
bash install.sh

# Windows（PowerShell）
powershell -NoProfile -ExecutionPolicy Bypass -File .\install.ps1

# 或手动指定目录
bash install.sh ~/.workbuddy/skills        # WorkBuddy
bash install.sh ~/.claude/skills           # Claude Code
bash install.sh ~/.codex/skills            # Codex
```

**使用**（安装后，对 AI 说）：

```
生成我的抖音年度报告
```

Agent 自动：检查环境 → 安装官方 CLI（`douyin-open-cli`，遵循宿主审批）→ 扫码登录并引导本人授权 → 只读采集浏览/点赞/收藏/评论/搜索/直播/关注数据 → 本地转换 → 生成并打开报告。用户无需自行输入命令或配置 API Key。

> **当前进度**：环境准备、官方 CLI 安装、扫码登录、真实数据采集、报告渲染已全部联调通过（官方 CLI `douyin-open-cli` v1.0.1 实账号验证）。首次使用需批准安装；本人授权不可跳过。受官方接口限制，浏览历史虽有真实「浏览时间」（`ItemDateMap`）但只有最近约 30 天窗口、收藏无收藏时间、搜索词为加密，覆盖不足的类别会如实标注「覆盖不完整」，不编造数据。

## 离线演示 / 导入模式

也可让 AI 使用自己的导出文件生成报告，或运行离线演示：

```sh
python3 scripts/finish.py --input examples/demo.json --year 2026 --out ./demo-output --demo
```

Python 3.9+，仅标准库；Windows 用 `py -3`。Windows 如缺少 IANA 时区数据，会尝试 `tzdata`，仍失败则回退已知时区固定偏移或 UTC，不会崩溃。

输出 `share.txt`（分享文案）、`report.html`（离线报告）、`poster.svg`（1080×1920 分享海报）、`stats.json`（统计）。SVG 可用浏览器打开，截图保存 PNG。报告可能包含搜索词、作者信息等私有数据，不要上传；分享海报默认仅含聚合数字。真实数据不放到 GitHub。

官方 CLI 只读接入已固化在 `scripts/collect.py`（实测 douyin-open-cli v1.0.1），Agent 直接调用脚本即可，无需现场摸索。导入模式由 Agent 自动将实际字段转换为规范化 JSON，详见 references/data-format.md。

> **数据覆盖提示**：抖音官方接口只返回**近期**数据（实测点赞仅能回溯最近 1-2 天、关注约 10 天、直播与浏览约 1 个月），无法做真正的「全年」统计。报告会如实标注实际覆盖起点，并提示「近期回顾」而非「年度报告」。

## 跨天累积（快照模式）

上面那条接口限制绕不过去，但可以**每天存一次**，把多天真实观测到的记录合并起来，让可统计的窗口从几天逐步拉长——不补造任何时间，只累计接口真的返回过的记录：

```sh
python3 scripts/snapshot.py --collect --dir snapshots      # 每天跑一次（需已登录）
python3 scripts/merge.py --dir snapshots --out merged.json  # 出报告前合并
python3 scripts/finish.py --input merged.json --out ./report --year 2026
```

`merged.json` 与 `collect.py --out` 格式完全一致，报告侧无需改动。合并后各类别仍标 `partial`（快照只是把窗口拉长，不是核验过全年），收藏依旧因接口不给行为时间而只提供列表规模（浏览有真实浏览时间，正常作为带时间的事件累计）。已配好 cron 与 Windows 计划任务模板、去重口径和排查方法：详见 references/snapshots.md。

`snapshots/` 与 `merged.json` 是私有数据（含点赞对象、评论内容、搜索词），已在 `.gitignore` 中排除，不要提交。

## 上架资料
中文名：我的抖音年度报告（非官方）
标识：douyin-yearly-report
描述：把本人抖音授权数据或导出记录变成好看的年度回顾与分享海报，本地统计，缺失数据不编造。

示例（中文）：生成我的2026抖音年度报告；用我的抖音数据导出文件生成年度回顾；生成一份匿名抖音年度分享海报。

Examples (English): Create my 2026 Douyin yearly report; Build a yearly recap from my Douyin data export; Generate an anonymous shareable yearly recap poster.

## 作者与许可
作者：[paipiange](https://github.com/paipiange) · 仓库：https://github.com/paipiange/douyin-yearly-report

本 Skill 不隶属于抖音，也不代表任何官方产品。官方 CLI 的使用须遵循其服务条款。项目以 MIT 许可发布，官方 CLI 本体不包含在本项目中。
