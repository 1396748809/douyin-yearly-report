#!/usr/bin/env python3
import argparse, json, html, calendar
from collections import Counter, defaultdict
from datetime import datetime, date, timezone, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

KINDS={'view':'浏览','like':'点赞','favorite':'收藏','comment':'评论','search':'搜索','live':'直播观看','follow':'关注'}
SAFE={'美食','旅行','旅游','科技','编程','学习','知识','音乐','影视','游戏','宠物','生活','运动','健身','摄影','手工','艺术','搞笑','汽车','数码','阅读','家居','美妆','穿搭','育儿','文化','自然','动漫','舞蹈','AI工具','AI 工具'}
def esc(v): return html.escape(str(v),quote=True)
def zone(s):
    """时区解析，带通用降级（Windows 缺 IANA 数据时回退固定偏移/UTC，不崩溃）。"""
    try: return ZoneInfo(s)
    except ZoneInfoNotFoundError: pass
    try:
        import tzdata  # noqa: F401
        return ZoneInfo(s)
    except Exception: pass
    _fixed={'Asia/Shanghai':8,'Asia/Singapore':8,'Asia/Hong_Kong':8,'Asia/Taipei':8,'Asia/Kuala_Lumpur':8}
    if s in _fixed: return timezone(timedelta(hours=_fixed[s]))
    return timezone.utc

def timestamp(v,tz):
    try:
        if isinstance(v,(int,float)) and not isinstance(v,bool):
            return datetime.fromtimestamp(v/1000 if abs(v)>1e11 else v, timezone.utc).astimezone(tz)
        if isinstance(v,str):
            d=datetime.fromisoformat(v.replace('Z','+00:00'))
            if d.tzinfo is None: return None
            return d.astimezone(tz)
    except (ValueError,OverflowError,OSError,TypeError): pass
    return None

def top(c): return [{'label':k,'count':v} for k,v in c.most_common(8)]
def calculate(data,year,tz,demo=False):
    now=datetime.now(tz); start=date(year,1,1); end=min(date(year,12,31),now.date())
    if start>end: raise ValueError('不能生成未来年份报告')
    counts=Counter(); months=defaultdict(Counter); days=set(); hours=Counter(); cats=Counter(); authors=Counter(); author_names={}; queries=Counter(); dropped=Counter(); duplicates=Counter(); uncertain=Counter(); seen=set(); watch_seconds=0; watch_n=0
    for e in data['events']:
        if not isinstance(e,dict): continue
        k=e.get('kind')
        if k not in KINDS: continue
        d=timestamp(e.get('at'),tz)
        if d is None: dropped[k]+=1; continue
        if not (start<=d.date()<=end) or d>now: continue
        eid=e.get('event_id'); target=e.get('target_id') or (e.get('query') if k=='search' else None)
        key=(k,'id',str(eid)) if eid else ((k,'target',d.isoformat(),str(target)) if target else None)
        if key is not None:
            if key in seen: duplicates[k]+=1; continue
            seen.add(key)
        else: uncertain[k]+=1
        counts[k]+=1; months[k][d.month]+=1
        if k=='view':
            days.add(d.date()); hours[d.hour]+=1
            cat=e.get('category'); author=e.get('author'); aid=e.get('author_id')
            if isinstance(cat,str) and cat in SAFE: cats[cat]+=1
            if aid or author:
                ak=str(aid or author); authors[ak]+=1; author_names[ak]=str(author or '未命名作者')[:80]
            w=e.get('watch_seconds')
            if isinstance(w,(float,int)) and not isinstance(w,bool) and 0<=w<86400: watch_seconds+=w; watch_n+=1
        if k=='search' and isinstance(e.get('query'),str) and e['query'].strip(): queries[e['query'].strip()[:120]]+=1
    metrics={}
    for k in KINDS:
        cv=data.get('coverage',{}).get(k,{}) or {}; status=cv.get('status','unknown')
        if status not in ('complete','partial','unavailable','unknown'): status='unknown'
        if status=='complete':
            try: valid=date.fromisoformat(cv['start'])<=start and date.fromisoformat(cv['end'])>=end and not dropped[k]
            except (ValueError,KeyError,TypeError): valid=False
            if not valid: status='partial'
        if counts[k] and status=='unavailable': status='partial'
        metrics[k]={'label':KINDS[k],'count':counts[k] if counts[k] or status=='complete' else None,'status':status,'coverage_start':cv.get('start'),'coverage_end':cv.get('end'),'note':str(cv.get('note','')),'missing_time':dropped[k],'duplicates_removed':duplicates[k],'uncertain_dedup':uncertain[k],'monthly':[months[k][m] for m in range(1,end.month+1)] if counts[k] or status=='complete' else None}
    persona={'科技':'科技探索者','编程':'代码探索者','美食':'美食收藏家','旅游':'世界探索者','旅行':'世界探索者','学习':'知识探索者','知识':'知识探索者','音乐':'旋律收藏家','宠物':'萌宠观察员','游戏':'游戏探索者'}.get(cats.most_common(1)[0][0],'生活观察家') if sum(cats.values())>=3 else '生活观察家'
    snapshots={}
    for k,v in data.get('snapshots',{}).items():
        if k in ('follow','favorite','like','view') and isinstance(v,dict) and type(v.get('count')) is int and v['count']>=0: snapshots[k]={'count':v['count'],'as_of':str(v.get('as_of','未知'))}
    snapshot_lists=data.get('snapshot_lists',{}) or {}
    return {'schema_version':1,'year':year,'start':str(start),'end':str(end),'timezone':str(tz),'source':str(data.get('source','未注明')),'demo':demo,'metrics':metrics,'active_view_days':len(days) if metrics['view']['count'] is not None else None,'peak_view_hour':hours.most_common(1)[0][0] if hours else None,'categories':top(cats),'authors':[{'label':author_names[k],'count':v} for k,v in authors.most_common(8)],'searches':top(queries),'persona':persona,'watch_seconds_observed':round(watch_seconds,2) if watch_n else None,'watch_records_with_duration':watch_n,'snapshots':snapshots,'snapshot_lists':snapshot_lists}

