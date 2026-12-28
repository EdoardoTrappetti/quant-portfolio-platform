"""Build and publish a verified public-data snapshot in the private cloud repository.

Refresh runs in an isolated copy. The deployed snapshot is never edited on failure.
No customer accounts, server logs, credentials or personal backtests are exported.
"""
import argparse
import base64
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import shutil
import subprocess
import sys
import tempfile
from urllib.parse import quote, quote_plus

from .cloud_bundle import PRIVATE, digest, export
from .cloud_runtime import initialize

ROOT = Path(__file__).resolve().parents[2]
REPORT = 'data/processed/frontend_ready/monthly_snapshot.json'
MAX_FILE_BYTES = 95_000_000
MAX_BUNDLE_BYTES = 250_000_000


def safe_diagnostics(path):
    from .backend_pipeline import redact
    text = Path(path).read_text(errors='replace')
    for key in ('FRED_API_KEY', 'GITHUB_TOKEN', 'GH_TOKEN'):
        value = os.environ.get(key, '')
        if value:
            for encoded in (value, quote(value, safe=''), quote_plus(value)):
                text = text.replace(encoded, '[REDACTED]')
    return '\n'.join(redact(text).splitlines()[-45:])[-12000:]


def stage_diagnostics(working):
    folders = sorted((Path(working) / 'data/processed/operational_runs').glob('*/run_summary.json'))
    for summary in folders[-1:]:
        print(safe_diagnostics(summary), file=sys.stderr)
        for log in sorted(summary.parent.glob('*.log')):
            print(log.name + '\n' + safe_diagnostics(log), file=sys.stderr)


def manifest_files(root):
    root = Path(root).resolve()
    data = json.loads((root / 'cloud_manifest.json').read_text())
    if data.get('schema_version') != 1 or not data.get('files'):
        raise ValueError('Manifest cloud non valido')
    total = 0
    for name, info in data['files'].items():
        path = PurePosixPath(name)
        if path.is_absolute() or '..' in path.parts or str(path) != name or '\\' in name:
            raise ValueError('Percorso del manifest non valido')
        if any(part in PRIVATE for part in path.parts):
            raise ValueError('Dati privati nel manifest cloud')
        target = root / name
        if not target.resolve().is_relative_to(root) or any(p.is_symlink() for p in (target, *target.parents)):
            raise ValueError('Symlink o percorso esterno non ammesso')
        size = target.stat().st_size
        if size > MAX_FILE_BYTES or digest(target) != info['sha256']:
            raise ValueError('Fonte cloud assente, modificata o troppo grande: ' + name)
        total += size
    if total > MAX_BUNDLE_BYTES:
        raise ValueError('Snapshot oltre il limite di dimensione previsto')
    return data


def write_json(path, value):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False) + '\n')


def scan_secrets(root):
    values = [os.environ.get(k, '') for k in ('FRED_API_KEY', 'GITHUB_TOKEN', 'GH_TOKEN')]
    secrets = [v.encode() for v in values if len(v) >= 8]
    for path in Path(root).rglob('*'):
        if not path.is_file():
            continue
        if path.name.startswith('.env') or path.name == 'secrets.toml':
            raise ValueError('File riservato nello snapshot')
        if any(value in path.read_bytes() for value in secrets):
            raise ValueError('Credenziale rilevata: snapshot non pubblicabile')


def create(root=ROOT, *, output, market_python=None, executor=None):
    """Produce a new portable release; leave the input checkout byte-for-byte intact."""
    root, output = Path(root).resolve(), Path(output).resolve()
    if output.exists() or output == root or root in output.parents or output in root.parents:
        raise ValueError('Usare una destinazione nuova esterna al progetto')
    if not os.environ.get('FRED_API_KEY', '').strip():
        raise ValueError('Configurare FRED_API_KEY nei Secrets del lavoro automatico')
    manifest = manifest_files(root)
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='monthly-', dir=output.parent) as temp:
        working, release = Path(temp) / 'working', Path(temp) / 'release'
        working.mkdir()
        for name in manifest['files']:
            dest = working / name
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(root / name, dest)
        shutil.copy2(root / 'cloud_manifest.json', working / 'cloud_manifest.json')
        initialize(working)
        command = [sys.executable, '-u', '-m', 'src.operations.prepare_frontend', '--refresh', '--monthly-model']
        if market_python:
            # Resolving a venv's interpreter symlink would silently use the base environment.
            command += ['--market-python', str(Path(market_python).absolute())]
        # Provider output may contain credential URLs: retain only inside the temporary folder.
        logfile = Path(temp) / 'refresh.log'
        try:
            with logfile.open('wb') as log:
                result = (executor or subprocess.run)(command, cwd=working, stdout=log,
                    stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL, timeout=2400, check=False)
        except subprocess.SubprocessError:
            print(safe_diagnostics(logfile), file=sys.stderr)
            raise
        if result.returncode:
            print(safe_diagnostics(logfile), file=sys.stderr)
            stage_diagnostics(working)
            raise ValueError('Acquisizione o controlli falliti: lo snapshot pubblicato è invariato')
        gate = json.loads((working / 'data/processed/frontend_ready/readiness.json').read_text())
        if not gate.get('ready_for_frontend_planning'):
            raise ValueError('Dati non idonei: lo snapshot pubblicato è invariato')
        report = {'schema_version': 1, 'status': 'verified',
            'completed_at': datetime.now(timezone.utc).isoformat(),
            'source_validation_at': gate['generated_at'], 'assets': len(gate.get('assets', [])),
            'source_policy': 'Official documents and real prices; existing checks retained',
            'contains_customer_accounts': False}
        write_json(working / REPORT, report)
        export(working, output=release)
        # cloud_bundle intentionally exports source evidence only; add this small public receipt.
        shutil.copy2(working / REPORT, release / REPORT)
        released = json.loads((release / 'cloud_manifest.json').read_text())
        released['files'][REPORT] = {'sha256': digest(release / REPORT),
            'mtime': (working / REPORT).stat().st_mtime, 'bytes': (release / REPORT).stat().st_size}
        write_json(release / 'cloud_manifest.json', released)
        manifest_files(release)
        scan_secrets(release)
        # Export reports include temporary runner paths, which are not needed by the site.
        (release / 'cloud_export_report.json').unlink(missing_ok=True)
        release.rename(output)
    return report


