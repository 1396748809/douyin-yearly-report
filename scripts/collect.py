#!/usr/bin/env python3
"""抖音年度报告 · 真实数据采集器（骨架版）。

职责：
1. 检测/安装官方 CLI `douyin-open-cli`（Windows 走 install.ps1，macOS/Linux 走 install.sh）。
2. 编排扫码登录：auth login --begin 展示二维码 → --complete 完成。
3. 读取本人数据（浏览/互动/直播/关注/搜索等），转换成 data-format.md 定义的规范化 JSON。

安全约束：
- 只读，不调用任何写操作（发布/评论/点赞/取关等）。
- 原始响应只写私有本地临时目录，不进入云模型上下文。
- 不保存 token / 二维码 / 私信。

当前状态：
- 环境检测、CLI 安装、登录编排已实现为确定性步骤。
- 「各子命令的真实返回字段 → 规范化 JSON」的转换函数仍为 TODO，
  需在 P1 阶段实测 douyin-open-cli 各子命令的真实返回结构后填实。
  在此之前，collect.py 会把原始响应转存到 --raw-dir 供人工核对，不会伪造字段。
"""

import argparse
import json
import os
import platform
import shutil
import subprocess
import sys
from pathlib import Path
from datetime import datetime, timezone, timedelta
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

def zone(s):
    """时区解析，与 report.py 保持一致的回退逻辑。"""
    try:
        return ZoneInfo(s)
    except ZoneInfoNotFoundError:
        if s in ('Asia/Shanghai', 'Asia/Singapore'):
            return timezone(timedelta(hours=8))
        raise

GUIDE_URL = 'https://lf-aihub.douyinpic.com/obj/developer/douyin-open-cli/douyin-open-cli-installation-guide.md'
INSTALL_URL_POSIX = 'https://lf-aihub.douyinpic.com/obj/developer/douyin-open-cli/install.sh'
INSTALL_URL_WIN = 'https://lf-aihub.douyinpic.com/obj/developer/douyin-open-cli/install.ps1'

CLI_NAME = 'douyin-open-cli'

# kind -> 中文标签（与 report.py 的 KINDS 保持一致）
KINDS = {'view': '浏览', 'like': '点赞', 'favorite': '收藏', 'comment': '评论',
         'search': '搜索', 'live': '直播观看', 'follow': '关注'}

# 官方 CLI 真实子命令（已实测 douyin-open-cli v1.0.1）：
#   浏览历史   -> history video      (无浏览时间，仅视频列表 + Cursor)
#   直播观看   -> history live       (StartTime / LatestWatchTimeUs)
#   评论历史   -> history comment    (需 --start-time/--end-time；comments[].create_time)
#   搜索历史   -> history search     (需 --start-time/--end-time；history_words[].search_time_sec，词为加密 encrypted_query)
#   点赞       -> user likes         (ItemTimeMap: id -> 毫秒时间戳)
#   收藏       -> user favorites     (无时间，仅列表快照)
#   关注       -> user following     (CreateTimeList: 秒时间戳)
# 数据采集命令（command 元组），分页用时间游标。
COLLECT_SPECS = {
    'view':     {'cmd': ('history', 'video'),    'time_field': None},
    'live':     {'cmd': ('history', 'live'),     'time_field': 'LatestWatchTimeUs'},
    'comment':  {'cmd': ('history', 'comment'),  'time_field': 'create_time', 'needs_range': True},
    'search':   {'cmd': ('history', 'search'),   'time_field': 'search_time_sec', 'needs_range': True},
    'like':     {'cmd': ('user', 'likes'),       'time_field': None, 'time_map': 'ItemTimeMap'},
    'favorite': {'cmd': ('user', 'favorites'),   'time_field': None},
    'follow':   {'cmd': ('user', 'following'),   'time_field': None, 'time_list': 'CreateTimeList'},
}


def which_cli():
    """在 PATH 或已知默认位置查找 CLI，返回绝对路径或 None。"""
    p = shutil.which(CLI_NAME)
    if p:
        return p
    home = Path.home()
    if platform.system() == 'Windows':
        candidates = [
            Path(os.environ.get('LOCALAPPDATA', '')) / 'douyin-open-cli' / 'bin' / f'{CLI_NAME}.exe',
            home / '.local' / 'bin' / f'{CLI_NAME}.exe',
        ]
    else:
        candidates = [home / '.local' / 'bin' / CLI_NAME]
    for c in candidates:
        if c.is_file():
            return str(c)
    return None


