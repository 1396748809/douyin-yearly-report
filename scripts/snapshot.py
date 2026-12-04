#!/usr/bin/env python3
"""把一次采集结果存档为快照（snapshots/YYYY-MM-DD.json），供 merge.py 跨天合并。

为什么要这一步：抖音开放平台只返回「近期」记录（实测点赞约 1~2 天、关注约 10 天、
直播观看约 1 个月、评论与搜索更短），单次采集拿不到年度跨度。把每次真实看到的记录
按天存档、跨天按稳定 ID 去重，是唯一不违反「不编造数据」原则的补法——快照里只有
本次真实返回的记录，没有一条是推出来的。

用法：
  # 存档一份已有的规范化 JSON（collect.py --out 的产物）
  py -3 scripts/snapshot.py --input collected.json --dir snapshots

  # 现场采集一次并直接存档（需已扫码登录，不会触发安装）
  py -3 scripts/snapshot.py --collect --dir snapshots --year 2026

同日重复运行不会覆盖：同一事件只保留第一次出现的记录，只累加 runs 计数。
本脚本自身不联网；快照里是本机私有数据，不要提交到仓库（.gitignore 已排除）。
"""
import argparse
import json
import re
import subprocess
import sys
import tempfile
from datetime import datetime
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from report import KINDS, zone  # noqa: E402  复用同一套时区降级逻辑，避免两套实现分叉

# 有真实发生时间的类别（官方返回行为时间戳）
DATED = ('view', 'like', 'comment', 'search', 'live', 'follow')
# 只有列表快照、官方不给行为时间的类别
LISTED = ('favorite',)
# data-format.md 定义的事件字段，只保留这些，避免把无关字段带进快照
EVENT_FIELDS = ('kind', 'event_id', 'target_id', 'at', 'author', 'author_id',
                'category', 'query', 'watch_seconds')
RAW_HINT = re.compile(r'\s*\(raw:[^)]*\)')


def clean_source(s):
    """去掉来源串里的本机绝对路径（collect.py 会把 --raw-dir 带进去）。"""
    return RAW_HINT.sub('', s).strip() if isinstance(s, str) else s


def event_key(e):
    """稳定去重键：event_id 优先，其次 kind+真实时间+对象，无时间时只用 kind+对象。

    口径与 report.py 的判重保持一致，否则会出现「快照里算两条、报告里只剩一条」。
    """
    k = e.get('kind')
    eid = e.get('event_id')
    if eid:
        return (k, 'id', str(eid))
    target = e.get('target_id') or e.get('query')
    at = e.get('at')
    if target and at:
        return (k, 'target', str(at), str(target))
    if target:
        return (k, 'notime', str(target))
    if at:
        # 没有对象的记录（如官方返回的加密搜索词）：同类同刻视为同一条，
        # 否则同一天重跑会把同一批记录再叠一遍
        return (k, 'at', str(at))
    return None  # 既无 id 也无对象、无时间，无法判重，原样保留不合并


def dedupe(events):
    """按稳定键去重，保留首次出现顺序；无键的事件全部保留。"""
    seen = set()
    kept = []
    loose = []
    for e in events:
        key = event_key(e)
        if key is None:
            loose.append(e)
            continue
        if key in seen:
            continue
        seen.add(key)
        kept.append(e)
    return kept + loose


def count_by_kind(events):
    c = {}
    for e in events:
        c[e.get('kind')] = c.get(e.get('kind'), 0) + 1
    return c


def normalize(data):
    """校验输入并裁到规范字段；不做任何数值推断或补值。"""
    if not isinstance(data, dict):
        raise SystemExit('输入不是 JSON 对象')
    events = data.get('events')
    if not isinstance(events, list):
        raise SystemExit('输入缺少 events 数组（应先跑 collect.py 得到规范化 JSON）')
    coverage = data.get('coverage') if isinstance(data.get('coverage'), dict) else {}
    snapshots = data.get('snapshots') if isinstance(data.get('snapshots'), dict) else {}
    lists = data.get('snapshot_lists') if isinstance(data.get('snapshot_lists'), dict) else {}
    source = clean_source(data.get('source')) if isinstance(data.get('source'), str) else None
    clean, skipped = [], 0
    for e in events:
        if not isinstance(e, dict) or e.get('kind') not in KINDS:
            skipped += 1
            continue
        clean.append({k: v for k, v in e.items() if k in EVENT_FIELDS})
    if skipped:
        print(f'[snapshot] 跳过 {skipped} 条 kind 未知的事件', file=sys.stderr)
    return dedupe(clean), coverage, snapshots, lists, source


def write_atomic(path, doc):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix('.json.tmp')
    tmp.write_text(json.dumps(doc, ensure_ascii=False, indent=1, sort_keys=False) + '\n',
                   encoding='utf-8')
    tmp.replace(path)


