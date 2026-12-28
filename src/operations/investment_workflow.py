"""One operational path: refresh -> checks -> new/existing allocation -> look-through -> paper audit."""
import argparse
from datetime import date,datetime,timezone,timedelta
import hashlib
import json
from pathlib import Path
import subprocess
import sqlite3
from zoneinfo import ZoneInfo
import sys
import uuid
from ..data_collection.etf_universe_pipeline import load_catalog,digest
from ..portfolio.personalized_allocation import propose,save,eligible_candidates
from ..portfolio.universe_selection import resolve,pairs,exact_assets
from ..portfolio.lookthrough import analyze
from ..portfolio.paper_portfolio import record,policy_snapshot
ROOT=Path(__file__).resolve().parents[2]


def macro_refresh_coverage(folder,manifest,cutoff):
    from ..models.adaptive_regime_engine import read_feature_manifest,read_vintages,VintagePanel
    required=set(read_feature_manifest(Path(manifest),cutoff))
    audit=json.loads((Path(folder)/'macro_expansion_audit.json').read_text())
    statuses={r['feature']:r['status'] for r in audit['series']}
    if any(statuses.get(f)!='ok' for f in required):raise ValueError('Refresh failed for a required frozen macro feature')
    panel=VintagePanel(read_vintages(Path(folder)/'macro_candidates_vintages.csv'),sorted(required));known=panel.snapshot(cutoff)
    if not known:raise ValueError('No complete macro snapshot before decision cutoff')
    last=max(known);age=(cutoff.year-last.year)*12+cutoff.month-last.month
    if age>3:raise ValueError('Refreshed macro inputs are stale')
    return [f for f,status in statuses.items() if status!='ok' and f not in required]


