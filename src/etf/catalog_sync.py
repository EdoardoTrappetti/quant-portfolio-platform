"""Catalogue -> isolated ETF database -> official KID cost collector + coverage.

Only supported issuer acquisition is automated. Other issuers require an
explicit official KID URL; uncertain parsings remain review items, never zero costs.
"""
import argparse
from contextlib import closing
from dataclasses import asdict
from datetime import date
import hashlib
import json
from pathlib import Path
import sqlite3
from urllib.parse import urlparse
import requests
import re
from html import unescape
from ..data_collection.etf_universe_pipeline import load_catalog,digest
from .database import SCHEMA_PATH
from .etf_kid_collector import collect_kid_costs
from .etf_kid_parser import parse_kid_pdf
from .etf_cost_engine import ETFCostEngine

ROOT=Path(__file__).resolve().parents[2]
ALLOWED={'ishares.com','blackrock.com','etf.dws.com','etf.deutsche-am.com','fund-docs.vanguard.com',
         'vanguard.co.uk','dataspanapi.wisdomtree.com','wisdomtree.com','wisdomtree.eu','amundietf.it',
         'amundietf.lu','amundietf.fr','fundcentres.landg.com'}


def trusted(url):
    p=urlparse(url);host=p.hostname or ''
    return p.scheme=='https' and any(host==d or host.endswith('.'+d) for d in ALLOWED)


def discover_from_product_page(asset):
    """Bypass a broken screener using the already documented issuer product ID."""
    match=re.search(r'/(?:products|product|produkt|produkte|prodotti)/(\d+)',asset['source'])
    if not match or not asset['name'].startswith('iShares'):return None
    page='https://www.ishares.com/it/investitori-privati/it/prodotti/'+match[1]
    response=requests.get(page,timeout=(8,25))
    response.raise_for_status()
    if not trusted(response.url) or len(response.content)>10_000_000:raise ValueError('Unexpected issuer page')
    links={unescape(u) for u in re.findall(r'https://[^\s"<>]+',response.text)
           if '/literature/kiid/' in u and 'priips' in u.lower() and asset['isin'].lower()+'-it.pdf' in u.lower()}
    links={u.split('&quot;')[0] for u in links if trusted(u)}
    if len(links)!=1:raise ValueError('Expected one issuer PRIIPs KID for the requested ISIN')
    return links.pop()


def cached_document(asset, existing, documents_dir):
    if not existing:return None
    failed=None
    for metadata in sorted(Path(documents_dir).glob(asset['isin']+'_'+existing[1]+'_*.json')):
        try:
            evidence=json.loads(metadata.read_text());pdf=metadata.with_suffix('.pdf')
            if not pdf.is_file() or hashlib.sha256(pdf.read_bytes()).hexdigest()!=evidence.get('pdf_sha256'):raise ValueError('Archived PDF missing or hash mismatch')
            parsed=parse_kid_pdf(pdf.read_bytes(),asset['isin'])
            if parsed.document_date!=existing[1] or parsed.ongoing_percent!=__import__('decimal').Decimal(str(existing[2])):raise ValueError('Cached PDF and database costs disagree')
            if not trusted(evidence['source']):raise ValueError('Unapproved archived KID source')
            return {**evidence,'status':'cached_verified_cost','local_path':str(pdf.resolve()),'database_source':existing[0],
                'annual_percent':str(parsed.ongoing_percent),'internal_transaction_percent':str(parsed.transaction_percent) if parsed.transaction_percent is not None else None}
        except (ValueError,KeyError,OSError) as exc:failed=str(exc)
    return {'status':'requires_document_review','source':existing[0],'document_date':existing[1],
            'reason':failed or 'Database cost has no verified PDF evidence archive'}


