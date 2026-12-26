"""Meridian releases. Public asset downloads need only Python 3.10+, no GitHub login.
Private channels use gh; game authentication remains entirely in the existing launcher.
"""
import argparse, csv, hashlib, json, os, re, shutil, ssl, subprocess, sys, tempfile, urllib.request, urllib.parse, urllib.error, uuid, zipfile
from pathlib import Path, PurePosixPath

ROOT=Path(__file__).resolve().parents[1]
DEFAULT_REPO='Kwerd-u/meridian-modpack'
LEGACY_PUBLIC_REPO='Kwerd-u/meridian-distribution'
TRUSTSTORE_VERSION='0.10.5'
TAG=re.compile(r'v\d+\.\d+\.\d+(?:-[A-Za-z0-9.-]+)?\Z')
SHA=re.compile(r'[0-9a-f]{128}\Z')
MODRINTH=re.compile(r'https://modrinth\.com/mod/([A-Za-z0-9]+)/version/([A-Za-z0-9]+)\Z')
CURSE=re.compile(r'https://www\.curseforge\.com/minecraft/mc-mods/[a-zA-Z0-9_-]+/files/\d+\Z')
META='meridian-release.json'; PAYLOAD='meridian-managed.zip'
SCRIPT='kubejs/server_scripts/meridian_recipe_conflicts.js'
OWN='meridian-1.0.0.jar'
STATE='.meridian-updater/state.json'
EXTRA='meridian-extra-mods.zip'
# Exact author-published alternatives: matched SHA-512 to the current lock, not a version-name guess.
ALTERNATIVES={
    'framework-neoforge-1.21.1-0.13.11.jar':('bcc662c5588d0bd898f0878913b6d94d13e8fe7d58b54ae4fa15cf584a6ed5a4d202533f71f7ca40affcbd221da3d29d8b3af06329ae84faf75c68da99f27551','https://github.com/MrCrayfish/Framework/releases/download/v1.21.1-0.13.11/framework-neoforge-1.21.1-0.13.11-signed.jar'),
    'goblintraders-neoforge-1.21.1-1.11.2.jar':('020a4c812b83edf4c5bbd6cf1dee61ada945792632571e5814ad31f254e4fe1bd7e20e64c195d2997949711888f18f7ae96f0375a1e19262ec0284015ac27d83','https://github.com/MrCrayfish/GoblinTraders/releases/download/v1.21.1-1.11.2/goblintraders-neoforge-1.21.1-1.11.2-signed.jar'),
    'MoogsEndStructures-universal-1.21-2.2.1.jar':('a7c8f9ee1e9bd4abb6a3ac8e74b7b23b23a511b4df6e576d742ca3933f93e2ea1d802f1af71ee3a05cd4b9dbb33f54d8d7b07a005463aab0e7231643810b6ee5','https://modrinth.com/mod/r4PuRGfV/version/dhC9IOqq')
}
FTB_FILES={
    'ftb-chunks-neoforge-2101.1.25.jar':(314906,10122163),
    'ftb-library-neoforge-2101.1.41.jar':(404465,10116940),
    'ftb-quests-neoforge-2101.1.42.jar':(289412,10412788),
    'ftb-teams-neoforge-2101.1.12.jar':(404468,9434081)
}
def alternative(name,row):
    item=ALTERNATIVES.get(name)
    return item[1] if item and row.get('sha512')==item[0] and CURSE.fullmatch(row.get('source','')) else None


def sha(path):
    with path.open('rb') as f:
        h=hashlib.sha512()
        for b in iter(lambda:f.read(1024*1024),b''):h.update(b)
    return h.hexdigest()

def safe_path(name):
    if not isinstance(name,str) or not name or '\\' in name or any(c in name for c in ':<>|?*\"') or any(ord(c)<32 for c in name) or name.startswith('/') or any(p in ('','.','..') or p.endswith((' ','.')) for p in name.split('/')):
        raise ValueError('Unsafe path in release')
    if any(re.match(r'(?i)^(con|prn|aux|nul|com[1-9]|lpt[1-9])(?:\.|$)',p) for p in name.split('/')):raise ValueError('Reserved Windows path')
    return PurePosixPath(name)

def managed(name):
    safe_path(name)
    return (name.startswith('config/ftbquests/quests/') and name.endswith('.snbt')) or name.startswith('resourcepacks/Meridian-RU/') or name==SCRIPT or name=='mods/'+OWN

def dest(game,name):
    rel=safe_path(name); target=game.joinpath(*rel.parts)
    for p in (target,*target.parents):
        if p==game:break
        if p.is_symlink() or (hasattr(p,'is_junction') and p.is_junction()):raise ValueError('Linked path: '+name)
    if not target.resolve().is_relative_to(game.resolve()):raise ValueError('Outside instance')
    return target

def write(path,data):
    path.parent.mkdir(parents=True,exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent,delete=False) as f:
        tmp=Path(f.name);f.write(data);f.flush();os.fsync(f.fileno())
    try:os.replace(tmp,path)
    finally:tmp.unlink(missing_ok=True)

def run(*args):
    return subprocess.check_output(list(args),encoding='utf-8',errors='strict',stderr=subprocess.PIPE,timeout=300).strip()

def repository(repo):
    if not isinstance(repo,str) or not re.fullmatch(r'[A-Za-z0-9-]+/[A-Za-z0-9_.-]+',repo) or repo.split('/')[1] in ('.','..'):raise ValueError('Expected GitHub repository owner/name')
    return repo

def repository_link(value):
    """Only a repository selected locally by the player, never a remote command."""
    value=value.strip()
    if '://' in value:
        match=re.fullmatch(r'https://github\.com/([A-Za-z0-9-]+/[A-Za-z0-9_.-]+)/?',value,re.I)
        if not match:raise ValueError('Укажите HTTPS-ссылку на публичный репозиторий GitHub с Releases')
        value=match[1]
    return repository(value)

def check_publish_repo(repo,channel):
    repository(repo)
    if channel not in ('public','private'):raise ValueError('Unknown release channel')
    if channel=='private' and repo.lower()==DEFAULT_REPO.lower():raise ValueError('Use a separate private distribution repository')
    data=json.loads(run('gh','repo','view',repo,'--json','nameWithOwner,isPrivate'))
    if data.get('nameWithOwner','').lower()!=repo.lower() or data.get('isPrivate') is not (channel=='private'):raise ValueError('Distribution repository visibility does not match chosen channel')

def private(repo):check_publish_repo(repo,'private')

