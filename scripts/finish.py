#!/usr/bin/env python3
"""Render reports and prepare a safe, shareable text; optionally open local HTML."""
import argparse, json, subprocess, sys, webbrowser
from pathlib import Path
from datetime import datetime
from report import zone

def main():
    p=argparse.ArgumentParser();p.add_argument('--input',required=True,type=Path);p.add_argument('--out',required=True,type=Path);p.add_argument('--year',type=int);p.add_argument('--tz',default='Asia/Shanghai');p.add_argument('--demo',action='store_true');p.add_argument('--open',action='store_true');a=p.parse_args()
    year=a.year if a.year is not None else datetime.now(zone(a.tz)).year
    cmd=[sys.executable,str(Path(__file__).with_name('report.py')),'--input',str(a.input),'--out',str(a.out),'--year',str(year),'--tz',a.tz]
    if a.demo:cmd.append('--demo')
    subprocess.run(cmd,check=True)
    s=json.loads((a.out/'stats.json').read_text(encoding='utf-8'))
    text=('【演示数据】' if s['demo'] else '')+f'我的{year}抖音年度回顾来了！\n'
    for k in ('view','like','favorite'):
        m=s['metrics'][k]
        if m['count'] is not None: text+=f'已获取的{m["label"]}记录：{m["count"]:,} 条\n'
    text+=f'统计区间：{s["start"]} 至 {s["end"]}。以实际获取的数据为准。\n'
    # 覆盖边界提示：官方接口仅返回近期数据，非完整全年
    _covers=[m['coverage_start'] for m in s['metrics'].values() if m.get('coverage_start') and m['coverage_start']!=f'{year}-01-01']
    if _covers:
        text+=f'提示：抖音官方接口仅返回近期数据，最早回溯至 {min(_covers)}，非全年累计。\n'
    text+='独立非官方工具生成。\n'
    (a.out/'share.txt').write_text(text,encoding='utf-8')
    for n in ('report.html','poster.svg','stats.json','share.txt'):
        f=a.out/n
        if not f.is_file() or not f.stat().st_size: raise RuntimeError(f'输出缺失：{n}')
        print(f.resolve())
    if a.open:
        try: print('浏览器打开请求：',webbrowser.open((a.out/'report.html').resolve().as_uri()))
        except Exception: print('无法自动打开浏览器，请使用报告文件路径。')
if __name__=='__main__':main()
