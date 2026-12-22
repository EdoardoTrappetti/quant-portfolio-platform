"""Sensitivity, paired block bootstrap and immutable prospective validation protocol."""
import argparse
import calendar
from datetime import date
import hashlib
import json
from pathlib import Path
import numpy as np
from ..data_collection.etf_universe_pipeline import asset_id,digest,load_catalog
from ..portfolio.personalized_allocation import load_profile
from ..portfolio.profile_walk_forward import dump,run_case
from ..portfolio.real_data_walk_forward import load_closes

ROOT=Path(__file__).resolve().parents[2]


def monthly_returns(case):
    wealth=np.array([case['capital'],*(r['value'] for r in case['monthly'])])
    return wealth[1:]/wealth[:-1]-1


def paired_bootstrap(left,right,*,block=3,repetitions=1000,seed=20261209):
    if left['status']!='ok' or right['status']!='ok':return {'status':'unavailable'}
    if [r['date'] for r in left['monthly']]!=[r['date'] for r in right['monthly']]:raise ValueError('Unpaired evaluation periods')
    x,y=monthly_returns(left),monthly_returns(right)
    if block<1 or repetitions<100:raise ValueError('Invalid block/bootstrap size')
    if len(x)<block:return {'status':'insufficient_months','months':len(x),'block_months':block}
    rng=np.random.default_rng(seed);differences=[];n=len(x)
    for _ in range(repetitions):
        starts=rng.integers(0,n,size=int(np.ceil(n/block)))
        indices=np.concatenate([(s+np.arange(block))%n for s in starts])[:n]
        differences.append(float(np.prod(1+x[indices])-np.prod(1+y[indices])))
    return {'status':'ok','block_months':block,'repetitions':repetitions,'seed':seed,
        'observed_total_return_difference':float(np.prod(1+x)-np.prod(1+y)),
        'bootstrap_95_percentile_interval':np.quantile(differences,[.025,.975]).tolist(),
        'interpretation':'Descriptive paired circular block bootstrap of realized net returns; not a new independent test or a model-uncertainty guarantee'}


def hydrate(catalog_path,market_path,forecast_path,start,end):
    cache=json.loads(Path(forecast_path).read_text());source=cache['source']
    ids,prices,boundaries,actual=load_closes(market_path,ROOT)
    if cache['assets']!=ids or source['price_cache_sha256']!=actual['price_cache_sha256'] or source['provenance_sha256']!=digest(market_path):
        raise ValueError('Forecast cache does not match market data')
    if source['catalog_sha256']!=digest(catalog_path):raise ValueError('Forecast catalogue changed')
    by_id={asset_id(a):a for a in load_catalog(catalog_path)['assets']}
    return {'ids':ids,'assets':[by_id[a] for a in ids],'prices':prices,'boundaries':boundaries,
            'forecasts':cache['forecasts'],'source':source,'start':date.fromisoformat(start),'end':date.fromisoformat(end)}


