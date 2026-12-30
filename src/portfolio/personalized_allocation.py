"""Research-only profile -> instrument selection -> macro moments -> net allocation.

No network fetching, no broker orders. Current catalogue plus cached prices;
all price/model inputs are sliced before their stated information cutoffs.
"""
import argparse
from datetime import date,timedelta
from decimal import Decimal
import json
import math
from pathlib import Path
import numpy as np

from ..data_collection.etf_universe_pipeline import (acquire,asset_id,boundaries,digest,inspect_rows,
    load_catalog,weekdays_between)
from ..models.adaptive_regime_engine import VintagePanel,calibrate,read_feature_manifest,read_vintages
from ..models.regime_conditional_estimates import ReturnPanel,estimate
from ..brokers.transaction_cost_engine import Order,price_order
from .real_data_walk_forward import aligned_returns,scenario_tariffs,shift
from .macro_portfolio_integration import select_estimate
from .universe_selection import build_selection,candidates,pairs,resolve,exact_assets
from .scalable_cost_allocation import allocate

ROOT=Path(__file__).resolve().parents[2]
THEMES={'ai_equity','pharma_equity','healthcare_equity','energy_equity','semiconductor_equity','technology_equity','clean_mobility_equity','infrastructure_equity','cybersecurity_equity','water_equity','nasdaq_equity'}


def load_profile(path,name,gamma=None):
    data=json.loads(Path(path).read_text())
    if data.get('schema_version')!=1: raise ValueError('Unknown profile schema')
    p=dict(data['profiles'][name])
    if gamma is not None: p['gamma']=gamma
    if not math.isfinite(p['gamma']) or p['gamma']<=0: raise ValueError('gamma must be positive and finite')
    for key in ('max_equity','max_themes','max_commodities','max_single_commodity','max_single_theme'):
        if not math.isfinite(p[key]) or not 0<=p[key]<=1: raise ValueError('Invalid risk budget')
    return {**p,'name':name,'policy_version':data['version'],'validation_status':data['validation_status']}


def risk_constraints(assets,profile,cap):
    n=len(assets)
    if not math.isfinite(cap) or not 0<cap<=1: raise ValueError('Per-instrument cap must be in (0,1]')
    equity=np.array([a['exposure'].endswith('_equity') for a in assets],dtype=float)
    themes=np.array([a['exposure'] in THEMES for a in assets],dtype=float)
    commodities=np.array([a.get('product_type','ETF')=='ETC' for a in assets],dtype=float)
    upper=np.repeat(float(cap),n)
    upper[themes>0]=np.minimum(upper[themes>0],profile['max_single_theme'])
    upper[commodities>0]=np.minimum(upper[commodities>0],profile['max_single_commodity'])
    return upper,np.array([equity,themes,commodities]),np.array([
        profile['max_equity'],profile['max_themes'],profile['max_commodities']])


