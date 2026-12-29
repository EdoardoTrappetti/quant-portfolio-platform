"""Dated Italian HICP levels for education, separate from allocation/backtest returns."""
import argparse
from datetime import date, datetime, timezone
import hashlib
import json
from math import isfinite
from pathlib import Path
import tempfile
import requests

ROOT=Path(__file__).resolve().parents[2]
SNAPSHOT=Path('data/processed/frontend_ready/purchasing_power.json')
URL='https://ec.europa.eu/eurostat/api/dissemination/statistics/1.0/data/prc_hicp_minr'
SERIES={'freq':'M','geo':'IT','unit':'I25','coicop18':'TOTAL'}


def shift(month,n):
    day=date.fromisoformat(month+'-01');index=day.year*12+day.month-1+n
    return f'{index//12:04d}-{index%12+1:02d}'


def parse_indices(payload,as_of):
    cutoff=date.fromisoformat(str(as_of)[:10]).strftime('%Y-%m')
    if set(payload['id'])!=set(SERIES)|{'time'}:raise ValueError('Unexpected HICP dimensions')
    for key,value in SERIES.items():
        if payload['dimension'][key]['category']['index']!={value:0}:raise ValueError('Wrong HICP series')
    times=payload['dimension']['time']['category']['index']
    if payload['size']!=[len(times) if key=='time' else 1 for key in payload['id']]:raise ValueError('Unexpected HICP shape')
    if set(times.values())!=set(range(len(times))):raise ValueError('Duplicate time index')
    values=payload['value'];flags=payload.get('status') or {};rows=[]
    for month,index in sorted(times.items()):
        if shift(month,0)!=month:raise ValueError('Invalid reference month')
        if month>=cutoff:continue
        value=values.get(str(index)) if isinstance(values,dict) else values[index]
        flag=flags.get(str(index),'') if isinstance(flags,dict) else flags[index]
        if flag or value is None:continue
        if isinstance(value,bool) or not isfinite(float(value)) or float(value)<=0:raise ValueError('Missing or invalid HICP level')
        rows.append({'month':month,'index':float(value)})
    if len(rows)<2 or any(b['month']!=shift(a['month'],1) for a,b in zip(rows,rows[1:])):raise ValueError('HICP monthly coverage has gaps')
    published=datetime.fromisoformat(payload.get('updated',''))
    if published.tzinfo is None or published.date()>date.fromisoformat(str(as_of)[:10]):raise ValueError('Missing or future source publication')
    return rows


def reference_period(root=ROOT,as_of=None):
    """Use the same common-price/training period rule as proposal_performance."""
    from ..portfolio.real_data_walk_forward import load_closes
    from ..portfolio.proposal_performance import eligible_period
    root=Path(root);cfg=json.loads((root/'config/investment_workflow_frontend.json').read_text())
    gate=json.loads((root/'data/processed/frontend_ready/readiness.json').read_text())
    if not gate.get('ready_for_frontend_planning'):raise ValueError('Reference universe is not verified')
    rows=gate['assets'];sources=[a['market']['source'] for a in rows]
    for source in sources:
        p=Path(source['cache']);p=p if p.is_absolute() else root/p
        if hashlib.sha256(p.read_bytes()).hexdigest()!=source['cache_sha256']:raise ValueError('Reference price archive changed')
    with tempfile.TemporaryDirectory() as folder:
        path=Path(folder)/'market.json';path.write_text(json.dumps({'sources':sources}))
        ids,prices,bounds,_=load_closes(path,root,[a['asset_id'] for a in rows])
    wanted,start,end=eligible_period(prices,bounds,ids,as_of or cfg['model_as_of'],36)
    return {'start':start.strftime('%Y-%m'),'end':end.strftime('%Y-%m'),
        'months':(end.year-start.year)*12+end.month-start.month+1,'requested_start':wanted.strftime('%Y-%m'),
        'model_as_of':cfg.get('model_as_of'),'universe':'All currently eligible catalog instruments; actual selected strategy may have a different common period',
        'first_execution':str(bounds[start]),'final_valuation':str(bounds[date.fromisoformat(shift(end.strftime('%Y-%m'),1)+'-01')])}