def https_context():
    # Windows CryptoAPI uses the OS trust store and can fetch intermediate CAs.
    # No unverified context, custom trust roots, or certificate bypass.
    if sys.platform=='win32':
        try:
            import truststore
        except ImportError as e:
            if getattr(sys,'frozen',False):raise RuntimeError('Meridian Start is missing its Windows TLS dependency; install the latest utility') from e
            # The bundled EXE always includes truststore; source-only Python may use standard verification.
            context=ssl.create_default_context()
        else:context=truststore.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    else:context=ssl.create_default_context()
    context.verify_mode=ssl.CERT_REQUIRED;context.check_hostname=True
    return context

def tls_problem(error):
    reason=getattr(error,'reason',error)
    if isinstance(reason,ssl.SSLCertVerificationError):
        return ('HTTPS: Windows не смог подтвердить сертификат сервера. Проверка TLS не отключена. '
                'Проверьте системные дату и время и доступ к github.com/Modrinth; если установлен корпоративный прокси или антивирус, '
                'попросите администратора проверить его цепочку сертификатов. '+str(reason))
    return str(error)

ASSET_HOSTS={'github.com','release-assets.githubusercontent.com','objects.githubusercontent.com','github-releases.githubusercontent.com'}
def asset_url(url):
    p=urllib.parse.urlsplit(url)
    if p.scheme!='https' or p.hostname not in ASSET_HOSTS or p.username or p.password or p.port not in (None,443):raise ValueError('Unexpected release asset redirect')
    return url

class AssetRedirect(urllib.request.HTTPRedirectHandler):
    def __init__(self,repo,asset):self.repo=repo;self.asset=asset;self.tag=None
    def redirect_request(self,req,fp,code,msg,headers,newurl):
        asset_url(newurl)
        p=urllib.parse.urlsplit(newurl)
        if p.hostname=='github.com':
            match=re.fullmatch('/'+re.escape(self.repo)+'/releases/download/([^/]+)/'+re.escape(self.asset),p.path,re.I)
            if not match or not TAG.fullmatch(match[1]):raise ValueError('Unexpected GitHub release path')
            stable_version(match[1]);self.tag=match[1]
        return super().redirect_request(req,fp,code,msg,headers,newurl)

def public_asset(repo,asset,path,tag=None):
    """Unauthenticated HTTPS only. No GitHub API token, CLI, account, or rate-limited API call."""
    repository(repo)
    if asset not in (META,PAYLOAD,EXTRA):raise ValueError('Unsupported public asset')
    if tag is not None:
        if not TAG.fullmatch(tag):raise ValueError('Invalid release tag')
        stable_version(tag)
    part='latest/download' if tag is None else 'download/'+tag
    url=asset_url('https://github.com/'+repo+'/releases/'+part+'/'+asset)
    handler=AssetRedirect(repo,asset);opener=urllib.request.build_opener(handler,urllib.request.HTTPSHandler(context=https_context()))
    req=urllib.request.Request(url,headers={'User-Agent':'Meridian-Distribution/2.0','Accept':'application/octet-stream'})
    limit=8*1024*1024 if asset==META else 300*1024*1024
    with opener.open(req,timeout=60) as response,path.open('wb') as f:
        asset_url(response.geturl());count=0
        while data:=response.read(1024*1024):
            count+=len(data)
            if count>limit:raise ValueError('Release asset exceeds size limit')
            f.write(data)
    if tag is not None and handler.tag is not None and tag!=handler.tag:raise ValueError('Release asset tag mismatch')
    return handler.tag

def mods_csv(path):
    out={}
    with path.open(encoding='utf-8-sig',newline='') as f:
        for row in csv.DictReader(f,delimiter=';'):
            name,url,digest=(row[k] for k in ('Файл','Источник','SHA-512'))
            if not name.endswith('.jar') or len(safe_path(name).parts)!=1 or not SHA.fullmatch(digest) or name.casefold() in (k.casefold() for k in out):raise ValueError('Invalid mod row: '+name)
            if not (MODRINTH.fullmatch(url) or CURSE.fullmatch(url) or name==OWN and url=='pack/Meridian.java'):raise ValueError('Unsupported source: '+name)
            out[name]={'sha512':digest,'source':url}
    if OWN not in out:raise ValueError('Missing Meridian mod')
    return out

def validate(m):
    if m.get('schema')!=1 or not TAG.fullmatch(m.get('tag','')) or not re.fullmatch('[0-9a-f]{40}',m.get('commit','')) or m.get('minecraft')!='1.21.1' or m.get('neoforge')!='21.1.268' or not SHA.fullmatch(m.get('payload_sha512','')):raise ValueError('Invalid release manifest/version')
    files=m.get('files');mods=m.get('mods')
    if not isinstance(files,dict) or not isinstance(mods,dict) or not files or not mods:raise ValueError('Empty manifest')
    seen=set()
    for name,h in files.items():
        if not managed(name) or not SHA.fullmatch(h) or name.casefold() in seen:raise ValueError('Invalid managed file: '+name)
        seen.add(name.casefold())
    seen=set()
    for name,entry in mods.items():
        if len(safe_path(name).parts)!=1 or not name.endswith('.jar') or name.casefold() in seen or not isinstance(entry,dict) or not SHA.fullmatch(entry.get('sha512','')):raise ValueError('Invalid mod: '+name)
        seen.add(name.casefold());url=entry.get('source','')
        if not (MODRINTH.fullmatch(url) or CURSE.fullmatch(url) or name==OWN and url=='pack/Meridian.java'):raise ValueError('Invalid source')
    extra=m.get('extra')
    if extra is not None:
        if not isinstance(extra,dict) or not SHA.fullmatch(extra.get('sha512','')) or not isinstance(extra.get('files'),dict):raise ValueError('Invalid extra pack')
        entries=extra['files'];seen=set();jars=set();notices=set()
        for name,h in entries.items():
            path=safe_path(name)
            if name.casefold() in seen or name in files or not SHA.fullmatch(h):raise ValueError('Invalid extra pack entry')
            seen.add(name.casefold())
            if len(path.parts)==2 and path.parts[0]=='mods':
                n=path.parts[1]
                if n==OWN or n not in mods or mods[n]['sha512']!=h:raise ValueError('Extra JAR is not pinned')
                jars.add(n)
            elif len(path.parts)>=4 and path.parts[:2]==('.meridian-updater','extra-licenses'):
                notices.add(path.parts[2])
            else:raise ValueError('Unapproved extra ZIP path')
        if jars!=notices:raise ValueError('Extra mods need corresponding license notices')
    ss=m.get('server_mods')
    if ss is not None and (not isinstance(ss,list) or len(ss)!=len(set(ss)) or OWN not in ss or not set(ss)<=set(mods)):raise ValueError('Invalid dedicated server subset')
    if files.get('mods/'+OWN)!=mods.get(OWN,{}).get('sha512') or SCRIPT not in files:raise ValueError('Incomplete Meridian payload')
    return m