def run(*,config_path,mode,as_of,capital=None,holdings=None,contribution=0,profile='bilanciato',exposures=None,choices=None,
        refresh=False,refresh_holdings=False,market_python=None,root=ROOT,output_root=None,paper_account=None,paper_database=None,executor=None,proposer=None,gamma=None,max_weight=.65,horizon_years=1,inflation=None,window=None,dynamics=None,asset_ids=None,broker_profile=None,confirmed_asset_ids=None,account_terms_confirmed=False):
    root=Path(root);config=json.loads(Path(config_path).read_text());when=datetime.now(timezone.utc);today=when.astimezone(ZoneInfo('Europe/Rome')).date()
    if config.get('schema_version')!=1 or mode not in ('new','existing'):raise ValueError('Invalid workflow/mode')
    if as_of>today:raise ValueError('Future allocation date')
    if mode=='new' and (capital is None or holdings is not None):raise ValueError('New investor: capital required, no holdings file')
    if mode=='existing' and (holdings is None or capital is not None):raise ValueError('Existing investor: holdings required, use contribution instead of capital')
    if refresh and as_of!=today:raise ValueError('Live refresh only for today; historical replay uses frozen inputs')
    def path(key):
        p=(root/config[key]).resolve()
        if root.resolve() not in p.parents:raise ValueError('Configured inputs must stay inside project')
        return p
    for k in ('catalog','profiles','cache','vintages','feature_manifest','holdings_directory'):path(k)
    folder=Path(output_root or root/'data/processed/operational_runs')/(when.strftime('%Y%m%dT%H%M%S%f')+'_'+uuid.uuid4().hex[:8]);folder.mkdir(parents=True,exist_ok=False)
    account=json.loads(Path(holdings).read_text()) if holdings else {'currency':'EUR','cash':capital,'positions':{}}
    input_files={k:{'path':str(path(k)),'sha256':digest(path(k))} for k in ('catalog','profiles','feature_manifest')}
    if holdings:input_files['account']={'path':str(Path(holdings).resolve()),'sha256':digest(holdings)}
    cache=path('cache');vintages=path('vintages');start=date.fromisoformat(config.get('cache_start','2010-01-01'));end=date.fromisoformat(config['cache_end'])
    policy=policy_snapshot(root,{'workflow':config,'profile':profile,'exposures':exposures,'choices':choices,
        'asset_ids':asset_ids,'broker_profile':broker_profile,'confirmed_asset_ids':confirmed_asset_ids,'gamma':gamma,'max_weight':max_weight,'horizon_years':horizon_years,'inflation':inflation,'window':window,'dynamics':dynamics,
        'catalog_sha256':input_files['catalog']['sha256'],'profile_policy_sha256':input_files['profiles']['sha256']})
    stages=[];report=None;checks={}
    try:
        if refresh:
            cache=folder/'price_cache';end=as_of
            cutoff=as_of.replace(day=1)
            if end==cutoff:raise ValueError('First-of-month refresh requires a completed current-month session; use next day')
            commands=[('market_refresh',[str(market_python or sys.executable),'-m','src.data_collection.operational_market_refresh','--catalog',str(path('catalog')),
                '--cache',str(cache),'--download-start',str(start),'--download-end',str(end),'--selection-cutoff',str(cutoff),'--evaluation-end',str(cutoff),'--output-dir',str(folder/'market')]),
              ('macro_refresh',[sys.executable,'-m','src.data_collection.macro_dataset_pipeline','--catalog',str(root/'config/macro_candidates.json'),
                '--start','2023-11','--end',(cutoff-timedelta(days=1)).strftime('%Y-%m'),'--cache',str(root/'data/raw/macro_expansion'),'--output-dir',str(folder/'macro')])]
            for name,command in commands:
                completed=(executor or subprocess.run)(command,cwd=str(root),capture_output=True,text=True,timeout=3600,check=False)
                from .backend_pipeline import redact
                (folder/(name+'.log')).write_text(redact(completed.stdout+'\n'+completed.stderr))
                warning=[]
                if name=='macro_refresh':warning=macro_refresh_coverage(folder/'macro',path('feature_manifest'),cutoff)
                accepted=completed.returncode==0 or (name=='macro_refresh' and bool(warning))
                stages.append({'name':name,'status':'complete_with_excluded_candidate_errors' if warning else 'complete' if accepted else 'blocked','excluded_candidate_errors':warning})
                if not accepted:raise ValueError(name+' failed; see stage log')
            audit=json.loads((folder/'market/admissibility_report.json').read_text())
            if not audit['ready_for_research']:raise ValueError('Refreshed market audit blocked; no stale fallback')
            input_files['market_audit']={'path':str(folder/'market/admissibility_report.json'),'sha256':digest(folder/'market/admissibility_report.json')}
            input_files['provider_payload_audit']={'path':str(folder/'market/provider_payload_audit.json'),'sha256':digest(folder/'market/provider_payload_audit.json')}
            vintages=folder/'macro/macro_candidates_vintages.csv'
        input_files['vintages']={'path':str(vintages),'sha256':digest(vintages)}
        catalog=load_catalog(path('catalog'));all_keys=list(dict.fromkeys(a['exposure'] for a in catalog['assets'] if a.get('enabled',True)))
        requested=asset_ids
        if asset_ids is not None:
            if exposures is not None or choices:raise ValueError('Scegli strumenti oppure categorie.')
            selected=exact_assets(catalog,asset_ids)
            from ..data_collection.etf_universe_pipeline import asset_id
            asset_ids=[asset_id(a) for a in selected]
            catalog={**catalog,'assets':selected}
        fee=config['scenario_fee'];broker_args={};broker_evidence=None
        if broker_profile is not None:
            if choices:raise ValueError('Con il piano broker usa --asset per indicare gli ISIN esatti; --choose non viene ignorato o sostituito.')
            from ..brokers.planning_catalog import profile as broker_plan,availability,fee_evidence,order_model
            from ..data_collection.etf_universe_pipeline import asset_id
            plan=broker_plan(broker_profile,root)
            if plan.get('requires_account_terms_confirmation') and account_terms_confirmed is not True:raise ValueError('Conferma di possedere il piano e i requisiti della tariffa selezionata.')
            confirmed=set(confirmed_asset_ids or [])
            active=[a for a in catalog['assets'] if a.get('enabled',True) and (exposures is None or a['exposure'] in {resolve(catalog,e) for e in exposures})]
            if confirmed-set(asset_id(a) for a in active):raise ValueError('Conferma riferita a strumenti non scelti.')
            states={asset_id(a):availability(a,broker_profile,root=root,as_of=as_of) for a in active}
            active=[a for a in active if states[asset_id(a)]['status']=='public_listed' or
                (states[asset_id(a)]['status']=='needs_account_confirmation' and asset_id(a) in confirmed and requested is not None)]
            if requested is not None and len(active)!=len(catalog['assets']):raise ValueError('Disponibilità degli ISIN scelti da confermare nel conto o prodotto non supportato.')
            if not active:raise ValueError('Nessuno strumento con disponibilità verificata: scegli gli ETF e confermali nel conto.')
            catalog={**catalog,'assets':active};asset_ids=[asset_id(a) for a in active]
            broker_evidence=fee_evidence(broker_profile,as_of=as_of,root=root)
            cost_model=order_model(broker_profile,active,as_of=as_of,root=root)
            from ..portfolio.priced_execution import compile_costs
            compiled=compile_costs(cost_model);fee=compiled.constant if compiled.constant is not None else 0.
            broker_args={'asset_ids':asset_ids,'fee_model':cost_model}
            input_files['broker_terms']={'path':str(root/'config/broker_terms_frontend.json'),'sha256':digest(root/'config/broker_terms_frontend.json')}
        elif asset_ids is not None:broker_args={'asset_ids':asset_ids}
        keys=list(dict.fromkeys(a['exposure'] for a in catalog['assets'] if a.get('enabled',True))) if asset_ids is not None else ([resolve(catalog,e) for e in exposures] if exposures else all_keys)
        model_as_of=date.fromisoformat(config['model_as_of']) if config.get('model_cadence')=='monthly' and not refresh else as_of
        available,_,diagnostics=eligible_candidates(catalog,keys,cache,start,end,model_as_of.replace(day=1),model_as_of,36)
        checks={'candidate_checks':diagnostics,'as_of':str(as_of),'live_request':as_of==today,
            'provider_payload_audit':str(folder/'market/provider_payload_audit.json') if refresh else None,
            'data_policy':'No allocation on stale/missing quotes or unavailable macro; no historical holdings injected into earlier decisions'}
        if asset_ids is not None and len(available)!=len(catalog['assets']):raise ValueError('Uno strumento scelto non supera i controlli: nessuna sostituzione automatica.')
        if not exposures and asset_ids is None:
            keys=[k for k in keys if any(a['exposure']==k for a,_ in available.values())]
            checks['excluded_exposures']=[k for k in all_keys if k not in keys]
        if not keys:raise ValueError('No currently eligible exposure')
        monthly_args={}
        if config.get('model_cadence')=='monthly' and not refresh:
            from ..data_collection.recent_quotes import obtain
            checks['recent_quotes_status']='pending'
            quotes,evidence=obtain(root,path('catalog'),list(available),as_of)
            checks['recent_quotes_status']='verified'
            input_files['recent_quotes']=evidence
            monthly_args={'model_as_of':model_as_of,'execution_quotes':quotes}
        report=(proposer or propose)(catalog_path=path('catalog'),profiles_path=path('profiles'),profile_name=profile,as_of=as_of,
            cache=cache,cache_start=start,cache_end=end,vintages=vintages,feature_manifest=path('feature_manifest'),exposures=None if asset_ids is not None else keys,choices={} if asset_ids is not None else choices or {},
            capital=capital if capital is not None else 10000,holdings=account if mode=='existing' else None,contribution=contribution,
            fee=fee,spread_bps=config['scenario_spread_bps'],gamma=gamma,cap=max_weight,horizon=horizon_years,inflation=inflation,window=window or config.get('window','rolling'),dynamics=dynamics or config.get('dynamics','markov'),**monthly_args,**broker_args)
        if report['status']=='ok' and broker_profile is not None:
            if plan.get('max_account_equity') and report['capital_before']>plan['max_account_equity']:raise ValueError('Patrimonio oltre il limite supportato da questo piano broker.')
            report['scenario'].update(official_broker_tariff=True,official_fee_evidence=broker_evidence,spread_is_hypothetical=True,broker_profile=broker_profile)
            report['broker_availability']={k:{**v,'user_confirmed':k in confirmed} for k,v in states.items() if k in asset_ids}
            if requested is None:
                report['selection']['selection_mode']='broker_verified_universe'
                for pref in report['selection']['preferences']:pref['selection_origin']='broker_public_universe'
    except (OSError,ValueError,TypeError,KeyError,RuntimeError,subprocess.SubprocessError) as exc:
        if checks.get('recent_quotes_status')=='pending':checks['recent_quotes_status']='unavailable'
        report={'schema_version':1,'status':'blocked','reason':str(exc),'as_of':str(as_of),'profile_name':profile}
    if policy_snapshot(root,{})['code_sha256']!=policy['code_sha256']:
        report={'status':'blocked','as_of':str(as_of),'reason':'Source code changed during run; retry with a stable version'}
    report['operational_mode']=mode;report['operational_contribution']=contribution;report['operational_checks']=checks
    report['recorded_at']=datetime.now(timezone.utc).isoformat();report['input_evidence']=input_files
    report['is_current_allocation']=bool(report['status']=='ok' and as_of==today)
    if report['status']=='ok':
        if refresh or refresh_holdings:
            from ..data_collection.fund_holdings_collector import collect
            save(report,folder/'allocation_pre_diagnostics.json')
            needed=[r['asset_id'].split('|')[0] for r in report['portfolio'] if float(r['weight'])>1e-8]
            report['lookthrough_acquisition']=collect(path('catalog'),path('holdings_directory'),path('holdings_directory')/'raw',only=needed)
        report['overlap']=analyze(report['portfolio'],path('holdings_directory'),as_of=datetime.now(timezone.utc).isoformat() if as_of==today else str(as_of)+'T00:00:00+00:00',max_age_days=config.get('holdings_max_age_days',45))
        report['overlap']['decision_time_basis']='Only snapshots actually available by the stated decision time'
        from ..portfolio.etf_similarity import advise
        from ..brokers.trade_republic_bridge import review as broker_review
        report['similarity_advice']=advise(report['portfolio'],path('catalog'),path('holdings_directory'),as_of=report['overlap']['as_of'])
        if broker_profile is None:
            report['trade_republic_planning']=broker_review(report,as_of=report['overlap']['as_of'],catalog_path=path('catalog'),terms_path=root/config.get('broker_terms','config/broker_terms.json'),execution_sources=root/'config/broker_execution_sources.json')
        else:
            from ..brokers.planning_catalog import review
            try:report['broker_planning']=review(report,broker_profile,as_of=as_of,root=root)
            except (ValueError,KeyError,OSError) as exc:report={'status':'blocked','reason':str(exc),'as_of':str(as_of),'is_current_allocation':False,'operational_checks':checks}
            if broker_profile=='trade_republic' and report['status']=='ok':report['trade_republic_planning']=report['broker_planning']
    save(report,folder/'allocation.json')

    paper=None
    if paper_account:
        paper=record(paper_database or root/'data/paper/paper.sqlite',account_id=paper_account,initial_account=account,report=report,policy=policy)
        save(paper,folder/'paper_record.json')
    summary={'status':report['status'],'reason':report.get('reason'),'mode':mode,'as_of':str(as_of),'current':report['is_current_allocation'],
        'folder':str(folder),'stages':stages,'allocation':str(folder/'allocation.json'),'paper':paper,
        'overlap_status':report.get('overlap',{}).get('status'),'official_broker_execution':False}
    save(summary,folder/'run_summary.json');return summary


