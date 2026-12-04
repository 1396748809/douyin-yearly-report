#!/usr/bin/env python3
"""Download the official guide for local inspection; never executes its contents."""
import argparse, hashlib, json, os, platform, shutil, sys
from pathlib import Path
from urllib.request import Request, build_opener, HTTPRedirectHandler
from urllib.parse import urlsplit

URL = 'https://lf-aihub.douyinpic.com/obj/developer/douyin-open-cli/douyin-open-cli-installation-guide.md'
class RestrictedRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if newurl != URL:
            raise ValueError('官方指南发生跳转；请人工核验新地址，不自动跟随。')
        return super().redirect_request(req, fp, code, msg, headers, newurl)

def fetch(dest):
    req = Request(URL, headers={'User-Agent':'DouyinYearlyReport/2.0','Accept':'text/markdown,text/plain,*/*'})
    with build_opener(RestrictedRedirect()).open(req, timeout=25) as r:
        if r.geturl()!=URL: raise ValueError('指南来源不匹配')
        raw=r.read(1024*1024+1)
    if not raw or len(raw)>1024*1024: raise ValueError('指南为空或超出大小限制')
    content=raw.decode('utf-8-sig')
    if content.lstrip().lower().startswith(('<!doctype','<html','<?xml')): raise ValueError('收到网页或错误页，而非 Markdown')
    if not any(k in content.lower() for k in ('cli','安装','install')): raise ValueError('返回内容不像安装指南')
    dest.parent.mkdir(parents=True,exist_ok=True)
    dest.write_text(content,encoding='utf-8')
    return {'guide':str(dest.resolve()),'sha256_downloaded_bytes':hashlib.sha256(raw).hexdigest(),'url':URL}

def main():
    p=argparse.ArgumentParser(); p.add_argument('--guide-out',type=Path); a=p.parse_args()
    info={'os':platform.system(),'architecture':platform.machine(),'python':sys.version.split()[0],'tools':{x:shutil.which(x) for x in ('node','npm','winget','brew','curl','git')},'official_guide_url':URL}
    if a.guide_out:
        try: info.update(fetch(a.guide_out))
        except Exception as e:
            info['guide_error']=str(e); print(json.dumps(info,ensure_ascii=False,indent=2)); return 2
    print(json.dumps(info,ensure_ascii=False,indent=2)); return 0
if __name__=='__main__': sys.exit(main())
