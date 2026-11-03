"""Small Windows WinMM audio probe. Standard library only; no models or network.

Each run enumerates device IDs again. No system default or registry is changed.
This is diagnostic capture/playback, not a streaming speech engine.
"""
import ctypes as C
import math
import os
import struct
import time
import queue

U16=C.c_uint16
U32=C.c_uint32
UPTR=C.c_size_t


class WaveFormat(C.Structure):
    _pack_=1
    _fields_=[('wFormatTag',U16),('nChannels',U16),('nSamplesPerSec',U32),
              ('nAvgBytesPerSec',U32),('nBlockAlign',U16),('wBitsPerSample',U16),('cbSize',U16)]


class WaveHeader(C.Structure):
    _fields_=[('lpData',C.c_void_p),('dwBufferLength',U32),('dwBytesRecorded',U32),
              ('dwUser',UPTR),('dwFlags',U32),('dwLoops',U32),
              ('lpNext',C.c_void_p),('reserved',UPTR)]


class InputCaps(C.Structure):
    _fields_=[('wMid',U16),('wPid',U16),('vDriverVersion',U32),
              ('szPname',U16*32),('dwFormats',U32),('wChannels',U16),('wReserved1',U16)]


class OutputCaps(C.Structure):
    _fields_=InputCaps._fields_+[('dwSupport',U32)]


class AudioError(RuntimeError):pass


# Keep driver-owned memory alive if a device fails to release a queued buffer.
# This diagnostic process then stops; the OS reclaims its handles on exit.
PENDING_DRIVER_BUFFERS=[]


def pcm_format(rate=16000):
    return WaveFormat(1,1,rate,rate*2,2,16,0)


