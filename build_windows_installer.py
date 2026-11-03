"""Build a per-user Windows EXE installer from the verified portable manifest."""
import hashlib,json,subprocess
from pathlib import Path

SOURCE=Path(__file__).resolve().parent
BASE=SOURCE.parent
APP=BASE/'TkTranslator-employee-test-0.8'
BUILD=BASE/'local-build-cache/installer-build-0.9.1'
TOOLS=BASE/'local-build-cache/installer-tools'
NSIS=TOOLS/'nsis-3.13-portable/nsis-3.13'
OUTPUT=BASE/'VoiceBridge-Setup-0.9.1.exe'
CSC=Path('C:/Windows/Microsoft.NET/Framework64/v4.0.30319/csc.exe')

def sha(path):
    digest=hashlib.sha256()
    with Path(path).open('rb') as stream:
        for chunk in iter(lambda:stream.read(1024*1024),b''):digest.update(chunk)
    return digest.hexdigest()

def quoted(value):
    text=str(value)
    if any(c in text for c in '\r\n"'):raise ValueError('Unsupported installer path')
    return '"'+text.replace('$','$$')+'"'

def main():
    if OUTPUT.exists():raise SystemExit('Preserving an existing installer; select another output version.')
    BUILD.mkdir(parents=True,exist_ok=True)
    subprocess.run([str(CSC),'/nologo','/codepage:65001','/target:exe','/r:System.Drawing.dll',
                    '/out:'+str(BUILD/'BuildIcon.exe'),str(SOURCE/'installer/BuildIcon.cs')],check=True)
    subprocess.run([str(BUILD/'BuildIcon.exe'),str(BUILD/'TkTranslator.ico')],check=True)
    subprocess.run([str(CSC),'/nologo','/codepage:65001','/target:winexe','/platform:x64','/optimize+',
                    '/r:System.Windows.Forms.dll','/win32icon:'+str(BUILD/'TkTranslator.ico'),
                    '/out:'+str(BUILD/'TkTranslator.exe'),str(SOURCE/'installer/Launcher.cs')],check=True)
    rows=[]
    for record in json.loads((APP/'manifest.json').read_text(encoding='utf-8')):
        name=Path(record['file'])
        assert not name.is_absolute() and '..' not in name.parts
        assert not set(name.parts)&{'voices','logs','results','private-voice','private-samples','__pycache__'}
        path=APP/name
        assert path.suffix.lower() not in ('.wav','.mp3','.env','.pyc')
        assert sha(path)==record['sha256'],str(name)
        rows.append((name,path))
    for name,path in [('TkTranslator.exe',BUILD/'TkTranslator.exe'),('TkTranslator.ico',BUILD/'TkTranslator.ico'),
                      ('runtime/msvcp140.dll',next((APP/'runtime/Lib/site-packages/numpy.libs').glob('msvcp140-*.dll'))),
                      ('安装与部署说明.txt',SOURCE/'installer/安装与部署说明.txt'),
                      ('licenses/NSIS-COPYING.txt',NSIS/'COPYING')]:
        rows.append((Path(name),path))
    from build_speech_bundle import APP as application_files
    for name in application_files:
        if name=='语音测试版使用说明.md':continue
        if (SOURCE/name).is_file():rows.append((Path(name),SOURCE/name))
    tracked=subprocess.check_output(['git','-C',str(SOURCE),'ls-files','-z']).decode('utf-8').rstrip('\0').split('\0')
    extra=subprocess.check_output(['git','-C',str(SOURCE),'ls-files','--others','--exclude-standard','-z']).decode('utf-8').rstrip('\0').split('\0')
    for name in sorted(set(tracked+extra)-{''}):
        path=Path(name);assert not path.is_absolute() and '..' not in path.parts
        if (SOURCE/path).is_file():rows.append((Path('source')/path,SOURCE/path))
    dependencies=json.loads((APP/'DEPENDENCIES.json').read_text(encoding='utf-8'));dependencies['version']='0.9.1'
    (BUILD/'DEPENDENCIES.json').write_text(json.dumps(dependencies,indent=2),encoding='utf-8')
    (BUILD/'LOCAL_CHANGES.patch').write_bytes(subprocess.check_output(['git','-C',str(SOURCE),'diff','--binary']))
    rows.extend([(Path('DEPENDENCIES.json'),BUILD/'DEPENDENCIES.json'),(Path('LOCAL_CHANGES.patch'),BUILD/'LOCAL_CHANGES.patch')])
    rows=list(dict(rows).items())
    rows=[(name,path) for name,path in rows if name.as_posix() not in ('员工测试使用说明.md','先看这里.txt')]
    for name,path in rows:
        assert path.suffix.lower() not in ('.wav','.mp3','.env','.pyc')
        assert not set(name.parts)&{'voices','logs','results','private-voice','private-samples','__pycache__'}
    provenance={'product_version':'0.9.1','installer_tool':json.loads((TOOLS/'NSIS_SOURCE.json').read_text()),
                'base_distribution':json.loads((BASE/'local-build-cache/employee-package-validation-0.8.json').read_text()),
                'api_keys_or_personal_voices_in_installer':False,'authenticode_signed':False,
                'files':[{'file':name.as_posix(),'bytes':path.stat().st_size,'sha256':sha(path)} for name,path in rows]}
    manifest=BUILD/'installer-payload.json';manifest.write_text(json.dumps(provenance,ensure_ascii=False,indent=2),encoding='utf-8')
    rows.append((Path('installer-payload.json'),manifest))
    rows.sort(key=lambda item:str(item[0]))
    install=[];uninstall=[];parents=set();folder=None
    for name,path in rows:
        current=str(name.parent)
        if current!=folder:
            install.append('SetOutPath '+quoted('$INSTDIR'+('\\'+current if current!='.' else '')).replace('$$INSTDIR','$INSTDIR'))
            folder=current
        install.append('File '+quoted('/oname='+name.name)+' '+quoted(path))
        uninstall.append('Delete '+quoted('$INSTDIR\\'+str(name)).replace('$$INSTDIR','$INSTDIR'))
        parents.update(p for p in name.parents if str(p)!='.')
    for parent in sorted(parents,key=lambda p:(len(p.parts),str(p)),reverse=True):
        uninstall.append('RMDir '+quoted('$INSTDIR\\'+str(parent)).replace('$$INSTDIR','$INSTDIR'))
    (BUILD/'install-files.nsh').write_text('\n'.join(install)+'\n',encoding='utf-8-sig')
    (BUILD/'uninstall-files.nsh').write_text('\n'.join(uninstall)+'\n',encoding='utf-8-sig')
    payload_kb=sum(path.stat().st_size for _,path in rows)//1024
    print('Verified payload: '+str(len(rows))+' files, '+str(payload_kb)+' KB',flush=True)
    args=[str(NSIS/'makensis.exe'),'/V2','/DOUTPUT_FILE='+str(OUTPUT),'/DAPP_ICON='+str(BUILD/'TkTranslator.ico'),
          '/DINSTALL_FILES='+str(BUILD/'install-files.nsh'),'/DUNINSTALL_FILES='+str(BUILD/'uninstall-files.nsh'),
          '/DPAYLOAD_KB='+str(payload_kb),str(SOURCE/'installer/setup.nsi')]
    (BUILD/'syntax-install.nsh').write_text('SetOutPath "$INSTDIR"\nFile '+quoted(BUILD/'TkTranslator.exe')+'\n',encoding='utf-8-sig')
    (BUILD/'syntax-uninstall.nsh').write_text('Delete "$INSTDIR\\TkTranslator.exe"\n',encoding='utf-8-sig')
    preflight=[arg.replace(str(OUTPUT),str(BUILD/'Installer-syntax-check.exe'))
               .replace(str(BUILD/'install-files.nsh'),str(BUILD/'syntax-install.nsh'))
               .replace(str(BUILD/'uninstall-files.nsh'),str(BUILD/'syntax-uninstall.nsh')) for arg in args]
    subprocess.run(preflight,check=True)
    print('Installer script compilation checked; packing full payload.',flush=True)
    subprocess.run(args,check=True)
    report={'file':str(OUTPUT),'bytes':OUTPUT.stat().st_size,'sha256':sha(OUTPUT),'payload_files':len(rows),
            'builder':'NSIS 3.13','authenticode_signed':False,'personal_audio_or_credentials_in_payload':False}
    (BASE/'local-build-cache/installer-build-validation-0.9.1.json').write_text(json.dumps(report,indent=2),encoding='utf-8')
    print(json.dumps(report),flush=True)

if __name__=='__main__':main()
