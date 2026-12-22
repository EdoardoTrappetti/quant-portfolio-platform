"""Three-year walk-forward on observed ETF closes with an explicit research cost scenario.

Continuous model units are assumed, not broker-supported fractional orders.
All macro models and ETF moments are recalibrated at each decision using only
observations available strictly before its cutoff. Source prices are latest
provider histories, not archived historical price vintages.
"""

import argparse
import csv
from datetime import date,timedelta
from decimal import Decimal
import hashlib
from itertools import product
import json
import math
from pathlib import Path

import numpy as np

from ..brokers.broker_database import AppliedTariff,OrderCostRule
from ..brokers.transaction_cost_engine import Order,price_order
from ..data_collection.openbb_market_collector import normalize
from ..models.adaptive_regime_engine import VintagePanel,calibrate,month_start,next_month,read_feature_manifest,read_vintages
from ..models.regime_conditional_estimates import ReturnPanel,ReturnVintage,estimate
from .continuous_cost_allocation import allocate,execute_target,weight_grid
from .macro_portfolio_integration import select_estimate
from .performance_periods import annual_blocks

ROOT=Path(__file__).resolve().parents[2]


def shift(month,amount):
    index=month.year*12+month.month-1+amount
    return date(index//12,index%12+1,1)


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def load_closes(provenance_path,root,assets=None,currency='EUR'):
    provenance=json.loads(Path(provenance_path).read_text())
    sources=provenance['sources']
    ids=assets or [item['asset_id'] for item in sources]
    if not ids or len(set(ids))!=len(ids):
        raise ValueError('Expected a distinct fixed ETF universe')
    by_id={item['asset_id']:item for item in sources}
    series={}; hashes={}
    for asset in ids:
        if asset.split('|')[-1]!=currency:
            raise ValueError('This research execution model requires a common account/listing currency; FX is not inferred')
        source=by_id[asset]
        path=Path(source['cache'])
        path=path if path.is_absolute() else Path(root)/path
        payload=json.loads(path.read_text())
        if payload['symbol']!=source['symbol']:
            raise ValueError('Price cache symbol differs from declared asset mapping')
        bars=normalize(payload['bars'])
        if any(row['split'] not in (0,1) or row['dividend']!=0 for row in bars.values()):
            raise ValueError('Close-only execution supports accumulating, split-free histories; distributions/actions need a dedicated ledger')
        series[asset]=bars; hashes[asset]=sha(path)
    common=sorted(set.intersection(*(set(bars) for bars in series.values())))
    if not common:
        raise ValueError('No common observed ETF sessions')
    prices={day:np.array([series[asset][day]['close'] for asset in ids]) for day in common}
    boundaries={}; excluded_initial_month=None
    month=common[0].replace(day=1)
    while month<=common[-1].replace(day=1):
        dates=[day for day in common if month<=day<next_month(month)]
        if dates and month==common[0].replace(day=1) and (dates[0]-month).days>7:
            excluded_initial_month=str(month)[:7]
            month=next_month(month)
            continue
        if not dates or (dates[0]-month).days>7:
            raise ValueError(f'Missing timely common close boundary for {month:%Y-%m}')
        boundaries[month]=dates[0]
        month=next_month(month)
    return ids,prices,boundaries,{'provider':'OpenBB / openbb-yfinance',
        'price_cache_sha256':hashes,'provenance_sha256':sha(provenance_path),
        'excluded_initial_partial_month':excluded_initial_month,
        'price_policy':'Observed common-session closes; latest downloaded history, not historical price vintages',
        'execution_policy':'Hypothetical close fills with user-specified spread and fixed fees',
        'ongoing_cost_policy':'Embedded in ETF price/NAV performance; no second TER deduction',
        'currency':currency}


def aligned_returns(prices,boundaries,assets):
    rows=[]
    for month,first in sorted(boundaries.items()):
        following=boundaries.get(next_month(month))
        if following is None:
            continue
        values=prices[following]/prices[first]-1
        for asset,value in zip(assets,values):
            rows.append(ReturnVintage(month,asset,following+timedelta(days=1),float(value)))
    return rows


def statistics(capital,daily,monthly,first):
    values=np.array([capital,*(row['value'] for row in daily)])
    changes=values[1:]/values[:-1]-1
    years=(date.fromisoformat(daily[-1]['date'])-first).days/365.25
    if years<=0 or not np.isfinite(values).all() or np.any(values<=0):
        raise ValueError('Invalid wealth history or investment interval')
    volatility=float(changes.std(ddof=1)*np.sqrt(252)) if len(changes)>1 else None
    std=float(changes.std(ddof=1)) if len(changes)>1 else 0
    monthly_values=np.array([capital,*(row['value'] for row in monthly)])
    monthly_changes=monthly_values[1:]/monthly_values[:-1]-1
    return {'total_net_return':float(values[-1]/capital-1),
        'annualized_net_return':float((values[-1]/capital)**(1/years)-1),
        'annualized_volatility_daily':volatility,
        'annualized_volatility_monthly':float(monthly_changes.std(ddof=1)*np.sqrt(12)) if len(monthly)>1 else None,
        'maximum_drawdown_daily':float((1-values/np.maximum.accumulate(values)).max()),
        'maximum_drawdown_monthly':float((1-monthly_values/np.maximum.accumulate(monthly_values)).max()),
        'sharpe_zero_rf_daily':float(changes.mean()/std*np.sqrt(252)) if std>1e-14 else None,
        'final_equity':float(values[-1]),'daily_observations':len(daily),
        'complete_months':len(monthly),'positive_months':int((monthly_changes>0).sum()),
        'annual_periods':annual_blocks(capital,monthly,str(first))}


def scenario_tariffs(fee,currency,start):
    return {side:AppliedTariff(0,'User-defined research scenario','fixed fee','simulation',str(start),None,
        'User-authorized hypothetical commission and spread; not an official broker tariff',None,
        OrderCostRule(side,currency,fixed_fee=Decimal(str(fee)))) for side in ('BUY','SELL')}


def run_research(macro,return_panel,prices,boundaries,assets,*,start,end,capital=10000,gamma=10,
                 cap=.65,fee=1,spread_bps=10,step=.01,training_months=120,components=6,
                 max_stale_months=3,currency='EUR'):
    if start>end or any(month not in boundaries for month in (start,next_month(end))):
        raise ValueError('Missing first execution or final valuation boundary')
    grid=weight_grid(len(assets),cap,step)
    tariffs=scenario_tariffs(fee,currency,start)
    all_patterns=np.asarray(list(product((-1,0,1),repeat=len(assets))),dtype=float)
    cases={}
    for name in ('rolling_independent','rolling_markov','expanding_independent','expanding_markov',
                 'equal_weight_periodic','equal_weight_buy_and_hold','initial_mix_buy_and_hold'):
        adaptive=name.startswith(('rolling_','expanding_'))
        window,dynamics=name.split('_',1) if adaptive else (None,None)
        units=np.zeros(len(assets)); monthly=[]; daily=[]; decisions=[]; calibrations=[]
        cost=0.0; commissions=0.0; spread=0.0; turnover=0.0; last_boundary=None
        for day,quote in sorted(prices.items()):
            if day<boundaries[start] or day>boundaries[next_month(end)]:
                continue
            value=float(units@quote) if last_boundary is not None else float(capital)
            month=day.replace(day=1)
            if boundaries.get(month)==day:
                if last_boundary is not None:
                    monthly.append({'date':str(day),'value':value,'cash':0.0})
                if month>end:
                    daily.append({'date':str(day),'value':value,'cash':0.0})
                    break
                held=units*quote
                calibration=None; moments=None; stale=False
                if adaptive:
                    calibration=calibrate(macro,month,training_months=training_months,
                        spaces=('PCA',),components=components,window=window,regime_dynamics=dynamics,
                        selection='predictive',max_stale_months=max_stale_months)
                    # The ETF estimation window also slides; new completed periods enter only after publication.
                    training_calibration=dict(calibration)
                    if window=='rolling' and calibration['status']=='ok':
                        floor=str(shift(month,-training_months))[:7]
                        training_calibration['historical_signals']=[r for r in calibration['historical_signals'] if r['decision_month']>=floor]
                    moments=estimate(training_calibration,return_panel)
                    stale=moments['status']!='ok'
                    if stale:
                        mu=cov=None
                    else:
                        _,_,mu,cov=select_estimate({'currency':currency,'returns_basis':'net_of_ongoing_costs',
                                                   'calibrations':[moments]},str(day),currency)
                    decision=allocate(value,held,mu,cov,gamma=gamma,cap=cap,fee=fee,spread_bps=spread_bps,
                                      targets=grid,stale=stale)
                    calibrations.append({'decision_date':str(day),'signal_cutoff':str(month),
                        'macro':calibration,'estimates':moments,
                        'latest_training_return_month':max((p['return_month'] for p in moments.get('paired_months',[])),default=None),
                        'training_return_available_before':str(month)})
                elif last_boundary is None or name=='equal_weight_periodic':
                    target=(np.array([cases['rolling_independent']['decisions'][0]['weights_after'][asset] for asset in assets])
                            if name=='initial_mix_buy_and_hold' else np.repeat(1/len(assets),len(assets)))
                    possibilities=list(execute_target(value,held,target,
                                                      fee,spread_bps/20000,all_patterns))
                    if not possibilities:
                        raise ValueError('Benchmark cannot finance equal weights under this scenario')
                    decision=max(possibilities,key=lambda item:item['post_equity'])
                    decision.update(decision='REBALANCE' if decision['orders'] else 'HOLD',
                                    reason='matched_initial_target' if name=='initial_mix_buy_and_hold' else 'equal_weight_target')
                else:
                    decision={'values':held,'weights':held/held.sum(),'orders':[],
                        'post_equity':value,'cost':0.,'commission':0.,'spread_cost':0.,'cash':0.,
                        'accounting_residual':0.,'traded_value':0.,'decision':'HOLD','reason':'buy_and_hold'}
                for order in decision['orders']:
                    i=order.pop('asset_index')
                    order['asset_id']=assets[i]
                    order['quantity_model_units']=order['midpoint_value']/float(quote[i])
                    official_engine_fee=float(price_order(Order(order['side'],Decimal(str(order['execution_value']))),tariffs[order['side']]).fee)
                    if abs(official_engine_fee-order['commission'])>1e-10:
                        raise RuntimeError('Scenario fee differs from Step 4.10 transaction engine')
                    if order['side']=='SELL' and order['quantity_model_units']>units[i]+1e-9:
                        raise RuntimeError('Sale exceeds held model units')
                if decision['orders']:
                    units=decision['values']/quote
                elif last_boundary is None:
                    raise ValueError('Initial capital could not be invested')
                if np.any(units<0) or abs(float(units@quote)-decision['post_equity'])>max(1e-7,value*1e-10):
                    raise RuntimeError('Model units violate self-financing accounting')
                value=float(units@quote)
                cost+=decision['cost']; commissions+=decision['commission']; spread+=decision['spread_cost']
                turnover+=decision['traded_value']
                decisions.append({'month':str(month)[:7],'date':str(day),'decision':decision['decision'],
                    'reason':decision['reason'],'model_available':not stale if adaptive else None,
                    'weights_after':dict(zip(assets,(units*quote/value).tolist())),
                    'equity_after':value,'cost':decision['cost'],'commission':decision['commission'],
                    'spread_cost':decision['spread_cost'],'orders':decision['orders'],'cash':0.0,
                    'accounting_residual':decision['accounting_residual'],
                    'utility_gain':decision.get('utility_gain'),'search':decision.get('search')})
                last_boundary=month
            daily.append({'date':str(day),'value':value,'cash':0.0})
        expected=(end.year-start.year)*12+end.month-start.month+1
        if len(monthly)!=expected or len(decisions)!=expected:
            raise ValueError('A valuation/decision month was skipped')
        stats=statistics(capital,daily,monthly,boundaries[start])
        cases[name]={**stats,'window':window,'regime_dynamics':dynamics,'trading_cost':cost,
            'commissions':commissions,'spread_cost':spread,'turnover_two_way_initial_equity':turnover/capital,
            'order_count':sum(len(r['orders']) for r in decisions),
            'unavailable_model_months':[r['month'] for r in decisions if r['model_available'] is False],
            'daily':daily,'monthly':monthly,'decisions':decisions,'calibrations':calibrations,
            'final_model_units':dict(zip(assets,units.tolist()))}
    return {'start':str(start),'end':str(end),'first_execution':str(boundaries[start]),
        'final_valuation':str(boundaries[next_month(end)]),'months':expected,'capital':capital,
        'currency':currency,'gamma':gamma,'max_weight':cap,'training_months':training_months,
        'components':components,'max_stale_months':max_stale_months,
        'cases':cases,'benchmark_initial_mix_source':'Initial rolling/classic allocation, known at the first decision; no future return selection',
        'simulation':True,'execution_model':'continuous_model_units_not_broker_orders',
        'scenario':{'fixed_fee_per_order':fee,'full_bid_ask_spread_bps':spread_bps,
                    'source':'User-defined hypothetical assumptions, not official broker tariffs'},
        'search':{'weight_step':step,'continuous_optimality_guaranteed':False,'grid_targets':len(grid)},
        'unavailable_policy':'Hold existing positions; repair only a breached weight cap; initial model must be available',
        'statistic_policy':{'currency_basis':'nominal','daily_annualization':252,'cagr':'actual days / 365.25',
            'sharpe_reference_rate':0,'entry_cost_in_daily_returns':True,
            'monthly_valuation':'next first common close before the next rebalance',
            'daily_valuation':'post-trade close; initial cost is the first return observation'},
        'limitations':['Continuous model units; no claim of broker fractional support or executable share lots',
            'Hypothetical close fills, fixed fees and spread; no taxes, market impact or additional slippage',
            'ETF ongoing expenses embedded in prices; not subtracted again',
            'Monthly signals use historical macro snapshots; prices are latest-provider histories',
            'Fixed present-day ETF universe; this does not certify survivorship-bias-free universe selection',
            'Model rules were developed after inspecting the period; this is a research walk-forward, not an untouched final test',
            'Weight cap applies at adaptive decisions, not between market moves; buy-and-hold benchmark may drift',
            'Nominal EUR results, no realized inflation adjustment']}


def save_report(report,output):
    output=Path(output); output.parent.mkdir(parents=True,exist_ok=True)
    temporary=output.with_suffix('.tmp')
    temporary.write_text(json.dumps(report,indent=2,allow_nan=False)+'\n'); temporary.replace(output)
    summary=output.with_name(output.stem+'_summary.csv')
    columns=['strategy','total_net_return','annualized_net_return','annualized_volatility_daily',
             'maximum_drawdown_daily','sharpe_zero_rf_daily','trading_cost','final_equity','order_count']
    with summary.open('w',newline='') as stream:
        writer=csv.DictWriter(stream,fieldnames=columns); writer.writeheader()
        writer.writerows({'strategy':name,**{k:case[k] for k in columns[1:]}} for name,case in report['cases'].items())
    sample_audit=output.with_name(output.stem+'_sample_audit.csv')
    columns=['strategy','decision_month','cutoff','model_status','macro_training_start','macro_training_end',
             'macro_training_observations','etf_training_observations','latest_training_return_month',
             'latest_training_return_available_on','decision_reason']
    with sample_audit.open('w',newline='') as stream:
        writer=csv.DictWriter(stream,fieldnames=columns); writer.writeheader()
        for name,case in report['cases'].items():
            for record,decision in zip(case['calibrations'],case['decisions']):
                macro,estimates=record['macro'],record['estimates']
                writer.writerow({'strategy':name,'decision_month':macro['decision_month'],
                    'cutoff':record['signal_cutoff'],'model_status':macro['status'],
                    'macro_training_start':macro.get('history_observation_start'),
                    'macro_training_end':macro.get('history_observation_end'),
                    'macro_training_observations':macro.get('history_observations'),
                    'etf_training_observations':estimates.get('observations'),
                    'latest_training_return_month':record['latest_training_return_month'],
                    'latest_training_return_available_on':max((r['latest_return_available_on'] for r in estimates.get('paired_months',[])),default=None),
                    'decision_reason':decision['reason']})
    daily_csv=output.with_name(output.stem+'_daily_nav.csv')
    with daily_csv.open('w',newline='') as stream:
        writer=csv.writer(stream); names=list(report['cases'])
        writer.writerow(['date',*names])
        for index,row in enumerate(report['cases'][names[0]]['daily']):
            writer.writerow([row['date'],*(report['cases'][name]['daily'][index]['value'] for name in names)])
    return summary


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--market-provenance',type=Path,default=ROOT/'data/processed/real_inputs/market_provenance.json')
    parser.add_argument('--vintages',type=Path,default=ROOT/'data/processed/expanded_macro/macro_selected_vintages.csv')
    parser.add_argument('--feature-manifest',type=Path,default=ROOT/'data/processed/expanded_macro/macro_feature_manifest.json')
    parser.add_argument('--asset',action='append')
    parser.add_argument('--end',help='Last investment month; default latest completed close-to-close interval')
    parser.add_argument('--months',type=int,default=36)
    parser.add_argument('--capital',type=float,default=10000)
    parser.add_argument('--gamma',type=float,default=10)
    parser.add_argument('--max-weight',type=float,default=.65)
    parser.add_argument('--scenario-fee',type=float,required=True)
    parser.add_argument('--scenario-spread-bps',type=float,required=True)
    parser.add_argument('--weight-step',type=float,default=.01)
    parser.add_argument('--training-months',type=int,default=120)
    parser.add_argument('--components',type=int,default=6)
    parser.add_argument('--max-stale-months',type=int,default=3)
    parser.add_argument('--currency',default='EUR')
    parser.add_argument('--output',type=Path,default=ROOT/'data/processed/real_backtest/walk_forward_3y.json')
    args=parser.parse_args()
    try:
        if args.months<1:
            raise ValueError('Expected at least one investment month')
        ids,prices,boundaries,source=load_closes(args.market_provenance,ROOT,args.asset,args.currency)
        end=month_start(args.end) if args.end else shift(max(boundaries),-1)
        start=shift(end,-args.months+1)
        features=read_feature_manifest(args.feature_manifest,start)
        macro=VintagePanel(read_vintages(args.vintages),features)
        returns=aligned_returns(prices,boundaries,ids)
        panel=ReturnPanel(returns,ids)
        report=run_research(macro,panel,prices,boundaries,ids,start=start,end=end,capital=args.capital,
            gamma=args.gamma,cap=args.max_weight,fee=args.scenario_fee,spread_bps=args.scenario_spread_bps,
            step=args.weight_step,training_months=args.training_months,components=args.components,currency=args.currency,
            max_stale_months=args.max_stale_months)
        report['source']={**source,'macro_sha256':sha(args.vintages),'manifest_sha256':sha(args.feature_manifest),
            'return_alignment':'first common close to next first common close',
            'return_availability':'day after ending common close; strict-before next decision cutoff',
            'fixed_assets':ids}
        report['source_paths']={'vintages':str(args.vintages.resolve()),'feature_manifest':str(args.feature_manifest.resolve()),'market_provenance':str(args.market_provenance.resolve())}
        summary=save_report(report,args.output)
        print(f"REAL PRICES / SIMULATED COSTS / CONTINUOUS MODEL UNITS: {report['first_execution']} to {report['final_valuation']}")
        for name,case in report['cases'].items():
            print(f"{name:28} return {case['total_net_return']:+.2%} CAGR {case['annualized_net_return']:.2%} "
                  f"vol {case['annualized_volatility_daily']:.2%} DD {case['maximum_drawdown_daily']:.2%} "
                  f"cost {case['trading_cost']:.2f} {args.currency}")
        print(f'Saved {args.output} and {summary}')
        return 0
    except (OSError,ValueError,KeyError,TypeError,RuntimeError) as exc:
        parser.exit(2,f'Cannot run real-price research walk-forward: {exc}\n')


if __name__=='__main__': raise SystemExit(main())
