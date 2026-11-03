"""Real local ASR+TTS and explicitly mocked text transport; never calls an API."""
from pathlib import Path
import base64
import hashlib
import json
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import wave

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from speech_process import Processes
from text_gateway import request_translation,load_profile


class FakeReply:
    def __enter__(self):return self
    def __exit__(self,*a):pass
    def read(self,n):return json.dumps({'choices':[{'message':{'content':'Testing, testing, testing. 123456.'},'finish_reason':'stop'}],'usage':{}}).encode()


def main():
    import os
    wav=Path(sys.argv[1]);result_path=Path(sys.argv[2]);results=[]
    if result_path.exists():raise SystemExit('Preserve previous result')
    with tempfile.TemporaryDirectory(prefix='tk-voice-smoke-') as temp:
        root=Path(temp)
        for name in ['speech_engine.py','speech_core.py']:shutil.copyfile(ROOT/name,root/name)
        (root/'models').symlink_to(ROOT/'models/voice-integration',target_is_directory=True)
        client=Processes(root);stop=threading.Event()
        try:
            with wave.open(str(wav),'rb') as f:pcm=f.readframes(f.getnframes())
            asr=client.local({'operation':'asr','pcm':base64.b64encode(pcm).decode()},stop)
            prior=os.environ.get('SENSENOVA_API_KEY')
            os.environ['SENSENOVA_API_KEY']='offline-test-dummy-not-a-credential'
            try:
                translated=request_translation(asr['text'],load_profile(),mode='host',allow_usage=True,opener=lambda *a,**kw:FakeReply())
            finally:
                if prior is None:os.environ.pop('SENSENOVA_API_KEY',None)
                else:os.environ['SENSENOVA_API_KEY']=prior
            texts=[('accepted-recording-mocked-translation',translated['text']),('greeting','Hi everyone! Welcome to our live stream. Feel free to ask me a question.'),('price','One piece is RM29.90. Two pieces are RM55, not RM15. Shipping is charged separately.')]
            for engine,label,text in [(engine,label,text) for engine in ('kitten','kokoro') for label,text in texts]:
                t=time.perf_counter()
                result=client.local({'operation':'tts','text':text,'speed':1.05,'sid':0,'engine':engine},stop)
                data=base64.b64decode(result['pcm'],validate=True)
                output=ROOT/'results'/('voice-'+engine+'-'+label+'.wav')
                with wave.open(str(output),'wb') as f:f.setnchannels(1);f.setsampwidth(2);f.setframerate(result['sample_rate']);f.writeframes(data)
                results.append({'id':label,'engine':engine,'text':text,'spoken_text':result['spoken_text'],'spelled_words':result['spelled_words'],'tts_s':result['tts_s'],'roundtrip_local_process_s':time.perf_counter()-t,'audio_duration_s':result['audio_duration_s'],'sample_rate':result['sample_rate'],'output_sha256':hashlib.sha256(output.read_bytes()).hexdigest()})
                print(json.dumps(results[-1],ensure_ascii=False),flush=True)
            d={'kind':'real_local_asr_tts_with_mocked_translation_transport','input_sha256':hashlib.sha256(wav.read_bytes()).hexdigest(),'asr':asr,'translation':{'transport':'mocked; fixed English reference returned; no model translation performed'},'api_calls':0,'output_trials':results,'windows_execution':False,'audibility_human_review':False}
            result_path.write_text(json.dumps(d,ensure_ascii=False,indent=2),encoding='utf-8')
        finally:client.cancel()


if __name__=='__main__':main()
