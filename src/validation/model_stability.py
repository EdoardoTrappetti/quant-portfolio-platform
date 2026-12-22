"""Offline, frozen-input robustness study of the real allocation engine. No tuning."""
import argparse
import copy
import csv
from datetime import date
import hashlib
import json
from pathlib import Path
import shutil
import numpy as np
from ..data_collection.etf_universe_pipeline import digest,run as audit_market
from ..portfolio.proposal_performance import eligible_period
from ..portfolio.profile_walk_forward import prepare,run_case,dump
from ..portfolio.personalized_allocation import load_profile,risk_constraints
from ..portfolio.real_data_walk_forward import load_closes,aligned_returns,shift
from ..portfolio.scalable_cost_allocation import allocate
from .backend_validation import paired_bootstrap

ROOT=Path(__file__).resolve().parents[2]
PROFILES=('prudente','bilanciato','dinamico')
STRATEGIES=('rolling_markov','rolling_independent','expanding_markov','expanding_independent',
            'rolling_unconditional','expanding_unconditional','constrained_equal_periodic','constrained_equal_buy_hold')


def encoded(value):return json.dumps(value,sort_keys=True,allow_nan=False)


def freeze(config_path,output,*,capital,horizon,root=ROOT):
    root=Path(root);output=Path(output);output.mkdir(parents=True,exist_ok=True)
    path=output/'spec.json'
    if path.exists():return json.loads(path.read_text())
    config=json.loads(Path(config_path).read_text());source={};inputs={}
    for key in ('catalog','profiles','vintages','feature_manifest'):
        original=root/config[key];target=output/(key+original.suffix)
        shutil.copyfile(original,target);source[key]=str(target.resolve());inputs[str(target.resolve())]=digest(target)
    cache=root/config['cache']
    sources=[]
    catalog=json.loads(Path(source['catalog']).read_text())
    for a in catalog['assets']:
        if not a.get('enabled',True):continue
        ident='|'.join(a[k] for k in ('isin','exchange','ticker','trading_currency'))
        p=cache/f"{a['provider_symbol']}_{config['cache_start']}_{config['cache_end']}.json"
        sha=digest(p);inputs[str(p.resolve())]=sha
        sources.append({'asset_id':ident,'symbol':a['provider_symbol'],'cache':str(p.resolve()),'cache_sha256':sha})
    probe=output/'input_prices.json';dump({'sources':sources},probe)
    ids,prices,bounds,_=load_closes(probe,root)
    wanted,start,end=eligible_period(prices,bounds,ids,config['cache_end'],36)
    audit=audit_market(source['catalog'],start=date.fromisoformat(config['cache_start']),end=date.fromisoformat(config['cache_end']),
        cutoff=start,evaluation_end=shift(end,1),cache=cache,output=output/'market',offline=True,requested_assets=ids,min_training_months=36)
    if not audit['ready_for_research'] or set(audit['selected_assets'])!=set(ids):raise ValueError('Every frozen instrument must pass the historical audit')
    market=output/'market/market_provenance.json';inputs[str(market.resolve())]=digest(market)
    spec={'schema_version':1,'paths':source,'market':str(market.resolve()),'input_sha256':inputs,'assets':ids,
          'start':str(start),'end':str(end),'requested_start':str(wanted),'as_of':config['cache_end'],
          'capital':capital,'horizon':horizon,'fee':config['scenario_fee'],'spread_bps':config['scenario_spread_bps'],
          'cap':.65,'training_months':120,'components':6,'min_months':36,'seed':20261215,
          'bootstrap_draws':12,'bootstrap_recent_months':6,'bootstrap_block_months':3,
          'diagnostic_thresholds':{'mean_one_way_weight_change':.10,'p95_one_way_weight_change':.25},
          'protocol':'Descriptive robustness checks, thresholds fixed before this run; no best parameter selected. Historical period already inspected; no untouched holdout.'}
    dump(spec,path);return spec