def include_guide_inventory(files,root):
    prefix='resourcepacks/Meridian-RU/'
    source=root/'pack/localization/ae2-community-pages.json'
    if not source.is_file():
        if any('/_ru_ru/' in name and ('/ae2/' in name or '/ae2wtlib/' in name) for name in files):raise ValueError('Missing AE2 guide source inventory')
        return
    data=source.read_bytes();inventory=json.loads(data)
    if not isinstance(inventory,dict):raise ValueError('Invalid AE2 guide source inventory')
    pages=inventory.get('pages')
    if inventory.get('license')!='AGPL-3.0-or-later' or not isinstance(pages,list) or not pages or any(not isinstance(page,str) for page in pages) or len(set(pages))!=len(pages):raise ValueError('Invalid AE2 guide source inventory')
    if any(not page.startswith('assets/') or not page.endswith('.md') or prefix+page not in files for page in pages):raise ValueError('AE2 guide inventory references missing Markdown')
    if any(not files.get(prefix+name) for name in ('THIRD_PARTY.md','LICENSE-AE2-GUIDE.txt')):raise ValueError('Missing AE2 guide notice or license')
    files[prefix+'AE2-COMMUNITY-PAGES.json']=data

def create_extra(game,out,mods,root):
    # No automatic vendoring. Every exact file must be explicitly reviewed and documented.
    policy=root/'pack/extra-mods.json';entries={}
    if policy.is_file():
        data=json.loads(policy.read_bytes())
        if data.get('schema')!=1 or not isinstance(data.get('mods'),dict):raise ValueError('Invalid extra mods policy')
        tracked=set(run('git','-C',str(root),'ls-files','-z','pack/extra-mod-licenses').split('\0')) if data['mods'] else set()
        for n,item in data['mods'].items():
            if len(safe_path(n).parts)!=1 or n==OWN or n not in mods or not isinstance(item,dict) or item.get('sha512')!=mods[n]['sha512']:raise ValueError('Extra mod is not explicitly pinned: '+n)
            if not isinstance(item.get('permission'),str) or not item['permission'].startswith('https://') or not isinstance(item.get('license'),str) or not item['license'].strip():raise ValueError('Missing reviewed redistribution basis: '+n)
            if n.lower().startswith('ftb-'):raise ValueError('FTB binaries excluded until separate written permission is reviewed')
            docs=item.get('notices')
            if not isinstance(docs,list) or not docs or any(not isinstance(x,str) or len(safe_path(x).parts)!=1 for x in docs) or len(set(docs))!=len(docs):raise ValueError('License notice files required: '+n)
            prefix='.meridian-updater/extra-licenses/'+n+'/'
            entries[prefix+'redistribution.json']=json.dumps(item,indent=2,ensure_ascii=False).encode()
            for doc in docs:
                p=root/'pack/extra-mod-licenses'/n/doc
                if p.relative_to(root).as_posix() not in tracked or not p.is_file() or p.is_symlink() or not p.resolve().is_relative_to(root.resolve()) or doc=='redistribution.json':raise ValueError('Missing reviewed notice: '+doc)
                entries[prefix+doc]=p.read_bytes()
            if sha(game/'mods'/n)!=item['sha512']:raise ValueError('Extra JAR hash differs: '+n)
            entries['mods/'+n]=(game/'mods'/n).read_bytes()
    with zipfile.ZipFile(out/EXTRA,'w',zipfile.ZIP_DEFLATED) as z:
        for name,b in sorted(entries.items()):z.writestr(name,b)
    return {'sha512':sha(out/EXTRA),'files':{n:hashlib.sha512(b).hexdigest() for n,b in entries.items()}}

def extra_selected(m,side):
    if not m.get('extra'):return {}
    ss=m.get('server_mods') or []
    return {name:h for name,h in m['extra']['files'].items() if side=='client' or (name.split('/')[1] if name.startswith('mods/') else name.split('/')[2]) in ss}

def build(game,out,tag,server=None,bootstrap_exe=None):
    from qa import verify_offline,render_recipe_fixes,recipe_fixes,expert_recipes
    if not TAG.fullmatch(tag):raise ValueError('Expected vMAJOR.MINOR.PATCH')
    stable_version(tag)
    verify_offline()
    if run('git','-C',str(ROOT),'status','--porcelain','--untracked-files=no'):raise ValueError('Release requires a clean tracked checkout')
    commit=run('git','-C',str(ROOT),'rev-parse','HEAD')
    mods=mods_csv(ROOT/'pack/mods.csv');actual={p.name for p in (game/'mods').glob('*.jar')}
    if actual!=set(mods):raise ValueError('Installed mods differ from lockfile; close/disarm QA and reconcile JARs')
    for name,row in mods.items():
        if sha(game/'mods'/name)!=row['sha512']:raise ValueError('Mod SHA-512 mismatch: '+name)
    server_mods=None
    if server is not None:
        server_mods=sorted(p.name for p in (server/'mods').glob('*.jar'))
        if not server_mods or OWN not in server_mods or any(n not in mods or sha(server/'mods'/n)!=mods[n]['sha512'] for n in server_mods):raise ValueError('Dedicated server subset must match the pinned client mods')
    tracked=[n for n in run('git','-C',str(ROOT),'ls-files','-z','config/ftbquests/quests','resourcepacks/Meridian-RU').split('\0') if n]
    if not tracked or 'resourcepacks/Meridian-RU/pack.mcmeta' not in tracked:raise ValueError('Full resource pack checkout required')
    files={name:(ROOT/name).read_bytes() for name in tracked if managed(name)}
    include_guide_inventory(files,ROOT)
    files[SCRIPT]=render_recipe_fixes(recipe_fixes(),expert_recipes()['remove']).encode()
    files['mods/'+OWN]=(game/'mods'/OWN).read_bytes()
    out.mkdir(parents=True,exist_ok=False)
    with zipfile.ZipFile(out/PAYLOAD,'w',zipfile.ZIP_DEFLATED) as z:
        for name,data in sorted(files.items()):z.writestr(name,data)
    extra=create_extra(game,out,mods,ROOT)
    m=validate({'schema':1,'extra':extra,'tag':tag,'commit':commit,'minecraft':'1.21.1','neoforge':'21.1.268','payload_sha512':sha(out/PAYLOAD),'files':{k:hashlib.sha512(v).hexdigest() for k,v in files.items()},'mods':mods,'server_mods':server_mods})
    write(out/META,json.dumps(m,indent=2,ensure_ascii=False).encode())
    # Bootstrap contains no tokens, game binaries, or account data.
    if bootstrap_exe is not None and (not bootstrap_exe.is_file() or bootstrap_exe.name!='MeridianStart.exe'):raise ValueError('Provide the locally built MeridianStart.exe')
    with zipfile.ZipFile(out/'meridian-bootstrap.zip','w',zipfile.ZIP_DEFLATED) as z:
        z.write(Path(__file__),'distribution.py')
        if bootstrap_exe is not None:z.write(bootstrap_exe,'MeridianStart.exe')
        z.writestr('install.cmd','@echo off\r\nif "%~1"=="" (\r\n  py -3 "%~dp0distribution.py" gui\r\n) else (\r\n  py -3 "%~dp0distribution.py" setup %*\r\n)\r\nif errorlevel 1 pause\r\n')
        z.writestr('setup-hook.cmd','@echo off\r\npy -3 "%~dp0distribution.py" setup %*\r\n')
        z.writestr('README.txt','Public releases: no GitHub account or gh required. Double-click MeridianStart.exe (if included) or install.cmd (Python 3.10+). Select a public release repository URL, your existing Minecraft folder and launcher. Update checks and installs the pack; Play updates then passes the selected profile to supported launchers or opens the existing launcher. Minecraft installation/login remain in the existing launcher. Optional legacy pre-launch hook: setup-hook.cmd --instance "path to MultiMC/Prism instance".\r\n')
    print('Release prepared:',tag,commit,len(files),'managed files;',len(mods),'pinned mods')

