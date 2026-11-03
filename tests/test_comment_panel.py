import io
import json
import sys
from pathlib import Path
from unittest.mock import patch
import urllib.error

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from comment_panel import translate


def test_network_disabled_without_explicit_flag():
    with pytest.raises(ValueError, match='网络调用关闭'):
        translate('hi', 'openai', 'test')


@pytest.mark.parametrize('text', [x['text'] for x in json.loads(
    (Path(__file__).resolve().parents[1] / 'samples.json').read_text())['comments']])
def test_mixed_comments_preserved_in_official_request(text):
    def fake(request, timeout):
        data = json.loads(request.data)
        assert data['messages'][1]['content'] == text
        assert request.full_url == 'https://api.openai.com/v1/chat/completions'
        assert timeout == 8
        return io.BytesIO(json.dumps({'choices':[{'message':{'content':'模拟译文'}}]}).encode())
    with patch.dict('os.environ', {'OPENAI_API_KEY':'SYNTHETIC_NOT_A_KEY'}):
        assert translate(text, 'openai', 'test-model', True, fake) == '模拟译文'


def test_azure_auto_does_not_force_malay_to_indonesian():
    def fake(request, timeout):
        assert 'from=' not in request.full_url
        return io.BytesIO(b'[{"detectedLanguage":{"language":"ms"},"translations":[{"text":"TEST"}]}]')
    with patch.dict('os.environ', {'AZURE_TRANSLATOR_KEY':'SYNTHETIC_NOT_A_KEY'}):
        assert translate('boleh tak', 'azure', '', True, fake) == 'TEST'


def test_api_error_body_and_authentication_are_not_shown():
    def fake(request, timeout):
        raise urllib.error.HTTPError(request.full_url, 429, 'sensitive', {}, io.BytesIO(b'SENSITIVE_BODY'))
    with patch.dict('os.environ', {'OPENAI_API_KEY':'SYNTHETIC_NOT_A_KEY'}):
        with pytest.raises(RuntimeError) as info:
            translate('private viewer text', 'openai', 'test-model', True, fake)
    assert '429' in str(info.value)
    assert 'SENSITIVE' not in str(info.value)
    assert 'private viewer' not in str(info.value)