def verify_inputs(spec):
    for path,sha in spec['input_sha256'].items():
        if digest(path)!=sha:raise ValueError('Frozen input changed: '+path)


def engine_hash(root=ROOT):
    paths=sorted((Path(root)/'src').rglob('*.py'))
    return hashlib.sha256(''.join(str(p.relative_to(root))+digest(p) for p in paths).encode()).hexdigest()


def forecasts(spec,output,*,training_months=120,components=6,recompute=False):
    windows=('rolling','expanding') if (training_months,components)==(120,6) else ('rolling',)
    key=f'{training_months}_{components}'
    path=Path(output)/('forecasts_'+key+'.json');p={k:Path(v) for k,v in spec['paths'].items()}
    identity=hashlib.sha256(encoded({'spec':spec,'engine':engine_hash(),'training':training_months,'components':components}).encode()).hexdigest()
    if path.exists() and not recompute:
        cache=json.loads(path.read_text())
        if cache.get('binding')==identity:
            ids,prices,bounds,source=load_closes(spec['market'],ROOT)
            byid={'|'.join(a[k] for k in ('isin','exchange','ticker','trading_currency')):a for a in json.loads(Path(p['catalog']).read_text())['assets']}
            return {'ids':ids,'assets':[byid[a] for a in ids],'prices':prices,'boundaries':bounds,'source':cache['source'],
                    'forecasts':cache['forecasts'],'start':date.fromisoformat(spec['start']),'end':date.fromisoformat(spec['end'])}
    print('Stima mensile:',key,flush=True)
    prepared=prepare(p['catalog'],spec['market'],p['vintages'],p['feature_manifest'],start=date.fromisoformat(spec['start']),
        end=date.fromisoformat(spec['end']),training_months=training_months,components=components,min_months=spec['min_months'],windows=windows)
    dump({'binding':identity,'source':prepared['source'],'forecasts':prepared['forecasts']},path)
    return prepared


def weight_distance(left,right):
    l={r['month']:r for r in left['decisions']};r={r['month']:r for r in right['decisions']}
    if set(l)!=set(r):raise ValueError('Weight comparison requires identical decision months')
    rows=[]
    for month in sorted(l):
        a=l[month]['weights_after'];b=r[month]['weights_after']
        if set(a)!=set(b):raise ValueError('Weight comparison requires the exact same universe')
        delta=np.array([abs(a[k]-b[k]) for k in a]);sa={k for k in a if a[k]>1e-6};sb={k for k in b if b[k]>1e-6}
        rows.append({'month':month,'one_way_weight_change':float(delta.sum()/2),'max_asset_change':float(delta.max()),
                     'support_jaccard':len(sa&sb)/len(sa|sb) if sa|sb else 1.})
    values=[r['one_way_weight_change'] for r in rows]
    return {'mean_one_way_weight_change':float(np.mean(values)),'p95_one_way_weight_change':float(np.quantile(values,.95)),
            'maximum_one_way_weight_change':max(values),'monthly':rows}


def independent_ledger(case,prepared):
    """Rebuild units and wealth from order cash flows, without using weights_after."""
    ids=prepared['ids'];indices={a:i for i,a in enumerate(ids)};units=np.zeros(len(ids));cash=float(case['capital'])
    events={r['date']:r for r in case['decisions']};errors=[];max_error=0.;tol=max(1e-6,case['capital']*1e-9)
    for row in case['daily']:
        day=date.fromisoformat(row['date']);quote=prepared['prices'][day];event=events.get(row['date'])
        if event:
            if event.get('latest_training_return_available_on') and event['latest_training_return_available_on']>=event['month']+'-01':errors.append('future_training_return')
            for order in event['orders']:
                i=indices[order['asset_id']];quantity=order['midpoint_value']/quote[i]
                if order['side']=='SELL':
                    if quantity>units[i]+tol/quote[i]:errors.append('oversell')
                    units[i]-=quantity
                elif order['side']=='BUY':units[i]+=quantity
                else:errors.append('unknown_side')
                cash+=order['cash_flow']
                if cash < -tol:errors.append('negative_path_cash')
        error=abs(float(units@quote)+cash-row['value']);max_error=max(max_error,error)
        if error>tol:errors.append('wealth_mismatch')
        if abs(cash)>tol:errors.append('uninvested_cash')
        if min(units)<-tol:errors.append('negative_units')
    return {'status':'pass' if not errors else 'fail','max_wealth_error_eur':max_error,'issues':sorted(set(errors))}