def run(cmd, timeout=120, check=True):
    """执行命令并返回 (returncode, stdout, stderr)。"""
    r = subprocess.run(cmd, capture_output=True, text=True, encoding='utf-8', errors='replace', timeout=timeout)
    if check and r.returncode != 0:
        raise RuntimeError(f'命令失败 {cmd!r}: {r.stderr.strip() or r.stdout.strip()}')
    return r.returncode, r.stdout, r.stderr


def is_windows():
    return platform.system() == 'Windows'


def detect_env():
    info = {
        'os': platform.system(),
        'arch': platform.machine(),
        'python': sys.version.split()[0],
        'cli': which_cli(),
        'tools': {k: shutil.which(k) for k in ('curl', 'git', 'powershell', 'bash')},
    }
    return info


def install_cli(skills_dir=None):
    """按官方指南安装 douyin-open-cli。返回 CLI 路径。"""
    existing = which_cli()
    if existing:
        print(f'[collect] 已检测到 CLI: {existing}')
        return existing

    print('[collect] 未检测到 douyin-open-cli，开始安装（遵循宿主审批）...')
    if not shutil.which('curl'):
        raise RuntimeError('缺少 curl，无法下载官方安装脚本')

    if is_windows():
        # Windows 官方安装流程：下载 install.ps1 后用 PowerShell 执行
        tmp = Path(os.environ.get('TEMP', '.')) / 'douyin-open-cli-install.ps1'
        _, _, err = run(['curl', '--fail', '--location', '--proto', '=https',
                         '--proto-redir', '=https', INSTALL_URL_WIN, '--output', str(tmp)], check=False)
        if not tmp.is_file() or tmp.stat().st_size == 0:
            raise RuntimeError(f'下载 install.ps1 失败: {err}')
        ps_args = ['powershell.exe', '-NoProfile', '-ExecutionPolicy', 'Bypass', '-File', str(tmp), '-AddToPath']
        if skills_dir:
            ps_args += ['-SkillsDir', str(skills_dir)]
        run(ps_args, timeout=600)
    else:
        tmp_dir = Path('/tmp')
        script = tmp_dir / 'douyin-open-cli-install.sh'
        _, _, err = run(['curl', '--fail', '--location', '--proto', '=https',
                         '--proto-redir', '=https', INSTALL_URL_POSIX, '--output', str(script)], check=False)
        if not script.is_file() or script.stat().st_size == 0:
            raise RuntimeError(f'下载 install.sh 失败: {err}')
        run(['sh', str(script)], timeout=600)

    cli = which_cli()
    if not cli:
        raise RuntimeError('安装后仍无法找到 douyin-open-cli，请检查 PATH（Windows 需重开终端）')
    # 版本自检
    _, out, _ = run([cli, '--version'], check=False)
    print(f'[collect] 安装完成: {cli} ({out.strip()})')
    return cli


def login(cli):
    """扫码登录编排：--begin 展示二维码 → 用户扫码 → --complete。"""
    # 先尝试非阻塞 begin；某些版本可能直接进入登录
    _, out, err = run([cli, 'auth', 'login', '--begin'], check=False)
    print('[collect] 请在抖音官方页面完成扫码授权（二维码路径见下方输出）。')
    print(out or err)
    # 交由宿主 Agent 展示 qr_image_path；这里轮询 --complete
    _, out2, _ = run([cli, 'auth', 'login', '--complete'], check=False)
    return out2


