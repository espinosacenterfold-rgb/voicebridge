"""VoiceBridge desktop visual system. Widgets reuse the bounded speech pipeline."""
import tkinter as tk
from tkinter import ttk,font as tkfont
from tkinter.scrolledtext import ScrolledText
from pathlib import Path

BG='#F4F7FC';WHITE='#FFFFFF';INK='#19263C';MUTED='#738099';LINE='#E3E9F2'
NAV='#101C32';BLUE='#3965F8';TEAL='#19A58E'
FONT='Microsoft YaHei UI';EN='Segoe UI'


def label(parent,text='',size=10,color=INK,bg=WHITE,bold=False,**kwargs):
    widget=tk.Label(parent,text=text,bg=bg,fg=color,font=(FONT,size,'bold' if bold else 'normal'),anchor='w',**kwargs)
    if kwargs.get('wraplength'):
        parent.bind('<Configure>',lambda event:widget.configure(wraplength=max(160,event.width-8)),add='+')
    return widget


def card(parent,padding=20):
    shell=tk.Frame(parent,bg=WHITE,highlightbackground=LINE,highlightthickness=1,bd=0)
    inside=tk.Frame(shell,bg=WHITE);inside.pack(fill='both',expand=True,padx=padding,pady=padding)
    return shell,inside


def button(parent,text,command,primary=False,small=False):
    widget=tk.Button(parent,text=text,command=command,bg=BLUE if primary else '#EEF2FA',
        fg=WHITE if primary else '#344765',activebackground='#2E52D2' if primary else '#E1E8F5',
        activeforeground=WHITE if primary else INK,relief='flat',bd=0,cursor='hand2',
        font=(FONT,10 if small else 11,'bold' if primary else 'normal'),padx=16,pady=7 if small else 10,
        disabledforeground='#A5B4CA',highlightthickness=0)
    return widget