def training_sample(prepared,month,training_months=120):
    rows=aligned_returns(prepared['prices'],prepared['boundaries'],prepared['ids']);paired={}
    for r in rows:
        if shift(month,-training_months)<=r.month<month and r.available_on<month:paired.setdefault(r.month,{})[r.asset_id]=r.value
    x=np.array([[paired[m][a] for a in prepared['ids']] for m in sorted(paired) if len(paired[m])==len(prepared['ids'])])
    if len(x)<36:raise ValueError('Insufficient strictly pre-decision bootstrap history')
    return x


def bootstrap_stability(case,prepared,profile,spec):
    upper,A,b=risk_constraints(prepared['assets'],profile,spec['cap']);ids=prepared['ids'];units=np.zeros(len(ids));rows=[]
    selected={r['month'] for r in case['decisions'][-spec['bootstrap_recent_months']: ]}
    for decision in case['decisions']:
        day=date.fromisoformat(decision['date']);month=day.replace(day=1);quote=prepared['prices'][day]
        held=units*quote
        tolerance=max(1e-8,spec['capital']*1e-12)
        if np.any(held < -tolerance):raise ValueError('Negative reconstructed baseline holdings')
        held[np.abs(held)<tolerance]=0.  # Only floating-point ledger dust, below monetary accounting tolerance.
        equity=float(held.sum()) if held.any() else spec['capital']
        record=prepared['forecasts'][decision['month']]['rolling_markov']
        if decision['month'] in selected and record['status']=='ok':
            x=training_sample(prepared,month);mu=np.array(record['mu']);cov=np.array(record['cov']);n=len(x)
            rng=np.random.default_rng(spec['seed']+month.year*12+month.month)
            for draw in range(spec['bootstrap_draws']):
                starts=rng.integers(0,n,size=int(np.ceil(n/spec['bootstrap_block_months'])))
                idx=np.concatenate([(s+np.arange(spec['bootstrap_block_months']))%n for s in starts])[:n];sample=x[idx]
                perturbed_mu=mu+(sample.mean(axis=0)-x.mean(axis=0))*12
                perturbed_cov=.8*cov+.2*np.atleast_2d(np.cov(sample,rowvar=False,ddof=0))*12
                try:
                    result=allocate(equity,held,perturbed_mu,perturbed_cov,gamma=profile['gamma'],upper=upper,group_matrix=A,group_caps=b,
                        fee=spec['fee'],spread_bps=spec['spread_bps'],horizon=spec['horizon'])
                    baseline=np.array([decision['weights_after'][a] for a in ids]);delta=abs(result['weights']-baseline)
                    rows.append({'status':'ok','month':decision['month'],'draw':draw,'training_observations':n,'one_way_weight_change':float(delta.sum()/2),'max_asset_change':float(delta.max())})
                except (ValueError,RuntimeError) as exc:
                    rows.append({'status':'blocked','month':decision['month'],'draw':draw,'reason':str(exc)})
        # Keep the SAME baseline account for each shock, then advance only baseline holdings.
        for order in decision['orders']:
            i=ids.index(order['asset_id']);units[i]+=(1 if order['side']=='BUY' else -1)*order['midpoint_value']/quote[i]
    values=[r['one_way_weight_change'] for r in rows if r.get('status')=='ok']
    return {'status':'ok' if values else 'unavailable','blocked_draws':sum(r['status']=='blocked' for r in rows),'draws':len(rows),'months':len({r['month'] for r in rows}),
        'mean_one_way_weight_change':float(np.mean(values)) if values else None,'p95_one_way_weight_change':float(np.quantile(values,.95)) if values else None,
        'policy':'Same baseline holdings/equity; pre-cutoff paired 3-month circular blocks; mean shift and 20% bootstrap covariance mixture. Stress test, not a posterior or calibrated confidence interval.', 'rows':rows}


