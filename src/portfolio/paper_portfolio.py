"""Append-only paper decisions with next-session simulation and dated observations.

No retrospective proposal is represented as a prospective validation result.
"""
import argparse
from contextlib import closing,contextmanager
from datetime import datetime,timezone,timedelta,date
import hashlib
import json
from pathlib import Path
import sqlite3
from zoneinfo import ZoneInfo
import numpy as np
from .scalable_cost_allocation import execute
from .scalable_repair import equal_target
from .personalized_allocation import risk_constraints
from .lookthrough import instant
ROOT=Path(__file__).resolve().parents[2]


def encoded(value):return json.dumps(value,sort_keys=True,allow_nan=False,separators=(',',':'))
def digest(value):return hashlib.sha256(encoded(value).encode()).hexdigest()


@contextmanager
def database(path):
    p=Path(path);p.parent.mkdir(parents=True,exist_ok=True)
    with closing(sqlite3.connect(p)) as conn,conn:
        conn.execute('PRAGMA foreign_keys=ON')
        version=conn.execute('PRAGMA user_version').fetchone()[0]
        if version not in (0,1):raise ValueError('Unsupported paper database version')
        conn.executescript('''
        CREATE TABLE IF NOT EXISTS policies(id TEXT PRIMARY KEY,payload TEXT NOT NULL,recorded_at TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS accounts(id TEXT PRIMARY KEY,payload TEXT NOT NULL,recorded_at TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS decisions(id TEXT PRIMARY KEY,account_id TEXT NOT NULL REFERENCES accounts(id),policy_id TEXT NOT NULL REFERENCES policies(id),recorded_at TEXT NOT NULL,mode TEXT NOT NULL,payload TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS evaluations(id TEXT PRIMARY KEY,account_id TEXT NOT NULL REFERENCES accounts(id),recorded_at TEXT NOT NULL,payload TEXT NOT NULL);
        PRAGMA user_version=1;
        ''')
        for table in ('policies','accounts','decisions','evaluations'):
            for action in ('UPDATE','DELETE'):
                conn.execute(f"CREATE TRIGGER IF NOT EXISTS immutable_{table}_{action.lower()} BEFORE {action} ON {table} BEGIN SELECT RAISE(ABORT,'Immutable paper evidence'); END")
        yield conn


def policy_snapshot(root,configuration):
    root=Path(root)
    files={str(p.relative_to(root)):hashlib.sha256(p.read_bytes()).hexdigest() for p in sorted((root/'src').rglob('*.py'))}
    return {'code_sha256':files,'configuration':configuration,'execution':'next common session strictly after proposal recording date; hypothetical close +/- scenario half-spread',
        'benchmark':'constrained equal initial mix, buy and hold thereafter; contributions allocated proportionally to current benchmark weights',
        'validation':'Paper evidence, not independent suitability certification or actual broker execution'}


def record(path,*,account_id,initial_account,report,policy,recorded_at=None,idempotency_key=None):
    now=instant(recorded_at or datetime.now(timezone.utc).isoformat())
    if now>datetime.now(timezone.utc)+timedelta(seconds=5):raise ValueError('Future recording time')
    if not account_id:raise ValueError('Account ID required')
    if initial_account.get('currency')!='EUR':raise ValueError('EUR paper account required')
    cash=float(initial_account['cash']);positions={a:float(q) for a,q in initial_account['positions'].items()}
    if not np.isfinite(cash) or cash<0 or any(not np.isfinite(q) or q<0 for q in positions.values()):raise ValueError('Invalid initial paper account')
    as_of=date.fromisoformat(report['as_of'])
    actual=datetime.now(timezone.utc)
    mode='prospective' if as_of==now.astimezone(ZoneInfo('Europe/Rome')).date()==actual.astimezone(ZoneInfo('Europe/Rome')).date() and abs((actual-now).total_seconds())<=300 else 'historical_replay'
    if as_of>now.astimezone(ZoneInfo('Europe/Rome')).date():raise ValueError('Future proposal date')
    if report['status']=='ok':
        weights=[float(r['weight']) for r in report['portfolio']]
        if any(not np.isfinite(w) or w<0 for w in weights) or abs(sum(weights)-1)>1e-7:raise ValueError('Invalid target weights')
    payload={'report':report,'contribution':float(report.get('operational_contribution',0))}
    if not np.isfinite(payload['contribution']) or payload['contribution']<0:raise ValueError('Invalid contribution')
    policy_id=digest(policy);ident=idempotency_key or digest({'account':account_id,'recorded_at':now.isoformat(),'payload':payload,'policy':policy_id})
    with database(path) as conn:
        previous=conn.execute('SELECT account_id,policy_id,payload FROM decisions WHERE id=?',(ident,)).fetchone()
        if previous:
            if previous!=(account_id,policy_id,encoded(payload)):raise ValueError('Idempotency key already used for different evidence')
            return {'decision_id':ident,'policy_id':policy_id,'status':'already_recorded'}
        conn.execute('INSERT OR IGNORE INTO policies VALUES (?,?,?)',(policy_id,encoded(policy),now.isoformat()))
        existing=conn.execute('SELECT payload FROM accounts WHERE id=?',(account_id,)).fetchone()
        initial={'currency':'EUR','cash':cash,'positions':positions}
        if not existing:conn.execute('INSERT INTO accounts VALUES (?,?,?)',(account_id,encoded(initial),now.isoformat()))
        last=conn.execute('SELECT recorded_at FROM decisions WHERE account_id=? ORDER BY recorded_at DESC LIMIT 1',(account_id,)).fetchone()
        if last and now<=instant(last[0]):raise ValueError('Paper decisions must be recorded in increasing order')
        conn.execute('INSERT INTO decisions VALUES (?,?,?,?,?,?)',(ident,account_id,policy_id,now.isoformat(),mode,encoded(payload)))
    return {'decision_id':ident,'policy_id':policy_id,'mode':mode,'status':'recorded','execution_status':'blocked_decision_retained' if report['status']!='ok' else 'historical_replay_excluded' if mode!='prospective' else 'pending_next_common_session'}