def eligible_candidates(catalog,keys,cache,start,end,cutoff,as_of,min_months):
    by_id={};sources={};diagnostics=[]
    policy=dict(max_gap_weekdays=5,max_daily_move=.25,max_flat_run=20)
    for key in keys:
        for a in candidates(catalog,key):
            ident=asset_id(a); reasons=[]
            if a['trading_currency']!='EUR': reasons.append('FX_execution_not_supported')
            if a.get('historical_distributions') or a['distribution_policy']=='Distributing':
                reasons.append('distribution_history_requires_ledger')
            bars={};source=None;count=0
            if not reasons:
                try:
                    raw,source=acquire(a,start,end,cache,offline=True)
                    training,audit=inspect_rows(raw,start,cutoff,**policy)
                    known,quote_audit=inspect_rows(raw,start,as_of,**policy)
                    reasons.extend(i['code'] for i in audit['issues'])
                    # No price observed on/after as_of can influence eligibility, estimates or quote.
                    reasons.extend(i['code'] for i in quote_audit['issues'])
                    bounds=boundaries(training)
                    months={r.month for r in aligned_returns({d:np.array([v['close']]) for d,v in training.items()},bounds,[ident])
                            if r.available_on<cutoff}
                    count=len(months)
                    if count<min_months: reasons.append('insufficient_pre_cutoff_training')
                    if training and weekdays_between(max(training),cutoff)>5: reasons.append('stale_training_prices')
                    if not known or (as_of-max(known)).days>7: reasons.append('stale_or_missing_quote')
                    if bounds:
                        month=min(bounds)
                        while month<cutoff:
                            if month not in bounds: reasons.append('missing_training_boundary')
                            month=shift(month,1)
                    bars=known
                except (OSError,ValueError,TypeError,KeyError) as exc:
                    reasons.append(f'{type(exc).__name__}: {exc}')
            diagnostics.append({'asset_id':ident,'exposure':key,'eligible':not reasons,
                                'reasons':sorted(set(reasons)),'training_months':count,'source':source})
            if not reasons:
                by_id[ident]=(a,bars);sources[ident]=source
    return by_id,sources,diagnostics


