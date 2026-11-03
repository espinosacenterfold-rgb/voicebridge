"""Build a clean employee test distribution without per-user voices, keys or logs."""
from pathlib import Path
import argparse,hashlib,json,shutil,subprocess,zipfile

SOURCE=Path(__file__).resolve().parent
BASE=SOURCE.parent
APP=BASE/'TkTranslator-speech-test'
TARGET=BASE/'TkTranslator-employee-test-0.8'
OUTPUT=BASE/'tk-employee-test-win64-0.8.zip'

def sha(path):
    digest=hashlib.sha256()
    with path.open('rb') as stream:
        for block in iter(lambda:stream.read(1024*1024),b''):digest.update(block)
    return digest.hexdigest()

def stage():
    if TARGET.exists() or OUTPUT.exists():raise SystemExit('Preserving an existing employee package; choose a new output version.')
    TARGET.mkdir()
    ignore=shutil.ignore_patterns('__pycache__','*.pyc','test_wavs','espeak-ng-data')
    for folder in ('runtime','models','licenses'):
        shutil.copytree(APP/folder,TARGET/folder,ignore=ignore)
    research=BASE/'local-build-cache/speech-research-env/Lib/site-packages'
    excluded={'__pycache__','_distutils_hack','pip','pkg_resources','setuptools','ctranslate2','transformers',
              'tokenizers','sacremoses','regex','joblib','cloudpickle','click','distutils-precedence.pth'}
    def library_ignore(folder,names):
        return [n for n in names if n in ('__pycache__','include') or n.endswith(('.pyc','.pdb','.lib'))]
    for path in research.iterdir():
        if any(path.name==name or path.name.startswith(name+'-') for name in excluded):continue
        destination=TARGET/'runtime/Lib/site-packages'/path.name
        if path.is_dir():shutil.copytree(path,destination,dirs_exist_ok=True,ignore=library_ignore)
        else:shutil.copyfile(path,destination)
    model=BASE/'local-build-cache/research-models/sopro-v2-turbo'
    pinned=json.loads((model/'SNAPSHOT.json').read_text(encoding='utf-8'))
    for row in pinned['artifacts']:
        assert sha(model/row['file'])==row['download_sha256']
    shutil.copytree(model,TARGET/'models/sopro')
    shutil.copyfile(research/'sopro-2.2.0.dist-info/licenses/LICENSE.txt',TARGET/'licenses/Sopro-Apache-2.0.txt')
    shutil.copyfile(model/'README.md',TARGET/'licenses/sopro-model-card.md')
    from build_speech_bundle import APP as application_files
    code=[name for name in application_files if name.endswith(('.py','.json','.txt'))]
    for name in code:
        target=TARGET/name;target.parent.mkdir(parents=True,exist_ok=True);shutil.copyfile(SOURCE/name,target)
    for name in ('Start.cmd','Check.cmd','TextTools.cmd'):
        shutil.copyfile(APP/name,TARGET/name)
    shutil.copyfile(SOURCE/'员工测试使用说明.md',TARGET/'员工测试使用说明.md')
    (TARGET/'先看这里.txt').write_text('同声传译员工测试版 0.8\n双击 Start.cmd。每位员工先点击“新员工：录自己的声音”，再测试 API 和连续传译。默认使用自然本人音色，边生成边播放。\n完整说明见“员工测试使用说明.md”。本包不包含任何人的录音、Key 或历史日志。\n',encoding='utf-8')
    dependencies=json.loads((APP/'DEPENDENCIES.json').read_text(encoding='utf-8'))
    dependencies.update(version='0.8.0-employee-test',zipvoice_artifacts=json.loads((APP/'models/zipvoice/DOWNLOADS.json').read_text()),sopro_artifacts=pinned,
                        cpu_torch='2.11.0+cpu',sopro='2.2.0',urllib3='2.8.0',
                        personal_voice_data_in_package=False,api_key_in_package=False)
    (TARGET/'DEPENDENCIES.json').write_text(json.dumps(dependencies,indent=2),encoding='utf-8')
    tracked=subprocess.check_output(['git','-C',str(SOURCE),'ls-files','-z']).decode('utf-8').rstrip('\0').split('\0')
    extra=subprocess.check_output(['git','-C',str(SOURCE),'ls-files','--others','--exclude-standard','-z']).decode('utf-8').rstrip('\0').split('\0')
    for name in sorted(set(tracked+extra)-{''}):
        path=Path(name)
        assert not path.is_absolute() and '..' not in path.parts
        target=TARGET/'source'/path;target.parent.mkdir(parents=True,exist_ok=True);shutil.copyfile(SOURCE/path,target)
    baseline=subprocess.check_output(['git','-C',str(SOURCE),'rev-parse','HEAD']).decode().strip()
    (TARGET/'SOURCE_BASE_COMMIT.txt').write_text(baseline+'\n',encoding='ascii')
    (TARGET/'LOCAL_CHANGES.patch').write_bytes(subprocess.check_output(['git','-C',str(SOURCE),'diff','--binary']))
    print('CLEAN FOLDER READY: '+str(TARGET),flush=True)

def finalize():
    if OUTPUT.exists():raise SystemExit('Preserving existing ZIP.')
    manifest=[]
    for path in sorted(TARGET.rglob('*')):
        if not path.is_file():continue
        relative=path.relative_to(TARGET)
        if '__pycache__' in relative.parts or path.suffix=='.pyc':continue
        assert not set(relative.parts)&{'private-voice','private-samples','results','logs','voices','.git'}
        assert path.suffix.lower() not in ('.wav','.mp3','.env')
        manifest.append({'file':relative.as_posix(),'sha256':sha(path)})
    (TARGET/'manifest.json').write_text(json.dumps(manifest,ensure_ascii=False,indent=2),encoding='utf-8')
    with zipfile.ZipFile(OUTPUT,'w',zipfile.ZIP_DEFLATED,compresslevel=6) as archive:
        for name in [row['file'] for row in manifest]+['manifest.json']:
            archive.write(TARGET/name,'TkTranslator-employee-test/'+name)
    with zipfile.ZipFile(OUTPUT) as archive:
        assert archive.testzip() is None
        for row in manifest:
            assert hashlib.sha256(archive.read('TkTranslator-employee-test/'+row['file'])).hexdigest()==row['sha256'],row['file']
    report={'file':str(OUTPUT),'bytes':OUTPUT.stat().st_size,'sha256':sha(OUTPUT),'manifest_files_verified':len(manifest),
            'employee_voices_in_package':False,'api_key_in_package':False,'history_logs_in_package':False,'crc_verified':True}
    (BASE/'local-build-cache/employee-package-validation-0.8.json').write_text(json.dumps(report,indent=2),encoding='utf-8')
    print(json.dumps(report),flush=True)

if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('--stage-only',action='store_true');parser.add_argument('--finalize',action='store_true');args=parser.parse_args()
    if not args.finalize:stage()
    if not args.stage_only:finalize()
