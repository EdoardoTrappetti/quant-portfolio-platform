"""Walk-forward bound to a saved proposal's exact universe, capital and risk/cost parameters."""
import argparse
from datetime import date,datetime,timezone,timedelta
import hashlib
import json
from pathlib import Path
import re
from ..data_collection.etf_universe_pipeline import digest,run as audit_market
from .real_data_walk_forward import load_closes,aligned_returns,shift
from .profile_walk_forward import prepare,run_case,dump
ROOT=Path(__file__).resolve().parents[2]


def definition(raw):
    if raw.get('status')!='ok':raise ValueError('Successful saved proposal required')
    if raw['scenario'].get('fixed_fee_per_order') is None and not raw['scenario'].get('order_fee_model'):raise ValueError('Saved scoped order cost model required')
    ids=raw['selection']['selected_assets']
    if not ids or len(ids)!=len(set(ids)):raise ValueError('Distinct proposal instruments required')
    model=raw['model'];macro=model['macro']
    if model['window'] not in ('rolling','expanding') or model['dynamics'] not in ('independent','markov'):raise ValueError('Unknown saved strategy')
    return {'assets':ids,'profile':raw['profile'],'capital':raw['capital_before'],'max_weight':raw['max_weight'],
        'horizon_years':raw['horizon_years'],'inflation':raw.get('annual_inflation_assumption'),
        'broker_profile':raw['scenario'].get('broker_profile'),'historical_tariff_basis':'Constant current-fee scenario; no claim of historical official broker conditions',
        'fee':raw['scenario']['fixed_fee_per_order'] if raw['scenario']['fixed_fee_per_order'] is not None else 0.,
        'fee_model':raw['scenario'].get('order_fee_model'),'fee_description':raw['scenario'].get('fee_description'),'spread_bps':raw['scenario']['full_bid_ask_spread_bps'],
        'window':model['window'],'dynamics':model['dynamics'],
        'training_months':macro['training_months'],'components':raw.get('strategy_settings',{}).get('components',6),
        'min_months':raw.get('strategy_settings',{}).get('min_months',36),
        'as_of':raw['as_of'],'account_basis':'Fresh historical investment of current equity, not a reconstruction of personal cash flows',
        'universe_basis':'All selected proposal instruments, including zero current weights; fixed retrospectively, no claim of point-in-time selection'}


def eligible_period(prices,boundaries,ids,as_of,min_months):
    cutoff=date.fromisoformat(as_of).replace(day=1)
    completed=[m for m in boundaries if m<cutoff and shift(m,1) in boundaries and boundaries[shift(m,1)]+timedelta(days=1)<date.fromisoformat(as_of)]
    if not completed:raise ValueError('No fully known historical month before the proposal')
    end=max(completed);wanted=shift(end,-35)
    returns=aligned_returns(prices,boundaries,ids)
    available=sorted({r.available_on for r in returns})
    start=wanted
    while start<=end:
        count=sum(d<start for d in available)
        if count>=min_months and start in boundaries:break
        start=shift(start,1)
    if start>end:raise ValueError('No out-of-sample period with sufficient common training for all selected instruments')
    return wanted,start,end


def code_fingerprint(root):
    paths=[*sorted((root/'src/portfolio').glob('*.py')),*sorted((root/'src/models').glob('*.py')),root/'src/data_collection/etf_universe_pipeline.py']
    return hashlib.sha256(''.join(digest(p) for p in paths).encode()).hexdigest()


