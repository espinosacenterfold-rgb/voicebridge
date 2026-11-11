"""Replaceable text-translation transport. No TikTok, audio, retries, or tool execution.

Explicit usage consent and provider-specific credentials are required.
TLS and inherited proxy trust remain enabled. Redirects are refused.
"""
from dataclasses import dataclass
import json
import ipaddress
import os
from pathlib import Path
import re
import time
import urllib.error
import urllib.parse
import urllib.request
from diagnostics import redact
from license import prompt_path

ROOT = Path(__file__).resolve().parent
KNOWN_KEY_HOSTS = {'SENSENOVA_API_KEY': {'token.sensenova.cn'},
                   'OPENAI_API_KEY': {'api.openai.com'}}


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


class GatewayError(RuntimeError):
    def __init__(self,message,diagnostic):
        super().__init__(message);self.diagnostic=diagnostic


def provider_detail(data,key):
    if not isinstance(data,dict):return {}
    error=data.get('error',data)
    if not isinstance(error,dict):return {}
    detail={}
    for source,target in [('code','provider_code'),('message','message'),('request_id','request_id')]:
        value=error.get(source)
        if isinstance(value,(str,int,float)):detail[target]=redact(value,(key,))
    return detail


@dataclass(frozen=True)
class Profile:
    name: str
    base_url: str
    model: str
    api_key_env: str
    max_tokens: int
    token_limit_field: str
    options: dict
    allow_empty_key: bool = False
    allow_usage: bool = False
    api_key: str = ''


def normalize_custom_endpoint(value):
    """Normalize a user-entered Chat Completions base without accepting URL credentials."""
    if not isinstance(value,str) or not value.strip():raise ValueError('请填写 AI 接口地址。')
    value=value.strip().rstrip('/')
    try:
        url=urllib.parse.urlsplit(value);port=url.port
    except ValueError:raise ValueError('接口地址或端口格式不正确。') from None
    loopback=url.hostname=='localhost'
    try:loopback=loopback or ipaddress.ip_address(url.hostname or '').is_loopback
    except ValueError:pass
    if (not url.hostname or url.username or url.password or url.query or url.fragment
            or url.scheme not in ('https','http') or (url.scheme=='http' and not loopback)
            or (port is not None and not 1<=port<=65535)):
        raise ValueError('请使用不含 Key、账号或查询参数的 HTTPS 地址；本机服务可使用 HTTP。')
    path=url.path.rstrip('/')
    if path.endswith('/chat/completions'):path=path[:-len('/chat/completions')]
    return urllib.parse.urlunsplit((url.scheme,url.netloc,path,'','')),loopback


def custom_profile_data(name,base_url,model,token_field='max_tokens',options=None,allow_usage=False,api_key=''):
    base,local=normalize_custom_endpoint(base_url)
    if not isinstance(model,str) or not model.strip() or len(model)>160:raise ValueError('请填写有效的模型名称。')
    if token_field not in ('max_tokens','max_completion_tokens'):raise ValueError('输出长度字段不正确。')
    key=str(api_key or '').strip()
    if key and ('\n' in key or '\r' in key):raise ValueError('密钥格式异常。')
    data={'name':name.strip() or '自定义 AI 服务','base_url':base,'model':model.strip(),
            'api_key_env':'TKTRANSLATOR_CUSTOM_API_KEY','credential_hosts':[urllib.parse.urlsplit(base).hostname],
            'max_output_tokens':512,'token_limit_field':token_field,'request_options':options or {},
            'custom_endpoint':True,'allow_empty_key':local,'allow_usage':bool(allow_usage)}
    if key:data['api_key']=key
    return data


