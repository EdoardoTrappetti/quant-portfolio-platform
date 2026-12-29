"""Build a dated, auditable eligibility gate for the frontend planning universe."""
from datetime import datetime,timezone
from zoneinfo import ZoneInfo
import hashlib
import json
from pathlib import Path
import re
from ..data_collection.etf_universe_pipeline import load_catalog,asset_id,digest
from ..portfolio.personalized_allocation import eligible_candidates
from ..portfolio.lookthrough import validate,instant
from ..etf.catalog_sync import sync
from ..data_collection.fund_holdings_collector import collect
from ..brokers.documented_terms import quote
ROOT=Path(__file__).resolve().parents[2]

def build(root=ROOT,now=None):
    root=Path(root);now=now or datetime.now(timezone.utc);today=now.astimezone(ZoneInfo('Europe/Rome')).date()
    config=json.loads((root/'config/investment_workflow_frontend.json').read_text());catalog_path=root/config['catalog'];catalog=load_catalog(catalog_path)
    out=root/'data/processed/frontend_ready';out.mkdir(parents=True,exist_ok=True)
    kid=sync(catalog_path,root/'data/etf/catalog_metadata.sqlite',as_of=today,documents_dir=root/'data/etf/kid/catalog')
    (out/'kid_coverage.json').write_text(json.dumps(kid,indent=2)+'\n')
    holdings=collect(catalog_path,root/config['holdings_directory'],root/config['holdings_directory']/'raw',offline=True)
    (out/'holdings_coverage.json').write_text(json.dumps(holdings,indent=2)+'\n')
    kids={r['isin']:r for r in kid['coverage']};comps={r['isin']:r for r in holdings['coverage']}
    refresh_path=out/'kid_refresh.json';latest_kid_refresh=json.loads(refresh_path.read_text()) if refresh_path.is_file() else {}
    review_isins={r['isin'] for r in latest_kid_refresh.get('coverage',[]) if r.get('status') not in ('verified_kid','cached_verified_cost','excluded_instrument')}
    active=[a for a in catalog['assets'] if a.get('enabled',True)];keys=list(dict.fromkeys(a['exposure'] for a in active))
    from datetime import date
    model_day=date.fromisoformat(config['model_as_of']) if config.get('model_cadence')=='monthly' else today
    if model_day>today or (config.get('model_cadence')=='monthly' and (today-model_day).days>35):
        raise ValueError('Monthly model requires a new verified snapshot')
    available,_,diags=eligible_candidates(catalog,keys,root/config['cache'],date.fromisoformat(config['cache_start']),date.fromisoformat(config['cache_end']),model_day.replace(day=1),model_day,36)
    diagnostics={r['asset_id']:r for r in diags}
    public_path=root/'data/brokers/official_universe/it_universe.json';public=json.loads(public_path.read_text())
    pdf=public_path.parent/(public['sha256']+'.pdf')
    if not pdf.is_file() or digest(pdf)!=public['sha256']:raise ValueError('Trade Republic universe PDF missing or changed')
    if public['source']!='https://assets.traderepublic.com/assets/files/IT/Instrument_Universe_IT_en.pdf':raise ValueError('Unexpected public broker universe scope')
    # Retrieval time from immutable local download, never a manufactured historical publication date.
    observed=datetime.fromtimestamp(pdf.stat().st_mtime,timezone.utc)
    text='\n'.join(r['text'] for r in public['pages']);listed=set(re.findall(r'\b[A-Z]{2}[A-Z0-9]{9}\d\b',text))
    rows=[]
    for a in active:
        ident=asset_id(a);k=kids[a['isin']];h=comps.get(a['isin'],{});reasons=[];broker_reasons=[]
        if a['isin'] in review_isins:reasons.append('KID_REFRESH_RICHIEDE_REVISIONE')
        if k['status'] not in ('verified_kid','cached_verified_cost') or not k.get('pdf_sha256'):reasons.append('KID_NON_VERIFICATO')
        if k.get('document_date') and (today-date.fromisoformat(k['document_date'])).days>366:reasons.append('KID_DA_RICONTROLLARE')
        if ident not in available:reasons.append('PREZZI_O_STORICO_NON_IDONEI')
        if a['isin'] not in listed:broker_reasons.append('NON_PRESENTE_NELL_ELENCO_PUBBLICO_TR')
        if not 0<=(now-observed).total_seconds()<=30*86400:broker_reasons.append('ELENCO_BROKER_SCADUTO')
        composition=None
        if a['product_type']=='ETF':
            if h.get('status')!='acquired':reasons.append('COMPOSIZIONE_NON_VERIFICATA')
            else:
                composition=validate(json.loads(Path(h['path']).read_text()))
                attempt_path=root/config['holdings_directory']/'raw/attempts'/(a['isin']+'.json')
                if attempt_path.is_file():
                    attempt=json.loads(attempt_path.read_text())
                    if attempt.get('status')=='requires_review' and instant(attempt['checked_at'])>instant(composition['available_on']):reasons.append('COMPOSIZIONE_REFRESH_RICHIEDE_REVISIONE')
                age=(today-date.fromisoformat(composition['holdings_date'])).days
                if not 0<=age<=45 or instant(composition['available_on'])>now:reasons.append('COMPOSIZIONE_NON_ATTUALE')
                if not composition.get('source_complete'):reasons.append('COMPOSIZIONE_PARZIALE')
        try:fee=quote(root/config['broker_terms'],broker='Trade Republic',plan='standard',venue='BROKER_DEFAULT',order_type='BUY',notional=1000,currency='EUR',as_of=today,product_type=a['product_type'],context={'execution_mode':'broker_default'})
        except ValueError as exc:fee=None;broker_reasons.append('TARIFFA_NON_VERIFICATA')
        rows.append({'asset_id':ident,'isin':a['isin'],'ticker':a['ticker'],'name':a['name'],'exposure':a['exposure'],
            'product_type':a['product_type'],'eligible_for_planning':not reasons,'blocking_reasons':reasons,
            'kid':k,'market':diagnostics.get(ident),'broker_public_listed':a['isin'] in listed,
            'broker_blocking_reasons':broker_reasons,'broker_account_eligibility':'requires_account_confirmation','manual_fee_evidence':fee,
            'composition':{'holdings_date':composition['holdings_date'],'available_on':composition['available_on'],'source':composition['source'],
                'positions':len(composition['positions']),'net_weight':composition['reported_net_weight'],'gross_weight':composition['reported_gross_weight'],
                'snapshot_path':h['path'],'snapshot_sha256':digest(h['path'])} if composition else None,
            'composition_scope':'full_issuer_components' if composition else 'commodity_ETC_not_a_corporate_fund',
            'replacement_for':a.get('replacement_for'),'exposure_change_note':a.get('exposure_change_note')})
    fingerprints={str(p.relative_to(root)):digest(p) for p in (catalog_path,root/'config/risk_profiles.json',root/'config/investment_workflow_frontend.json',root/config['broker_terms'],root/config['feature_manifest'],root/config['vintages'],public_path)}
    for name in ('broker_refresh_status.json','broker_profiles.json','broker_universe.json','broker_universe_extended.json','broker_additional_services.json','fund_descriptions.json'):
        p=root/'config'/name
        if p.is_file():fingerprints[str(p.relative_to(root))]=digest(p)
    extended=root/'config/broker_universe_extended.json'
    if extended.is_file():
        for source in json.loads(extended.read_text())['sources'].values():
            if source.get('local_document'):
                document=root/source['local_document']
                if not document.is_file() or digest(document)!=source['source_sha256']:raise ValueError('Official broker listing document missing or changed')
                fingerprints[str(document.relative_to(root))]=digest(document)
    for row in rows:
        if row.get('kid',{}).get('local_path'):fingerprints[str(Path(row['kid']['local_path']).resolve())]=digest(row['kid']['local_path'])
        if row['composition']:fingerprints[row['composition']['snapshot_path']]=row['composition']['snapshot_sha256']
        if row['composition']:
            snapshot=json.loads(Path(row['composition']['snapshot_path']).read_text())
            for e in snapshot.get('raw_evidence',[]):fingerprints[e['path']]=e['sha256']
        market=row.get('market',{}).get('source') or {}
        if isinstance(market,dict) and market.get('cache'):fingerprints[str(Path(market['cache']).resolve())]=digest(market['cache'])
    result={'schema_version':1,'generated_at':now.isoformat(),'model_as_of':str(model_day),'model_cadence':config.get('model_cadence','request_month'),'status':'ready_for_planning' if rows and all(r['eligible_for_planning'] for r in rows) else 'blocked',
        'ready_for_frontend_planning':bool(rows and all(r['eligible_for_planning'] for r in rows)),
        'broker_execution_ready':False,'assets':rows,'input_sha256':fingerprints,'public_broker_universe':{'source':public['source'],'sha256':public['sha256'],'observed_at':observed.isoformat()},
        'excluded':[{'isin':a['isin'],'name':a['name'],'reason':a.get('exclusion_reason'),'replacement_isin':a.get('replacement_isin')} for a in catalog['assets'] if not a.get('enabled',True)],
        'warnings':['Proposta di investimento: anteprima nel conto necessaria prima di operare.','Spread di scenario, non quotazione live.','Overlap per ISIN: emittenti societari e classi di azioni non sempre aggregabili.','Componenti interne e coperture valutarie del fondo possono avere segni opposti; i pesi dell’utente restano long only.']}
    (out/'readiness.json').write_text(json.dumps(result,indent=2,ensure_ascii=False,allow_nan=False)+'\n');return result

def main():
    r=build();print(r['status'],len(r['assets']),'strumenti')
    for a in r['assets']:
        if a['blocking_reasons']:print(a['ticker'],','.join(a['blocking_reasons']))
    print(ROOT/'data/processed/frontend_ready/readiness.json');return 0 if r['ready_for_frontend_planning'] else 2
if __name__=='__main__':raise SystemExit(main())
