"""Offline SenseVoice comparison on one supplied WAV; no prompts or API calls."""
import argparse
import datetime as dt
import hashlib
import importlib.metadata
import json
from pathlib import Path
import platform
import time
import wave

import numpy as np
import sherpa_onnx


def main():
    p=argparse.ArgumentParser()
    p.add_argument('wav',type=Path)
    p.add_argument('--model-dir',required=True,type=Path)
    p.add_argument('--out',required=True,type=Path)
    args=p.parse_args()
    if args.out.exists():p.error('Output exists; preserve previous measurements.')
    with wave.open(str(args.wav),'rb') as f:
        if (f.getnchannels(),f.getsampwidth(),f.getcomptype())!=(1,2,'NONE'):
            p.error('Expected mono PCM16 input; no silent conversion.')
        sr=f.getframerate();raw=f.readframes(f.getnframes())
    samples=np.frombuffer(raw,dtype='<i2').astype(np.float32)/32768
    model=args.model_dir/'model.int8.onnx'
    if not model.exists():model=args.model_dir/'model.onnx'
    tokens=args.model_dir/'tokens.txt'
    result={'date':dt.datetime.now(dt.timezone(dt.timedelta(hours=8))).isoformat(),
            'kind':'user_recording_offline_asr_comparison','engine':'sherpa-onnx','version':importlib.metadata.version('sherpa-onnx'),
            'host':{'os':platform.system(),'architecture':platform.machine(),'threads':2,'provider':'cpu'},
            'input_sha256':hashlib.sha256(args.wav.read_bytes()).hexdigest(),'audio_duration_s':len(samples)/sr,
            'model_files':[{'name':x.name,'sha256':hashlib.sha256(x.read_bytes()).hexdigest()} for x in (model,tokens)],
            'model':args.model_dir.name,'language':'zh','api_calls':0,'prompt_or_hotwords_provided':False,
            'trials':[],'timing_limits':'File-only CPU measurements on cloud host, not mouth-to-audible latency or Windows hardware performance.'}
    for itn in (False,True):
        started=time.perf_counter()
        rec=sherpa_onnx.OfflineRecognizer.from_sense_voice(model=str(model),tokens=str(tokens),num_threads=2,provider='cpu',language='zh',use_itn=itn)
        load=time.perf_counter()-started
        stream=rec.create_stream();stream.accept_waveform(sr,samples)
        started=time.perf_counter();rec.decode_stream(stream);elapsed=time.perf_counter()-started
        row={'use_itn':itn,'text':stream.result.text,'language':getattr(stream.result,'lang',None),'model_load_s':load,'file_decode_s':elapsed}
        result['trials'].append(row)
        print(json.dumps(row,ensure_ascii=False),flush=True)
        del stream,rec
    args.out.parent.mkdir(parents=True,exist_ok=True)
    args.out.write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf-8')


if __name__=='__main__':main()
