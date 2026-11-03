"""First-use employee voice enrollment. Recording and recognition stay on this computer."""
import base64
import queue
import threading
import time
import tkinter as tk
from tkinter import ttk,messagebox,filedialog
import wave

from native_audio import AudioError,level_metrics
from speech_core import SpeechError
from voice_profiles import VOICE_PROMPT,trim_reference
from desktop_ui import BG,WHITE,INK,MUTED,BLUE,label,button,card,FONT


class VoiceSetup:
    def __init__(self,app):
        self.app=app;self.window=tk.Toplevel(app.root);self.window.title('创建声音 · 声桥')
        self.window.geometry(f'700x{min(740,self.window.winfo_screenheight()-100)}');self.window.minsize(620,580)
        self.window.configure(bg=BG);self.window.transient(app.root);self.window.grab_set()
        icon=__import__('pathlib').Path(__file__).resolve().parent/'assets/voicebridge.ico'
        if icon.is_file():self.window.iconbitmap(str(icon))
        self.cancel=threading.Event();self.end=threading.Event();self.events=queue.Queue();self.pcm=None;self.busy=False
        heading=tk.Frame(self.window,bg=BG);heading.pack(fill='x',padx=24,pady=(22,16))
        label(heading,'创建你的声音',20,bg=BG,bold=True).pack(anchor='w')
        label(heading,'自然说话，保留属于你的声音特点。',color=MUTED,bg=BG).pack(anchor='w',pady=(5,0))
        footer=tk.Frame(self.window,bg=BG);footer.pack(side='bottom',fill='x',padx=24,pady=(10,18))
        self.save_button=button(footer,'保存并使用这个声音',self.save,True);self.save_button.pack(fill='x')
        label(footer,'录音仅保存在本机；声音创建和试听无需调用翻译服务。',9,MUTED,BG,wraplength=650).pack(anchor='w',pady=(8,0))
        area=tk.Frame(self.window,bg=BG);area.pack(fill='both',expand=True,padx=24)
        canvas=tk.Canvas(area,bg=BG,bd=0,highlightthickness=0);scrollbar=ttk.Scrollbar(area,orient='vertical',command=canvas.yview)
        scrollbar.pack(side='right',fill='y',padx=(8,0));canvas.pack(fill='both',expand=True);canvas.configure(yscrollcommand=scrollbar.set)
        content=tk.Frame(canvas,bg=BG);item=canvas.create_window((0,0),window=content,anchor='nw')
        content.bind('<Configure>',lambda event:canvas.configure(scrollregion=canvas.bbox('all')))
        canvas.bind('<Configure>',lambda event:canvas.itemconfigure(item,width=event.width))
        self.window.bind('<MouseWheel>',lambda event:canvas.yview_scroll(-int(event.delta/120),'units'))
        shell,frame=card(content,padding=20);shell.pack(fill='x')
        label(frame,'声音名称',bold=True).pack(anchor='w');self.name=tk.StringVar()
        ttk.Entry(frame,textvariable=self.name).pack(fill='x',pady=(7,16))
        label(frame,'01   朗读下面这句话',11,BLUE,bold=True).pack(anchor='w',pady=(0,8))
        label(frame,VOICE_PROMPT,14,bold=True,wraplength=580,justify='left').pack(anchor='w')
        label(frame,'在安静环境中，用平时聊天的语气完整读一遍。',color=MUTED).pack(anchor='w',pady=(6,12))
        row=tk.Frame(frame,bg=WHITE);row.pack(fill='x')
        self.record_button=button(row,'开始录音',self.record,True);self.record_button.pack(side='left')
        button(row,'听录音',self.listen).pack(side='left',padx=8)
        button(row,'导入 WAV',self.import_wav).pack(side='left')
        label(frame,'02   核对录音文字',11,BLUE,bold=True).pack(anchor='w',pady=(22,8))
        self.transcript=tk.Text(frame,height=3,width=44,wrap='word',font=(FONT,11),bg='#F6F8FC',fg=INK,relief='flat',padx=12,pady=10)
        self.transcript.pack(fill='x');self.transcript.insert('1.0',VOICE_PROMPT)
        self.status=tk.StringVar(value='读完点击结束录音，最长录制 12 秒。')
        label(frame,textvariable=self.status,color=MUTED,wraplength=580,justify='left').pack(anchor='w',pady=(12,10))
        self.window.protocol('WM_DELETE_WINDOW',self.close);self.window.after(80,self.poll)

    def input_device(self):
        index=self.app.input.current()
        if index<0:raise ValueError('请先在音频设备页选择麦克风。')
        return self.app.inputs[index]

    def record(self):
        if self.busy:
            self.end.set();return
        try:device=self.input_device()
        except ValueError as exc:messagebox.showinfo('无法录音',str(exc),parent=self.window);return
        self.busy=True;self.pcm=None;self.end.clear();self.record_button.configure(text='结束录音');self.save_button.configure(state='disabled')
        self.status.set('正在录制声音，请朗读上面的文字……')
        def capture():
            pieces=[];started=time.monotonic()
            class Stop:
                def is_set(s):return self.cancel.is_set() or self.end.is_set()
                def wait(s,n):return self.cancel.wait(n) or self.end.is_set()
            try:
                for chunk in self.app.audio.capture_chunks(device['id'],Stop(),expected_name=device['name']):
                    pieces.append(chunk)
                    self.events.put(('status',f'录音中 {time.monotonic()-started:.1f} 秒；读完请结束录音。'))
                    if sum(map(len,pieces))>=16000*2*12:break
                if not self.cancel.is_set():self.recognize(b''.join(pieces))
            except (AudioError,SpeechError,OSError,ValueError) as exc:self.events.put(('error',str(exc)))
        threading.Thread(target=capture,daemon=True).start()

    def recognize(self,pcm):
        # Remove only surrounding silence, retain the actual speech between boundaries.
        pcm=trim_reference(pcm)
        metrics=level_metrics(pcm)
        if metrics['duration_s']<1.5:raise ValueError('录音太短，请完整朗读一遍。')
        self.events.put(('recorded',pcm));self.events.put(('status','正在本地识别参考原文；不会调用翻译 API。'))
        result=self.app.processes.local({'operation':'asr','pcm':base64.b64encode(pcm).decode()},self.cancel,self.app.profile.api_key_env)
        self.events.put(('recognized',result['text']))

    def import_wav(self):
        if self.busy:return
        path=filedialog.askopenfilename(parent=self.window,title='选择本人的录音（单声道、16kHz、16位 PCM WAV）',filetypes=[('PCM WAV','*.wav')])
        if not path:return
        try:
            with wave.open(path,'rb') as f:
                if (f.getnchannels(),f.getsampwidth(),f.getframerate())!=(1,2,16000):raise ValueError('请使用单声道、16kHz、16位 PCM WAV；也可以直接在本窗口录制。')
                if f.getnframes()>16000*12:raise ValueError('请选择不超过 12 秒的一段本人录音。')
                pcm=f.readframes(f.getnframes())
        except (OSError,wave.Error,ValueError) as exc:messagebox.showinfo('无法导入',str(exc),parent=self.window);return
        self.busy=True;self.save_button.configure(state='disabled')
        def run():
            try:self.recognize(pcm)
            except (AudioError,SpeechError,OSError,ValueError) as exc:self.events.put(('error',str(exc)))
        threading.Thread(target=run,daemon=True).start()

    def listen(self):
        if self.busy or not self.pcm:return
        output=self.app.outputs[self.app.output.current()]
        def play():
            try:self.app.audio.play_pcm(output['id'],self.pcm,16000,self.cancel,expected_name=output['name'])
            except (AudioError,OSError) as exc:self.events.put(('error',str(exc)))
        threading.Thread(target=play,daemon=True).start()

    def save(self):
        if self.busy or not self.pcm:
            messagebox.showinfo('还未完成','请先录制或导入本人录音，等本地识别完成。',parent=self.window);return
        try:self.app.voice_store.create(self.name.get(),self.pcm,self.transcript.get('1.0','end'))
        except (ValueError,OSError) as exc:messagebox.showinfo('无法保存',str(exc),parent=self.window);return
        self.app.voice_processes.cancel();self.app.reload_voices();self.app.engine.set('自然克隆')
        self.app.write_log('voice_saved',message='声音档案已保存到本机。现在可以试听，或开始实时翻译。')
        self.close()

    def poll(self):
        if self.cancel.is_set():return
        for _ in range(100):
            try:kind,value=self.events.get_nowait()
            except queue.Empty:break
            if kind=='status':self.status.set(value)
            elif kind=='recorded':self.pcm=value
            elif kind=='recognized':
                self.transcript.delete('1.0','end');self.transcript.insert('1.0',value);self.busy=False
                self.record_button.configure(text='重新录音');self.save_button.configure(state='normal');self.status.set('识别完成。听一遍原录音，核对文字后保存；保存后可在主窗口试听克隆英语。')
            elif kind=='error':
                self.busy=False;self.record_button.configure(text='重新录音');self.save_button.configure(state='normal');self.status.set(value)
        self.window.after(80,self.poll)

    def close(self):
        self.cancel.set();self.end.set();self.pcm=None
        if self.busy:self.app.processes.cancel()
        self.window.destroy()
