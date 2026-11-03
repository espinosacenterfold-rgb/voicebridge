import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
from unittest.mock import patch

import pytest

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from text_gateway import ROOT
from portable_support import child_command, result_directory
from portable_doctor import check_layout

FILES=['portable_bootstrap.py','portable_doctor.py','portable_support.py',
       'text_gateway.py','comment_panel.py','gateway_bench.py','sensenova_start.py',
       'samples.json','translation_prompt.txt','audio_probe.py','native_audio.py','diagnostics.py']
RUNTIME_FILES=['python.exe','python312.dll','LICENSE.txt','DLLs/_tkinter.pyd',
               'DLLs/tcl86t.dll','DLLs/tk86t.dll','vcruntime140.dll',
               'tcl/tcl8.6/init.tcl','tcl/tk8.6/tk.tcl']


def layout(folder):
    folder.mkdir(parents=True)
    for n in FILES:shutil.copyfile(ROOT/n,folder/n)
    (folder/'profiles').mkdir()
    shutil.copyfile(ROOT/'profiles/sensenova.json',folder/'profiles/sensenova.json')
    for n in RUNTIME_FILES:
        p=folder/'runtime'/n;p.parent.mkdir(parents=True,exist_ok=True)
        p.write_text('TEST PLACEHOLDER; not a Windows runtime')
    return folder


@pytest.mark.parametrize('folder_name',['second-drive','Folder With Spaces','直播工具'])
def test_relocated_bundle_dry_run_under_isolated_python(tmp_path,folder_name):
    folder=layout(tmp_path/folder_name)
    env=os.environ.copy();env['PYTHONHOME']='/nonexistent-python-home';env['PYTHONPATH']='/wrong-global-packages'
    out=tmp_path/'dry.json'
    result=subprocess.run([sys.executable,'-I',str(folder/'portable_bootstrap.py'),
        'gateway_bench.py','--output',str(out)],cwd=tmp_path,env=env,capture_output=True,text=True)
    assert result.returncode==0,result.stderr
    d=json.loads(out.read_text())
    assert d['executed'] is False and d['planned_requests']==3


def test_isolated_entry_rejects_unlisted_script(tmp_path):
    folder=layout(tmp_path/'app')
    r=subprocess.run([sys.executable,'-I',str(folder/'portable_bootstrap.py'),'../other.py'],
                     capture_output=True,text=True)
    assert r.returncode!=0


def test_layout_detects_missing_runtime_file(tmp_path):
    folder=layout(tmp_path/'app')
    assert check_layout(folder)==[]
    (folder/'runtime/DLLs/tcl86t.dll').unlink()
    assert 'runtime/DLLs/tcl86t.dll' in check_layout(folder)


def test_child_launch_reuses_isolated_bundled_interpreter(tmp_path):
    folder=layout(tmp_path/'app')
    args=child_command(folder,'comment_panel.py',['--provider','sensenova'])
    assert args==[sys.executable,'-I',str(folder/'portable_bootstrap.py'),
                  'comment_panel.py','--provider','sensenova']


def test_development_launch_still_works_without_runtime(tmp_path):
    assert child_command(tmp_path,'gateway_bench.py')==[sys.executable,str(tmp_path/'gateway_bench.py')]


def test_readonly_folder_falls_back_to_current_user_storage(tmp_path):
    root=tmp_path/'readonly';local=tmp_path/'profile-local-data'
    with patch.dict(os.environ,{'LOCALAPPDATA':str(local)}), patch(
        'portable_support.writable_directory',side_effect=[False,True]):
        assert result_directory(root)==local/'TkTranslator/results'


def test_writable_bundle_keeps_results_beside_app(tmp_path):
    assert result_directory(tmp_path)==tmp_path/'results'


def test_no_writable_location_reports_error_before_request(tmp_path):
    with patch('portable_support.writable_directory',return_value=False):
        with pytest.raises(RuntimeError,match='没有可写'):
            result_directory(tmp_path)
