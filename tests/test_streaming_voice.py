import base64,ctypes as C,io,json,queue,struct,sys,threading
from pathlib import Path
from unittest.mock import Mock,patch
import pytest
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from native_audio import NativeAudio,AudioError
from speech_process import Processes
from speech_core import SpeechError
from test_native_audio import FakeAudio
from test_speech_pipeline import bare_app,run_one


def test_stream_pcm_keeps_one_device_open_and_preserves_sample_order():
    api=FakeAudio();played=[]
    def write(handle,pointer,size):
        header=pointer._obj;played.append(C.string_at(header.lpData,header.dwBufferLength));header.dwFlags|=1
        return api.result('waveOutWrite')
    api.waveOutWrite=write
    source=queue.Queue();pieces=[struct.pack('<h',value)*7200 for value in (1000,2000,-1000)]
    for piece in pieces:source.put(piece)
    source.put(None);started=[]
    result=NativeAudio(api).play_stream(0,source,24000,threading.Event(),on_started=started.append)
    assert b''.join(played)==b''.join(pieces)
    assert api.calls.count('waveOutOpen')==1 and api.calls.count('waveOutClose')==1
    assert api.calls.count('waveOutUnprepareHeader')==len(played)
    assert len(started)==1 and not result['cancelled']


def test_stream_cancel_resets_device_and_never_submits_later_chunks():
    api=FakeAudio(hang=True);stop=threading.Event();source=queue.Queue();source.put(b'\0'*24000);source.put(b'\0'*24000);source.put(None)
    def write(*args):stop.set();return api.result('waveOutWrite')
    api.waveOutWrite=write
    result=NativeAudio(api).play_stream(0,source,24000,stop)
    assert result['cancelled'] and api.calls.count('waveOutWrite')==1
    assert api.calls[-3:]==['waveOutReset','waveOutUnprepareHeader','waveOutClose']


def test_stream_invalid_pcm_closes_output():
    api=FakeAudio();source=queue.Queue();source.put(b'odd')
    with pytest.raises(AudioError,match='无效'):NativeAudio(api).play_stream(0,source,24000,threading.Event())
    assert api.calls[-1]=='waveOutClose'


def test_persistent_api_reuses_one_process_and_does_not_retry():
    class Child:
        def __init__(self):
            self.stdin=io.BytesIO();self.stdout=io.BytesIO(b'{"ready":true}\n'+b'{"result":{"text":"Hello","diagnostic":{"http_status":200}}}\n'*2);self.returncode=None
        def poll(self):return self.returncode
        def kill(self):self.returncode=-1
        def wait(self,timeout):return self.returncode
    process=Processes(Path('/unused'));child=Child();events=[]
    with patch.object(process,'launch',return_value=child) as launch:
        for _ in range(2):assert process.translate_persistent('你好',Path('/profile'),'SYNTHETIC_SECRET','DUMMY_KEY',threading.Event(),events.append)['text']=='Hello'
    assert launch.call_count==1
    assert [row['event'] for row in events].count('api_send')==2
    assert 'SYNTHETIC_SECRET' not in json.dumps(events)
    process.cancel()


def test_streamed_preview_uses_stream_output_and_no_text_api():
    app=bare_app();stop=threading.Event()
    def stream(request,stop,on_audio,*args,**kwargs):
        for _ in range(2):on_audio(base64.b64encode(b'\0'*24000).decode(),24000)
        return {'tts_s':.2,'first_audio_s':.1,'audio_duration_s':1,'spelled_words':[]}
    app.voice_processes.stream_tts.side_effect=stream;app.audio.play_stream.return_value={'cancelled':False,'stream_underruns':0}
    run_one(app,('preview','Hello!',{'engine':'sopro','speed':1,'sid':0,'output':{'id':0,'name':'Output'},'reference_directory':'/voice'},0,stop,0))
    app.audio.play_pcm.assert_not_called();app.audio.play_stream.assert_called_once();app.processes.translate.assert_not_called()
    assert app.metrics[0]['first_audio_s']==.1


def test_stream_synthesis_failure_cancels_waiting_playback():
    app=bare_app();stop=threading.Event();app.voice_processes.stream_tts.side_effect=SpeechError('model failed')
    run_one(app,('preview','Hello!',{'engine':'sopro','speed':1,'sid':0,'output':{'id':0,'name':'Output'}},0,stop,0))
    assert stop.is_set();app.audio.play_stream.assert_not_called()
    assert any(value[1]=='fatal' for value in list(app.events.queue))


def test_pool_refuses_redirect_without_retry_or_forwarding_credentials():
    from pooled_gateway import PooledOpener
    import urllib.request,urllib.error
    opener=PooledOpener();response=Mock(status=302,headers={'Location':'https://other.invalid/'})
    response.read.return_value=b'{}';opener.pool=Mock();opener.pool.request.return_value=response
    request=urllib.request.Request('https://token.sensenova.cn/v1/chat/completions',data=b'{}',headers={'Authorization':'Bearer SYNTHETIC_SECRET'})
    with patch('pooled_gateway.urllib.request.getproxies',return_value={}):
        with pytest.raises(urllib.error.HTTPError):opener(request)
    opener.pool.request.assert_called_once()
    assert opener.pool.request.call_args.kwargs['redirect'] is False
    assert opener.pool.request.call_args.kwargs['retries'] is False
