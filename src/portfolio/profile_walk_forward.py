"""Frozen-universe profile walk-forward, ablations and constrained benchmarks."""
import argparse
import csv
from decimal import Decimal
from datetime import date
import hashlib
import json
from pathlib import Path
import numpy as np
from ..brokers.transaction_cost_engine import Order,price_order
from .real_data_walk_forward import scenario_tariffs
from ..data_collection.etf_universe_pipeline import asset_id,digest,load_catalog
from ..models.adaptive_regime_engine import VintagePanel,calibrate,read_feature_manifest,read_vintages
from ..models.regime_conditional_estimates import ReturnPanel,estimate
from .personalized_allocation import load_profile,risk_constraints
from .real_data_walk_forward import load_closes,aligned_returns,shift,statistics
from .scalable_cost_allocation import allocate,execute
from .scalable_repair import equal_target,repair

ROOT=Path(__file__).resolve().parents[2]


def dump(value,path):
    path=Path(path);path.parent.mkdir(parents=True,exist_ok=True)
    temporary=path.with_suffix('.tmp');temporary.write_text(json.dumps(value,indent=2,allow_nan=False)+'\n');temporary.replace(path)


def prepare(catalog_path,market_path,vintages,manifest,*,start,end,training_months=120,components=6,min_months=36,windows=('rolling','expanding'),dynamics_modes=('independent','markov')):
    if start.day!=1 or end.day!=1 or start>end or training_months<min_months or min_months<24 or components<1:
        raise ValueError('Invalid evaluation dates or training parameters')
    if not windows or not set(windows)<={'rolling','expanding'} or not dynamics_modes or not set(dynamics_modes)<={'independent','markov'}:raise ValueError('Invalid forecast strategy selection')
    catalog=load_catalog(catalog_path);by_id={asset_id(a):a for a in catalog['assets']}
    provenance=json.loads(Path(market_path).read_text())
    if not provenance.get('ready_for_research',False): raise ValueError('Universe audit is not ready')
    if provenance.get('catalog_sha256')!=digest(catalog_path): raise ValueError('Catalogue differs from price audit')
    selection_cutoff=date.fromisoformat(provenance['request']['selection_cutoff'])
    if selection_cutoff>start: raise ValueError('Universe selected after evaluation started')
    ids,prices,boundaries,source=load_closes(market_path,ROOT)
    if any(d not in boundaries for d in (start,shift(end,1))): raise ValueError('Requested horizon not covered')
    assets=[by_id[a] for a in ids]
    panel=ReturnPanel(aligned_returns(prices,boundaries,ids),ids)
    macro=VintagePanel(read_vintages(vintages),read_feature_manifest(manifest,start))
    forecasts={};month=start
    while month<=end:
        row={}
        for window in windows:
            # Unconditional estimates are a control with the same return availability.
            samples=[];latest=[]
            for m in sorted({r[0] for r in panel.series}):
                if window=='rolling' and m<shift(month,-training_months):continue
                if m>=month:continue
                observed=panel.before(m,month)
                if observed:
                    samples.append([x[1] for x in observed]);latest.append((str(m),str(max(x[0] for x in observed))))
            if len(samples)>=min_months:
                x=np.array(samples);c=np.cov(x,rowvar=False,ddof=0)*12
                c=np.atleast_2d(c)
                row[window+'_unconditional']={'status':'ok','mu':(x.mean(axis=0)*12).tolist(),'cov':c.tolist(),
                    'observations':len(x),'latest_return_month':latest[-1][0],'latest_return_available_on':latest[-1][1]}
            else:row[window+'_unconditional']={'status':'unavailable','reason':'insufficient known returns'}
            for dynamics in dynamics_modes:
                calibration=calibrate(macro,month,training_months=training_months,spaces=('PCA',),components=components,
                    window=window,regime_dynamics=dynamics,selection='predictive',max_stale_months=3)
                if window=='rolling' and calibration['status']=='ok':
                    floor=str(shift(month,-training_months))[:7]
                    calibration['historical_signals']=[s for s in calibration['historical_signals'] if s['decision_month']>=floor]
                moments=estimate(calibration,panel,min_months=min_months)
                record={'status':moments['status'],'macro_status':calibration['status'],
                    'macro_reason':calibration.get('reason'),'observations':moments.get('observations',0),
                    'history_start':calibration.get('history_observation_start'),'history_end':calibration.get('history_observation_end'),
                    'selected_model':calibration.get('selected_model'),'regime_probabilities':calibration.get('regime_probabilities'),
                    'cutoff':str(month)}
                if moments['status']=='ok':
                    record.update(mu=[moments['annual_expected_returns'][a] for a in ids],
                        cov=[[moments['annual_covariance'][a][b] for b in ids] for a in ids],
                        latest_return_month=max(p['return_month'] for p in moments['paired_months']),
                        latest_return_available_on=max(p['latest_return_available_on'] for p in moments['paired_months']))
                row[window+'_'+dynamics]=record
        forecasts[str(month)[:7]]=row
        month=shift(month,1)
    return {'assets':assets,'ids':ids,'prices':prices,'boundaries':boundaries,'forecasts':forecasts,
        'source':{**source,'catalog_sha256':digest(catalog_path),'macro_sha256':digest(vintages),
                  'manifest_sha256':digest(manifest),'universe_cutoff':str(selection_cutoff)},
        'start':start,'end':end,'training_months':training_months,'components':components,'min_months':min_months}


