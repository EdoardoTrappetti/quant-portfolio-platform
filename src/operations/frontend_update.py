"""One background data update across local browser sessions; no broker orders."""
import argparse
from datetime import datetime,timezone
import fcntl
import json
import os
from pathlib import Path
import subprocess
import sys
import uuid
import requests

ROOT=Path(__file__).resolve().parents[2]
ACTIVE={'queued','running'}
PHASES={'queued':'Aggiornamento in partenza', 'broker':'Verifica degli strumenti del broker',
        'kid':'Aggiornamento dei documenti KID', 'holdings':'Aggiornamento delle composizioni',
        'market_macro':'Aggiornamento di prezzi e dati macroeconomici',
        'validation':'Controlli finali sui dati', 'complete':'Aggiornamento completato'}
_children={}


def folder(root):return Path(root)/'data/processed/frontend_ready/site_update'


def read(root):
    try:return json.loads((folder(root)/'state.json').read_text())
    except FileNotFoundError:return {'status':'idle'}


def write(root,state):
    out=folder(root);out.mkdir(parents=True,exist_ok=True)
    tmp=out/('state.'+uuid.uuid4().hex+'.tmp')
    tmp.write_text(json.dumps(state,allow_nan=False));tmp.replace(out/'state.json')


def alive(pid):
    if not isinstance(pid,int) or pid<=0:return False
    child=_children.get(pid)
    if child is not None:return child.poll() is None
    try:os.kill(pid,0);return True
    except ProcessLookupError:return False
    except PermissionError:return True  # Existence cannot be disproved: never launch a duplicate.


def status(root=ROOT):
    state=read(root)
    if state.get('status') in ACTIVE and not alive(state.get('pid')):
        return {**state,'status':'failed','message':'L’aggiornamento si è interrotto. Puoi riprovare; le proposte restano bloccate finché i dati non sono verificati.'}
    return state


def configuration_issue(root=ROOT):
    root=Path(root)
    if not (root/'cloud_manifest.json').is_file():return None
    if not os.getenv('FRED_API_KEY','').strip():
        return 'L’aggiornamento sul server non è ancora configurato. Il gestore deve completare il collegamento ai dati macroeconomici.'
    config=root/'config/frontend_update.json'
    try:python=json.loads(config.read_text()).get('market_python')
    except (OSError,ValueError):python=None
    if not python or not (root/Path(python)).is_file():
        return 'L’ambiente per aggiornare i dati sul server non è pronto. Il gestore deve completare la preparazione.'
    return None


def check_cloud_connection(root=ROOT):
    if not (Path(root)/'cloud_manifest.json').is_file():return
    try:
        response=requests.get('https://api.stlouisfed.org/fred/series',
            params={'series_id':'CPIAUCSL','api_key':os.environ.get('FRED_API_KEY'),'file_type':'json'},timeout=(5,15))
        valid=response.status_code==200 and bool(response.json().get('seriess'))
    except (requests.RequestException,ValueError):valid=False
    if not valid:raise ValueError('Il collegamento ai dati macroeconomici non risponde o non è autorizzato. Riprova o contatta il gestore; i dati disponibili non sono stati modificati.')


def start(root=ROOT):
    """Fixed server-side command only. Repeated clicks reuse the existing job."""
    root=Path(root)
    issue=configuration_issue(root)
    if issue:raise ValueError(issue)
    out=folder(root);out.mkdir(parents=True,exist_ok=True)
    with (out/'update.lock').open('a') as lock:
        try:fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        except BlockingIOError:return status(root)
        current=status(root)
        if current.get('status') in ACTIVE:return current
        check_cloud_connection(root)
        ident=uuid.uuid4().hex
        state={'id':ident,'status':'queued','phase':'queued','started_at':datetime.now(timezone.utc).isoformat()}
        with (out/(ident+'.log')).open('wb') as log:
            try:
                process=subprocess.Popen([sys.executable,'-u','-m','src.operations.frontend_update','--worker',ident],
                    cwd=root,stdout=log,stderr=subprocess.STDOUT,stdin=subprocess.DEVNULL,start_new_session=True)
            except OSError:
                write(root,{**state,'status':'failed','message':'Non è stato possibile avviare l’aggiornamento. Riprova.'});raise
        state['pid']=process.pid;_children[process.pid]=process;write(root,state)
        gate=root/'data/processed/frontend_ready/readiness.json'
        if gate.is_file():
            old=json.loads(gate.read_text());old.update(status='refresh_in_progress',ready_for_frontend_planning=False)
            temporary=gate.with_suffix('.tmp');temporary.write_text(json.dumps(old));temporary.replace(gate)
        return state


def worker(ident,root=ROOT,prepare_fn=None):
    root=Path(root);out=folder(root);out.mkdir(parents=True,exist_ok=True)
    with (out/'update.lock').open('a') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX)
        state=read(root)
        if state.get('id')!=ident or state.get('status') not in ACTIVE:return
        def progress(phase):
            state.update(status='running',phase=phase,pid=os.getpid());write(root,state)
        try:
            if prepare_fn is None:
                from .prepare_frontend import prepare
                prepare_fn=prepare
            config_path=root/'config/frontend_update.json'
            config=json.loads(config_path.read_text()) if config_path.is_file() else {}
            progress('queued')
            result=prepare_fn(refresh=True,root=root,market_python=config.get('market_python'),progress=progress)
            problems=[{'ticker':r['ticker'],'reasons':r['blocking_reasons']} for r in result['assets'] if r['blocking_reasons']]
            state.update(status='succeeded' if result['ready_for_frontend_planning'] else 'failed',phase='complete',
                generated_at=result.get('generated_at'),problems=problems,
                message='Dati aggiornati e verificati. Puoi creare la proposta.' if result['ready_for_frontend_planning'] else 'Alcuni dati richiedono ancora una verifica. La proposta resta bloccata.')
        except Exception:
            # Raw provider errors may contain credential URLs: retain only in the server log.
            import traceback
            traceback.print_exc()
            state.update(status='failed',message='Non è stato possibile completare: '+PHASES.get(state.get('phase'),'verifica dei dati')+'. Puoi riprovare. Le proposte restano bloccate.')
            gate=root/'data/processed/frontend_ready/readiness.json'
            if gate.is_file():
                old=json.loads(gate.read_text());old.update(status='refresh_failed',ready_for_frontend_planning=False)
                temp=gate.with_suffix('.tmp');temp.write_text(json.dumps(old));temp.replace(gate)
        state['finished_at']=datetime.now(timezone.utc).isoformat();write(root,state)


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--worker',required=True);args=parser.parse_args()
    worker(args.worker)
