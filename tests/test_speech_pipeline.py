import ctypes as C
import json
from pathlib import Path
import queue
import struct
import subprocess
import sys
import threading
from unittest.mock import patch,Mock

import pytest
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from speech_core import CallBudget,SpeechError,Segmenter,numeric_guard,spoken_english
from speech_process import Processes
from native_audio import NativeAudio,AudioError
from test_native_audio import FakeAudio


def test_price_change_and_invented_number_blocked():
    with pytest.raises(SpeechError):numeric_guard('一件RM29.90，两件RM55，不是RM15','One RM29.90. Two RM15. Not RM15.')
    with pytest.raises(SpeechError):numeric_guard('价格RM29.90','RM29.90, guaranteed in 3 days')


def test_equal_decimal_prices_allowed_and_grouped_thousands():
    numeric_guard('RM29.90 RM55','RM29.9 RM55.00')
    numeric_guard('1000','1,000')


def test_dropped_duplicate_and_negative_number_blocked():
    with pytest.raises(SpeechError):numeric_guard('29.90和29.90','29.90')
    with pytest.raises(SpeechError):numeric_guard('-5','5')


@pytest.mark.parametrize('text,want',[('RM29.90','twenty nine ringgit and ninety sen'),
 ('RM0.05','zero ringgit and five sen'),('RM55','fifty five ringgit'),
 ('RM29.9','twenty nine ringgit and ninety sen'),('50%','fifty percent'),
 ('00123','zero zero one two three'),('-1.25','minus one point two five'),
 ('1,000','one thousand'),('10-12','ten to twelve')])
def test_numeric_speech_preserves_value(text,want):assert spoken_english(text).strip()==want


def test_invalid_fraction_of_sen_is_not_silently_rounded():
    with pytest.raises(SpeechError):spoken_english('RM29.999')


def block(value):return struct.pack('<h',value)*1600


def test_two_separate_utterances_do_not_repeat_or_accumulate():
    s=Segmenter();found=[]
    for cycle in range(2):
        for value in [0]*3+[2000]*5+[0]*8:
            result=s.feed(block(value))
            if result:found.append(result)
    assert len(found)==2
    assert len(found[0])<16000*2*2


def test_uninterrupted_speech_is_segmented_and_keeps_listening_without_losing_pcm():
    s=Segmenter();chunks=[block(2000) for _ in range(153)];found=[]
    for pcm in chunks:
        result=s.feed(pcm)
        if result:found.append(result)
    assert len(found)==3
    assert b''.join(found)+b''.join(s.active)==b''.join(chunks)
    assert all(len(pcm)<=16000*2*5.1 for pcm in found)


def test_quiet_input_never_creates_utterances():
    s=Segmenter()
    assert all(s.feed(block(0)) is None for _ in range(500))


def test_concurrent_attempts_cannot_exceed_session_budget():
    b=CallBudget();accepted=[]
    def reserve():
        try:accepted.append(b.reserve())
        except SpeechError:pass
    threads=[threading.Thread(target=reserve) for _ in range(40)]
    for t in threads:t.start()
    for t in threads:t.join()
    assert sorted(accepted)==list(range(1,11))
    assert b.used==10


def test_cancelled_request_never_starts_http_or_local_process(tmp_path):
    p=Processes(tmp_path);stop=threading.Event();stop.set()
    with patch.object(p,'launch',side_effect=AssertionError('Unexpected process')):
        with pytest.raises(SpeechError):p.translate('hi',tmp_path/'profile','dummy','DUMMY_KEY',stop)
        with pytest.raises(SpeechError):p.local({'operation':'asr'},stop)


def test_api_deadline_kills_process_without_retry(tmp_path):
    p=Processes(tmp_path);child=Mock();child.poll.return_value=1
    child.communicate.side_effect=[subprocess.TimeoutExpired('speech_http',12),(b'',b'')]
    with patch.object(p,'launch',return_value=child) as launch:
        with pytest.raises(SpeechError,match='12 秒'):p.translate('hi',tmp_path/'profile','not-a-real-key','DUMMY_KEY',threading.Event())
    assert launch.call_count==1;child.kill.assert_called_once()


def test_keys_not_in_command_line_or_engine_environment(tmp_path):
    p=Processes(tmp_path)
    with patch.dict('os.environ',{'SENSENOVA_API_KEY':'dummy-A','OPENAI_API_KEY':'dummy-B','OTHER_KEY':'dummy-C'}),patch('speech_process.subprocess.Popen') as spawn:
        p.launch('speech_engine.py','OTHER_KEY')
    env=spawn.call_args.kwargs['env'];args=spawn.call_args.args
    assert not set(('SENSENOVA_API_KEY','OPENAI_API_KEY','OTHER_KEY'))&set(env)
    assert all(x not in str(args) for x in ('dummy-A','dummy-B','dummy-C'))