def run_case(prepared,profile,*,strategy,capital=10000,fee=1,spread_bps=10,cap=.65,gamma=None,horizon=1,initial_target=None,inflation=None,fee_model=None):
    if not np.isfinite(capital) or capital<=0:raise ValueError('Positive finite capital required')
    if fee<0 or not 0<=spread_bps<20000 or horizon<=0 or not all(np.isfinite(x) for x in (fee,spread_bps,horizon)):
        raise ValueError('Invalid cost/horizon scenario')
    ids=prepared['ids'];n=len(ids);p=dict(profile)
    if fee_model is not None:
        from .priced_execution import compile_costs
        fee_model=compile_costs(fee_model,prepared['ids'])
    tariffs=scenario_tariffs(fee,'EUR',prepared['start'])
    if gamma is not None:p['gamma']=gamma
    upper,A,b=risk_constraints(prepared['assets'],p,cap)
    equal=equal_target(upper,A,b)
    units=np.zeros(n);daily=[];monthly=[];decisions=[];cost=0.;commissions=0.;spread=0.;turnover=0.;last=None
    first=prepared['boundaries'][prepared['start']];terminal=prepared['boundaries'][shift(prepared['end'],1)]
    benchmark=strategy in ('constrained_equal_periodic','constrained_equal_buy_hold','initial_mix_buy_hold')
    forecast_key='rolling_markov' if strategy=='rolling_markov_ignore_costs' else strategy
    for day,quote in sorted(prepared['prices'].items()):
        if day<first or day>terminal:continue
        value=float(capital) if last is None else float(units@quote)
        month=day.replace(day=1)
        if prepared['boundaries'].get(month)==day:
            if last is not None:monthly.append({'date':str(day),'value':value,'cash':0.})
            if month>prepared['end']:
                daily.append({'date':str(day),'value':value,'cash':0.});break
            held=units*quote;record=prepared['forecasts'].get(str(month)[:7],{}).get(forecast_key,{'status':'unavailable','reason':'missing forecast'})
            if record and record['status']=='ok':
                if record.get('latest_return_available_on','')>=str(month):raise ValueError('Future training return in forecast cache')
                if record.get('cutoff',str(month))!=str(month):raise ValueError('Forecast cutoff mismatch')
            if benchmark:
                if last is None or strategy=='constrained_equal_periodic':
                    target=initial_target if strategy=='initial_mix_buy_hold' else equal
                    if target is None:raise ValueError('Matched initial benchmark requires the first known target')
                    result=execute(value,held,target,fee,spread_bps,fee_model)
                    if result is None:raise ValueError('Cannot finance benchmark under costs')
                    result.update(decision='REBALANCE' if result['orders'] else 'HOLD',reason='benchmark_target',utility_gain=None)
                else:
                    result={'values':held,'weights':held/value,'orders':[],'post_equity':value,'cost':0.,'commission':0.,'spread_cost':0.,
                        'cash':0.,'accounting_residual':0.,'traded_value':0.,'decision':'HOLD','reason':'buy_and_hold','utility_gain':None}
            elif record['status']!='ok':
                result=repair(value,held,upper=upper,A=A,b=b,fee=fee,spread_bps=spread_bps,fee_model=fee_model)
            else:
                result=allocate(value,held,record['mu'],record['cov'],gamma=p['gamma'],upper=upper,group_matrix=A,group_caps=b,
                    fee=0 if strategy.endswith('ignore_costs') else fee,spread_bps=0 if strategy.endswith('ignore_costs') else spread_bps,horizon=horizon,inflation=inflation,fee_model=None if strategy.endswith('ignore_costs') else fee_model)
                if strategy.endswith('ignore_costs'):
                    real=execute(value,held,result['weights'],fee,spread_bps,fee_model)
                    if real is None:raise ValueError('Unaware target cannot be funded with actual scenario costs')
                    result={**result,**real,'reason':'cost_unaware_decision_actual_costs_charged'}
                    result['decision']='REBALANCE' if result['orders'] else 'HOLD'
            cash=value-held.sum();initial_cash=cash
            for order in result['orders']:
                actual_fee=fee_model.charge(order['asset_index'],order['side'],order['execution_value']) if fee_model else float(price_order(Order(order['side'],Decimal(str(order['execution_value']))),tariffs[order['side']]).fee)
                if abs(actual_fee-order['commission'])>1e-10:raise RuntimeError('Step 4.10 fee mismatch')
                index=order['asset_index']
                if order['side']=='SELL' and order['midpoint_value']>held[index]+max(1e-7,value*1e-10):raise RuntimeError('Overselling')
                cash+=order['cash_flow']
                if cash < -max(1e-7,value*1e-10):raise RuntimeError('Negative path cash')
            if abs(cash)>max(1e-7,value*1e-10):raise RuntimeError('Residual cash in continuous research execution')
            if not benchmark or strategy=='constrained_equal_periodic' or last is None:
                if np.any(result['weights']>upper+1e-8) or np.any(A@result['weights']>b+1e-8):raise RuntimeError('Risk budget violated')
            if result['orders']:units=result['values']/quote
            elif last is None:raise ValueError('Initial allocation not invested')
            residual=value-float(units@quote)-result['cost']
            if abs(residual)>max(1e-7,value*1e-10) or (units<0).any():raise RuntimeError('Self-financing failure')
            cost+=result['cost'];commissions+=result['commission'];spread+=result['spread_cost'];turnover+=result['traded_value']
            decisions.append({'month':str(month)[:7],'date':str(day),'decision':result['decision'],'reason':result['reason'],
                'weights_after':dict(zip(ids,(units*quote/float(units@quote)).tolist())),
                'risk_exposure_after':(A@(units*quote/float(units@quote))).tolist(),'cost':result['cost'],
                'orders':[{**o,'asset_id':ids[o['asset_index']]} for o in result['orders']],
                'accounting_residual':residual,'cash':0.,'model_status':record['status'] if record else None,
                'latest_training_return_available_on':record.get('latest_return_available_on') if record else None})
            last=month;value=float(units@quote)
        daily.append({'date':str(day),'value':value,'cash':0.})
    months=(prepared['end'].year-prepared['start'].year)*12+prepared['end'].month-prepared['start'].month+1
    if len(monthly)!=months or len(decisions)!=months:raise RuntimeError('A month was skipped')
    return {'status':'ok',**statistics(capital,daily,monthly,first),'strategy':strategy,'profile':p,
        'capital':capital,'fee':fee,'spread_bps':spread_bps,'max_weight':cap,'horizon':horizon,
        'trading_cost':cost,'commissions':commissions,'spread_cost':spread,'turnover_two_way_initial_equity':turnover/capital,
        'order_count':sum(len(d['orders']) for d in decisions),'monthly':monthly,'daily':daily,'decisions':decisions}


