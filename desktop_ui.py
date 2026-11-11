"""VoiceBridge desktop visual system.

Fluent 2 / Windows-native redesign (VoiceBridge 0.9.3).

Presentation only. This module owns layout, type, colour and spacing; it
must not change translation, ASR, TTS, audio, API, logging or budget logic,
all of which live in speech_app.py and the other modules. The public
interface speech_app.py depends on is preserved exactly -- see DESIGN.md
and CHANGES.md for the full list.

Design rules, locked in DESIGN.md:
  * One accent only (#0F6CBD). Neutrals first; colour means something
    (primary action, live state, warning, error) or it is not used.
  * Hairline 1px borders are the only depth for static surfaces. No
    shadows, no gradients, no glass, no neon, no emoji.
  * 4px grid: every padding, margin and gap comes from 4, 8, 12, 16, 24, 32.
  * Type ramp: 20 title, 15-16 transcript, 14 body, 12 caption.
    Segoe UI Variable for Latin and numbers, Microsoft YaHei UI for Chinese.
    Tkinter only has regular/bold, so "Semibold" in DESIGN.md renders bold.
  * One primary action per screen. Stop is a destructive-outline button,
    never a second filled button.
"""

import queue
import threading
import tkinter as tk
from tkinter import ttk, font as tkfont
from tkinter.scrolledtext import ScrolledText
from pathlib import Path

# ---------------------------------------------------------------- tokens
# Colour. Widgets consume these names, never a raw hex.
BG_APP = '#F7F7F5'        # window background
SURFACE = '#FFFFFF'       # panels, inputs, transcript panes
BG_SIDEBAR = '#F2F2F0'    # sidebar, slightly dimmer than the content
BG_HOVER = '#EDEDEC'      # hover fill
BG_ACTIVE = '#E8E8E6'     # active nav fill
INK = '#1A1A18'           # primary text
SECONDARY = '#5C5C59'     # labels, metadata
TERTIARY = '#8A8A86'      # hints, disabled, timestamps
BORDER = '#E5E5E2'        # 1px hairlines
BORDER_STRONG = '#D1D1D1'  # input and button borders
ACCENT = '#0F6CBD'        # the one accent: primary action, active nav bar
ACCENT_HOVER = '#115EA3'  # primary hover
SUCCESS = '#178A4C'       # live dot only, never a surface
WARNING = '#B7791F'       # warning text or dot only
DANGER = '#C2402A'        # error text, dot, or destructive-outline button

# Backwards-compatible names. The pre-Fluent UI (notably voice_setup.py)
# imports BG, WHITE, MUTED, BLUE and card(); the Fluent tokens renamed
# them, so keep the old names as aliases instead of editing every caller.
BG = BG_APP
WHITE = SURFACE
MUTED = SECONDARY
BLUE = ACCENT

FONT = 'Microsoft YaHei UI'   # Chinese UI text
EN = 'Segoe UI Variable'     # Latin text and tabular numerals
MONO = 'Consolas'            # run log

SIDEBAR_WIDTH = 232
NAV_ROW_GAP = 4

# 目标译文语言：（界面显示名，传给提示词的英文名）。
# 提示词里把 English 换成英文名，模型就翻成那门语言。
TARGET_LANGS = [('英语', 'English'), ('德语', 'German'),
                ('法语', 'French'), ('西班牙语', 'Spanish'),
                ('意大利语', 'Italian'), ('荷兰语', 'Dutch'),
                ('葡萄牙语', 'Portuguese'), ('波兰语', 'Polish')]
TARGET_LANG_MAP = dict(TARGET_LANGS)


def label(parent, text='', size=12, color=INK, bg=SURFACE, bold=False,
          font=FONT, **kwargs):
    """A left-aligned label. Chinese copy uses FONT, Latin uses EN."""
    widget = tk.Label(parent, text=text, bg=bg, fg=color,
                      font=(font, size, 'bold' if bold else 'normal'),
                      anchor='w', **kwargs)
    if kwargs.get('wraplength'):
        parent.bind(
            '<Configure>',
            lambda event: widget.configure(
                wraplength=max(160, event.width - 8)),
            add='+')
    return widget


def hairline(parent, pady=24):
    """A 1px horizontal rule. Sections are separated by rules, not cards."""
    rule = tk.Frame(parent, bg=BORDER, height=1)
    rule.pack(fill='x', pady=pady)
    return rule


def panel(parent, padding=16):
    """A bordered surface panel. One 1px hairline, no shadow, no radius.

    Reserved for the workspace top panel and the two transcript panes --
    the actual work surfaces. Settings pages use sections, not panels.
    """
    shell = tk.Frame(parent, bg=SURFACE, highlightbackground=BORDER,
                     highlightthickness=1, bd=0)
    inside = tk.Frame(shell, bg=SURFACE)
    inside.pack(fill='both', expand=True, padx=padding, pady=padding)
    return shell, inside


def card(parent, padding=16):
    """Backwards-compatible alias for panel().

    The pre-Fluent UI called this card(); it returns the same
    (shell, inside) pair.
    """
    return panel(parent, padding=padding)


def section(parent, title, subtitle=None):
    """A settings section: heading, optional subtitle, then content.

    Sections sit directly on the app background and are separated by
    hairlines (see hairline()), not by white cards.
    """
    body = tk.Frame(parent, bg=BG_APP)
    body.pack(fill='x')
    label(body, title, size=15, color=INK, bg=BG_APP, bold=True).pack(
        anchor='w')
    if subtitle:
        label(body, subtitle, size=14, color=SECONDARY, bg=BG_APP).pack(
            anchor='w', pady=(4, 16))
    return body