def test_cancelled_playback_resets_and_closes():
    api=FakeAudio(hang=True);stop=threading.Event()
    def write(*args):stop.set();return 0
    api.waveOutWrite=write
    r=NativeAudio(api).play_pcm(0,block(2000),16000,stop)
    assert r['cancelled'] is True
    assert api.calls[-3:]==['waveOutReset','waveOutUnprepareHeader','waveOutClose']


def test_stopped_audio_never_reaches_device():
    api=FakeAudio();stop=threading.Event();stop.set()
    assert NativeAudio(api).play_pcm(0,block(2000),16000,stop)['cancelled']
    assert 'waveOutOpen' not in api.calls


class StreamAudio(FakeAudio):
    def __init__(self,overflow=False,fail=None):
        super().__init__(fail=fail);self.headers=[];self.started=False;self.overflow=overflow
    def waveInPrepareHeader(self,h,p,size):
        self.headers.append(p._obj);return self.result('waveInPrepareHeader')
    def fill(self,h):
        C.memmove(h.lpData,block(1000),3200);h.dwBytesRecorded=3200;h.dwFlags|=1
    def waveInAddBuffer(self,h,p,size):
        p._obj.dwFlags&=~1
        if self.started:
            index=self.headers.index(p._obj);self.fill(self.headers[(index+1)%8])
        return self.result('waveInAddBuffer')
    def waveInStart(self,h):
        self.started=True
        for header in (self.headers if self.overflow else self.headers[:1]):self.fill(header)
        return self.result('waveInStart')


def test_streaming_capture_cancel_releases_all_buffers():
    api=StreamAudio();stop=threading.Event();gen=NativeAudio(api).capture_chunks(0,stop)
    pieces=[next(gen) for _ in range(3)];stop.set()
    with pytest.raises(StopIteration):next(gen)
    assert all(x==block(1000) for x in pieces)
    assert api.calls.count('waveInUnprepareHeader')==8
    assert api.calls[-1]=='waveInClose'


def test_capture_overrun_is_visible_and_closes_device():
    api=StreamAudio(overflow=True)
    with pytest.raises(AudioError,match='丢音'):next(NativeAudio(api).capture_chunks(0,threading.Event()))
    assert api.calls[-1]=='waveInClose'


def test_partial_stream_setup_releases_prepared_buffers():
    api=StreamAudio(fail={'waveInPrepareHeader':7})
    with pytest.raises(AudioError):next(NativeAudio(api).capture_chunks(0,threading.Event()))
    assert 'waveInReset' in api.calls and api.calls[-1]=='waveInClose'


def bare_app():
    from speech_app import App
    app=App.__new__(App);app.events=queue.Queue();app.jobs=queue.Queue(maxsize=1);app.tts_jobs=queue.Queue(maxsize=1);app.audio_jobs=queue.Queue(maxsize=1)
    app.profile=Mock(api_key_env='DUMMY_KEY');app.profile_path=Path('/unused')
    app.budget=CallBudget();app.metrics=[];app.processes=Mock();app.voice_processes=Mock();app.audio=Mock()
    app.processes.translate_persistent=app.processes.translate
    return app


def test_pending_queue_is_bounded_and_overload_stops_session():
    app=bare_app();stop=threading.Event()
    app.enqueue('auto',b'1',{},0,stop);app.enqueue('auto',b'2',{},0,stop)
    assert app.jobs.qsize()==1 and stop.is_set()
    assert any(x[1]=='fatal' for x in list(app.events.queue))


def run_one(app,job):
    # Feed one real worker job, then an explicit shutdown marker.
    app.jobs=queue.Queue();app.tts_jobs=queue.Queue();app.audio_jobs=queue.Queue();app.jobs.put(job);app.jobs.put(None);app.worker()
    app.tts_jobs.put(None);app.synthesis_worker()
    app.audio_jobs.put(None);app.playback_worker()


def test_wrong_price_stops_before_synthesis_or_playback():
    app=bare_app();stop=threading.Event()
    app.processes.translate.return_value={'text':'RM15','usage':{},'text_request_elapsed_s':.01}
    run_one(app,('translate','RM55',{'key':'dummy'},0,stop,0))
    assert app.budget.used==1
    app.processes.local.assert_not_called();app.audio.play_pcm.assert_not_called()
    assert any(x[1]=='fatal' for x in list(app.events.queue))
    assert 'dummy' not in json.dumps(app.metrics)


