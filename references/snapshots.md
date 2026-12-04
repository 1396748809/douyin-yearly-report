# 快照累积：把「近期回顾」做成真正的跨月统计

## 为什么要多这一步

抖音开放平台只返回**近期**记录。实测单次采集能拿到的跨度大致是：

| 类别 | 单次能回溯 |
|---|---|
| 点赞 | 1~2 天 |
| 关注 | 约 10 天 |
| 直播观看 | 约 1 个月 |
| 评论 / 搜索 | 更短，且受接口分页上限约束 |
| 浏览 | 约 1 个月（`ItemDateMap` 给真实浏览时间，可直接进事件） |
| 收藏 | 只有列表快照，没有行为时间 |

所以「跑一次就出年度报告」在数据上不成立：一次采集拿到的是一周内的一条时间带，不是一年。

唯一不违反「不编造数据」的补法，是**每次真实看到的记录都按天存档**，跨天按稳定 ID 去重后累计。
快照里只有本次接口真实返回的记录，没有任何一条是推出来、补出来、按均值摊出来的。

两个脚本就干这件事，分开是为了让「采集」和「合并」各自可单测、可重跑：

| 脚本 | 作用 | 产物 |
|---|---|---|
| `scripts/snapshot.py` | 把一次采集结果存档，同日重跑只累加 | `snapshots/YYYY-MM-DD.json` |
| `scripts/merge.py` | 把多份快照按 ID 去重合并成一份规范化 JSON | `merged.json` |

合并产物格式与 `collect.py --out` 完全一致，可以直接喂给 `finish.py`，报告侧不需要改任何东西。

## 每天存一次

### 手动

```sh
# 存档一份已有的规范化 JSON（collect.py --out 的产物，或你自己的导出转换结果）
python3 scripts/snapshot.py --input collected.json --dir snapshots

# 现场采集一次并直接存档（需已扫码登录；不会触发安装）
python3 scripts/snapshot.py --collect --dir snapshots --year 2026
```

Windows 用 `py -3` 代替 `python3`。`--date` 可以补存历史采集文件（`--date 2026-11-30`），
`--tz` 默认 `Asia/Shanghai`，`--date` 不给就按该时区的今天。

同日重复运行**不会覆盖**：同一事件只保留第一次出现的那条，`runs` 计数加一；
本次某类抓取失败时，保留上次的覆盖结论与列表规模，不会把已有数字擦成「未获取」。

### Linux / macOS（cron）

```cron
0 4 * * * cd /path/to/douyin-yearly-report && python3 scripts/snapshot.py --collect --dir snapshots >> snapshots/run.log 2>&1
```

选凌晨是因为采集要扫码态仍在有效期内的 CLI 会话；`run.log` 每天可看一眼有没有回报错。

### Windows（计划任务）

仓库根目录放一个 `run-snapshot.cmd`（内容见下，**保持纯 ASCII**，避免代码页问题）：

```bat
@echo off
cd /d "%~dp0"
py -3 scripts\snapshot.py --collect --dir snapshots >> snapshots\run.log 2>&1
```

注册每天 04:00 执行：

```bat
schtasks /Create /TN "douyin-yearly-report-snapshot" /TR "\"C:\path\to\douyin-yearly-report\run-snapshot.cmd\"" /SC DAILY /ST 04:00 /F
```

路径必须写绝对路径；改时间用 `schtasks /Change /TN "douyin-yearly-report-snapshot" /ST 05:30`，
删掉用 `schtasks /Delete /TN "douyin-yearly-report-snapshot" /F`。
想立刻验证一次：`schtasks /Run /TN "douyin-yearly-report-snapshot"`，然后看 `snapshots\run.log`。

## 合并并出报告

```sh
python3 scripts/merge.py --dir snapshots --out merged.json
python3 scripts/finish.py --input merged.json --out ./report --year 2026
```

`merge.py` 会打印它实际做了多少事，例如：

