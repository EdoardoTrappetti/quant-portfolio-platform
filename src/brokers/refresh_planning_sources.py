"""Weekly scoped official tariff/list refresh, isolated failures and bounded retries."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime,timezone,timedelta
import hashlib
import json
from pathlib import Path
import time
import requests
from .official_sources import Fetcher,FormatError,FetchError,Document
from . import source_parsers as parsers
from ..data_collection.etf_universe_pipeline import load_catalog
ROOT=Path(__file__).resolve().parents[2]
STATUS='config/broker_refresh_status.json'
SOURCES={
 'tr_tariff':('Trade Republic','https://traderepublic.com/it-it?openModal=pricing-scheme','tariff'),
 'tr_universe':('Trade Republic','https://assets.traderepublic.com/assets/files/IT/Instrument_Universe_IT_en.pdf','tr_universe'),
 'sc_tariff':('Scalable Capital','https://it.scalable.capital/costi-broker','tariff'),
 'sc_universe':('Scalable Capital','https://help.scalable.capital/it/trading-1541d52f/quali-strumenti-finanziari-si-possono-negoziare-in-scala-3e0c0910','account_only'),
 'directa_tariff':('Directa','https://www.directa.it/commissioni','tariff'),
 'directa_universe':('Directa','https://www.directa.it/api/v2/tabelle/titoli?mercato=4_ETF','directa_universe'),
 'fineco_trading_tariff':('Fineco','https://finecobank.com/it/public/fogli-informativi/dettaglio?area=pubblica&cartella=contoeuro&categoria=76010','tariff'),
 'fineco_standard_tariff':('Fineco','https://landing.finecobank.com/conto-trading/','tariff'),
 'fineco_universe':('Fineco','https://images.fineco.it/cms/mail/immagini/docs/2022_Promo_ETF/PromoETFZeroCommissioni_Lista.pdf','fineco_universe'),
 'fineco_promo_Xtrackers':('Fineco','https://finecobank.it/it/promo/Promo_zero_commissioni_Xtrackers_ETF/regolamento.html','promotion'),
 'fineco_promo_Amundi':('Fineco','https://finecobank.it/it/promo/Promo_zero_commissioni_Amundi_ETF_e_LYXOR_ETF/regolamento.html','promotion'),
 'fineco_promo_iShares':('Fineco','https://finecobank.it/it/promo/Promo_zero_commissioni_BlackRock_ETF/regolamento.html','promotion'),
 'degiro_tariff':('DEGIRO','https://www.degiro.it/data/pdf/it/NIB_Tariffario.pdf','tariff'),
 'degiro_custody_tariff':('DEGIRO','https://www.degiro.it/data/pdf/it/NIB_Tariffario_CUSTODY.pdf','tariff'),
 'degiro_universe':('DEGIRO','https://www.degiro.it/prezzi/etf-core-selection','degiro_universe')}


def write(path,value):
 path=Path(path);path.parent.mkdir(parents=True,exist_ok=True)
 tmp=path.with_suffix(path.suffix+'.tmp');tmp.write_text(json.dumps(value,indent=2,ensure_ascii=False,allow_nan=False)+'\n');tmp.replace(path)


def visible(raw):return Document('https://www.directa.it',raw.encode() if isinstance(raw,str) else raw).text()


def verifies(identifier,text):
 # Compatibility helper for the older fixed-route tests. Actual refresh parses values.
 import re
 if identifier=='sc_gettex_xetra_current':return bool(re.search(r"Costi d.ordine\s*[-–]\s*gettex e Xetra\s+Per operazione\s+1,99\s*€",text,re.I))
 if identifier=='directa_simple_milan':return bool(re.search(r'Semplice.*?ITALIA\s+MTA.{0,30}5\s*€ per ordine eseguito',text,re.I) and re.search(r'commissioni doppie per ordini\s*>\s*500[.\s]000',text,re.I))
 return False


def effective_next_check(root,report,now=None):
 now=now or datetime.now(timezone.utc)
 base=datetime.fromisoformat(report['next_check_at'])
 path=Path(root)/'config/broker_universe_extended.json'
 if path.is_file():
  source=json.loads(path.read_text()).get('sources',{}).get('fineco',{})
  for row in source.get('entries',[]):
   if row.get('list_valid_until'):
    expiry=datetime.fromisoformat(row['list_valid_until']).replace(hour=6,minute=27,tzinfo=timezone.utc)
    checked=datetime.fromisoformat(report['checked_at'])
    if expiry>checked:base=min(base,expiry)
 return base.isoformat()


def due(root=ROOT,now=None):
 now=now or datetime.now(timezone.utc);path=Path(root)/STATUS
 if not path.is_file():return True
 try:
  status=json.loads(path.read_text());next_check=datetime.fromisoformat(effective_next_check(root,status,now))
  return now>=next_check or (now-datetime.fromisoformat(status['checked_at'])).days>=7
 except (ValueError,KeyError,TypeError):return True


def next_slot(now,weekly=False):
 days=((7-now.weekday())%7 or 7) if weekly else 1
 return (now+timedelta(days=days)).replace(hour=6,minute=27,second=0,microsecond=0)


def fetch_one(key,spec,fetcher,known,attempts,sleep,as_of=None):
 _,url,kind=spec;errors=[];semantic=False;last_doc=None
 for attempt in range(1,attempts+1):
  if attempt>1:sleep(min(2**attempt,8))
  for rendered in (False,True) if getattr(fetcher,'browser',False) else (False,):
   try:
    doc=fetcher.get(url,render=rendered);last_doc=doc
    if key=='tr_tariff' and 'regolamento operazione' not in doc.text().lower():raise FetchError('public_page_requires_rendering')
    if kind=='tariff':
     value=parsers.tariff(key,doc)
     from .broker_database import OrderCostRule
     for components in value.values():
      for component in components:OrderCostRule('BUY','EUR',**component)
    elif kind=='fineco_universe':
     value=parsers.fineco_universe(doc,known)
     if not any(row['list_valid_from']<=str(as_of or datetime.now(timezone.utc).date())<row['list_valid_until'] for row in value):raise FetchError('monthly_list_not_yet_current')
    else:value=getattr(parsers,kind)(doc)
    return {'doc':doc,'value':value,'attempts':attempt,'status':'verified','prior_errors':errors}
   except (requests.RequestException,FetchError) as exc:errors.append(str(exc) if isinstance(exc,FetchError) else type(exc).__name__)
   except (ValueError,KeyError,TypeError,IndexError) as exc:
    semantic=True;errors.append('source_format_changed:'+str(exc) if isinstance(exc,FormatError) else 'source_format_changed')
   except ImportError:errors.append('browser_environment_unavailable')
   except Exception:errors.append('official_source_unavailable')
  # All attempts are bounded; browser errors do not terminate other brokers.
 return {'status':'review_required' if semantic else 'retry_pending','attempts':attempts,'errors':errors[-4:],'last_attempt_doc':last_doc}


def tariff_profiles(key,profiles):
 for p in profiles:
  ident=p['id'];variant='default'
  if key=='tr_tariff' and ident=='trade_republic':pass
  elif key=='sc_tariff' and ident=='scalable_free_gettex':pass
  elif key=='directa_tariff' and ident=='directa_semplice':pass
  elif key=='fineco_trading_tariff' and ident in ('fineco_trading','fineco_trading_under30'):variant='under30' if ident.endswith('under30') else 'default'
  elif key=='fineco_standard_tariff' and ident in ('fineco_one','fineco_classic','fineco_max'):pass
  elif key in ('degiro_tariff','degiro_custody_tariff') and ident.startswith('degiro_') and (('custody' in ident)==('custody' in key)):variant='core' if ident.endswith('_core') else 'standard'
  else:continue
  yield p,variant


def refresh(root=ROOT,session=None,*,fetcher=None,now=None,attempts=3,sleep=time.sleep,workers=3):
 if not 1<=attempts<=5:raise ValueError('Retry count outside supported bounds')
 root=Path(root);now=now or datetime.now(timezone.utc);day=now.date().isoformat();stamp=now.isoformat()
 terms_path=root/'config/broker_terms_frontend.json';terms=json.loads(terms_path.read_text())
 profile_path=root/'config/broker_profiles.json';profile_data=json.loads(profile_path.read_text());profiles=profile_data['profiles']
 ext_path=root/'config/broker_universe_extended.json';ext=json.loads(ext_path.read_text()) if ext_path.exists() else {'schema_version':1,'sources':{}}
 prior_path=root/STATUS;prior=json.loads(prior_path.read_text()) if prior_path.exists() else {};known=ext['sources'].get('fineco',{}).get('entries',[])
 fetcher=fetcher or Fetcher(session=session);wanted={a['isin'] for a in load_catalog(root/'config/investment_catalog_frontend.json')['assets'] if a.get('enabled',True)}
 with ThreadPoolExecutor(max_workers=workers) as pool:
  jobs={key:pool.submit(fetch_one,key,spec,fetcher,known,attempts,sleep,now.date()) for key,spec in SOURCES.items()}
  results={key:job.result() for key,job in jobs.items()}
 evidence={};changed=[];archive=root/'data/brokers/official_sources'
 for key,spec in SOURCES.items():
  broker,url,kind=spec;r=results[key];old=prior.get('sources',{}).get(key,{})
  entry={**{k:old[k] for k in ('sha256','local_document','method') if k in old},'broker':broker,'source':url,'status':r['status'],'last_attempt_at':stamp,'attempts':r['attempts'],
    'consecutive_failures':0 if r['status']=='verified' else old.get('consecutive_failures',0)+1,
    'last_success_at':stamp if r['status']=='verified' else old.get('last_success_at'),
    'next_attempt_at':next_slot(now,weekly=r['status']=='verified').isoformat(),
    'error_codes':r.get('errors',[])}
  targets=list(tariff_profiles(key,profiles)) if kind=='tariff' else []
  if r['status']=='verified':
   doc=r['doc'];value=r['value'];suffix='.pdf' if doc.raw.startswith(b'%PDF') else '.json' if doc.data_source else '.html'
   document=archive/(doc.sha+suffix);document.parent.mkdir(parents=True,exist_ok=True)
   if not document.exists():document.write_bytes(doc.raw)
   entry.update(source=doc.url,data_source=doc.data_source,sha256=doc.sha,local_document=str(document.relative_to(root)),method=doc.method)
   if kind=='tariff':
    from .broker_database import OrderCostRule
    for p,variant in targets:
     components=value[variant]
     for c in components:OrderCostRule('BUY','EUR',**c)
     matching=[e for e in terms['entries'] if e['broker']==p['broker'] and e['plan']==p['plan'] and p['venue'] in e['venues'] and e.get('required_context',{})==p['context']]
     if not matching:raise ValueError('Configured active broker tariff missing: '+p['id'])
     for row in matching:
      if row.get('minimum_order_value_exclusive'):continue
      if row['components']!=components:changed.append({'profile':p['id'],'before':row['components'],'after':components})
      row.update(components=components,observed_on=day,valid_from=day,source=doc.url,source_sha256=doc.sha,
       local_document=entry['local_document'],data_source=doc.data_source,review_required=False,verification_method='automatic_scoped_official_document')
     p['expected_components']=components
     from decimal import Decimal
     if all(set(c)=={'fixed_fee'} for c in components):
      p['fee']=str(sum(Decimal(c['fixed_fee']) for c in components));description=p['fee']+' € per ordine'
     else:
      p.pop('fee',None);p['fee_model']='scoped_components';c=components[0]
      description=c['percentage_rate']+'% (min. '+c['minimum_fee']+' €, max. '+c['maximum_fee']+' €)'
     p['fee_description']=description+('; BUY 0 € solo su promo verificate' if p['broker']=='Fineco' else '')
     # Display refreshed values, never yesterday's hard-coded marketing copy.
     p['note']=p['fee_description']+'. '+('Vendite a tariffa ordinaria. ' if p['broker']=='Fineco' else '')+'Ordini singoli in EUR sulla sede '+p['venue']+'. Verifica le condizioni del conto.'
   elif kind=='tr_universe':
    from pypdf import PdfReader
    from io import BytesIO
    folder=root/'data/brokers/official_universe';folder.mkdir(parents=True,exist_ok=True);pdf=folder/(doc.sha+'.pdf');pdf.write_bytes(doc.raw)
    import os
    os.utime(pdf,(now.timestamp(),now.timestamp()))
    write(folder/'it_universe.json',{'source':doc.url,'sha256':doc.sha,'observed_at':stamp,'pages':[{'page':i+1,'text':p.extract_text() or ''} for i,p in enumerate(PdfReader(BytesIO(doc.raw)).pages)]})
   elif kind=='directa_universe':
    write(root/'config/broker_universe.json',{'schema_version':1,'observed_on':day,'source':doc.url,'source_sha256':doc.sha,'local_document':entry['local_document'],
     'directa':[r for r in value if r['isin'] in wanted],'scope':'Exact public ISIN listing; account execution remains to confirm'})
   elif kind in ('degiro_universe','fineco_universe'):
    name='degiro_core' if kind=='degiro_universe' else 'fineco';old_source=ext['sources'].get(name,{})
    ext['sources'][name]={**old_source,'source':doc.url,'source_sha256':doc.sha,'local_document':entry['local_document'],
     'observed_on':day,'verification_method':'automatic_scoped_official_document','review_required':False,'entries':[r for r in value if r['isin'] in wanted]}
   elif kind=='promotion':
    issuer=key.removeprefix('fineco_promo_');promos=ext['sources'].setdefault('fineco',{}).setdefault('promotions',{})
    promos[issuer]={'source':doc.url,'valid_until':value,'observed_on':day,'review_required':False,'source_sha256':doc.sha,'local_document':entry['local_document']}
   elif kind=='account_only':
    entry.update(coverage='requires_account_confirmation',message='Il broker richiede la ricerca ISIN nel conto; nessun elenco pubblico completo acquisito.')
  elif r['status']=='review_required':
   # A semantically unrecognised source is different from a transient timeout.
   for p,_ in targets:
    for row in terms['entries']:
     if row['broker']==p['broker'] and row['plan']==p['plan'] and p['venue'] in row['venues']:row['review_required']=True
   if kind=='promotion':
    promo=ext['sources'].get('fineco',{}).get('promotions',{}).get(key.removeprefix('fineco_promo_'))
    if promo:promo['review_required']=True
   if kind in ('fineco_universe','degiro_universe'):
    record=ext['sources'].get('fineco' if kind=='fineco_universe' else 'degiro_core')
    if record:record['review_required']=True
   if kind=='directa_universe':
    path=root/'config/broker_universe.json'
    if path.exists():data=json.loads(path.read_text());data['review_required']=True;write(path,data)
  if r.get('last_attempt_doc') is not None:
   failed=r['last_attempt_doc'];debug=archive/(failed.sha+('.pdf' if failed.raw.startswith(b'%PDF') else '.html'))
   debug.parent.mkdir(parents=True,exist_ok=True)
   if not debug.exists():debug.write_bytes(failed.raw)
   entry['last_attempt_document']=str(debug.relative_to(root))
  evidence[key]=entry
 write(terms_path,terms);write(profile_path,profile_data);write(ext_path,ext)
 failures=[k for k,e in evidence.items() if e['status']!='verified']
 report={'schema_version':1,'checked_at':stamp,'status':'verified' if not failures else 'partial',
  'next_check_at':next_slot(now,weekly=not failures).isoformat(),'sources':evidence,'changed_tariffs':changed,
  'pending_sources':failures,'policy':'No synthetic fees, date renewal on verified sources only; transient failures retain last verified evidence until expiry',
  'contains_customer_data':False}
 report['next_check_at']=effective_next_check(root,report,now)
 write(prior_path,report);return report


def main():
 p=argparse.ArgumentParser(description=__doc__);p.add_argument('--browser',action='store_true');p.add_argument('--root',type=Path,default=ROOT);p.add_argument('--attempts',type=int,default=3);a=p.parse_args()
 r=refresh(a.root,fetcher=Fetcher(browser=a.browser),attempts=a.attempts)
 print(json.dumps({k:r[k] for k in ('status','checked_at','next_check_at','pending_sources')},indent=2))
 if r['status']!='verified':print('Alcune fonti richiedono un nuovo tentativo: gli altri broker restano indipendenti.')
if __name__=='__main__':main()