def test_local_voice_preview_has_no_text_api_call():
    app=bare_app();stop=threading.Event()
    app.voice_processes.local.return_value={'pcm':'AAA=','sample_rate':24000,'tts_s':.1,'audio_duration_s':.1}
    app.audio.play_pcm.return_value={'cancelled':False,'submitted_monotonic':1}
    run_one(app,('preview','Hello!',{'speed':1.0,'sid':0,'output':{'id':0,'name':'Output'}},0,stop,0))
    app.processes.translate.assert_not_called()
    assert app.budget.used==0 and app.audio.play_pcm.call_count==1


def test_late_translation_after_stop_never_synthesized():
    app=bare_app();stop=threading.Event()
    def translate(*a,**kwargs):stop.set();return {'text':'RM55','text_request_elapsed_s':1}
    app.processes.translate.side_effect=translate
    run_one(app,('translate','RM55',{'key':'dummy'},0,stop,0))
    app.processes.local.assert_not_called();app.audio.play_pcm.assert_not_called()


def test_failed_sentence_prevents_next_pending_sentence_from_spending_quota():
    app=bare_app();stop=threading.Event()
    app.processes.translate.return_value={'text':'RM15','text_request_elapsed_s':.01}
    app.jobs=queue.Queue()
    app.jobs.put(('translate','RM55',{'key':'dummy'},0,stop,0))
    app.jobs.put(('translate','RM99',{'key':'dummy'},0,stop,0))
    app.jobs.put(None);app.worker()
    assert stop.is_set() and app.budget.used==1 and app.processes.translate.call_count==1


def test_leading_zeros_in_product_code_must_be_preserved():
    numeric_guard('货号007，价格RM29.90','Code 007, RM29.9')
    with pytest.raises(SpeechError):numeric_guard('货号007','Code 7')


def test_driver_reset_failure_is_reported_even_after_stop_requested():
    app=bare_app();stop=threading.Event()
    app.voice_processes.local.return_value={'pcm':'AAA=','sample_rate':24000,'tts_s':.1,'audio_duration_s':.1}
    def broken(*args,**kwargs):stop.set();raise AudioError('driver reset failed')
    app.audio.play_pcm.side_effect=broken
    run_one(app,('preview','Hello!',{'speed':1.0,'sid':0,'output':{'id':0,'name':'Output'}},0,stop,0))
    assert any(e[0] is None and e[1]=='hardware_error' for e in list(app.events.queue))


def test_next_sentence_translates_while_previous_sentence_is_synthesizing():
    import time
    app=bare_app();stop=threading.Event();tts_started=threading.Event();release=threading.Event();translated_next=threading.Event();first_played=threading.Event()
    app.processes.local.return_value={'text':'你好','asr_s':.01}
    def translate(*args,**kwargs):
        if app.processes.translate.call_count==2:translated_next.set()
        return {'text':'Hello','text_request_elapsed_s':.01}
    app.processes.translate.side_effect=translate
    def synthesize(*args,**kwargs):
        tts_started.set();assert release.wait(3)
        if app.voice_processes.local.call_count==2:assert first_played.wait(3)
        return {'pcm':'AAA=','sample_rate':24000,'tts_s':.1,'audio_duration_s':.1}
    app.voice_processes.local.side_effect=synthesize
    def play(*args,**kwargs):first_played.set();return {'cancelled':False}
    app.audio.play_pcm.side_effect=play
    threads=[threading.Thread(target=fn) for fn in (app.worker,app.synthesis_worker,app.playback_worker)]
    for thread in threads:thread.start()
    config={'key':'dummy','speed':1.05,'sid':0,'output':{'id':0,'name':'Output'}}
    try:
        app.enqueue('auto',block(2000),config,0,stop)
        assert tts_started.wait(3)
        app.enqueue('auto',block(2000),config,0,stop)
        assert translated_next.wait(3), 'Next ASR/translation blocked behind TTS'
        assert not stop.is_set()
    finally:
        release.set();app.jobs.put(None);threads[0].join(3)
        app.tts_jobs.put(None);threads[1].join(3)
        app.audio_jobs.put(None);threads[2].join(3)
    assert all(not thread.is_alive() for thread in threads)
    assert app.audio.play_pcm.call_count==2


def test_cancelled_queued_synthesis_never_calls_engine_or_plays_audio():
    app=bare_app();stop=threading.Event();stop.set()
    app.tts_jobs=queue.Queue()
    app.tts_jobs.put(('Hello',{},0,stop,{},0));app.tts_jobs.put(None);app.synthesis_worker()
    app.voice_processes.local.assert_not_called();assert app.audio_jobs.empty()