def load_decisions(path,account_id):
    with database(path) as conn:
        row=conn.execute('SELECT payload FROM accounts WHERE id=?',(account_id,)).fetchone()
        if not row:raise ValueError('Unknown paper account')
        decisions=[{'id':i,'policy_id':p,'recorded_at':t,'mode':m,**json.loads(raw)} for i,p,t,m,raw in conn.execute('SELECT id,policy_id,recorded_at,mode,payload FROM decisions WHERE account_id=? ORDER BY recorded_at,id',(account_id,))]
        return json.loads(row[0]),decisions


def observations_from_caches(cache,*,symbols,start,end):
    """Use explicit replay caches, mark availability next UTC day; do not claim historical vintages."""
    from ..data_collection.openbb_market_collector import normalize
    result=[]
    for ident,symbol in symbols.items():
        p=Path(cache)/f'{symbol}_{start}_{end}.json';raw=p.read_bytes();payload=json.loads(raw)
        if payload['symbol']!=symbol or payload['start']!=str(start) or payload['end']!=str(end):raise ValueError('Cache identity mismatch')
        bars=normalize(payload['bars']);sha=hashlib.sha256(raw).hexdigest()
        for day,row in bars.items():
            result.append({'asset_id':ident,'date':str(day),'available_on':(datetime.combine(day,datetime.min.time(),timezone.utc)+timedelta(days=1)).isoformat(),
                'close':row['close'],'dividend':row['dividend'],'split_ratio':row['split'],'currency':'EUR','source':str(p.resolve()),'source_sha256':sha})
    return result


