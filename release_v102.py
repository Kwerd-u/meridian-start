import hashlib,json,os,re,shutil,subprocess,sys,tempfile,zipfile
import distribution as d
from pathlib import Path

REPO='Kwerd-u/meridian-start'
TAG='v1.0.2'
BASE=Path(__file__).resolve().parent
OUT=BASE/'release-v1.0.2'
FILES=('MeridianStart.exe','MeridianStart.exe.sha256','meridian-start-source.zip','install-command.txt','meridian-ftb-import.zip')
def digest(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()
def install_command(sha):
    url=f'https://github.com/{REPO}/releases/download/{TAG}/MeridianStart.exe'
    return ("& { $ErrorActionPreference='Stop'; $d=Join-Path $env:LOCALAPPDATA 'MeridianStart\\bin'; "
            "New-Item -ItemType Directory -Force -Path $d | Out-Null; $t=Join-Path $d ([guid]::NewGuid().ToString()+'.download'); "
            f"try {{ Invoke-WebRequest -UseBasicParsing -Uri '{url}' -OutFile $t; "
            f"if ((Get-FileHash -Algorithm SHA256 $t).Hash -ne '{sha}') {{ throw 'SHA256 mismatch' }}; "
            "$exe=Join-Path $d 'MeridianStart.exe'; Move-Item -LiteralPath $t -Destination $exe -Force; "
            "$desktop=[Environment]::GetFolderPath('Desktop'); if ($desktop) { $s=(New-Object -ComObject WScript.Shell).CreateShortcut((Join-Path $desktop 'Meridian Start.lnk')); $s.TargetPath=$exe; $s.WorkingDirectory=$d; $s.Save() }; "
            "Start-Process -FilePath $exe } finally { Remove-Item -LiteralPath $t -ErrorAction SilentlyContinue } }")
def gh(*args):
    return subprocess.check_output(['gh',*map(str,args)],cwd=BASE,encoding='utf-8',timeout=300).strip()
def prepare():
    OUT.mkdir(exist_ok=False);exe=OUT/'MeridianStart.exe'
    shutil.copy2(BASE/'build-v1.0.2/dist/MeridianStart.exe',exe)
    sha=digest(exe)
    (OUT/'MeridianStart.exe.sha256').write_text(sha+'  MeridianStart.exe\n',encoding='ascii')
    (OUT/'install-command.txt').write_text(install_command(sha)+'\n',encoding='utf-8')
    d.ftb_import_zip(OUT/'meridian-ftb-import.zip')
    with zipfile.ZipFile(OUT/'meridian-start-source.zip','w',zipfile.ZIP_DEFLATED) as z:
        for name in ('distribution.py','test_tls.py','release_v102.py','README.md','.github/workflows/release-v1.0.2.yml'):
            z.write(BASE/name,name)
def release():
    items=json.loads(gh('api',f'repos/{REPO}/releases?per_page=100'))
    existing=[r for r in items if r['tag_name']==TAG]
    if len(existing)>1:raise RuntimeError('Duplicate release tag')
    return existing[0] if existing else None
def verify(r):
    if not r or r['target_commitish']!=os.environ['GITHUB_SHA'] or r['prerelease']:raise RuntimeError('Release revision mismatch')
    assets={a['name']:a for a in r['assets']}
    if set(assets)!=set(FILES):raise RuntimeError('Unexpected release asset set')
    for n in FILES:
        a=assets[n];path=OUT/n
        if a['state']!='uploaded' or a['size']!=path.stat().st_size:raise RuntimeError('Incomplete remote asset '+n)
        if a.get('digest'):
            if a['digest']!='sha256:'+digest(path):raise RuntimeError('Remote checksum mismatch '+n)
        else:
            with tempfile.TemporaryDirectory() as t:
                gh('release','download',TAG,'--repo',REPO,'--pattern',n,'--dir',t)
                if digest(Path(t)/n)!=digest(path):raise RuntimeError('Downloaded checksum mismatch '+n)
def publish():
    if os.environ.get('GITHUB_REPOSITORY')!=REPO or os.environ.get('GITHUB_REF')!='refs/heads/main' or not re.fullmatch('[a-f0-9]{40}',os.environ.get('GITHUB_SHA','')):raise RuntimeError('Unexpected release origin')
    refs=json.loads(gh('api',f'repos/{REPO}/git/matching-refs/tags/{TAG}'))
    if any(x['ref']=='refs/tags/'+TAG for x in refs) and gh('api',f'repos/{REPO}/commits/{TAG}','--jq','.sha')!=os.environ['GITHUB_SHA']:raise RuntimeError('Tag points to different commit')
    r=release()
    if r is None:
        notes='Three exact verified official source alternatives and optional approved extras archive support. FTB import archive contains only CurseForge references. The modpack remains v1.0.0.\n\nPowerShell installation:\n```powershell\n'+(OUT/'install-command.txt').read_text(encoding='utf-8')+'```'
        gh('release','create',TAG,*[OUT/n for n in FILES],'--repo',REPO,'--target',os.environ['GITHUB_SHA'],'--draft','--title','Meridian Start '+TAG,'--notes',notes)
        r=release()
    verify(r)
    if r['draft']:gh('release','edit',TAG,'--repo',REPO,'--draft=false','--latest')
    r=release();verify(r)
    if r['draft'] or gh('api',f'repos/{REPO}/commits/{TAG}','--jq','.sha')!=os.environ['GITHUB_SHA']:raise RuntimeError('Publication not confirmed')
    print(r['html_url'])
if __name__=='__main__':
    {'prepare':prepare,'publish':publish}[sys.argv[1]]()
