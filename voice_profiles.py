"""Per-computer employee voice profiles, kept outside the distributable app."""
import datetime as dt
import json
from pathlib import Path
import shutil
import uuid
import wave

from diagnostics import data_directory
from native_audio import level_metrics
from speech_core import rms

VOICE_PROMPT='大家好，欢迎来到这里，很高兴认识你。'


def trim_reference(pcm,rate=16000):
    block=rate//10*2;pieces=[pcm[i:i+block] for i in range(0,len(pcm)//2*2,block)]
    voiced=[i for i,piece in enumerate(pieces) if rms(piece)>=.008]
    if not voiced:raise ValueError('没有录到清晰人声，请检查麦克风后重录。')
    return b''.join(pieces[max(0,voiced[0]-1):min(len(pieces),voiced[-1]+3)])


class VoiceStore:
    def __init__(self,directory=None):
        self.root=Path(directory) if directory else data_directory()/'voices'
        self.root.mkdir(parents=True,exist_ok=True)
        self.state=self.root/'selected.json'

    def profiles(self):
        found=[]
        for path in self.root.glob('*/voice.json'):
            try:
                d=json.loads(path.read_text(encoding='utf-8'))
                if not (path.parent/'reference.wav').is_file():continue
                found.append({'id':path.parent.name,'name':d.get('name','未命名声音'),'directory':path.parent,
                              'reference_seconds':float(d.get('reference_seconds',0)),'created_at':d.get('created_at','')})
            except (OSError,ValueError):continue
        return sorted(found,key=lambda row:(row['created_at'],row['id']))

    def selected(self):
        try:ident=json.loads(self.state.read_text(encoding='utf-8'))['id']
        except (OSError,ValueError,KeyError):return None
        return next((row for row in self.profiles() if row['id']==ident),None)

    def select(self,ident):
        selected=next((row for row in self.profiles() if row['id']==ident),None)
        if selected is None:raise ValueError('音色不存在，请重新选择。')
        self.state.write_text(json.dumps({'id':ident}),encoding='utf-8')
        return selected

    def delete(self,ident):
        # 删除一个声音档案（整个文件夹，含 reference.wav 和 voice.json）。
        # 如果删的是当前选中的，就改选剩下的第一个；一个不剩就清除选中。
        target=next((row for row in self.profiles() if row['id']==ident),None)
        if target is None:raise ValueError('音色不存在，请重新选择。')
        folder=Path(target['directory'])
        if folder.resolve().parent!=self.root.resolve() or not folder.is_dir():
            raise ValueError('音色不存在，请重新选择。')
        try:was_selected=json.loads(self.state.read_text(encoding='utf-8'))['id']==ident
        except (OSError,ValueError,KeyError):was_selected=False
        shutil.rmtree(folder)
        if was_selected:
            remaining=self.profiles()
            if remaining:self.select(remaining[0]['id'])
            elif self.state.exists():self.state.unlink()
        return target['name']

    def create(self,name,pcm,reference_text,rate=16000):
        name=name.strip();reference_text=reference_text.strip()
        if not name or len(name)>60:raise ValueError('请填写 1–60 字的声音名称。')
        if not reference_text or len(reference_text)>300:raise ValueError('请核对参考录音的原文。')
        if len(pcm)>rate*2*15:raise ValueError('参考录音请控制在 15 秒以内。')
        pcm=trim_reference(pcm,rate);metrics=level_metrics(pcm,rate)
        if not 1.5<=metrics['duration_s']<=15 or not metrics['contains_signal']:
            raise ValueError('需要 1.5–15 秒有清晰人声的录音，请重新录制。')
        if metrics['clipped_fraction']>.01:raise ValueError('录音有较多爆音，请降低麦克风音量后重录。')
        folder=self.root/uuid.uuid4().hex
        folder.mkdir()
        with wave.open(str(folder/'reference.wav'),'wb') as f:
            f.setnchannels(1);f.setsampwidth(2);f.setframerate(rate);f.writeframes(pcm)
        settings={'name':name,'reference_text':reference_text,'created_at':dt.datetime.now(dt.timezone.utc).isoformat(),
                  'reference_seconds':metrics['duration_s'],'storage':'this computer only','uploaded':False}
        (folder/'voice.json').write_text(json.dumps(settings,ensure_ascii=False,indent=2),encoding='utf-8')
        return self.select(folder.name)

    def import_legacy(self,source):
        source=Path(source)
        marker=self.root/'legacy-imported.json'
        if marker.exists() or not (source/'voice.json').is_file():return
        settings=json.loads((source/'voice.json').read_text(encoding='utf-8'))
        with wave.open(str(source/'reference.wav'),'rb') as f:
            if (f.getnchannels(),f.getsampwidth(),f.getframerate())!=(1,2,16000):return
            pcm=f.readframes(f.getnframes())
        profile=self.create('本机旧测试音色',pcm,settings['reference_text'])
        marker.write_text(json.dumps({'id':profile['id']}),encoding='utf-8')
