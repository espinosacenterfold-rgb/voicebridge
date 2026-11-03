import io
import json
from pathlib import Path
import subprocess
import sys
from unittest.mock import patch
import urllib.error
import urllib.request

import pytest

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from text_gateway import ROOT, NoRedirect, load_profile, payload_for, request_translation
from comment_panel import translate


def save_profile(tmp_path, **changes):
    d=json.loads((ROOT/'profiles/sensenova.json').read_text())
    d.update(changes)
    p=tmp_path/'profile.json';p.write_text(json.dumps(d))
    return p


def test_sensenova_documented_nonreasoning_payload():
    p=load_profile()
    d=payload_for('一件 RM29.90，两件 RM55，运费另算。',p,'host')
    assert p.base_url=='https://token.sensenova.cn/v1'
    assert d['model']=='sensenova-6.8-flash-lite'
    assert d['reasoning_effort']=='none'
    assert d['max_tokens']==512
    assert d['stream'] is False
    assert 'Do not round amounts' in d['messages'][0]['content']


def test_network_requires_explicit_usage_permission():
    def forbidden(*args,**kwargs):raise AssertionError('unexpected network')
    with pytest.raises(ValueError,match='网络调用关闭'):
        request_translation('hi',load_profile(),opener=forbidden)


def test_missing_key_prevents_network():
    with patch.dict('os.environ',{'SENSENOVA_API_KEY':''}):
        with pytest.raises(ValueError,match='缺少 SENSENOVA_API_KEY'):
            request_translation('hi',load_profile(),allow_usage=True,
                                opener=lambda *a,**k:pytest.fail('unexpected network'))


def test_real_request_shape_and_usage_counters_without_saving_key():
    def fake(req,timeout):
        assert req.full_url=='https://token.sensenova.cn/v1/chat/completions'
        assert req.get_header('Authorization')=='Bearer SYNTHETIC_NOT_A_KEY'
        assert timeout==8
        d=json.loads(req.data)
        assert d['messages'][1]['content']=='Sis ada size L tak?'
        return io.BytesIO(json.dumps({'model':'sensenova-6.8-flash-lite',
            'choices':[{'message':{'content':'有 L 码吗？'},'finish_reason':'stop'}],
            'usage':{'prompt_tokens':120,'completion_tokens':8,'total_tokens':128}}).encode())
    with patch.dict('os.environ',{'SENSENOVA_API_KEY':'SYNTHETIC_NOT_A_KEY'}):
        r=request_translation('Sis ada size L tak?',load_profile(),allow_usage=True,opener=fake)
    assert r['text']=='有 L 码吗？'
    assert r['usage']['total_tokens']==128
    assert 'SYNTHETIC_NOT_A_KEY' not in json.dumps(r)
    assert r['measurement']=='complete text HTTP request; not speech latency'


@pytest.mark.parametrize('url',[
    'http://token.sensenova.cn/v1',
    'https://user:password@token.sensenova.cn/v1',
    'https://token.sensenova.cn/v1?key=SECRET',
    'https://token.sensenova.cn:8443/v1',
    'https://token.sensenova.cn/v1/chat/completions'])
def test_bad_endpoint_rejected_before_credentials(tmp_path,url):
    with pytest.raises(ValueError):load_profile(save_profile(tmp_path,base_url=url))


def test_switching_gateway_cannot_reuse_sensenova_key(tmp_path):
    p=save_profile(tmp_path,base_url='https://other.example/v1',credential_hosts=['other.example'])
    with pytest.raises(ValueError,match='不能把原供应商密钥'):
        load_profile(p)
    p=save_profile(tmp_path,base_url='https://other.example/v1',credential_hosts=['other.example'],
                   api_key_env='OTHER_PROVIDER_API_KEY',request_options={})
    assert load_profile(p).api_key_env=='OTHER_PROVIDER_API_KEY'


@pytest.mark.parametrize('code',[401,403,429,503])
def test_http_errors_sanitized_without_retry(code):
    attempts=[]
    def fake(req,timeout):
        attempts.append(1)
        raise urllib.error.HTTPError(req.full_url,code,'SENSITIVE_BODY',{},io.BytesIO(b'SECRET'))
    with patch.dict('os.environ',{'SENSENOVA_API_KEY':'SYNTHETIC_NOT_A_KEY'}):
        with pytest.raises(RuntimeError) as e:
            request_translation('hi',load_profile(),allow_usage=True,opener=fake)
    assert len(attempts)==1
    assert str(code) in str(e.value)
    assert 'SECRET' not in str(e.value)


def test_redirect_is_not_followed():
    req=urllib.request.Request('https://token.sensenova.cn/v1/chat/completions')
    assert NoRedirect().redirect_request(req,None,302,'','', 'https://other.example/') is None


def test_timeout_has_one_attempt():
    attempts=[]
    def fake(*args,**kwargs):
        attempts.append(1);raise TimeoutError('SENSITIVE_DETAIL')
    with patch.dict('os.environ',{'SENSENOVA_API_KEY':'SYNTHETIC_NOT_A_KEY'}):
        with pytest.raises(RuntimeError,match='超时'):
            request_translation('hi',load_profile(),allow_usage=True,opener=fake)
    assert len(attempts)==1


@pytest.mark.parametrize('choice',[
    {'message':{'content':'partial'},'finish_reason':'length'},
    {'message':{'content':'','reasoning':'do not show this'},'finish_reason':'stop'},
    {'message':{'content':'hi','tool_calls':[{'function':{'name':'run'}}]},'finish_reason':'tool_calls'}])
def test_partial_reasoning_or_tool_calls_not_used_as_translation(choice):
    def fake(*args,**kwargs):return io.BytesIO(json.dumps({'choices':[choice]}).encode())
    with patch.dict('os.environ',{'SENSENOVA_API_KEY':'SYNTHETIC_NOT_A_KEY'}):
        with pytest.raises(RuntimeError):
            request_translation('hi',load_profile(),allow_usage=True,opener=fake)


def test_manual_panel_sensenova_route():
    def fake(*args,**kwargs):
        return io.BytesIO(b'{"choices":[{"message":{"content":"TEST"},"finish_reason":"stop"}]}')
    with patch.dict('os.environ',{'SENSENOVA_API_KEY':'SYNTHETIC_NOT_A_KEY'}):
        assert translate('boleh tak','sensenova','',True,fake)=='TEST'


def test_default_benchmark_is_dry_run_with_three_requests(tmp_path):
    output=tmp_path/'dry.json'
    r=subprocess.run([sys.executable,str(ROOT/'gateway_bench.py'),'--output',str(output)],
                     capture_output=True,text=True)
    assert r.returncode==0,r.stderr
    d=json.loads(output.read_text())
    assert d['executed'] is False
    assert d['planned_requests']==3
    assert d['maximum_requested_output_tokens']==1536


def test_existing_result_file_rejected_before_key_prompt_or_network(tmp_path):
    output=tmp_path/'existing.json';output.write_text('KEEP')
    r=subprocess.run([sys.executable,str(ROOT/'gateway_bench.py'),'--allow-usage',
                      '--prompt-key','--output',str(output)],capture_output=True,text=True)
    assert r.returncode==2
    assert output.read_text()=='KEEP'
