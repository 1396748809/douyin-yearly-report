#!/usr/bin/env python3
"""把 snapshots/*.json 多次快照合并成一份规范化 JSON，直接喂给 finish.py / report.py。

合并口径（与 references/data-format.md 一致，宁可少算也不编造）：
- 有真实发生时间的类别（浏览/点赞/评论/搜索/直播观看/关注）：按 event_id（无则按 类别+时间+对象）
  去重，保留第一次看到的那条记录与其原始时间；附 first_seen（首次出现在哪次快照）与
  snapshots_seen（被几次快照看到）。时间不同的重复行为是两次行为，不合并。
- 只有列表快照的类别（收藏）：官方不给行为时间，**绝不补造时间**，按对象 ID 记
  first_seen；报告里仍标「缺时」，只有列表规模进快照卡。浏览有 ItemDateMap 真实浏览时间，
  按上面的时间类别正常合并。
- coverage 逐类重算，status 一律 partial：合并数据永远不是「已核验完整全年」，
  起点取该类真实记录的最早日期（无时间的类别取首次快照日期），终点取最后一次快照日期；
  note 写明回溯到哪天、合并了几次快照。
- 输出按时间排序，同一组快照重复运行结果完全一致。

用法：
  py -3 scripts/merge.py --dir snapshots --out merged.json
  py -3 scripts/finish.py --input merged.json --out report --year 2026
"""
import argparse
import json
import re
import sys
from datetime import datetime
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from report import KINDS, timestamp, zone  # noqa: E402  复用同一套时间解析与时区降级

DATED = ('view', 'like', 'comment', 'search', 'live', 'follow')
LISTED = ('favorite',)
SNAP_KINDS = ('like', 'favorite', 'follow')  # report.py 会展示的列表规模
EVENT_FIELDS = ('kind', 'event_id', 'target_id', 'at', 'author', 'author_id',
                'category', 'query', 'watch_seconds')
NAME_RE = re.compile(r'^\d{4}-\d{2}-\d{2}$')


def warn(msg):
    print(f'[merge] {msg}', file=sys.stderr)


def event_key(e):
    """与 snapshot.py / report.py 同一判重口径。"""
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
        # 与 snapshot.py 同一补丁：无对象的记录（加密搜索词等）同类同刻视为同一条
        return (k, 'at', str(at))
    return None


def at_day(e, tz):
    d = timestamp(e.get('at'), tz)
    return d.date().isoformat() if d else None


def snapshot_files(d):
    if not d.is_dir():
        raise SystemExit(f'快照目录不存在：{d}')
    files = [p for p in d.iterdir() if p.is_file() and p.suffix == '.json' and NAME_RE.match(p.stem)]
    return sorted(files, key=lambda p: p.stem)


def load_snapshot(path):
    try:
        data = json.loads(path.read_text(encoding='utf-8-sig'))
    except (OSError, json.JSONDecodeError) as exc:
        warn(f'跳过无法解析的快照 {path.name}：{exc}')
        return None
    if not isinstance(data, dict) or not isinstance(data.get('events'), list):
        warn(f'跳过格式不符的快照 {path.name}（缺 events 数组）')
        return None
    return data