```
[merge] 快照 2 次：2026-12-04 2026-12-05
[merge] 去重后事件 120 条（折叠跨快照重复 119 条）  点赞 20 · 评论 20 · 搜索 20 · 直播观看 40 · 关注 20
[merge] 覆盖起点最早 2026-02-04，观测至 2026-12-05；全部类别标 partial（合并数据不构成全年完整覆盖）
```

「折叠跨快照重复」是正常的：同一条记录被两天各看到一次，就是一次行为。这个数字大不代表出错。

## 合并口径（重要）

**去重**：有真实发生时间的类别（浏览/点赞/评论/搜索/直播观看/关注）按 `event_id` 去重，没有则按
`类别 + 时间 + 对象` 三元组。时间不同的两条视为两次行为，不合并。保留第一次看到的那条记录与
它的原始时间，另附 `first_seen`（首次出现在哪天的快照）与 `snapshots_seen`（被几天看到）。

**不补时间**：收藏只有列表快照，官方不给行为时间。这类记录**绝不补造时间**，只按对象 ID
记首次观测日期；报告里仍标「缺时」，只有列表规模进快照卡（「收藏快照：40 条（2026-12-04）」）。
浏览不在此列：`ItemDateMap` 给出真实浏览时间，浏览事件按时间进 `events`，不写快照。

**永久 partial**：`coverage` 逐类重算，起点取该类真实记录的最早日期（无时间的类别取首次观测到
列表快照的日期），终点取最后一次快照日期；`status` **一律 `partial`**，绝不标 `complete`。
合并只是把窗口拉长，不等于核验过全年完整覆盖，报告顶部那句「并非完整全年回顾」会照常显示。

**可重复**：同一组快照反复运行，输出逐字节一致（按时间排序，无随机、无本机绝对路径）。

## 单跑对照

怀疑合并结果不对时，先拿单独一份快照跑一遍做对照：

```sh
python3 scripts/finish.py --input snapshots/2026-12-04.json --out ./report-single --year 2026
```

合并版比单跑版多出来的条数，应当等于跨天新增的那部分；如果合并版反而更少，检查 `--dir` 是不是
指到了别的目录，或者快照日期有没有被 `--date` 写错。

已知的两个正常现象，不必当 bug 查：

- **搜索类 `uncertain_dedup` 等于搜索总数**：这是 `report.py` 对加密搜索词的原有口径，
  搜索词无法解密、无法判定重复，单跑时也是这个数，不是合并引入的。
- **收藏在报告正文与海报里显示「未获取有效记录」**：`report.py` 对「没有行为时间的类别」
  的既有处理；快照卡会另行给出列表条数与观测日，两者并存是设计如此。浏览已有真实时间，不出这一现象。

## 数据安全

`snapshots/` 与 `merged.json` 是**本机私有数据**：里面有点赞对象、评论内容、搜索词、作者 ID。

- 已在 `.gitignore` 中排除（`snapshots/`、`merged.json`、`snapshots/run.log`），不要强行 `git add -f`。
- 不要把这些文件贴进 issue、分享给别人，或上传到任何在线磁盘。
- 分享海报（`poster.svg`）默认只含聚合数字，可以发；`report.html` 与 `stats.json` 含明细，不要发。

## 排查

| 现象 | 原因与处理 |
|---|---|
| `[merge] ... 下没有 YYYY-MM-DD.json 快照`，退出码 2 | 快照目录空或指错了，先跑 `snapshot.py`，并检查 `--dir` |
| 只有一份快照也能合并 | 等价于单跑，会正常输出，`折叠跨快照重复 0 条` |
| `--collect` 报 `collect.py 退出码 N，未生成快照` | 采集失败（多为未登录/授权过期），此时不会写入任何快照，修好登录后重跑 |
| 同日两次采集条数翻倍 | 不该发生：`snapshot.py` 与 `merge.py` 都对无 `event_id` 的记录按 `类别+时间+对象` 做了兜底去重；若出现请附 `run.log` 报 issue |
| 快照文件已存在但无法解析 | 脚本会直接报错退出，不覆盖；先手工检查或改名备份该文件 |