def extract(payload,m,stage):
    extract_checked(payload,m['payload_sha512'],m['files'],stage)

def extract_extra(payload,m,stage):
    validate(m)
    extra=m.get('extra')
    if extra is None:raise ValueError('Unexpected extra archive')
    extract_checked(payload,extra['sha512'],extra['files'],stage)

def extract_checked(payload,digest,files,stage):
    if sha(payload)!=digest:raise ValueError('Release ZIP checksum mismatch')
    with zipfile.ZipFile(payload) as z:
        names=z.namelist()
        if len(names)!=len(set(names)) or set(names)!=set(files):raise ValueError('Unexpected ZIP entries')
        if sum(x.file_size for x in z.infolist())>300*1024*1024:raise ValueError('Release too large')
        for name,h in files.items():
            data=z.read(name)
            if hashlib.sha512(data).hexdigest()!=h:raise ValueError('Payload file hash mismatch: '+name)
            write(dest(stage,name),data)

def download(url,path):
    # Only public official Modrinth endpoints; never forward GitHub credentials.
    req=urllib.request.Request(url,headers={'User-Agent':'Meridian-Distribution/1.0'})
    with urllib.request.urlopen(req,timeout=60,context=https_context()) as response, path.open('wb') as f:
        if not response.url.startswith('https://'):raise ValueError('Insecure download redirect')
        total=0
        while data:=response.read(1024*1024):
            total+=len(data)
            if total>300*1024*1024:raise ValueError('Mod too large')
            f.write(data)

def fetch_mod(name,row,path):
    source=alternative(name,row) or row['source']
    path.parent.mkdir(parents=True,exist_ok=True)
    if source.startswith('https://github.com/'):
        # Only exact URLs in the locally verified ALTERNATIVES table reach this branch.
        match=re.fullmatch(r'https://github\.com/([^/]+/[^/]+)/releases/download/([^/]+)/([^/]+)',source)
        if not match or alternative(name,row)!=source:raise ValueError('Unapproved GitHub binary source')
        repo,tag,asset=match.groups()
        class AuthorRedirect(urllib.request.HTTPRedirectHandler):
            def redirect_request(self,req,fp,code,msg,headers,newurl):
                p=urllib.parse.urlsplit(asset_url(newurl))
                if p.hostname=='github.com' and newurl!=source:raise ValueError('Unexpected author release redirect')
                return super().redirect_request(req,fp,code,msg,headers,newurl)
        opener=urllib.request.build_opener(AuthorRedirect(),urllib.request.HTTPSHandler(context=https_context()))
        with opener.open(urllib.request.Request(source,headers={'User-Agent':'Meridian-Distribution/2.0'}),timeout=60) as response,path.open('wb') as f:
            asset_url(response.geturl());total=0
            while data:=response.read(1024*1024):
                total+=len(data)
                if total>300*1024*1024:raise ValueError('Mod too large')
                f.write(data)
    else:
        match=MODRINTH.fullmatch(source)
        if not match:raise ValueError('Install this exact approved CurseForge file first: '+name+' '+row['source'])
        u='https://api.modrinth.com/v2/version/'+match[2]
        with urllib.request.urlopen(urllib.request.Request(u,headers={'User-Agent':'Meridian-Distribution/1.0'}),timeout=30,context=https_context()) as f:r=json.load(f)
        files=[f for f in r['files'] if f.get('hashes',{}).get('sha512')==row['sha512'] and f.get('filename')==name]
        if r.get('project_id')!=match[1] or len(files)!=1 or not files[0]['url'].startswith('https://cdn.modrinth.com/'):raise ValueError('Official mod metadata mismatch: '+name)
        download(files[0]['url'],path)
    if sha(path)!=row['sha512']:raise ValueError('Downloaded mod checksum mismatch: '+name)

def ftb_import_zip(path):
    """References only: CurseForge App retrieves FTB JARs directly, not GitHub."""
    manifest={'minecraft':{'version':'1.21.1','modLoaders':[{'id':'neoforge-21.1.268','primary':True}]},
      'manifestType':'minecraftModpack','manifestVersion':1,'name':'Meridian FTB dependencies','version':'1.0.0','author':'Kwerd-u',
      'files':[{'projectID':p,'fileID':f,'required':True} for p,f in FTB_FILES.values()],'overrides':'overrides'}
    with zipfile.ZipFile(path,'x',zipfile.ZIP_DEFLATED) as z:
        z.writestr('manifest.json',json.dumps(manifest,indent=2))
        z.writestr('overrides/','')


def stable_version(tag):
    if '-' in tag:raise ValueError('Pre-release tags are not supported in the stable channel')
    return tuple(map(int,tag[1:].split('.')))

def read_state(game):
    p=dest(game,STATE)
    if not p.exists():return None
    return validate(json.loads(p.read_bytes()))

