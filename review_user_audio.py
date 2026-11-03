"""Offline review of a user-supplied WAV. No API calls or uploads.

Inference timings are file decode timings on this machine, not LIVE latency.
"""
import argparse
import datetime as dt
import hashlib
import importlib.metadata
import json
from pathlib import Path
import time
import wave

from native_audio import level_metrics


def main():
    p=argparse.ArgumentParser()
    p.add_argument('wav',type=Path)
    p.add_argument('--model-dir',type=Path)
    p.add_argument('--out',required=True,type=Path)
    args=p.parse_args()
    if args.out.exists():p.error('Choose a new output path; existing results are preserved.')
    with wave.open(str(args.wav),'rb') as f:
        rate=f.getframerate();channels=f.getnchannels();width=f.getsampwidth()
        count=f.getnframes();compression=f.getcomptype();pcm=f.readframes(count)
    if channels!=1 or width!=2 or compression!='NONE':
        p.error('This reviewer accepts mono PCM16 WAV only; no silent conversion.')
    report={'kind':'user_supplied_file_offline_review','review_time':dt.datetime.now(dt.timezone(dt.timedelta(hours=8))).isoformat(),
            'filename':args.wav.name,'sha256':hashlib.sha256(args.wav.read_bytes()).hexdigest(),
            'format':{'sample_rate':rate,'channels':channels,'sample_width_bytes':width,'frames':count,'compression':compression},
            'levels':level_metrics(pcm,rate),
            'one_second_windows':[{'start_s':i//(rate*2),**level_metrics(pcm[i:i+rate*2],rate)} for i in range(0,len(pcm),rate*2)],
            'api_calls':0,'asr':None,'not_verified':['human listening judgement','playback device audibility','live speech latency','long-running capture','phone input','TikTok transmission']}
    if args.model_dir:
        import numpy as np
        import sherpa_onnx
        model=args.model_dir
        paths={x:model/y for x,y in [('encoder','tiny-encoder.int8.onnx'),('decoder','tiny-decoder.int8.onnx'),('tokens','tiny-tokens.txt')]}
        started=time.perf_counter()
        rec=sherpa_onnx.OfflineRecognizer.from_whisper(**{k:str(v) for k,v in paths.items()},language='zh',task='transcribe',num_threads=2,provider='cpu')
        load_s=time.perf_counter()-started
        stream=rec.create_stream();stream.accept_waveform(rate,np.frombuffer(pcm,dtype='<i2').astype(np.float32)/32768)
        started=time.perf_counter();rec.decode_stream(stream);decode_s=time.perf_counter()-started
        report['asr']={'engine':'sherpa-onnx','version':importlib.metadata.version('sherpa-onnx'),
                       'model':'Whisper multilingual tiny INT8','threads':2,'provider':'CPU','task':'transcribe','language':'zh',
                       'model_files':[{'file':v.name,'sha256':hashlib.sha256(v.read_bytes()).hexdigest()} for v in paths.values()],
                       'recognized_text_unverified':stream.result.text,'model_load_s':load_s,'file_decode_s':decode_s,
                       'realtime_factor_file_only':decode_s/(count/rate),'reference_transcript_supplied':False}
    args.out.parent.mkdir(parents=True,exist_ok=True)
    args.out.write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
    print(json.dumps(report,ensure_ascii=False,indent=2))


if __name__=='__main__':main()
