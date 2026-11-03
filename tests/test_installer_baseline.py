import hashlib
import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from build_windows_installer import baseline_files


def fixture_manifest(tmp_path, name='application.py', installed=True):
    data=b'print("example")\n'
    path=tmp_path/name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    records=[{'file':name, 'sha256':hashlib.sha256(data).hexdigest()}]
    filename='installer-payload.json' if installed else 'manifest.json'
    (tmp_path/filename).write_text(json.dumps({'files':records} if installed else records))
    return path


@pytest.mark.parametrize('installed', [True, False])
def test_both_release_manifest_formats(tmp_path, installed):
    fixture_manifest(tmp_path, installed=installed)
    rows,report=baseline_files(tmp_path)
    assert rows==[(Path('application.py'),tmp_path/'application.py')]
    assert report['verified_files']==1


def test_modified_baseline_is_rejected(tmp_path):
    fixture_manifest(tmp_path).write_text('modified')
    with pytest.raises(ValueError, match='checksum mismatch'):
        baseline_files(tmp_path)


@pytest.mark.parametrize('name', ['voices/reference.wav', 'logs/session.json', '.env.secret'])
def test_private_data_is_rejected(tmp_path,name):
    fixture_manifest(tmp_path,name)
    with pytest.raises(ValueError, match='Private baseline data|Excluded baseline file'):
        baseline_files(tmp_path)


def test_installed_manifest_takes_precedence_over_old_manifest(tmp_path):
    fixture_manifest(tmp_path)
    (tmp_path/'manifest.json').write_text('invalid old manifest')
    assert baseline_files(tmp_path)[1]['manifest']=='installer-payload.json'


def test_old_source_snapshot_is_verified_but_not_repackaged(tmp_path):
    fixture_manifest(tmp_path,'source/application.py')
    rows,report=baseline_files(tmp_path)
    assert rows==[]
    assert report['verified_files']==1


def test_manifest_cannot_reference_parent_directory(tmp_path):
    (tmp_path/'installer-payload.json').write_text(json.dumps({'files':[{'file':'../private.json','sha256':'unused'}]}))
    with pytest.raises(ValueError, match='Unsafe baseline path'):
        baseline_files(tmp_path)
