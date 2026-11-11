"""Windows speech integration TEST UI; no TikTok connection or main-account use."""
import base64
import datetime as dt
import json
from pathlib import Path
import queue
import threading
import time
import uuid
import sys
import os
import shutil
import tkinter as tk
from tkinter import ttk, messagebox,filedialog
from tkinter.scrolledtext import ScrolledText

from native_audio import NativeAudio,AudioError
from portable_support import result_directory
from speech_core import SpeechError,CallBudget,Segmenter,numeric_guard
from speech_process import Processes
from text_gateway import load_profile, prompt_for
from diagnostics import SessionLog,redact
from voice_profiles import VoiceStore
from voice_setup import VoiceSetup
from service_settings import ServiceSettings
from desktop_ui import DesktopUI
from text_gateway import normalize_custom_endpoint

# 激活锁（2026-11-03 接入）：license.py 只用标准库，激活码一次性、绑定本机，
# 每次打开都要联网验证。应用里没有任何服务器密钥（见 app/INTEGRATION.md）。
from license import check_activation, activate, LicenseError, verify_prompt_code, prompt_path, license_dir
from updater import start_update_check

ROOT=Path(__file__).resolve().parent
PREVIEW="Hello, it's good to meet you. This is my voice speaking another language."


class App:
    def __init__(self,root):
        self.root=root
        self.session_log=SessionLog();self.voice_store=VoiceStore();self.voice_store.import_legacy(ROOT/'private-voice');self.setup_window=None
        self.audio=NativeAudio();self.processes=Processes(ROOT);self.voice_processes=Processes(ROOT)
        self.events=queue.Queue();self.jobs=queue.Queue(maxsize=1);self.tts_jobs=queue.Queue(maxsize=1);self.audio_jobs=queue.Queue(maxsize=1)
        self.stop=threading.Event();self.record_stop=threading.Event();self.paused=threading.Event();self.epoch=0;self.recording=False;self.active=0
        self.capture_thread=None;self.manual_busy=threading.Event();self.budget=CallBudget(300);self.metrics=[];self.closed=False;self.automatic=False
        self.hardware_failed=False
        self._input_id=None;self._output_id=None;self._restoring_device=False
        self.service_store=ServiceSettings()
        self.profile_path=self.service_store.current_path(ROOT/'profiles/sensenova.json');self.profile=load_profile(self.profile_path)
        self.ui=DesktopUI(self,PREVIEW)
        if getattr(self.profile,'api_key',''):
            self.key.set(self.profile.api_key);self.ui.service_summary.set('AI 已配置')
        root.bind('<F8>',lambda e:self.halt());root.protocol('WM_DELETE_WINDOW',self.close)
        self.refresh();self.reload_voices();self.write_log('startup',message='声桥已就绪。',model=self.profile.model)
        threading.Thread(target=self.worker,daemon=True).start();threading.Thread(target=self.synthesis_worker,daemon=True).start();threading.Thread(target=self.playback_worker,daemon=True).start();root.after(60,self.poll)

    def service_address_changed(self,*args):
        self.key.set('');self.service_note.set('接口已更改，请填写对应服务的 Key，再保存设置。')
        self.ui.service_summary.set('AI 设置待保存')

    def apply_service(self,silent=False):
        try:
            if self.recording or self.active or self.manual_busy.is_set():raise SpeechError('请先停止当前任务，再更改 AI 服务。')
            base,_=normalize_custom_endpoint(self.service_url.get())
            same=base==self.profile.base_url and self.service_model.get().strip()==self.profile.model
            options=self.profile.options if same else {}
            self.profile=self.service_store.save(self.service_name.get(),base,self.service_model.get(),self.token_field.get(),options,allow_usage=self.allowed.get(),api_key=self.key.get().strip())
            self.profile_path=self.service_store.path;self.processes.cancel()
            self.service_note.set('设置已保存。Key 已保存在本机，下次打开不用再填。')
            self.ui.service_summary.set('AI 已配置' if self.key.get().strip() or self.profile.allow_empty_key else 'AI 待填写 Key')
            self.write_log('service_configured',message='已更新 AI 服务设置。',model=self.profile.model)
            return True
        except (ValueError,OSError,SpeechError) as exc:
            self.ui.show('service');self.service_note.set(str(exc))
            if silent:raise SpeechError(str(exc)) from None
            messagebox.showinfo('请检查 AI 设置',str(exc));return False

    def reload_voices(self):
        self.employee_voices=self.voice_store.profiles();selected=self.voice_store.selected()
        self.voice_combo['values']=[f"{row['name']} · {row.get('reference_seconds',0):.1f} 秒样本" for row in self.employee_voices]
        if selected:
            self.voice_combo.current(next(i for i,row in enumerate(self.employee_voices) if row['id']==selected['id']))
        else:self.voice_choice.set('先创建自己的声音')
        self.ui.update_voice(selected)

    def select_voice(self,event=None):
        if self.recording or self.active or self.manual_busy.is_set():
            self.reload_voices();messagebox.showinfo('请先停止','请先停止当前任务，再切换声音档案。');return
        index=self.voice_combo.current()
        if index>=0:
            self.voice_store.select(self.employee_voices[index]['id']);self.voice_processes.cancel()
            self.write_log('voice_selected',message='已切换声音档案。')

    def enroll_voice(self):
        if self.recording or self.active or self.manual_busy.is_set():messagebox.showinfo('请先停止','请先停止传译或试听，再录制新员工的音色。');return
        if self.setup_window and self.setup_window.window.winfo_exists():self.setup_window.window.lift();return
        self.setup_window=VoiceSetup(self)

    def delete_voice(self):
        if self.recording or self.active or self.manual_busy.is_set():messagebox.showinfo('请先停止','请先停止传译或试听，再删除声音档案。');return
        selected=self.voice_store.selected()
        if selected is None:
            if not self.employee_voices:messagebox.showinfo('没有声音档案','还没有创建声音档案，无需删除。');return
            index=self.voice_combo.current()
            if index<0:messagebox.showinfo('没有选中','请先在下拉框里选一个要删除的声音档案。');return
            selected=self.employee_voices[index]
        if not messagebox.askyesno('删除声音档案',f"确定删除「{selected['name']}」吗？\n删除后这个声音就用不了了，无法恢复。"):return
        try:name=self.voice_store.delete(selected['id'])
        except (ValueError,OSError) as exc:messagebox.showinfo('删除失败',str(exc));return
        self.reload_voices()
        self.write_log('voice_deleted',message=f'已删除声音档案「{name}」。')
        messagebox.showinfo('已删除',f'「{name}」已删除。')

    def write_log(self,event,**fields):
        row=self.session_log.add(event,**fields)
        labels={'startup':'启动','status':'处理进度','api_send':'API 发出请求','api_wait':'API 等待','api_success':'API 成功',
                'api_error':'API 错误','api_timeout':'API 超时','fatal':'已停止','voice_saved':'音色已建立','voice_selected':'音色切换','voice_deleted':'音色已删除',
                'asr_done':'识别完成','asr_wait':'本地识别中','translation':'翻译内容','tts_begin':'开始合成','tts_wait':'本地合成中','tts_done':'合成完成',
                'model_wait':'准备本地模型','stream_buffering':'等待首段译音','first_audio':'首段译音开始播放','play_begin':'开始播放','play_done':'播放完成'}
        parts=[f"[{row['time'][11:19]}] {labels.get(event,event)}"]
        for name,label in [('job_id','任务'),('request_number','请求'),('http_status','HTTP'),('provider_code','错误码'),('elapsed_s','耗时秒'),
                           ('timeout_s','截止秒'),('model','模型'),('total_tokens','Token'),('finish_reason','结束原因'),('request_id','请求 ID'),('message','')]:
            if row.get(name) is not None:
                value=f'{row[name]:.2f}' if isinstance(row[name],float) else str(row[name])
                parts.append((label+'：' if label else '')+value)
        text=' | '.join(parts)
        self.log.configure(state='normal');self.log.insert('end',text+'\n');self.log.see('end');self.log.configure(state='disabled')
        if int(self.log.index('end-1c').split('.')[0])>1000:
            self.log.configure(state='normal');self.log.delete('1.0','201.0');self.log.configure(state='disabled')
        if event.startswith('api_'):self.api_status.set(text.split('] ',1)[-1])
        self.ui.stage(event,row)

    def log_translation(self, zh_text, en_text):
        # 翻译内容单独记在运行记录的“翻译内容”页，不混在进度与反馈里。
        row=self.session_log.add('translation',message=f'中文：{zh_text} → 英文：{en_text}')
        text=f"[{row['time'][11:19]}] 中文：{zh_text} → 英文：{en_text}"
        self.translation_log.configure(state='normal');self.translation_log.insert('end',text+'\n');self.translation_log.see('end');self.translation_log.configure(state='disabled')
        if int(self.translation_log.index('end-1c').split('.')[0])>1000:
            self.translation_log.configure(state='normal');self.translation_log.delete('1.0','201.0');self.translation_log.configure(state='disabled')

    def export_log(self):
        path=filedialog.asksaveasfilename(title='导出诊断日志',initialfile=self.session_log.path.name,defaultextension='.jsonl',filetypes=[('诊断日志','*.jsonl')])
        if path:
            try:shutil.copyfile(self.session_log.path,path)
            except (OSError,shutil.SameFileError) as exc:messagebox.showinfo('导出失败',str(exc))

    def test_api(self):
        if self.recording or self.active or self.manual_busy.is_set():messagebox.showinfo('请先停止','请等待当前任务完成，再测试 API。');return
        try:self.apply_service(silent=True)
        except SpeechError as exc:messagebox.showinfo('需要配置',str(exc));return
        if not self.allowed.get():
            self.ui.show('service');messagebox.showinfo('需要配置','还没有允许用 AI 翻译：请在 AI 服务页勾选“允许用 AI 翻译”。');return
        if not self.key.get().strip() and not self.profile.allow_empty_key:
            self.ui.show('service');messagebox.showinfo('需要配置','请在 AI 服务页填写此服务的 Key。');return
        try:
            limit=int(self.request_limit.get())
            if not 1<=limit<=10000:raise ValueError()
            self.budget.limit=limit
        except ValueError:messagebox.showinfo('请求上限','请输入 1–10000 的请求上限。');return
        key=self.key.get().strip();self.fresh();stop=self.stop;epoch=self.epoch;self.manual_busy.set()
        def run():
            try:
                count=self.budget.reserve()
                self.events.put((epoch,'api',{'event':'api_send','request_number':count,'model':self.profile.model,'message':'连接测试（不使用音色、不录音）'}))
                self.processes.translate_persistent('你好。',self.profile_path,key,self.profile.api_key_env,stop,
                    on_status=lambda value:self.events.put((epoch,'api',value)))
            except (SpeechError,OSError,ValueError) as exc:self.events.put((epoch,'status',str(exc)))
            finally:self.events.put((epoch,'done',None))
        threading.Thread(target=run,daemon=True).start()
    def current_prompt_text(self):
        # 当前生效的提示词：用户改过就用改过的，没改过就用程序自带的。
        try:
            return prompt_for('host')
        except Exception:
            return ''

    def save_custom_prompt(self, text, code):
        # 改提示词要先验证一次一码：密码不对、已用过、过期了，这里就报错，
        # 不保存。验证成功的同时密码就作废了，所以一定要验证通过后再写文件。
        text = (text or '').strip()
        if not text:
            raise SpeechError('提示词不能为空。')
        if len(text) > 8000:
            raise SpeechError('提示词太长了，请控制在 8000 字以内。')
        verify_prompt_code(code)
        os.makedirs(license_dir(), exist_ok=True)
        with open(prompt_path(), 'w', encoding='utf-8') as f:
            f.write(text)
        return '提示词已保存，下一次翻译就用新的。'

    def restore_default_prompt(self, code):
        # 恢复默认也要验证一次一码：验证通过才删掉自定义提示词。
        verify_prompt_code(code)
        try:
            os.remove(prompt_path())
        except FileNotFoundError:
            pass
        return '已恢复默认提示词，下一次翻译就用默认的。'

    def refresh(self):
        if self.recording or self.active:messagebox.showinfo('设备','先停止当前任务再刷新。');return
        # Preserve the user's selection by device id, not by index: the
        # enumeration order can change between scans, and a scan can come
        # back temporarily empty (a device briefly unavailable, or a
        # WinMM GetDevCaps failure in native_audio.devices()). The old code
        # always reset to the first device and blanked both boxes when a
        # scan returned nothing -- that is the blank-box bug.
        def _selected_id(widget, rows):
            try:
                index = widget.current()
            except Exception:
                return None
            if index is not None and 0 <= index < len(rows):
                return rows[index].get('id')
            return None
        def _apply(widget, var, which, prev_rows, prev_id, new_rows):
            # Returns (rows_to_keep, kept_old_list). When the new scan is
            # empty but a previous list exists, keep the old values and the
            # old selection untouched instead of blanking the box.
            if not new_rows:
                if prev_rows:
                    return prev_rows, True
                widget['values'] = []
                var.set('')
                return [], False
            values = [self._device_label(d) for d in new_rows]
            widget['values'] = values
            ids = [d['id'] for d in new_rows]
            if prev_id is not None and prev_id in ids:
                index = ids.index(prev_id)
            else:
                index = 0
            widget.current(index)
            var.set(values[index])
            if which == 'input':
                self._input_id = new_rows[index].get('id')
            else:
                self._output_id = new_rows[index].get('id')
            return new_rows, False
        prev_inputs = list(getattr(self, 'inputs', []) or [])
        prev_outputs = list(getattr(self, 'outputs', []) or [])
        prev_in_id = _selected_id(self.input, prev_inputs)
        prev_out_id = _selected_id(self.output, prev_outputs)
        new_inputs = [x for x in self.audio.devices() if x['available']]
        new_outputs = [x for x in self.audio.devices(output=True) if x['available']]
        self.inputs, kept_in = _apply(self.input, self.input_var, 'input', prev_inputs, prev_in_id, new_inputs)
        self.outputs, kept_out = _apply(self.output, self.output_var, 'output', prev_outputs, prev_out_id, new_outputs)
        if (kept_in or kept_out) and hasattr(self, 'status'):
            self.status.set('设备列表暂时没有返回，已保留你之前选的设备，请点“刷新设备”再试一次。')
    def _device_label(self, device):
        return str(device['id']) + ': ' + device['name'] + (' [虚拟/回录请核对]' if device.get('possibly_virtual_or_loopback') else '')

    def note_device(self, which):
        # Remember the device the user just picked, so a later FocusOut
        # can put the name back if Windows blanked the box.
        widget = self.input if which == 'input' else self.output
        var = self.input_var if which == 'input' else self.output_var
        rows = self.inputs if which == 'input' else self.outputs
        try:
            index = widget.current()
        except Exception:
            index = -1
        if 0 <= index < len(rows or []):
            if which == 'input':
                self._input_id = rows[index].get('id')
            else:
                self._output_id = rows[index].get('id')
            var.set(widget['values'][index])

    def restore_device(self, which):
        # Windows can blank a readonly combobox when its dropdown is
        # dismissed by clicking elsewhere. If the box went blank but a
        # device was chosen, put its name back.
        widget = self.input if which == 'input' else self.output
        var = self.input_var if which == 'input' else self.output_var
        rows = self.inputs if which == 'input' else self.outputs
        if var.get():
            return
        device_id = self._input_id if which == 'input' else self._output_id
        for index, device in enumerate(rows or []):
            if device.get('id') == device_id:
                var.set(self._device_label(device))
                widget.current(index)
                return
        if rows:
            var.set(self._device_label(rows[0]))
            widget.current(0)

    def on_device_var_changed(self, which):
        # The StringVar owns the displayed value. If Windows blanked it
        # when the dropdown was dismissed, put the chosen device's name
        # back right away. The guard stops the restore itself from
        # re-entering this trace. This does not depend on focus moving,
        # so it also covers clicks on blank areas that take no focus.
        if getattr(self, '_restoring_device', False):
            return
        var = self.input_var if which == 'input' else self.output_var
        if var.get():
            return
        self._restoring_device = True
        try:
            self.restore_device(which)
        finally:
            self._restoring_device = False

    def config(self,need_key=False):
        self.restore_device('input');self.restore_device('output')
        if self.hardware_failed:raise SpeechError('本次设备出现异常，请先手动静音并退出程序，检查设备后重新启动。')
        idx=self.input.current();out=self.output.current()
        if idx<0 or out<0:raise SpeechError('请选择可用麦克风和英语播放设备。')
        engine='sopro' if self.engine.get().startswith('自然') else 'zipvoice' if self.engine.get().startswith(('本人','经典')) else 'kitten' if self.engine.get().startswith(('Kitten','轻量')) else 'kokoro'
        voice=self.voice_store.selected() if engine in ('zipvoice','sopro') else None
        if engine in ('zipvoice','sopro') and voice is None:
            self.ui.show('voices');raise SpeechError('请先创建并选择自己的声音。')
        d={'input':self.inputs[idx].copy(),'output':self.outputs[out].copy(),'speed':self.speed.get(),'sid':self.sid.get(),'engine':engine,'key':None,'target_lang':self.target_lang.get()}
        if voice:d['reference_directory']=str(voice['directory'])
        if need_key:
            self.apply_service(silent=True)
            if not self.allowed.get():raise SpeechError('还没有允许用 AI 翻译。')
            d['key']=self.key.get().strip()
            if not d['key'] and not self.profile.allow_empty_key:
                self.ui.show('service');raise SpeechError('请在 AI 服务页填写此接口对应的 Key。')
            try:limit=int(self.request_limit.get())
            except ValueError:raise SpeechError('请输入有效的请求上限。') from None
            if not 1<=limit<=10000:raise SpeechError('请求上限需为 1–10000。')
            self.budget.limit=limit
            if self.budget.used>=limit:raise SpeechError('已达到本次请求上限，请核对用量后调整。')
        return d
    def fresh(self):
        if self.stop.is_set():self.stop=threading.Event()
    def submit(self,kind,text):
        try:
            if self.manual_busy.is_set() or self.active or self.recording:raise SpeechError('当前任务还没结束，请等待或按红色停止按钮。')
            if not text or len(text)>600:raise SpeechError('文字为空或过长，请使用短句。')
            config=self.config(kind=='translate');self.fresh()
            self.manual_busy.set();self.enqueue(kind,text,config,self.epoch,self.stop)
        except (SpeechError,ValueError) as e:messagebox.showinfo('尚未开始',str(e))
    def enqueue(self,kind,data,config,epoch,stop):
        if stop.is_set():return
        try:self.jobs.put_nowait((kind,data,config,epoch,stop,time.monotonic()))
        except queue.Full:
            stop.set();self.events.put((epoch,'fatal','处理速度跟不上，已停止。没有把新句静默丢弃后继续播报；请等待、缩短句子或改为手动模式。'));return
        self.events.put((epoch,'queued',None))
    def record(self):
        if self.recording:
            self.record_stop.set();return
        try:
            if self.manual_busy.is_set() or self.active or (self.capture_thread and self.capture_thread.is_alive()):raise SpeechError('请等待当前任务结束。')
            config=self.config();self.fresh();self.start_capture(config,False)
        except (SpeechError,ValueError) as e:messagebox.showinfo('尚未录音',str(e))
    def continuous(self):
        if self.recording and self.automatic:
            self.halt();return
        try:
            if self.manual_busy.is_set() or self.recording or self.active or (self.capture_thread and self.capture_thread.is_alive()):raise SpeechError('先停止当前任务并等待录音释放。')
            if not self.headphones.get():raise SpeechError('请使用耳机或音频线输出译音，并勾选“已使用耳机或音频线”。')
            config=self.config(True)
            if config['input']['possibly_virtual_or_loopback']:raise SpeechError('此输入可能回录译音；连续测试先改选物理麦克风。')
            self.fresh();self.manual_busy.set();epoch=self.epoch;stop=self.stop
            self.continuous_button.configure(text='正在准备本地模型……',state='disabled');self.status.set('正在准备识别与声音，完成后自动开始收音。')
            def prepare():
                try:
                    progress=lambda value:self.events.put((epoch,'api',{'event':'model_wait',**value}))
                    self.processes.local({'operation':'warmup','role':'asr'},stop,self.profile.api_key_env,on_status=progress)
                    self.voice_processes.local({'operation':'warmup','role':'tts','engine':config['engine'],'reference_directory':config.get('reference_directory')},stop,self.profile.api_key_env,on_status=progress)
                    if not stop.is_set():self.events.put((epoch,'prepared',config))
                except (SpeechError,OSError,ValueError):
                    if not stop.is_set():self.events.put((epoch,'fatal','模型准备失败，请检查本人音色和完整模型文件。'))
            threading.Thread(target=prepare,daemon=True).start()
        except (SpeechError,ValueError) as e:messagebox.showinfo('尚未启动',str(e))
    def start_capture(self,config,automatic):
        self.recording=True;self.automatic=automatic;self.record_stop=threading.Event();end=self.record_stop;stop=self.stop;epoch=self.epoch
        self.record_button['text']='结束本句录音'
        if automatic:self.continuous_button['text']='停止翻译'
        self.status.set('持续收音中：直接说中文，系统自动翻译、播放，无需逐句操作。' if automatic else '单句调试录音中，最长 8 秒。')
        def capture():
            pieces=[];started=time.monotonic();segmenter=Segmenter(threshold=0.02)
            class Combined:
                def is_set(s):return stop.is_set() or end.is_set()
                def wait(s,n):return stop.wait(n) or end.is_set()
            try:
                for pcm in self.audio.capture_chunks(config['input']['id'],Combined(),expected_name=config['input']['name']):
                    if stop.is_set():break
                    if automatic:
                        if self.paused.is_set():
                            continue
                        result=segmenter.feed(pcm)
                        if result:self.enqueue('auto',result,config,epoch,stop)
                    else:
                        pieces.append(pcm)
                        if sum(map(len,pieces))>=16000*2*8:break
                if not automatic and pieces and not stop.is_set():
                    self.manual_busy.set();self.enqueue('asr',b''.join(pieces),config,epoch,stop)
            except (AudioError,SpeechError,OSError) as exc:
                if isinstance(exc,AudioError):self.events.put((None,'hardware_error',None))
                if not stop.is_set():
                    stop.set();self.events.put((epoch,'fatal','录音停止：设备变化、缓冲/驱动错误，或连续讲话超过分句上限。请缩短句子、关闭音乐并重新检查设备。'))
            finally:self.events.put((epoch,'capture_done',None))
        self.capture_thread=threading.Thread(target=capture,daemon=True);self.capture_thread.start()
    def worker(self):
        while True:
            job=self.jobs.get()
            if job is None:return
            kind,data,c,epoch,stop,queued=job
            if stop.is_set():continue
            metrics={'kind':kind,'job_id':uuid.uuid4().hex[:8],'queued_at_monotonic':queued,'api_calls':0};deferred=False
            def event(name,value):self.events.put((epoch,name,value))
            try:
                if kind=='auto' and time.monotonic()-queued>6:raise SpeechError('待处理句子已落后超过 6 秒，已停止；不会继续播旧句。')
                began=time.monotonic();event('status','正在处理语音……')
                if kind in ('asr','auto'):
                    result=self.processes.local({'operation':'asr','pcm':base64.b64encode(data).decode()},stop,self.profile.api_key_env,
                        on_status=lambda value:event('api',{'event':'asr_wait','job_id':metrics['job_id'],**value}))
                    metrics['asr_s']=result['asr_s'];text=result['text'];event('zh',text)
                    if kind=='auto' and (not text or not text.strip()):
                        # 静音段识别为空，不翻译、不播报，直接处理下一句。
                        continue
                    event('api',{'event':'asr_done','job_id':metrics['job_id'],'elapsed_s':result['asr_s']})
                    if kind=='asr':event('status','识别完成：先核对中文，再点「翻译并播放」。');continue
                else:text=data
                if kind in ('translate','auto'):
                    if stop.is_set():raise SpeechError('已取消。')
                    count=self.budget.reserve();event('status',f'正在翻译，麦克风继续收音……（本次调用 {count}/{self.budget.limit}）')
                    metrics['api_calls']=1
                    result=self.processes.translate_persistent(text,self.profile_path,c['key'],self.profile.api_key_env,stop,
                        on_status=lambda value:event('api',{**value,'job_id':metrics['job_id'],'request_number':count}),
                        target_lang=c.get('target_lang','English'))
                    metrics['api_calls']=1;metrics['usage']=result.get('usage',{});metrics['text_request_s']=result['text_request_elapsed_s']
                    english=result['text'];event('en',english);numeric_guard(text,english)
                else:english=text;event('en',english)
                if stop.is_set():raise SpeechError('已取消。')
                try:self.tts_jobs.put_nowait((english,c,epoch,stop,metrics,began))
                except queue.Full:raise SpeechError('英语合成跟不上讲话，已停止并清空旧任务；请检查网络与语速。')
                deferred=True
            except (SpeechError,AudioError,OSError,ValueError,KeyError) as exc:
                metrics['failed_or_cancelled']=True
                if not stop.is_set():
                    stop.set();event('fatal',str(exc) if isinstance(exc,(SpeechError,AudioError)) else '本条失败，已停止；请检查设备、模型或文字配置。不会自动重试。')
            finally:
                if not deferred:self.metrics.append(metrics);event('done',None)
                data=None;c=None
    def synthesis_worker(self):
        while True:
            job=self.tts_jobs.get()
            if job is None:return
            english,c,epoch,stop,metrics,began=job;deferred=False
            try:
                if stop.is_set():continue
                self.events.put((epoch,'status','正在生成译音，麦克风继续收音……'))
                self.events.put((epoch,'api',{'event':'tts_begin','job_id':metrics['job_id']}))
                request={'operation':'tts','text':english,'speed':c['speed'],'sid':c['sid'],'engine':c.get('engine','kokoro'),'reference_directory':c.get('reference_directory')}
                progress=lambda value:self.events.put((epoch,'api',{'event':'tts_wait','job_id':metrics['job_id'],**value}))
                if c.get('engine')=='sopro':
                    stream=queue.Queue(maxsize=4);metrics.update(tts_s=0,audio_duration_s=0,streaming=True)
                    try:self.audio_jobs.put_nowait((stream,24000,c['output'],epoch,stop,metrics,began))
                    except queue.Full:raise SpeechError('英语播放跟不上，已停止。')
                    deferred=True
                    def audio_chunk(encoded,rate):
                        if rate!=24000:raise SpeechError('自然音色采样率错误。')
                        pcm=base64.b64decode(encoded,validate=True)
                        while not stop.is_set():
                            try:stream.put(pcm,timeout=.1);return
                            except queue.Full:continue
                        raise SpeechError('已停止流式音色。')
                    result=self.voice_processes.stream_tts(request,stop,audio_chunk,self.profile.api_key_env,on_status=progress)
                    metrics.update({k:result[k] for k in ('tts_s','audio_duration_s','first_audio_s')})
                    while not stop.is_set():
                        try:stream.put(None,timeout=.1);break
                        except queue.Full:continue
                else:
                    result=self.voice_processes.local(request,stop,self.profile.api_key_env,on_status=progress)
                metrics.update({k:result[k] for k in ('tts_s','audio_duration_s')})
                self.events.put((epoch,'api',{'event':'tts_done','job_id':metrics['job_id'],'elapsed_s':result['tts_s']}))
                if result.get('spelled_words'):self.events.put((epoch,'status','部分专有名词按字母拼读，请核对。'))
                if not deferred:
                    pcm=base64.b64decode(result['pcm'],validate=True)
                    try:self.audio_jobs.put_nowait((pcm,result['sample_rate'],c['output'],epoch,stop,metrics,began))
                    except queue.Full:raise SpeechError('英语播放速度跟不上，已停止并清空旧译音；请提高语速或留自然停顿。')
                    deferred=True
            except (SpeechError,AudioError,OSError,ValueError,KeyError) as exc:
                metrics['failed_or_cancelled']=True
                if not stop.is_set():
                    stop.set();self.events.put((epoch,'fatal',str(exc) if isinstance(exc,SpeechError) else '英语合成失败，已停止，不自动重试。'))
            finally:
                if not deferred:self.metrics.append(metrics);self.events.put((epoch,'done',None))
                c=None;english=None
    def playback_worker(self):
        while True:
            job=self.audio_jobs.get()
            if job is None:return
            pcm,rate,output,epoch,stop,metrics,began=job
            try:
                if stop.is_set():continue
                if metrics['kind']=='auto' and time.monotonic()-metrics['queued_at_monotonic']>12:
                    raise SpeechError('这条译音已落后超过 12 秒，已停止；不继续播放过时内容。')
                self.events.put((epoch,'status','正在播放英语；后台可继续识别下一句……'))
                if isinstance(pcm,queue.Queue):
                    self.events.put((epoch,'api',{'event':'stream_buffering','job_id':metrics['job_id']}))
                    play=self.audio.play_stream(output['id'],pcm,rate,stop,expected_name=output['name'],
                        on_started=lambda when:self.events.put((epoch,'api',{'event':'first_audio','job_id':metrics['job_id'],'elapsed_s':when-began})))
                    metrics['stream_underruns']=play.get('stream_underruns',0)
                else:
                    self.events.put((epoch,'api',{'event':'play_begin','job_id':metrics['job_id']}))
                    play=self.audio.play_pcm(output['id'],pcm,rate,stop,expected_name=output['name'])
                metrics['cancelled']=play.get('cancelled',False)
                metrics['processing_to_playback_submission_s']=play.get('submitted_monotonic',began)-began
                metrics['total_job_s']=time.monotonic()-began
                self.events.put((epoch,'api',{'event':'play_done','job_id':metrics['job_id'],'elapsed_s':metrics['total_job_s']}))
                if not stop.is_set():self.events.put((epoch,'status','这段译音已播放完成，可以继续说话。'))
            except (AudioError,SpeechError,OSError,ValueError) as exc:
                if isinstance(exc,AudioError):self.events.put((None,'hardware_error',None))
                metrics['failed_or_cancelled']=True
                if not stop.is_set():
                    stop.set();self.events.put((epoch,'fatal','播放设备异常或译音落后超限，已停止；请检查输出、缩短句子并重新开始。'))
            finally:
                self.metrics.append(metrics);self.events.put((epoch,'done',None))
    def poll(self):
        if self.closed:return
        for _ in range(100):
            try:epoch,kind,value=self.events.get_nowait()
            except queue.Empty:break
            if kind=='hardware_error':
                self.halt();self.hardware_failed=True;self.status.set('音频设备返回异常，软件不能确认已静音：请手动静音 Windows 输出、退出程序并检查设备。');continue
            if epoch!=self.epoch:continue
            if kind=='api':
                details=dict(value);event=details.pop('event');self.write_log(event,**details)
            elif kind=='queued':self.active+=1
            elif kind=='prepared':
                self.manual_busy.clear();self.continuous_button.configure(state='normal');self.start_capture(value,True)
            elif kind=='done':
                self.active=max(0,self.active-1);self.manual_busy.clear()
            elif kind=='capture_done':
                self.recording=False;self.automatic=False;self.record_button['text']='录制一段语音';self.continuous_button['text']='开始翻译'
            elif kind in ('zh','en'):
                widget=self.zh if kind=='zh' else self.en;widget.delete('1.0','end');widget.insert('1.0',value)
                if kind=='en':
                    zh_text=self.zh.get('1.0','end').strip()
                    pair=(zh_text,value)
                    if getattr(self,'_last_logged_pair',None)!=pair:
                        self._last_logged_pair=pair
                        self.log_translation(zh_text,value)
            elif kind=='fatal':self.write_log('fatal',message=value);self.halt();self.status.set(value)
            elif kind=='status':
                self.status.set(value);self.write_log('status',message=value,input_queue=self.jobs.qsize(),tts_queue=self.tts_jobs.qsize(),audio_queue=self.audio_jobs.qsize())
        self.root.after(60,self.poll)
    def halt(self):
        self.stop.set();self.record_stop.set();self.epoch+=1;self.active=0;self.manual_busy.clear()
        self.recording=False;self.automatic=False;self.paused.clear();self.record_button['text']='录制一段语音';self.continuous_button.configure(text='开始翻译',state='normal')
        try:self.pause_button.configure(text='暂停')
        except Exception:pass
        self.processes.cancel()
        self.voice_processes.cancel()
        for pending in (self.jobs,self.tts_jobs,self.audio_jobs):
            while True:
                try:pending.get_nowait()
                except queue.Empty:break
        self.status.set('已请求停止并清空队列；晚到译文不再提交播放。已发送的请求仍可能计费；设备异常时请手动静音。')
        self.write_log('stopped',message='用户或程序已停止当前任务，队列已清空。')
    def toggle_pause(self):
        # 暂停/继续：只冻结收音，不停进程、不清空队列，模型保持热着。
        # 暂停时 capture 循环直接丢掉音频，不产生新句子；在途的翻译播完；
        # 点“继续”立刻恢复收音。
        if not self.recording or not self.automatic:
            self.status.set('现在没有在翻译，暂停用不上。')
            return
        if self.paused.is_set():
            self.paused.clear()
            self.pause_button.configure(text='暂停')
            self.status.set('已继续收音。')
        else:
            self.paused.set()
            self.pause_button.configure(text='继续')
            self.status.set('已暂停收音，模型保持热着，点“继续”马上接着翻。')
    def close(self):
        if self.setup_window and self.setup_window.window.winfo_exists():self.setup_window.close()
        self.halt();self.closed=True;self.key.set('')
        folder=self.session_log.path.parent;stamp=dt.datetime.now(dt.timezone(dt.timedelta(hours=8))).strftime('%Y%m%d-%H%M%S')
        report={'version':'0.9.3','attempted_text_requests':self.budget.used,'request_limit':self.budget.limit,'events':self.metrics,
                'raw_audio_or_text_saved':False,'api_key_saved':False,'iphone_tested':False,
                'measurement':'local processing/buffer timing, not physical audible latency'}
        (folder/f'voice-session-{stamp}-{uuid.uuid4().hex[:6]}.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
        self.root.destroy()


# ---------------------------------------------------------------- 激活锁
# 2026-11-03 接入（见 app/INTEGRATION.md）。规则：
#   有有效许可证且联网验证通过 → 直接进主界面；
#   没有许可证 / 过期 / 被作废 / 设备不符 → 弹激活窗口；
#   本机有许可证、只差网络 → 提示后直接退出，
#     不弹激活窗口（再输一个激活码解决不了断网，
#     反而会白白烧掉一个一次性码）。
# 没通过激活检查，主界面根本不出现。


def show_activation_dialog(root):
    """弹激活窗口，让用户输入一次性激活码。

    返回 True：激活成功（许可证已保存），可以进主界面；
    返回 False：用户点了取消，直接退出。
    激活失败不退出窗口，让用户能重新输入。
    """
    dialog = tk.Toplevel(root)
    dialog.title("激活 VoiceBridge")
    dialog.geometry("420x220")
    dialog.resizable(False, False)
    tk.Label(dialog, text="请输入激活码激活 VoiceBridge").pack(pady=(16, 4))
    tk.Label(dialog, text="一个激活码只能用一次，激活后绑定这台电脑。").pack()
    entry = tk.Entry(dialog, width=40)
    entry.pack(pady=10)
    entry.focus_set()
    status = tk.Label(dialog, text="", fg="red", wraplength=380)
    status.pack(pady=4)
    result = {"ok": False}

    def on_activate():
        try:
            activate(entry.get().strip())
            result["ok"] = True
            dialog.destroy()
        except LicenseError as e:
            status.config(text=str(e))
        except Exception:
            status.config(text="激活失败，请稍后再试。")

    def on_cancel():
        dialog.destroy()

    tk.Button(dialog, text="激活", command=on_activate).pack(pady=4)
    tk.Button(dialog, text="取消", command=on_cancel).pack()
    dialog.wait_window()
    return result["ok"]


def _exit_for_update(root):
    """更新安装时退出应用：关主窗口后直接退出进程。

    用 os._exit 而不用等解释器慢慢收尾——助手脚本在等这个进程退出，
    必须保证进程真的退出，否则安装程序会以为应用还在运行。调用前助手脚本已经启动。
    """
    try:
        root.destroy()
    except Exception:
        pass
    os._exit(0)


def main():
    root=tk.Tk()
    # --- 激活检查：主界面出现之前先过锁 ---
    root.withdraw()  # 先藏起主窗口，等激活通过再显示
    ok, reason = check_activation()
    if not ok:
        if "网络" in reason:
            # 本机有许可证，只差网络：提示后直接退出。
            messagebox.showerror("无法打开", reason)
            root.destroy()
            return
        # 没有许可证 / 过期 / 被作废 / 设备不符：弹激活窗口
        if not show_activation_dialog(root):
            root.destroy()
            return  # 用户放弃激活，直接退出，不进主界面
    root.deiconify()
    # --- 自动更新检查：激活通过后才查（见 updater.py）---
    # 后台线程查新版，查不到/断网都静默跳过，不阻塞启动、不干扰激活。
    # 有新版时弹确认框；用户点“立即更新”才会下载新版安装包，下载完校验通过后
    # 由助手脚本等应用退出后启动安装程序；点“暂不更新”就正常用当前版本。
    try:
        start_update_check(root, exit_app=lambda: _exit_for_update(root))
    except Exception:
        pass
    try:
        app=App(root)
        if '--session-input' in sys.argv:
            # Explicit local launch only: a key travels through stdin, never a file/argv.
            startup=json.loads(sys.stdin.buffer.readline(16384))
            key=startup.get('key','')
            if not isinstance(key,str) or len(key)>4096 or '\n' in key or '\r' in key:raise ValueError('Invalid key')
            app.key.set(key);app.allowed.set(bool(startup.get('allow_usage',False)))
            del startup,key
    except Exception:
        messagebox.showerror('未启动','无法初始化音频或配置。请重新安装声桥，或检查音频设备是否可用。');root.destroy();raise SystemExit(1)
    root.mainloop()


if __name__=='__main__':main()