def shown(v): return '—' if v is None else f'{v:,}'
def status(m): return {'complete':'已核验覆盖','partial':'已获取记录 · 覆盖不完整','unknown':'已获取记录 · 覆盖未知','unavailable':'未获取'}[m['status']] if m['count'] is not None else '未获取有效记录'
def render(s):
    metrics=s['metrics']; demo='演示数据 · 非本人记录' if s['demo'] else '非官方 · 本地个人回顾'
    cards=''.join(f'<article><small>{esc(m["label"])}</small><strong>{shown(m["count"])}</strong><span>{esc(status(m))}</span></article>' for m in metrics.values())
    def ranking(title,items):
        rows=''.join(f'<li><span>{esc(i["label"])}</span><b>{i["count"]:,}</b></li>' for i in items) or '<li>暂无可统计记录</li>'
        return f'<section><h2>{title}</h2><ol>{rows}</ol></section>'
    mv=metrics['view']['monthly'] or []; mx=max(mv+[1]); bars=''.join(f'<div class="month"><div class="track"><div class="bar" style="height:{v/mx*100:.1f}%" title="{v}"></div></div><b>{v}</b><small>{i+1}月</small></div>' for i,v in enumerate(mv)) or '<p>未获取浏览记录</p>'
    notes=''.join(f'<tr><td>{m["label"]}</td><td>{esc(status(m))}</td><td>{esc(m["coverage_start"] or "未知")} ~ {esc(m["coverage_end"] or "未知")}</td><td>{m["missing_time"]} / {m["duplicates_removed"]} / {m["uncertain_dedup"]}</td><td>{esc(m["note"])}</td></tr>' for m in metrics.values())
    snaps=''.join(f'<p>{KINDS[k]}快照：{v["count"]:,} 条（{esc(v["as_of"])}），非年度新增。</p>' for k,v in s['snapshots'].items())
    # 快照型榜单（近期常看作者 / 收藏作者等，来自 collect.py 的 snapshot_lists）
    _slabels={'view_authors':'近期常看作者 · 私有','favorite_authors':'近期收藏的作者 · 私有'}
    snapshot_sections = []
    for k, v in (s.get('snapshot_lists') or {}).items():
        rows = ''.join(f'<li><span>{esc(i["label"])}</span><b>{i["count"]:,}</b></li>' for i in v) or '<li>暂无可统计记录</li>'
        snapshot_sections.append(f'<section><h2>{_slabels.get(k, k)}</h2><ol>{rows}</ol><small>基于近期快照，非年度累计。</small></section>')
    snapshot_sections = ''.join(snapshot_sections)
    peak='—' if s['peak_view_hour'] is None else f'{s["peak_view_hour"]:02}:00–{s["peak_view_hour"]:02}:59'
    dur='未获取' if s['watch_seconds_observed'] is None else f'{s["watch_seconds_observed"]/60:,.1f} 分钟（{s["watch_records_with_duration"]} 条带时长的浏览记录）'
    # 实际数据覆盖提示：官方接口只返回近期数据。只有当全部指标都核验为完整全年时才省略提示，
    # 否则一律醒目标注「数据仅覆盖近期/已获取记录」，不误导用户把近期数据当作全年。
    _all_complete = all(m['status'] == 'complete' for m in metrics.values())
    coverage_note = ''
    if _all_complete:
        coverage_note = '<p class="covnote">已核验：本次统计覆盖完整年度区间，各项数据均已核验。</p>'
    else:
        _covers = [m['coverage_start'] for m in metrics.values() if m.get('coverage_start')]
        if _covers:
            _min_cover = min(_covers)
            coverage_note = f'<p class="covnote">⚠ 数据边界说明：抖音官方接口仅返回近期数据，本次统计最早回溯至 <b>{esc(_min_cover)}</b>，并非完整全年回顾，请勿理解为全年累计。</p>'
        else:
            coverage_note = '<p class="covnote">⚠ 数据边界说明：抖音官方接口仅返回近期数据，本次回顾不构成完整全年统计，请勿理解为全年累计。</p>'
    return f'''<!doctype html><html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1"><title>我的{s['year']}抖音回顾</title><style>
*{{box-sizing:border-box}}body{{margin:0;background:#f5f4f1;color:#202024;font:16px/1.65 system-ui,"Microsoft YaHei",sans-serif}}main{{max-width:1000px;margin:auto;padding:24px}}header{{background:#202027;color:#fff;border-radius:28px;padding:clamp(24px,5vw,56px);position:relative;overflow:hidden}}header:after{{content:'';position:absolute;right:-65px;top:-85px;width:220px;height:220px;background:#dbfc71;border-radius:50%;opacity:.8;pointer-events:none}}.eyebrow{{color:#dbfc71;font-weight:700;letter-spacing:.1em}}h1{{font-size:clamp(30px,6vw,60px);line-height:1.15;margin:20px 0}}h2{{font-size:22px;margin:0 0 16px}}.hero{{font-size:24px;font-weight:750}}.covnote{{background:#fff8e6;border:1px solid #f0d98c;border-radius:12px;padding:12px 16px;color:#7a5c00;margin:16px 0}}.cards,.rank{{display:grid;grid-template-columns:repeat(auto-fit,minmax(205px,1fr));gap:12px;margin:16px 0}}article,section{{background:#fff;border:1px solid #e7e5e1;border-radius:18px;padding:20px}}article strong{{display:block;font-size:34px;line-height:1.4}}small,article span,footer{{color:#6c6a70;font-size:13px}}article span{{display:block}}section{{margin:16px 0}}.rank section{{margin:0;min-width:0}}.chart{{display:flex;gap:5px;align-items:end;overflow-x:auto}}.month{{flex:1;min-width:32px;text-align:center;display:flex;flex-direction:column;font-size:11px}}.track{{height:120px;display:flex;align-items:end;background:#f2f1ee;border-radius:5px;overflow:hidden}}.bar{{width:100%;background:#a3ba46;min-height:0}}ol{{padding:0;list-style:none}}li{{display:flex;justify-content:space-between;gap:12px;border-bottom:1px solid #eee;padding:9px 0;overflow-wrap:anywhere}}.scroll{{overflow:auto}}table{{width:100%;border-collapse:collapse;font-size:12px}}td,th{{padding:8px;text-align:left;border-bottom:1px solid #eee;min-width:80px}}a{{color:#374916}}button{{border:0;background:#dbfc71;padding:10px 16px;border-radius:10px;cursor:pointer}}@media print{{body{{background:white}}button{{display:none}}section,article{{break-inside:avoid}}}}
</style><main><header><div class="eyebrow">{esc(demo)} · YEAR IN REVIEW</div><h1>我的 {s['year']}<br>抖音回顾</h1><div class="hero">{esc(s['persona'])}</div><p>{s['start']} 至 {s['end']} · {esc(s['timezone'])}</p><p>每一次滑动，都是生活的一小片。</p></header>{coverage_note}<div class="cards">{cards}</div><section><h2>这一年的浏览节奏</h2><p>已获取记录中的活跃浏览日：<b>{shown(s['active_view_days'])}</b> · 最常出现的浏览时段：<b>{peak}</b></p><p>有明确时长的浏览记录合计：{dur}</p><div class="chart">{bars}</div><small>仅展示已获取的浏览记录，空白或零不代表实际未使用。</small></section><div class="rank">{ranking('常见内容主题',s['categories'])}{ranking('常看作者 · 私有',s['authors'])}{ranking('常搜关键词 · 私有',s['searches'])}</div>{snapshot_sections}<section><h2>数据说明</h2><p>来源：{esc(s['source'])}。兴趣称号仅为娱乐标签，基于已获取的非敏感主题，不是人格评估。</p>{snaps}<div class="scroll"><table><tr><th>类别</th><th>状态</th><th>来源覆盖</th><th>缺时 / 去重 / 无法可靠判重</th><th>说明</th></tr>{notes}</table></div><p>缺失不等于零；没有全年完整依据时不推算全年总量。作者无稳定 ID 时按昵称聚合，可能重名。</p></section><section><h2>分享我的回顾</h2><p>分享海报不包含昵称、搜索词或作者名单。此 HTML 为私有报告，请勿直接公开。</p><a href="poster.svg" download>保存匿名海报 SVG</a>　<button onclick="window.print()">打印 / 保存 PDF</button></section><footer>独立非官方项目 · 本地生成 · 无外部网络资源</footer></main></html>'''

