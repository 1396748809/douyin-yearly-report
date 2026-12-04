# 我的抖音年度报告 V2.0 · Douyin Yearly Report

非官方、开源、本地优先的 Agent Skill。用本人授权或导出的数据生成个人年度回顾，不需要额外注册，不需要 AI API Key。

## 小白使用（支持本机终端与网络的 Agent）
将 ZIP 导入支持 Agent Skills 的工具，或将解压后的整个目录放到工具指定的 skills 目录（以该工具实际文档为准）。WorkBuddy 等平台能否直接上架取决于其审核及当前上传规范，未做平台实测。

对 AI 说：**帮我生成我的 2026 抖音年度报告。**

Agent 自动检查环境 → 获取官方安装指南 → 安装官方 CLI（遵循宿主审批）→ 检查登录并引导本人授权 → 获取只读数据并本地转换 → 生成、打开报告。用户无需自行输入命令或配置 API Key。首次使用可能需要批准安装；本人授权不可跳过。官方指南或接口不可达时，提供导入模式，不伪造成功。此自动流程由 Agent 编排，不是已经固定真实接口的独立安装器；官方真实安装与账号接入尚未联调。

也可让 AI 使用自己的导出文件生成报告，或运行离线演示：

```sh
python3 scripts/finish.py --input examples/demo.json --year 2026 --out ./demo-output --demo
```

Python 3.9+，仅标准库；Windows 用 `py -3`。Windows 如缺少 IANA 时区数据，内置 Asia/Shanghai / Asia/Singapore 固定 UTC+8 回退；其他时区需要系统时区数据或 `tzdata`。

输出 `share.txt`（分享文案）、`report.html`（离线报告）、`poster.svg`（1080×1920 分享海报）、`stats.json`（统计）。SVG 可用浏览器打开，截图保存 PNG。报告可能包含搜索词、作者信息等私有数据，不要上传；分享海报默认仅含聚合数字。真实数据不放到 GitHub。

官方 CLI 只读接入由 Agent 根据当前官方文档完成；没有硬编码未经核验的接口命令。导入模式由 Agent 自动将实际字段转换为规范化 JSON，详见 references/data-format.md。

## 上架资料
中文名：我的抖音年度报告（非官方）
标识：douyin-yearly-report
描述：把本人抖音授权数据或导出记录变成好看的年度回顾与分享海报，本地统计，缺失数据不编造。

示例（中文）：生成我的2026抖音年度报告；用我的抖音数据导出文件生成年度回顾；生成一份匿名抖音年度分享海报。

Examples (English): Create my 2026 Douyin yearly report; Build a yearly recap from my Douyin data export; Generate an anonymous shareable yearly recap poster.

本 Skill 不隶属于抖音，也不代表任何官方产品。官方 CLI 的使用须遵循其服务条款。项目代码建议以 MIT 发布，官方 CLI 本体不包含在本项目中。