def collect_raw(cli, raw_dir: Path, year: int):
    """按官方子命令读取数据，原始响应转存 raw_dir，返回每类数据的覆盖信息。

    分页策略：官方接口用时间游标（Cursor / min-time / start-time）向下翻页。
    这里按「报告年份」限定采集区间（year-01-01 起），逐页读取直到 HasMore=false
    或游标早于区间下界。每类数据记录覆盖起止与实际状态。
    """
    raw_dir.mkdir(parents=True, exist_ok=True)
    import time as _time
    year_start = int(_time.mktime(_time.strptime(f'{year}-01-01', '%Y-%m-%d')))
    now = int(_time.time())

    result = {}
    for kind, spec in COLLECT_SPECS.items():
        cmd = list(spec['cmd'])
        f = raw_dir / f'{kind}.json'
        pages = []
        cursor = None
        page_count = 0
        max_pages = 50
        while page_count < max_pages:
            args = list(cmd)
            if spec.get('needs_range'):
                args += ['--start-time', str(year_start), '--end-time', str(now)]
            elif cmd != ['history', 'live']:
                # history live 不支持 --min-time，用 --cursor 分页
                args += ['--min-time', str(year_start)]
            args += ['--count', '20']
            if cursor is not None:
                if cmd == ['history', 'live']:
                    args += ['--cursor', str(cursor)]
                else:
                    args += ['--min-time', str(cursor)]
            args += ['--output', 'json']
            code, out, err = run([cli] + args, check=False, timeout=60)
            try:
                data = json.loads(out)
            except json.JSONDecodeError:
                data = None
            if data and data.get('ok') and data.get('data', {}).get('data'):
                inner = data['data']['data']
                pages.append(inner)
                has_more = inner.get('HasMore') or inner.get('has_more')
                # 提取下一页游标
                nxt = inner.get('Cursor') or inner.get('cursor') or inner.get('next_cursor')
                if not has_more or nxt is None:
                    break
                cursor = nxt
            else:
                # 记录错误后停止该类别
                if pages:
                    break
                f.write_text(out, encoding='utf-8')
                result[kind] = {'status': 'failed', 'error': (err or out)[:200]}
                break
            page_count += 1
        if pages:
            # 保存最后一页原始数据供调试（不保存全部，避免私有数据过多落盘）
            f.write_text(json.dumps(pages[-1], ensure_ascii=False, indent=2), encoding='utf-8')
            result[kind] = {'status': 'ok', 'pages': len(pages)}
        elif kind not in result:
            result[kind] = {'status': 'empty'}
    result['_raw_dir'] = str(raw_dir)
    return result, pages_by_kind(raw_dir, result)


def pages_by_kind(raw_dir: Path, result):
    """从 raw_dir 重新读取各 kind 的原始数据页，供 to_normalized 使用。"""
    pages = {}
    for kind in COLLECT_SPECS:
        f = raw_dir / f'{kind}.json'
        if f.is_file():
            try:
                pages[kind] = json.loads(f.read_text(encoding='utf-8'))
            except json.JSONDecodeError:
                pages[kind] = None
    return pages


def _ms_to_iso(ms, tz):
    """时间戳 -> ISO 字符串（含时区）。自动识别秒/毫秒/微秒。

    经验值：当前 Unix 秒约 1.7e9，毫秒约 1.7e12，微秒约 1.7e15。
    """
    try:
        ms = int(ms)
    except (TypeError, ValueError):
        return None
    if ms > 1e14:      # 微秒（~1.7e15）
        ms = ms // 1000000
    elif ms > 1e11:    # 毫秒（~1.7e12）
        ms = ms // 1000
    try:
        return datetime.fromtimestamp(ms, timezone.utc).astimezone(zone(tz)).isoformat()
    except (ValueError, OverflowError, OSError):
        return None