def evaluate(path,account_id,observations,*,evaluated_at=None):
    now=instant(evaluated_at or datetime.now(timezone.utc).isoformat())
    if now>datetime.now(timezone.utc)+timedelta(seconds=5):raise ValueError('Future evaluation time')
    initial,all_decisions=load_decisions(path,account_id)
    decisions=[d for d in all_decisions if instant(d['recorded_at'])<=now]
    valid=[d for d in decisions if d['report']['status']=='ok' and d['mode']=='prospective']
    if not valid:
        return {'status':'awaiting_prospective_decisions','historical_replays_excluded':sum(d['mode']!='prospective' for d in decisions),'no_future_performance_claimed':True}
    ids=list(dict.fromkeys([*initial['positions'],*(r['asset_id'] for d in valid for r in d['report']['portfolio'])]))
    by_day={};source_evidence={}
    for r in observations:
        if r['asset_id'] not in ids:continue
        day=date.fromisoformat(r['date']);known=instant(r['available_on']);close=float(r['close'])
        if not np.isfinite(close) or close<=0 or known.date()<day or r['currency']!='EUR' or not r.get('source'):raise ValueError('Invalid dated EUR price evidence')
        if known>now or day>now.astimezone(ZoneInfo('Europe/Rome')).date():continue
        if day<=instant(valid[0]['recorded_at']).astimezone(ZoneInfo('Europe/Rome')).date():continue
        # Corporate actions require a verified payment/split ledger. Do not ignore them in paper performance.
        if float(r.get('dividend',0))!=0 or float(r.get('split_ratio',0)) not in (0,1):raise ValueError('Paper corporate action requires explicit ledger integration')
        bucket=by_day.setdefault(day,{})
        if r['asset_id'] in bucket:raise ValueError('Duplicate paper valuation price')
        bucket[r['asset_id']]=close;source_evidence[(r['source'],r.get('source_sha256'))]=True
    days=sorted(d for d,v in by_day.items() if all(a in v for a in ids))
    if not days:return {'status':'awaiting_future_prices','decisions':len(valid),'no_future_performance_claimed':True}
    if (days[0]-instant(valid[0]['recorded_at']).astimezone(ZoneInfo('Europe/Rome')).date()).days>10:
        raise ValueError('Missing initial execution window; do not enter a stale proposal months later')
    states={name:{'cash':float(initial['cash']),'units':np.array([initial['positions'].get(a,0) for a in ids]),'daily':[],'orders':[]} for name in ('model','equal_initial_buy_hold','hold')}
    applied=set();executed_ids=[];superseded_ids=[];benchmark_started=False;policy_ids=[];last_day=None
    for day in days:
        if last_day and (day-last_day).days>10:raise ValueError('Valuation gap exceeds 10 calendar days; do not silently bridge missing observations')
        last_day=day;quote=np.array([by_day[day][a] for a in ids]);eligible=[d for d in valid if d['id'] not in applied and instant(d['recorded_at']).astimezone(ZoneInfo('Europe/Rome')).date()<day]
        flows=sum(d['contribution'] for d in eligible)
        for state in states.values():state['cash']+=flows
        if eligible:
            # Same-session superseded proposals are retained but only latest target is executed.
            decision=eligible[-1];executed_ids.append(decision['id']);superseded_ids.extend(d['id'] for d in eligible[:-1]);report=decision['report'];policy_ids.extend(d['policy_id'] for d in eligible)
            scenario=report['scenario'];fee=float(scenario['fixed_fee_per_order']);spread=float(scenario['full_bid_ask_spread_bps'])
            if not np.isfinite(fee) or fee<0 or not 0<=spread<20000:raise ValueError('Invalid paper scenario')
            for name in ('model','equal_initial_buy_hold'):
                state=states[name];held=state['units']*quote;equity=float(held.sum()+state['cash']);target=None
                if name=='model' and report['allocation']['decision']!='HOLD':
                    weights={r['asset_id']:r['weight'] for r in report['portfolio']};target=np.array([weights.get(a,0) for a in ids])
                elif name=='equal_initial_buy_hold' and not benchmark_started:
                    rows=report['portfolio'];upper,A,b=risk_constraints(rows,report['profile'],report['max_weight']);projected=equal_target(upper,A,b)
                    weights=dict(zip((r['asset_id'] for r in rows),projected));target=np.array([weights.get(a,0) for a in ids])
                elif name=='equal_initial_buy_hold' and flows>0 and held.sum()>0:target=held/held.sum()
                if target is not None:
                    trade=execute(equity,held,target,fee,spread)
                    if trade is None:raise ValueError('Cannot finance paper execution under recorded cost scenario')
                    cash=state['cash']
                    for order in trade['orders']:
                        if order['side']=='SELL' and order['midpoint_value']>held[order['asset_index']]+1e-7:raise RuntimeError('Paper oversell')
                        cash+=order['cash_flow']
                        if cash < -1e-7:raise RuntimeError('Paper negative intermediate cash')
                    if abs(cash)>1e-7 or abs(equity-trade['post_equity']-trade['cost'])>1e-7:raise RuntimeError('Paper accounting failed')
                    state['units']=trade['values']/quote;state['cash']=0.
                    state['orders'].append({'date':str(day),'decision_id':decision['id'],'cost':trade['cost'],'orders':[{**o,'asset_id':ids[o['asset_index']]} for o in trade['orders']]})
            benchmark_started=True;applied.update(d['id'] for d in eligible)
        for name,state in states.items():
            value=float(state['units']@quote+state['cash']);history=state['daily']
            previous=history[-1]['value'] if history else float(initial['cash']+sum(initial['positions'].get(a,0)*quote[i] for i,a in enumerate(ids)))
            ret=value/(previous+flows)-1 if previous+flows>0 else 0.
            index=(history[-1]['net_return_index'] if history else 1.)*(1+ret)
            history.append({'date':str(day),'value':value,'cash':state['cash'],'external_contribution':flows,'net_return_index':index,'period_return':ret})
    with database(path) as conn:
        frozen={p:json.loads(conn.execute('SELECT payload FROM policies WHERE id=?',(p,)).fetchone()[0]) for p in set(policy_ids)}
    engine_code=policy_snapshot(ROOT,{})['code_sha256']
    engine_matches={p:(frozen[p].get('code_sha256')==engine_code if 'code_sha256' in frozen[p] else None) for p in frozen}
    result={'status':'paper_evaluated','account_id':account_id,'evaluated_at':now.isoformat(),'observed_sessions':len(days),'first_session':str(days[0]),'last_session':str(days[-1]),
        'recorded_decision_ids':[d['id'] for d in decisions],'executed_decision_ids':executed_ids,'superseded_decision_ids':superseded_ids,'processed_decision_ids':sorted(applied),'pending_decision_ids':[d['id'] for d in valid if d['id'] not in applied],
        'blocked_decisions_retained':[d['id'] for d in decisions if d['report']['status']!='ok'],'historical_replays_excluded':sum(d['mode']!='prospective' for d in decisions),
        'policy_versions':list(dict.fromkeys(policy_ids)),'unchanged_policy':len(set(policy_ids))==1 and all(v is True for v in engine_matches.values()),'evaluation_engine_matches_recorded_code':engine_matches,'evaluation_engine_code_sha256':engine_code,'minimum_12_months_observed':(days[-1]-days[0]).days>=365,
        'source_evidence':[{'source':p,'sha256':h} for p,h in source_evidence], 'strategies':{}}
    for name,state in states.items():
        index=np.array([1.,*(r['net_return_index'] for r in state['daily'])]);draw=index/np.maximum.accumulate(index)-1
        annual={}
        for row in state['daily']:
            annual.setdefault(row['date'][:4],[]).append(row)
        yearly=[{'year':year,'sessions':len(rows),'first_session':rows[0]['date'],'last_session':rows[-1]['date'],'net_time_weighted_return':float(np.prod([1+r['period_return'] for r in rows])-1),'complete_calendar_year_claimed':False} for year,rows in annual.items()]
        result['strategies'][name]={'annual_blocks':yearly,'total_net_time_weighted_return':float(index[-1]-1),'maximum_drawdown':float(draw.min()),'daily':state['daily'],'executions':state['orders'],
            'cash':state['cash'],'positions':{a:float(q) for a,q in zip(ids,state['units']) if q>1e-10}}
    result['limitations']=['Simulated next-session close, hypothetical spread and fees; no actual execution','Initial benchmark constraints may drift; hold benchmark may retain cash',
        'Latest provider histories are not authenticated price vintages','Contributions are external flows, not investment profits','Changing policy versions prevents a claim of one frozen-policy validation','No independent suitability certification']
    ident=digest(result)
    with database(path) as conn:conn.execute('INSERT OR IGNORE INTO evaluations VALUES (?,?,?,?)',(ident,account_id,now.isoformat(),encoded(result)))
    return result