def button(parent, text, command, kind='secondary', small=False):
    """A button in one of three levels. One primary per screen.

    kind: 'primary' (filled accent, the one primary action),
          'secondary' (white, 1px strong border),
          'danger' (white, 1px danger border, danger text -- for Stop),
          'tertiary' (text only, no border).
    Tkinter buttons are square-cornered; Fluent's 4px control radius is
    approximated by the flat relief and 1px border, not faked with arcs.
    """
    # Pre-Fluent callers passed True/False for primary/secondary.
    if kind is True:
        kind = 'primary'
    elif kind is False:
        kind = 'secondary'
    try:
        parent_bg = parent.cget('background')
    except tk.TclError:
        parent_bg = SURFACE
    size = 11 if small else 12
    common = dict(relief='flat', bd=0, cursor='hand2', padx=16,
                  pady=6 if small else 8,
                  disabledforeground=TERTIARY,
                  font=(FONT, size, 'bold' if kind == 'primary' else 'normal'))
    if kind == 'primary':
        widget = tk.Button(parent, text=text, command=command, bg=ACCENT,
                           fg='#FFFFFF', activebackground=ACCENT_HOVER,
                           activeforeground='#FFFFFF', highlightthickness=0,
                           **common)
    elif kind == 'danger':
        widget = tk.Button(parent, text=text, command=command, bg=SURFACE,
                           fg=DANGER, activebackground=BG_HOVER,
                           activeforeground=DANGER, highlightthickness=1,
                           highlightbackground=DANGER, **common)
    elif kind == 'tertiary':
        widget = tk.Button(parent, text=text, command=command, bg=parent_bg,
                           fg=SECONDARY, activebackground=BG_HOVER,
                           activeforeground=INK, highlightthickness=0,
                           **common)
    else:  # secondary
        widget = tk.Button(parent, text=text, command=command, bg=SURFACE,
                           fg=INK, activebackground=BG_HOVER,
                           activeforeground=INK, highlightthickness=1,
                           highlightbackground=BORDER_STRONG, **common)
    return widget