def to_normalized(pages, year: int, tz: str, raw_dir: Path):
    """把官方 CLI 真实响应转成 data-format.md 的规范化 JSON（已实测字段）。

    时间语义（实测 douyin-open-cli v1.0.1）：
    - 浏览 history video：无浏览时间，仅能作为「浏览列表快照」，不生成带时间的 view 事件。
    - 直播 history live：StartTime / LatestWatchTimeUs 为真实观看时间。
    - 评论 history comment：comments[].create_time 为真实评论时间。
    - 搜索 history search：history_words[].search_time_sec 为真实搜索时间，但关键词是加密
      encrypted_query，无法得到明文，因此只统计搜索次数/时间，不做关键词榜。
    - 点赞 user likes：ItemTimeMap {video_id: 毫秒时间戳} 为真实点赞时间。
    - 收藏 user favorites：无时间字段，仅列表快照。
    - 关注 user following：CreateTimeList 为真实关注时间。
    """
    events = []
    coverage = {}
    snapshots = {}

    # 直播观看
    live_pages = pages.get('live')
    if live_pages is not None:
        rooms = live_pages.get('RoomInfo', [])
        for r in rooms:
            if not isinstance(r, dict):
                continue
            at = r.get('LatestWatchTimeUs') or r.get('StartTime')
            ts = _ms_to_iso(at, tz) if at is not None else None
            events.append({
                'kind': 'live',
                'event_id': str(r.get('Id', '')),
                'target_id': str(r.get('Id', '')),
                'at': ts,
                'author': r.get('OwnerNickName', ''),
                'author_id': r.get('OpenOwnerUserId', ''),
            })
        coverage['live'] = {'status': 'partial' if rooms else 'unavailable',
                            'start': f'{year}-01-01', 'end': None,
                            'note': '仅返回近期直播观看记录'}

    # 评论历史
    comment_pages = pages.get('comment')
    if comment_pages is not None:
        comments = comment_pages.get('comments', [])
        for c in comments:
            if not isinstance(c, dict):
                continue
            at = _ms_to_iso(c.get('create_time'), tz) if c.get('create_time') is not None else None
            events.append({
                'kind': 'comment',
                'event_id': str(c.get('cid', '')),
                'target_id': str(c.get('aweme_id', '')),
                'at': at,
                'query': c.get('text', ''),
            })
        coverage['comment'] = {'status': 'partial' if comments else 'unavailable',
                               'start': f'{year}-01-01', 'end': None,
                               'note': '评论内容仅本地私有统计，不进入分享海报'}

    # 搜索历史（关键词加密，只保留时间与次数，不存明文）
    search_pages = pages.get('search')
    if search_pages is not None:
        for uw in search_pages.get('user_history_words', []):
            for hw in uw.get('history_words', []):
                if not isinstance(hw, dict):
                    continue
                at = _ms_to_iso(hw.get('search_time_sec'), tz) if hw.get('search_time_sec') is not None else None
                events.append({
                    'kind': 'search',
                    'event_id': None,
                    'at': at,
                    'query': '',  # 官方返回加密词，不留明文
                })
        coverage['search'] = {'status': 'partial' if search_pages.get('user_history_words') else 'unavailable',
                              'start': f'{year}-01-01', 'end': None,
                              'note': '官方接口返回加密搜索词，仅统计次数与时间分布'}

    # 点赞
    like_pages = pages.get('like')
    if like_pages is not None:
        time_map = like_pages.get('ItemTimeMap', {}) or {}
        item_ids = like_pages.get('ItemIds', []) or []
        # AwemeList 提供视频详情（作者/分类等）
        aweme_by_id = {}
        for a in like_pages.get('AwemeList', []) or []:
            bid = (a.get('ItemInfo', {}).get('BaseInfo', {}) or {}).get('Id')
            if bid is not None:
                aweme_by_id[str(bid)] = a
        for vid in item_ids:
            vid_s = str(vid)
            ms = time_map.get(vid_s) or time_map.get(vid)
            at = _ms_to_iso(ms, tz) if ms is not None else None
            aw = aweme_by_id.get(vid_s, {})
            author = ''
            author_id = ''
            ru = aw.get('RelatedUserInfo', {}) or {}
            if ru:
                first = next(iter(ru.values()))
                author = (first.get('BaseInfo', {}) or {}).get('Nickname', '')
                author_id = (first.get('BaseInfo', {}) or {}).get('OpenId', '')
            events.append({
                'kind': 'like',
                'event_id': vid_s,
                'target_id': vid_s,
                'at': at,
                'author': author,
                'author_id': author_id,
            })
        coverage['like'] = {'status': 'partial' if item_ids else 'unavailable',
                            'start': f'{year}-01-01', 'end': None,
                            'note': '基于 ItemTimeMap 真实点赞时间'}

    # 收藏（无时间，仅快照）
    fav_pages = pages.get('favorite')
    if fav_pages is not None:
        fav_ids = fav_pages.get('ItemIds', []) or []
        snapshots['favorite'] = {'count': len(fav_ids), 'as_of': _ms_to_iso(fav_pages.get('Cursor'), tz) or '未知'}
        coverage['favorite'] = {'status': 'partial' if fav_ids else 'unavailable',
                                'start': f'{year}-01-01', 'end': None,
                                'note': '官方接口不返回收藏时间，仅作列表快照'}

    # 关注
    follow_pages = pages.get('follow')
    if follow_pages is not None:
        users = follow_pages.get('Users', []) or []
        create_times = follow_pages.get('CreateTimeList', []) or []
        for i, u in enumerate(users):
            if not isinstance(u, dict):
                continue
            base = (u.get('UserInfo', {}).get('BaseInfo', {}) or {})
            at = _ms_to_iso(create_times[i], tz) if i < len(create_times) else None
            events.append({
                'kind': 'follow',
                'event_id': str(base.get('OpenId', '')),
                'target_id': str(base.get('OpenId', '')),
                'at': at,
                'author': base.get('Nickname', ''),
                'author_id': base.get('OpenId', ''),
            })
        snapshots['follow'] = {'count': len(users), 'as_of': _ms_to_iso(follow_pages.get('Cursor'), tz) or '未知'}
        coverage['follow'] = {'status': 'partial' if users else 'unavailable',
                              'start': f'{year}-01-01', 'end': None,
                              'note': '基于 CreateTimeList 真实关注时间'}

    # 浏览历史：无浏览时间，只能作为快照，不生成带时间的 view 事件
    view_pages = pages.get('view')
    view_snapshot = None
    if view_pages is not None:
        aweme_list = view_pages.get('AwemeList', []) or []
        view_snapshot = len(aweme_list)
        snapshots['view'] = {'count': view_snapshot,
                             'as_of': _ms_to_iso(view_pages.get('Cursor'), tz) or '未知'}
        coverage['view'] = {'status': 'partial' if aweme_list else 'unavailable',
                            'start': f'{year}-01-01', 'end': None,
                            'note': '官方接口不返回浏览时间，无法统计年度浏览行为，仅作近期浏览列表快照'}

    return {
        'source': f'douyin-open-cli v1.x (raw: {raw_dir})',
        'coverage': coverage,
        'events': events,
        'snapshots': snapshots,
    }