def freeze_protocol(root,path,*,frozen_on=None,months=12):
    root=Path(root);path=Path(path);day=frozen_on or date.today()
    tracked=[*sorted((root/'src/portfolio').glob('*.py')),*sorted((root/'src/models').glob('*.py')),
        root/'config/risk_profiles.json',root/'config/investment_catalog.json']
    hashes={str(p.relative_to(root)):digest(p) for p in tracked if p.is_file()}
    if path.exists():
        original=json.loads(path.read_text())
        return {**original,'policy_unchanged':original['policy_sha256']==hashes,
                'status':'awaiting_future_observations' if original['policy_sha256']==hashes else 'policy_changed_new_version_required'}
    if months<12:raise ValueError('Prospective protocol requires at least 12 months')
    index=day.year*12+day.month-1+months
    end=date(index//12,index%12+1,min(day.day,calendar.monthrange(index//12,index%12+1)[1]))
    report={'schema_version':1,'frozen_on':str(day),'evaluation_after':str(day),
        'minimum_evaluation_end':str(end),'minimum_months':months,'policy_sha256':hashes,
        'criteria':['No parameter/universe selection on the holdout results','Use only inputs actually available before each decision',
                    'Retain blocked/stale months and operational failures in the audit','Assess profiles, costs, drawdown and benchmark differences, not return alone'],
        'status':'awaiting_future_observations','policy_unchanged':True,
        'validation_claim':'No future results observed or independent suitability validation claimed'}
    dump(report,path);return report


def run_validation(report,prepared,profiles_path):
    comparisons={}
    pairs=[('rolling_independent','rolling_unconditional'),('rolling_markov','rolling_independent'),
           ('rolling_markov','rolling_markov_ignore_costs'),('rolling_markov','initial_mix_buy_hold')]
    for profile in ('prudente','bilanciato','dinamico'):
        for left,right in pairs:
            l=report['cases'].get(profile+'__'+left);r=report['cases'].get(profile+'__'+right)
            if l and r:
                comparisons[profile+'__'+left+'__minus__'+right]=[paired_bootstrap(l,r,block=b) for b in (3,12)]
    base=report['cases']['bilanciato__rolling_markov']
    p=load_profile(profiles_path,'bilanciato')
    # One-at-a-time sensitivity, not a search used to select the best parameters.
    scenarios=[('baseline',{})]
    scenarios += [(f'capital_{v}',{'capital':v}) for v in (1,100,1000,100000)]
    scenarios += [(f'fee_{v}',{'fee':v}) for v in (0,5)]
    scenarios += [(f'spread_{v}',{'spread_bps':v}) for v in (0,30)]
    scenarios += [(f'gamma_x{v}',{'gamma':p['gamma']*v}) for v in (.5,2)]
    scenarios += [(f'cap_{v}',{'cap':v}) for v in (.5,1)]
    scenarios += [(f'horizon_{v}',{'horizon':v}) for v in (1/12,3)]
    results={}
    for name,change in scenarios:
        params={k:base[k] for k in ('capital','fee','spread_bps','horizon')};params['cap']=base['max_weight'];params.update(change)
        try:
            c=run_case(prepared,p,strategy='rolling_markov',**params)
            results[name]={k:c[k] for k in ('status','total_net_return','annualized_net_return','annualized_volatility_daily',
                'maximum_drawdown_daily','trading_cost','order_count')}
            results[name]['parameters']=params
        except (ValueError,RuntimeError) as exc:results[name]={'status':'blocked','reason':str(exc),'parameters':params}
    checks={}
    for name,c in report['cases'].items():
        if c['status']!='ok':checks[name]={'status':'blocked','reason':c['reason']};continue
        checks[name]={'status':'pass','months':len(c['monthly']),
            'max_accounting_residual':max(abs(r['accounting_residual']) for r in c['decisions']),
            'cash_zero':all(r['cash']==0 for r in c['daily']),
            'returns_available_before_decision':all(not r['latest_training_return_available_on'] or
                r['latest_training_return_available_on']<r['month']+'-01' for r in c['decisions'])}
    vols={p:report['cases'][p+'__rolling_markov'].get('annualized_volatility_daily') for p in ('prudente','bilanciato','dinamico')}
    ordered=all(v is not None for v in vols.values()) and vols['prudente']<=vols['bilanciato']<=vols['dinamico']
    return {'schema_version':1,'backtest_status':'research_evidence_only','paired_comparisons':comparisons,
        'sensitivity':results,'accounting_and_temporal_checks':checks,
        'profile_review':{'status':'provisional_not_independently_validated','realized_volatilities':vols,
            'observed_risk_ordering':bool(ordered),'policy':'Report failures; do not tune profile parameters on this evaluation period'},
        'multiple_testing_policy':'Comparisons are descriptive; no parameter winner selected and no unadjusted significance claim',
        'pending':['Prospective untouched holdout','Independent profile/suitability review','Verified broker-specific execution evidence']}


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--backtest',type=Path,default=ROOT/'data/processed/backend_validation/profile_backtest.json')
    parser.add_argument('--forecasts',type=Path,default=ROOT/'data/processed/backend_validation/profile_backtest_forecasts.json')
    parser.add_argument('--catalog',type=Path,default=ROOT/'config/investment_catalog.json')
    parser.add_argument('--market-provenance',type=Path,default=ROOT/'data/processed/investment_catalog_audit/market_provenance.json')
    parser.add_argument('--profiles',type=Path,default=ROOT/'config/risk_profiles.json')
    parser.add_argument('--output',type=Path,default=ROOT/'data/processed/backend_validation/validation.json')
    parser.add_argument('--protocol',type=Path,default=ROOT/'data/processed/backend_validation/forward_protocol.json')
    parser.add_argument('--freeze-only',action='store_true')
    args=parser.parse_args()
    try:
        if args.freeze_only:
            result=freeze_protocol(ROOT,args.protocol);print(result['status']);return 0
        report=json.loads(args.backtest.read_text())
        if report['profile_policy_sha256']!=digest(args.profiles):raise ValueError('Profile policy changed')
        prepared=hydrate(args.catalog,args.market_provenance,args.forecasts,report['start'],report['end'])
        result=run_validation(report,prepared,args.profiles)
        result['backtest_sha256']=digest(args.backtest)
        result['forward_protocol']=freeze_protocol(ROOT,args.protocol)
        dump(result,args.output)
        for name,c in result['sensitivity'].items():print(name,c['status'],c.get('total_net_return',c.get('reason')))
        print('Profile validation:',result['profile_review']['status']);print(args.output)
        return 0
    except (OSError,ValueError,KeyError,RuntimeError) as exc:parser.exit(2,f'Cannot validate backend: {exc}\n')


if __name__=='__main__':raise SystemExit(main())
