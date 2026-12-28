"""Refresh public broker facts; changed or unparseable tariffs require review.

This never infers an ETF's presence from the broker's general marketing page.
Only fixed route tariff observations used by planning are renewed.
"""
import argparse
from datetime import datetime,timezone
import hashlib
from html import unescape
import json
from pathlib import Path
import re
import requests
from ..data_collection.etf_universe_pipeline import load_catalog
ROOT=Path(__file__).resolve().parents[2]
SOURCES={'sc_gettex_xetra_current':'https://it.scalable.capital/costi-broker',
         'directa_simple_milan':'https://www.directa.it/commissioni'}


def visible(raw):
    text=re.sub(r'<(script|style)\b[^>]*>.*?</\1>','',raw,flags=re.S|re.I)
    return ' '.join(unescape(re.sub('<[^>]+>',' ',text)).split())


def verifies(identifier,text):
    if identifier=='sc_gettex_xetra_current':
        return bool(re.search(r"Costi d.ordine\s*[-–]\s*gettex e Xetra\s+Per operazione\s+1,99\s*€",text,re.I))
    if identifier=='directa_simple_milan':
        return bool(re.search(r'Semplice.*?ITALIA\s+MTA.{0,30}5\s*€ per ordine eseguito',text,re.I) and
                    re.search(r'commissioni doppie per ordini\s*>\s*500[.\s]000',text,re.I))
    return False


def refresh(root=ROOT,session=None):
    root=Path(root);get=(session or requests).get;stamp=datetime.now(timezone.utc);day=stamp.date().isoformat()
    terms_path=root/'config/broker_terms_frontend.json';terms=json.loads(terms_path.read_text());evidence={}
    for identifier,url in SOURCES.items():
        try:
            response=get(url,timeout=(15,40));response.raise_for_status();raw=response.content
            if len(raw)>5_000_000 or not verifies(identifier,visible(response.text)):raise ValueError('Tariff changed or source format requires review')
            sha=hashlib.sha256(raw).hexdigest()
            row=next(e for e in terms['entries'] if e['id']==identifier)
            row.update(observed_on=day,valid_from=day,source_sha256=sha,review_required=False)
            evidence[identifier]={'status':'verified','source':url,'observed_on':day,'sha256':sha}
        except (requests.RequestException,ValueError,KeyError,StopIteration) as exc:
            for row in terms['entries']:
                if row['id']==identifier:row['review_required']=True
            evidence[identifier]={'status':'requires_review','source':url,'message':type(exc).__name__}
    # Failed checks do not silently retain a tariff as recently verified.
    terms_path.write_text(json.dumps(terms,indent=2,ensure_ascii=False)+'\n')
    try:
        url='https://www.directa.it/api/v2/tabelle/titoli?mercato=4_ETF'
        response=get(url,timeout=(15,40));response.raise_for_status();rows=response.json()
        if not isinstance(rows,list) or len(rows)<100 or any(not isinstance(r,dict) or not {'isin','codice','sezione'}<=set(r) for r in rows):raise ValueError('Unexpected public instrument table')
        wanted={a['isin'] for a in load_catalog(root/'config/investment_catalog_frontend.json')['assets']}
        universe={'schema_version':1,'observed_on':day,'source':url,'source_sha256':hashlib.sha256(response.content).hexdigest(),
                  'scope':'Exact ISIN listing, not account execution permission; absence means unverified',
                  'directa':[{'isin':r['isin'],'ticker':r['codice'],'market_section':r['sezione'],'description':r.get('descrizione')} for r in rows if r['isin'] in wanted]}
        (root/'config/broker_universe.json').write_text(json.dumps(universe,indent=2,ensure_ascii=False)+'\n')
        evidence['directa_universe']={'status':'verified','matches':len(universe['directa']),'source':url}
    except (requests.RequestException,ValueError,KeyError) as exc:
        prior=root/'config/broker_universe.json'
        if prior.is_file():
            record=json.loads(prior.read_text());record['review_required']=True;prior.write_text(json.dumps(record,indent=2)+'\n')
        evidence['directa_universe']={'status':'requires_review','message':type(exc).__name__}
    # New plans have explicitly reviewed official documents. Do not renew their
    # dates from a generic marketing page or an HTTP-success response.
    for row in terms['entries']:
        if row.get('verification_method')=='official_document_review':
            age=(stamp.date()-datetime.fromisoformat(row['observed_on']).date()).days
            evidence[row['id']]={'status':'dated_official_review' if 0<=age<=terms['max_source_age_days'] else 'requires_review',
                'source':row['source'],'observed_on':row['observed_on'],'age_days':age,
                'renewal':'Official tariff and scoped list must be reverified; no automatic date bump'}
    report={'schema_version':1,'checked_at':stamp.isoformat(),'sources':evidence,
            'trade_republic':'Existing separately verified tariff remains dated; no renewal from an unreadable dynamic page.'}
    target=root/'data/processed/frontend_ready/broker_sources.json';target.parent.mkdir(parents=True,exist_ok=True)
    target.write_text(json.dumps(report,indent=2)+'\n');return report


def main():
    parser=argparse.ArgumentParser(description=__doc__);parser.parse_args()
    print(json.dumps(refresh(),indent=2))
if __name__=='__main__':main()
