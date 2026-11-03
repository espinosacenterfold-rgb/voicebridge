"""Persistent isolated local ASR/TTS worker. Receives no API keys or network jobs."""
import base64
import json
from pathlib import Path
import re
import sys
import time
import wave
import os

ROOT=Path(__file__).resolve().parent


def main():
    import numpy as np
    import sherpa_onnx
    from speech_core import spoken_english, SpeechError
    asrdir=ROOT/'models/sensevoice';ttsdir=ROOT/'models/kokoro'
    started=time.perf_counter()
    asr=None
    engines={}
    def get_tts(name):
        if name not in ('kokoro','kitten','zipvoice'):raise SpeechError('不支持的音色引擎。')
        if name not in engines:
            if name=='kokoro':
                model=sherpa_onnx.OfflineTtsModelConfig(kokoro=sherpa_onnx.OfflineTtsKokoroModelConfig(
                    model=str(ttsdir/'model.int8.onnx'),voices=str(ttsdir/'voices.bin'),tokens=str(ttsdir/'tokens.txt'),
                    lexicon=str(ttsdir/'lexicon.txt')+','+str(ttsdir/'custom.txt')),num_threads=2,provider='cpu')
            elif name=='kitten':
                folder=ROOT/'models/kitten'
                model=sherpa_onnx.OfflineTtsModelConfig(kitten=sherpa_onnx.OfflineTtsKittenModelConfig(
                    model=str(folder/'model.int8.onnx'),voices=str(folder/'voices.bin'),tokens=str(folder/'tokens.txt'),
                    lexicon=str(ttsdir/'lexicon.txt')+','+str(ttsdir/'custom.txt')),num_threads=2,provider='cpu')
            else:
                folder=ROOT/'models/zipvoice'
                model=sherpa_onnx.OfflineTtsModelConfig(zipvoice=sherpa_onnx.OfflineTtsZipvoiceModelConfig(
                    tokens=str(folder/'tokens.txt'),encoder=str(folder/'encoder.int8.onnx'),decoder=str(folder/'decoder.int8.onnx'),
                    vocoder=str(folder/'vocos_24khz.onnx'),lexicon=str(folder/'lexicon.txt')+','+str(folder/'lexicon-en-us.txt')),
                    num_threads=2,provider='cpu')
            engines[name]=sherpa_onnx.OfflineTts(sherpa_onnx.OfflineTtsConfig(model=model,max_num_sentences=1))
        return engines[name]
    lexicon=set()
    for f in ('lexicon.txt','custom.txt'):
        for line in (ttsdir/f).read_text(encoding='utf-8').splitlines():
            if '||' in line:lexicon.add(line.split('||',1)[0].strip().lower())
    def emit(d):print(json.dumps(d,ensure_ascii=True,separators=(',',':')),flush=True)
    emit({'ready':True,'load_s':time.perf_counter()-started,'api_calls':0})
    references={}
    while True:
        raw=sys.stdin.buffer.readline(1024*1024+1)
        if not raw:break
        try:
            if len(raw)>1024*1024:raise SpeechError('本地任务超过上限。')
            d=json.loads(raw);started=time.perf_counter()
            if d['operation']=='warmup':
                if d.get('role')=='asr':
                    if asr is None:
                        asr=sherpa_onnx.OfflineRecognizer.from_sense_voice(model=str(asrdir/'model.int8.onnx'),
                            tokens=str(asrdir/'tokens.txt'),language='zh',use_itn=True,num_threads=2,provider='cpu')
                else:get_tts(d.get('engine','zipvoice'))
                emit({'warmed':True,'elapsed_s':time.perf_counter()-started,'api_calls':0})
            elif d['operation']=='asr':
                if asr is None:
                    asr=sherpa_onnx.OfflineRecognizer.from_sense_voice(model=str(asrdir/'model.int8.onnx'),
                        tokens=str(asrdir/'tokens.txt'),language='zh',use_itn=True,num_threads=2,provider='cpu')
                pcm=base64.b64decode(d['pcm'],validate=True)
                if not pcm or len(pcm)%2 or len(pcm)>16000*2*12:raise SpeechError('录音为空、格式错误或超过 12 秒。')
                stream=asr.create_stream();stream.accept_waveform(16000,np.frombuffer(pcm,dtype='<i2').astype(np.float32)/32768)
                asr.decode_stream(stream)
                text=stream.result.text.strip()
                if not text:raise SpeechError('没有识别到中文，请检查收音后再录。')
                emit({'text':text,'asr_s':time.perf_counter()-started})
            elif d['operation']=='tts':
                name=d.get('engine','kokoro');tts=get_tts(name)
                speed=float(d.get('speed',1.05));sid=int(d.get('sid',1))
                if not .85<=speed<=1.2 or (name!='zipvoice' and not 0<=sid<tts.num_speakers):raise SpeechError('音色或语速超出范围。')
                text=spoken_english(d['text'])
                if re.search(r'[^\x00-\x7f]',text):raise SpeechError('译文包含当前英语音色无法可靠处理的字符，未播放。')
                missing=[]
                def word(m):
                    w=m[0]
                    if w.lower() in lexicon:return w
                    parts=w.replace("'",'')
                    if parts.isalpha() and all(c.lower() in lexicon for c in parts):
                        missing.append(w);return ' '.join(parts)
                    raise SpeechError('遇到不能可靠发音的词，请修改英文后重试。')
                spoken=re.sub(r"[A-Za-z]+(?:'[A-Za-z]+)?",word,text)
                if name=='zipvoice':
                    directory=d.get('reference_directory')
                    if not directory:raise SpeechError('请先选择当前员工自己的音色。')
                    private=Path(directory).resolve();ident=str(private)
                    if ident not in references:
                        settings=json.loads((private/'voice.json').read_text(encoding='utf-8'))
                        with wave.open(str(private/'reference.wav'),'rb') as f:
                            if f.getnchannels()!=1 or f.getsampwidth()!=2:raise SpeechError('本人参考音频需要单声道 PCM16 WAV。')
                            ref_rate=f.getframerate();ref_pcm=f.readframes(f.getnframes())
                        ref_text=settings['reference_text']
                        if not isinstance(ref_text,str) or not ref_text.strip() or len(ref_pcm)>ref_rate*2*30:raise SpeechError('本人参考录音或文本无效。')
                        references[ident]=(np.frombuffer(ref_pcm,dtype='<i2').astype(np.float32)/32768,ref_rate,ref_text)
                    reference=references[ident]
                    config=sherpa_onnx.GenerationConfig();config.reference_audio=reference[0];config.reference_sample_rate=reference[1]
                    config.reference_text=reference[2];config.num_steps=4;config.speed=speed
                    audio=tts.generate(spoken,config)
                else:audio=tts.generate(spoken,sid=sid,speed=speed)
                samples=np.asarray(audio.samples,dtype=np.float32)
                if audio.sample_rate<=0 or not len(samples) or len(samples)>audio.sample_rate*30 or not np.isfinite(samples).all():
                    raise SpeechError('合成音频无效或超过 30 秒；没有播放。')
                # Lower peaks only; do not amplify quiet segments or claim a loudness target.
                peak=float(np.max(np.abs(samples)))
                if peak>.9:samples=samples*(.9/peak)
                pcm=(samples*32767).astype('<i2').tobytes()
                emit({'pcm':base64.b64encode(pcm).decode('ascii'),'sample_rate':audio.sample_rate,
                      'tts_model':name,'tts_s':time.perf_counter()-started,'audio_duration_s':len(samples)/audio.sample_rate,
                      'spelled_words':missing,'spoken_text':spoken})
            else:raise SpeechError('不支持的本地语音操作。')
        except (ValueError,KeyError,TypeError,SpeechError):
            # Details cannot contain a provider key; model tracebacks and raw data stay out of logs.
            emit({'error':'本地识别或合成失败：请检查音频、英文内容和模型文件；不会自动重试。'})
        except Exception:
            emit({'error':'本地语音引擎异常，已停止该条任务。'})


if __name__=='__main__':main()
