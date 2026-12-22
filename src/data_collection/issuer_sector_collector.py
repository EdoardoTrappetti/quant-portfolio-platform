"""Import dated issuer sector marginals; do not fabricate security/country holdings."""
import argparse
from datetime import datetime,timezone
from html.parser import HTMLParser
import hashlib
import json
from pathlib import Path
import re
from urllib.parse import urlparse
import requests
from ..portfolio.lookthrough import validate
from .etf_universe_pipeline import load_catalog,asset_id
ROOT=Path(__file__).resolve().parents[2]
SECTORS={'Information Technology','Financials','Health Care','Consumer Discretionary','Communication','Communication Services','Industrials','Consumer Staples','Energy','Utilities','Real Estate','Materials'}


def parse(html,isin):
    if isin not in html:raise ValueError('Requested fund ISIN not found on issuer page')
    found=[]
    def walk(x):
        if isinstance(x,dict):
            labels=x.get('type',{});fund=x.get('fund',{})
            if isinstance(labels,dict) and isinstance(fund,dict) and isinstance(labels.get('value'),list) and 'Information Technology' in labels['value']:
                values=fund.get('value',[])
                if len(values)!=len(labels['value']):raise ValueError('Sector labels and weights differ')
                day=datetime.strptime(str(x['asOf']['value']),'%Y%m%d').date()
                rows=[{'id':'Communication Services' if k=='Communication' else k,'weight':float(v)/100} for k,v in zip(labels['value'],values) if k in SECTORS]
                found.append({'holdings_date':str(day),'sector':rows})
            for v in x.values():walk(v)
        elif isinstance(x,list):
            for v in x:walk(v)
    class Parser(HTMLParser):
        def handle_starttag(self,tag,attrs):
            value=dict(attrs).get('componentprops')
            if value:
                try:data=json.loads(value)
                except ValueError:return
                walk(data)
    Parser().feed(html)
    unique={json.dumps(r,sort_keys=True):r for r in found}
    if len(unique)!=1:raise ValueError('Missing or ambiguous dated issuer sector table')
    return next(iter(unique.values()))


def collect(catalog_path,allocation_path,directory):
    catalog=load_catalog(catalog_path);allocation=json.loads(Path(allocation_path).read_text());needed={r['asset_id'] for r in allocation['portfolio'] if r['weight']>1e-8}
    directory=Path(directory);directory.mkdir(parents=True,exist_ok=True);records=[]
    for a in catalog['assets']:
        if asset_id(a) not in needed:continue
        row={'asset_id':asset_id(a),'status':'unsupported_issuer_or_product_page'}
        match=re.search(r'/(?:products|product|produkt|produkte|prodotti)/(\d+)',a['source'])
        if a['name'].startswith('iShares') and match:
            slug=a['source'].split('/'+match[1]+'/',1)[-1].split('?',1)[0].strip('/')
            source='https://www.ishares.com/uk/individual/en/products/'+match[1]+'/'+slug
            try:
                with requests.get(source,timeout=(8,25),stream=True) as response:
                    response.raise_for_status()
                    if urlparse(response.url).hostname!='www.ishares.com':raise ValueError('Unexpected issuer redirect')
                    body=bytearray()
                    for block in response.iter_content(65536):
                        body.extend(block)
                        if len(body)>12_000_000:raise ValueError('Issuer response too large')
                    source=response.url
                html=bytes(body);data=parse(html.decode('utf-8'),a['isin']);sha=hashlib.sha256(html).hexdigest();raw=directory/'raw';raw.mkdir(exist_ok=True)
                file=raw/(a['isin']+'_'+sha+'.html')
                if not file.exists():file.write_bytes(html)
                snapshot=validate({'schema_version':1,'fund_isin':a['isin'],'holdings_date':data['holdings_date'],'available_on':datetime.now(timezone.utc).isoformat(),
                    'source':source,'raw_sha256':sha,'identity_basis':'catalogue product ID and requested ISIN confirmed on issuer page',
                    'positions':[],'aggregate_exposures':{'sector':data['sector']},'classification_basis':'Issuer sector table; cash/derivatives excluded and remain unknown; no security/country identities inferred'})
                encoded=json.dumps(snapshot,sort_keys=True,allow_nan=False).encode();target=directory/(a['isin']+'_'+hashlib.sha256(encoded).hexdigest()+'.json');target.write_bytes(encoded)
                row.update(status='verified_sector_marginal_only',source=source,snapshot=str(target),holdings_date=data['holdings_date'])
            except (OSError,ValueError,KeyError,requests.RequestException) as exc:row.update(status='requires_review',source=source,reason=str(exc))
        records.append(row)
    return {'records':records,'security_and_country_holdings_complete':False,'policy':'Sector marginals alone do not identify overlapping companies'}


def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--catalog',type=Path,default=ROOT/'config/investment_catalog.json');p.add_argument('--allocation',type=Path,required=True);p.add_argument('--directory',type=Path,default=ROOT/'data/holdings');p.add_argument('--output',type=Path,required=True);a=p.parse_args()
    r=collect(a.catalog,a.allocation,a.directory);a.output.parent.mkdir(parents=True,exist_ok=True);a.output.write_text(json.dumps(r,indent=2)+'\n');print(a.output)
if __name__=='__main__':main()