def sync(catalog_path,database,*,as_of,documents_dir,url_registry=None,refresh=False):
    catalog=load_catalog(catalog_path);database=Path(database);database.parent.mkdir(parents=True,exist_ok=True)
    registry=Path(url_registry) if url_registry else ROOT/'config/kid_sources.json'
    sources=json.loads(registry.read_text()) if registry.is_file() else {}
    rows=[]
    with closing(sqlite3.connect(database)) as conn, conn:
        conn.executescript(Path(SCHEMA_PATH).read_text())
        for a in catalog['assets']:
            brand='iShares' if a['name'].startswith('iShares') else None
            conn.execute('INSERT INTO etf_master (isin,fund_name,issuer,ucits) VALUES (?,?,?,?) ON CONFLICT(isin) DO NOTHING',
                         (a['isin'],a['name'],brand,0 if a.get('product_type')=='ETC' else None))
            conn.execute('INSERT INTO etf_listings (isin,ticker,exchange,trading_currency,yahoo_ticker,active) VALUES (?,?,?,?,?,1) ON CONFLICT(isin,ticker,exchange,trading_currency) DO NOTHING',
                         (a['isin'],a['ticker'],a['exchange'],a['trading_currency'],a['provider_symbol']))
        conn.commit()
        discovered={}  # Direct issuer pages/registry replace the obsolete screener.
        for a in catalog['assets']:
            if not a.get('enabled',True):
                rows.append({'isin':a['isin'],'status':'excluded_instrument','reason':a.get('exclusion_reason')});continue
            row={'isin':a['isin'],'product_type':a.get('product_type','ETF'),'status':'missing_official_kid_or_unsupported_parser'}
            existing=conn.execute("SELECT source,valid_from,cost_value FROM etf_costs WHERE isin=? AND cost_type='KID_ONGOING' AND valid_from<=? ORDER BY valid_from DESC LIMIT 1",(a['isin'],str(as_of))).fetchone()
            if existing and not refresh:
                rows.append({**row,**cached_document(a,existing,documents_dir)});continue
            source=sources.get(a['isin'],{}).get('url')
            if refresh and 'Amundi' in a['name']:
                try:
                    response=requests.post('https://www.amundietf.it/mapi/DocumentAPI/document/getByProductIdsAndContext',json={'productIds':[a['isin']],'context':{'countryCode':'ITA','languageCode':'it','userProfileName':'RETAIL'}},timeout=(10,45))
                    response.raise_for_status();documents=response.json()[a['isin']]
                    kids=[d for d in documents if d.get('documentType',{}).get('name')=='kidpriips' and d.get('language')=='Italian' and d.get('status')=='PUBLIC' and d.get('productId')==a['isin']]
                    if not kids:raise ValueError('Official Amundi PRIIPs document not found')
                    latest=max(kids,key=lambda d:d.get('recordDate',''))
                    source=__import__('urllib.parse',fromlist=['urljoin']).urljoin('https://www.amundietf.it',latest['url'])
                except (ValueError,KeyError,TypeError,requests.RequestException) as exc:row['discovery_error']=str(exc)[:300]
            if not source and refresh:
                try:source=discover_from_product_page({**a,'source':sources.get(a['isin'],{}).get('product_page',a['source'])})
                except Exception as exc:row['discovery_error']=str(exc)[:300]
            if not source and ('/kiid/' in a['source'] or 'KID_' in a['source'] or '/PRIIP_KID/' in a['source']):source=a['source']
            if source and refresh:
                try:
                    if not trusted(source):raise ValueError('KID host is not approved')
                    from .kid_document_ingestion import official_pdf
                    source,pdf=official_pdf(source)
                    if len(pdf)>10_000_000 or not pdf.startswith(b'%PDF'):raise ValueError('Unexpected KID document')
                    costs=parse_kid_pdf(pdf,a['isin'])
                    if costs.document_date>str(as_of):raise ValueError('Future KID document date')
                    sha=hashlib.sha256(pdf).hexdigest();directory=Path(documents_dir);directory.mkdir(parents=True,exist_ok=True)
                    file=directory/f"{a['isin']}_{costs.document_date}_{sha}.pdf"
                    if not file.exists():file.write_bytes(pdf)
                    db_source=source
                    same=conn.execute("SELECT cost_value,source FROM etf_costs WHERE isin=? AND cost_type='KID_ONGOING' AND valid_from=?",(a['isin'],costs.document_date)).fetchone()
                    if same and __import__('decimal').Decimal(str(same[0]))==costs.ongoing_percent:db_source=same[1]
                    ETFCostEngine(conn).record_kid_ongoing(a['isin'],costs.ongoing_percent,valid_from=costs.document_date,source=db_source)
                    conn.commit()
                    row.update(status='verified_kid',source=source,document_date=costs.document_date,
                               annual_percent=str(costs.ongoing_percent),internal_transaction_percent=str(costs.transaction_percent) if costs.transaction_percent is not None else None,
                               database_source=db_source,checked_on=str(__import__('datetime').datetime.now(__import__('zoneinfo').ZoneInfo('Europe/Rome')).date()),retrieved_at=__import__('datetime').datetime.now(__import__('datetime').timezone.utc).isoformat(),pdf_sha256=sha,local_path=str(file))
                    file.with_suffix('.json').write_text(json.dumps(row,indent=2)+'\n')
                except Exception as exc:
                    row.update(status='requires_document_review',source=source,reason=str(exc)[:300])
                    if isinstance(exc,requests.RequestException) and existing:
                        archived=cached_document(a,existing,documents_dir)
                        if archived and archived['status']=='cached_verified_cost':row.update(archived,refresh_failed=True,refresh_error=str(exc)[:300])
            elif source:row.update(status='official_kid_url_available_refresh_required',source=source)
            elif a['name'].startswith('iShares'):
                row['status']='supported_issuer_discovery_available'
                if a['isin'] in discovered:row.update(status='requires_document_review',discovery=discovered[a['isin']])
            rows.append(row)
    return {'catalog_sha256':digest(catalog_path),'database':str(database),'as_of':str(as_of),'coverage':rows,
        'ready_for_complete_cost_reporting':all(r['status'] in ('cached_verified_cost','verified_kid','excluded_instrument') for r in rows),
        'policy':'Missing/uncertain KID costs remain missing; historical returns already include product expenses'}


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--catalog',type=Path,default=ROOT/'config/investment_catalog.json')
    p.add_argument('--database',type=Path,default=ROOT/'data/etf/catalog_metadata.sqlite')
    p.add_argument('--documents',type=Path,default=ROOT/'data/etf/kid/catalog')
    p.add_argument('--sources',type=Path);p.add_argument('--as-of',type=date.fromisoformat,default=__import__('datetime').datetime.now(__import__('zoneinfo').ZoneInfo('Europe/Rome')).date())
    p.add_argument('--refresh',action='store_true');p.add_argument('--output',type=Path,default=ROOT/'data/processed/backend_validation/kid_coverage.json')
    a=p.parse_args()
    r=sync(a.catalog,a.database,as_of=a.as_of,documents_dir=a.documents,url_registry=a.sources,refresh=a.refresh)
    a.output.parent.mkdir(parents=True,exist_ok=True);a.output.write_text(json.dumps(r,indent=2)+'\n')
    print('KID cost coverage complete:',r['ready_for_complete_cost_reporting']);print(a.output);return 0


if __name__=='__main__':raise SystemExit(main())