def update_files(game,m,stage,payload=None,side='client',extra_payload=None):
    validate(m);old=read_state(game)
    version=stable_version(m['tag'])
    if old and (version<stable_version(old['tag']) or version==stable_version(old['tag']) and old!=m):raise ValueError('Refusing downgrade or changed assets under an already installed release tag');
    if (game/'.meridian-qa'/'active.json').exists() or (game/'mods/meridianprobe-1.0.0.jar').exists():raise ValueError('Disarm QA with game closed before updating')
    def selected(manifest):
        if side=='server' and not manifest.get('server_mods'):raise ValueError('Release has no verified dedicated-server mod subset')
        mods=manifest['mods'] if side=='client' else {k:manifest['mods'][k] for k in manifest['server_mods']}
        return {**{k:v for k,v in manifest['files'].items() if side=='client' or not k.startswith('resourcepacks/')},**{'mods/'+k:v['sha512'] for k,v in mods.items()},**extra_selected(manifest,side)}
    expected=selected(m)
    previous={} if old is None else selected(old)
    obsolete={k for k in previous if k not in expected}
    actual={p.name for p in (game/'mods').glob('*.jar')}
    unknown=actual-{Path(k).name for k in expected if k.startswith('mods/')}-{Path(k).name for k in obsolete if k.startswith('mods/')}
    if unknown:raise ValueError('Unexpected JARs; no files changed: '+', '.join(sorted(unknown)))
    for name in obsolete:
        p=dest(game,name)
        if p.exists() and sha(p)!=previous[name]:raise ValueError('Locally edited obsolete file: '+name)
    changed={k:h for k,h in expected.items() if not (p:=dest(game,k)).is_file() or sha(p)!=h}
    extras=extra_selected(m,side)
    manual=[m['mods'][Path(k).name]['source']+' ('+Path(k).name+')' for k in changed if k.startswith('mods/') and k not in m['files'] and k not in extras and CURSE.fullmatch(m['mods'][Path(k).name]['source']) and alternative(Path(k).name,m['mods'][Path(k).name]) is None]
    if manual:
        hint='\n\nFTB: импортируйте профиль с четырьмя закреплёнными файлами в CurseForge App: https://github.com/Kwerd-u/meridian-start/releases/latest/download/meridian-ftb-import.zip' if any(name in x for name in FTB_FILES for x in manual) else ''
        raise ValueError('Install exact CurseForge files before updating:\n'+'\n'.join(manual)+hint)
    if not changed and not obsolete:
        if old!=m:write(dest(game,STATE),json.dumps(m).encode())
        return 0
    if any(k in m['files'] for k in changed):
        if payload is None:raise ValueError('Managed payload required')
        extract(payload,m,stage)
    if any(k in extras for k in changed):
        if extra_payload is None:raise ValueError('Extra mods payload required')
        extract_extra(extra_payload,m,stage)
    for name,h in changed.items():
        if name not in m['files'] and name not in extras:fetch_mod(Path(name).name,m['mods'][Path(name).name],dest(stage,name))
        if sha(dest(stage,name))!=h:raise ValueError('Staged checksum mismatch')
    # No live files changed until EVERY requested file is staged and verified.
    backup=game/'.meridian-updater'/'backups'/uuid.uuid4().hex;backed=[];written=[]
    try:
        for name in sorted(set(changed)|obsolete):
            p=dest(game,name)
            if p.exists():
                b=dest(backup,name);b.parent.mkdir(parents=True,exist_ok=True);shutil.copy2(p,b);backed.append(name)
        for name in sorted(changed):
            p=dest(game,name);write(p,dest(stage,name).read_bytes());written.append(name)
        for name in sorted(obsolete):
            p=dest(game,name)
            if p.exists():p.unlink();written.append(name)
        write(dest(game,STATE),json.dumps(m).encode())
    except BaseException:
        for name in reversed(written):
            p=dest(game,name)
            if name in backed:write(p,dest(backup,name).read_bytes())
            else:p.unlink(missing_ok=True)
        raise
    return len(changed)+len(obsolete)

def lock(game):
    # Exclusive directory also survives a crashed updater; never clear another running updater.
    path=dest(game,'.meridian-updater/lock');path.parent.mkdir(parents=True,exist_ok=True)
    path.mkdir();return path

def update(game,repo,side='client',channel='public'):
    repository(repo)
    if channel=='private':private(repo)
    elif channel!='public':raise ValueError('Unknown release channel')
    if not game.is_dir():raise ValueError('Existing game/instance directory required')
    l=lock(game)
    try:
        with tempfile.TemporaryDirectory(dir=l.parent) as tmp:
            t=Path(tmp)
            if channel=='private':
                release=json.loads(run('gh','release','view','--repo',repo,'--json','tagName,isDraft,isPrerelease'))
                tag=release.get('tagName','')
                if not TAG.fullmatch(tag) or release.get('isDraft') is not False or release.get('isPrerelease') is not False:raise ValueError('Latest release is not a stable version')
                stable_version(tag);run('gh','release','download',tag,'--repo',repo,'--pattern',META,'--dir',str(t))
            else:tag=public_asset(repo,META,t/META)
            m=validate(json.loads((t/META).read_bytes()));stable_version(m['tag'])
            if tag is not None and m['tag']!=tag:raise ValueError('Manifest tag mismatch')
            # Pin the archive to the tag read in the manifest, not moving latest.
            if any((side=='client' or not k.startswith('resourcepacks/')) and (not (p:=dest(game,k)).is_file() or sha(p)!=h) for k,h in m['files'].items()):
                if channel=='private':run('gh','release','download',m['tag'],'--repo',repo,'--pattern',PAYLOAD,'--dir',str(t))
                else:public_asset(repo,PAYLOAD,t/PAYLOAD,m['tag'])
            if any(not (p:=dest(game,k)).is_file() or sha(p)!=h for k,h in extra_selected(m,side).items()):
                if channel=='private':run('gh','release','download',m['tag'],'--repo',repo,'--pattern',EXTRA,'--dir',str(t))
                else:public_asset(repo,EXTRA,t/EXTRA,m['tag'])
            n=update_files(game,m,t/'stage',t/PAYLOAD if (t/PAYLOAD).exists() else None,side,t/EXTRA if (t/EXTRA).exists() else None)
            print('Meridian',m['tag'],'updated files:',n)
            return m['tag'],n
    finally:l.rmdir()

def profile_version(instance):
    p=instance/'mmc-pack.json'
    components=json.loads(p.read_bytes()).get('components',[])
    if not any(c.get('uid')=='net.minecraft' and c.get('version')=='1.21.1' for c in components) or not any(str(c.get('uid','')).startswith('net.neoforged') and c.get('version')=='21.1.268' for c in components):raise ValueError('Install Minecraft 1.21.1 + NeoForge 21.1.268 in the profile first')