def level_metrics(pcm,rate=16000):
    pcm=pcm[:len(pcm)//2*2]
    samples=[x[0] for x in struct.iter_unpack('<h',pcm)]
    if not samples:
        return {'samples':0,'duration_s':0,'peak_dbfs':None,'rms_dbfs':None,
                'clipped_fraction':0,'contains_signal':False}
    peak=max(abs(x) for x in samples)/32768
    rms=math.sqrt(sum(x*x for x in samples)/len(samples))/32768
    return {'samples':len(samples),'duration_s':len(samples)/rate,
            'peak_dbfs':round(20*math.log10(max(peak,1e-12)),2),
            'rms_dbfs':round(20*math.log10(max(rms,1e-12)),2),
            'clipped_fraction':sum(abs(x)>=32760 for x in samples)/len(samples),
            'contains_signal':rms>0.001}


def tone_pcm(rate=48000,seconds=.25):
    n=int(rate*seconds);fade=max(1,int(rate*.01))
    return b''.join(struct.pack('<h',int(32767*.06*math.sin(2*math.pi*440*i/rate)*
        min(1,i/fade,(n-1-i)/fade))) for i in range(n))


class NativeAudio:
    def __init__(self,api=None):
        if api is None:
            if os.name!='nt':raise AudioError('音频检查需要 Windows 10/11；当前环境没有调用录音设备。')
            self.api=C.WinDLL('winmm',use_last_error=True)
            self._signatures()
        else:self.api=api  # offline tests only

    def _signatures(self):
        a=self.api
        for prefix,caps in [('waveIn',InputCaps),('waveOut',OutputCaps)]:
            getattr(a,prefix+'GetNumDevs').restype=U32
            f=getattr(a,prefix+'GetDevCapsW');f.argtypes=[UPTR,C.POINTER(caps),U32];f.restype=U32
            f=getattr(a,prefix+'Open');f.argtypes=[C.POINTER(C.c_void_p),U32,C.POINTER(WaveFormat),UPTR,UPTR,U32];f.restype=U32
            for suffix in ['PrepareHeader','UnprepareHeader']:
                f=getattr(a,prefix+suffix);f.argtypes=[C.c_void_p,C.POINTER(WaveHeader),U32];f.restype=U32
            for suffix in ['Reset','Close']:
                f=getattr(a,prefix+suffix);f.argtypes=[C.c_void_p];f.restype=U32
            f=getattr(a,prefix+'GetErrorTextW');f.argtypes=[U32,C.c_wchar_p,U32];f.restype=U32
        for suffix in ['Start','Stop']:
            f=getattr(a,'waveIn'+suffix);f.argtypes=[C.c_void_p];f.restype=U32
        for name in ['waveInAddBuffer','waveOutWrite']:
            f=getattr(a,name);f.argtypes=[C.c_void_p,C.POINTER(WaveHeader),U32];f.restype=U32

    def _check(self,code,operation,output=False):
        if not code:return
        message=C.create_unicode_buffer(256)
        prefix='waveOut' if output else 'waveIn'
        try:getattr(self.api,prefix+'GetErrorTextW')(code,message,256)
        except Exception:pass
        raise AudioError(f'{operation}失败（Windows 音频码 {code}）：{message.value or "请检查设备、麦克风权限、占用或格式支持。"}')

    def devices(self,output=False):
        prefix='waveOut' if output else 'waveIn'
        capstype=OutputCaps if output else InputCaps
        rows=[]
        for i in range(getattr(self.api,prefix+'GetNumDevs')()):
            caps=capstype()
            code=getattr(self.api,prefix+'GetDevCapsW')(i,C.byref(caps),C.sizeof(caps))
            if code:
                rows.append({'id':i,'available':False,'error_code':int(code)});continue
            raw=b''.join(int(x).to_bytes(2,'little') for x in caps.szPname)
            name=raw.decode('utf-16le',errors='replace').split('\x00',1)[0]
            suspect=any(x in name.lower() for x in ['virtual','stereo mix','立体声混音','todesk','gameviewer','cable','loopback'])
            rows.append({'id':i,'available':True,'name':name,'channels':int(caps.wChannels),
                         'possibly_virtual_or_loopback':suspect})
        return rows

    def _cleanup(self,prefix,handle,header,prepared):
        warnings=[]
        if prefix=='waveIn':
            code=self.api.waveInStop(handle)
            if code:warnings.append({'operation':'waveInStop','code':int(code)})
        code=getattr(self.api,prefix+'Reset')(handle)
        if code:warnings.append({'operation':prefix+'Reset','code':int(code)})
        if prepared:
            code=getattr(self.api,prefix+'UnprepareHeader')(handle,C.byref(header),C.sizeof(header))
            if code:warnings.append({'operation':prefix+'UnprepareHeader','code':int(code)})
        code=getattr(self.api,prefix+'Close')(handle)
        if code:warnings.append({'operation':prefix+'Close','code':int(code)})
        return warnings

    def record(self,device_id,seconds=10,rate=16000,expected_name=None):
        if not 1<=seconds<=20:raise ValueError('诊断录音时长必须在 1–20 秒。')
        current={x['id']:x for x in self.devices() if x['available']}
        if device_id not in current:raise AudioError('该录音编号当前不可用，请重新列出设备。')
        if expected_name is not None and current[device_id]['name']!=expected_name:
            raise AudioError('录音设备列表已变化，请重新选择；没有自动切换设备。')
        fmt=pcm_format(rate);handle=C.c_void_p()
        buf=C.create_string_buffer(int(rate*seconds)*2)
        header=WaveHeader(lpData=C.addressof(buf),dwBufferLength=C.sizeof(buf))
        self._check(self.api.waveInOpen(C.byref(handle),device_id,C.byref(fmt),0,0,0),'打开麦克风')
        prepared=False;timed_out=False
        try:
            self._check(self.api.waveInPrepareHeader(handle,C.byref(header),C.sizeof(header)),'准备录音缓冲')
            prepared=True
            self._check(self.api.waveInAddBuffer(handle,C.byref(header),C.sizeof(header)),'加入录音缓冲')
            self._check(self.api.waveInStart(handle),'启动录音')
            deadline=time.monotonic()+seconds+2
            while not header.dwFlags&1:
                if time.monotonic()>=deadline:
                    timed_out=True;break
                time.sleep(.02)
        finally:
            warnings=self._cleanup('waveIn',handle,header,prepared)
            if warnings:PENDING_DRIVER_BUFFERS.append((self.api,handle,header,buf))
        count=min(int(header.dwBytesRecorded),C.sizeof(buf))//2*2
        pcm=buf.raw[:count]
        return pcm,{'format':'PCM_S16LE','sample_rate':rate,'channels':1,
                    **level_metrics(pcm,rate),'requested_duration_s':seconds,
                    'timed_out':timed_out,'cleanup_warnings':warnings}

    def play_tone(self,device_id,expected_name=None):
        current={x['id']:x for x in self.devices(output=True) if x['available']}
        if device_id not in current:raise AudioError('该播放编号当前不可用，请重新列出设备。')
        if expected_name is not None and current[device_id]['name']!=expected_name:
            raise AudioError('播放设备列表已变化，请重新选择；没有自动切换设备。')
        rate=48000;pcm=tone_pcm(rate);fmt=pcm_format(rate);handle=C.c_void_p()
        buf=C.create_string_buffer(pcm);header=WaveHeader(lpData=C.addressof(buf),dwBufferLength=len(pcm))
        self._check(self.api.waveOutOpen(C.byref(handle),device_id,C.byref(fmt),0,0,0),'打开播放设备',True)
        prepared=False;timed_out=False
        try:
            self._check(self.api.waveOutPrepareHeader(handle,C.byref(header),C.sizeof(header)),'准备播放缓冲',True)
            prepared=True
            self._check(self.api.waveOutWrite(handle,C.byref(header),C.sizeof(header)),'播放短音',True)
            deadline=time.monotonic()+3
            while not header.dwFlags&1:
                if time.monotonic()>=deadline:
                    timed_out=True;break
                time.sleep(.02)
        finally:
            warnings=self._cleanup('waveOut',handle,header,prepared)
            if warnings:PENDING_DRIVER_BUFFERS.append((self.api,handle,header,buf))
        if timed_out:raise AudioError('短音播放超时，已停止并释放设备。')
        return {'submitted_to_device':True,'audibility_requires_user_confirmation':True,
                'duration_s':.25,'peak_amplitude':.06,'cleanup_warnings':warnings}

    def capture_chunks(self,device_id,stop,expected_name=None,rate=16000):
        """Yield 100 ms PCM blocks, with 800 ms of queued native capture buffers."""
        current={x['id']:x for x in self.devices() if x['available']}
        if device_id not in current or (expected_name is not None and current[device_id]['name']!=expected_name):
            raise AudioError('录音设备已变化，请重新选择。')
        fmt=pcm_format(rate);handle=C.c_void_p();buffers=[C.create_string_buffer(rate//10*2) for _ in range(8)]
        headers=[WaveHeader(lpData=C.addressof(b),dwBufferLength=C.sizeof(b)) for b in buffers]
        prepared=[]
        self._check(self.api.waveInOpen(C.byref(handle),device_id,C.byref(fmt),0,0,0),'打开连续录音')
        try:
            for h in headers:
                self._check(self.api.waveInPrepareHeader(handle,C.byref(h),C.sizeof(h)),'准备连续录音')
                prepared.append(h)
                self._check(self.api.waveInAddBuffer(handle,C.byref(h),C.sizeof(h)),'加入连续录音')
            self._check(self.api.waveInStart(handle),'启动连续录音')
            i=0;last=time.monotonic()
            while not stop.is_set():
                h=headers[i]
                if h.dwFlags&1:
                    if all(x.dwFlags&1 for x in headers):raise AudioError('全部录音缓冲已满，可能丢音，已停止而不继续翻译。')
                    count=min(int(h.dwBytesRecorded),h.dwBufferLength)//2*2
                    data=buffers[i].raw[:count]
                    h.dwBytesRecorded=0
                    self._check(self.api.waveInAddBuffer(handle,C.byref(h),C.sizeof(h)),'重新加入连续录音')
                    i=(i+1)%len(headers);last=time.monotonic()
                    if data:yield data
                elif time.monotonic()-last>3:raise AudioError('连续录音三秒未收到数据，已停止。')
                else:stop.wait(.005)
        finally:
            warnings=[]
            for op in ('waveInStop','waveInReset'):
                code=getattr(self.api,op)(handle)
                if code:warnings.append({'operation':op,'code':int(code)})
            for h in prepared:
                code=self.api.waveInUnprepareHeader(handle,C.byref(h),C.sizeof(h))
                if code:warnings.append({'operation':'waveInUnprepareHeader','code':int(code)})
            code=self.api.waveInClose(handle)
            if code:warnings.append({'operation':'waveInClose','code':int(code)})
            if warnings:
                PENDING_DRIVER_BUFFERS.append((self.api,handle,headers,buffers))
                raise AudioError('连续录音设备未正常释放；请结束本次程序后检查设备。')

    def play_pcm(self,device_id,pcm,rate,stop,expected_name=None):
        current={x['id']:x for x in self.devices(output=True) if x['available']}
        if device_id not in current or (expected_name is not None and current[device_id]['name']!=expected_name):
            raise AudioError('播放设备已变化，请重新选择。')
        if rate not in (16000,22050,24000,44100,48000) or not pcm or len(pcm)%2 or len(pcm)>rate*2*30:
            raise AudioError('合成音频为空、格式错误或超过 30 秒，未播放。')
        if stop.is_set():return {'cancelled':True}
        fmt=pcm_format(rate);handle=C.c_void_p();buf=C.create_string_buffer(pcm)
        h=WaveHeader(lpData=C.addressof(buf),dwBufferLength=len(pcm));prepared=False
        self._check(self.api.waveOutOpen(C.byref(handle),device_id,C.byref(fmt),0,0,0),'打开译音输出',True)
        try:
            self._check(self.api.waveOutPrepareHeader(handle,C.byref(h),C.sizeof(h)),'准备译音输出',True);prepared=True
            if stop.is_set():return {'cancelled':True}
            self._check(self.api.waveOutWrite(handle,C.byref(h),C.sizeof(h)),'提交译音输出',True)
            submitted=time.monotonic();deadline=submitted+len(pcm)/(rate*2)+3
            while not h.dwFlags&1:
                if stop.is_set():return {'cancelled':True,'submitted_monotonic':submitted}
                if time.monotonic()>deadline:raise AudioError('译音播放超时，已停止。')
                stop.wait(.01)
            return {'cancelled':False,'submitted_monotonic':submitted,'device_done_monotonic':time.monotonic(),
                    'measurement':'Windows buffer submission/completion, not first audible speech at viewer device'}
        finally:
            warnings=self._cleanup('waveOut',handle,h,prepared)
            if warnings:
                PENDING_DRIVER_BUFFERS.append((self.api,handle,h,buf))
                raise AudioError('播放设备未正常释放，请结束本次程序。')

    def play_stream(self,device_id,chunks,rate,stop,expected_name=None,on_started=None):
        """Queue generated PCM into one WinMM device, retaining each buffer until completion."""
        if stop.is_set():return {'cancelled':True}
        current={x['id']:x for x in self.devices(output=True) if x['available']}
        if device_id not in current or (expected_name is not None and current[device_id]['name']!=expected_name):
            raise AudioError('播放设备已变化，请重新选择。')
        if rate not in (16000,22050,24000,44100,48000):raise AudioError('流式音频采样率无效。')
        handle=C.c_void_p();fmt=pcm_format(rate);pending=[];initial=[];initial_bytes=0
        submitted=None;received=0;finished=False;started=False;last_data=time.monotonic();expected_done=last_data;underruns=0;in_gap=False;warnings=[]
        self._check(self.api.waveOutOpen(C.byref(handle),device_id,C.byref(fmt),0,0,0),'打开流式译音输出',True)
        def write(data):
            nonlocal submitted,started,in_gap,expected_done
            buffer=C.create_string_buffer(data);header=WaveHeader(lpData=C.addressof(buffer),dwBufferLength=len(data))
            self._check(self.api.waveOutPrepareHeader(handle,C.byref(header),C.sizeof(header)),'准备流式译音',True)
            expected_done=max(expected_done,time.monotonic())+len(data)/(rate*2)
            item=(header,buffer,expected_done+3);pending.append(item)
            self._check(self.api.waveOutWrite(handle,C.byref(header),C.sizeof(header)),'提交流式译音',True)
            if submitted is None:
                submitted=time.monotonic()
                if on_started:on_started(submitted)
            started=True;in_gap=False
        try:
            while not stop.is_set():
                for item in list(pending):
                    header,buffer,deadline=item
                    if header.dwFlags&1:
                        self._check(self.api.waveOutUnprepareHeader(handle,C.byref(header),C.sizeof(header)),'释放流式译音缓冲',True)
                        pending.remove(item)
                    elif time.monotonic()>deadline:raise AudioError('流式播放缓冲超时，已停止。')
                if finished and not pending and not initial:break
                if len(pending)<3 and not finished:
                    try:data=chunks.get(timeout=.02)
                    except queue.Empty:
                        if time.monotonic()-last_data>15:raise AudioError('流式音色长时间没有返回音频，已停止。')
                        if started and not pending and not in_gap:underruns+=1;in_gap=True
                        continue
                    if data is None:
                        finished=True
                        if initial:write(b''.join(initial))
                        initial=[]
                        continue
                    if not isinstance(data,bytes) or not data or len(data)%2 or len(data)>rate*2*5:
                        raise AudioError('流式音频数据无效，已停止。')
                    received+=len(data);last_data=time.monotonic()
                    if received>rate*2*30:raise AudioError('单段流式音频超过 30 秒，已停止。')
                    if not started:
                        initial.append(data);initial_bytes+=len(data)
                        if initial_bytes>=int(rate*2*.8):
                            write(b''.join(initial))
                            initial=[]
                    else:write(data)
                else:stop.wait(.005)
            return {'cancelled':stop.is_set(),'submitted_monotonic':submitted or time.monotonic(),
                    'device_done_monotonic':time.monotonic(),'stream_underruns':underruns,'audio_duration_s':received/(rate*2)}
        finally:
            code=self.api.waveOutReset(handle)
            if code:warnings.append(int(code))
            for header,buffer,deadline in pending:
                code=self.api.waveOutUnprepareHeader(handle,C.byref(header),C.sizeof(header))
                if code:warnings.append(int(code))
            code=self.api.waveOutClose(handle)
            if code:warnings.append(int(code))
            if warnings:
                PENDING_DRIVER_BUFFERS.append((self.api,handle,pending))
                raise AudioError('流式播放设备未正常释放，请退出程序后检查。')