def merge(docs, used, tz):
    """docs: [(day, data)]；tz 必须是 tzinfo（report.timestamp 不接受字符串时区）。"""
    events, seen_n, loose = {}, {}, []
    first_day = {}      # kind -> 首次出现的快照日期
    snap_best = {}      # kind -> {'count', 'as_of'}
    snap_first = {}     # kind -> 首次观测到列表快照的日期
    lists_max = {}      # 榜单名 -> {label: 最大 count}
    dup_observations = 0

    for day, data in docs:
        for e in data['events']:
            if not isinstance(e, dict):
                continue
            k = e.get('kind')
            if k not in KINDS:
                continue
            rec = {f: e[f] for f in EVENT_FIELDS if f in e}
            rec['kind'] = k
            first_day.setdefault(k, day)
            key = event_key(rec)
            if key is None:
                rec['first_seen'] = day
                loose.append(rec)
                continue
            if key in events:
                seen_n[key] += 1
                dup_observations += 1
                continue
            rec['first_seen'] = day
            events[key] = rec
            seen_n[key] = 1
        for k, v in (data.get('snapshots') or {}).items():
            if k not in SNAP_KINDS or not isinstance(v, dict):
                continue
            cnt = v.get('count')
            if type(cnt) is not int or cnt < 0:
                continue
            snap_first.setdefault(k, day)
            prev = snap_best.get(k)
            if prev is None or cnt > prev['count']:
                snap_best[k] = {'count': cnt, 'as_of': day}
        for name, items in (data.get('snapshot_lists') or {}).items():
            if not isinstance(items, list):
                continue
            acc = lists_max.setdefault(name, {})
            for it in items:
                if not isinstance(it, dict):
                    continue
                label = str(it.get('label') or '').strip()
                if not label:
                    continue
                cnt = it.get('count')
                if type(cnt) is not int or cnt < 0:
                    cnt = 1
                acc[label] = max(acc.get(label, 0), cnt)

    for key, ev in events.items():
        ev['snapshots_seen'] = seen_n[key]

    latest = used[-1]
    per_kind_days = {k: [] for k in KINDS}
    for ev in list(events.values()) + loose:
        d = at_day(ev, tz)
        if d:
            per_kind_days.setdefault(ev['kind'], []).append(d)

    coverage = {}
    n_snap = len(used)
    for k in KINDS:
        ds = per_kind_days.get(k) or []
        if ds:
            start = min(ds)
            coverage[k] = {
                'status': 'partial',
                'start': start,
                'end': latest,
                'note': f'跨 {n_snap} 次快照合并（{used[0]} 至 {latest}），'
                        f'{len(ds)} 条去重记录的真实时间在 {start} 至 {max(ds)}，'
                        f'其余时段无数据，非全年累计',
            }
        elif k in LISTED and (k in snap_first or k in first_day):
            start = first_day.get(k) or snap_first[k]
            best = snap_best.get(k) or {}
            cnt = best.get('count')
            cnt_txt = f'{cnt} 条' if type(cnt) is int else '未知条数'
            coverage[k] = {
                'status': 'partial',
                'start': start,
                'end': latest,
                'note': f'官方接口不返回行为时间，不补造时间；自 {start} 起观测到列表快照'
                        f'（{cnt_txt}），非年度行为计数',
            }
        else:
            coverage[k] = {'status': 'unavailable', 'start': None, 'end': None,
                           'note': '本次周期未获取到该类记录'}

    snapshot_lists = {}
    for name, acc in lists_max.items():
        items = sorted(acc.items(), key=lambda kv: (-kv[1], kv[0]))[:8]
        snapshot_lists[name] = [{'label': l, 'count': c} for l, c in items]

    merged_events = list(events.values()) + loose
    merged_events.sort(key=lambda e: (e.get('at') or '9999',
                                      e.get('kind') or '',
                                      str(e.get('event_id') or e.get('target_id') or '')))
    return {
        'schema_version': 1,
        'doc_type': 'merged',
        'source': f'本地快照合并 · {n_snap} 次（{used[0]} 至 {latest}）',
        'timezone': str(tz),
        'coverage': coverage,
        'events': merged_events,
        'snapshots': snap_best,
        'snapshot_lists': snapshot_lists,
        'merged': {
            'snapshots': used,
            'snapshot_count': n_snap,
            'generated_at': datetime.now(tz).isoformat(timespec='seconds'),
            'unique_events': len(merged_events),
            'duplicate_observations_folded': dup_observations,
            'uncertain_dedup': len(loose),
        },
    }


def main():
    p = argparse.ArgumentParser(description='合并多次抖音数据快照（跨天累积用）')
    p.add_argument('--dir', default='snapshots', help='快照目录，默认 ./snapshots')
    p.add_argument('--out', default='merged.json', help='合并结果，默认 ./merged.json')
    p.add_argument('--tz', default='Asia/Shanghai', help='时区，默认 Asia/Shanghai')
    a = p.parse_args()

    files = snapshot_files(Path(a.dir).expanduser())
    if not files:
        print(f'[merge] {a.dir} 下没有 YYYY-MM-DD.json 快照；先跑 snapshot.py 存档', file=sys.stderr)
        raise SystemExit(2)
    docs, used = [], []
    for f in files:
        data = load_snapshot(f)
        if data is None:
            continue
        docs.append((f.stem, data))
        used.append(f.stem)
    if not docs:
        print('[merge] 没有可用的快照', file=sys.stderr)
        raise SystemExit(2)

    doc = merge(docs, used, zone(a.tz))
    out = Path(a.out).expanduser()
    out.parent.mkdir(parents=True, exist_ok=True)
    tmp = out.with_suffix(out.suffix + '.tmp')
    tmp.write_text(json.dumps(doc, ensure_ascii=False, indent=1) + '\n', encoding='utf-8')
    tmp.replace(out)

    counts = {}
    for e in doc['events']:
        counts[e['kind']] = counts.get(e['kind'], 0) + 1
    detail = ' · '.join(f'{KINDS[k]} {counts[k]}' for k in KINDS if counts.get(k))
    starts = [v['start'] for v in doc['coverage'].values() if v.get('start')]
    print(f'[merge] 快照 {len(used)} 次：{" ".join(used)}')
    print(f'[merge] 去重后事件 {len(doc["events"])} 条'
          f'（折叠跨快照重复 {doc["merged"]["duplicate_observations_folded"]} 条）  {detail}')
    print(f'[merge] 覆盖起点最早 {min(starts) if starts else "未知"}，观测至 {used[-1]}；'
          f'全部类别标 partial（合并数据不构成全年完整覆盖）')
    print(f'[merge] 输出 {out}')


if __name__ == '__main__':
    main()