def publish(root=ROOT, *, release, expected_head, push=False):
    """Stage only manifest-declared public source files. Never force-push."""
    root, release = Path(root).resolve(), Path(release).resolve()
    if root == release or root in release.parents or release in root.parents:
        raise ValueError('La release deve essere separata dal checkout')
    new = manifest_files(release)
    scan_secrets(release)
    def git(*args):
        return subprocess.check_output(['git', *args], cwd=root, text=True).strip()
    if push:
        event_path = os.environ.get('GITHUB_EVENT_PATH')
        event = json.loads(Path(event_path).read_text()) if event_path else {}
        repository = event.get('repository', {})
        name = os.environ.get('GITHUB_REPOSITORY', '')
        if (os.environ.get('GITHUB_ACTIONS') != 'true' or repository.get('private') is not True
                or not name or repository.get('full_name') != name):
            raise ValueError('Pubblicazione automatica consentita soltanto nel repository privato previsto')
        remote = git('remote', 'get-url', 'origin')
        if remote not in (f'https://github.com/{name}', f'https://github.com/{name}.git'):
            raise ValueError('Destinazione Git diversa dal repository privato previsto')
    if git('rev-parse', 'HEAD') != expected_head or git('status', '--porcelain', '--untracked-files=no'):
        raise ValueError('Checkout cambiato: ripartire dalla versione corrente')
    old = manifest_files(root)
    names = set(old['files']) | set(new['files']) | {'cloud_manifest.json', '.gitignore'}
    for name in sorted(names):
        target = root / name
        if name in new['files'] or name in ('cloud_manifest.json', '.gitignore'):
            source = release / name
            if source.is_file():
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(source, target)
        elif target.is_file():
            target.unlink()
    subprocess.run(['git', 'add', '-A', '--', *sorted(names)], cwd=root, check=True)
    staged = set(git('diff', '--cached', '--name-only').splitlines())
    if not staged <= names:
        raise ValueError('Lo staging contiene file estranei allo snapshot')
    if not staged:
        return {'status': 'unchanged'}
    subprocess.run(['git', 'commit', '-m', 'Update verified investment data snapshot'], cwd=root, check=True)
    if push:
        env = os.environ.copy()
        if env.get('GITHUB_ACTIONS') == 'true':
            token = env.get('GITHUB_TOKEN', '')
            if not token:
                raise ValueError('Token di pubblicazione assente')
            header = base64.b64encode(('x-access-token:' + token).encode()).decode()
            env.update(GIT_CONFIG_COUNT='1', GIT_CONFIG_KEY_0='http.https://github.com/.extraheader',
                       GIT_CONFIG_VALUE_0='AUTHORIZATION: basic ' + header)
        subprocess.run(['git', 'push', 'origin', 'HEAD:main'], cwd=root, env=env, check=True)
    return {'status': 'published' if push else 'committed', 'files': len(staged)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest='command', required=True)
    check = sub.add_parser('status')
    check.add_argument('--root', type=Path, default=ROOT)
    make = sub.add_parser('create')
    make.add_argument('--root', type=Path, default=ROOT)
    make.add_argument('--output', type=Path, required=True)
    make.add_argument('--market-python', type=Path)
    put = sub.add_parser('publish')
    put.add_argument('--root', type=Path, default=ROOT)
    put.add_argument('--release', type=Path, required=True)
    put.add_argument('--expected-head', required=True)
    put.add_argument('--push', action='store_true')
    args = parser.parse_args()
    try:
        if args.command == 'status':
            receipt = args.root / REPORT
            result = json.loads(receipt.read_text()) if receipt.is_file() else {'status': 'not_yet_published'}
        elif args.command == 'create':
            result = create(args.root, output=args.output, market_python=args.market_python)
        else:
            result = publish(args.root, release=args.release, expected_head=args.expected_head, push=args.push)
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0
    except (OSError, ValueError, KeyError, subprocess.SubprocessError):
        # No raw provider exceptions or authenticated URLs in Actions logs.
        print('Aggiornamento non completato. Lo snapshot precedente resta disponibile.', file=sys.stderr)
        return 2


if __name__ == '__main__':
    raise SystemExit(main())
