"""Export an allow-listed, credential-free Streamlit Community Cloud checkout."""
import argparse
import hashlib
import json
from pathlib import Path
import shutil
import sqlite3
from contextlib import closing

ROOT = Path(__file__).resolve().parents[2]
PLACEHOLDER = '__CLOUD_PROJECT_ROOT__'
PRIVATE = ('api_runs', 'paper', 'site_update', '.local_share', '.tools', '.env', 'secrets.toml')


def digest(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def rebase(value, old, new):
    if isinstance(value, str):
        return new + value[len(old):] if value == old or value.startswith(old + '/') else value
    if isinstance(value, list):
        return [rebase(v, old, new) for v in value]
    if isinstance(value, dict):
        return {rebase(k, old, new): rebase(v, old, new) for k, v in value.items()}
    return value


def export(root=ROOT, *, output):
    source_alias = str(Path(root).absolute())
    root, output = Path(root).resolve(), Path(output).resolve()
    if output.exists():
        raise ValueError('Usare una cartella di destinazione nuova: nessun file viene sovrascritto')
    if output == root or root in output.parents:
        raise ValueError('La copia cloud deve essere esterna alla cartella del repository')
    cfg = json.loads((root / 'config/investment_workflow_frontend.json').read_text())
    gate = json.loads((root / 'data/processed/frontend_ready/readiness.json').read_text())
    if not gate.get('ready_for_frontend_planning'):
        raise ValueError('Verificare i dati prima dell’esportazione cloud')
    paths = set()
    allowed_data = [Path(p) for p in (cfg['cache'], cfg['vintages'], cfg['feature_manifest'],
        'data/etf/kid/catalog', 'data/etf/catalog_metadata.sqlite', cfg['holdings_directory'],
        'data/brokers/official_universe', 'data/brokers/official_sources', 'data/processed/frontend_ready/monthly_snapshot.json', 'data/processed/frontend_ready/purchasing_power.json')]


    def add(path):
        path = Path(path)
        path = path if path.is_absolute() else root / path
        if path.is_symlink():
            raise ValueError('Symlink non ammesso nella copia cloud')
        path = path.resolve()
        relative = path.relative_to(root)
        if any(part in PRIVATE for part in relative.parts):
            raise ValueError('Un input richiede una cartella privata: esportazione interrotta')
        if relative.parts[0] == 'data' and not any(relative == a or a in relative.parents for a in allowed_data):
            raise ValueError('Input fuori dall’elenco delle fonti pubbliche necessarie')
        if not path.is_file():
            raise ValueError('Input necessario mancante: ' + str(relative))
        paths.add(relative)

    for p in (root / 'src').rglob('*'):
        if p.is_file() and p.suffix in ('.py', '.sql', '.css'):
            add(p)
    for p in (root / 'config').glob('*.json'):
        add(p)
    for p in (root / 'database').glob('*.sql'):
        add(p)
    for p in ('app_cloud.py', 'requirements.txt', 'requirements-cloud-market.txt', '.streamlit/config.toml'):
        add(p)
    for p, sha in gate['input_sha256'].items():
        candidate = Path(p) if Path(p).is_absolute() else root / p
        if digest(candidate) != sha:
            raise ValueError('Fonte cambiata: aggiornare e verificare i dati prima dell’esportazione')
        add(candidate)
        if candidate.suffix == '.pdf' and candidate.with_suffix('.json').is_file():
            add(candidate.with_suffix('.json'))
    for p in (root / cfg['cache']).glob('*.json'):
        add(p)
    for field in ('vintages', 'feature_manifest'):
        add(cfg[field])
    broker = root / 'data/brokers/official_universe/it_universe.json'
    add(broker)
    add(broker.parent / (json.loads(broker.read_text())['sha256'] + '.pdf'))
    db = Path('data/etf/catalog_metadata.sqlite')
    add(db)
    receipt = root / 'data/processed/frontend_ready/monthly_snapshot.json'
    if receipt.is_file():
        add(receipt)
    education = root / 'data/processed/frontend_ready/purchasing_power.json'
    if education.is_file():add(education)
    audit=root/'config/broker_refresh_status.json'
    if audit.is_file():
        evidence=json.loads(audit.read_text())
        for item in evidence.get('sources',{}).values():
            if item.get('local_document'):add(item['local_document'])
            if item.get('last_attempt_document'):add(item['last_attempt_document'])
    output.mkdir(parents=True)
    manifest = {'schema_version': 1, 'files': {}, 'excluded': list(PRIVATE)}
    for relative in sorted(paths):
        source, target = root / relative, output / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        if relative == db:
            # Consistent backup, including any committed WAL pages.
            with closing(sqlite3.connect(source)) as src, closing(sqlite3.connect(target)) as dst:
                src.backup(dst)
        else:
            shutil.copy2(source, target)
        if target.suffix == '.json':
            original = json.loads(target.read_text())
            portable = rebase(original, str(root), PLACEHOLDER)
            portable = rebase(portable, source_alias, PLACEHOLDER)
            if portable != original:
                target.write_text(json.dumps(portable, ensure_ascii=False, indent=2) + '\n')
        if relative == Path('config/frontend_update.json'):
            target.write_text(json.dumps({'market_python': PLACEHOLDER + '/.cloud_runtime/market/bin/python'}) + '\n')
        manifest['files'][str(relative)] = {'sha256': digest(target), 'mtime': source.stat().st_mtime,
                                           'bytes': target.stat().st_size}
    settings = output / '.streamlit/config.toml'
    # Community Cloud provides the listener; leave the laptop configuration untouched.
    settings.write_text(settings.read_text().replace('address = "127.0.0.1"\n', ''))
    manifest['files']['.streamlit/config.toml']['sha256'] = digest(settings)
    manifest['files']['.streamlit/config.toml']['bytes'] = settings.stat().st_size
    # Keep the scheduler across refreshed releases; the research repo holds a template only.
    for candidate in ('deployment/monthly-data.yml', '.github/workflows/monthly-data.yml'):
        source = root / candidate
        if source.is_file():
            target = output / '.github/workflows/monthly-data.yml'
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source, target)
            manifest['files']['.github/workflows/monthly-data.yml'] = {
                'sha256': digest(target), 'bytes': target.stat().st_size, 'mtime': source.stat().st_mtime}
            break
    for filename in ('weekly-brokers.yml',):
        source=next((root/d/filename for d in ('deployment','.github/workflows') if (root/d/filename).is_file()),None)
        if source:
            target=output/'.github/workflows'/filename;target.parent.mkdir(parents=True,exist_ok=True);shutil.copy2(source,target)
            manifest['files'][str(target.relative_to(output))]={'sha256':digest(target),'bytes':target.stat().st_size,'mtime':source.stat().st_mtime}
    requirements=root/'requirements-brokers.txt'
    if requirements.is_file():
        shutil.copy2(requirements,output/requirements.name)
        manifest['files'][requirements.name]={'sha256':digest(requirements),'bytes':requirements.stat().st_size,'mtime':requirements.stat().st_mtime}
    (output / 'cloud_manifest.json').write_text(json.dumps(manifest, indent=2) + '\n')
    (output / '.gitignore').write_text('.env\n.streamlit/secrets.toml\n.cloud_runtime/\n__pycache__/\ndata/processed/frontend_ready/api_runs/\ndata/processed/frontend_ready/site_update/\n')
    total = sum(v['bytes'] for v in manifest['files'].values())
    report = {'folder': str(output), 'files': len(paths), 'megabytes': round(total / 1e6, 2),
              'entrypoint': 'app_cloud.py', 'python': '3.13', 'uploaded': False}
    (output / 'cloud_export_report.json').write_text(json.dumps(report, indent=2) + '\n')
    return report


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--output', type=Path, required=True)
    args = p.parse_args()
    print(json.dumps(export(output=args.output), indent=2))


if __name__ == '__main__':
    main()
