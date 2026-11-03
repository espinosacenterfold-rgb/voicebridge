"""Relative launch paths and writable result storage; never stores credentials."""
import os
from pathlib import Path
import sys
import tempfile


def writable_directory(path):
    try:
        path.mkdir(parents=True,exist_ok=True)
        with tempfile.TemporaryFile(dir=path,prefix='.tk-write-check-') as f:
            f.write(b'check');f.flush()
        return True
    except OSError:
        return False


def result_directory(root):
    root=Path(root)
    local=root/'results'
    if not (root/'installer-payload.json').is_file() and writable_directory(local):return local
    base=os.environ.get('LOCALAPPDATA')
    fallback=(Path(base) if base else Path.home()/'.local'/'share')/'TkTranslator'/'results'
    if writable_directory(fallback):return fallback
    raise RuntimeError('没有可写的结果目录；请移动到可写文件夹或检查当前用户权限。')


def child_command(root, script, args=()):
    root=Path(root)
    if (root/'runtime'/'python.exe').is_file() and (root/'portable_bootstrap.py').is_file():
        return [sys.executable,'-I',str(root/'portable_bootstrap.py'),script,*args]
    return [sys.executable,str(root/script),*args]