def load_profile(path=None):
    d = json.loads(Path(path or ROOT/'profiles/sensenova.json').read_text(encoding='utf-8-sig'))
    url = urllib.parse.urlsplit(d['base_url'])
    custom=d.get('custom_endpoint') is True
    if custom:
        base,local=normalize_custom_endpoint(d['base_url'])
        if d['api_key_env']!='TKTRANSLATOR_CUSTOM_API_KEY':raise ValueError('自定义接口须使用独立的 Key 输入。')
    elif (url.scheme != 'https' or not url.hostname or url.username or url.password
            or url.query or url.fragment or url.port not in (None, 443)
            or not url.path.rstrip('/').endswith('/v1')):
        raise ValueError('Base URL 必须是无用户名、密钥、查询参数的 HTTPS /v1 地址。')
    allowed = d.get('credential_hosts', [])
    if url.hostname not in allowed:
        raise ValueError('目标域名不在此配置的密钥允许目的地中。')
    key_env = d['api_key_env']
    if not re.fullmatch(r'[A-Za-z_][A-Za-z0-9_]*', key_env):
        raise ValueError('api_key_env 必须是环境变量名称，不能填写密钥值。')
    if key_env in KNOWN_KEY_HOSTS and url.hostname not in KNOWN_KEY_HOSTS[key_env]:
        raise ValueError('不能把原供应商密钥发送给其他供应商；请为新服务配置独立密钥变量。')
    model = d['model']
    if not isinstance(model, str) or not model.strip() or len(model) > 160:
        raise ValueError('缺少有效 model。')
    count = d.get('max_output_tokens', 512)
    if type(count) is not int or not 1 <= count <= 2048:
        raise ValueError('测试输出上限必须为 1–2048 tokens。')
    field = d.get('token_limit_field', 'max_tokens')
    if field not in ('max_tokens', 'max_completion_tokens'):
        raise ValueError('不支持的输出长度字段。')
    options = d.get('request_options', {})
    if not isinstance(options, dict) or set(options) - {'reasoning_effort', 'thinking', 'temperature', 'top_p'}:
        raise ValueError('只允许显式推理/采样选项；不接受 tools、地址或鉴权覆盖。')
    stored_key = d.get('api_key', '')
    if not isinstance(stored_key, str) or '\n' in stored_key or '\r' in stored_key:
        raise ValueError('密钥格式异常。')
    return Profile(d.get('name', model), base if custom else d['base_url'].rstrip('/'), model,
                   key_env, count, field, options,custom and local and d.get('allow_empty_key') is True,
                   d.get('allow_usage') is True, api_key=stored_key)


def prompt_for(mode, target_lang='English'):
    if mode == 'host':
        # 用户改过提示词就用改过的（存在 %APPDATA%\VoiceBridge\prompt.txt）；
        # 没改过就用程序自带的 translation_prompt.txt。每次调用都重读，
        # 所以改完不用重启，下一次翻译就用新的。
        override = Path(prompt_path())
        if override.is_file():
            text = override.read_text(encoding='utf-8-sig').strip()
            if text:
                return _apply_target_lang(text, target_lang)
        text = (ROOT/'translation_prompt.txt').read_text(encoding='utf-8-sig')
        return _apply_target_lang(text, target_lang)
    if mode == 'comment':
        from comment_panel import COMMENT_PROMPT
        return COMMENT_PROMPT
    raise ValueError('mode 必须为 host 或 comment。')


def _apply_target_lang(text, target_lang):
    # 目标语言不是英语时，把提示词里的 English 换成目标语言名，
    # 提示词就让模型翻成那门语言。英语不用换。
    lang = (target_lang or 'English').strip() or 'English'
    if lang == 'English':
        return text
    return text.replace('English', lang)


def payload_for(text, profile, mode, target_lang='English'):
    if not isinstance(text, str) or not text.strip() or len(text) > 1500:
        raise ValueError('每条测试输入必须为 1–1500 字符。')
    return {'model': profile.model, 'messages': [
        {'role': 'system', 'content': prompt_for(mode, target_lang)},
        {'role': 'user', 'content': text}],
        'stream': False, profile.token_limit_field: profile.max_tokens,
        **profile.options}