def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--config',type=Path,default=ROOT/'config/investment_workflow.json');p.add_argument('--mode',choices=('new','existing'),required=True)
    p.add_argument('--capital',type=float);p.add_argument('--holdings',type=Path);p.add_argument('--contribution',type=float,default=0);p.add_argument('--profile',choices=('prudente','bilanciato','dinamico'),default='bilanciato')
    p.add_argument('--as-of',type=date.fromisoformat,default=datetime.now(ZoneInfo("Europe/Rome")).date());p.add_argument('--exposure',action='append');p.add_argument('--choose',action='append');p.add_argument('--refresh',action='store_true');p.add_argument('--refresh-holdings',action='store_true');p.add_argument('--market-python',type=Path);p.add_argument('--paper-account');p.add_argument('--paper-database',type=Path)
    p.add_argument('--max-weight',type=float,default=.65,help='Maximum per-instrument weight in (0,1], e.g. .40')
    p.add_argument('--asset',action='append',help='Repeat exact ISINs; no additions or automatic replacement')
    p.add_argument('--broker-profile',help='Profile ID from src.brokers.planning_catalog')
    p.add_argument('--confirm-account-terms',action='store_true',help='Confirm actual Under 30 / existing Custody eligibility')
    p.add_argument('--confirm-asset',action='append',help='Complete selected asset ID verified by the user in the broker account')
    p.add_argument('--output',type=Path,help='Also save the allocation JSON at this path')
    a=p.parse_args()
    try:
        r=run(config_path=a.config,mode=a.mode,as_of=a.as_of,capital=a.capital,holdings=a.holdings,contribution=a.contribution,profile=a.profile,exposures=a.exposure,choices=pairs(a.choose),asset_ids=a.asset,broker_profile=a.broker_profile,confirmed_asset_ids=a.confirm_asset,max_weight=a.max_weight,account_terms_confirmed=a.confirm_account_terms,refresh=a.refresh,refresh_holdings=a.refresh_holdings,market_python=a.market_python,paper_account=a.paper_account,paper_database=a.paper_database)
        print(r['status'],r.get('reason') or '');print(r['allocation'])
        report=json.loads(Path(r['allocation']).read_text())
        if a.output:save(report,a.output)
        if report['status']=='ok':
            for row in sorted(report['portfolio'],key=lambda x:-x['weight']):
                if row['weight']>1e-8:print(f"{row['asset_id']:45} {row['weight']:7.2%} {row['value']:10.2f} EUR")
            print('Cash:',report['cash_after'],'Scenario cost:',report['allocation']['cost'],'Decision:',report['allocation']['decision']);print('Look-through:',r['overlap_status'])
        if r['paper']:print('Paper:',r['paper'])
        return 0 if r['status']=='ok' else 2
    except (OSError,ValueError,KeyError,sqlite3.Error) as exc:p.exit(2,str(exc)+'\n')


if __name__=='__main__':raise SystemExit(main())
