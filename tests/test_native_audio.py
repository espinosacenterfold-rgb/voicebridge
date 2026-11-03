import ctypes as C
import os
from pathlib import Path
import struct
import sys
from unittest.mock import patch

import pytest

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from native_audio import (AudioError,InputCaps,OutputCaps,WaveFormat,WaveHeader,
                          NativeAudio,level_metrics,pcm_format,tone_pcm)


class FakeAudio:
    def __init__(self,fail=None,pcm=None,hang=False):
        self.fail=fail or {};self.calls=[];self.input_header=None;self.output_header=None
        self.pcm=pcm if pcm is not None else struct.pack('<hhhh',1000,-1000,2000,-2000)
        self.hang=hang
    def result(self,name):self.calls.append(name);return self.fail.get(name,0)
    def waveInGetNumDevs(self):return 1
    def waveOutGetNumDevs(self):return 1
    def caps(self,pointer,name):
        c=pointer._obj
        raw=name.encode('utf-16le')
        for i in range(len(raw)//2):c.szPname[i]=int.from_bytes(raw[i*2:i*2+2],'little')
        c.wChannels=1
        return 0
    def waveInGetDevCapsW(self,i,p,size):return self.caps(p,'物理麦克风 TEST')
    def waveOutGetDevCapsW(self,i,p,size):return self.caps(p,'TEST Output')
    def waveInGetErrorTextW(self,code,b,size):b.value='SIMULATED';return 0
    waveOutGetErrorTextW=waveInGetErrorTextW
    def opened(self,name,p):
        p._obj.value=1234
        return self.result(name)
    def waveInOpen(self,p,*args):return self.opened('waveInOpen',p)
    def waveOutOpen(self,p,*args):return self.opened('waveOutOpen',p)
    def waveInPrepareHeader(self,h,p,size):
        self.input_header=p._obj;return self.result('waveInPrepareHeader')
    def waveOutPrepareHeader(self,h,p,size):
        self.output_header=p._obj;return self.result('waveOutPrepareHeader')
    def waveInAddBuffer(self,*args):return self.result('waveInAddBuffer')
    def waveInStart(self,h):
        code=self.result('waveInStart')
        if code==0:
            hdr=self.input_header
            n=min(len(self.pcm),hdr.dwBufferLength)
            C.memmove(hdr.lpData,self.pcm,n);hdr.dwBytesRecorded=n
            if not self.hang:hdr.dwFlags|=1
        return code
    def waveOutWrite(self,*args):
        code=self.result('waveOutWrite')
        if code==0 and not self.hang:self.output_header.dwFlags|=1
        return code
    def waveInStop(self,*args):return self.result('waveInStop')
    def waveInReset(self,*args):return self.result('waveInReset')
    def waveOutReset(self,*args):return self.result('waveOutReset')
    def waveInUnprepareHeader(self,*args):return self.result('waveInUnprepareHeader')
    def waveOutUnprepareHeader(self,*args):return self.result('waveOutUnprepareHeader')
    def waveInClose(self,*args):return self.result('waveInClose')
    def waveOutClose(self,*args):return self.result('waveOutClose')


def test_windows_fixed_width_structures_even_on_nonwindows_test_host():
    assert C.sizeof(WaveFormat)==18
    assert C.sizeof(InputCaps)==80
    assert C.sizeof(OutputCaps)==84
    if C.sizeof(C.c_void_p)==8:assert C.sizeof(WaveHeader)==48
    f=pcm_format(16000)
    assert (f.nChannels,f.wBitsPerSample,f.nAvgBytesPerSec)==(1,16,32000)


def test_names_are_decoded_as_windows_utf16():
    a=NativeAudio(FakeAudio())
    assert a.devices()[0]['name']=='物理麦克风 TEST'


def test_mock_capture_returns_pcm_and_releases_device():
    api=FakeAudio();a=NativeAudio(api)
    pcm,info=a.record(0,seconds=1)
    assert pcm==api.pcm
    assert info['contains_signal'] is True
    assert info['sample_rate']==16000
    assert api.calls[-4:]==['waveInStop','waveInReset','waveInUnprepareHeader','waveInClose']


@pytest.mark.parametrize('operation',['waveInPrepareHeader','waveInAddBuffer','waveInStart'])
def test_capture_setup_failure_still_resets_and_closes(operation):
    api=FakeAudio(fail={operation:7})
    with pytest.raises(AudioError):NativeAudio(api).record(0,seconds=1)
    assert 'waveInReset' in api.calls and 'waveInClose' in api.calls


def test_capture_timeout_is_bounded_and_releases_device():
    api=FakeAudio(hang=True)
    with patch('native_audio.time.monotonic',side_effect=[0,99]):
        pcm,metrics=NativeAudio(api).record(0,seconds=1)
    assert metrics['timed_out'] is True
    assert 'waveInReset' in api.calls and 'waveInClose' in api.calls


def test_keyboard_cancel_releases_device():
    api=FakeAudio(hang=True)
    with patch('native_audio.time.sleep',side_effect=KeyboardInterrupt):
        with pytest.raises(KeyboardInterrupt):NativeAudio(api).record(0,seconds=1)
    assert 'waveInReset' in api.calls and 'waveInClose' in api.calls


def test_silence_does_not_count_as_signal():
    assert level_metrics(b'\0'*3200)['contains_signal'] is False
    assert level_metrics(b'')['duration_s']==0


def test_clipping_metric_handles_negative_full_scale_without_integer_overflow():
    d=level_metrics(struct.pack('<hhh',-32768,32767,0))
    assert d['clipped_fraction']==pytest.approx(2/3)


def test_short_tone_is_faded_and_low_amplitude():
    b=tone_pcm();values=[x[0] for x in struct.iter_unpack('<h',b)]
    assert len(values)==12000
    assert values[0]==0 and values[-1]==0
    assert max(abs(x) for x in values)<2000


def test_playback_timeout_stops_output_and_closes_handle():
    api=FakeAudio(hang=True)
    with patch('native_audio.time.monotonic',side_effect=[0,99]):
        with pytest.raises(AudioError,match='超时'):NativeAudio(api).play_tone(0)
    assert api.calls[-3:]==['waveOutReset','waveOutUnprepareHeader','waveOutClose']


def test_successful_submission_is_not_claimed_as_audibility():
    r=NativeAudio(FakeAudio()).play_tone(0)
    assert r['submitted_to_device'] is True
    assert r['audibility_requires_user_confirmation'] is True


def test_unknown_device_not_replaced_with_default():
    api=FakeAudio()
    with pytest.raises(AudioError):NativeAudio(api).record(99)
    assert 'waveInOpen' not in api.calls


def test_audio_launcher_does_not_read_key_or_invoke_api_when_profile_broken():
    import sensenova_start
    with patch.object(sensenova_start,'load_profile',side_effect=ValueError('bad config')), \
         patch('builtins.input',return_value='4'), \
         patch.object(sensenova_start.getpass,'getpass',side_effect=AssertionError('Key requested')), \
         patch.object(sensenova_start.subprocess,'run') as run:
        run.return_value.returncode=0
        sensenova_start.main()
        assert 'audio_probe.py' in str(run.call_args)
