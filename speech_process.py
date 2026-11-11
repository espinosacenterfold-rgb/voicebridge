"""Cancellable local processes. No keys in command lines, files, or engine environment."""
import json
import os
from pathlib import Path
import subprocess
import threading
import time

from portable_support import child_command
from speech_core import SpeechError


class Processes:
    def __init__(self,root):
        self.root=Path(root);self.engine=None;self.engine_script=None;self.http=None;self.lock=threading.RLock();self.engine_lock=threading.Lock();self.http_lock=threading.Lock()
    def launch(self,script,key_env=None,extra_args=()):
        env=os.environ.copy()
        for key in ('SENSENOVA_API_KEY','OPENAI_API_KEY',key_env):
            if key:env.pop(key,None)
        return subprocess.Popen(child_command(self.root,script,extra_args),cwd=self.root,
            stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,
            env=env,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
    def cancel(self):
        with self.lock:
            for p in (self.http,self.engine):
                if p and p.poll() is None:
                    p.kill()
                    try:p.wait(timeout=1)
                    except subprocess.TimeoutExpired:pass
            self.http=None;self.engine=None;self.engine_script=None
    def _readline(self,p,timeout,stop,on_status=None):
        result=[];ready=threading.Event()
        def read():
            try:result.append(p.stdout.readline(8*1024*1024+1))
            except (OSError,ValueError):result.append(b'')
            finally:ready.set()
        thread=threading.Thread(target=read,daemon=True);thread.start()
        import time
        started=time.monotonic();deadline=started+timeout;last=-1
        while not ready.wait(.02):
            if stop.is_set() or time.monotonic()>=deadline:
                p.kill();thread.join(1)
                raise SpeechError('本地语音任务已取消或超过时限，已停止进程。')
            elapsed=time.monotonic()-started
            if on_status and int(elapsed)!=last:
                last=int(elapsed);on_status({'elapsed_s':round(elapsed,1),'timeout_s':timeout})
        if stop.is_set():raise SpeechError('任务已取消。')
        raw=result[0] if result else b''
        if not raw:raise SpeechError('本地语音进程没有返回结果：本地语音引擎启动失败，可能是运行环境或语音模型缺失，请检查安装目录下的 runtime/ 与 models/ 是否完整，或重新安装声桥。')
        if len(raw)>8*1024*1024:raise SpeechError('本地语音进程返回的结果过大。')
        try:return json.loads(raw)
        except (ValueError,UnicodeDecodeError):raise SpeechError('本地语音响应无效。') from None
    def local(self,request,stop,key_env=None,on_status=None):
        with self.engine_lock:
            if stop.is_set():raise SpeechError('任务已取消。')
            with self.lock:
                if stop.is_set():raise SpeechError('任务已取消。')
                script='natural_voice.py' if request.get('engine')=='sopro' else 'speech_engine.py'
                p=self.engine
                if p is not None and self.engine_script!=script:
                    if p.poll() is None:p.kill();p.wait(timeout=2)
                    p=None;self.engine=None
                if p is None or p.poll() is not None:
                    p=self.launch(script,key_env);self.engine=p;self.engine_script=script;new=True
                else:new=False
            if new:
                ready=self._readline(p,45,stop,on_status)
                if not ready.get('ready'):raise SpeechError('语音模型初始化失败，请完整解压软件包。')
            if stop.is_set():raise SpeechError('任务已取消。')
            try:
                p.stdin.write(json.dumps(request,ensure_ascii=True).encode()+b'\n');p.stdin.flush()
                result=self._readline(p,40,stop,on_status)
            except (OSError,BrokenPipeError):raise SpeechError('语音进程已退出或被停止。') from None
            if result.get('error'):raise SpeechError(result['error'])
            return result

    def stream_tts(self,request,stop,on_audio,key_env=None,on_status=None):
        # Warmup through the same process, so reference conditioning is cached before recording.
        self.local({'operation':'warmup','engine':'sopro','reference_directory':request.get('reference_directory')},stop,key_env,on_status)
        with self.engine_lock:
            p=self.engine
            if stop.is_set() or p is None:raise SpeechError('任务已取消。')
            started=time.monotonic();last_progress=-1
            p.stdin.write(json.dumps(request,ensure_ascii=True).encode()+b'\n');p.stdin.flush()
            def progress(value):
                nonlocal last_progress
                elapsed=time.monotonic()-started
                if on_status and int(elapsed)!=last_progress:
                    last_progress=int(elapsed);on_status({'elapsed_s':round(elapsed,1),'timeout_s':45})
            while True:
                remaining=45-(time.monotonic()-started)
                if remaining<=0:p.kill();raise SpeechError('自然音色生成超过时限，已停止。')
                result=self._readline(p,remaining,stop,progress)
                if result.get('error'):raise SpeechError(result['error'])
                if 'audio_chunk' in result:on_audio(result['audio_chunk'],result['sample_rate'])
                elif result.get('finished'):return result
    def _communicate_progress(self,p,payload,stop,on_status):
        ready=threading.Event();result=[];error=[];started=time.monotonic()
        def run():
            try:result.append(p.communicate(payload,timeout=12))
            except Exception as exc:error.append(exc)
            finally:ready.set()
        threading.Thread(target=run,daemon=True).start();last=-1
        while not ready.wait(.2):
            elapsed=time.monotonic()-started
            if stop.is_set():
                p.kill();ready.wait(2);raise SpeechError('翻译已取消；不会播放晚到的译文。')
            if on_status and int(elapsed)!=last:
                last=int(elapsed);on_status({'event':'api_wait','elapsed_s':round(elapsed,1),'timeout_s':12})
        if error:raise error[0]
        return result[0]

    def translate(self,text,profile_path,key,key_env,stop,on_status=None,target_lang='English'):
        if stop.is_set():raise SpeechError('任务已取消。')
        with self.lock:
            if stop.is_set():raise SpeechError('任务已取消。')
            p=self.launch('speech_http.py',key_env);self.http=p
        payload=json.dumps({'profile':str(profile_path),'text':text,'key':key,'allow_usage':True,'target_lang':target_lang or 'English'},ensure_ascii=True).encode()+b'\n'
        if on_status:on_status({'event':'api_send','timeout_s':12})
        try:
            # I/O/DNS stalls are bounded by this parent deadline, in addition to HTTP I/O timeout.
            raw,_=self._communicate_progress(p,payload,stop,on_status)
            if stop.is_set():raise SpeechError('翻译已取消；不会播放晚到的译文。')
            if len(raw)>1024*1024:raise SpeechError('文字响应超过上限。')
            try:data=json.loads(raw)
            except ValueError:raise SpeechError('文字进程响应无效。') from None
            if data.get('error') or p.returncode:
                if on_status:on_status({'event':'api_error',**data.get('diagnostic',{}),'message':data.get('error','文字请求失败')})
                raise SpeechError(data.get('error') or '文字请求失败，请检查网络、额度或权限；没有自动重试。')
            if on_status:on_status({'event':'api_success',**data['result'].get('diagnostic',{})})
            return data['result']
        except subprocess.TimeoutExpired:
            p.kill();p.communicate(timeout=2)
            if on_status:on_status({'event':'api_timeout','elapsed_s':12,'timeout_s':12,'message':'父进程等待超过 12 秒，已终止请求。'})
            raise SpeechError('文字请求超过 12 秒，已终止；没有自动重试或播放旧译文。') from None
        except (OSError,KeyError,TypeError):raise SpeechError('文字请求进程异常，已停止。') from None
        finally:
            with self.lock:
                if self.http is p:self.http=None
            if p.poll() is None:p.kill()

    def translate_persistent(self,text,profile_path,key,key_env,stop,on_status=None,target_lang='English'):
        with self.http_lock:
            if stop.is_set():raise SpeechError('任务已取消。')
            started=time.monotonic()
            with self.lock:
                p=self.http;new=p is None or p.poll() is not None
                if new:p=self.launch('speech_http.py',key_env,['--persistent']);self.http=p
            try:
                if new and not self._readline(p,5,stop).get('ready'):raise SpeechError('API 进程初始化失败。')
                if stop.is_set():raise SpeechError('已取消。')
                if on_status:on_status({'event':'api_send','timeout_s':12})
                payload=json.dumps({'profile':str(profile_path),'text':text,'key':key,'allow_usage':True,'target_lang':target_lang or 'English'},ensure_ascii=True).encode()+b'\n'
                p.stdin.write(payload);p.stdin.flush();payload=None
                def progress(value):
                    if on_status:on_status({'event':'api_wait','elapsed_s':round(time.monotonic()-started,1),'timeout_s':12})
                remaining=12-(time.monotonic()-started)
                if remaining<=0:raise SpeechError('文字请求超过 12 秒，已停止。')
                response=self._readline(p,remaining,stop,progress)
                if response.get('error'):
                    if on_status:on_status({'event':'api_error',**response.get('diagnostic',{}),'message':response['error']})
                    raise SpeechError(response['error'])
                result=response['result']
                if on_status:on_status({'event':'api_success',**result.get('diagnostic',{})})
                return result
            except (SpeechError,OSError,ValueError,KeyError) as exc:
                if p.poll() is None:p.kill()
                with self.lock:
                    if self.http is p:self.http=None
                if isinstance(exc,SpeechError):raise
                raise SpeechError('文字请求连接异常，已停止；没有重试。') from None