def main():
    p = argparse.ArgumentParser(description='抖音年度报告数据采集器')
    p.add_argument('--raw-dir', type=Path, default=None, help='原始响应输出目录（默认系统临时目录）')
    p.add_argument('--out', type=Path, default=None, help='规范化 JSON 输出路径')
    p.add_argument('--year', type=int, default=None, help='报告年份')
    p.add_argument('--tz', default='Asia/Shanghai')
    p.add_argument('--skills-dir', type=Path, default=None, help='安装官方 Skill 的目标目录')
    p.add_argument('--skip-install', action='store_true', help='跳过安装，仅用现有 CLI')
    a = p.parse_args()

    from datetime import datetime
    year = a.year or datetime.now(zone(a.tz)).year

    env = detect_env()
    print('[collect] 环境:', json.dumps(env, ensure_ascii=False))

    cli = which_cli() if a.skip_install else install_cli(a.skills_dir)
    if not cli:
        print('[collect] 无可用 CLI，请先按官方指南手动安装 douyin-open-cli。', file=sys.stderr)
        return 2

    # 登录状态检测；未登录则扫码（由宿主 Agent 编排展示二维码）
    login(cli)

    raw_dir = a.raw_dir or (Path(os.environ.get('TEMP', '.')) / 'douyin-yearly-report-raw')
    result, pages = collect_raw(cli, raw_dir, year)
    print('[collect] 采集结果:', json.dumps(result, ensure_ascii=False, indent=2))

    if a.out:
        norm = to_normalized(pages, year, a.tz, raw_dir)
        a.out.parent.mkdir(parents=True, exist_ok=True)
        a.out.write_text(json.dumps(norm, ensure_ascii=False, indent=2), encoding='utf-8')
        print(f'[collect] 规范化 JSON 已写入: {a.out.resolve()}')
        # 简要提示覆盖情况
        for k, c in norm['coverage'].items():
            print(f'  - {KINDS.get(k, k)}: {c.get("status")} ({c.get("note","")})')
    return 0


if __name__ == '__main__':
    sys.exit(main())
