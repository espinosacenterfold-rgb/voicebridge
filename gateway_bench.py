"""Small reproducible text test. Default is dry-run, no network or charges.

--allow-usage permits consumption of API credits/billing; it is not a money cap.
The sample corpus is synthetic. No viewers or TikTok accounts are accessed.
"""
import argparse
import datetime as dt
import getpass
import hashlib
import json
import os
from pathlib import Path

from text_gateway import ROOT, load_profile, payload_for, request_translation
from portable_support import writable_directory


def cases():
    d=json.loads((ROOT/'samples.json').read_text(encoding='utf-8-sig'))
    host=[{'id':x['id'],'mode':'host','input':x['zh'],'reference':x['en_reference']}
          for x in d['speech']]
    comments=[{'id':x['id'],'mode':'comment','input':x['text'],'reference':x['zh_reference']}
              for x in d['comments']]
    smoke=[next(x for x in host if x['id']=='price'),
           next(x for x in comments if x['id']=='ms'),
           next(x for x in comments if x['id']=='mixed')]
    return smoke+[x for x in host+comments if (x['mode'],x['id']) not in
                  {(y['mode'],y['id']) for y in smoke}]


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--profile',type=Path,default=ROOT/'profiles/sensenova.json')
    p.add_argument('--limit',type=int,default=3)
    p.add_argument('--allow-usage',action='store_true')
    p.add_argument('--prompt-key',action='store_true')
    p.add_argument('--output',type=Path)
    a=p.parse_args()
    if not 1 <= a.limit <= 19:p.error('--limit 必须为 1–19')
    if a.output and a.output.exists():
        p.error('输出文件已存在；请换新文件名，保留旧结果。')
    if a.output and not writable_directory(a.output.parent):
        p.error('输出目录不可写；没有发送 API 请求。')
    profile=load_profile(a.profile)
    selected=cases()[:a.limit]
    if not a.allow_usage:
        result={'executed':False,'kind':'dry_run','planned_requests':len(selected),
                'model':profile.model,'base_url':profile.base_url,
                'maximum_requested_output_tokens':len(selected)*profile.max_tokens,
                'currency_cost':'unknown: no official monetary tariff supplied',
                'cases':[{'id':x['id'],'mode':x['mode'],
                          'payload':payload_for(x['input'],profile,x['mode'])} for x in selected]}
    else:
        if a.prompt_key and not os.environ.get(profile.api_key_env):
            os.environ[profile.api_key_env]=getpass.getpass('API key（隐藏输入，不写磁盘）: ')
        rows=[]
        for x in selected:
            try:
                value=request_translation(x['input'],profile,x['mode'],True)
                rows.append({**x,**value,'status':'returned_unreviewed'})
                print(x['mode'],x['id'],value['text'],flush=True)
            except (ValueError,RuntimeError) as exc:
                rows.append({'id':x['id'],'mode':x['mode'],'status':'failed','error':str(exc)})
                print(str(exc),flush=True)
                break  # quota/network failures do not trigger additional requests
        result={'executed':True,'kind':'real_text_API_attempts',
                'at':dt.datetime.now(dt.timezone(dt.timedelta(hours=8))).isoformat(),
                'profile_sha256':hashlib.sha256(a.profile.read_bytes()).hexdigest(),
                'provider_name':profile.name,'base_url':profile.base_url,
                'model':profile.model,'results':rows,'semantic_review':'not yet performed',
                'currency_cost':'not computed; token/credit quotas are not monetary prices',
                'speech_test':False}
    if a.output:
        a.output.parent.mkdir(parents=True,exist_ok=True)
        with a.output.open('x',encoding='utf-8') as f:
            f.write(json.dumps(result,ensure_ascii=False,indent=2))
    elif not a.allow_usage:print(json.dumps(result,ensure_ascii=False,indent=2))
    if a.allow_usage and any(x['status']=='failed' for x in result['results']):
        raise SystemExit(1)


if __name__=='__main__':main()
