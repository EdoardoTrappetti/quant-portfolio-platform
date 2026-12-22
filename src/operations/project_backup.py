"""Create and verify a local project/data archive, excluding credentials and environments."""
import argparse
from contextlib import closing
from datetime import datetime, timezone
import fcntl
import hashlib
import io
import json
import os
from pathlib import Path
import re
import sqlite3
import subprocess
import tarfile
import tempfile
from urllib.parse import quote, quote_plus
from dotenv import dotenv_values

ROOT = Path(__file__).resolve().parents[2]
SKIP_DIRS = {'.git', '.tools', '.local_share', '.cloud_runtime', '__pycache__',
             '.pytest_cache', '.mypy_cache', 'backups', 'node_modules'}
TOKEN = re.compile(rb'(?:gh[pousr]_[A-Za-z0-9]{30,}|github_pat_[A-Za-z0-9_]{40,}|sk-proj-[A-Za-z0-9_-]{35,})')
QUERY = re.compile(rb'(?i)((?:api[_-]?key|access[_-]?token|authtoken|password)=)[A-Za-z0-9_%+/.~-]{20,}')
BINARY = {'.pdf','.png','.sqlite','.sqlite3','.db','.xls','.xlsx','.zip','.gz','.raw'}
TEXT = {'.py','.md','.txt','.json','.csv','.html','.log','.toml','.yml','.yaml','.sql','.svg','.css','.gitignore'}


def excluded(path):
    p=Path(path)
    if any(x in SKIP_DIRS or x.startswith(('.venv','venv-')) for x in p.parts):return True
    name=p.name.lower()
    return (name.startswith('.env') and name!='.env.example' or name=='.ds_store'
            or name in ('secrets.toml','credentials.json','token.json','tokens.json')
            or p.suffix.lower() in ('.pem','.key','.p12','.pfx','.pyc','.lock','.tmp')
            or name.endswith(('-wal','-shm','-journal')))


def secret_values(root):
    """Use local values only to detect/redact them; never print or serialize them."""
    root=Path(root);values=set()
    env=root/'.env'
    if env.is_file():
        for key,value in dotenv_values(env,interpolate=False).items():
            if value and re.search(r'key|token|secret|password|credential',key,re.I):values.add(value)
    path=root/'.local_share/ngrok.yml'
    if path.is_file():
        try:
            record=json.loads(path.read_text())
            token=record.get('agent',record).get('authtoken')
            if token:values.add(token)
        except json.JSONDecodeError:
            for token in re.findall(r'authtoken:\s*[\"\']?([^\s\"\']+)',path.read_text()):values.add(token)
    path=root/'.streamlit/secrets.toml'
    if path.is_file():
        import tomllib
        def visit(value):
            if isinstance(value,dict):
                for key,v in value.items():
                    if isinstance(v,str) and re.search(r'key|token|secret|password|credential',key,re.I):values.add(v)
                    else:visit(v)
        visit(tomllib.loads(path.read_text()))
    expanded=set()
    for value in values:
        if len(value)>=8:
            expanded.update(v.encode() for v in (value,quote(value,safe=''),quote_plus(value)))
    return sorted(expanded,key=len,reverse=True)


def scrub(raw,secrets):
    for value in secrets:raw=raw.replace(value,b'[REDACTED]')
    raw=TOKEN.sub(b'[REDACTED]',raw)
    return QUERY.sub(lambda m:m.group(1)+b'[REDACTED]',raw)


def candidates(root):
    root=Path(root)
    for directory,dirs,names in os.walk(root,followlinks=False):
        base=Path(directory)
        dirs[:]=sorted(d for d in dirs if not excluded((base/d).relative_to(root)) and not (base/d).is_symlink())
        for name in sorted(names):
            p=base/name;rel=p.relative_to(root)
            if not excluded(rel) and not p.is_symlink():yield p


def sha(raw):return hashlib.sha256(raw).hexdigest()


def file_sha(path):
    h=hashlib.sha256()
    with Path(path).open('rb') as stream:
        for chunk in iter(lambda:stream.read(1024*1024),b''):h.update(chunk)
    return h.hexdigest()


def stable_read(path):
    for _ in range(3):
        before=path.stat();raw=path.read_bytes();after=path.stat()
        if (before.st_mtime_ns,before.st_size)==(after.st_mtime_ns,after.st_size):return raw,after
    raise ValueError('File in modifica durante il backup: '+path.name)


def verify(archive,manifest):
    manifest=json.loads(Path(manifest).read_text());archive=Path(archive)
    if file_sha(archive)!=manifest['archive_sha256']:raise ValueError('Checksum archivio non valida')
    expected={f['path']:f for f in manifest['files']};seen=set()
    with tarfile.open(archive,'r:gz') as tar:
        for member in tar:
            p=Path(member.name)
            if not member.isfile() or p.is_absolute() or '..' in p.parts or member.name in seen:
                raise ValueError('Elemento archivio non sicuro o duplicato')
            if member.name not in expected:raise ValueError('File inatteso nel backup')
            with tar.extractfile(member) as stream:
                digest=hashlib.sha256();size=0
                for chunk in iter(lambda:stream.read(1024*1024),b''):digest.update(chunk);size+=len(chunk)
            row=expected[member.name]
            if digest.hexdigest()!=row['sha256'] or size!=row['bytes']:raise ValueError('Contenuto backup non valido: '+member.name)
            seen.add(member.name)
    if seen!=set(expected):raise ValueError('Backup incompleto')
    return {'verified':True,'files':len(seen),'archive':str(archive)}