class DesktopUI:
    def __init__(self, app, preview):
        self.app = app
        self.root = app.root
        self.preview = preview
        self.pages = {}
        self.nav = {}
        self.nav_bar = {}
        self.hosts = {}
        self.scroll_pages = {}
        self._pane_titles = {}
        root = self.root
        root.title('声桥 · 实时语音翻译')
        root.configure(bg=BG_APP)
        root.geometry(
            f'{min(1180, root.winfo_screenwidth() - 70)}x'
            f'{min(810, root.winfo_screenheight() - 70)}')
        root.minsize(960, 680)
        for name in ('TkDefaultFont', 'TkTextFont', 'TkMenuFont',
                     'TkHeadingFont', 'TkCaptionFont'):
            tkfont.nametofont(name).configure(family=FONT, size=12)
        style = ttk.Style(root)
        style.theme_use('clam')
        style.configure('TCombobox', font=(FONT, 12), padding=8,
                        fieldbackground=SURFACE, background=SURFACE,
                        foreground=INK, bordercolor=BORDER_STRONG,
                        arrowcolor=SECONDARY, lightcolor=BORDER,
                        darkcolor=BORDER)
        style.map('TCombobox',
                  fieldbackground=[('readonly', SURFACE),
                                   ('disabled', BG_HOVER)],
                  selectbackground=[('readonly', SURFACE)],
                  selectforeground=[('readonly', INK)])
        style.configure('TEntry', font=(FONT, 12), padding=8,
                        fieldbackground=SURFACE, foreground=INK,
                        bordercolor=BORDER_STRONG, lightcolor=BORDER,
                        darkcolor=BORDER)
        style.configure('TSpinbox', font=(FONT, 12), padding=8,
                        fieldbackground=SURFACE, foreground=INK,
                        bordercolor=BORDER_STRONG, arrowcolor=SECONDARY)
        style.configure('TNotebook', background=BG_APP, borderwidth=0)
        style.configure('TNotebook.Tab', font=(FONT, 12), padding=(16, 8),
                        background=BG_HOVER, foreground=SECONDARY)
        style.map('TNotebook.Tab', background=[('selected', SURFACE)],
                  foreground=[('selected', ACCENT)])
        style.configure('TScrollbar', background=BG_HOVER,
                        troughcolor=BG_APP, bordercolor=BORDER,
                        arrowcolor=SECONDARY)
        root.option_add('*TCombobox*Listbox.font', (FONT, 12))
        root.option_add('*TCombobox*Listbox.background', SURFACE)
        assets = Path(__file__).resolve().parent / 'assets'
        self.logo = None
        if (assets / 'voicebridge.ico').is_file():
            root.iconbitmap(str(assets / 'voicebridge.ico'))
        if (assets / 'voicebridge.png').is_file():
            self.logo = tk.PhotoImage(
                file=str(assets / 'voicebridge.png')).subsample(2)

        # -- sidebar: light, dimmer than the content, 1px right hairline.
        sidebar = tk.Frame(root, bg=BG_SIDEBAR, width=SIDEBAR_WIDTH)
        sidebar.pack(side='left', fill='y')
        sidebar.pack_propagate(False)
        divider = tk.Frame(sidebar, bg=BORDER, width=1)
        divider.pack(side='right', fill='y')
        bottom = tk.Frame(sidebar, bg=BG_SIDEBAR)
        bottom.pack(side='bottom', fill='x', padx=16, pady=24)
        label(bottom, '●', size=8, color=SUCCESS, bg=BG_SIDEBAR).pack(
            side='left')
        label(bottom, '音色保存在本机', size=11, color=TERTIARY,
              bg=BG_SIDEBAR).pack(side='left', padx=(8, 0))
        brand = tk.Frame(sidebar, bg=BG_SIDEBAR)
        brand.pack(fill='x', padx=16, pady=(24, 0))
        if self.logo:
            tk.Label(brand, image=self.logo, bg=BG_SIDEBAR).pack(
                side='left', padx=(0, 8))
        label(brand, '声桥', size=14, color=INK, bg=BG_SIDEBAR,
              bold=True).pack(side='left')
        label(brand, '0.9.3', size=11, color=TERTIARY, bg=BG_SIDEBAR,
              font=EN).pack(side='left', padx=(8, 0))
        for key, text in [('workspace', '实时翻译'), ('voices', '声音档案'),
                          ('devices', '音频设备'), ('service', 'AI 服务'),
                          ('activity', '运行记录')]:
            row = tk.Frame(sidebar, bg=BG_SIDEBAR)
            row.pack(fill='x', padx=12, pady=NAV_ROW_GAP)
            bar = tk.Frame(row, bg=BG_SIDEBAR, width=2)
            bar.pack(side='left', fill='y')
            item = tk.Button(row, text=text, anchor='w', relief='flat',
                             bd=0, padx=12, pady=6, bg=BG_SIDEBAR,
                             fg=SECONDARY, activebackground=BG_HOVER,
                             activeforeground=INK, font=(FONT, 13),
                             cursor='hand2', highlightthickness=0,
                             command=lambda name=key: self.show(name))
            item.pack(side='left', fill='x', expand=True)
            self.nav[key] = item
            self.nav_bar[key] = bar

        # -- main column.
        main = tk.Frame(root, bg=BG_APP)
        main.pack(side='left', fill='both', expand=True)
        header = tk.Frame(main, bg=BG_APP)
        header.pack(fill='x', padx=16, pady=(24, 16))
        headings = tk.Frame(header, bg=BG_APP)
        headings.pack(side='left')
        self.title = tk.StringVar()
        self.subtitle = tk.StringVar()
        label(headings, textvariable=self.title, size=20, color=INK,
              bg=BG_APP, bold=True).pack(anchor='w')
        label(headings, textvariable=self.subtitle, size=14,
              color=SECONDARY, bg=BG_APP).pack(anchor='w', pady=(4, 0))
        self.service_summary = tk.StringVar(value='AI 服务待配置')
        self.service_badge = button(header, '', lambda: self.show('service'),
                                    small=True)
        self.service_badge.configure(textvariable=self.service_summary)
        self.service_badge.pack(side='right')
        content = tk.Frame(main, bg=BG_APP)
        content.pack(fill='both', expand=True, padx=16, pady=(0, 16))
        content.rowconfigure(0, weight=1)
        content.columnconfigure(0, weight=1)
        for name in ('workspace', 'voices', 'devices', 'service',
                     'activity'):
            host = tk.Frame(content, bg=BG_APP)
            host.grid(row=0, column=0, sticky='nsew')
            self.hosts[name] = host
            if name in ('voices', 'devices', 'service'):
                canvas = tk.Canvas(host, bg=BG_APP, bd=0,
                                   highlightthickness=0)
                scrollbar = ttk.Scrollbar(host, orient='vertical',
                                          command=canvas.yview)
                scrollbar.pack(side='right', fill='y', padx=(8, 0))
                canvas.pack(fill='both', expand=True)
                canvas.configure(yscrollcommand=scrollbar.set)
                page = tk.Frame(canvas, bg=BG_APP)
                item = canvas.create_window((0, 0), window=page, anchor='nw')
                page.bind('<Configure>',
                          lambda event, c=canvas: c.configure(
                              scrollregion=c.bbox('all')))
                canvas.bind('<Configure>',
                            lambda event, c=canvas, i=item: c.itemconfigure(
                                i, width=event.width))
                self.scroll_pages[str(page)] = canvas
            else:
                page = host
            self.pages[name] = page
        root.bind('<MouseWheel>', self.mousewheel, add='+')
        self.build_workspace()
        self.build_voices()
        self.build_devices()
        self.build_service()
        self.build_activity()
        self.show('workspace')

    def show(self, name):
        copy = {'workspace': ('实时翻译', '说话、理解与表达，保持自然连贯。'),
                'voices': ('声音档案', '保留你的声音，让表达跨越语言。'),
                'devices': ('音频设备', '选择从哪里收音，以及把译音送到哪里。'),
                'service': ('AI 服务', '连接你选择的翻译模型与服务。'),
                'activity': ('运行记录', '查看处理进度、连接状态与问题反馈。')}
        self.title.set(copy[name][0])
        self.subtitle.set(copy[name][1])
        self.hosts[name].tkraise()
        for key, item in self.nav.items():
            active = key == name
            item.configure(bg=BG_ACTIVE if active else BG_SIDEBAR,
                           fg=INK if active else SECONDARY,
                           font=(FONT, 13, 'bold' if active else 'normal'))
            self.nav_bar[key].configure(
                bg=ACCENT if active else BG_SIDEBAR)

    def mousewheel(self, event):
        widget = event.widget
        if widget.winfo_class() in ('TCombobox', 'TSpinbox'):
            return
        while widget is not None:
            canvas = self.scroll_pages.get(str(widget))
            if canvas is not None:
                if canvas.bbox('all') and \
                        canvas.bbox('all')[3] > canvas.winfo_height():
                    canvas.yview_scroll(-int(event.delta / 120), 'units')
                return
            widget = widget.master

    def build_workspace(self):
        a = self.app
        page = self.pages['workspace']
        page.columnconfigure(0, weight=1)
        page.rowconfigure(1, weight=1)
        shell, body = panel(page)
        shell.grid(row=0, column=0, sticky='ew', pady=(0, 16))
        row = tk.Frame(body, bg=SURFACE)
        row.pack(fill='x')
        self.lang_direction = tk.StringVar(value='中文  →  英语')
        label(row, textvariable=self.lang_direction, size=12,
              color=SECONDARY, bold=True).pack(side='left')
        self.voice_summary = tk.StringVar(value='尚未创建声音')
        label(row, textvariable=self.voice_summary, size=12,
              color=TERTIARY).pack(side='right')
        label(body, '说中文，用你的声音说英语。', size=20, bold=True).pack(
            anchor='w', pady=(12, 4))
        label(body, '开启后持续收音，自动识别、翻译并播放。', size=14,
              color=SECONDARY).pack(anchor='w')
        row = tk.Frame(body, bg=SURFACE)
        row.pack(fill='x', pady=(16, 0))
        a.continuous_button = button(row, '开始翻译', a.continuous,
                                     kind='primary')
        a.continuous_button.pack(side='left')
        button(row, '停止', a.halt, kind='danger').pack(
            side='left', padx=(8, 0))
        a.pause_button = button(row, '暂停', a.toggle_pause)
        a.pause_button.pack(side='left', padx=(8, 0))
        label(row, '目标语言', size=12, color=SECONDARY).pack(
            side='left', padx=(16, 0))
        a.target_lang_display = tk.StringVar(value='英语')
        a.target_lang = tk.StringVar(value='English')
        lang_combo = ttk.Combobox(row, textvariable=a.target_lang_display,
                                  values=[d for d, _ in TARGET_LANGS],
                                  state='readonly', width=10)
        lang_combo.pack(side='left', padx=(8, 0))
        lang_combo.bind('<<ComboboxSelected>>',
                        self._on_target_lang_changed)
        button(row, '试听我的声音',
               lambda: a.submit('preview', self.preview)).pack(
            side='left', padx=(8, 0))
        a.headphones = tk.BooleanVar(value=False)
        tk.Checkbutton(row, text='已使用耳机或音频线', variable=a.headphones,
                       bg=SURFACE, fg=SECONDARY, activebackground=SURFACE,
                       font=(FONT, 12), selectcolor=SURFACE,
                       bd=0).pack(side='right')
        transcripts = tk.Frame(page, bg=BG_APP)
        transcripts.grid(row=1, column=0, sticky='nsew', pady=(0, 16))
        transcripts.columnconfigure(0, weight=1, uniform='text')
        transcripts.columnconfigure(1, weight=1, uniform='text')
        transcripts.rowconfigure(0, weight=1)
        a.zh = self.transcript(transcripts, 'zh', '中文原文',
                               '识别到的中文会显示在这里。', FONT)
        a.en = self.transcript(transcripts, 'en', '英文译文',
                               '英语译文会显示在这里，并自动播放。', EN)
        # Status strip: one 28-32px telemetry line under a hairline.
        # It surfaces the app's own status text and stage; no telemetry
        # value is invented here. The full text also lands in the run log.
        strip = tk.Frame(page, bg=BG_APP)
        strip.grid(row=2, column=0, sticky='ew')
        tk.Frame(strip, bg=BORDER, height=1).pack(fill='x')
        strip_row = tk.Frame(strip, bg=BG_APP)
        strip_row.pack(fill='x', pady=8)
        self.stage_dot = label(strip_row, '●', size=8, color=TERTIARY,
                               bg=BG_APP, font=EN)
        self.stage_dot.pack(side='left')
        self.stage_title = tk.StringVar(value='就绪')
        self.stage_title_label = label(strip_row,
                                       textvariable=self.stage_title,
                                       size=12, color=SECONDARY, bg=BG_APP)
        self.stage_title_label.pack(side='left', padx=(8, 0))
        a.status = tk.StringVar(value='选择声音，配置 AI 服务，然后开始翻译。')
        label(strip_row, textvariable=a.status, size=12, color=SECONDARY,
              bg=BG_APP).pack(side='left', fill='x', expand=True,
                              padx=(16, 0))
        button(strip_row, '查看运行记录', lambda: self.show('activity'),
               kind='tertiary', small=True).pack(side='right')

    def transcript(self, parent, key, title, hint, text_font):
        """One transcript pane: header, reading text, quiet empty state.

        Header: language name + live dot and word on the left, character
        count in tabular numerals and a text-only Clear on the right.
        Interim and final text differ by colour only -- no bubbles,
        no coloured background, no gradient.
        """
        shell, body = panel(parent, padding=16)
        shell.grid(row=0, column=0 if key == 'zh' else 1, sticky='nsew',
                   padx=(0, 8) if key == 'zh' else (8, 0))
        header = tk.Frame(body, bg=SURFACE)
        header.pack(fill='x')
        title_label = label(header, title, size=12, color=SECONDARY,
                            bold=True)
        title_label.pack(side='left')
        self._pane_titles[key] = title_label
        dot = label(header, '●', size=8, color=TERTIARY, font=EN)
        dot.pack(side='left', padx=(8, 0))
        state = tk.StringVar(value='待收音' if key == 'zh' else '待翻译')
        label(header, textvariable=state, size=12, color=SECONDARY).pack(
            side='left', padx=(4, 0))
        # The Clear button needs the Text widget, so it is created after
        # the Text below.
        meta = tk.StringVar(value='共 0 字' if key == 'zh' else '0 词')
        meta_label = label(header, textvariable=meta, size=12,
                           color=TERTIARY, font=EN)
        meta_label.pack(side='right')
        text = tk.Text(body, bg=SURFACE, fg=INK, insertbackground=ACCENT,
                       font=(text_font, 15), relief='flat', bd=0,
                       highlightthickness=0, wrap='word', height=7,
                       padx=0, pady=8, undo=True, spacing1=4, spacing3=4)
        text.pack(fill='both', expand=True, pady=(8, 0))
        clear = button(header, '清空', lambda: text.delete('1.0', 'end'),
                       kind='tertiary', small=True)
        clear.pack(side='right', padx=(8, 0))
        placeholder = label(text, hint, size=11, color=TERTIARY,
                            wraplength=280, justify='left')
        placeholder.place(x=0, y=8)
        placeholder.bind('<Button-1>', lambda event: text.focus_set())

        def modified(event):
            content = text.get('1.0', 'end-1c')
            if content:
                placeholder.place_forget()
            else:
                placeholder.place(x=0, y=8)
            if key == 'zh':
                meta.set(f'共 {len(content)} 字')
            else:
                meta.set(f'{len(content.split())} 词')
            text.edit_modified(False)

        text.bind('<<Modified>>', modified)
        if key == 'zh':
            self.zh_dot, self.zh_state, self.zh_meta = dot, state, meta
        else:
            self.en_dot, self.en_state, self.en_meta = dot, state, meta
        return text

    def _on_target_lang_changed(self, event=None):
        # 目标语言下拉框改了：同步英文名（给提示词用）、方向文案、
        # 译文窗标题。直播翻译和手动打字翻译都走同一个选择。
        display = self.app.target_lang_display.get()
        english = TARGET_LANG_MAP.get(display, 'English')
        self.app.target_lang.set(english)
        self.lang_direction.set('中文  →  ' + display)
        title_label = self._pane_titles.get('en')
        if title_label is not None:
            title_label.configure(text=display + '译文')

    def build_voices(self):
        a = self.app
        page = self.pages['voices']
        body = section(page, '我的声音',
                       '用一段自然说话的录音，创建可以重复使用的声音档案。')
        a.voice_choice = tk.StringVar()
        a.voice_combo = ttk.Combobox(body, textvariable=a.voice_choice,
                                     state='readonly', width=45)
        a.voice_combo.pack(fill='x')
        a.voice_combo.bind('<<ComboboxSelected>>', a.select_voice)
        row = tk.Frame(body, bg=BG_APP)
        row.pack(fill='x', pady=(16, 0))
        button(row, '录制我的声音', a.enroll_voice, kind='primary').pack(
            side='left')
        button(row, '试听声音',
               lambda: a.submit('preview', self.preview)).pack(
            side='left', padx=(8, 0))
        button(row, '删除声音', a.delete_voice).pack(
            side='left', padx=(8, 0))
        label(body, '声音样本仅保存在这台电脑，不会发送给文字翻译服务。',
              size=12, color=TERTIARY, bg=BG_APP).pack(anchor='w',
                                                       pady=(16, 0))
        hairline(page)
        body = section(page, '声音偏好')
        a.engine = tk.StringVar(value='自然克隆')
        a.speed = tk.DoubleVar(value=1.05)
        a.sid = tk.IntVar(value=0)
        row = tk.Frame(body, bg=BG_APP)
        row.pack(fill='x', pady=(16, 0))
        label(row, '声音模式', size=12, bg=BG_APP).grid(
            row=0, column=0, sticky='w', pady=8)
        ttk.Combobox(row, textvariable=a.engine,
                     values=['自然克隆', '经典克隆', '轻量标准音色', '标准音色'],
                     state='readonly', width=24).grid(
            row=0, column=1, padx=16, sticky='w')
        label(row, '播放语速', size=12, bg=BG_APP).grid(
            row=1, column=0, sticky='w', pady=8)
        a.speed_box = ttk.Combobox(row, textvariable=a.speed,
                                   values=[.9, 1, 1.05, 1.1, 1.15],
                                   state='disabled', width=10)
        a.speed_box.grid(row=1, column=1, padx=16, sticky='w')
        label(row, '标准声音编号', size=12, bg=BG_APP).grid(
            row=2, column=0, sticky='w', pady=8)
        self.sid_box = ttk.Combobox(row, textvariable=a.sid,
                                    values=list(range(8)), state='disabled',
                                    width=10)
        self.sid_box.grid(row=2, column=1, padx=16, sticky='w')

        def changed(*args):
            a.speed_box.configure(
                state='disabled' if a.engine.get().startswith('自然')
                else 'readonly')
            self.sid_box.configure(
                state='readonly' if a.engine.get() in ('标准音色', '轻量标准音色')
                else 'disabled')

        a.engine.trace_add('write', changed)
        label(body, '自然克隆保留模型的自然语速；标准声音编号仅用于标准音色。',
              size=12, color=TERTIARY, bg=BG_APP).pack(anchor='w',
                                                       pady=(12, 0))

    def build_devices(self):
        a = self.app
        page = self.pages['devices']
        body = section(page, '音频输入与输出',
                       '可选择电脑麦克风、耳机或 Windows 可识别的外接音频设备。')
        label(body, '收音设备', size=12, bg=BG_APP).pack(anchor='w',
                                                        pady=(0, 8))
        # The displayed value is owned by an explicit StringVar: on
        # Windows a readonly combobox can lose its text when its dropdown
        # is dismissed by clicking elsewhere, and FocusOut puts it back.
        a.input_var = tk.StringVar()
        a.input_var.trace_add(
            'write', lambda *args: a.on_device_var_changed('input'))
        a.input = ttk.Combobox(body, state='readonly',
                               textvariable=a.input_var)
        a.input.pack(fill='x')
        a.input.bind('<<ComboboxSelected>>',
                     lambda event: a.note_device('input'))
        a.input.bind('<FocusOut>', lambda event: a.restore_device('input'))
        label(body, '译音输出', size=12, bg=BG_APP).pack(anchor='w',
                                                        pady=(16, 8))
        a.output_var = tk.StringVar()
        a.output_var.trace_add(
            'write', lambda *args: a.on_device_var_changed('output'))
        a.output = ttk.Combobox(body, state='readonly',
                                textvariable=a.output_var)
        a.output.pack(fill='x')
        a.output.bind('<<ComboboxSelected>>',
                      lambda event: a.note_device('output'))
        a.output.bind('<FocusOut>', lambda event: a.restore_device('output'))
        button(body, '刷新设备', a.refresh).pack(anchor='w', pady=(16, 0))
        hairline(page)
        body = section(page, '保持收音清晰')
        label(body, '使用耳机，或用音频线把译音送往其他设备，'
              '避免扬声器的声音再次进入麦克风。',
              size=14, color=SECONDARY, bg=BG_APP,
              wraplength=720, justify='left').pack(anchor='w', pady=(16, 0))

    def build_service(self):
        a = self.app
        page = self.pages['service']
        body = section(page, '连接 AI 服务',
                       '使用兼容 Chat Completions 的接口；地址和模型可自行填写。')
        a.service_name = tk.StringVar(
            value='商汤' if 'sensenova' in a.profile.base_url
            else a.profile.name)
        a.service_url = tk.StringVar(value=a.profile.base_url)
        a.service_model = tk.StringVar(value=a.profile.model)
        a.key = tk.StringVar()
        # Restore the saved "allow calling" choice (ai-service.json);
        # older profiles without the field default to unchecked.
        a.allowed = tk.BooleanVar(
            value=bool(getattr(a.profile, 'allow_usage', False)))
        a.request_limit = tk.StringVar(value='300')
        a.token_field = tk.StringVar(value=a.profile.token_limit_field)
        form = tk.Frame(body, bg=BG_APP)
        form.pack(fill='x')
        form.columnconfigure(1, weight=1)
        for n, (title, var) in enumerate(
                [('服务名称', a.service_name), ('接口地址', a.service_url),
                 ('模型名称', a.service_model), ('API Key', a.key)]):
            label(form, title, size=12, bg=BG_APP).grid(
                row=n, column=0, sticky='w', padx=(0, 16), pady=8)
            entry = ttk.Entry(form, textvariable=var,
                              show='●' if title == 'API Key' else '')
            entry.grid(row=n, column=1, sticky='ew', pady=8)
        label(body, '支持 HTTPS 和本机 HTTP 服务。Key 会保存在本机配置里，'
              '下次打开不用再填。',
              size=12, color=TERTIARY, bg=BG_APP).pack(anchor='w',
                                                       pady=(12, 0))
        row = tk.Frame(body, bg=BG_APP)
        row.pack(fill='x', pady=(16, 0))
        button(row, '保存设置', a.apply_service, kind='primary').pack(
            side='left')
        button(row, '测试连接', a.test_api).pack(side='left', padx=(8, 0))
        a.service_note = tk.StringVar(value='地址、模型和 Key 都会保存在本机。')
        label(body, textvariable=a.service_note, size=12, color=SECONDARY,
              bg=BG_APP, wraplength=720, justify='left').pack(
            anchor='w', pady=(16, 0))
        hairline(page)
        body = section(page, 'AI 翻译开关')
        row = tk.Frame(body, bg=BG_APP)
        row.pack(fill='x', pady=(16, 0))
        tk.Checkbutton(row, text='允许用 AI 翻译', variable=a.allowed,
                       bg=BG_APP, fg=INK, activebackground=BG_APP,
                       font=(FONT, 12), selectcolor=SURFACE,
                       bd=0).pack(side='left')
        label(row, '这次最多翻多少句', size=12, bg=BG_APP).pack(
            side='left', padx=(16, 8))
        ttk.Spinbox(row, from_=1, to=10000, textvariable=a.request_limit,
                    width=7).pack(side='left')
        row = tk.Frame(body, bg=BG_APP)
        row.pack(fill='x', pady=(12, 0))
        label(row, '回答长度的叫法', size=12, bg=BG_APP).pack(
            side='left', padx=(0, 16))
        ttk.Combobox(row, textvariable=a.token_field,
                     values=['max_tokens', 'max_completion_tokens'],
                     state='readonly', width=23).pack(side='left')
        label(body, '翻够上面那个数就自动停，不会多花钱。',
              size=12, color=TERTIARY, bg=BG_APP).pack(anchor='w',
                                                       pady=(12, 0))
        label(body, '长度那项是不同 AI 的叫法不一样，你用 DeepSeek 就选 max_tokens，一般不用动。',
              size=12, color=TERTIARY, bg=BG_APP).pack(anchor='w',
                                                       pady=(4, 0))
        a.api_status = tk.StringVar(value='连接状态：还没测过')
        label(body, textvariable=a.api_status, size=12, color=SECONDARY,
              bg=BG_APP, wraplength=720, justify='left').pack(
            anchor='w', pady=(16, 0))
        a.service_url.trace_add('write', a.service_address_changed)

        hairline(page)
        body = section(page, '翻译提示词',
                       '每次翻译开头那段固定文字；改完不用重启，下一次翻译就用新的。')
        a.prompt_preview = ScrolledText(body, bg=SURFACE, fg=INK,
                                        font=(FONT, 12), relief='flat', bd=0,
                                        highlightthickness=1,
                                        highlightbackground=BORDER,
                                        padx=12, pady=10, wrap='word',
                                        height=6, state='disabled')
        a.prompt_preview.pack(fill='x', pady=(12, 0))
        row = tk.Frame(body, bg=BG_APP)
        row.pack(fill='x', pady=(12, 0))
        button(row, '修改提示词…', self.open_prompt_editor,
               kind='primary').pack(side='left')
        self.refresh_prompt_preview()

    def refresh_prompt_preview(self):
        a = self.app
        widget = getattr(a, 'prompt_preview', None)
        if widget is None:
            return
        widget.configure(state='normal')
        widget.delete('1.0', 'end')
        widget.insert('1.0', a.current_prompt_text())
        widget.configure(state='disabled')

    def open_prompt_editor(self):
        a = self.app
        win = tk.Toplevel(self.root)
        win.title('修改翻译提示词')
        win.geometry('680x600')
        win.transient(self.root)
        win.grab_set()
        label(win, '翻译提示词', size=15, color=INK, bg=BG_APP,
              bold=True).pack(anchor='w', padx=16, pady=(16, 0))
        label(win, '改完下一次翻译就用新的。保存和恢复默认都要输一次一码，'
              '密码在发码网站上发，一个密码只能用一次。',
              size=12, color=TERTIARY, bg=BG_APP, wraplength=640,
              justify='left').pack(anchor='w', padx=16, pady=(8, 0))
        editor = ScrolledText(win, bg=SURFACE, fg=INK, font=(FONT, 12),
                              relief='flat', bd=0, highlightthickness=1,
                              highlightbackground=BORDER, padx=12, pady=10,
                              wrap='word', height=16)
        editor.pack(fill='both', expand=True, padx=16, pady=(12, 0))
        editor.insert('1.0', a.current_prompt_text())
        form = tk.Frame(win, bg=BG_APP)
        form.pack(fill='x', padx=16, pady=(12, 0))
        label(form, '提示词修改密码', size=12, bg=BG_APP).pack(
            side='left', padx=(0, 8))
        code_var = tk.StringVar()
        ttk.Entry(form, textvariable=code_var, show='●',
                  width=32).pack(side='left')
        status_var = tk.StringVar()
        label(win, textvariable=status_var, size=12, color=SECONDARY,
              bg=BG_APP, wraplength=640, justify='left').pack(
            anchor='w', padx=16, pady=(12, 0))
        row = tk.Frame(win, bg=BG_APP)
        row.pack(fill='x', padx=16, pady=(0, 16))

        def run_in_background(work):
            # 联网验证要跑几秒，放后台线程做；线程只往队列里放结果，
            # 界面更新全在主线程里轮询队列做（tkinter 的方法不能在后台线程里调）。
            result_queue = queue.Queue()

            def check_result():
                if not win.winfo_exists():
                    return
                try:
                    message, ok = result_queue.get_nowait()
                except queue.Empty:
                    win.after(100, check_result)
                    return
                status_var.set(message)
                save_btn.configure(state='normal')
                restore_btn.configure(state='normal')
                cancel_btn.configure(state='normal')
                if ok:
                    code_var.set('')
                    self.refresh_prompt_preview()
                    win.after(600, lambda: win.winfo_exists() and win.destroy())

            def run():
                try:
                    result_queue.put((work(), True))
                except Exception as exc:
                    result_queue.put((str(exc), False))

            save_btn.configure(state='disabled')
            restore_btn.configure(state='disabled')
            cancel_btn.configure(state='disabled')
            status_var.set('正在验证密码……')
            threading.Thread(target=run, daemon=True).start()
            win.after(100, check_result)

        def save():
            text = editor.get('1.0', 'end').strip()
            code = code_var.get().strip()
            if not text:
                status_var.set('提示词不能为空。')
                return
            if len(text) > 8000:
                status_var.set('提示词太长了，请控制在 8000 字以内。')
                return
            if not code:
                status_var.set('请输入提示词修改密码。')
                return
            run_in_background(lambda: a.save_custom_prompt(text, code))

        def restore():
            code = code_var.get().strip()
            if not code:
                status_var.set('请输入提示词修改密码。')
                return
            run_in_background(lambda: a.restore_default_prompt(code))

        save_btn = button(row, '验证并保存', save, kind='primary')
        save_btn.pack(side='left')
        restore_btn = button(row, '恢复默认', restore)
        restore_btn.pack(side='left', padx=(8, 0))
        cancel_btn = button(row, '取消', win.destroy)
        cancel_btn.pack(side='left', padx=(8, 0))

    def build_activity(self):
        a = self.app
        page = self.pages['activity']
        row = tk.Frame(page, bg=BG_APP)
        row.pack(fill='x')
        label(row, '运行记录', size=15, color=INK, bg=BG_APP,
              bold=True).pack(side='left')
        button(row, '打开目录',
               lambda: __import__('os').startfile(
                   str(a.session_log.path.parent)),
               small=True).pack(side='right')
        button(row, '导出记录', a.export_log, small=True).pack(
            side='right', padx=(0, 8))
        label(page, '处理阶段、接口反馈和耗时记在进度与反馈；'
              '翻译内容单独记在翻译内容页；不记录 Key 或录音。',
              size=12, color=TERTIARY, bg=BG_APP).pack(anchor='w',
                                                       pady=(8, 16))
        tabs = ttk.Notebook(page)
        tabs.pack(fill='both', expand=True)
        logtab = tk.Frame(tabs, bg=SURFACE)
        transttab = tk.Frame(tabs, bg=SURFACE)
        debug = tk.Frame(tabs, bg=SURFACE)
        tabs.add(logtab, text='进度与反馈')
        tabs.add(transttab, text='翻译内容')
        tabs.add(debug, text='文字与单句工具')
        log_shell = tk.Frame(logtab, bg=SURFACE,
                             highlightbackground=BORDER, highlightthickness=1)
        log_shell.pack(fill='both', expand=True)
        a.log = ScrolledText(log_shell, bg=SURFACE, fg=INK,
                             insertbackground=ACCENT, font=(MONO, 12),
                             relief='flat', bd=0, highlightthickness=0,
                             padx=16, pady=12, wrap='word', state='disabled',
                             height=16)
        a.log.pack(fill='both', expand=True)
        trans_shell = tk.Frame(transttab, bg=SURFACE,
                               highlightbackground=BORDER,
                               highlightthickness=1)
        trans_shell.pack(fill='both', expand=True)
        a.translation_log = ScrolledText(trans_shell, bg=SURFACE, fg=INK,
                                         insertbackground=ACCENT,
                                         font=(MONO, 12),
                                         relief='flat', bd=0,
                                         highlightthickness=0,
                                         padx=16, pady=12, wrap='word',
                                         state='disabled', height=16)
        a.translation_log.pack(fill='both', expand=True)
        label(debug, '使用实时翻译页的原文或译文进行单独测试。', size=14,
              color=SECONDARY).pack(anchor='w', padx=16, pady=(16, 0))
        a.record_button = button(debug, '录制一段语音', a.record,
                                 kind='primary')
        a.record_button.pack(anchor='w', padx=16, pady=(16, 0))
        button(debug, '翻译原文并播放',
               lambda: a.submit('translate', a.zh.get('1.0', 'end').strip())
               ).pack(anchor='w', padx=16, pady=(8, 0))
        button(debug, '朗读当前译文',
               lambda: a.submit('preview', a.en.get('1.0', 'end').strip())
               ).pack(anchor='w', padx=16, pady=(8, 0))

    def update_voice(self, voice):
        self.voice_summary.set(
            '我的声音 · ' + voice['name'] if voice else '先创建自己的声音')

    def _set_pane(self, key, word, color):
        dot, state = (self.zh_dot, self.zh_state) if key == 'zh' \
            else (self.en_dot, self.en_state)
        dot.configure(fg=color)
        state.set(word)

    def stage(self, event, row):
        names = {'startup': '就绪', 'api_send': '正在翻译',
                 'api_wait': '等待 AI 响应', 'api_success': 'AI 已响应',
                 'api_error': 'AI 连接异常', 'api_timeout': 'AI 响应超时',
                 'asr_wait': '正在识别', 'asr_done': '识别完成',
                 'tts_begin': '正在生成声音', 'tts_wait': '正在生成声音',
                 'stream_buffering': '准备播放', 'first_audio': '正在播放',
                 'play_begin': '正在播放', 'play_done': '等待下一段',
                 'model_wait': '准备声音与识别', 'fatal': '已停止',
                 'stopped': '已停止'}
        if event in names:
            self.stage_title.set(names[event])
        if event in ('api_error', 'api_timeout', 'fatal'):
            self.stage_dot.configure(fg=DANGER)
            self.stage_title_label.configure(fg=DANGER)
        elif event in ('asr_wait', 'api_wait', 'api_send', 'tts_begin',
                       'tts_wait', 'stream_buffering', 'first_audio',
                       'play_begin', 'model_wait'):
            self.stage_dot.configure(fg=SUCCESS)
            self.stage_title_label.configure(fg=SECONDARY)
        else:
            self.stage_dot.configure(fg=TERTIARY)
            self.stage_title_label.configure(fg=SECONDARY)
        if event == 'asr_wait':
            self._set_pane('zh', '识别中', SUCCESS)
        elif event == 'asr_done':
            self._set_pane('zh', '已识别', TERTIARY)
        elif event == 'api_wait':
            self._set_pane('en', '翻译中', ACCENT)
        elif event == 'api_success':
            self._set_pane('en', '已翻译', TERTIARY)
        elif event in ('tts_begin', 'tts_wait'):
            self._set_pane('en', '生成声音', ACCENT)
        elif event == 'stream_buffering':
            self._set_pane('en', '准备播放', ACCENT)
        elif event in ('first_audio', 'play_begin'):
            self._set_pane('en', '播放中', SUCCESS)
        elif event == 'play_done':
            self._set_pane('en', '待翻译', TERTIARY)
        elif event in ('api_error', 'api_timeout'):
            self._set_pane('en', '连接异常', DANGER)
        elif event == 'fatal':
            self._set_pane('zh', '已停止', DANGER)
            self._set_pane('en', '已停止', DANGER)
        elif event in ('startup', 'stopped'):
            self._set_pane('zh', '待收音', TERTIARY)
            self._set_pane('en', '待翻译', TERTIARY)
        if event == 'api_wait':
            self.service_summary.set(
                'AI 等待 ' + str(round(row.get('elapsed_s', 0), 1)) + 's')
        elif event == 'api_success':
            self.service_summary.set('AI 已连接')
        elif event in ('api_error', 'api_timeout'):
            self.service_summary.set('AI 连接异常')