def configure_ru(game):
    # Only the pack-related keys, once at setup. Do not copy the owner's options.txt.
    options=dest(game,'options.txt');ipn=dest(game,'config/inventoryprofilesnext/inventoryprofiles.json')
    lines=options.read_text(encoding='utf-8-sig').splitlines() if options.exists() else []
    old=next((x.split(':',1)[1] for x in lines if x.startswith('resourcePacks:')),'[]');packs=json.loads(old)
    if not isinstance(packs,list) or not all(isinstance(x,str) for x in packs):raise ValueError('Malformed resourcePacks in options.txt')
    builtins=['vanilla','mod_resources','moonlight:merged_pack'];packs=builtins+[p for p in packs if p not in (*builtins,'file/Meridian-RU')]+['file/Meridian-RU']
    def replace(key,value):
        for i,line in enumerate(lines):
            if line.startswith(key+':'):lines[i]=key+':'+value;return
        lines.append(key+':'+value)
    replace('lang','ru_ru');replace('resourcePacks',json.dumps(packs,ensure_ascii=False,separators=(',',':')))
    config=json.loads(ipn.read_bytes()) if ipn.exists() else {}
    if not isinstance(config,dict):raise ValueError('Invalid IPN configuration')
    auto=config.setdefault('AutoRefillSettings',{})
    if not isinstance(auto,dict):raise ValueError('Invalid IPN AutoRefillSettings')
    for key in ('auto_refill_enable_indicator_icons','auto_refill_enable_horbar_indicator_icons'):
        val=auto.get(key,{})
        if isinstance(val,bool):val={}
        if not isinstance(val,dict):raise ValueError('Invalid IPN setting: '+key)
        auto[key]={**val,'value':False}
    backup=game/'.meridian-updater'/'backups'/uuid.uuid4().hex;written=[];old={p:p.read_bytes() if p.exists() else None for p in (options,ipn)}
    try:
        for p,data in old.items():
            if data is not None:write(dest(backup,p.relative_to(game).as_posix()),data)
        for p,data in ((options,('\n'.join(lines)+'\n').encode()),(ipn,json.dumps(config,ensure_ascii=False,indent=2).encode())):write(p,data);written.append(p)
    except BaseException:
        for p in reversed(written):
            if old[p] is None:p.unlink(missing_ok=True)
            else:write(p,old[p])
        raise

def launcher_path(path):
    p=Path(path).expanduser().resolve()
    if not p.is_file() or (os.name=='nt' and p.suffix.lower()!='.exe'):raise ValueError('Select the existing launcher executable')
    return p

def utility_profile(selected):
    """Resolve either a game directory or the enclosing MultiMC/Prism instance."""
    selected=Path(selected).expanduser().resolve()
    instance=selected if (selected/'instance.cfg').is_file() else selected.parent if selected.name in ('.minecraft','minecraft') and (selected.parent/'instance.cfg').is_file() else None
    if instance is not None:
        profile_version(instance)
        game=instance/'.minecraft' if (instance/'.minecraft').is_dir() else instance/'minecraft'
        if selected!=instance and selected!=game.resolve():raise ValueError('Выбрана не папка игры данного профиля')
    else:game=selected
    if not game.is_dir() or (instance is None and not (game/'mods').is_dir()):raise ValueError('Выберите отдельную существующую папку игры (с mods) или профиль MultiMC/Prism')
    return game.resolve(),instance

def utility_launch_plan(exe,instance):
    """Only auto-launch a profile when the launcher's ordinary data root can be identified."""
    if exe is None:return [],False
    exe=launcher_path(exe);name=exe.stem.lower()
    config={'multimc':'multimc.cfg','prismlauncher':'prismlauncher.cfg'}.get(name)
    if config and instance is not None and instance.parent.name.lower()=='instances':
        root=instance.parent.parent;cfg=root/config
        if cfg.is_file():
            # A custom InstanceDir could make the same ID refer to a different profile.
            # Do not read accounts or other launcher credentials.
            found=re.findall(r'^InstanceDir=(.*)$',cfg.read_text(encoding='utf-8-sig',errors='strict'),re.M)
            if not found or found==['instances']:
                return [str(exe),'--dir',str(root),'--launch',instance.name],True
    return [str(exe)],False

def utility_settings_path():
    root=Path(os.environ.get('LOCALAPPDATA') or Path.home()/'.config')
    return root/'MeridianStart'/'settings.json'

def utility_settings(path):
    if not path.is_file():return {}
    data=json.loads(path.read_bytes())
    if not isinstance(data,dict):raise ValueError('Некорректные локальные настройки Meridian Start')
    settings={key:value for key,value in data.items() if key in ('repo','folder','launcher') and isinstance(value,str)}
    # First prototype pointed at a distribution repo that was never published.
    # Migrate only this exact previous default; keep user-selected repositories.
    if settings.get('repo','').strip().rstrip('/').lower() in (LEGACY_PUBLIC_REPO.lower(),('https://github.com/'+LEGACY_PUBLIC_REPO).lower()):
        settings['repo']='https://github.com/'+DEFAULT_REPO
    return settings

def utility_action(repo_value,folder,launcher,play,settings_path=None):
    repo=repository_link(repo_value);game,instance=utility_profile(folder)
    exe=launcher_path(launcher) if launcher else None
    if play and exe is None:raise ValueError('Для запуска игры выберите установленный лаунчер')
    command,direct=utility_launch_plan(exe,instance)
    if settings_path is not None:
        write(settings_path,json.dumps({'repo':'https://github.com/'+repo,'folder':str(Path(folder).resolve()),'launcher':str(exe) if exe else ''},ensure_ascii=False,indent=2).encode())
    tag,count=update(game,repo,channel='public')
    marker=dest(game,'.meridian-updater/player-configured.json')
    if not marker.exists() and not dest(game,'.meridian-updater/start.json').exists():
        configure_ru(game)
        write(marker,b'{}')
    if play:subprocess.Popen(command,cwd=exe.parent,shell=False)
    return tag,count,direct