def archive(input_path, out_dir, day, tz):
    try:
        data = json.loads(Path(input_path).read_text(encoding='utf-8-sig'))
    except FileNotFoundError:
        raise SystemExit(f'输入文件不存在：{input_path}')
    except json.JSONDecodeError as exc:
        raise SystemExit(f'输入不是合法 JSON：{input_path}（{exc}）')
    events, coverage, snaps, lists, source = normalize(data)
    now_iso = datetime.now(zone(tz)).isoformat(timespec='seconds')
    path = out_dir / f'{day}.json'

    runs, first_at = 1, now_iso
    if path.exists():
        try:
            old = json.loads(path.read_text(encoding='utf-8-sig'))
        except (json.JSONDecodeError, OSError) as exc:
            raise SystemExit(f'同名快照已存在但无法解析，先手工处理：{path}（{exc}）')
        old_events = [e for e in (old.get('events') or []) if isinstance(e, dict)]
        events = dedupe(old_events + events)  # 老记录优先，新记录只补缺
        runs = int(old.get('runs') or 1) + 1
        first_at = old.get('first_captured_at') or now_iso
        # 本次若某类整体不可用而上次有数据，保留上次的覆盖结论，不把已有结论擦成「未获取」
        merged_cov = dict(coverage)
        for k, v in (old.get('coverage') or {}).items():
            if isinstance(v, dict) and merged_cov.get(k, {}).get('status') == 'unavailable':
                merged_cov[k] = v
        coverage = merged_cov
        # 列表规模取本次与上次的较大值（本次抓取失败时不会把已有数字缩小）
        merged_snaps = dict(snaps)
        for k, v in (old.get('snapshots') or {}).items():
            if not isinstance(v, dict):
                continue
            new_c = merged_snaps.get(k, {}).get('count')
            old_c = v.get('count')
            if isinstance(old_c, int) and (not isinstance(new_c, int) or old_c > new_c):
                merged_snaps[k] = v
        snaps = merged_snaps
        if not lists:
            lists = old.get('snapshot_lists') or {}

    # 列表快照的 as_of 改记观测日：collect.py 拿不到接口时间时写「未知」，这里能给出准确日期
    snaps = {k: dict(v) for k, v in snaps.items() if isinstance(v, dict)}
    for v in snaps.values():
        if not v.get('as_of') or v.get('as_of') == '未知':
            v['as_of'] = day

    doc = {
        'schema_version': 1,
        'doc_type': 'snapshot',
        'snapshot_date': day,
        'first_captured_at': first_at,
        'captured_at': now_iso,
        'runs': runs,
        'timezone': tz,
        'source': source or f'快照 {day}',
        'coverage': coverage,
        'events': events,
        'snapshots': snaps,
        'snapshot_lists': lists,
    }
    write_atomic(path, doc)
    return path, doc


def collect_to(input_path, year, tz, raw_dir):
    """调用 collect.py 现采一次，写到临时文件。"""
    cmd = [sys.executable, str(HERE / 'collect.py'), '--skip-install',
           '--out', str(input_path), '--tz', tz]
    if year:
        cmd += ['--year', str(year)]
    if raw_dir:
        cmd += ['--raw-dir', str(raw_dir)]
    print('[snapshot] 采集：' + ' '.join(cmd))
    rc = subprocess.call(cmd)
    if rc != 0:
        raise SystemExit(f'collect.py 退出码 {rc}，未生成快照')


def main():
    p = argparse.ArgumentParser(description='抖音数据快照存档（跨天累积用）')
    g = p.add_mutually_exclusive_group(required=True)
    g.add_argument('--input', help='已有的规范化 JSON（collect.py --out 的产物）')
    g.add_argument('--collect', action='store_true', help='现采一次再存档（需已登录，不触发安装）')
    p.add_argument('--dir', default='snapshots', help='快照目录，默认 ./snapshots')
    p.add_argument('--date', help='快照日期 YYYY-MM-DD，默认按 --tz 的今天')
    p.add_argument('--tz', default='Asia/Shanghai', help='时区，默认 Asia/Shanghai')
    p.add_argument('--year', type=int, help='--collect 时的年份（传给 collect.py）')
    p.add_argument('--raw-dir', help='--collect 时的原始响应目录（传给 collect.py）')
    a = p.parse_args()

    tz = a.tz
    day = a.date or datetime.now(zone(tz)).date().isoformat()
    try:
        datetime.strptime(day, '%Y-%m-%d')
    except ValueError:
        raise SystemExit(f'--date 需为 YYYY-MM-DD：{day}')
    out_dir = Path(a.dir).expanduser()

    if a.collect:
        tmp = Path(tempfile.mkdtemp(prefix='dyr-snap-')) / 'collected.json'
        collect_to(tmp, a.year, tz, a.raw_dir)
        src = tmp
    else:
        src = Path(a.input).expanduser()

    path, doc = archive(src, out_dir, day, tz)
    counts = count_by_kind(doc['events'])
    detail = ' · '.join(f'{KINDS[k]} {counts[k]}' for k in KINDS if counts.get(k))
    cov_n = sum(1 for v in (doc.get('coverage') or {}).values() if isinstance(v, dict))
    print(f'[snapshot] {path}')
    print(f'[snapshot] 日期 {day}  第 {doc["runs"]} 次写入  事件 {len(doc["events"])} 条  {detail}')
    print(f'[snapshot] 覆盖结论 {cov_n} 类  原始列表快照 '
          + ' · '.join(f'{KINDS.get(k, k)} {v.get("count")}' for k, v in (doc.get('snapshots') or {}).items()
                       if isinstance(v, dict)))
    dated = sum(1 for e in doc['events'] if e.get('kind') in DATED and e.get('at'))
    listed = sum(1 for e in doc['events'] if e.get('kind') in LISTED)
    print(f'[snapshot] 带真实时间的记录 {dated} 条；仅有列表快照、无行为时间的记录 {listed} 条')


if __name__ == '__main__':
    main()
