"""Entry for the bundled Python -I runtime. Does not enable any API use."""
import sys
sys.dont_write_bytecode=True
from pathlib import Path
import os
import runpy

ROOT=Path(__file__).resolve().parent
DLL_HANDLES=[]
ALLOWED={'launcher':'sensenova_start.py','doctor':'portable_doctor.py',
         'comment_panel.py':'comment_panel.py','gateway_bench.py':'gateway_bench.py',
         'audio_probe.py':'audio_probe.py','speech_app.py':'speech_app.py',
         'speech_engine.py':'speech_engine.py','speech_http.py':'speech_http.py','natural_voice.py':'natural_voice.py'}


def main():
    selected=sys.argv[1] if len(sys.argv)>1 else 'launcher'
    if selected not in ALLOWED:raise SystemExit('Unsupported portable entry point.')
    script=ROOT/ALLOWED[selected]
    runtime=ROOT/'runtime'
    if (runtime/'python.exe').is_file():
        # Process-local settings avoid another Python installation's Tcl paths.
        os.environ['TCL_LIBRARY']=str(runtime/'tcl/tcl8.6')
        os.environ['TK_LIBRARY']=str(runtime/'tcl/tk8.6')
        if os.name=='nt':
            for folder in (runtime,runtime/'DLLs',runtime/'Lib/site-packages/sherpa_onnx/lib',runtime/'Lib/site-packages/numpy.libs'):
                if not folder.is_dir():continue
                DLL_HANDLES.append(os.add_dll_directory(str(folder)))
    # -I ignores global PYTHONHOME/PYTHONPATH. Add only this bundle's trusted code.
    sys.path.insert(0,str(ROOT))
    sys.argv=[str(script),*sys.argv[2:]]
    runpy.run_path(str(script),run_name='__main__')


if __name__=='__main__':main()
