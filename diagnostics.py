"""Small structured diagnostics. Never records request bodies, audio, or credentials."""
import datetime as dt
import json
import os
from pathlib import Path
import re
import threading
import uuid


def data_directory():
    return Path(os.environ.get('LOCALAPPDATA') or Path.home()/'.local/share')/'TkTranslator'


def redact(value, secrets=()):
    text=str(value)
    for secret in secrets:
        if secret:text=text.replace(secret,'[已隐藏]')
    text=re.sub(r'(?i)\bBearer\s+[^\s,;"}]+','Bearer [已隐藏]',text)
    text=re.sub(r'\bsk-[A-Za-z0-9_-]+','[已隐藏密钥]',text)
    text=re.sub(r'(?i)(api[_ -]?key|authorization|password|token|secret)(["\s]*[:=]["\s]*)[^\s,;"}]+',r'\1\2[已隐藏]',text)
    return text[:2000]


class SessionLog:
    def __init__(self,directory=None):
        folder=Path(directory) if directory else data_directory()/'logs'
        folder.mkdir(parents=True,exist_ok=True)
        stamp=dt.datetime.now(dt.timezone(dt.timedelta(hours=8))).strftime('%Y%m%d-%H%M%S')
        self.path=folder/f'session-{stamp}-{uuid.uuid4().hex[:8]}.jsonl'
        self.lock=threading.Lock()

    def add(self,event,**fields):
        safe={'time':dt.datetime.now(dt.timezone(dt.timedelta(hours=8))).isoformat(timespec='milliseconds'),'event':event}
        # Explicit metadata only. Never serialize arbitrary response/request objects.
        allowed={'stage','message','job_id','elapsed_s','timeout_s','http_status','provider_code','request_id',
                 'model','prompt_tokens','completion_tokens','total_tokens','finish_reason','input_queue','tts_queue','audio_queue','request_number'}
        for name,value in fields.items():
            if name not in allowed or value is None:continue
            safe[name]=value if isinstance(value,(int,float,bool)) else redact(value)
        with self.lock:
            with self.path.open('a',encoding='utf-8') as output:output.write(json.dumps(safe,ensure_ascii=False)+'\n')
        return safe
