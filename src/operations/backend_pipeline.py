"""Resumable backend workflow with a local SQLite run journal and immutable run folders."""
import argparse
from contextlib import closing
import fcntl
from datetime import datetime,timezone
import hashlib
import json
from pathlib import Path
import re
import sqlite3
import subprocess
import sys

ROOT=Path(__file__).resolve().parents[2]
STAGES={'market_audit':'src.data_collection.etf_universe_pipeline','data_review':'src.data_collection.market_review',
        'broker_terms':'src.brokers.documented_terms','kid_sync':'src.etf.catalog_sync',
        'backtest':'src.portfolio.profile_walk_forward','validation':'src.validation.backend_validation',
        'market_refresh':'src.data_collection.etf_universe_pipeline','macro_refresh':'src.data_collection.macro_dataset_pipeline'}


def sha(path):return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def redact(text):
    return re.sub(r'(?i)((?:api[_-]?key|token|password|secret)[=:\s]+)[^\s&]+',r'\1[REDACTED]',text)


def commands(config,root,folder,refresh=False,market_python=None):
    root=Path(root);folder=Path(folder)
    def path(key):return str(root/config[key])
    output=folder/'profile_backtest.json'
    values={
      'market_audit':['--catalog',path('catalog'),'--output-dir',str(folder/'market_audit'),'--offline'],
      'data_review':['--audit',str(folder/'market_audit/admissibility_report.json'),'--output',str(folder/'data_review.json')],
      'broker_terms':['--terms',str(root/'config/broker_terms.json'),'--database',str(folder/'documented_terms.sqlite')],
      'kid_sync':['--catalog',path('catalog'),'--database',str(root/'data/etf/catalog_metadata.sqlite'),'--output',str(folder/'kid_coverage.json')],
      'backtest':['--catalog',path('catalog'),'--profiles',path('profiles'),'--market-provenance',path('frozen_market'),
          '--vintages',path('frozen_macro'),'--feature-manifest',path('feature_manifest'),
          '--start',config['start'],'--end',config['end'],'--capital',str(config['capital']),
          '--scenario-fee',str(config['scenario_fee']),'--scenario-spread-bps',str(config['scenario_spread_bps']),'--output',str(output)],
      'validation':['--backtest',str(output),'--forecasts',str(folder/'profile_backtest_forecasts.json'),
          '--catalog',path('catalog'),'--market-provenance',path('frozen_market'),'--profiles',path('profiles'),
          '--output',str(folder/'validation.json'),'--protocol',str(root/config.get('forward_protocol','data/processed/backend_validation/forward_protocol_v2.json'))]}
    if refresh:
        day=datetime.now(timezone.utc).date();download_end=str(day)
        values['market_refresh']=['--catalog',path('catalog'),'--download-end',download_end,
           '--output-dir',str(folder/'current_market'),'--refresh']
        # Latest completed snapshot month. Feature selection remains frozen at the original training cutoff.
        previous=day.replace(day=1)
        from datetime import timedelta
        last=(previous-timedelta(days=1)).strftime('%Y-%m')
        values['macro_refresh']=['--catalog',str(root/'config/macro_candidates.json'),'--start',config['start'][:7],
             '--end',last,'--cache',str(root/'data/raw/macro_expansion'),'--output-dir',str(folder/'current_macro')]
        values['kid_sync'].append('--refresh')
    stages=[*(('market_refresh','macro_refresh') if refresh else ()),*config['stages']]
    result=[]
    for stage in stages:
        if stage not in STAGES or stage not in values:raise ValueError('Unknown workflow stage')
        executable=str(market_python) if market_python and stage=='market_refresh' else sys.executable
        result.append((stage,[executable,'-m',STAGES[stage],*values[stage]]))
    return result


