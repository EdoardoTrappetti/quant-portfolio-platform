"""Versioned frontend service. Produces plans; never submits broker orders."""
import base64
from datetime import datetime,timezone
from zoneinfo import ZoneInfo
import hashlib
import json
import math
from pathlib import Path
import re
import uuid
from ..data_collection.etf_universe_pipeline import load_catalog,asset_id,digest,valid_isin
from ..operations.investment_workflow import run
from ..portfolio.personalized_allocation import load_profile
from ..portfolio.fund_descriptions import describe
from ..etf.kid_summary import verified_summary
ROOT=Path(__file__).resolve().parents[2]

class ServiceError(ValueError):
    def __init__(self,status,code,message,details=None):
        super().__init__(message);self.status=status;self.code=code;self.details=details
    def payload(self):return {'schema_version':1,'error':{'code':self.code,'message':str(self),'details':self.details}}

def number(value,name,*,minimum=0,strict=False,maximum=None):
    if isinstance(value,bool) or not isinstance(value,(int,float)) or not math.isfinite(value) or value<minimum or (strict and value==minimum) or (maximum is not None and value>maximum):
        raise ServiceError(422,'INVALID_INPUT',f'Valore non valido: {name}')
    return value

class InvestmentService:
    def __init__(self,root=ROOT,runner=run):
        self.root=Path(root);self.runner=runner;self.folder=self.root/'data/processed/frontend_ready';self.runs=self.folder/'api_runs'
        self.config_path=self.root/'config/investment_workflow_frontend.json'
        self.config=json.loads(self.config_path.read_text());self.catalog_path=self.root/self.config['catalog'];self.catalog=load_catalog(self.catalog_path);self.catalog_digest=digest(self.catalog_path);self.config_digest=digest(self.config_path)
        self.assets={asset_id(a):a for a in self.catalog['assets']};self.by_isin={a['isin']:asset_id(a) for a in self.catalog['assets']}
    def readiness(self):
        from ..operations.frontend_update import status,ACTIVE
        if status(self.root).get('status') in ACTIVE:raise ServiceError(503,'DATA_UPDATE_RUNNING','Aggiornamento dati in corso; attendere i controlli finali.')
        if digest(self.catalog_path)!=self.catalog_digest or digest(self.config_path)!=self.config_digest:raise ServiceError(503,'RESTART_REQUIRED','Configurazione cambiata: riavviare il servizio dopo i controlli.')
        try:r=json.loads((self.folder/'readiness.json').read_text())
        except (OSError,ValueError) as exc:raise ServiceError(503,'DATA_REFRESH_REQUIRED','Preparare e verificare i dati del backend.') from exc
        now=datetime.now(timezone.utc);stamp=datetime.fromisoformat(r['generated_at'])
        if stamp.tzinfo is None or not 0<=(now-stamp).total_seconds()<=86400 or not r.get('ready_for_frontend_planning'):
            raise ServiceError(503,'DATA_REFRESH_REQUIRED','I controlli dei dati devono essere aggiornati.')
        for path,sha in r['input_sha256'].items():
            p=Path(path);p=p if p.is_absolute() else self.root/p
            if not p.is_file() or digest(p)!=sha:raise ServiceError(503,'DATA_CHANGED','Una fonte è cambiata: ripetere i controlli.')
        if r['input_sha256'].get(str(self.catalog_path.relative_to(self.root)))!=digest(self.catalog_path):raise ServiceError(503,'CATALOG_CHANGED','Catalogo modificato.')
        return r
    def public_catalog(self):
        r=self.readiness();rows=[]
        for row in r['assets']:
            a=self.assets[row['asset_id']]
            rows.append({k:row.get(k) for k in ('asset_id','isin','ticker','name','exposure','product_type','eligible_for_planning','broker_public_listed','broker_account_eligibility','replacement_for','exposure_change_note') }|
                {'label':self.catalog['exposures'][a['exposure']]['label'],'annual_cost_percent':row['kid']['annual_percent'],'annual_management_administration_percent':row['kid']['annual_percent'],'annual_internal_transaction_percent':row['kid'].get('internal_transaction_percent'),
                 'kid_source':row['kid']['source'],'kid_date':row['kid']['document_date'],'kid_summary':verified_summary(row['kid'],a['isin'],self.root),
                 'composition_date':(row['composition'] or {}).get('holdings_date'),'composition_scope':row['composition_scope']})
        brokers=[]
        if (self.root/'config/broker_profiles.json').is_file():
            from ..brokers.planning_catalog import profiles,availability,fee_evidence
            for plan in profiles(self.root):
                try:q=fee_evidence(plan['id'],as_of=datetime.now(ZoneInfo('Europe/Rome')).date(),root=self.root);issue=None
                except (OSError,ValueError,KeyError) as exc:q=None;issue='Tariffario da ricontrollare: proposta non disponibile per questo piano.'
                services_path=self.root/'config/broker_additional_services.json'
                services=json.loads(services_path.read_text()).get(plan.get('services_key'),{}) if services_path.is_file() else {}
                audit_path=self.root/'config/broker_refresh_status.json'
                audit=json.loads(audit_path.read_text()) if audit_path.is_file() else {}
                states=[v for v in audit.get('sources',{}).values() if v['broker']==plan['broker']]
                pending=[v for v in states if v['status']!='verified']
                if audit.get('next_check_at'):
                    from ..brokers.refresh_planning_sources import effective_next_check
                    audit['next_check_at']=effective_next_check(self.root,audit)
                late=bool(audit.get('checked_at') and (datetime.now(timezone.utc)-datetime.fromisoformat(audit['checked_at'])).days>=8)
                update={'checked_at':audit.get('checked_at'),'next_check_at':audit.get('next_check_at'),'pending_sources':len(pending),'automatic':True,'status':'late' if late else 'retry_pending' if pending else 'verified' if states else 'pending_first_check'}
                brokers.append({**plan,'refresh':update,'additional_services':services,'tariff':q,'available':q is not None,'issue':issue})
            for row in rows:
                row['broker_availability']={p['id']:availability(self.assets[row['asset_id']],p['id'],root=self.root) for p in brokers}
                row['description']=describe(self.assets[row['asset_id']],self.root)
        return {'brokers':brokers,'schema_version':1,'status':r['status'],'data_as_of':r['generated_at'],'assets':rows,'excluded':r['excluded'],'warnings':r['warnings']}
    def profiles(self):
        return {'schema_version':1,'profiles':[load_profile(self.root/'config/risk_profiles.json',name) for name in ('prudente','bilanciato','dinamico')],
            'per_etf_cap_default':.65,'per_etf_cap_user_configurable':True,'per_etf_cap_min_exclusive':0,'per_etf_cap_max':1,'per_etf_cap_can_be_removed':True,'long_only':True,'strategic_cash_target':0,
            'note':'Rimuovere il limite per ETF conserva i limiti complessivi del profilo e quelli tematici.'}
    def identifier(self,value):
        if not isinstance(value,str):raise ServiceError(422,'INVALID_ASSET','Identificatore non valido.')
        ident=value if value in self.assets else self.by_isin.get(value)
        if not ident:raise ServiceError(422,'UNKNOWN_ASSET','Strumento non presente nel catalogo.',value)
        return ident
    def plan(self,request):
        self.readiness()
        allowed={'mode','capital','account','contribution','profile','asset_ids','exposures','gamma','remove_etf_cap','max_weight','horizon_years','inflation','window','dynamics','broker_profile','confirmed_asset_ids','account_terms_confirmed'}
        if not isinstance(request,dict) or set(request)-allowed:raise ServiceError(422,'INVALID_INPUT','Campi della richiesta non riconosciuti.')
        mode=request.get('mode');profile=request.get('profile','bilanciato')
        if mode not in ('new','existing') or profile not in ('prudente','bilanciato','dinamico'):raise ServiceError(422,'INVALID_INPUT','Modalità o profilo non valido.')
        remove=request.get('remove_etf_cap',False)
        if type(remove) is not bool:raise ServiceError(422,'INVALID_INPUT','remove_etf_cap deve essere booleano.')
        cap=number(request.get('max_weight',1 if remove else .65),'max_weight',strict=True,maximum=1)
        if 'max_weight' in request and 'remove_etf_cap' in request:raise ServiceError(422,'INVALID_INPUT','Indicare max_weight oppure il vecchio comando remove_etf_cap, non entrambi.')
        gamma=request.get('gamma');horizon=number(request.get('horizon_years',1),'horizon_years',strict=True,maximum=50)
        if gamma is not None:number(gamma,'gamma',strict=True)
        inflation=request.get('inflation')
        if inflation is not None:number(inflation,'inflation',minimum=-1,strict=True)
        window=request.get('window','rolling');dynamics=request.get('dynamics','markov')
        if window not in ('rolling','expanding') or dynamics not in ('independent','markov'):raise ServiceError(422,'INVALID_INPUT','Modello non riconosciuto.')
        contribution=number(request.get('contribution',0),'contribution');capital=None;account=None
        if mode=='new':
            if 'account' in request or contribution!=0:raise ServiceError(422,'INVALID_INPUT','Nuovo investimento: fornire solo il capitale iniziale.')
            capital=number(request.get('capital'),'capital',strict=True)
        else:
            if 'capital' in request:raise ServiceError(422,'INVALID_INPUT','Conto esistente: usare cash e contribution.')
            account=request.get('account')
            if not isinstance(account,dict) or set(account)!={'currency','cash','positions'} or account['currency']!='EUR' or not isinstance(account['positions'],dict) or len(account['positions'])>100:raise ServiceError(422,'INVALID_ACCOUNT','Conto EUR con cash e quantità richiesto.')
            account={'currency':'EUR','cash':number(account['cash'],'cash'),'positions':{}}
            legacy=[]
            for key,quantity in request['account']['positions'].items():
                ident=self.identifier(key);number(quantity,'quantity')
                if ident in account['positions']:raise ServiceError(422,'DUPLICATE_ASSET','Strumento duplicato nel conto.')
                account['positions'][ident]=quantity
                if quantity>0 and not self.assets[ident].get('enabled',True):legacy.append({'asset_id':ident,'quantity':quantity,'replacement_isin':self.assets[ident].get('replacement_isin')})
            if legacy:raise ServiceError(409,'LEGACY_HOLDINGS_REVIEW','Alcune posizioni richiedono una migrazione esplicita; nessuna vendita automatica.',legacy)
        choices={};exposures=request.get('exposures');normalized=None
        selected=request.get('asset_ids')
        if ('asset_ids' in request and selected is None) or ('exposures' in request and exposures is None):raise ServiceError(422,'INVALID_SELECTION','Omettere la selezione oppure fornire una lista non vuota.')
        if selected is not None:
            if exposures is not None or not isinstance(selected,list) or not 1<=len(selected)<=50:raise ServiceError(422,'INVALID_SELECTION','Scegli strumenti oppure categorie.')
            normalized=[]
            for key in selected:
                ident=self.identifier(key);a=self.assets[ident]
                if not a.get('enabled',True):raise ServiceError(422,'EXCLUDED_ASSET','Strumento escluso: scegliere un sostituto verificato.',{'isin':a['isin'],'replacement_isin':a.get('replacement_isin')})
                if ident in normalized:raise ServiceError(422,'DUPLICATE_ASSET','Strumento duplicato nella selezione.')
                normalized.append(ident)
        if exposures is not None and (not isinstance(exposures,list) or not 1<=len(exposures)<=50 or any(not isinstance(e,str) or len(e)>100 for e in exposures)):raise ServiceError(422,'INVALID_SELECTION','Categorie non valide.')
        options={}
        if normalized is not None:options['asset_ids']=normalized
        broker=request.get('broker_profile')
        confirmed=request.get('confirmed_asset_ids',[])
        if not isinstance(confirmed,list) or len(confirmed)>50 or any(not isinstance(x,str) for x in confirmed) or len(confirmed)!=len(set(confirmed)):
            raise ServiceError(422,'INVALID_SELECTION','Conferme strumenti non valide.')
        if broker is not None:
            from ..brokers.planning_catalog import profile as broker_plan
            try:bp=broker_plan(broker,self.root)
            except (OSError,ValueError,KeyError) as exc:raise ServiceError(422,'INVALID_BROKER','Piano broker non supportato.') from exc
            terms_confirmed=request.get('account_terms_confirmed',False)
            if type(terms_confirmed) is not bool:raise ServiceError(422,'INVALID_INPUT','Conferma del piano non valida.')
            if bp.get('requires_account_terms_confirmation') and not terms_confirmed:raise ServiceError(422,'ACCOUNT_TERMS_REQUIRED','Conferma i requisiti del piano nel tuo conto.')
            options['account_terms_confirmed']=terms_confirmed
            options['broker_profile']=broker
            options['confirmed_asset_ids']=[self.identifier(i) for i in confirmed]
        elif confirmed:raise ServiceError(422,'INVALID_BROKER','Indicare il broker della conferma.')
        ident=uuid.uuid4().hex;job=self.runs/ident;job.mkdir(parents=True,exist_ok=False,mode=0o700);holdings=None
        if account is not None:holdings=job/'account.json';holdings.write_text(json.dumps(account,allow_nan=False))
        today=datetime.now(ZoneInfo('Europe/Rome')).date()
        summary=self.runner(config_path=self.config_path,mode=mode,as_of=today,capital=capital,holdings=holdings,contribution=contribution,
            profile=profile,exposures=exposures,choices=choices,root=self.root,output_root=job/'runs',gamma=gamma,max_weight=cap,
            horizon_years=horizon,inflation=inflation,window=window,dynamics=dynamics,**options)
        raw=json.loads(Path(summary['allocation']).read_text());(job/'advanced.json').write_text(json.dumps(raw,allow_nan=False))
        view=self.present(raw,ident);view['preferences']={'mode':mode,'horizon_years':horizon,'max_weight':cap,'capital':capital,'contribution':contribution};(job/'response.json').write_text(json.dumps(view,indent=2,ensure_ascii=False,allow_nan=False)+'\n')
        if raw['status']!='ok':
            if raw.get('operational_checks',{}).get('recent_quotes_status')=='unavailable':
                raise ServiceError(503,'RECENT_QUOTES_UNAVAILABLE','I prezzi recenti non sono disponibili o richiedono una verifica. Riprova più tardi.',{'id':ident})
            raise ServiceError(409,'ALLOCATION_NOT_FEASIBLE','Nessuna proposta ammissibile con questi dati e vincoli.',{'id':ident,'reason':raw.get('reason')})
        return view
    def present(self,raw,ident):
        if raw.get('status')!='ok':return {'schema_version':1,'id':ident,'status':'blocked','reason':raw.get('reason')}
        r=self.readiness();meta={a['asset_id']:a for a in r['assets']};p=raw.get('broker_planning') or raw['trade_republic_planning'];portfolio=[]
        for row in raw['portfolio']:
            m=meta[row['asset_id']];a=self.assets[row['asset_id']]
            portfolio.append({'asset_id':row['asset_id'],'isin':m['isin'],'ticker':m['ticker'],'name':m['name'],'exposure':m['exposure'],
                'label':self.catalog['exposures'][m['exposure']]['label'],'weight':row['weight'],'amount_eur':row['value'],
                'quantity_model_units':row['quantity_model_units'],'quantity_is_executable':False,
                'annual_cost_percent':m['kid']['annual_percent'],'annual_management_administration_percent':m['kid']['annual_percent'],'annual_internal_transaction_percent':m['kid'].get('internal_transaction_percent'),'kid_source':m['kid']['source'],'kid_date':m['kid']['document_date'],'kid_summary':verified_summary(m['kid'],a['isin'],self.root),
                'description':describe(a,self.root),'replacement_note':a.get('exposure_change_note')})
        return {'schema_version':1,'id':ident,'status':'proposal_ready','as_of':raw['as_of'],'profile':raw['profile'],
            'currency':'EUR','portfolio':portfolio,'cash_target':0,'cash_after':raw['cash_after'],'decision':raw['allocation']['decision'],
            'annual_expected_return':raw['annual_expected_return_before_trading'],'annual_volatility':raw['annual_volatility'],
            'costs':{'scenario':raw['scenario'],'scenario_trading_cost_eur':raw['allocation']['cost'],'ongoing_costs_already_in_returns':True,
                'broker_known_fee_subtotal':p.get('known_fee_subtotal'),'broker_all_in_cost_verified':False},
            'broker':{'name':p.get('broker','Trade Republic'),'plan':p.get('plan','standard'),'venue':p.get('venue','BROKER_DEFAULT'),'profile_id':p.get('profile_id','trade_republic'),'note':p.get('note'),'execution_status':'needs_account_confirmation','public_listed':all(raw.get('broker_availability',{}).get(row['asset_id'],{}).get('public_listed',meta[row['asset_id']]['broker_public_listed'] if not raw.get('broker_availability') else False) for row in raw['portfolio'] if row['weight']>0),
                'required_actions':['Verificare nell’app idoneità, frazioni e tipo di ordine per gli ISIN scelti.','Controllare quotazioni e costi nell’anteprima prima di confermare.'],'orders_submitted':False},
            'similarity':{k:v for k,v in raw['similarity_advice'].items() if k not in ('evidence','catalog_sha256')},'coverage':raw['overlap']['dimensions'],'warnings':r['warnings'],
            'advanced_url':f'/v1/allocations/{ident}/advanced','methodology':{'window':raw['model']['window'],'dynamics':raw['model']['dynamics'],
                'information_before':raw['information_before'],'model_as_of':raw.get('model_as_of',raw['as_of']),'price_date':raw['quote_date'],'pricing_mode':raw.get('pricing_mode','cached_research_close'),'search':'approximate_deterministic','long_only':True}}
    def allocation(self,ident,advanced=False):
        if not re.fullmatch('[a-f0-9]{32}',ident):raise ServiceError(404,'NOT_FOUND','Proposta non trovata.')
        path=self.runs/ident/('advanced.json' if advanced else 'response.json')
        if not path.is_file():raise ServiceError(404,'NOT_FOUND','Proposta non trovata.')
        return json.loads(path.read_text())
    def proposal_performance(self,ident):
        self.allocation(ident,advanced=True)
        from ..portfolio.proposal_performance import evaluate_proposal
        try:return evaluate_proposal(ident,root=self.root)
        except (OSError,ValueError,TypeError,KeyError,RuntimeError) as exc:
            raise ServiceError(409,'STRATEGY_HISTORY_UNAVAILABLE','Non è disponibile uno storico coerente con tutti gli strumenti e i parametri di questa proposta.',str(exc)) from exc
    def proposal_transactions(self,ident):
        report=self.proposal_performance(ident)
        raw=self.allocation(ident,advanced=True)
        from .transaction_history import build_history
        try:return build_history(report,raw)
        except (OSError,ValueError,TypeError,KeyError) as exc:
            raise ServiceError(409,'TRANSACTION_HISTORY_UNAVAILABLE','Lo storico delle operazioni non è coerente con le fonti della proposta.') from exc
    def performance(self,case=None):
        path=self.folder/'profile_backtest.json'
        if not path.is_file():raise ServiceError(503,'PERFORMANCE_UNAVAILABLE','Confronto storico non disponibile.')
        r=json.loads(path.read_text())
        if r['source']['catalog_sha256']!=digest(self.catalog_path):raise ServiceError(503,'PERFORMANCE_OUTDATED','Aggiornare il confronto sul nuovo catalogo.')
        if case is not None:
            if case not in r['cases']:raise ServiceError(404,'NOT_FOUND','Confronto non trovato.')
            return {'schema_version':1,'case':case,'result':r['cases'][case],'assumptions':r['assumptions'],'limitations':r['limitations']}
        fields=('status','total_net_return','annualized_net_return','annualized_volatility_daily','maximum_drawdown_daily','trading_cost','order_count','reason')
        return {'schema_version':1,'start':r['start'],'end':r['end'],'assets':r['fixed_assets'],'cases':{k:{f:v.get(f) for f in fields} for k,v in r['cases'].items()},
            'assumptions':r['assumptions'],'limitations':r['limitations'],'historical_current_holdings_overlap_filter_applied':False}
    def inspect_kid(self,request):
        if not isinstance(request,dict) or set(request)!={'isin','pdf_base64'} or not isinstance(request['isin'],str) or not valid_isin(request['isin']):raise ServiceError(422,'INVALID_KID','ISIN e PDF codificato richiesti.')
        try:raw=base64.b64decode(request['pdf_base64'],validate=True)
        except (ValueError,TypeError) as exc:raise ServiceError(422,'INVALID_KID','PDF non valido.') from exc
        if not raw.startswith(b'%PDF') or len(raw)>10_000_000:raise ServiceError(422,'INVALID_KID','PDF non valido o troppo grande.')
        from ..etf.etf_kid_parser import parse_kid_pdf
        try:costs=parse_kid_pdf(raw,request['isin'])
        except ValueError as exc:raise ServiceError(422,'KID_REVIEW_REQUIRED','Documento da verificare.',str(exc)) from exc
        if costs.document_date>str(datetime.now(ZoneInfo('Europe/Rome')).date()):raise ServiceError(422,'FUTURE_KID','Data del documento futura.')
        sha=hashlib.sha256(raw).hexdigest();r=self.readiness();match=next((x for x in r['assets'] if x['isin']==request['isin'] and x['kid'].get('pdf_sha256')==sha),None)
        return {'schema_version':1,'isin':request['isin'],'document_date':costs.document_date,'annual_cost_percent':str(costs.ongoing_percent),
            'internal_transaction_percent':str(costs.transaction_percent) if costs.transaction_percent is not None else None,
            'status':'verified_official_cached_match' if match else 'parsed_requires_official_verification','eligible_for_planning':bool(match),
            'asset_id':match['asset_id'] if match else None,'source':match['kid']['source'] if match else None,
            'message':'La lettura del PDF non aggiunge automaticamente uno strumento al catalogo verificato.'}
