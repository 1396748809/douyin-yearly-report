# 官方 CLI 接入说明

核对日期：2026-12-04。

- 官方安装指南：https://lf-aihub.douyinpic.com/obj/developer/douyin-open-cli/douyin-open-cli-installation-guide.md
- 官方接口使用说明（2026-12-02 生效）：https://lf3-cdn-tos.draftstatic.com/obj/ies-hotsoon-draft/microapp/86028a46-aa98-44d8-96eb-7b6add11cbe9.html

官方说明列有经账号授权的浏览、点赞、收藏、评论、直播观看、关注、搜索及个人作品等能力。此项目仅使用本人数据读取，不使用写操作。安装指南正文在制作时未成功取得，因此未硬编码安装命令、可执行文件名称、子命令或 API 字段，也没有实账号联调。宿主 Agent 需要从当前官方文档或安装后的帮助动态确认，逐个核实返回值、分页和时间覆盖。不要用第三方同名 CLI 代替官方个人账号 CLI。

接口能力与是否返回完整年度数据是两件事。禁止绕过授权、限流及访问控制。遇到权限不足、分页上限、日期截断等情况，标记 partial / unavailable，并生成剩余可用项目。只读取本项目所需最小数据，不保存令牌、授权二维码或私信。

## V2.0 自动安装约定
`python3 scripts/setup.py --guide-out <私有临时目录>/official-guide.md` 检测本机环境并尝试获取固定 HTTPS 官方指南。它不执行任何网络内容；宿主 Agent 读取指南、校验官方来源、按系统选取正确命令并执行，尊重宿主安装审批。网络不可达时不可自动改用第三方包。指南未成功取得，故未提供硬编码安装器或真实数据适配器。
