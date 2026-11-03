import io
import json
from pathlib import Path
import struct
import sys
import threading
from unittest.mock import patch
import urllib.error

import pytest
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from diagnostics import SessionLog,redact
from voice_profiles import VoiceStore
from text_gateway import load_profile,request_translation,GatewayError
from speech_process import Processes


def voice_pcm():
    # An ordinary synthetic waveform for persistence tests, not a cloned person's recording.
    return struct.pack('<h',1800)*32000


def test_employee_profiles_remain_separate_and_selection_survives_restart(tmp_path):
    store=VoiceStore(tmp_path/'computer-one')
    first=store.create('员工甲',voice_pcm(),'大家好。')
    second=store.create('员工乙',voice_pcm(),'欢迎你。')
    assert first['directory']!=second['directory']
    store.select(first['id'])
    assert VoiceStore(store.root).selected()['id']==first['id']
    assert VoiceStore(tmp_path/'computer-two').profiles()==[]
    assert json.loads((second['directory']/'voice.json').read_text(encoding='utf-8'))['reference_text']=='欢迎你。'


def test_profile_names_cannot_change_storage_path_and_silence_is_rejected(tmp_path):
    store=VoiceStore(tmp_path)
    row=store.create('../someone/else',voice_pcm(),'你好。')
    assert row['directory'].parent==tmp_path
    with pytest.raises(ValueError,match='清晰人声'):store.create('新员工',b'\0'*64000,'你好。')
    assert len(store.profiles())==1


def test_reference_silence_is_trimmed_before_storing_voice(tmp_path):
    import wave
    store=VoiceStore(tmp_path)
    profile=store.create('员工',b'\0'*64000+voice_pcm()+b'\0'*64000,'大家好。')
    with wave.open(str(profile['directory']/'reference.wav'),'rb') as recording:
        assert 2<=recording.getnframes()/recording.getframerate()<3


def test_logs_allow_metadata_but_never_request_body_or_credentials(tmp_path):
    log=SessionLog(tmp_path)
    log.add('api_error',message='Authorization: Bearer sk-syntheticKey123; quota exceeded',
            http_status=429,provider_code='quota_exceeded',request_id='request-7',
            api_key='not-a-real-key',request_body='PRIVATE INPUT',response_body='PRIVATE OUTPUT')
    text=log.path.read_text(encoding='utf-8');row=json.loads(text)
    assert 'sk-syntheticKey123' not in text
    assert 'PRIVATE' not in text and 'not-a-real-key' not in text
    assert row['http_status']==429 and row['provider_code']=='quota_exceeded'
    assert 'quota exceeded' in row['message']


def test_provider_error_feedback_is_useful_and_redacts_even_nonstandard_keys():
    key='SYNTHETIC_SECRET_WITHOUT_PREFIX'
    def fail(req,timeout):
        body=json.dumps({'error':{'code':'quota_exceeded','message':'Quota exceeded; credential='+key}}).encode()
        raise urllib.error.HTTPError(req.full_url,429,'error',{'x-request-id':'trace-123'},io.BytesIO(body))
    with patch.dict('os.environ',{'SENSENOVA_API_KEY':key}):
        with pytest.raises(GatewayError) as found:request_translation('你好',load_profile(),allow_usage=True,opener=fail)
    error=found.value
    assert key not in str(error) and key not in json.dumps(error.diagnostic)
    assert error.diagnostic['provider_code']=='quota_exceeded'
    assert error.diagnostic['http_status']==429 and error.diagnostic['request_id']=='trace-123'
    assert 'Quota exceeded' in str(error)


def test_api_wait_progress_and_response_metadata_reach_the_caller_without_retry(tmp_path):
    class Child:
        returncode=0
        def communicate(self,payload,timeout):
            assert timeout==12
            threading.Event().wait(.45)
            return json.dumps({'result':{'text':'Hello','diagnostic':{'http_status':200,'request_id':'trace-ok','total_tokens':15}}}).encode(),b''
        def poll(self):return 0
    process=Processes(tmp_path);events=[]
    with patch.object(process,'launch',return_value=Child()) as launch:
        result=process.translate('你好',tmp_path/'profile','SYNTHETIC_SECRET','DUMMY_KEY',threading.Event(),events.append)
    assert result['text']=='Hello' and launch.call_count==1
    assert events[0]['event']=='api_send'
    assert any(row['event']=='api_wait' and row['elapsed_s']>0 for row in events)
    assert events[-1]['event']=='api_success' and events[-1]['http_status']==200
    assert 'SYNTHETIC_SECRET' not in json.dumps(events)


def test_http_status_and_request_id_propagate_through_child_error(tmp_path):
    class Child:
        returncode=1
        def communicate(self,payload,timeout):return b'{"error":"Quota exceeded","diagnostic":{"http_status":429,"request_id":"trace-fail"}}',b''
        def poll(self):return 1
    process=Processes(tmp_path);events=[]
    with patch.object(process,'launch',return_value=Child()):
        with pytest.raises(RuntimeError,match='Quota exceeded'):
            process.translate('hi',tmp_path/'profile','SYNTHETIC_SECRET','DUMMY_KEY',threading.Event(),events.append)
    assert events[-1]['event']=='api_error' and events[-1]['request_id']=='trace-fail'