def propose(*,catalog_path,profiles_path,profile_name,as_of,cache,cache_start,cache_end,
            vintages,feature_manifest,exposures=None,choices=None,capital=10000,holdings=None,
            contribution=0,gamma=None,cap=.65,fee,spread_bps,horizon=1,
            inflation=None,window='rolling',dynamics='markov',training_months=120,
            min_months=36,components=6,model_as_of=None,execution_quotes=None,asset_ids=None,fee_model=None):
    if (as_of>date.today() or as_of<=cache_start or not math.isfinite(capital) or capital<=0
        or not math.isfinite(contribution) or contribution<0 or min_months<24
        or training_months<min_months): raise ValueError('Invalid date, capital or training interval')
    if (not math.isfinite(fee) or fee<0 or not math.isfinite(spread_bps) or not 0<=spread_bps<20000
        or not math.isfinite(horizon) or horizon<=0 or (inflation is not None and (not math.isfinite(inflation) or inflation<=-1))):
        raise ValueError('Invalid cost, horizon or inflation assumption')
    catalog=load_catalog(catalog_path);p=load_profile(profiles_path,profile_name,gamma)
    exact=exact_assets(catalog,asset_ids) if asset_ids is not None else None
    if exact is not None and (exposures is not None or choices):raise ValueError('Scegli strumenti oppure categorie, non entrambi.')
    if exact is not None:catalog={**catalog,'assets':exact}
    keys=list(dict.fromkeys(a['exposure'] for a in exact)) if exact is not None else [resolve(catalog,k) for k in (exposures or p['default_exposures'])]
    if len(set(keys))!=len(keys): raise ValueError('Duplicate requested exposure')
    user_choices={resolve(catalog,k):v for k,v in (choices or {}).items()}
    # Validate explicit ISIN/category assignments before inspecting alternatives.
    if exact is None:build_selection(catalog_path,keys,user_choices)
    reference=model_as_of or as_of
    if reference>as_of or (model_as_of and (as_of-reference).days>35):
        raise ValueError('Monthly model is future-dated or older than 35 days')
    if model_as_of and execution_quotes is None:raise ValueError('Monthly model requires recent execution quotes')
    cutoff=reference.replace(day=1)
    available,sources,diagnostics=eligible_candidates(catalog,keys,cache,cache_start,cache_end,cutoff,reference,min_months)
    base={'schema_version':1,'mode':'research_personalized_allocation','as_of':str(as_of),'information_before':str(cutoff),
        'profile':p,'requested_exposures':keys,'explicit_user_choices':user_choices,'explicit_asset_ids':asset_ids,'data_diagnostics':diagnostics,
        'model_as_of':str(reference),'pricing_mode':'recent_completed_close' if execution_quotes is not None else 'cached_research_close',
        'catalog_sha256':digest(catalog_path),'profile_policy_sha256':digest(profiles_path),
        'strategy_settings':{'training_months':training_months,'min_months':min_months,'components':components},
        'scenario':{'fixed_fee_per_order':fee if fee_model is None else None,'order_fee_model':fee_model,
                    'fee_description':fee_model.get('fee_description') if fee_model else None,'full_bid_ask_spread_bps':spread_bps,
                    'official_broker_tariff':False,'currency':'EUR'},
        'execution_model':'continuous research units; not broker-supported fractions',
        'limitations':['Profile gamma and exposure budgets are provisional research rules, not validated suitability',
            'Recommendations compare one-instrument utility within requested categories, not a global joint fund selection optimum',
            'Current catalogue and latest provider price histories, not point-in-time product universe',
            'Hypothetical close-based execution; no taxes, market impact, actual bid/ask or broker lot/minimum guarantees',
            'Ongoing expenses and futures roll already embedded in instrument price returns; not deducted twice',
            'Linear mean/variance horizon approximation with constant current estimates; no guarantee of future performance']}
    if exact is not None and any(asset_id(a) not in available for a in exact):
        return {**base,'status':'blocked','reason':'Explicit selected instrument fails data checks; no automatic replacement'}
    for key in keys:
        if not any(a['exposure']==key for a,_ in available.values()):
            return {**base,'status':'blocked','reason':f'No data-eligible instrument for requested exposure {key}'}
        if key in user_choices:
            matched=[a for a in candidates(catalog,key) if user_choices[key] in (a['isin'],asset_id(a))]
            if asset_id(matched[0]) not in available:
                return {**base,'status':'blocked','reason':'Explicit user choice fails data checks; no automatic replacement'}
    ids=list(available)
    common=sorted(set.intersection(*(set(rows) for _,rows in available.values())))
    quote_days=[d for d in common if d<reference]
    if not quote_days or (reference-max(quote_days)).days>7:
        return {**base,'status':'blocked','reason':'No fresh common quote before as_of'}
    if any(weekdays_between(left,right)>5 for left,right in zip(common,common[1:])):
        return {**base,'status':'blocked','reason':'Common-session gaps require review; no silent filling'}
    quote_day=max(quote_days)
    prices={d:np.array([available[i][1][d]['close'] for i in ids]) for d in common}
    bounds=boundaries(dict.fromkeys(common))
    if bounds:
        month=min(bounds)
        while month<cutoff:
            if month not in bounds:
                return {**base,'status':'blocked','reason':'Missing common training boundary; no silent shortening'}
            month=shift(month,1)
    returns=[r for r in aligned_returns(prices,bounds,ids) if r.available_on<cutoff]
    features=read_feature_manifest(feature_manifest,cutoff)
    macro=calibrate(VintagePanel(read_vintages(vintages),features),cutoff,
        training_months=training_months,spaces=('PCA',),components=components,
        window=window,regime_dynamics=dynamics,selection='predictive',max_stale_months=3)
    if macro['status']!='ok': return {**base,'status':'blocked','reason':'Fresh macro model unavailable','macro':macro}
    if window=='rolling':
        floor=str(shift(cutoff,-training_months))[:7]
        macro['historical_signals']=[r for r in macro['historical_signals'] if r['decision_month']>=floor]
    moments=estimate(macro,ReturnPanel(returns,ids),min_months=min_months)
    if moments['status']!='ok': return {**base,'status':'blocked','reason':moments['reason'],'macro':macro,'moments':moments}
    _,estimate_ids,mu,cov=select_estimate({'currency':'EUR','returns_basis':'net_of_ongoing_costs',
                                        'calibrations':[moments]},str(reference),'EUR')
    if list(estimate_ids)!=ids: raise RuntimeError('Estimate asset ordering differs')
    quote=prices[quote_day]
    if execution_quotes is not None:
        from ..data_collection.recent_quotes import prices_for
        quote_day,current_prices=prices_for(ids,execution_quotes,as_of)
        quote=np.array(current_prices)
    if holdings is not None:
        if not isinstance(holdings,dict) or not isinstance(holdings.get('positions'),dict) or 'cash' not in holdings:
            raise ValueError('Holdings require currency, cash and a positions object')
        if holdings.get('currency')!='EUR': raise ValueError('Only EUR research accounts supported')
        positions=holdings['positions'];cash=float(holdings['cash'])+contribution
        if not math.isfinite(cash) or cash<0: raise ValueError('Invalid account cash')
        if any(not math.isfinite(float(q)) or float(q)<0 for q in positions.values()): raise ValueError('Invalid held quantities')
        if any(float(q)>0 and a not in ids for a,q in positions.items()):
            return {**base,'status':'blocked','reason':'Held instrument outside eligible requested universe; not silently liquidated'}
        equity=cash+sum(float(positions.get(a,0))*quote[i] for i,a in enumerate(ids))
    else:
        positions={};equity=capital+contribution
    if not math.isfinite(equity) or equity<=0: raise ValueError('Account equity must be positive')
    factor=(1+inflation)**horizon if inflation is not None else 1
    if not math.isfinite(factor) or factor<=0: raise ValueError('Invalid inflation/horizon combination')
    recommendations={};rankings=[]
    for key in keys:
        options=[]
        for i,ident in enumerate(ids):
            if available[ident][0]['exposure']!=key: continue
            fraction=max(0.,(equity-fee)/(1+spread_bps/20000)/equity)
            if fee_model is not None:
                from .scalable_cost_allocation import execute
                from .priced_execution import compile_costs
                single=execute(equity,[0.],[1.],fee,spread_bps,compile_costs(fee_model,[ident]))
                fraction=single['post_equity']/equity if single else 0.
            score=(fraction*(1+horizon*mu[i])/factor-1
                   -p['gamma']/2*horizon*fraction**2*cov[i,i]/factor**2)
            options.append({'asset_id':ident,'score':float(score),'annual_expected_return':float(mu[i]),
                            'annual_volatility':float(np.sqrt(max(0,cov[i,i])))})
        options.sort(key=lambda r:(-round(r['score'],13),r['asset_id']))
        recommendations[key]=options[0]['asset_id']
        rankings.append({'exposure':key,'ranking':options,'method':'one_instrument_mean_variance_net_scenario_costs',
                         'profile_gamma':p['gamma'],'is_personalized_suitability_certification':False})
    selection=build_selection(catalog_path,keys,user_choices,recommendations) if exact is None else {
        'schema_version':1,'catalog_sha256':digest(catalog_path),'selection_status':'selection_valid',
        'selection_mode':'exact_assets','selected_assets':[asset_id(a) for a in exact],
        'preferences':[{'exposure':a['exposure'],'selected_asset':asset_id(a),'selection_origin':'user_override'} for a in exact],
        'errors':[],'meaning':'Only these instruments are admissible; zero optimizer weights remain possible'}
    selection['ready_for_estimation']=True
    selection['validation_source']='pre-cutoff candidate checks and joint macro-conditional estimation in this report'
    for preference in selection['preferences']: preference['data_status']='pass'
    chosen=selection['selected_assets']
    if any(float(q)>0 and a not in chosen for a,q in positions.items()):
        return {**base,'status':'blocked','reason':'Holdings must be included explicitly among chosen instruments','selection':selection}
    indices=[ids.index(a) for a in chosen]
    selected_mu=mu[indices];selected_cov=cov[np.ix_(indices,indices)]
    assets=[available[a][0] for a in chosen]
    upper,A,b=risk_constraints(assets,p,cap)
    held=np.array([float(positions.get(a,0))*quote[ids.index(a)] for a in chosen])
    if fee_model is not None:
        from .priced_execution import compile_costs
        costs=compile_costs(fee_model,chosen)
        base['scenario']['order_fee_model']={**fee_model,'assets':costs.rows}
        base['scenario']['fixed_fee_per_order']=costs.constant
    else:costs=None
    try:
        result=allocate(equity,held,selected_mu,selected_cov,gamma=p['gamma'],upper=upper,
            group_matrix=A,group_caps=b,fee=fee,spread_bps=spread_bps,horizon=horizon,inflation=inflation,fee_model=costs)
    except ValueError as exc:
        return {**base,'status':'blocked','reason':str(exc),'selection':selection,'recommendations':rankings}
    tariffs=scenario_tariffs(fee,'EUR',as_of)
    for order in result['orders']:
        i=order.pop('asset_index');ident=chosen[i]
        order['asset_id']=ident
        order['quantity_model_units']=order['midpoint_value']/quote[ids.index(ident)]
        if order['side']=='SELL' and order['quantity_model_units']>float(positions.get(ident,0))+1e-8:
            raise RuntimeError('Sale exceeds held quantity')
        engine_fee=costs.charge(i,order['side'],order['execution_value']) if costs else price_order(Order(order['side'],Decimal(str(order['execution_value']))),tariffs[order['side']]).fee
        if abs(float(engine_fee)-order['commission'])>1e-10: raise RuntimeError('Step 4.10 fee mismatch')
    portfolio=[]
    for i,ident in enumerate(chosen):
        portfolio.append({'asset_id':ident,'name':assets[i]['name'],'exposure':assets[i]['exposure'],
            'product_type':assets[i].get('product_type','ETF'),'weight':float(result['weights'][i]),
            'value':float(result['values'][i]),'quantity_model_units':float(result['values'][i]/quote[ids.index(ident)]),
            'initial_quantity_model_units':float(positions.get(ident,0)),'initial_value':float(held[i]),
            'annual_expected_return':float(selected_mu[i]),'max_weight':float(upper[i])})
    result.pop('values');result.pop('weights')
    return {**base,'status':'ok','capital_before':float(equity),'cash_before':float(equity-held.sum()),
        'cash_after':0.,'quote_date':str(quote_day),'horizon_years':horizon,'annual_inflation_assumption':inflation,
        'utility_basis':'real' if inflation is not None else 'nominal',
        'selection':selection,'recommendations':rankings,'portfolio':portfolio,'allocation':result,
        'annual_expected_return_before_trading':float(selected_mu@np.array([r['weight'] for r in portfolio])),
        'annual_volatility':float(np.sqrt(max(0,np.array([r['weight'] for r in portfolio])@selected_cov@np.array([r['weight'] for r in portfolio])))),
        'turnover_two_way':float(result['traded_value']/equity),
        'risk_exposure_after':dict(zip(('equity','themes','commodities'),(A@np.array([r['weight'] for r in portfolio])).tolist())),
        'max_weight':cap,'model':{'window':window,'dynamics':dynamics,'macro':macro,'moments':moments},
        'source':{'macro_sha256':digest(vintages),'feature_manifest_sha256':digest(feature_manifest),
                  'price_sources':sources,'candidate_assets':ids,
                  'training_rule':'Only return.available_on < first day of decision month',
                  'quote_rule':'Last common observed close strictly before as_of; hypothetical spread around it'}}


