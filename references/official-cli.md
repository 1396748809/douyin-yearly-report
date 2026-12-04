# 官方 CLI 接入说明

核对日期：2026-12-04（已实测 douyin-open-cli v1.0.1，真实授权联调通过）。

- 官方安装指南：https://lf-aihub.douyinpic.com/obj/developer/douyin-open-cli/douyin-open-cli-installation-guide.md
- 官方接口使用说明（2026-12-02 生效）：https://lf3-cdn-tos.draftstatic.com/obj/ies-hotsoon-draft/microapp/86028a46-aa98-44d8-96eb-7b6add11cbe9.html

## 实测结论（2026-12-04）

官方 CLI 为 `douyin-open-cli`，已安装并真实授权联调通过。各数据子命令与真实字段如下：

| 数据类型 | 命令 | 真实时间字段 | 能否统计年度行为 |
|---|---|---|---|
| 浏览历史 | `history video` | `ItemDateMap`（video_id → 毫秒浏览时间） | 是（窗口约最近 30 天） |
| 直播观看 | `history live` | `StartTime` / `LatestWatchTimeUs`（微秒） | 是 |
| 评论历史 | `history comment --start-time --end-time` | `comments[].create_time`（秒） | 是 |
| 搜索历史 | `history search --start-time --end-time` | `history_words[].search_time_sec`（秒） | 是（但关键词为加密 `encrypted_query`，无法得明文） |
| 点赞 | `user likes` | `ItemTimeMap`（video_id → 毫秒） | 是 |
| 收藏 | `user favorites` | ❌ 无时间字段 | 否，仅列表快照 |
| 关注 | `user following` | `CreateTimeList`（秒） | 是 |

### 关键约束
- **浏览历史有「浏览时间」**：`history video` 返回 `ItemDateMap`（video_id → 毫秒时间戳），即真实浏览时间，据此生成带时间的 view 事件；`AwemeList` 只带部分视频资料（作者/文案/收藏与点赞标记），按 id 补齐，补不到资料的条目仍保留时间。`BaseInfo.CreateTime` 是视频发布时间，**不能**当作浏览时间（skill 硬约束）。
- **收藏无「收藏时间」**：`user favorites` 仅返回 `ItemIds` + `Items`（详情），无时间字段。
- **搜索词加密**：`history search` 返回 `encrypted_query`（base64 加密），无明文，因此「常搜关键词」榜单无法生成，只统计搜索次数与时间分布。
- **分页**：`history video/live`、`user likes/favorites/following` 用 `--min-time`/`--cursor` 时间游标；`history comment/search` 用 `--start-time`/`--end-time`（必填）。`--count` 上限约 30（默认 20 最安全）。实测 `history video` 的 `Cursor` 不前进（连翻两页返回同一批 `ItemDateMap`），`collect.py` 以「`ItemDateMap` 键集不再增长」为停止条件，不依赖游标。
- **登录**：`auth login --begin` 非阻塞返回二维码 → `--complete` 完成；`auth status` 返回 `logged_in`、`credential_status`、`missing_scopes`。授权 scope 含 `user.video.engagement.records`、`user.live.view.history`、`user.serach.history_words`、`user.following.list` 等，均满足报告所需。

### 采集实现
字段转换已固化在 `scripts/collect.py` 的 `to_normalized()`，Agent 无需现场摸索，直接调用：

```sh
python3 scripts/collect.py --skip-install --year 2026 --raw-dir <临时目录> --out <规范化JSON路径>
```

安装与登录编排也由 `collect.py` 确定性完成（`install_cli()` + `login()`）。官方不可用时，引导用户导入本人 JSON/CSV/官方档案，Agent 自动转换。

此项目仅使用本人数据读取，不使用任何写操作（发布/评论/点赞/取关/私信）。禁止绕过授权、限流及访问控制。遇到权限不足、分页上限、日期截断等情况，标记 partial / unavailable，并生成剩余可用项目。不保存令牌、授权二维码或私信。
