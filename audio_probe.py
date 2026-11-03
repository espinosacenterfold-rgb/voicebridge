"""User-controlled Windows audio diagnostic. No API calls or uploads."""
import datetime as dt
import json
from pathlib import Path
import uuid
import wave

from native_audio import NativeAudio, AudioError
from portable_support import result_directory

ROOT=Path(__file__).resolve().parent


def choose(rows,label):
    print(label)
    for d in rows:
        if not d['available']:
            print(d['id'],'不可用，错误码',d['error_code']);continue
        note=' [可能是虚拟/回录设备，请核对]' if d['possibly_virtual_or_loopback'] else ''
        print(f"{d['id']}: {d['name']}{note}")
    value=input('输入设备编号；直接回车跳过：').strip()
    if not value:return None
    if not value.isdigit() or int(value) not in [x['id'] for x in rows if x['available']]:
        raise AudioError('无效设备编号，没有选择其他设备代替。')
    return int(value)


def main():
    print('本机音频检查：不连接 TikTok、不访问模型、不读取 API Key。')
    api=NativeAudio()
    inputs=api.devices();outputs=api.devices(output=True)
    folder=result_directory(ROOT)
    stamp=dt.datetime.now(dt.timezone(dt.timedelta(hours=8))).strftime('%Y%m%d-%H%M%S')+'-'+uuid.uuid4().hex[:6]
    report={'version':'0.3.0-audio-probe','api_calls':0,'input_devices':inputs,
            'output_devices':outputs,'recorded':False,'speaker_test':None,
            'asr_tested':False,'tts_tested':False,'iphone_tested':False,'errors':[]}
    try:
        device=choose(inputs,'录音设备（请选择实际使用的物理麦克风）：')
        if device is not None:
            print('将录下 10 秒本人测试讲话，保存为本机 WAV；不会自动上传或播放。')
            print('示例：大家好，欢迎来到直播间。一件二十九令吉九十仙，两件五十五令吉，运费另算。')
            if input('准备好后输入 REC 开始；其他输入取消录音：').strip().upper()=='REC':
                print('开始录音，请讲话……')
                selected_name=next(x['name'] for x in inputs if x['id']==device)
                pcm,metrics=api.record(device,seconds=10,expected_name=selected_name)
                report['recording_metrics']=metrics;report['selected_input']=device
                if pcm:
                    wav=folder/('mic-check-'+stamp+'.wav')
                    with wave.open(str(wav),'wb') as f:
                        f.setnchannels(1);f.setsampwidth(2);f.setframerate(16000);f.writeframes(pcm)
                    report['recorded']=True;report['wav_file']=wav.name
                    print('录音文件：',wav)
                print('录音指标：',json.dumps(metrics,ensure_ascii=False))
                if metrics['timed_out']:
                    raise AudioError('录音缓冲没有按时完成，已停止；请查看实际时长，不能视为完整录音。')
                if metrics['cleanup_warnings']:
                    raise AudioError('设备释放返回错误，已停止本次检查；请保留诊断中的 cleanup_warnings。')
                if not metrics['contains_signal']:
                    print('没有检测到明显输入信号，请检查麦克风、隐私权限或设备选择；不能据此认定语音可用。')
        print('可选输出检查：先确认未开播、耳机音量合适；本步骤只播放一次低幅度短音。')
        output=choose(outputs,'播放设备：')
        if output is not None and input('确认播放 0.25 秒短音请输入 PLAY；其他输入跳过：').strip().upper()=='PLAY':
            selected_name=next(x['name'] for x in outputs if x['id']==output)
            report['speaker_test']=api.play_tone(output,expected_name=selected_name)
            report['selected_output']=output
            if report['speaker_test']['cleanup_warnings']:
                raise AudioError('播放设备释放返回错误，已停止；请保留 cleanup_warnings。')
            answer=input('是否确实听到了短音？输入 YES 或 NO：').strip().upper()
            report['speaker_test']['user_heard']=True if answer=='YES' else False if answer=='NO' else None
    except (AudioError,OSError,ValueError) as exc:
        report['errors'].append(str(exc));print('检查停止：',str(exc))
    except KeyboardInterrupt:
        report['errors'].append('User cancelled');print('已取消，设备已请求释放。')
    finally:
        path=folder/('audio-check-'+stamp+'.json')
        path.write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
        print('音频诊断：',path)
    if report['errors']:raise SystemExit(1)


if __name__=='__main__':main()
