import io,json,sys
from pathlib import Path
from unittest.mock import patch
import pytest

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from service_settings import ServiceSettings
from text_gateway import custom_profile_data,load_profile,normalize_custom_endpoint,request_translation


def test_custom_full_endpoint_and_nonstandard_https_path_survive_restart(tmp_path):
    store=ServiceSettings(tmp_path)
    profile=store.save('My AI','https://gateway.example:8443/api/v3/chat/completions/','model-a')
    assert profile.base_url=='https://gateway.example:8443/api/v3'
    restored=load_profile(store.current_path('/unused'))
    assert restored.model=='model-a' and restored.api_key_env=='TKTRANSLATOR_CUSTOM_API_KEY'
    data=json.loads(store.path.read_text(encoding='utf-8'))
    assert set(data)=={'name','base_url','model','api_key_env','credential_hosts','max_output_tokens',
                       'token_limit_field','request_options','custom_endpoint','allow_empty_key'}
    assert 'api_key' not in data and 'key' not in data


@pytest.mark.parametrize('url',['http://example.com/v1','https://user:pass@example.com/v1',
    'https://example.com/v1?key=secret','https://example.com/v1#secret','https://example.com:99999/v1'])
def test_custom_endpoint_rejects_insecure_or_embedded_credentials(url):
    with pytest.raises(ValueError):normalize_custom_endpoint(url)


def test_invalid_edits_never_replace_working_config(tmp_path):
    store=ServiceSettings(tmp_path);store.save('AI','https://example.com/v1','model-a');before=store.path.read_bytes()
    with pytest.raises(ValueError):store.save('AI','http://example.com/v1','model-b')
    assert store.path.read_bytes()==before
    assert list(tmp_path.glob('.ai-service-*'))==[]


def test_custom_provider_never_implicitly_uses_existing_vendor_key(tmp_path):
    profile=ServiceSettings(tmp_path).save('AI','https://example.com/v1','model-a')
    with patch.dict('os.environ',{'SENSENOVA_API_KEY':'SYNTHETIC_VENDOR_KEY','TKTRANSLATOR_CUSTOM_API_KEY':''}):
        with pytest.raises(ValueError,match='TKTRANSLATOR_CUSTOM_API_KEY'):
            request_translation('hello',profile,allow_usage=True,opener=lambda *a,**k:pytest.fail('unexpected network'))


@pytest.mark.parametrize('url',['http://127.0.0.1:11434/v1','http://localhost:11434/v1','http://[::1]:11434/v1'])
def test_local_service_can_run_without_a_key(tmp_path,url):
    profile=ServiceSettings(tmp_path).save('Local',url,'local-model')
    def local(request,timeout):
        assert request.full_url==url+'/chat/completions'
        assert request.get_header('Authorization') is None
        return io.BytesIO(b'{"choices":[{"message":{"content":"Hello"},"finish_reason":"stop"}]}')
    with patch.dict('os.environ',{'TKTRANSLATOR_CUSTOM_API_KEY':''}):
        result=request_translation('你好',profile,mode='host',allow_usage=True,opener=local)
    assert result['text']=='Hello'


def test_generic_remote_request_keeps_custom_model_and_token_field(tmp_path):
    profile=ServiceSettings(tmp_path).save('AI','https://example.com/chat/completions','custom-model','max_completion_tokens')
    def send(request,timeout):
        payload=json.loads(request.data)
        assert request.full_url=='https://example.com/chat/completions'
        assert request.get_header('Authorization')=='Bearer SYNTHETIC_CUSTOM_KEY'
        assert payload['model']=='custom-model' and payload['max_completion_tokens']==512
        assert 'reasoning_effort' not in payload and 'max_tokens' not in payload
        return io.BytesIO(b'{"choices":[{"message":{"content":"Hello"},"finish_reason":"stop"}]}')
    with patch.dict('os.environ',{'TKTRANSLATOR_CUSTOM_API_KEY':'SYNTHETIC_CUSTOM_KEY'}):
        assert request_translation('你好',profile,mode='host',allow_usage=True,opener=send)['text']=='Hello'


def test_changing_ui_address_clears_the_previous_key():
    from speech_app import App
    from unittest.mock import Mock
    app=App.__new__(App);app.key=Mock();app.service_note=Mock();app.ui=Mock()
    app.service_address_changed()
    app.key.set.assert_called_once_with('')


def test_provider_cannot_change_while_a_session_is_active(tmp_path):
    from speech_app import App
    from speech_core import SpeechError
    from unittest.mock import Mock
    app=App.__new__(App);app.recording=True;app.ui=Mock();app.service_note=Mock()
    app.service_store=ServiceSettings(tmp_path)
    with pytest.raises(SpeechError,match='先停止'):app.apply_service(silent=True)
    assert not app.service_store.path.exists()
