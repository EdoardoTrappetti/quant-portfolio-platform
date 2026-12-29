"""Independent weekly broker release, public status and owner alerts; no FRED needed."""
import argparse
from datetime import datetime,timezone
import json
import os
from pathlib import Path
import shutil
import tempfile
from .monthly_refresh import manifest_files,scan_secrets,publish
from .cloud_bundle import export
from .cloud_runtime import initialize
from ..brokers.refresh_planning_sources import refresh,due,STATUS,write
from ..brokers.official_sources import Fetcher
ROOT=Path(__file__).resolve().parents[2]


def create(root=ROOT,*,output,browser=False,refresh_fn=None,gate_fn=None):
 root=Path(root).resolve();output=Path(output).resolve()
 if output.exists() or root in output.parents or output in root.parents:raise ValueError('Use a new independent release directory')
 manifest=manifest_files(root);output.parent.mkdir(parents=True,exist_ok=True)
 with tempfile.TemporaryDirectory(prefix='brokers-',dir=output.parent) as temp:
  working=Path(temp)/'working';working.mkdir()
  for name in manifest['files']:
   target=working/name;target.parent.mkdir(parents=True,exist_ok=True);shutil.copy2(root/name,target)
  shutil.copy2(root/'cloud_manifest.json',working/'cloud_manifest.json');initialize(working)
  report=(refresh_fn or refresh)(working,fetcher=Fetcher(browser=browser))
  # Revalidate public inputs offline; no price/macro downloads, customer accounts or model training.
  if gate_fn is None:
   from .frontend_readiness import build
   gate_fn=build
  gate=gate_fn(working)
  if not gate.get('ready_for_frontend_planning'):raise ValueError('Existing market/model inputs require their own scheduled refresh; broker sources were not published')
  export(working,output=output);scan_secrets(output);manifest_files(output)
 return report


def notify(root=ROOT,*,session=None,failure=False):
 """One private repository issue, without @mentions or email addresses; closes on recovery."""
 import requests
 root=Path(root);path=root/STATUS
 if not path.exists() and not failure:return {'status':'no_report'}
 report=json.loads(path.read_text()) if path.exists() else {}
 if failure:
  from datetime import timedelta
  now=datetime.now(timezone.utc);repo_name=os.environ.get('GITHUB_REPOSITORY','');run_id=os.environ.get('GITHUB_RUN_ID','')
  report={'checked_at':now.isoformat(),'next_check_at':(now+timedelta(days=1)).date().isoformat(),
   'pending_sources':['automation'],'sources':{'automation':{'broker':'Servizio automatico','status':'retry_pending',
    'attempts':1,'source':'https://github.com/'+repo_name+'/actions/runs/'+run_id}}}
 repo=os.environ.get('GITHUB_REPOSITORY','');token=os.environ.get('GITHUB_TOKEN','')
 if not token or repo.lower()!='edoardotrappetti/quant-portfolio-platform-cloud':raise ValueError('Owner notifications require the configured private GitHub Actions repository')
 client=session or requests.Session();client.headers.update({'Authorization':'Bearer '+token,'Accept':'application/vnd.github+json'})
 base='https://api.github.com/repos/'+repo;info=client.get(base,timeout=20);info.raise_for_status()
 if info.json().get('private') is not True:raise ValueError('Alerts must remain in the private repository')
 listing=client.get(base+'/issues',params={'state':'open','creator':'github-actions[bot]','per_page':100},timeout=20);listing.raise_for_status()
 marker='<!-- io-investo-broker-monitor -->';existing=next((i for i in listing.json() if marker in (i.get('body') or '')),None)
 pending=report.get('pending_sources',[])
 # Notify from the first failed weekly check. Reuse a single issue without repeated comments.
 body=marker+'\nControllo automatico broker del '+report['checked_at'][:10]+'.\n\n'
 if pending:
  body+='Alcune fonti ufficiali richiedono un nuovo tentativo o una revisione. Gli altri broker restano indipendenti.\n\n'
  for name in pending:
   entry=report['sources'][name];body+='- '+entry['broker']+' / '+name+': '+entry['status']+'; tentativi '+str(entry['attempts'])+'. Fonte: '+entry['source']+'\n'
  body+='\nProssimo tentativo automatico: '+report['next_check_at']+'. Non occorre avviare comandi dal Mac. Se una fonte cambia struttura, il piano resta sospeso fino a verifica.'
  payload={'title':'Io Investo: alcune fonti broker richiedono verifica','body':body}
  result=client.patch(base+'/issues/'+str(existing['number']),json=payload,timeout=20) if existing else client.post(base+'/issues',json=payload,timeout=20)
 else:
  if not existing:return {'status':'healthy'}
  result=client.patch(base+'/issues/'+str(existing['number']),json={'state':'closed','body':body+'\nTutte le fonti sono state nuovamente verificate.'},timeout=20)
 result.raise_for_status();return {'status':'updated' if pending else 'resolved','url':result.json().get('html_url')}


def main():
 p=argparse.ArgumentParser(description=__doc__);sub=p.add_subparsers(dest='command',required=True)
 for cmd in ('due','status'):sub.add_parser(cmd)
 n=sub.add_parser('notify');n.add_argument('--failure',action='store_true')
 c=sub.add_parser('create');c.add_argument('--output',type=Path,required=True);c.add_argument('--browser',action='store_true')
 c=sub.add_parser('publish');c.add_argument('--release',type=Path,required=True);c.add_argument('--expected-head',required=True);c.add_argument('--push',action='store_true')
 a=p.parse_args()
 if a.command=='due':
  result=due(ROOT);print('true' if result else 'false');return 0
 if a.command=='status':
  path=ROOT/STATUS;print(path.read_text() if path.exists() else 'Nessun controllo automatico ancora registrato.');return 0
 if a.command=='create':
  report=create(output=a.output,browser=a.browser);print(json.dumps({k:report[k] for k in ('status','checked_at','next_check_at','pending_sources')},indent=2));return 0
 if a.command=='publish':print(json.dumps(publish(release=a.release,expected_head=a.expected_head,push=a.push)));return 0
 print(json.dumps(notify(failure=a.failure)));return 0
if __name__=='__main__':raise SystemExit(main())