def evaluate_proposal(proposal_id,*,root=ROOT):
    root=Path(root)
    if not re.fullmatch('[a-f0-9]{32}',proposal_id):raise ValueError('Invalid proposal ID')
    folder=root/'data/processed/frontend_ready/api_runs'/proposal_id;raw_path=folder/'advanced.json'
    raw=json.loads(raw_path.read_text());spec=definition(raw);evidence=raw['input_evidence'];paths={}
    for key in ('catalog','vintages','feature_manifest'):
        p=Path(evidence[key]['path'])
        if not p.is_file() or digest(p)!=evidence[key]['sha256']:raise ValueError('Saved proposal input changed: '+key)
        paths[key]=p
    if digest(paths['catalog'])!=raw['catalog_sha256']:raise ValueError('Saved catalogue mismatch')
    sources=raw['source']['price_sources'];selected=[];requests=set();parents=set()
    for ident in spec['assets']:
        s=sources[ident];p=Path(s['cache']);actual=digest(p)
        if actual!=s['cache_sha256']:raise ValueError('Saved proposal price cache changed')
        payload=json.loads(p.read_text());requests.add((payload['start'],payload['end']));parents.add(p.parent)
        if p.name!=f"{s['symbol']}_{payload['start']}_{payload['end']}.json":raise ValueError('Unsupported price archive layout')
        selected.append({**s,'cache':str(p.resolve()),'cache_sha256':actual})
    if len(parents)!=1 or len(requests)!=1:raise ValueError('Saved prices have incompatible archive requests')
    files={str(raw_path):digest(raw_path),**{str(paths[k]):digest(paths[k]) for k in paths},**{s['cache']:s['cache_sha256'] for s in selected}}
    engine=code_fingerprint(root);identity=hashlib.sha256(json.dumps({'spec':spec,'inputs':files,'engine':engine},sort_keys=True).encode()).hexdigest()
    target=folder/'strategy_performance.json'
    if target.is_file():
        cached=json.loads(target.read_text())
        if cached.get('binding_sha256')==identity:return cached
    study=folder/'strategy_study'/identity[:20];study.mkdir(parents=True,exist_ok=True)
    probe=study/'source_prices.json';dump({'sources':selected,'ready_for_research':False},probe)
    ids,prices,bounds,_=load_closes(probe,root,spec['assets'])
    wanted,start,end=eligible_period(prices,bounds,ids,spec['as_of'],spec['min_months'])
    download_start,download_end=next(iter(requests));market_dir=study/'market'
    audit=audit_market(paths['catalog'],start=date.fromisoformat(download_start),end=date.fromisoformat(download_end),cutoff=start,
        evaluation_end=shift(end,1),cache=next(iter(parents)),output=market_dir,offline=True,
        requested_assets=ids,min_training_months=spec['min_months'])
    if not audit['ready_for_research'] or set(audit['selected_assets'])!=set(ids):raise ValueError('Historical audit does not cover every selected instrument; no substitution allowed')
    prepared=prepare(paths['catalog'],market_dir/'market_provenance.json',paths['vintages'],paths['feature_manifest'],
        start=start,end=end,training_months=spec['training_months'],components=spec['components'],min_months=spec['min_months'],
        windows=(spec['window'],),dynamics_modes=(spec['dynamics'],))
    case=run_case(prepared,spec['profile'],strategy=spec['window']+'_'+spec['dynamics'],capital=spec['capital'],
        fee=spec['fee'],fee_model=spec.get('fee_model'),spread_bps=spec['spread_bps'],cap=spec['max_weight'],gamma=spec['profile']['gamma'],
        horizon=spec['horizon_years'],inflation=spec['inflation'])
    if any(digest(p)!=sha for p,sha in files.items()) or code_fingerprint(root)!=engine:raise ValueError('Inputs changed during historical evaluation')
    result={'schema_version':1,'status':'ok','proposal_id':proposal_id,'binding_sha256':identity,'generated_at':datetime.now(timezone.utc).isoformat(),
        'strategy':spec,'start':str(start),'end':str(end),'first_execution':str(prepared['boundaries'][start]),
        'final_valuation':str(prepared['boundaries'][shift(end,1)]),'requested_start':str(wanted),
        'period_shortened':start>wanted,'complete_months':case['complete_months'],'result':case,
        'model_unavailable_months':[d['month'] for d in case['decisions'] if d.get('model_status')!='ok'],
        'historical_fallback_policy':'Validated walk-forward HOLD/profile-repair rule during unavailable forecasts; no invented forecasts',
        'source':prepared['source'],'input_sha256':files,'engine_sha256':engine,
        'assumptions':{'prices':'Observed common closes with the same hypothetical fee/spread as the proposal',
            'ongoing_costs':'Embedded in price returns, not subtracted twice','performance_currency':'Nominal EUR; inflation assumption affects allocation utility, not retrospective deflation','initial_account':spec['account_basis'],
            'horizon':'Allocation utility horizon; not an extrapolation of the historical period','monthly_estimation':'Strictly pre-cutoff available inputs; same regime method, risk profile and constraints'},
        'limitations':['Current selected universe fixed retrospectively, including zero current weights; survivorship/selection bias remains',
            'Historical prices are latest provider histories, not point-in-time archived revisions',
            'Today’s weights are never applied retroactively; weights are re-estimated monthly',
            'No personal realized account performance or past contribution reconstruction',
            'No taxes, actual broker quote, execution guarantee or future-return guarantee',
            'Current composition-overlap diagnostics are not applied retroactively']}
    dump(result,target);return result


def main():
    p=argparse.ArgumentParser(description=__doc__);g=p.add_mutually_exclusive_group(required=True);g.add_argument('--proposal-id');g.add_argument('--latest',action='store_true');a=p.parse_args()
    ident=a.proposal_id
    if a.latest:
        choices=[]
        for path in (ROOT/'data/processed/frontend_ready/api_runs').glob('*/advanced.json'):
            if json.loads(path.read_text()).get('status')=='ok':choices.append(path)
        if not choices:p.error('No saved proposal available')
        ident=max(choices,key=lambda p:p.stat().st_mtime).parent.name
    r=evaluate_proposal(ident);c=r['result'];print('Proposta:',ident);print('Profilo:',r['strategy']['profile']['name'],'Capitale:',r['strategy']['capital'],'Metodo:',c['strategy'])
    print('Periodo:',r['start'],'→',r['end'],r['complete_months'],'mesi; ridotto:',r['period_shortened'])
    print(f"Rendimento {c['total_net_return']:+.2%}; volatilità {c['annualized_volatility_daily']:.2%}; calo massimo {c['maximum_drawdown_daily']:.2%}; costi {c['trading_cost']:.2f} EUR")
    print(ROOT/'data/processed/frontend_ready/api_runs'/ident/'strategy_performance.json')
if __name__=='__main__':main()