def evaluate(prepared,profiles,*,capital=10000,fee=1,spread_bps=10,cap=.65,horizon=1):
    cases={}
    strategies=('rolling_independent','rolling_markov','expanding_independent','expanding_markov',
        'rolling_unconditional','expanding_unconditional','rolling_markov_ignore_costs',
        'constrained_equal_periodic','constrained_equal_buy_hold','initial_mix_buy_hold')
    for name,p in profiles.items():
        initial=None
        for strategy in strategies:
            key=name+'__'+strategy
            try:
                case=run_case(prepared,p,strategy=strategy,capital=capital,fee=fee,spread_bps=spread_bps,cap=cap,horizon=horizon,initial_target=initial)
                if strategy=='rolling_independent': initial=np.array(list(case['decisions'][0]['weights_after'].values()))
                cases[key]=case
            except (ValueError,RuntimeError) as exc:cases[key]={'status':'blocked','reason':str(exc),'profile':name,'strategy':strategy}
    return {'schema_version':1,'start':str(prepared['start']),'end':str(prepared['end']),
        'source':prepared['source'],'fixed_assets':prepared['ids'],'training_months':prepared['training_months'],
        'components':prepared['components'],'min_months':prepared['min_months'],'cases':cases,
        'assumptions':{'fees':'user-defined hypothetical fixed per order','bid_ask':'hypothetical spread around observed common closes',
          'positions':'continuous model units, no broker fractional support claimed','currency':'nominal EUR',
          'ongoing_costs':'embedded in price returns; no second TER deduction','benchmarks':'same universe, capital and scenario costs',
          'equal_weight':'Euclidean projection of equal weights onto profile constraints',
          'buy_hold':'profile constraints only at inception, subsequent drift deliberately allowed',
          'initial_mix':'first rolling-independent allocation only, no future target choice'},
        'limitations':['Current fixed universe; not a point-in-time product universe',
            'Research rules developed after inspecting evaluation period; no untouched final holdout claimed',
            'Approximate support search, no global mixed-integer optimum guarantee',
            'No taxes, market impact, real quote/slippage guarantee or realized inflation adjustment',
            'Monthly instrument rankings have no alternatives within most frozen categories; selection validation remains limited']}


