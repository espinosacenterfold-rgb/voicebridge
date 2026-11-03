"""Offline deployment checks. No API keys, model calls or TikTok access."""
import argparse
import json
import os
from pathlib import Path
import platform
import ssl
import struct
import sys

from portable_support import result_directory

ROOT=Path(__file__).resolve().parent


def check_layout(root):
    needed=['runtime/python.exe','runtime/python312.dll','runtime/LICENSE.txt',
            'runtime/DLLs/_tkinter.pyd','runtime/DLLs/tcl86t.dll','runtime/DLLs/tk86t.dll',
            'runtime/vcruntime140.dll','runtime/tcl/tcl8.6/init.tcl',
            'runtime/tcl/tk8.6/tk.tcl','text_gateway.py','comment_panel.py',
            'profiles/sensenova.json','samples.json','translation_prompt.txt',
            'audio_probe.py','native_audio.py']
    if (Path(root)/'speech_app.py').is_file():
        needed+=['speech_engine.py','speech_http.py','speech_process.py','speech_core.py',
                 'models/sensevoice/model.int8.onnx','models/sensevoice/tokens.txt',
                 'models/kokoro/model.int8.onnx','models/kokoro/voices.bin',
                 'models/kokoro/tokens.txt','models/kokoro/lexicon.txt','models/kokoro/custom.txt',
                 'models/kitten/model.int8.onnx','models/kitten/voices.bin','models/kitten/tokens.txt',
                 'runtime/Lib/site-packages/sherpa_onnx/lib/_sherpa_onnx.cp312-win_amd64.pyd',
                 'runtime/Lib/site-packages/sherpa_onnx/lib/onnxruntime.dll']
        needed+=['models/zipvoice/encoder.int8.onnx','models/zipvoice/decoder.int8.onnx',
                 'models/zipvoice/vocos_24khz.onnx','models/zipvoice/tokens.txt','models/zipvoice/lexicon.txt',
                 'models/zipvoice/lexicon-en-us.txt','voice_profiles.py','voice_setup.py','diagnostics.py']
    if (Path(root)/'natural_voice.py').is_file():
        needed+=['pooled_gateway.py','models/sopro/config.json','models/sopro/model.safetensors',
                 'models/sopro/semantic_encoder.safetensors','models/sopro/speaker_encoder.safetensors',
                 'models/sopro/tokenizer.model','models/sopro/vocoder.safetensors',
                 'runtime/Lib/site-packages/torch/__init__.py','runtime/Lib/site-packages/sopro/__init__.py',
                 'runtime/Lib/site-packages/urllib3/__init__.py']
    if (Path(root)/'desktop_ui.py').is_file():
        needed+=['service_settings.py','assets/voicebridge.ico','assets/voicebridge.png']
    return [x for x in needed if not (Path(root)/x).is_file()]


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--layout-only',action='store_true',help='Only file/config checks; not a Windows runtime validation')
    a=p.parse_args()
    missing=check_layout(ROOT)
    voice=(ROOT/'speech_app.py').is_file()
    result={'bundle_version':'0.9.1' if voice else '0.3.0-audio-probe',
            'os':platform.system(),'os_release':platform.release(),
            'architecture':platform.machine(),'python_version':platform.python_version(),
            'python_bits':struct.calcsize('P')*8,'gpu_required':False,
            'missing_files':missing,'api_calls':0,'layout_only':a.layout_only,
            'speech_pipeline':'local ASR + text HTTP + local TTS integration test; phone not tested' if voice else 'local audio diagnostics only; ASR/TTS not integrated',
            'microphone_and_phone_tested':False}
    errors=[]
    if missing:errors.append('Bundle has missing files; extract the complete ZIP.')
    if not a.layout_only:
        if os.name!='nt':errors.append('This portable runtime targets Windows only.')
        elif sys.getwindowsversion().major<10:errors.append('Windows 10 or 11 is required for this release.')
        if struct.calcsize('P')*8!=64:errors.append('A 64-bit runtime is required.')
        try:
            import tkinter as tk
            widget=tk.Tk();widget.withdraw()
            result['tk_patchlevel']=widget.tk.call('info','patchlevel')
            widget.destroy()
        except Exception:
            errors.append('Tk graphical initialization failed. Do not install random DLLs; report this diagnostic.')
    if voice and not a.layout_only and os.name=='nt':
        try:
            import numpy,sherpa_onnx
            result['numpy_version']=numpy.__version__
            result['speech_extension_imported']=True
        except Exception:
            errors.append('Speech extension import failed. Extract the complete bundle and report this diagnostic; do not install unknown DLLs.')
    # Creates a TLS context with normal verification; does not connect to any host.
    context=ssl.create_default_context()
    result['tls_verification_enabled']=context.verify_mode==ssl.CERT_REQUIRED and context.check_hostname
    result['errors']=errors
    try:
        folder=result_directory(ROOT)
        (folder/'portable-diagnostics.json').write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf-8')
        result['diagnostic_file']=str(folder/'portable-diagnostics.json')
    except RuntimeError as exc:
        result['errors'].append(str(exc))
    print(json.dumps(result,ensure_ascii=False,indent=2))
    if errors:raise SystemExit(1)


if __name__=='__main__':main()