def create(root=ROOT,*,output,extra_inputs=()):
    root=Path(root).resolve();output=Path(output).resolve()
    if output==root or root in output.parents:raise ValueError('Salvare il backup fuori dal progetto')
    output.mkdir(parents=True,exist_ok=False,mode=0o700)
    archive=output/'project-backup.tar.gz';partial=output/'project-backup.partial'
    files=[];skipped=[];secrets=secret_values(root)
    external=[]
    for i,value in enumerate(extra_inputs,1):
        p=Path(value)
        if p.is_symlink() or excluded(p.name) or not p.is_file():
            raise ValueError('Input esterno non ammesso: '+p.name)
        external.append((p.resolve(),f'external_inputs/{i:02d}/'+p.name))
    head=subprocess.run(['git','-C',str(root),'rev-parse','HEAD'],capture_output=True,text=True).stdout.strip() or None
    # The same lock is held by the dashboard data-refresh worker.
    lock_path=root/'data/processed/frontend_ready/site_update/update.lock'
    lock_path.parent.mkdir(parents=True,exist_ok=True)
    with lock_path.open('a') as lock:
        try:fcntl.flock(lock,fcntl.LOCK_SH|fcntl.LOCK_NB)
        except BlockingIOError:raise ValueError('Aggiornamento dati in corso: riprovare al termine')
        with tempfile.TemporaryDirectory(dir=output) as temp, tarfile.open(partial,'w:gz',compresslevel=6) as tar:
            sources=[(p,str(p.relative_to(root))) for p in candidates(root)]+external
            for path,relative in sources:
                snapshot=False
                if path.suffix in ('.sqlite','.sqlite3','.db'):
                    dest=Path(temp)/'database.sqlite'
                    if dest.exists():dest.unlink()
                    with closing(sqlite3.connect(path.as_uri()+'?mode=ro',uri=True,timeout=30)) as src,closing(sqlite3.connect(dest)) as dst:
                        src.backup(dst)
                        if dst.execute('PRAGMA quick_check').fetchone()!=('ok',):raise ValueError('Database non integro: '+relative)
                    raw=dest.read_bytes();stat=path.stat();snapshot=True
                else:raw,stat=stable_read(path)
                clean=scrub(raw,secrets)
                redacted=clean!=raw
                if redacted:
                    try:
                        raw.decode('utf-8')
                        text=path.suffix.lower() not in BINARY and (path.suffix.lower() in TEXT or b'\x00' not in raw)
                    except UnicodeDecodeError:text=False
                    if not text:
                        skipped.append({'path':relative,'reason':'credential_in_binary'})
                        continue
                if scrub(clean,secrets)!=clean:raise ValueError('Credenziale non rimossa: '+relative)
                info=tarfile.TarInfo(relative);info.size=len(clean);info.mtime=stat.st_mtime;info.mode=0o600
                tar.addfile(info,io.BytesIO(clean))
                files.append({'path':relative,'sha256':sha(clean),'bytes':len(clean),'redacted':redacted,'sqlite_snapshot':snapshot})
    partial.chmod(0o600);partial.replace(archive)
    manifest={'schema_version':1,'created_at':datetime.now(timezone.utc).isoformat(),'git_commit':head,
              'archive_sha256':file_sha(archive),'files':files,'skipped':skipped,
              'credential_files_excluded':True,'external_sources':[{'source':str(p),'archived_as':name} for p,name in external],'consistency':'SQLite online backups; stable individual file reads; dashboard refresh locked'}
    manifest_path=output/'manifest.json';manifest_path.write_text(json.dumps(manifest,indent=2)+'\n');manifest_path.chmod(0o600)
    result=verify(archive,manifest_path)
    report={**result,'megabytes':round(archive.stat().st_size/1e6,2),'redacted_files':sum(f['redacted'] for f in files),
            'excluded_binary_files':len(skipped),'git_commit':head,'manifest':str(manifest_path)}
    p=output/'report.json';p.write_text(json.dumps(report,indent=2)+'\n');p.chmod(0o600)
    return report


def main():
    p=argparse.ArgumentParser(description=__doc__);sub=p.add_subparsers(dest='action',required=True)
    make=sub.add_parser('create');make.add_argument('--output',type=Path,required=True);make.add_argument('--extra-input',type=Path,action='append',default=[])
    check=sub.add_parser('verify');check.add_argument('--archive',type=Path,required=True);check.add_argument('--manifest',type=Path,required=True)
    args=p.parse_args()
    result=create(output=args.output,extra_inputs=args.extra_input) if args.action=='create' else verify(args.archive,args.manifest)
    print(json.dumps(result,indent=2))


if __name__=='__main__':main()