def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--database',type=Path,default=ROOT/'data/paper/paper.sqlite');p.add_argument('--account',required=True)
    source=p.add_mutually_exclusive_group(required=True);source.add_argument('--prices',type=Path,help='JSON list of dated EUR observations');source.add_argument('--cache',type=Path)
    p.add_argument('--catalog',type=Path,default=ROOT/'config/investment_catalog.json');p.add_argument('--cache-start',default='2010-01-01');p.add_argument('--cache-end');p.add_argument('--output',type=Path,required=True);p.add_argument('--holdings-output',type=Path,help='Export latest simulated model account for a later existing-account proposal');a=p.parse_args()
    if a.cache:
        if not a.cache_end:p.error('--cache-end required with --cache')
        from ..data_collection.etf_universe_pipeline import load_catalog,asset_id
        initial,decisions=load_decisions(a.database,a.account)
        needed=set(initial['positions'])|{r['asset_id'] for d in decisions if d['report']['status']=='ok' and d['mode']=='prospective' for r in d['report']['portfolio']}
        symbols={asset_id(r):r['provider_symbol'] for r in load_catalog(a.catalog)['assets'] if asset_id(r) in needed}
        if needed-set(symbols):p.error('Paper instruments absent from catalogue')
        observations=observations_from_caches(a.cache,symbols=symbols,start=a.cache_start,end=a.cache_end)
    else:observations=json.loads(a.prices.read_text())
    r=evaluate(a.database,a.account,observations);a.output.parent.mkdir(parents=True,exist_ok=True);a.output.write_text(json.dumps(r,indent=2,allow_nan=False)+'\n');print(r['status']);print(a.output)
    if a.holdings_output and r['status']=='paper_evaluated':
        a.holdings_output.parent.mkdir(parents=True,exist_ok=True);model=r['strategies']['model'];a.holdings_output.write_text(json.dumps({'currency':'EUR','cash':model['cash'],'positions':model['positions'],'paper_valuation_date':r['last_session'],'source':'paper simulation, not broker holdings'},indent=2)+'\n')
if __name__=='__main__':main()