def poster(s):
    m=s['metrics']; label='演示数据 / DEMO' if s['demo'] else '非官方个人回顾'; cards=[]
    for i,k in enumerate(('view','like','favorite','search')):
        x=76+(i%2)*474;y=690+(i//2)*245; metric=m[k]
        cards.append(f'<rect x="{x}" y="{y}" width="450" height="220" rx="30" fill="#303039"/><text x="{x+30}" y="{y+53}" font-size="30" fill="#dddde4">{KINDS[k]}</text><text x="{x+30}" y="{y+132}" font-size="58" font-weight="bold" fill="#fff">{shown(metric["count"])}</text><text x="{x+30}" y="{y+180}" font-size="23" fill="#dbfc71">{esc(status(metric))}</text>')
    # 覆盖边界：官方接口只返回近期数据，海报分享出去最容易误导，必须明确标注
    _all_complete = all(v['status'] == 'complete' for v in m.values())
    if _all_complete:
        cover_line = '已核验覆盖完整年度区间'
    else:
        _covers = [v['coverage_start'] for v in m.values() if v.get('coverage_start')]
        cover_line = f'数据仅覆盖近期（最早回溯至 {min(_covers)}），非全年累计' if _covers else '数据仅覆盖近期，非全年累计'
    return f'''<svg xmlns="http://www.w3.org/2000/svg" width="1080" height="1920" viewBox="0 0 1080 1920"><rect width="1080" height="1920" fill="#202027"/><circle cx="1040" cy="110" r="245" fill="#dbfc71"/><circle cx="970" cy="1670" r="250" fill="#a998f3" opacity=".15"/><g font-family="Microsoft YaHei, PingFang SC, Noto Sans CJK SC, sans-serif"><text x="76" y="130" font-size="31" font-weight="bold" fill="#dbfc71">YEAR IN REVIEW / {esc(label)}</text><text x="76" y="355" font-size="174" font-weight="bold" fill="#fff">{s['year']}</text><text x="76" y="475" font-size="76" font-weight="bold" fill="#fff">我的抖音年度报告</text><text x="76" y="550" font-size="32" fill="#c5c5cc">每一次滑动，都是生活的一小片。</text><text x="76" y="610" font-size="27" fill="#c5c5cc">{s['start']} 至 {s['end']}</text>{''.join(cards)}<rect x="76" y="1200" width="924" height="300" rx="34" fill="#dbfc71"/><text x="116" y="1280" font-size="33" fill="#303729">我的趣味兴趣称号</text><text x="116" y="1384" font-size="80" font-weight="bold" fill="#202027">{esc(s['persona'])}</text><text x="116" y="1450" font-size="29" fill="#303729">仅基于已获取记录的娱乐标签</text><text x="76" y="1600" font-size="32" fill="#fff">活跃浏览日  {shown(s['active_view_days'])}</text><text x="76" y="1700" font-size="27" fill="#c5c5cc">统计范围以实际授权或导出数据为准。</text><text x="76" y="1750" font-size="27" fill="#c5c5cc">未获取的数据不等于零，不推算全年总量。</text><text x="76" y="1810" font-size="25" fill="#e0b34c">{esc(cover_line)}</text><text x="76" y="1870" font-size="26" fill="#dbfc71">本地生成 · 匿名分享 · 独立非官方项目</text></g></svg>'''

def main():
    p=argparse.ArgumentParser();p.add_argument('--input',required=True,type=Path);p.add_argument('--year',required=True,type=int);p.add_argument('--out',required=True,type=Path);p.add_argument('--tz',default='Asia/Shanghai');p.add_argument('--demo',action='store_true');a=p.parse_args()
    data=json.loads(a.input.read_text(encoding='utf-8-sig'))
    if not isinstance(data,dict) or not isinstance(data.get('events'),list): p.error('输入必须是规范化 JSON 对象，包含 events 数组')
    if any(not isinstance(data.get(k,{}),dict) for k in ('coverage','snapshots')): p.error('coverage/snapshots 必须是对象')
    s=calculate(data,a.year,zone(a.tz),a.demo or bool(data.get('demo')));a.out.mkdir(parents=True,exist_ok=True)
    for name,content in [('stats.json',json.dumps(s,ensure_ascii=False,indent=2)),('report.html',render(s)),('poster.svg',poster(s))]: (a.out/name).write_text(content,encoding='utf-8')
    print(f'Generated: {a.out.resolve()} (report.html, poster.svg, stats.json)')
if __name__=='__main__': main()