def collect(root=ROOT,*,as_of=None,output=None,fetcher=None):
    root=Path(root);now=datetime.now(timezone.utc);day=as_of or now.date().isoformat()
    params={**SERIES,'lang':'EN','sinceTimePeriod':'2023-01','untilTimePeriod':shift(day[:7],-1)}
    response=(fetcher or requests.get)(URL,params=params,timeout=(8,30));response.raise_for_status();payload=response.json()
    rows=parse_indices(payload,day)
    result={'schema_version':1,'fetched_at':now.isoformat(),'as_of':day,'source':response.url,'dataset':'prc_hicp_minr',
        'series':SERIES,'source_updated':payload.get('updated'),'indices':rows,'raw_payload':payload,
        'reference_backtest':reference_period(root),
        'scope':'Educational retrospective purchasing power from monthly average price levels, not an investment simulation or point-in-time trading input'}
    target=Path(output) if output else root/SNAPSHOT;target.parent.mkdir(parents=True,exist_ok=True)
    temporary=target.with_suffix('.tmp');temporary.write_text(json.dumps(result,ensure_ascii=False,indent=2,allow_nan=False)+'\n');temporary.replace(target)
    return result


def load_snapshot(root=ROOT,*,today=None):
    day=today or datetime.now(timezone.utc).date();data=json.loads((Path(root)/SNAPSHOT).read_text())
    stamp=datetime.fromisoformat(data['fetched_at'])
    if stamp.tzinfo is None or not 0<=(day-stamp.date()).days<=45:raise ValueError('Educational HICP snapshot unavailable or stale')
    if data['schema_version']!=1 or data['dataset']!='prc_hicp_minr' or data['series']!=SERIES or not data['source'].startswith(URL+'?'):raise ValueError('Unexpected education source')
    if data['source_updated']!=data['raw_payload'].get('updated'):raise ValueError('Publication date differs from source')
    if parse_indices(data['raw_payload'],data['as_of'])!=data['indices']:raise ValueError('HICP levels differ from archived source')
    return data


def refresh_reference(root=ROOT,*,today=None):
    """Align a retained source with the new model window without renewing its age."""
    root=Path(root);data=load_snapshot(root,today=today)
    data['reference_backtest']=reference_period(root)
    target=root/SNAPSHOT;temporary=target.with_suffix('.tmp')
    temporary.write_text(json.dumps(data,ensure_ascii=False,indent=2,allow_nan=False)+'\n');temporary.replace(target)
    return data


def purchasing_power(snapshot,amount,start,end):
    amount=float(amount)
    if not isfinite(amount) or amount<=0:raise ValueError('Positive finite amount required')
    indices={r['month']:r['index'] for r in snapshot['indices']}
    if start not in indices or end not in indices or start>end:raise ValueError('Requested monthly window is not covered')
    rows=[r for r in snapshot['indices'] if start<=r['month']<=end]
    if any(b['month']!=shift(a['month'],1) for a,b in zip(rows,rows[1:])):raise ValueError('Selected monthly window has gaps')
    base=indices[start]
    result=[{'month':r['month'],'nominal':amount,'real':amount*base/r['index']} for r in rows]
    if any(not isfinite(r['real']) or r['real']<=0 for r in result):raise ValueError('Purchasing power overflow')
    return result


def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--output',type=Path);p.add_argument('--amount',type=float,default=5000);p.add_argument('--refresh',action='store_true');p.add_argument('--start');p.add_argument('--end')
    a=p.parse_args();result=collect(output=a.output) if a.refresh else load_snapshot();period=result['reference_backtest'];start=a.start or period['start'];end=a.end or min(period['end'],result['indices'][-1]['month'])
    rows=purchasing_power(result,a.amount,start,end)
    print('IPCA Italia · Eurostat',start,'→',end)
    print(f"Saldo nominale: {a.amount:.2f} EUR; potere d'acquisto finale: {rows[-1]['real']:.2f} EUR ai prezzi medi del mese iniziale")
    print(result['source'])

if __name__=='__main__':main()
