"""Reproducible CMUdict BSD pronunciation conversion; no external G2P service."""
from pathlib import Path
import argparse
import hashlib
import json
import re
import subprocess

MAP={'AA':'ɑ','AE':'æ','AH':'ʌ','AO':'ɔ','AW':'aʊ','AY':'aɪ','B':'b','CH':'tʃ','D':'d','DH':'ð','EH':'ɛ','ER':'ɜɹ','EY':'eɪ','F':'f','G':'ɡ','HH':'h','IH':'ɪ','IY':'i','JH':'dʒ','K':'k','L':'l','M':'m','N':'n','NG':'ŋ','OW':'oʊ','OY':'ɔɪ','P':'p','R':'ɹ','S':'s','SH':'ʃ','T':'t','TH':'θ','UH':'ʊ','UW':'u','V':'v','W':'w','Y':'j','Z':'z','ZH':'ʒ'}


def main():
    p=argparse.ArgumentParser();p.add_argument('source',type=Path);p.add_argument('output',type=Path);a=p.parse_args()
    rows={}
    for line in (a.source/'cmudict.dict').read_text(encoding='utf-8').splitlines():
        fields=line.split('#',1)[0].split()
        if len(fields)<2:continue
        word=re.sub(r'\(\d+\)$','',fields[0]).lower()
        if word in rows or not re.fullmatch(r"[a-z]+(?:['-][a-z]+)*",word):continue
        out=[]
        for phone in fields[1:]:
            base=phone.rstrip('012');stress=phone[len(base):]
            symbol=MAP[base]
            if base=='AH' and stress=='0':symbol='ə'
            if base=='ER' and stress=='0':symbol='əɹ'
            if stress in ('1','2'):out.append('ˈ' if stress=='1' else 'ˌ')
            out.extend(symbol)
        rows[word]=' '.join(out)
    a.output.parent.mkdir(parents=True,exist_ok=True)
    a.output.write_text('# Derived from CMUdict. See cmudict-LICENSE.txt and SOURCE.json.\n'+''.join(f'{w} || {phones}\n' for w,phones in sorted(rows.items())),encoding='utf-8')
    commit=subprocess.check_output(['git','-C',str(a.source),'rev-parse','HEAD'],text=True).strip()
    d={'source':'https://github.com/cmusphinx/cmudict','commit':commit,'source_dict_sha256':hashlib.sha256((a.source/'cmudict.dict').read_bytes()).hexdigest(),'derived_lexicon_sha256':hashlib.sha256(a.output.read_bytes()).hexdigest(),'word_entries':len(rows),'license':'BSD-style CMUdict license retained verbatim','conversion_script_sha256':hashlib.sha256(Path(__file__).read_bytes()).hexdigest()}
    a.output.with_name('SOURCE.json').write_text(json.dumps(d,indent=2),encoding='utf-8')
    print(json.dumps(d))


if __name__=='__main__':main()
