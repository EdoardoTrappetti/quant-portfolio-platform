"""Prepare/refresh the frontend data gate explicitly; never sends broker orders."""
import argparse
from datetime import datetime,timezone
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import requests
from pypdf import PdfReader
from .frontend_readiness import ROOT,build
from ..data_collection.fund_holdings_collector import collect
from ..etf.catalog_sync import sync
from .investment_workflow import run
from zoneinfo import ZoneInfo

def refresh_public_universe(root=ROOT):
    root=Path(root);url='https://assets.traderepublic.com/assets/files/IT/Instrument_Universe_IT_en.pdf';chunks=[];size=0
    with requests.get(url,timeout=(15,75),allow_redirects=False,stream=True) as response:
        response.raise_for_status()
        for chunk in response.iter_content(65536):
            size+=len(chunk)
            if size>20_000_000:raise ValueError('Broker universe PDF too large')
            chunks.append(chunk)
    raw=b''.join(chunks)
    if not raw.startswith(b'%PDF'):raise ValueError('Broker universe is not a PDF')
    sha=hashlib.sha256(raw).hexdigest();folder=root/'data/brokers/official_universe';folder.mkdir(parents=True,exist_ok=True);pdf=folder/(sha+'.pdf');pdf.write_bytes(raw)
    reader=PdfReader(pdf)
    if reader.is_encrypted or not 1<=len(reader.pages)<=1000:raise ValueError('Unexpected broker universe PDF')
    pages=[{'page':i+1,'text':page.extract_text()} for i,page in enumerate(reader.pages)]
    record={'source':url,'sha256':sha,'observed_at':datetime.now(timezone.utc).isoformat(),'pages':pages}
    target=folder/'it_universe.json';tmp=target.with_suffix('.tmp');tmp.write_text(json.dumps(record));tmp.replace(target)
    return record

def prepare(*,refresh=False,market_python=None,root=ROOT,progress=None,monthly_model=False):
    notify=progress or (lambda phase: print(phase,flush=True))
    root=Path(root);config_path=root/'config/investment_workflow_frontend.json';config=json.loads(config_path.read_text());out=root/'data/processed/frontend_ready';out.mkdir(parents=True,exist_ok=True)
    if refresh:
        gate=out/'readiness.json'
        if gate.is_file():
            previous=json.loads(gate.read_text());(out/'readiness_before_refresh.json').write_text(json.dumps(previous,indent=2)+'\n');previous.update(status='refresh_in_progress',ready_for_frontend_planning=False);gate.write_text(json.dumps(previous,indent=2)+'\n')
        notify('broker')
        # Broker inputs are maintained by the independent weekly task.
        # Do not repeat acquisitions or change their state during model refresh.
        notify('kid')
        kid=sync(root/config['catalog'],root/'data/etf/catalog_metadata.sqlite',as_of=datetime.now(ZoneInfo('Europe/Rome')).date(),documents_dir=root/'data/etf/kid/catalog',refresh=True)
        (out/'kid_refresh.json').write_text(json.dumps(kid,indent=2)+'\n')
        if not kid['ready_for_complete_cost_reporting']:raise ValueError('KID refresh requires review; previous frontend gate remains blocked')
        notify('holdings')
        collect(root/config['catalog'],root/config['holdings_directory'],root/config['holdings_directory']/'raw')
        notify('market_macro')
        result=run(config_path=config_path,mode='new',capital=10000,as_of=datetime.now(ZoneInfo('Europe/Rome')).date(),refresh=True,market_python=market_python,root=root)
        if result['status']!='ok':raise ValueError('Operational refresh blocked; inspect '+str(result['folder']))
        folder=Path(result['folder']);config.update(cache=str((folder/'price_cache').relative_to(root)),cache_end=str(datetime.now(ZoneInfo('Europe/Rome')).date()),vintages=str((folder/'macro/macro_candidates_vintages.csv').relative_to(root)))
        if monthly_model or config.get('model_cadence')=='monthly':
            config.update(model_cadence='monthly',model_as_of=config['cache_end'])
        temp=config_path.with_suffix('.tmp');temp.write_text(json.dumps(config,indent=2)+'\n');temp.replace(config_path)
        print('Inputs updated. Restart any running API after validation.',flush=True)
    notify('validation')
    result=build(root);print(result['status'],len(result['assets']),'strumenti')
    if refresh and result.get('ready_for_frontend_planning'):
        from ..data_collection.purchasing_power import collect as collect_purchasing_power, refresh_reference
        try:
            collect_purchasing_power(root)
        except (requests.RequestException, OSError, ValueError, KeyError, TypeError):
            try:
                refresh_reference(root)
            except (OSError,ValueError,KeyError,TypeError):
                pass
            print('Educational inflation source unavailable: previous snapshot retained; investment checks remain unchanged.')
    for row in result['assets']:
        if row['blocking_reasons']:print(row['ticker'],row['blocking_reasons'])
    return result

def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--refresh',action='store_true');p.add_argument('--market-python',type=Path);p.add_argument('--monthly-model',action='store_true');a=p.parse_args()
    result=prepare(refresh=a.refresh,market_python=a.market_python,monthly_model=a.monthly_model)
    return 0 if result['ready_for_frontend_planning'] else 2
if __name__=='__main__':raise SystemExit(main())