def setup(instance,repo,channel='public',game_dir=None,launcher=None,launcher_args=()):
    repository(repo)
    if game_dir is not None:
        game=game_dir.resolve()
        if not game.is_dir() or not (game/'mods').is_dir():raise ValueError('Select an existing dedicated modded game directory with mods folder (1.21.1 / NeoForge 21.1.268)')
    else:
        if instance is None:raise ValueError('Use --instance or --game-dir')
        instance=instance.resolve();game=instance/'.minecraft'
        if not game.is_dir():game=instance/'minecraft'
        if not game.is_dir() or not (instance/'instance.cfg').is_file():raise ValueError('Select the MultiMC/Prism instance folder (instance.cfg)')
        profile_version(instance)
    if launcher_args and not launcher:raise ValueError('Launcher arguments require an existing launcher executable')
    exe=launcher_path(launcher) if launcher else None
    frozen=getattr(sys,'frozen',False)
    installer=dest(game,'.meridian-updater/'+('MeridianStart.exe' if frozen else 'distribution.py'))
    command_file=dest(game,'Meridian Start.cmd')
    command_data=(b'@echo off\r\n"%~dp0.meridian-updater\\MeridianStart.exe" start --instance "%~dp0."\r\nif errorlevel 1 pause\r\n' if frozen else b'@echo off\r\npy -3 "%~dp0.meridian-updater\\distribution.py" start --instance "%~dp0."\r\nif errorlevel 1 pause\r\n')
    if command_file.exists() and command_file.read_bytes()!=command_data:raise ValueError('Meridian Start.cmd already exists with different contents; not replacing it')
    update(game,repo,channel=channel)
    configure_ru(game)
    write(installer,Path(sys.executable if frozen else __file__).read_bytes())
    # Store only local launch settings, never read launch commands from a release.
    config={'repo':repo,'channel':channel,'launcher':str(exe) if exe else None,'args':list(launcher_args)}
    write(dest(game,'.meridian-updater/start.json'),json.dumps(config,ensure_ascii=False,indent=2).encode())
    # Relative paths work for Cyrillic and spaces; no interpolation of remote values into shell code.
    write(command_file,command_data)
    command=None
    if instance is not None and game_dir is None:
        command=('' if frozen else '"'+str(Path(sys.executable).resolve()).replace('\\','/')+'" ')+ '"'+str(installer).replace('\\','/')+'" update --repo '+repo+' --channel '+channel
        print('MultiMC/Prism: paste into Instance Settings > Custom Commands > Pre-launch command:')
        print(command)
    print('Or double-click in the game folder: Meridian Start.cmd' + (' (updates then opens the existing launcher)' if exe else ' (updates only)'))
    print('Russian language, Meridian-RU and disabled IPN arrows configured; other settings retained.')
    return command_file,command

def start(game):
    config=json.loads(dest(game,'.meridian-updater/start.json').read_bytes())
    args=config.get('args',[])
    if not isinstance(args,list) or not all(isinstance(s,str) and '\x00' not in s for s in args):raise ValueError('Invalid local launcher arguments')
    exe=launcher_path(config['launcher']) if config.get('launcher') else None
    if args and not exe:raise ValueError('No existing launcher configured')
    update(game,config['repo'],channel=config['channel'])
    if exe:subprocess.Popen([str(exe),*args],cwd=exe.parent,shell=False)
    else:print('Update complete; start your existing launcher normally.')

def publish(directory,repo,channel='private'):
    check_publish_repo(repo,channel);m=validate(json.loads((directory/META).read_bytes()))
    with tempfile.TemporaryDirectory() as t:
        extract(directory/PAYLOAD,m,Path(t))
        if m.get('extra') is not None:extract_extra(directory/EXTRA,m,Path(t))
    tag=m['tag'];paths=[str(directory/META),str(directory/PAYLOAD),str(directory/'meridian-bootstrap.zip')]
    if m.get('extra') is not None:paths.append(str(directory/EXTRA))
    run('gh','release','create',tag,*paths,'--repo',repo,'--draft','--title','Meridian '+tag,'--notes','Source commit: '+m['commit'])
    print(channel.capitalize()+' draft created; inspect then publish with: gh release edit '+tag+' --repo '+repo+' --draft=false --latest')

def build_bootstrap(out):
    if os.name!='nt':raise ValueError('Build the Windows executable on Windows')
    import importlib.metadata
    if importlib.metadata.version('truststore')!=TRUSTSTORE_VERSION:raise ValueError('Install truststore=='+TRUSTSTORE_VERSION+' before building the EXE')
    out.mkdir(parents=True,exist_ok=False)
    subprocess.run([sys.executable,'-m','PyInstaller','--onefile','--collect-submodules','truststore','--name','MeridianStart','--exclude-module','qa','--exclude-module','verify','--distpath',str(out/'dist'),'--workpath',str(out/'work'),'--specpath',str(out),str(Path(__file__).resolve())],check=True)
    path=out/'dist'/'MeridianStart.exe'
    if not path.is_file():raise ValueError('Windows executable not created')
    print('Standalone updater:',path)

