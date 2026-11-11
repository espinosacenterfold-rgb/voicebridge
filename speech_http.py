"""Text HTTP requests over stdin/stdout; parent controls cancellation and deadlines."""
import json
import os
import sys
from text_gateway import load_profile,request_translation,GatewayError


def main():
    persistent='--persistent' in sys.argv;send=None
    if persistent:
        from pooled_gateway import PooledOpener
        send=PooledOpener();print(json.dumps({'ready':True}),flush=True)
    while True:
        raw=sys.stdin.buffer.readline(32769)
        if not raw:return
        key_env=None;failed=False
        try:
            if len(raw)>32768:raise ValueError('Input too large')
            data=json.loads(raw);profile=load_profile(data['profile']);key_env=profile.api_key_env
            os.environ[key_env]=data.pop('key')
            result=request_translation(data['text'],profile,mode='host',allow_usage=data.get('allow_usage') is True,opener=send,target_lang=data.get('target_lang') or 'English')
            print(json.dumps({'result':result},ensure_ascii=True),flush=True)
        except GatewayError as exc:
            print(json.dumps({'error':str(exc),'diagnostic':exc.diagnostic},ensure_ascii=True),flush=True);failed=True
        except RuntimeError as exc:
            print(json.dumps({'error':str(exc)},ensure_ascii=True),flush=True);failed=True
        except Exception:
            print(json.dumps({'error':'文字请求失败；请检查网络、Key、服务权限和额度。未自动重试或切换其他服务。'}),flush=True);failed=True
        finally:
            if key_env:os.environ.pop(key_env,None)
        if not persistent:raise SystemExit(1 if failed else 0)


if __name__=='__main__':main()