def request_translation(text, profile, mode='comment', allow_usage=False, opener=None, target_lang='English'):
    if not allow_usage:
        raise ValueError('网络调用关闭；只有明确允许消耗 API 用量后才可启用。')
    body = payload_for(text, profile, mode, target_lang)
    key = os.environ.get(profile.api_key_env, '') or profile.api_key
    if not key and not profile.allow_empty_key:
        raise ValueError(f'缺少 {profile.api_key_env}；请在自己的设备或安全配置中填写，不要发送到聊天。')
    if '\n' in key or '\r' in key:
        raise ValueError('密钥格式异常。')
    headers={'Content-Type': 'application/json; charset=utf-8'}
    if key:headers['Authorization']='Bearer '+key
    req = urllib.request.Request(profile.base_url+'/chat/completions',
        data=json.dumps(body, ensure_ascii=False).encode('utf-8'), method='POST',
        headers=headers)
    started = time.perf_counter()
    trace={'model':profile.model}
    try:
        send = opener or urllib.request.build_opener(NoRedirect()).open
        with send(req, timeout=8) as response:
            trace['http_status']=getattr(response,'status',200)
            headers=getattr(response,'headers',{})
            trace['request_id']=redact(headers.get('x-request-id') or headers.get('X-Request-ID') or headers.get('x-trace-id') or '',(key,))
            raw = response.read(1024*1024+1)
        if len(raw) > 1024*1024:
            raise RuntimeError('响应超过测试上限，已停止。')
        data = json.loads(raw)
        trace['elapsed_s']=time.perf_counter()-started
    except urllib.error.HTTPError as exc:
        trace.update(http_status=exc.code,elapsed_s=time.perf_counter()-started)
        headers=exc.headers or {}
        trace['request_id']=redact(headers.get('x-request-id') or headers.get('X-Request-ID') or '',(key,))
        try:trace.update(provider_detail(json.loads(exc.read(16384)),key))
        except (ValueError,OSError):pass
        message=f'API HTTP {exc.code}；未自动重试。'
        if trace.get('message'):message+='服务端：'+trace['message']
        raise GatewayError(message,trace) from None
    except (OSError, TimeoutError) as exc:
        reason=getattr(exc,'reason',exc)
        trace.update(elapsed_s=time.perf_counter()-started,provider_code=type(reason).__name__,timeout_s=8)
        raise GatewayError('网络连接失败或 I/O 超时；未重试、未切换其他服务。',trace) from None
    except (UnicodeDecodeError, json.JSONDecodeError):
        raise GatewayError('API 未返回有效 JSON；未展示错误正文。',{**trace,'elapsed_s':time.perf_counter()-started}) from None
    try:
        if isinstance(data,dict) and data.get('error'):
            trace.update(provider_detail(data,key));trace['elapsed_s']=time.perf_counter()-started
            raise GatewayError('API 返回错误：'+trace.get('message','未提供错误信息。'),trace)
        choice = data['choices'][0]
        message = choice['message']
        value = message.get('content')
        trace['finish_reason']=choice.get('finish_reason')
        if choice.get('finish_reason') == 'length':
            raise GatewayError('译文达到输出上限，可能截断；本条不作为完整翻译。',trace)
        if message.get('tool_calls'):
            raise RuntimeError('响应包含工具调用，已拒绝；没有执行任何工具。')
        if not isinstance(value, str) or not value.strip():
            raise GatewayError('没有完整文字译文；思考内容不作为译文播放。',trace)
        usage = data.get('usage', {})
        counters = {k: usage[k] for k in ('prompt_tokens','completion_tokens','total_tokens')
                    if type(usage.get(k)) is int and usage[k] >= 0}
        reported = data.get('model')
        return {'text': value.strip(), 'model_requested': profile.model,
                'model_reported': reported if isinstance(reported, str) else None,
                'usage': counters, 'text_request_elapsed_s': time.perf_counter()-started,
                'diagnostic':{**trace,'model':redact(reported or profile.model,(key,)),
                              'elapsed_s':time.perf_counter()-started,'finish_reason':choice.get('finish_reason'),**counters},
                'measurement': 'complete text HTTP request; not speech latency'}
    except (KeyError, IndexError, TypeError, AttributeError):
        raise GatewayError('API 响应结构不符，已停止本条翻译。',trace) from None
