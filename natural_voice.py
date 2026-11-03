"""Local streaming cloned TTS worker. No API credentials or network requests."""
import base64,json,sys,time
from pathlib import Path

ROOT=Path(__file__).resolve().parent

def main():
    import torch
    import numpy as np
    from sopro import SoproTTS
    from speech_core import spoken_english
    torch.set_num_threads(4);torch.set_num_interop_threads(1)
    model=None;references={}
    def emit(value):print(json.dumps(value,ensure_ascii=True,separators=(',',':')),flush=True)
    def prepare(directory):
        nonlocal model
        if model is None:model=SoproTTS.from_pretrained(str(ROOT/'models/sopro'),device='cpu')
        if not directory:raise ValueError('No employee voice selected')
        path=Path(directory).resolve()
        if str(path) not in references:references[str(path)]=model.prepare_reference(ref_audio_path=str(path/'reference.wav'),stream=True)
        return references[str(path)]
    emit({'ready':True,'api_calls':0})
    while True:
        raw=sys.stdin.buffer.readline(1024*1024+1)
        if not raw:return
        try:
            request=json.loads(raw);started=time.perf_counter();ref=prepare(request.get('reference_directory'))
            if request['operation']=='warmup':emit({'warmed':True,'api_calls':0});continue
            if request['operation']!='tts':raise ValueError('Unsupported operation')
            text=spoken_english(request['text']);samples=0;first=None;count=0
            for chunk in model.stream(text,ref=ref,lang='en',max_seconds=25):
                values=chunk.detach().cpu().numpy().astype(np.float32).reshape(-1)
                if not len(values):continue
                if not np.isfinite(values).all():raise ValueError('Invalid audio')
                samples+=len(values)
                if samples>model.sample_rate*30:raise ValueError('Audio too long')
                pcm=(np.clip(values,-.98,.98)*32767).astype('<i2').tobytes()
                if first is None:first=time.perf_counter()-started
                emit({'audio_chunk':base64.b64encode(pcm).decode(),'sample_rate':model.sample_rate,'sequence':count});count+=1
            if not count:raise ValueError('No audio')
            emit({'finished':True,'tts_model':'sopro','tts_s':time.perf_counter()-started,'first_audio_s':first,
                  'audio_duration_s':samples/model.sample_rate,'chunks':count,'spelled_words':[]})
        except Exception as exc:
            emit({'error':'本地自然音色生成失败，请检查员工参考录音和模型。','error_code':type(exc).__name__})

if __name__=='__main__':main()