def setup_gui():
    import tkinter as tk
    from tkinter import ttk,filedialog,messagebox
    import queue,threading
    ui=tk.Tk();ui.title('Meridian Start');ui.geometry('760x420');ui.minsize(630,400);ui.columnconfigure(1,weight=1)
    settings_path=utility_settings_path()
    try:settings=utility_settings(settings_path)
    except (OSError,ValueError) as e:
        settings={};messagebox.showwarning('Meridian Start','Локальные настройки не прочитаны: '+str(e))
    folder=tk.StringVar(value=settings.get('folder',''));launcher=tk.StringVar(value=settings.get('launcher',''));repo=tk.StringVar(value=settings.get('repo','https://github.com/'+DEFAULT_REPO))
    status=tk.StringVar(value='Выберите отдельный установленный профиль Minecraft 1.21.1 / NeoForge 21.1.268. Игра должна быть закрыта.')
    ttk.Label(ui,text='Meridian Start',font=('Segoe UI',18,'bold')).grid(row=0,column=0,columnspan=3,padx=16,pady=14,sticky='w')
    ttk.Label(ui,text='GitHub-ссылка').grid(row=1,column=0,padx=12,pady=6,sticky='w')
    entry=ttk.Entry(ui,textvariable=repo);entry.grid(row=1,column=1,columnspan=2,padx=12,sticky='ew');inputs=[entry]
    def field(row,label,var,choose):
        ttk.Label(ui,text=label).grid(row=row,column=0,padx=12,pady=6,sticky='w')
        entry=ttk.Entry(ui,textvariable=var);entry.grid(row=row,column=1,padx=8,sticky='ew')
        browse=ttk.Button(ui,text='Обзор',command=choose);browse.grid(row=row,column=2,padx=12);inputs.extend((entry,browse))
    def directory():
        v=filedialog.askdirectory();folder.set(v or folder.get())
    def executable():
        v=filedialog.askopenfilename(filetypes=[('Launcher executable','*.exe')]);launcher.set(v or launcher.get())
    field(2,'Папка Minecraft',folder,directory);field(3,'Лаунчер (.exe)',launcher,executable)
    ttk.Label(ui,text='Скачивайте сборки только из доверенных репозиториев: моды содержат исполняемый код. GitHub-аккаунт не нужен. Лаунчер отвечает за версию игры и игровой аккаунт.',wraplength=700).grid(row=4,column=0,columnspan=3,padx=16,pady=10,sticky='w')
    ttk.Label(ui,textvariable=status,wraplength=700).grid(row=6,column=0,columnspan=3,padx=16,pady=12,sticky='w')
    progress=ttk.Progressbar(ui,mode='indeterminate');progress.grid(row=7,column=0,columnspan=3,padx=16,pady=5,sticky='ew')
    buttons=ttk.Frame(ui);buttons.grid(row=5,column=0,columnspan=3,pady=8)
    results=queue.Queue();busy=[False];played=[False]
    def action(play):
        if busy[0]:return
        if not folder.get().strip():messagebox.showerror('Meridian Start','Выберите папку Minecraft.');return
        if play and not launcher.get().strip():messagebox.showerror('Meridian Start','Выберите существующий лаунчер.');return
        selected=folder.get().strip();exe=launcher.get().strip();repo_name=repo.get().strip()
        try:
            chosen={'repo':'https://github.com/'+repository_link(repo_name),'folder':str(Path(selected).resolve()),'launcher':str(launcher_path(exe)) if exe else ''}
        except (OSError,ValueError) as e:messagebox.showerror('Meridian Start',str(e));return
        try:saved=utility_settings(settings_path)
        except (OSError,ValueError):saved={}
        if chosen!=saved or played[0]:
            if not messagebox.askokcancel('Meridian Start','Подтвердите, что выбранная папка принадлежит отдельной сборке, игра закрыта и вы доверяете источнику модов.'):return
            played[0]=False
        busy[0]=True
        for widget in (*inputs,update_button,play_button):widget.configure(state='disabled')
        progress.start(12);status.set('Проверка релиза, контроль хешей и обновление…')
        def worker():
            try:results.put((True,play,utility_action(repo_name,selected,exe,play,settings_path)))
            except Exception as e:results.put((False,play,tls_problem(e)))
        threading.Thread(target=worker,daemon=True).start();ui.after(200,poll)
    def poll():
        try:ok,play,result=results.get_nowait()
        except queue.Empty:ui.after(200,poll);return
        busy[0]=False
        for widget in (*inputs,update_button,play_button):widget.configure(state='normal')
        progress.stop()
        if not ok:
            status.set('Операция не завершена. Игра не запущена.')
            # Long lists of missing pinned mods can be copied into an ordinary browser.
            error=tk.Toplevel(ui);error.title('Meridian Start: ошибка');error.geometry('750x390')
            text=tk.Text(error,wrap='word');text.pack(fill='both',expand=True,padx=10,pady=10);text.insert('1.0',result);text.configure(state='disabled')
            ttk.Button(error,text='Закрыть',command=error.destroy).pack(pady=5);return
        tag,count,direct=result
        if play:played[0]=True
        status.set(f'Сборка {tag}. Изменено файлов: {count}. '+('Команда запуска профиля передана лаунчеру.' if play and direct else 'Лаунчер открыт; выберите нужный профиль.' if play else 'Обновление завершено.'))
    update_button=ttk.Button(buttons,text='Обновить',command=lambda:action(False));update_button.pack(side='left',padx=8)
    play_button=ttk.Button(buttons,text='Играть',command=lambda:action(True));play_button.pack(side='left',padx=8)
    def closing():
        if busy[0]:messagebox.showinfo('Meridian Start','Дождитесь завершения загрузки и применения файлов.');return
        ui.destroy()
    ui.protocol('WM_DELETE_WINDOW',closing);ui.mainloop()

def network_check(repo,check_sources=False):
    repo=repository_link(repo)
    with tempfile.TemporaryDirectory() as t:
        path=Path(t)/META;tag=public_asset(repo,META,path);m=validate(json.loads(path.read_bytes()))
        if tag is not None and tag!=m['tag']:raise ValueError('Manifest tag mismatch')
        if check_sources:
            verified=0
            for name,row in m['mods'].items():
                if alternative(name,row):fetch_mod(name,row,Path(t)/name);verified+=1
            if verified!=len(ALTERNATIVES):raise ValueError('Not all expected exact official alternatives were present')
            print('Exact official alternative downloads verified:',verified)
    print('HTTPS verified; public manifest:',repo,m['tag'])

def main():
    if len(sys.argv)==1 and getattr(sys,'frozen',False):setup_gui();return
    p=argparse.ArgumentParser();p.add_argument('action',choices=['build','publish','setup','update','start','bootstrap','gui','network-check','source-check','ftb-import']);p.add_argument('--repo',default=DEFAULT_REPO);p.add_argument('--channel',choices=['public','private']);p.add_argument('--game-dir',type=Path);p.add_argument('--launcher',type=Path);p.add_argument('--launcher-arg',action='append',default=[]);p.add_argument('--instance',type=Path);p.add_argument('--tag');p.add_argument('--bootstrap-exe',type=Path);p.add_argument('--server-instance',type=Path);p.add_argument('--side',choices=['client','server'],default='client');p.add_argument('--out',type=Path);a=p.parse_args()
    if getattr(sys,'frozen',False) and a.action in ('build','publish','bootstrap'):raise ValueError('Owner tooling is not bundled in the player executable')
    if a.action=='gui':setup_gui()
    elif a.action in ('network-check','source-check'):network_check(a.repo,a.action=='source-check')
    elif a.action=='ftb-import':
        if not a.out:raise ValueError('ftb-import requires --out ZIP file')
        ftb_import_zip(a.out.resolve())
    elif a.action=='bootstrap':
        if not a.out:raise ValueError('bootstrap requires --out')
        build_bootstrap(a.out.resolve())
    elif a.action=='build':
        from qa import locate,default_instance
        if not a.tag or not a.out:raise ValueError('build requires --tag and --out')
        build(locate(a.instance or default_instance()),a.out.resolve(),a.tag,a.server_instance.resolve() if a.server_instance else None,a.bootstrap_exe.resolve() if a.bootstrap_exe else None)
    elif a.action=='publish':
        if not a.out:raise ValueError('publish requires --out')
        publish(a.out.resolve(),a.repo,a.channel or 'private')
    elif a.action=='setup':
        if bool(a.instance)==bool(a.game_dir):raise ValueError('setup requires exactly one of --instance or --game-dir')
        setup(a.instance,a.repo,a.channel or 'public',a.game_dir,a.launcher,a.launcher_arg)
    elif a.action=='start':
        if not a.instance:raise ValueError('start requires the game directory')
        start(a.instance.resolve())
    else:
        path=a.instance or os.environ.get('INST_MC_DIR')
        if not path:raise ValueError('Launch via configured profile or specify --instance <.minecraft>')
        update(Path(path).resolve(),a.repo,a.side,a.channel or 'public')

if __name__=='__main__':
    try:main()
    except (ValueError,OSError,RuntimeError,subprocess.SubprocessError) as e:
        print('Meridian NOT UPDATED:',tls_problem(e) if not isinstance(e,subprocess.SubprocessError) else 'gh/git failed; check your authorization or network',file=sys.stderr);sys.exit(1)