def save_evaluation(report,path):
    dump(report,path);path=Path(path)
    fields=['case','status','total_net_return','annualized_net_return','annualized_volatility_daily','maximum_drawdown_daily','trading_cost','order_count','reason']
    with path.with_name(path.stem+'_summary.csv').open('w',newline='') as stream:
        writer=csv.DictWriter(stream,fieldnames=fields);writer.writeheader()
        for key,case in report['cases'].items():writer.writerow({'case':key,**{f:case.get(f) for f in fields[1:]}})


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--catalog',type=Path,default=ROOT/'config/investment_catalog.json')
    parser.add_argument('--market-provenance',type=Path,default=ROOT/'data/processed/investment_catalog_audit/market_provenance.json')
    parser.add_argument('--vintages',type=Path,default=ROOT/'data/processed/expanded_macro/macro_selected_vintages.csv')
    parser.add_argument('--feature-manifest',type=Path,default=ROOT/'data/processed/expanded_macro/macro_feature_manifest.json')
    parser.add_argument('--profiles',type=Path,default=ROOT/'config/risk_profiles.json')
    parser.add_argument('--profile',action='append',choices=('prudente','bilanciato','dinamico'))
    parser.add_argument('--start',type=date.fromisoformat,default=date(2023,11,1))
    parser.add_argument('--end',type=date.fromisoformat,default=date(2026,10,1))
    parser.add_argument('--capital',type=float,default=10000)
    parser.add_argument('--scenario-fee',type=float,required=True)
    parser.add_argument('--scenario-spread-bps',type=float,required=True)
    parser.add_argument('--horizon-years',type=float,default=1)
    parser.add_argument('--training-months',type=int,default=120)
    parser.add_argument('--components',type=int,default=6)
    parser.add_argument('--min-months',type=int,default=36)
    parser.add_argument('--output',type=Path,default=ROOT/'data/processed/backend_validation/profile_backtest.json')
    args=parser.parse_args()
    try:
        prepared=prepare(args.catalog,args.market_provenance,args.vintages,args.feature_manifest,start=args.start,end=args.end,
            training_months=args.training_months,components=args.components,min_months=args.min_months)
        profiles={p:load_profile(args.profiles,p) for p in (args.profile or ['prudente','bilanciato','dinamico'])}
        report=evaluate(prepared,profiles,capital=args.capital,fee=args.scenario_fee,spread_bps=args.scenario_spread_bps,horizon=args.horizon_years)
        report['profile_policy_sha256']=digest(args.profiles)
        save_evaluation(report,args.output)
        dump({'schema_version':1,'source':prepared['source'],'assets':prepared['ids'],
            'forecasts':prepared['forecasts']},args.output.with_name(args.output.stem+'_forecasts.json'))
        for key,c in report['cases'].items():
            print(f"{key:48} {c['status']:8} "+(f"return={c['total_net_return']:+.2%} vol={c['annualized_volatility_daily']:.2%} cost={c['trading_cost']:.2f}" if c['status']=='ok' else c['reason']))
        print(args.output)
        return 0 if all(c['status']=='ok' for c in report['cases'].values()) else 2
    except (OSError,ValueError,KeyError,RuntimeError) as exc:parser.exit(2,f'Cannot evaluate profiles: {exc}\n')


if __name__=='__main__':raise SystemExit(main())
