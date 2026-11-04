"""Stage/finalize Windows speech test bundle, preserving older distributions."""
import argparse
import hashlib
import json
from pathlib import Path
import shutil
import struct
import zipfile

ROOT=Path(__file__).resolve().parent
TARGET=ROOT/'portable-build/stage-speech/TkTranslator-speech-test'
APP=['portable_bootstrap.py','portable_doctor.py','portable_support.py','text_gateway.py',
     'comment_panel.py','gateway_bench.py','sensenova_start.py','native_audio.py','audio_probe.py',
     'speech_app.py','speech_core.py','speech_engine.py','speech_http.py','speech_process.py',
     'diagnostics.py','voice_profiles.py','voice_setup.py','natural_voice.py','pooled_gateway.py','desktop_ui.py','service_settings.py','license.py','updater.py',
     'assets/voicebridge.ico','assets/voicebridge.png','assets/voicebridge.svg','assets/voicebridge-wordmark.svg',
     'samples.json','translation_prompt.txt','profiles/sensenova.json','profiles/other-provider.example.json',
     'LICENSE-research-tools.txt','语音测试版使用说明.md','第三方与模型说明.md']


def stage():
    if TARGET.exists():raise SystemExit('Stage exists; preserve it before creating a new stage.')
    TARGET.mkdir(parents=True)
    runtime=ROOT/'portable-build/extracted/python'
    def ignore(folder,names):
        return [n for n in names if n=='__pycache__' or n.endswith(('.pdb','.pyc','.lib')) or (Path(folder)==runtime and n in ('include','libs'))]
    shutil.copytree(runtime,TARGET/'runtime',ignore=ignore)
    wheels=json.loads((ROOT/'evidence/voice-wheel-verification.json').read_text())
    for row in wheels:
        wheel=ROOT/'portable-build/voice-wheels'/row['wheel']
        assert hashlib.sha256(wheel.read_bytes()).hexdigest()==row['sha256']
        with zipfile.ZipFile(wheel) as z:
            for n in z.namelist():
                # The app imports the library, not the wheel's duplicated CLI DLLs/scripts.
                if n.endswith('/') or '.data/' in n:continue
                path=Path(n)
                assert not path.is_absolute() and '..' not in path.parts
                target=TARGET/'runtime/Lib/site-packages'/path
                target.parent.mkdir(parents=True,exist_ok=True);target.write_bytes(z.read(n))
    for name in APP:
        target=TARGET/name;target.parent.mkdir(parents=True,exist_ok=True);shutil.copyfile(ROOT/name,target)
    shutil.copytree(ROOT/'models/voice-integration',TARGET/'models')
    license_dir=TARGET/'licenses';license_dir.mkdir()
    for source,name in [(ROOT/'evidence/sherpa-onnx-LICENSE.txt','sherpa-onnx-Apache-2.0.txt'),
                         (ROOT/'evidence/funasr-model-license.txt','SenseVoice-FunASR-model-v1.1.txt'),
                         (ROOT/'evidence/cmudict-LICENSE.txt','CMUdict-LICENSE.txt')]:shutil.copyfile(source,license_dir/name)
    original=ROOT/'evidence/cmudict-source.dict'
    shutil.copyfile(original,license_dir/'cmudict-source.dict')
    for name in ('kitten-readme.md','kitten-v08-readme.md','kokoro-model-readme.md','sensevoice-model-card.txt'):
        shutil.copyfile(ROOT/'evidence'/name,license_dir/name)
    def cmd(entry):
        return ('@echo off\nsetlocal\npushd "%~dp0"\n"runtime\\python.exe" -I portable_bootstrap.py doctor\n'
                'if errorlevel 1 (\n  popd\n  pause\n  exit /b 1\n)\n'
                f'"runtime\\python.exe" -I portable_bootstrap.py {entry}\n'
                'set "TK_VOICE_EXIT=%ERRORLEVEL%"\npopd\npause\nexit /b %TK_VOICE_EXIT%\n')
    for name,entry in [('Start.cmd','speech_app.py'),('TextTools.cmd','launcher'),('Check.cmd','doctor')]:
        data=cmd(entry)
        if name=='Check.cmd':data='@echo off\nsetlocal\npushd "%~dp0"\n"runtime\\python.exe" -I portable_bootstrap.py doctor\npopd\npause\n'
        (TARGET/name).write_bytes(data.replace('\n','\r\n').encode('ascii'))
    dependencies={'version':'0.4.0-speech-test','target':'Windows 10/11 Intel/AMD x64','python':'3.12.16 / standalone 20261026',
        'runtime_archive_sha256':'590dfcbe3a34c07301e6332e13e2188b98655cd072b08afa45a7998dc4c22bc5',
        'windows_wheels':wheels,'tts_archives':json.loads((ROOT/'evidence/tts-model-verification.json').read_text()),
        'sensevoice_archive':json.loads((ROOT/'evidence/sensevoice-original-int8-verification.json').read_text()),
        'lexicon':json.loads((ROOT/'models/voice-integration/kokoro/SOURCE.json').read_text()),
        'api_calls_by_builder':0,'windows_execution_by_builder':False,'gpu_required':False,
        'kitten_original_weight_license_directly_verified':False,'espeak_runtime_or_data_distributed':False}
    (TARGET/'DEPENDENCIES.json').write_text(json.dumps(dependencies,ensure_ascii=False,indent=2),encoding='utf-8')
    print('Staged',TARGET)