def save(report,path):
    path=Path(path);path.parent.mkdir(parents=True,exist_ok=True)
    temp=path.with_suffix('.tmp');temp.write_text(json.dumps(report,indent=2,allow_nan=False,ensure_ascii=False)+'\n');temp.replace(path)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--catalog',type=Path,default=ROOT/'config/investment_catalog.json')
    parser.add_argument('--profiles',type=Path,default=ROOT/'config/risk_profiles.json')
    parser.add_argument('--profile',choices=('prudente','bilanciato','dinamico'),default='bilanciato')
    parser.add_argument('--as-of',type=date.fromisoformat,required=True)
    parser.add_argument('--exposure',action='append')
    parser.add_argument('--choose',action='append')
    parser.add_argument('--asset',action='append',help='ISIN or complete asset ID; repeat for an exact universe, including multiple funds in one category')
    parser.add_argument('--capital',type=float)
    parser.add_argument('--holdings',type=Path)
    parser.add_argument('--contribution',type=float,default=0)
    parser.add_argument('--gamma',type=float)
    parser.add_argument('--max-weight',type=float,default=.65)
    parser.add_argument('--scenario-fee',type=float,required=True)
    parser.add_argument('--scenario-spread-bps',type=float,required=True)
    parser.add_argument('--horizon-years',type=float,default=1)
    parser.add_argument('--inflation',type=float,help='Explicit annual decimal assumption, e.g. .02; no automatic inferred CPI forecast')
    parser.add_argument('--window',choices=('rolling','expanding'),default='rolling')
    parser.add_argument('--dynamics',choices=('independent','markov'),default='markov')
    parser.add_argument('--training-months',type=int,default=120)
    parser.add_argument('--min-months',type=int,default=36)
    parser.add_argument('--components',type=int,default=6)
    parser.add_argument('--cache',type=Path,default=ROOT/'data/raw/openbb_bars')
    parser.add_argument('--cache-start',type=date.fromisoformat,default=date(2010,1,1))
    parser.add_argument('--cache-end',type=date.fromisoformat,default=date(2026,11,5))
    parser.add_argument('--vintages',type=Path,default=ROOT/'data/processed/expanded_macro/macro_selected_vintages.csv')
    parser.add_argument('--feature-manifest',type=Path,default=ROOT/'data/processed/expanded_macro/macro_feature_manifest.json')
    parser.add_argument('--output',type=Path,default=ROOT/'data/processed/personalized/allocation.json')
    args=parser.parse_args()
    if args.holdings and args.capital is not None: parser.error('With --holdings use --contribution, not --capital')
    try:
        report=propose(catalog_path=args.catalog,profiles_path=args.profiles,profile_name=args.profile,as_of=args.as_of,
            cache=args.cache,cache_start=args.cache_start,cache_end=args.cache_end,vintages=args.vintages,
            feature_manifest=args.feature_manifest,exposures=args.exposure,choices=pairs(args.choose),asset_ids=args.asset,
            capital=args.capital if args.capital is not None else 10000,
            holdings=json.loads(args.holdings.read_text()) if args.holdings else None,contribution=args.contribution,
            gamma=args.gamma,cap=args.max_weight,fee=args.scenario_fee,spread_bps=args.scenario_spread_bps,
            horizon=args.horizon_years,inflation=args.inflation,window=args.window,dynamics=args.dynamics,
            training_months=args.training_months,min_months=args.min_months,components=args.components)
    except (OSError,ValueError,TypeError,KeyError,RuntimeError) as exc:
        report={'status':'blocked','reason':str(exc),'as_of':str(args.as_of),'profile':args.profile,
                'scenario':{'fixed_fee_per_order':args.scenario_fee,'full_bid_ask_spread_bps':args.scenario_spread_bps},
                'requested_exposures':args.exposure,'explicit_user_choices':args.choose}
    save(report,args.output)
    if report['status']!='ok': print('BLOCKED:',report['reason']);print(args.output);return 2
    print(f"RESEARCH / REAL CACHED PRICES / HYPOTHETICAL COSTS · {args.profile} gamma={report['profile']['gamma']}")
    for row in report['portfolio']: print(f"{row['asset_id']:45} {row['weight']:7.2%} {row['value']:10.2f} EUR")
    print(f"Cash: {report['cash_after']:.2f} EUR; scenario cost: {report['allocation']['cost']:.2f} EUR; decision: {report['allocation']['decision']}")
    print(f"Approximate deterministic search; report: {args.output}")
    return 0


if __name__=='__main__': raise SystemExit(main())