def case_run(prepared,profile,spec,output,name,*,recompute=False,**changes):
    params=dict(strategy='rolling_markov',capital=spec['capital'],fee=spec['fee'],spread_bps=spec['spread_bps'],cap=spec['cap'],horizon=spec['horizon']);params.update(changes)
    binding=hashlib.sha256(encoded({'spec':spec,'source':prepared['source'],'forecasts':prepared['forecasts'],'params':params,'profile':profile,'engine':engine_hash()}).encode()).hexdigest()
    path=Path(output)/'cases'/(name+'.json')
    if path.exists() and not recompute:
        cached=json.loads(path.read_text())
        if cached.get('binding')==binding:return cached['case']
    print('Valutazione:',name,flush=True)
    try:case=run_case(prepared,profile,**params);case['independent_ledger']=independent_ledger(case,prepared)
    except (ValueError,RuntimeError) as exc:case={'status':'blocked','reason':str(exc)}
    dump({'binding':binding,'case':case},path);return case


def study(spec,output,*,recompute=False):
    verify_inputs(spec);fingerprint=engine_hash();base=forecasts(spec,output,recompute=recompute)
    profiles={p:load_profile(spec['paths']['profiles'],p) for p in PROFILES};cases={};sensitivity={};bootstrap={};comparisons={}
    for name,p in profiles.items():
        for strategy in STRATEGIES:
            key=name+'__'+strategy;cases[key]=case_run(base,p,spec,output,key,strategy=strategy,recompute=recompute)
        baseline=cases[name+'__rolling_markov']
        if baseline['status']!='ok':raise ValueError('Baseline blocked: '+name+' '+baseline.get('reason',''))
        for label,change in [('gamma_minus_10pct',{'gamma':p['gamma']*.9}),('gamma_plus_10pct',{'gamma':p['gamma']*1.1}),
                             ('cost_stress',{'fee':5,'spread_bps':30}),('zero_cost',{'fee':0,'spread_bps':0}),
                             ('capital_1000',{'capital':1000}),('capital_100000',{'capital':100000})]:
            key=name+'__'+label;c=case_run(base,p,spec,output,key,recompute=recompute,**change);cases[key]=c
            sensitivity[key]={'status':c['status'],'parameters':change,'distance':weight_distance(baseline,c) if c['status']=='ok' else None}
        for other in ('rolling_independent','expanding_markov','rolling_unconditional','constrained_equal_periodic','constrained_equal_buy_hold'):
            c=cases[name+'__'+other]
            comparisons[name+'__minus__'+other]=[paired_bootstrap(baseline,c,block=b,repetitions=2000,seed=spec['seed']) for b in (3,12)]
        print('Bootstrap pesi:',name,flush=True);bootstrap[name]=bootstrap_stability(baseline,base,p,spec)
    for label,months,components in [('window_96',96,6),('window_144',144,6),('pca_4',120,4),('pca_8',120,8)]:
        changed=forecasts(spec,output,training_months=months,components=components,recompute=recompute)
        for name,p in profiles.items():
            key=name+'__'+label;c=case_run(changed,p,spec,output,key,recompute=recompute);cases[key]=c
            sensitivity[key]={'status':c['status'],'parameters':{'training_months':months,'components':components},
                'distance':weight_distance(cases[name+'__rolling_markov'],c) if c['status']=='ok' else None}
    verify_inputs(spec)
    if engine_hash()!=fingerprint:raise ValueError('Source code changed during validation')
    metrics=('status','total_net_return','annualized_net_return','annualized_volatility_daily','maximum_drawdown_daily','trading_cost','order_count','complete_months','independent_ledger','reason')
    summary={k:{m:c[m] for m in metrics if m in c} for k,c in cases.items()}
    diagnostics={}
    for name in PROFILES:
        b=bootstrap[name];small=[sensitivity[name+'__'+c] for c in ('gamma_minus_10pct','gamma_plus_10pct')]
        stable=(b['status']=='ok' and b['blocked_draws']==0 and b['mean_one_way_weight_change']<=spec['diagnostic_thresholds']['mean_one_way_weight_change'] and b['p95_one_way_weight_change']<=spec['diagnostic_thresholds']['p95_one_way_weight_change'])
        diagnostics[name]={'bootstrap_weights':'within_diagnostic_thresholds' if stable else 'sensitive_or_unavailable',
            'small_gamma_max_mean_change':max(c['distance']['mean_one_way_weight_change'] for c in small if c['distance']),
            'macro_unavailable_months':[m for m,r in base['forecasts'].items() if r['rolling_markov']['status']!='ok']}
    vol=[cases[p+'__rolling_markov']['annualized_volatility_daily'] for p in PROFILES]
    report={'schema_version':1,'spec':spec,'engine_sha256':fingerprint,'cases':summary,'paired_comparisons':comparisons,
        'path_sensitivity':sensitivity,'bootstrap_stability':bootstrap,'diagnostics':diagnostics,
        'observed_profile_risk_ordering':bool(vol[0]<=vol[1]<=vol[2]),
        'ledger_checks_pass':all(c['status']=='ok' and c['independent_ledger']['status']=='pass' for c in cases.values()),
        'status':'research_validation_no_certification','limitations':[
            'Retrospectively fixed current universe and inspected historical period; no independent final holdout.',
            'Latest provider price histories; unavailable historical price revisions and survivor/selection bias remain.',
            'Hypothetical fees/spread, continuous long-only units; no taxes, market impact or broker execution guarantee.',
            'Macro release/revision availability and monthly pre-cutoff return checks reused; unavailable forecasts trigger documented HOLD/profile-repair fallback.',
            'Multiple descriptive comparisons; no parameter winner selected and no unadjusted significance claim.',
            'Weight bootstrap is a conditional sensitivity stress, not regime-model refitting or a calibrated uncertainty distribution.',
            'Current composition overlaps are not retroactively injected; country/issuer concentration limits require a separate validation.']}
    dump(report,Path(output)/'report.json');export(report,cases,output);return report