class DesktopUI:
    def __init__(self,app,preview):
        self.app=app;self.root=app.root;self.preview=preview;self.pages={};self.nav={};self.hosts={};self.scroll_pages={}
        root=self.root;root.title('声桥 · 实时语音翻译');root.configure(bg=BG)
        root.geometry(f'{min(1180,root.winfo_screenwidth()-70)}x{min(810,root.winfo_screenheight()-70)}');root.minsize(960,680)
        for name in ('TkDefaultFont','TkTextFont','TkMenuFont','TkHeadingFont','TkCaptionFont'):
            tkfont.nametofont(name).configure(family=FONT,size=10)
        style=ttk.Style(root);style.theme_use('clam')
        style.configure('TCombobox',font=(FONT,10),padding=8,fieldbackground=WHITE,background=WHITE,
                        foreground=INK,bordercolor=LINE,arrowcolor=MUTED,lightcolor=LINE,darkcolor=LINE)
        style.map('TCombobox',fieldbackground=[('readonly',WHITE),('disabled','#F2F4F8')],
                  selectbackground=[('readonly',WHITE)],selectforeground=[('readonly',INK)])
        style.configure('TEntry',padding=9,fieldbackground=WHITE,foreground=INK,bordercolor=LINE,
                        lightcolor=LINE,darkcolor=LINE)
        style.configure('TSpinbox',padding=6,fieldbackground=WHITE,bordercolor=LINE)
        style.configure('TNotebook',background=WHITE,borderwidth=0)
        style.configure('TNotebook.Tab',padding=(16,9),background='#EEF2FA',foreground=MUTED)
        style.map('TNotebook.Tab',background=[('selected',WHITE)],foreground=[('selected',BLUE)])
        root.option_add('*TCombobox*Listbox.font',(FONT,10));root.option_add('*TCombobox*Listbox.background',WHITE)
        assets=Path(__file__).resolve().parent/'assets';self.logo=None
        if (assets/'voicebridge.ico').is_file():root.iconbitmap(str(assets/'voicebridge.ico'))
        if (assets/'voicebridge.png').is_file():self.logo=tk.PhotoImage(file=str(assets/'voicebridge.png')).subsample(2)
        sidebar=tk.Frame(root,bg=NAV,width=190);sidebar.pack(side='left',fill='y');sidebar.pack_propagate(False)
        brand=tk.Frame(sidebar,bg=NAV);brand.pack(fill='x',padx=20,pady=(26,2))
        if self.logo:tk.Label(brand,image=self.logo,bg=NAV).pack(side='left',padx=(0,10))
        label(brand,'声桥',21,WHITE,NAV,True).pack(side='left')
        label(sidebar,'VOICEBRIDGE',9,'#8B9DBA',NAV).pack(anchor='w',padx=22,pady=(5,28))
        label(sidebar,'工作空间',9,'#667A9D',NAV).pack(anchor='w',padx=22,pady=(0,10))
        for key,text in [('workspace','实时翻译'),('voices','声音档案'),('devices','音频设备'),('service','AI 服务'),('activity','运行记录')]:
            item=tk.Button(sidebar,text=text,anchor='w',relief='flat',bd=0,padx=20,pady=13,
                bg=NAV,fg='#ABBDD8',activebackground='#213453',activeforeground=WHITE,
                font=(FONT,11),cursor='hand2',command=lambda name=key:self.show(name))
            item.pack(fill='x',padx=12,pady=3);self.nav[key]=item
        bottom=tk.Frame(sidebar,bg=NAV);bottom.pack(side='bottom',fill='x',padx=22,pady=24)
        label(bottom,'●  音色保存在本机',9,'#65CFB6',NAV).pack(anchor='w')
        label(bottom,'VoiceBridge  0.9.1',9,'#667A9D',NAV).pack(anchor='w',pady=(8,0))
        main=tk.Frame(root,bg=BG);main.pack(side='left',fill='both',expand=True)
        header=tk.Frame(main,bg=BG);header.pack(fill='x',padx=28,pady=(25,18))
        headings=tk.Frame(header,bg=BG);headings.pack(side='left')
        self.title=tk.StringVar();self.subtitle=tk.StringVar()
        label(headings,textvariable=self.title,size=20,bg=BG,bold=True).pack(anchor='w')
        label(headings,textvariable=self.subtitle,color=MUTED,bg=BG).pack(anchor='w',pady=(5,0))
        self.service_summary=tk.StringVar(value='AI 服务待配置')
        self.service_badge=button(header,'',lambda:self.show('service'),small=True)
        self.service_badge.configure(textvariable=self.service_summary);self.service_badge.pack(side='right',pady=8)
        content=tk.Frame(main,bg=BG);content.pack(fill='both',expand=True,padx=28,pady=(0,24))
        content.rowconfigure(0,weight=1);content.columnconfigure(0,weight=1)
        for name in ('workspace','voices','devices','service','activity'):
            host=tk.Frame(content,bg=BG);host.grid(row=0,column=0,sticky='nsew');self.hosts[name]=host
            if name in ('voices','devices','service'):
                canvas=tk.Canvas(host,bg=BG,bd=0,highlightthickness=0)
                scrollbar=ttk.Scrollbar(host,orient='vertical',command=canvas.yview)
                scrollbar.pack(side='right',fill='y',padx=(8,0));canvas.pack(fill='both',expand=True)
                canvas.configure(yscrollcommand=scrollbar.set)
                page=tk.Frame(canvas,bg=BG);item=canvas.create_window((0,0),window=page,anchor='nw')
                page.bind('<Configure>',lambda event,c=canvas:c.configure(scrollregion=c.bbox('all')))
                canvas.bind('<Configure>',lambda event,c=canvas,i=item:c.itemconfigure(i,width=event.width))
                self.scroll_pages[str(page)]=canvas
            else:page=host
            self.pages[name]=page
        root.bind('<MouseWheel>',self.mousewheel,add='+')
        self.build_workspace();self.build_voices();self.build_devices();self.build_service();self.build_activity()
        self.show('workspace')

    def show(self,name):
        copy={'workspace':('实时翻译','说话、理解与表达，保持自然连贯。'),
              'voices':('声音档案','保留你的声音，让表达跨越语言。'),
              'devices':('音频设备','选择从哪里收音，以及把译音送到哪里。'),
              'service':('AI 服务','连接你选择的翻译模型与服务。'),
              'activity':('运行记录','查看处理进度、连接状态与问题反馈。')}
        self.title.set(copy[name][0]);self.subtitle.set(copy[name][1]);self.hosts[name].tkraise()
        for key,item in self.nav.items():item.configure(bg='#263B60' if key==name else NAV,fg=WHITE if key==name else '#ABBDD8')

    def mousewheel(self,event):
        widget=event.widget
        if widget.winfo_class() in ('TCombobox','TSpinbox'):return
        while widget is not None:
            canvas=self.scroll_pages.get(str(widget))
            if canvas is not None:
                if canvas.bbox('all') and canvas.bbox('all')[3]>canvas.winfo_height():canvas.yview_scroll(-int(event.delta/120),'units')
                return
            widget=widget.master

    def build_workspace(self):
        a=self.app;page=self.pages['workspace'];page.columnconfigure(0,weight=1);page.rowconfigure(1,weight=1)
        shell,body=card(page);shell.grid(row=0,column=0,sticky='ew',pady=(0,16))
        row=tk.Frame(body,bg=WHITE);row.pack(fill='x')
        label(row,'中文  →  English',10,BLUE,bold=True).pack(side='left')
        self.voice_summary=tk.StringVar(value='尚未创建声音')
        label(row,textvariable=self.voice_summary,color=MUTED).pack(side='right')
        label(body,'说中文，用你的声音说英语。',19,bold=True).pack(anchor='w',pady=(12,4))
        label(body,'开启后持续收音，自动识别、翻译并播放。',color=MUTED).pack(anchor='w')
        row=tk.Frame(body,bg=WHITE);row.pack(fill='x',pady=(16,0))
        a.continuous_button=button(row,'开始翻译',a.continuous,True);a.continuous_button.pack(side='left')
        button(row,'停止',a.halt).pack(side='left',padx=10)
        button(row,'试听我的声音',lambda:a.submit('preview',self.preview)).pack(side='left')
        a.headphones=tk.BooleanVar(value=False)
        tk.Checkbutton(row,text='已使用耳机或音频线',variable=a.headphones,bg=WHITE,fg=MUTED,
            activebackground=WHITE,font=(FONT,9),selectcolor=WHITE,bd=0).pack(side='right')
        transcripts=tk.Frame(page,bg=BG);transcripts.grid(row=1,column=0,sticky='nsew',pady=(0,16))
        transcripts.columnconfigure(0,weight=1,uniform='text');transcripts.columnconfigure(1,weight=1,uniform='text');transcripts.rowconfigure(0,weight=1)
        a.zh=self.transcript(transcripts,0,'01   原文','识别到的中文会显示在这里。',INK)
        a.en=self.transcript(transcripts,1,'02   译文','英语译文会显示在这里，并自动播放。',BLUE)
        shell,body=card(page,padding=16);shell.grid(row=2,column=0,sticky='ew')
        row=tk.Frame(body,bg=WHITE);row.pack(fill='x')
        self.stage_title=tk.StringVar(value='●  就绪')
        label(row,textvariable=self.stage_title,color=TEAL,bold=True).pack(side='left')
        button(row,'查看运行记录',lambda:self.show('activity'),small=True).pack(side='right')
        a.status=tk.StringVar(value='选择声音，配置 AI 服务，然后开始翻译。')
        label(body,textvariable=a.status,color=MUTED,wraplength=740,justify='left').pack(anchor='w',pady=(7,0))

    def transcript(self,parent,column,title,hint,color):
        shell,body=card(parent,padding=16);shell.grid(row=0,column=column,sticky='nsew',padx=(0,8) if column==0 else (8,0))
        row=tk.Frame(body,bg=WHITE);row.pack(fill='x')
        label(row,title,10,color,bold=True).pack(side='left')
        text=tk.Text(body,bg=WHITE,fg=INK,insertbackground=BLUE,font=(FONT,12),relief='flat',bd=0,
                     highlightthickness=0,wrap='word',height=7,padx=0,pady=9,undo=True)
        text.pack(fill='both',expand=True,pady=(8,0))
        button(row,'清空',lambda:text.delete('1.0','end'),small=True).pack(side='right')
        placeholder=label(text,hint,11,'#9AA5B7',wraplength=280,justify='left');placeholder.place(x=0,y=10)
        placeholder.bind('<Button-1>',lambda event:text.focus_set())
        def modified(event):
            if text.get('1.0','end-1c'):placeholder.place_forget()
            else:placeholder.place(x=0,y=10)
            text.edit_modified(False)
        text.bind('<<Modified>>',modified)
        return text

    def build_voices(self):
        a=self.app;page=self.pages['voices'];shell,body=card(page);shell.pack(fill='x')
        label(body,'我的声音',15,bold=True).pack(anchor='w')
        label(body,'用一段自然说话的录音，创建可以重复使用的声音档案。',color=MUTED).pack(anchor='w',pady=(6,20))
        a.voice_choice=tk.StringVar();a.voice_combo=ttk.Combobox(body,textvariable=a.voice_choice,state='readonly',width=45)
        a.voice_combo.pack(fill='x');a.voice_combo.bind('<<ComboboxSelected>>',a.select_voice)
        row=tk.Frame(body,bg=WHITE);row.pack(fill='x',pady=(18,0))
        button(row,'录制我的声音',a.enroll_voice,True).pack(side='left')
        button(row,'试听声音',lambda:a.submit('preview',self.preview)).pack(side='left',padx=10)
        label(body,'声音样本仅保存在这台电脑，不会发送给文字翻译服务。',9,MUTED).pack(anchor='w',pady=(18,0))
        shell,body=card(page);shell.pack(fill='x',pady=(18,0))
        label(body,'声音偏好',13,bold=True).pack(anchor='w',pady=(0,14))
        a.engine=tk.StringVar(value='自然克隆');a.speed=tk.DoubleVar(value=1.05);a.sid=tk.IntVar(value=0)
        row=tk.Frame(body,bg=WHITE);row.pack(fill='x')
        label(row,'声音模式').grid(row=0,column=0,sticky='w',pady=8)
        ttk.Combobox(row,textvariable=a.engine,values=['自然克隆','经典克隆','轻量标准音色','标准音色'],state='readonly',width=24).grid(row=0,column=1,padx=18,sticky='w')
        label(row,'播放语速').grid(row=1,column=0,sticky='w',pady=8)
        a.speed_box=ttk.Combobox(row,textvariable=a.speed,values=[.9,1,1.05,1.1,1.15],state='disabled',width=10);a.speed_box.grid(row=1,column=1,padx=18,sticky='w')
        label(row,'标准声音编号').grid(row=2,column=0,sticky='w',pady=8)
        self.sid_box=ttk.Combobox(row,textvariable=a.sid,values=list(range(8)),state='disabled',width=10);self.sid_box.grid(row=2,column=1,padx=18,sticky='w')
        def changed(*args):
            a.speed_box.configure(state='disabled' if a.engine.get().startswith('自然') else 'readonly')
            self.sid_box.configure(state='readonly' if a.engine.get() in ('标准音色','轻量标准音色') else 'disabled')
        a.engine.trace_add('write',changed)
        label(body,'自然克隆保留模型的自然语速；标准声音编号仅用于标准音色。',9,MUTED).pack(anchor='w',pady=(12,0))

    def build_devices(self):
        a=self.app;shell,body=card(self.pages['devices']);shell.pack(fill='x')
        label(body,'音频输入与输出',15,bold=True).pack(anchor='w')
        label(body,'可选择电脑麦克风、耳机或 Windows 可识别的外接音频设备。',color=MUTED).pack(anchor='w',pady=(6,22))
        label(body,'收音设备').pack(anchor='w',pady=(0,6));a.input=ttk.Combobox(body,state='readonly');a.input.pack(fill='x')
        label(body,'译音输出').pack(anchor='w',pady=(20,6));a.output=ttk.Combobox(body,state='readonly');a.output.pack(fill='x')
        button(body,'刷新设备',a.refresh).pack(anchor='w',pady=(20,0))
        shell,body=card(self.pages['devices']);shell.pack(fill='x',pady=(18,0))
        label(body,'保持收音清晰',13,bold=True).pack(anchor='w')
        label(body,'使用耳机，或用音频线把译音送往其他设备，避免扬声器的声音再次进入麦克风。',
              color=MUTED,wraplength=720,justify='left').pack(anchor='w',pady=(8,0))

    def build_service(self):
        a=self.app;page=self.pages['service'];shell,body=card(page);shell.pack(fill='x')
        label(body,'连接 AI 服务',15,bold=True).pack(anchor='w')
        label(body,'使用兼容 Chat Completions 的接口；地址和模型可自行填写。',color=MUTED).pack(anchor='w',pady=(6,18))
        a.service_name=tk.StringVar(value='商汤' if 'sensenova' in a.profile.base_url else a.profile.name)
        a.service_url=tk.StringVar(value=a.profile.base_url);a.service_model=tk.StringVar(value=a.profile.model)
        a.key=tk.StringVar();a.allowed=tk.BooleanVar(value=False);a.request_limit=tk.StringVar(value='300')
        a.token_field=tk.StringVar(value=a.profile.token_limit_field)
        form=tk.Frame(body,bg=WHITE);form.pack(fill='x');form.columnconfigure(1,weight=1)
        for n,(title,var) in enumerate([('服务名称',a.service_name),('接口地址',a.service_url),('模型名称',a.service_model),('API Key',a.key)]):
            label(form,title).grid(row=n,column=0,sticky='w',padx=(0,20),pady=8)
            entry=ttk.Entry(form,textvariable=var,show='●' if title=='API Key' else '')
            entry.grid(row=n,column=1,sticky='ew',pady=8)
        label(body,'支持 HTTPS 和本机 HTTP 服务。Key 仅用于本次运行，不写入配置或日志。',9,MUTED).pack(anchor='w',pady=(4,12))
        row=tk.Frame(body,bg=WHITE);row.pack(fill='x')
        button(row,'保存设置',a.apply_service,True).pack(side='left')
        button(row,'测试连接',a.test_api).pack(side='left',padx=10)
        a.service_note=tk.StringVar(value='地址与模型会保存在本机。')
        label(body,textvariable=a.service_note,color=MUTED,wraplength=720,justify='left').pack(anchor='w',pady=(14,0))
        shell,body=card(page,padding=18);shell.pack(fill='x',pady=(16,0))
        row=tk.Frame(body,bg=WHITE);row.pack(fill='x')
        tk.Checkbutton(row,text='允许调用已配置的 AI 服务',variable=a.allowed,bg=WHITE,fg=INK,activebackground=WHITE,
            selectcolor=WHITE,font=(FONT,10),bd=0).pack(side='left')
        label(row,'本次调用上限').pack(side='left',padx=(20,8))
        ttk.Spinbox(row,from_=1,to=10000,textvariable=a.request_limit,width=7).pack(side='left')
        row=tk.Frame(body,bg=WHITE);row.pack(fill='x',pady=(12,0))
        label(row,'输出长度字段').pack(side='left',padx=(0,14))
        ttk.Combobox(row,textvariable=a.token_field,values=['max_tokens','max_completion_tokens'],state='readonly',width=23).pack(side='left')
        a.api_status=tk.StringVar(value='连接状态：尚未测试')
        label(body,textvariable=a.api_status,color=MUTED,wraplength=720,justify='left').pack(anchor='w',pady=(15,0))
        a.service_url.trace_add('write',a.service_address_changed)

    def build_activity(self):
        a=self.app;page=self.pages['activity'];shell,body=card(page,padding=16);shell.pack(fill='both',expand=True)
        row=tk.Frame(body,bg=WHITE);row.pack(fill='x',pady=(0,14))
        label(row,'运行记录',14,bold=True).pack(side='left')
        button(row,'导出记录',a.export_log,small=True).pack(side='right')
        button(row,'打开目录',lambda:__import__('os').startfile(str(a.session_log.path.parent)),small=True).pack(side='right',padx=8)
        label(body,'自动保存处理阶段、接口反馈和耗时；不记录 Key、录音或翻译正文。',9,MUTED).pack(anchor='w',pady=(0,14))
        tabs=ttk.Notebook(body);tabs.pack(fill='both',expand=True)
        logtab=tk.Frame(tabs,bg=WHITE);debug=tk.Frame(tabs,bg=WHITE)
        tabs.add(logtab,text='进度与反馈');tabs.add(debug,text='文字与单句工具')
        a.log=ScrolledText(logtab,bg='#111E34',fg='#CAD8F0',insertbackground=WHITE,font=('Consolas',10),
                          relief='flat',bd=0,highlightthickness=0,padx=16,pady=14,wrap='word',state='disabled',height=16)
        a.log.pack(fill='both',expand=True)
        label(debug,'使用实时翻译页的原文或译文进行单独测试。',color=MUTED).pack(anchor='w',padx=18,pady=20)
        a.record_button=button(debug,'录制一段语音',a.record);a.record_button.pack(anchor='w',padx=18,pady=6)
        button(debug,'翻译原文并播放',lambda:a.submit('translate',a.zh.get('1.0','end').strip())).pack(anchor='w',padx=18,pady=6)
        button(debug,'朗读当前译文',lambda:a.submit('preview',a.en.get('1.0','end').strip())).pack(anchor='w',padx=18,pady=6)

    def update_voice(self,voice):
        self.voice_summary.set('我的声音 · '+voice['name'] if voice else '先创建自己的声音')

    def stage(self,event,row):
        names={'startup':'就绪','api_send':'正在翻译','api_wait':'等待 AI 响应','api_success':'AI 已响应',
               'api_error':'AI 连接异常','api_timeout':'AI 响应超时','asr_wait':'正在识别','asr_done':'识别完成',
               'tts_begin':'正在生成声音','tts_wait':'正在生成声音','stream_buffering':'准备播放',
               'first_audio':'正在播放','play_begin':'正在播放','play_done':'等待下一段','model_wait':'准备声音与识别',
               'fatal':'已停止','stopped':'已停止'}
        if event in names:self.stage_title.set('●  '+names[event])
        if event=='api_wait':self.service_summary.set('AI 等待 '+str(round(row.get('elapsed_s',0),1))+'s')
        elif event=='api_success':self.service_summary.set('AI 已连接')
        elif event in ('api_error','api_timeout'):self.service_summary.set('AI 连接异常')

