#!/usr/bin/env python3
"""抖音年度报告 · 真实数据采集器。

职责：
1. 检测/安装官方 CLI `douyin-open-cli`（Windows 走 install.ps1，macOS/Linux 走 install.sh）。
2. 编排扫码登录：auth login --begin 展示二维码（自动打开图片）→ --complete 完成。
3. 读取本人数据（浏览/互动/直播/关注/搜索等），转换成 data-format.md 定义的规范化 JSON。

安全约束（硬性，代码层强制）：
- 只读命令白名单：仅放行 auth/history/user/self 的只读子命令，
  拦截 video create/upload、comment 写、avatar 等一切写操作，防止误发内容。
- 原始响应只写私有本地临时目录，不进入云模型上下文。
- 不保存 token / 二维码 / 私信。

已实测 douyin-open-cli v1.0.1 完成真实授权联调，字段转换固化在 to_normalized()。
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
    """时区解析，带通用降级逻辑。

    - 正常：用系统 IANA 时区数据（ZoneInfo）。
    - 缺失（Windows 常见，无 tzdata）：先尝试 pip 装 tzdata；仍失败则
      用已知时区的固定 UTC 偏移兜底（当前覆盖 UTC+8 的常见华人时区），
      其他时区回退到 UTC，绝不崩溃。
    """
    try:
        return ZoneInfo(s)
    except ZoneInfoNotFoundError:
        pass
    # 尝试用 tzdata 包（Windows 常缺 IANA 数据）
    try:
        import tzdata  # noqa: F401
        return ZoneInfo(s)
    except Exception:
        pass
    # 固定偏移兜底
    _fixed = {'Asia/Shanghai': 8, 'Asia/Singapore': 8, 'Asia/Hong_Kong': 8,
              'Asia/Taipei': 8, 'Asia/Kuala_Lumpur': 8}
    if s in _fixed:
        return timezone(timedelta(hours=_fixed[s]))
    # 最后回退 UTC，避免崩溃
    print(f'[collect] 警告：无法解析时区 {s}，回退到 UTC。', file=sys.stderr)
    return timezone.utc

GUIDE_URL = 'https://lf-aihub.douyinpic.com/obj/developer/douyin-open-cli/douyin-open-cli-installation-guide.md'
INSTALL_URL_POSIX = 'https://lf-aihub.douyinpic.com/obj/developer/douyin-open-cli/install.sh'
INSTALL_URL_WIN = 'https://lf-aihub.douyinpic.com/obj/developer/douyin-open-cli/install.ps1'

CLI_NAME = 'douyin-open-cli'

# kind -> 中文标签（与 report.py 的 KINDS 保持一致）
KINDS = {'view': '浏览', 'like': '点赞', 'favorite': '收藏', 'comment': '评论',
         'search': '搜索', 'live': '直播观看', 'follow': '关注'}

# 官方 CLI 真实子命令（已实测 douyin-open-cli v1.0.1）：
#   浏览历史   -> history video      (ItemDateMap: id -> 毫秒浏览时间；AwemeList 只带部分视频资料)
#   直播观看   -> history live       (StartTime / LatestWatchTimeUs)
#   评论历史   -> history comment    (需 --start-time/--end-time；comments[].create_time)
#   搜索历史   -> history search     (需 --start-time/--end-time；history_words[].search_time_sec，词为加密 encrypted_query)
#   点赞       -> user likes         (ItemTimeMap: id -> 毫秒时间戳)
#   收藏       -> user favorites     (无时间，仅列表快照)
#   关注       -> user following     (CreateTimeList: 秒时间戳)
# 数据采集命令（command 元组），分页用时间游标。
COLLECT_SPECS = {
    'view':     {'cmd': ('history', 'video'),    'time_field': None, 'time_map': 'ItemDateMap'},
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


def _clean_env():
    """返回清除了代理环境变量的 env。

    douyin-open-cli 直连 open.douyin.com，走系统代理反而会 Bad Gateway。
    实测：设置 HTTP_PROXY/HTTPS_PROXY 后请求 open.douyin.com 返回 502。
    """
    return {k: v for k, v in os.environ.items()
            if k.lower() not in ('http_proxy', 'https_proxy', 'all_proxy', 'no_proxy')}


def run(cmd, timeout=120, check=True, clean_env=True):
    """执行命令并返回 (returncode, stdout, stderr)。clean_env=True 时清除代理。"""
    env = _clean_env() if clean_env else None
    r = subprocess.run(cmd, capture_output=True, text=True, encoding='utf-8',
                       errors='replace', timeout=timeout, env=env)
    if check and r.returncode != 0:
        raise RuntimeError(f'命令失败 {cmd!r}: {r.stderr.strip() or r.stdout.strip()}')
    return r.returncode, r.stdout, r.stderr


# ---- 只读命令白名单（安全红线）----
# 只允许这些「命令路径」访问 douyin-open-cli，其余一律拦截。
# 目的：即使 Agent 幻觉、用户误触发或未来代码改动，也绝不会执行任何写操作
# （video create/upload、comment 写、avatar 写、auth logout 之外的破坏性动作等）。
ALLOWED_READ_ONLY_COMMANDS = {
    # 登录/授权（只读查询状态；login 本身是授权动作，单独放行）
    ('auth', 'status'),
    ('auth', 'login'),
    # 只读数据采集
    ('history', 'video'),
    ('history', 'live'),
    ('history', 'comment'),
    ('history', 'search'),
    ('user', 'likes'),
    ('user', 'favorites'),
    ('user', 'following'),
    ('user', 'profile'),
    ('user', 'follower-count'),
    ('user', 'mutuals'),
    # 版本/更新查询（只读）
    ('self', 'update'),
    ('--version',),
    ('--help',),
    ('-h',),
    ('help',),
}

# 明确禁止的写操作路径（用于给出清晰报错，而非一刀切静默）
BLOCKED_WRITE_COMMANDS = {
    'video': {'create', 'upload', 'post', 'publish'},
    'comment': {'create', 'reply', 'delete', 'post'},
    'avatar': None,          # 整个 avatar 子树含写操作
    'high-code-avatar': None,
    'auth': {'logout'},      # 登出属于破坏性操作，也不在此项目范围
}


def assert_read_only(cli_args):
    """校验待执行的 CLI 参数是否落在只读白名单内；违规则抛异常拦截。"""
    toks = [str(t) for t in cli_args]
    # 纯全局 flag（--version / --help / -h）无子命令，直接放行
    if toks and all(t.startswith('-') for t in toks):
        return True
    # 定位子命令路径（遇到以 - 开头的 flag 即停）
    path = []
    for t in toks:
        if t.startswith('-'):
            break
        path.append(t)
    key = tuple(path)
    if key in ALLOWED_READ_ONLY_COMMANDS:
        return True
    # 命中断然禁止的写操作 -> 清晰报错
    if path:
        top = path[0]
        blocked = BLOCKED_WRITE_COMMANDS.get(top)
        if blocked is None:
            raise RuntimeError(f'[安全拦截] 禁止调用命令子树: {" ".join(path)}。本工具只读取本人数据，不执行任何写操作。')
        sub = path[1] if len(path) > 1 else None
        if sub is None or sub in blocked:
            raise RuntimeError(f'[安全拦截] 禁止写操作: {" ".join(path)}。本工具绝不发布/评论/点赞/取关/登出。')
    raise RuntimeError(f'[安全拦截] 未授权的命令: {" ".join(path)}。本工具仅允许白名单内的只读子命令。')


def run_cli(cli, args, timeout=60):
    """安全地调用 CLI，返回 (code, out, err, data)。

    统一错误语义（健壮化）：
    - 进程错误（退出码非 0、无法解析 JSON）→ data=None，调用方看 code/err。
    - 业务错误（退出码 0 但 JSON 里 ok=false）→ data 存在但 data['ok'] 为 false，
      调用方必须检查 data.get('ok')，不能只看退出码。
    抖音接口返回 {"ok":false,...} 时进程退出码通常仍是 0，故不能仅凭退出码判断成败。
    """
    assert_read_only(args)
    code, out, err = run([cli] + list(args), timeout=timeout, check=False)
    data = None
    if out:
        try:
            data = json.loads(out)
        except json.JSONDecodeError:
            data = None  # 非 JSON 输出，调用方按 code/err 处理
    return code, out, err, data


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


def _open_image(path: str):
    """跨平台打开图片（二维码），让用户零摩擦扫码。"""
    p = str(path)
    try:
        if is_windows():
            os.startfile(p)  # type: ignore[attr-defined]
        elif platform.system() == 'Darwin':
            subprocess.Popen(['open', p])
        else:
            subprocess.Popen(['xdg-open', p])
        return True
    except Exception as e:
        print(f'[collect] 自动打开二维码失败（可手动打开 {p}）: {e}', file=sys.stderr)
        return False


def login(cli):
    """扫码登录编排：--begin 拿二维码并自动打开 → 用户扫码 → --complete。"""
    code, out, err, data = run_cli(cli, ['auth', 'login', '--begin'])
    qr_path = None
    if isinstance(data, dict):
        # 二维码路径可能在不同层级：data.qr_image_path / data.data.qr_image_path
        d = data.get('data', data)
        if isinstance(d, dict):
            qr_path = d.get('qr_image_path') or d.get('qr_image_url') or d.get('qr_url')
        if not qr_path:
            qr_path = data.get('qr_image_path') or data.get('qr_image_url')
    if qr_path and Path(qr_path).is_file():
        _open_image(qr_path)
        print(f'[collect] 已打开授权二维码：{qr_path}')
    else:
        # 某些版本直接打印 base64 或终端二维码到 stdout
        print('[collect] 请在抖音官方页面完成扫码授权。')
        print(out or err)
    # 非阻塞完成：交给宿主轮询；这里尝试一次 --complete
    code2, out2, _, _ = run_cli(cli, ['auth', 'login', '--complete'])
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
    all_pages = {}  # kind -> [page, ...] 合并后的完整页列表，供 to_normalized 使用
    page_notes = {}  # kind -> 附着在 result[kind] 上的补充说明（partial_error / pagination）
    seen_view_keys = set()  # 浏览 ItemDateMap 已见键，用于识别重复页
    for kind, spec in COLLECT_SPECS.items():
        cmd = list(spec['cmd'])
        f = raw_dir / f'{kind}.json'
        pages = []
        cursor = None
        page_count = 0
        max_pages = 100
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
            code, out, err, data = run_cli(cli, args, timeout=60)
            if data and data.get('ok') and data.get('data', {}).get('data'):
                inner = data['data']['data']
                # 浏览：实测接口回传的 Cursor 不前进，同一批 ItemDateMap 会被再发一次；键集不再增长即停
                if kind == 'view':
                    keys = set((inner.get('ItemDateMap') or {}).keys())
                    if keys and keys <= seen_view_keys:
                        page_notes.setdefault(kind, {})['pagination'] = '下一页 ItemDateMap 与本页重复（游标未前进），已停止翻页'
                        break
                    seen_view_keys.update(keys)
                pages.append(inner)
                has_more = inner.get('HasMore') or inner.get('has_more')
                # 提取下一页游标
                nxt = inner.get('Cursor') or inner.get('cursor') or inner.get('next_cursor')
                if not has_more or nxt is None:
                    break
                # 防止游标不前进导致死循环
                if nxt == cursor:
                    break
                cursor = nxt
            else:
                # 记录错误后停止该类别；区分业务错误 vs 进程/网络错误
                if pages:
                    # 已有数据页，后续页失败不致命，记录后停止
                    page_notes.setdefault(kind, {})['partial_error'] = _err_summary(data, err)
                    break
                f.write_text(out, encoding='utf-8')
                result[kind] = {'status': 'failed', 'error': _err_summary(data, err)}
                break
            page_count += 1
        if pages:
            # 保存所有页原始数据（合并），供调试与后续转换
            f.write_text(json.dumps(pages, ensure_ascii=False, indent=2), encoding='utf-8')
            all_pages[kind] = pages
            item = {'status': 'ok', 'pages': len(pages),
                    'records': sum(_count_records(kind, p) for p in pages),
                    'earliest_ts': _kind_earliest(kind, pages)}
            # partial_error / pagination 等说明必须并进来（原先直接写 result[kind] 会被这行覆盖掉）
            item.update(page_notes.pop(kind, {}))
            result[kind] = item
        elif kind not in result:
            result[kind] = {'status': 'empty'}
    result['_raw_dir'] = str(raw_dir)
    return result, all_pages


def _count_records(kind, page):
    """统计单页内的记录数（用于覆盖报告）。"""
    if not isinstance(page, dict):
        return 0
    if kind == 'view':
        # 浏览以 ItemDateMap 的时间条目为准（AwemeList 只回部分视频资料）
        return len(page.get('ItemDateMap') or {})
    if kind == 'live':
        return len(page.get('RoomInfo', []) or [])
    if kind == 'comment':
        return len(page.get('comments', []) or [])
    if kind == 'search':
        return sum(len(uw.get('history_words', []) or []) for uw in (page.get('user_history_words', []) or []))
    if kind in ('like', 'favorite'):
        return len(page.get('ItemIds', []) or [])
    if kind == 'follow':
        return len(page.get('Users', []) or [])
    return 0


def _err_summary(data, err):
    """从业务错误 JSON 或 stderr 提取简洁可读的错误摘要。"""
    if isinstance(data, dict) and not data.get('ok'):
        e = data.get('error', {}) or {}
        code = e.get('code', 'UNKNOWN')
        msg = e.get('message', '')
        return f'[{code}] {msg}'[:200]
    return (err or '').strip()[:200] or '未知错误'


def _kind_earliest(kind, pages):
    """返回某类数据多页中的最早时间戳（秒），无时间数据则 None。

    用于如实标注「数据实际覆盖区间」——官方接口只返回近期数据，
    并非全年，报告必须据此区分「年度」与「近期回顾」。
    """
    earliest = None
    for p in pages:
        if not isinstance(p, dict):
            continue
        vals = []
        if kind in ('like', 'view'):
            key = 'ItemTimeMap' if kind == 'like' else 'ItemDateMap'
            vals = list((p.get(key, {}) or {}).values())
        elif kind == 'follow':
            vals = list(p.get('CreateTimeList', []) or [])
        elif kind == 'live':
            for r in p.get('RoomInfo', []) or []:
                t = r.get('LatestWatchTimeUs') or r.get('StartTime')
                if t is not None:
                    vals.append(t)
        elif kind == 'comment':
            for c in p.get('comments', []) or []:
                if c.get('create_time') is not None:
                    vals.append(c['create_time'])
        elif kind == 'search':
            for uw in p.get('user_history_words', []) or []:
                for hw in uw.get('history_words', []) or []:
                    if hw.get('search_time_sec') is not None:
                        vals.append(hw['search_time_sec'])
        for v in vals:
            try:
                v = int(v)
            except (TypeError, ValueError):
                continue
            # 归一化为秒
            if v > 1e14:
                v //= 1000000
            elif v > 1e11:
                v //= 1000
            if 1e8 < v < 4e9:  # 合理 Unix 秒范围
                if earliest is None or v < earliest:
                    earliest = v
    return earliest


def _iter_records(pages):
    """把 kind -> [page,...] 展平为「记录迭代器」，兼容单页 dict 或页列表。"""
    if pages is None:
        return
    if isinstance(pages, dict):
        # 单页 dict（旧格式兼容）
        yield pages
        return
    for p in pages:
        yield p


def _extract_items(pages, list_key):
    """从多页中提取某列表字段的所有元素（拍平）。"""
    out = []
    for p in _iter_records(pages):
        if isinstance(p, dict):
            out.extend(p.get(list_key, []) or [])
    return out


def _author_of(aweme):
    """从视频/条目对象提取 (作者昵称, 作者ID)。"""
    author = ''
    author_id = ''
    ru = (aweme or {}).get('RelatedUserInfo', {}) or {}
    if ru:
        # 取第一个作者（RelatedUserInfo 可能含多个：作者、音乐等）
        first = next(iter(ru.values()))
        base = (first.get('BaseInfo', {}) or {}) if isinstance(first, dict) else {}
        author = base.get('Nickname', '')
        author_id = base.get('OpenId', '') or base.get('UniqueId', '')
    if not author:
        # 收藏 Items 的作者可能直接在 BaseInfo.OpenUserId + 无昵称，跳过
        base = (aweme or {}).get('ItemInfo', {}).get('BaseInfo', {}) or {}
        author_id = base.get('OpenUserId', '')
    return author, author_id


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


def to_normalized(pages, year: int, tz: str, raw_dir: Path, collect_result=None):
    """把官方 CLI 真实响应转成 data-format.md 的规范化 JSON（已实测字段）。

    时间语义（实测 douyin-open-cli v1.0.1）：
    - 浏览 history video：ItemDateMap {video_id: 毫秒时间戳} 为真实浏览时间；AwemeList 只带
      部分视频的作者/文案/收藏与点赞标记，按 id 补齐，缺失时事件仍保留时间。
    - 直播 history live：StartTime / LatestWatchTimeUs 为真实观看时间。
    - 评论 history comment：comments[].create_time 为真实评论时间。
    - 搜索 history search：history_words[].search_time_sec 为真实搜索时间，但关键词是加密
      encrypted_query，无法得到明文，因此只统计搜索次数/时间，不做关键词榜。
    - 点赞 user likes：ItemTimeMap {video_id: 毫秒时间戳} 为真实点赞时间。
    - 收藏 user favorites：无时间字段，仅列表快照。
    - 关注 user following：CreateTimeList 为真实关注时间。

    【重要】官方接口只返回「近期」数据，无法翻回年初。coverage 的 start 用
    collect_result 里的 earliest_ts（实际最早时间）而非 {year}-01-01，
    以便报告如实区分「年度」与「近期回顾」。
    """
    events = []
    coverage = {}
    snapshots = {}
    # 各 kind 实际最早时间（秒），用于 coverage.start 如实标注
    earliest = {}
    if collect_result:
        for k, v in collect_result.items():
            if isinstance(v, dict) and v.get('earliest_ts'):
                earliest[k] = v['earliest_ts']

    def cov_start(k):
        """返回某类数据的真实覆盖起点（ISO 日期），无则回退年初。"""
        ts = earliest.get(k)
        if ts:
            iso = _ms_to_iso(ts, tz)
            if iso:
                return iso[:10]
        return f'{year}-01-01'

    # 快照型榜单（收藏无行为时间，但可做「近期收藏作者」快照榜；浏览已有真实时间，不再作快照）
    snapshot_lists = {}

    # 直播观看
    live_pages = pages.get('live')
    if live_pages is not None:
        rooms = _extract_items(live_pages, 'RoomInfo')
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
                            'start': cov_start('live'), 'end': None,
                            'note': '仅返回近期直播观看记录'}

    # 评论历史
    comment_pages = pages.get('comment')
    if comment_pages is not None:
        comments = _extract_items(comment_pages, 'comments')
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
                               'start': cov_start('comment'), 'end': None,
                               'note': '评论内容仅本地私有统计，不进入分享海报'}

    # 搜索历史（关键词加密，只保留时间与次数，不存明文）
    search_pages = pages.get('search')
    if search_pages is not None:
        words = _extract_items(search_pages, 'user_history_words')
        n = 0
        for uw in words:
            for hw in (uw.get('history_words', []) or []) if isinstance(uw, dict) else []:
                if not isinstance(hw, dict):
                    continue
                at = _ms_to_iso(hw.get('search_time_sec'), tz) if hw.get('search_time_sec') is not None else None
                events.append({
                    'kind': 'search',
                    'event_id': None,
                    'at': at,
                    'query': '',  # 官方返回加密词，不留明文
                })
                n += 1
        coverage['search'] = {'status': 'partial' if n else 'unavailable',
                              'start': cov_start('search'), 'end': None,
                              'note': '官方接口返回加密搜索词，仅统计次数与时间分布'}

    # 点赞
    like_pages = pages.get('like')
    if like_pages is not None:
        time_map = {}
        item_ids = []
        aweme_by_id = {}
        for p in _iter_records(like_pages):
            if not isinstance(p, dict):
                continue
            time_map.update(p.get('ItemTimeMap', {}) or {})
            item_ids.extend(p.get('ItemIds', []) or [])
            for a in p.get('AwemeList', []) or []:
                bid = (a.get('ItemInfo', {}).get('BaseInfo', {}) or {}).get('Id')
                if bid is not None:
                    aweme_by_id[str(bid)] = a
        for vid in item_ids:
            vid_s = str(vid)
            ms = time_map.get(vid_s) or time_map.get(vid)
            at = _ms_to_iso(ms, tz) if ms is not None else None
            aw = aweme_by_id.get(vid_s, {})
            author, author_id = _author_of(aw)
            events.append({
                'kind': 'like',
                'event_id': vid_s,
                'target_id': vid_s,
                'at': at,
                'author': author,
                'author_id': author_id,
            })
        coverage['like'] = {'status': 'partial' if item_ids else 'unavailable',
                            'start': cov_start('like'), 'end': None,
                            'note': '基于 ItemTimeMap 真实点赞时间'}

    # 收藏（无时间，仅快照 + 收藏作者榜）
    fav_pages = pages.get('favorite')
    if fav_pages is not None:
        fav_ids = []
        fav_authors = {}
        for p in _iter_records(fav_pages):
            if not isinstance(p, dict):
                continue
            fav_ids.extend(p.get('ItemIds', []) or [])
            for it in p.get('Items', []) or []:
                author, author_id = _author_of(it)
                if author:
                    fav_authors[author_id or author] = author
        snapshots['favorite'] = {'count': len(fav_ids), 'as_of': '未知'}
        if fav_authors:
            snapshot_lists['favorite_authors'] = [
                {'label': v, 'count': 1} for v in list(fav_authors.values())[:8]
            ]
        coverage['favorite'] = {'status': 'partial' if fav_ids else 'unavailable',
                                'start': cov_start('favorite'), 'end': None,
                                'note': '官方接口不返回收藏时间，仅作列表快照'}

    # 关注
    follow_pages = pages.get('follow')
    if follow_pages is not None:
        users = _extract_items(follow_pages, 'Users')
        create_times = _extract_items(follow_pages, 'CreateTimeList')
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
        snapshots['follow'] = {'count': len(users), 'as_of': '未知'}
        coverage['follow'] = {'status': 'partial' if users else 'unavailable',
                              'start': cov_start('follow'), 'end': None,
                              'note': '基于 CreateTimeList 真实关注时间'}

    # 浏览历史：ItemDateMap {视频ID: 毫秒} 是真实浏览时间（实测 v1.0.1）；
    # AwemeList 只回部分视频资料（实测 20 条观看仅 7 条带作者与文案），按 id 补齐，缺失时保留时间。
    view_pages = pages.get('view')
    if view_pages is not None:
        date_map = {}
        aweme_by_id = {}
        for p in _iter_records(view_pages):
            if not isinstance(p, dict):
                continue
            for vid, ms in (p.get('ItemDateMap', {}) or {}).items():
                date_map[str(vid)] = ms
            for a in p.get('AwemeList', []) or []:
                if not isinstance(a, dict):
                    continue
                base = (a.get('ItemInfo', {}) or {}).get('BaseInfo', {}) or {}
                vid = base.get('Id')
                if vid is not None:
                    aweme_by_id[str(vid)] = a
        author_counter = {}
        author_names = {}
        detailed = 0
        for vid, ms in date_map.items():
            aw = aweme_by_id.get(vid) or {}
            info = (aw.get('ItemInfo', {}) or {}) if aw else {}
            author, author_id = _author_of(aw) if aw else ('', '')
            if author:
                detailed += 1
                key = author_id or author
                author_counter[key] = author_counter.get(key, 0) + 1
                author_names[key] = author
            events.append({
                'kind': 'view',
                'event_id': vid,
                'target_id': vid,
                'at': _ms_to_iso(ms, tz) if ms is not None else None,
                'author': author,
                'author_id': author_id,
                'collected': bool((info.get('MarkerInfo', {}) or {}).get('IsCollected')),
                'liked': bool((info.get('StatusInfo', {}) or {}).get('IsUserDigged')),
            })
        if author_counter:
            snapshot_lists['view_authors'] = [
                {'label': author_names.get(k, k), 'count': c}
                for k, c in sorted(author_counter.items(), key=lambda x: -x[1])[:8]
            ]
        coverage['view'] = {'status': 'partial' if date_map else 'unavailable',
                            'start': cov_start('view'), 'end': None,
                            'note': (f'基于 ItemDateMap 真实浏览时间（{len(date_map)} 条，'
                                     f'其中 {detailed} 条带作者信息）'
                                     if date_map else '接口未返回浏览时间条目')}

    return {
        'source': f'douyin-open-cli v1.x (raw: {raw_dir})',
        'coverage': coverage,
        'events': events,
        'snapshots': snapshots,
        'snapshot_lists': snapshot_lists,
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
        norm = to_normalized(pages, year, a.tz, raw_dir, collect_result=result)
        a.out.parent.mkdir(parents=True, exist_ok=True)
        a.out.write_text(json.dumps(norm, ensure_ascii=False, indent=2), encoding='utf-8')
        print(f'[collect] 规范化 JSON 已写入: {a.out.resolve()}')
        # 简要提示覆盖情况
        for k, c in norm['coverage'].items():
            print(f'  - {KINDS.get(k, k)}: {c.get("status")} ({c.get("note","")})')
    return 0


if __name__ == '__main__':
    sys.exit(main())