def run(config_path,*,root=ROOT,output_root=None,refresh=False,market_python=None,resume=False,executor=None):
    root=Path(root);config=json.loads(Path(config_path).read_text())
    if config.get('schema_version')!=1:raise ValueError('Unknown workflow schema')
    for key in ('catalog','profiles','frozen_market','frozen_macro','feature_manifest'):
        p=(root/config[key]).resolve()
        if root.resolve() not in p.parents:raise ValueError('Input paths must stay inside project')
    if config.get('forward_protocol') and root.resolve() not in (root/config['forward_protocol']).resolve().parents:
        raise ValueError('Protocol path must stay inside project')
    fingerprints={key:sha(root/config[key]) for key in ('catalog','profiles','frozen_market','frozen_macro','feature_manifest')}
    # Include code hashes: --resume must not reuse stages after a source edit.
    fingerprints['configuration']={str(p.relative_to(root)):sha(p) for p in sorted((root/'config').glob('*.json'))}
    market=json.loads((root/config['frozen_market']).read_text())
    fingerprints['price_caches']={}
    for item in market['sources']:
        p=Path(item['cache']);p=p if p.is_absolute() else root/p
        actual=sha(p)
        if item.get('cache_sha256') and item['cache_sha256']!=actual:raise ValueError('Frozen price cache changed; re-audit explicitly')
        fingerprints['price_caches'][item['asset_id']]=actual
    fingerprints['code']=hashlib.sha256(''.join(sha(p) for p in sorted((root/'src').rglob('*.py'))).encode()).hexdigest()
    identity=hashlib.sha256(json.dumps({'config':config,'inputs':fingerprints,'refresh':refresh,
        'day':datetime.now(timezone.utc).strftime('%Y-%m-%d') if refresh else None},sort_keys=True).encode()).hexdigest()[:20]
    output_root=Path(output_root or root/'data/processed/backend_runs');output_root.mkdir(parents=True,exist_ok=True)
    existing=sorted(p for p in output_root.glob(identity+'_*') if p.is_dir())
    identity=existing[-1].name if resume and existing else identity+'_'+datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%f')
    folder=output_root/identity;folder.mkdir(parents=True,exist_ok=True)
    journal=output_root/'runs.sqlite'
    lock=(output_root/'workflow.lock').open('a')
    try:fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
    except BlockingIOError:
        lock.close();raise ValueError('Another backend workflow is already running')
    with lock, closing(sqlite3.connect(journal)) as conn, conn:
        conn.execute('CREATE TABLE IF NOT EXISTS stages(run_id TEXT,name TEXT,status TEXT,command TEXT,log TEXT,updated_at TEXT,PRIMARY KEY(run_id,name))')
        cols={r[1] for r in conn.execute('PRAGMA table_info(stages)')}
        if 'artifacts' not in cols:conn.execute("ALTER TABLE stages ADD COLUMN artifacts TEXT NOT NULL DEFAULT '{}'")
        def artifacts(stage):
            paths={'market_audit':[folder/'market_audit/admissibility_report.json'],
                'data_review':[folder/'data_review.json'],'broker_terms':[folder/'documented_terms.sqlite'],
                'kid_sync':[folder/'kid_coverage.json'],'backtest':[folder/'profile_backtest.json',folder/'profile_backtest_forecasts.json'],
                'validation':[folder/'validation.json'],'market_refresh':[folder/'current_market/market_provenance.json'],
                'macro_refresh':[folder/'current_macro/macro_selected_vintages.csv']}
            return {str(p):sha(p) if p.is_file() else None for p in paths[stage]}
        statuses={}
        for stage,command in commands(config,root,folder,refresh,market_python):
            previous=conn.execute('SELECT status,artifacts FROM stages WHERE run_id=? AND name=?',(identity,stage)).fetchone()
            if resume and previous and previous[0]=='complete':
                expected=json.loads(previous[1])
                if expected and all(expected.values()) and artifacts(stage)==expected:statuses[stage]='reused';continue
            now=datetime.now(timezone.utc).isoformat()
            conn.execute('INSERT OR REPLACE INTO stages (run_id,name,status,command,log,updated_at) VALUES (?,?,?,?,?,?)',(identity,stage,'running',json.dumps(command),'',now));conn.commit()
            try:
                completed=(executor or subprocess.run)(command,cwd=str(root),capture_output=True,text=True,timeout=3600,check=False)
                status='complete' if completed.returncode==0 else 'blocked'
                log=redact((completed.stdout+'\n'+completed.stderr)[-6000:])
            except Exception as exc:status='failed';log=redact(str(exc))
            evidence=artifacts(stage)
            if status=='complete' and (not evidence or not all(evidence.values())):status='blocked';log+='\nExpected output artifact is missing.'
            statuses[stage]=status
            conn.execute('UPDATE stages SET status=?,log=?,updated_at=?,artifacts=? WHERE run_id=? AND name=?',
                (status,log,datetime.now(timezone.utc).isoformat(),json.dumps(evidence),identity,stage));conn.commit()
            print(stage,status,flush=True)
        result={'run_id':identity,'folder':str(folder),'input_sha256':fingerprints,'stages':statuses,
            'workflow_status':'complete' if all(s in ('complete','reused') for s in statuses.values()) else 'has_blocked_stages',
            'production_validation_status':'not_certified; inspect data/KID/execution coverage and prospective validation separately'}
        def evidence_field(path,key,default):
            try:return json.loads(path.read_text()).get(key,default)
            except (OSError,ValueError):return default
        result['readiness']={'unresolved_data_cases':evidence_field(folder/'data_review.json','unresolved_count',None),
            'kid_cost_coverage_complete':evidence_field(folder/'kid_coverage.json','ready_for_complete_cost_reporting',False),
            'broker_execution':'requires_account_availability_steps_and_current_quotes',
            'production_certified':False}
        (folder/'run_summary.json').write_text(json.dumps(result,indent=2)+'\n')
    return result


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--config',type=Path,default=ROOT/'config/backend_suite.json')
    p.add_argument('--output-root',type=Path);p.add_argument('--resume',action='store_true')
    p.add_argument('--refresh',action='store_true',help='Acquire current data in a separate run folder; frozen backtest inputs remain unchanged')
    p.add_argument('--market-python',type=Path,help='Python from separate OpenBB V4 environment')
    a=p.parse_args()
    try:
        r=run(a.config,output_root=a.output_root,resume=a.resume,refresh=a.refresh,market_python=a.market_python)
        print(json.dumps(r,indent=2));return 0 if r['workflow_status']=='complete' else 2
    except (OSError,ValueError,KeyError,sqlite3.Error) as exc:p.exit(2,str(exc)+'\n')


if __name__=='__main__':raise SystemExit(main())