def finalize():
    if not TARGET.exists():raise SystemExit('Stage first.')
    output=ROOT/'tk-speech-win64.zip'
    if output.exists():raise SystemExit('Preserve existing speech archive before finalizing again.')
    for name in APP:assert (TARGET/name).read_bytes()==(ROOT/name).read_bytes(),name
    for name in ['SOURCE_COMMIT.txt','语音测试报告.md','voice-dependencies.lock']:
        shutil.copyfile(ROOT/name,TARGET/name)
    source=ROOT/'source-snapshots/0.4.0'
    assert source.is_dir()
    shutil.copytree(source,TARGET/'source',ignore=shutil.ignore_patterns('.git'))
    shutil.copyfile(ROOT/'source-snapshots/voice-0.4-source.bundle',TARGET/'source.bundle')
    # Results from private smoke runs, keys and user recordings must never enter the bundle.
    for p in TARGET.rglob('*'):
        assert p.name not in ('__pycache__','.env')
        assert p.suffix.lower() not in ('.wav','.mp3')
    manifest=[]
    for p in sorted(TARGET.rglob('*')):
        if p.is_file() and p.name!='manifest.json':manifest.append({'file':p.relative_to(TARGET).as_posix(),'sha256':hashlib.sha256(p.read_bytes()).hexdigest()})
    (TARGET/'manifest.json').write_text(json.dumps(manifest,ensure_ascii=False,indent=2),encoding='utf-8')
    with zipfile.ZipFile(output,'w',zipfile.ZIP_DEFLATED,compresslevel=6) as z:
        for p in sorted(TARGET.rglob('*')):
            if p.is_file():z.write(p,'TkTranslator-speech-test/'+p.relative_to(TARGET).as_posix())
    print(json.dumps({'file':str(output),'bytes':output.stat().st_size,'sha256':hashlib.sha256(output.read_bytes()).hexdigest(),'manifest_files':len(manifest),'windows_execution':'not performed'},ensure_ascii=False))


def main():
    p=argparse.ArgumentParser();p.add_argument('--stage-only',action='store_true');p.add_argument('--finalize',action='store_true');a=p.parse_args()
    if a.stage_only:stage()
    elif a.finalize:finalize()
    else:raise SystemExit('Use --stage-only then --finalize after tests and source snapshot.')


if __name__=='__main__':main()