def export(report,cases,output):
    output=Path(output);fields=['case','status','total_net_return','annualized_net_return','annualized_volatility_daily','maximum_drawdown_daily','trading_cost','order_count']
    with (output/'performance.csv').open('w',newline='') as stream:
        writer=csv.DictWriter(stream,fieldnames=fields);writer.writeheader()
        for key,c in report['cases'].items():writer.writerow({'case':key,**{f:c.get(f) for f in fields[1:]}})
    import matplotlib
    matplotlib.use('Agg')
    import matplotlib.pyplot as plt
    fig,axes=plt.subplots(1,3,figsize=(15,4.4))
    for ax,p in zip(axes,PROFILES):
        for strategy,label,color in [('rolling_markov','Macro + Markov','#7122df'),('rolling_independent','Macro classico','#a575d5'),('rolling_unconditional','Senza macro','#168b83'),('constrained_equal_periodic','Equiparità con vincoli','#b27536')]:
            c=cases[p+'__'+strategy]
            if c['status']!='ok':continue
            ax.plot([date.fromisoformat(r['date']) for r in c['daily']],[r['value']/c['capital']*100 for r in c['daily']],label=label,color=color,linewidth=1.5)
        ax.set_title(p.capitalize());ax.set_ylabel('Capitale iniziale = 100');ax.grid(alpha=.2);ax.tick_params(axis='x',rotation=35)
    axes[-1].legend(fontsize=8);fig.suptitle('Verifica storica descrittiva · costi ipotetici · universo attuale fisso');fig.tight_layout();fig.savefig(output/'performance.png',dpi=150);plt.close(fig)
    fig,ax=plt.subplots(figsize=(10,4));width=.24;x=np.arange(3)
    for offset,(key,label,color) in enumerate([('gamma_plus_10pct','Gamma +10%','#a575d5'),('pca_4','PCA: 4 componenti','#7122df'),('window_96','Finestra: 96 mesi','#168b83')]):
        ax.bar(x+(offset-1)*width,[100*report['path_sensitivity'][p+'__'+key]['distance']['mean_one_way_weight_change'] for p in PROFILES],width,label=label,color=color)
    ax.set_xticks(x,PROFILES);ax.set_ylabel('Quota media riallocata rispetto alla base (%)');ax.set_title('Sensibilità dei pesi lungo il percorso storico');ax.legend();ax.grid(axis='y',alpha=.2);fig.tight_layout();fig.savefig(output/'stability.png',dpi=150);plt.close(fig)
    lines=['# Validazione e stabilità del modello','',f"Periodo: {report['spec']['start']} → {report['spec']['end']}; {len(report['spec']['assets'])} strumenti; orizzonte di utilità {report['spec']['horizon']} anni.",'','Confronto descrittivo: non certifica superiorità futura né costituisce un holdout indipendente.','',
        '| Profilo | Metodo | Rendimento netto | Volatilità | Calo massimo | Costi EUR |','|---|---|---:|---:|---:|---:|']
    for p in PROFILES:
        for s in STRATEGIES:
            c=report['cases'][p+'__'+s]
            if c['status']=='ok':lines.append(f"| {p} | {s} | {c['total_net_return']:+.2%} | {c['annualized_volatility_daily']:.2%} | {c['maximum_drawdown_daily']:.2%} | {c['trading_cost']:.2f} |")
    lines+=['','## Sensibilità delle stime','']
    for p,b in report['bootstrap_stability'].items():lines.append(f"- {p}: riallocazione media {b['mean_one_way_weight_change']:.2%}, percentile 95 {b['p95_one_way_weight_change']:.2%}; {b['draws']} prove su {b['months']} mesi.")
    lines+=['','## Limiti','']+['- '+v for v in report['limitations']]
    (output/'risultati.md').write_text('\n'.join(lines)+'\n')


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--config',type=Path,default=ROOT/'config/investment_workflow_frontend.json')
    parser.add_argument('--output',type=Path,default=ROOT/'data/processed/model_validation/current')
    parser.add_argument('--capital',type=float,default=10000);parser.add_argument('--horizon-years',type=float,default=5)
    parser.add_argument('--recompute',action='store_true');args=parser.parse_args()
    if not np.isfinite(args.capital) or args.capital<=0 or not np.isfinite(args.horizon_years) or args.horizon_years<=0:parser.error('Positive finite capital and horizon required')
    spec=freeze(args.config,args.output,capital=args.capital,horizon=args.horizon_years)
    if spec['capital']!=args.capital or spec['horizon']!=args.horizon_years:parser.error('Existing study has different parameters; choose a new --output directory')
    report=study(spec,args.output,recompute=args.recompute)
    for p in PROFILES:
        c=report['cases'][p+'__rolling_markov'];b=report['bootstrap_stability'][p]
        print(f"{p:12} rendimento {c['total_net_return']:+.2%} volatilità {c['annualized_volatility_daily']:.2%} drawdown {c['maximum_drawdown_daily']:.2%} · spostamento medio pesi {b['mean_one_way_weight_change']:.2%}")
    print('Contabilità indipendente:',report['ledger_checks_pass']);print('Report:',args.output/'risultati.md')
    return 0 if report['ledger_checks_pass'] else 2


if __name__=='__main__':raise SystemExit(main())
