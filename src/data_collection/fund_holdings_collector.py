"""Acquire full, dated issuer holdings. Missing evidence is never zero exposure."""
import argparse
from collections import defaultdict
from datetime import datetime, timezone
import hashlib
import json
import math
from pathlib import Path
import re
from urllib.parse import urlparse
import requests
from bs4 import BeautifulSoup
from ..portfolio.lookthrough import validate, analyze
from .etf_universe_pipeline import valid_isin
ROOT = Path(__file__).resolve().parents[2]
HOSTS = {'www.ishares.com','www.blackrock.com','etf.deutsche-am.com','etf.dws.com',
         'www.amundietf.it','www.vanguard.co.uk'}
ISHARES = {'IE00B4L5Y983':'251882','IE00B5BMR087':'253743','IE00BKM4GZ66':'264659',
 'IE00BDBRDM35':'291770','IE00B4K48X80':'251861','IE00B4L5YX21':'251867',
 'IE00BQT3WG13':'273192','IE00BZCQB185':'297617','IE00B52SF786':'253721',
 'IE00B43HR379':'280507','IE00B42NKQ00':'280503','IE00B0M62X26':'251739','IE00BF4RFH31':'296576'}
# Explicit classification of published country labels; unknown labels stay unknown.
COUNTRIES = {'United States':'US','United Kingdom':'GB','Italy':'IT','France':'FR','Germany':'DE',
 'Japan':'JP','China':'CN','India':'IN','Canada':'CA','Australia':'AU','Ireland':'IE',
 'Netherlands':'NL','Switzerland':'CH','Sweden':'SE','Spain':'ES','Denmark':'DK','Finland':'FI',
 'Norway':'NO','Belgium':'BE','Austria':'AT','Portugal':'PT','Luxembourg':'LU','Hong Kong':'HK',
 'Taiwan':'TW','Korea (South)':'KR','South Korea':'KR','Korea':'KR','Singapore':'SG',
 'Brazil':'BR','Mexico':'MX','South Africa':'ZA','Indonesia':'ID','Malaysia':'MY','Thailand':'TH',
 'Philippines':'PH','Poland':'PL','Israel':'IL','New Zealand':'NZ','Turkey':'TR','Saudi Arabia':'SA',
 'United Arab Emirates':'AE','Qatar':'QA','Kuwait':'KW','Chile':'CL','Colombia':'CO','Peru':'PE',
 'Greece':'GR','Czech Republic':'CZ','Hungary':'HU','Romania':'RO','Iceland':'IS','Bermuda':'BM',
 'Cayman Islands':'KY','Jersey':'JE','Guernsey':'GG','Supranational':None}

ITALIAN_COUNTRIES={'Stati Uniti':'US','Regno unito':'GB','Italia':'IT','Francia':'FR','Germania':'DE','Giappone':'JP','Cina':'CN','Paesi Bassi':'NL','Svizzera':'CH','Svezia':'SE','Spagna':'ES','Danimarca':'DK','Finlandia':'FI','Norvegia':'NO','Belgio':'BE','Austria':'AT','Portogallo':'PT','Lussemburgo':'LU','Irlanda':'IE','Australia':'AU','Canada':'CA','India':'IN','Hong Kong':'HK','Taiwan':'TW','Corea (del Sud)':'KR','Corea del Sud':'KR','Brasile':'BR','Messico':'MX','Sud Africa':'ZA','Singapore':'SG','Nuova Zelanda':'NZ','Polonia':'PL','Israele':'IL','Arabia Saudita':'SA','Indonesia':'ID','Malesia':'MY','Thailandia':'TH','Filippine':'PH','Turchia':'TR','Emirati Arabi Uniti':'AE','Grecia':'GR','Ungheria':'HU','Repubblica Ceca':'CZ'}
COUNTRIES.update(ITALIAN_COUNTRIES)
SECTOR_TRANSLATIONS={'IT':'Information Technology','Salute':'Health Care','Finanziari':'Financials','Industriali':'Industrials','Materiali':'Materials','Energia':'Energy','Comunicazione':'Communication Services','Immobili':'Real Estate','Beni di consumo discrezionali':'Consumer Discretionary','Consumi Discrezionali':'Consumer Discretionary','Generi di largo consumo':'Consumer Staples','Imprese di servizi di pubblica utilità':'Utilities','Liquidità e/o derivati':'Cash and/or Derivatives'}
TYPE_TRANSLATIONS={'CONTANTI':'CASH','AZIONARIO':'EQUITY','FUTURES':'FUTURE','OBBLIGAZIONARIO':'FIXED INCOME','CAMBI':'FX'}

def country(value):
    value = str(value or '').strip()
    return value if re.fullmatch('[A-Z]{2}', value) else {k.casefold():v for k,v in COUNTRIES.items()}.get(value.casefold())

def clean(value):
    return str(value).strip() if value is not None and str(value).strip() not in ('','--','-','Unknown','Other','N/A') else None

def position(isin, name, weight, country_value=None, sector=None, kind=None, issuer_name=None):
    isin = str(isin or '').strip().upper()
    return {'security_id':'ISIN:'+isin if valid_isin(isin) else None,'issuer_id':None,
        'name':clean(name),'weight':float(weight),'country':country(country_value),'sector':SECTOR_TRANSLATIONS.get(clean(sector),clean(sector)),
        'source_country':country_value,'source_sector':sector,'source_position_type':kind,
        'position_type':TYPE_TRANSLATIONS.get(str(kind or '').upper(),str(kind or 'UNCLASSIFIED').upper()),'issuer_name':clean(issuer_name)}

def consolidate(rows):
    """Sum source lots by exact security identity, retaining unknown classification on disagreement."""
    result=[]; index={}
    for row in rows:
        ident=row.get('security_id')
        if ident and ident in index:
            old=result[index[ident]];old['weight']+=row['weight'];old['source_lots']=old.get('source_lots',1)+1
            for key in ('country','sector','issuer_id'):
                if old.get(key)!=row.get(key):old[key]=None
        else:
            if ident:index[ident]=len(result)
            result.append(dict(row))
    return result

def parse_ishares(payload, product_id):
    if str(payload['productId'])!=str(product_id):raise ValueError('iShares product identity mismatch')
    points=payload['componentsByNameMap']['holdings']['containersByNameMap']['all']['dataPointsByNameMap']
    day=datetime.strptime(str(points['asOfDate']['value']), '%Y%m%d').date().isoformat()
    weights=points['holdingPercent']['value'];n=len(weights)
    if not n:raise ValueError('Empty holdings response')
    if n>=20000:raise ValueError('Reached issuer response cap (20,000 rows); full composition cannot be certified')
    def col(key):
        values=points.get(key,{}).get('value',[None]*n)
        if not isinstance(values,list) or len(values)!=n:raise ValueError('Inconsistent iShares arrays: '+key)
        return values
    columns=[col(k) for k in ('isin','issueName','countryOfRisk','sectorName','assetClass')]
    return day,[position(i,name,float(w)/100,c,s,k) for w,i,name,c,s,k in zip(weights,*columns)],n

def parse_amundi(payload, isin):
    products=payload['products']
    if len(products)!=1 or products[0]['productId']!=isin:raise ValueError('Amundi identity mismatch')
    data=products[0]['composition'];rows=data['compositionData']
    if not rows or len(rows)!=int(data['totalNumberOfInstruments']):raise ValueError('Incomplete Amundi composition')
    dates={r['compositionCharacteristics']['date'][:10] for r in rows}
    if len(dates)!=1:raise ValueError('Mixed composition dates')
    result=[]
    for r in rows:
        c=r['compositionCharacteristics']
        if abs(float(c['weight'])-float(r['weight']))>1e-10:raise ValueError('Conflicting Amundi weights')
        result.append(position(c.get('isin'),c.get('name'),r['weight'],c.get('countryOfRisk'),c.get('sector'),c.get('type')))
    return dates.pop(),result,len(rows)

def parse_dws(payload,isin=None):
    if isin and not any('/'+isin+'/' in link.get('href','') for table in payload.get('tables',[]) for link in table.get('downloadLinks',[])):raise ValueError('DWS response fund identity missing')
    tables=payload['tables']
    if len(tables)!=1:raise ValueError('Ambiguous DWS holdings table')
    table=tables[0];columns={r['value']:r['key'] for r in table['columns']}
    required=['ISIN','Name','% Weight','Country','Industry','Asset class']
    if any(k not in columns for k in required):raise ValueError('Unexpected DWS columns')
    dates=set(re.findall(r'Source:\s*DWS\s+(\d{2}/\d{2}/\d{4})',json.dumps(table.get('disclaimers',[]))))
    if len(dates)!=1:raise ValueError('DWS reference date missing or ambiguous')
    day=datetime.strptime(dates.pop(),'%d/%m/%Y').date().isoformat();rows=[]
    for r in table['values']:
        get=lambda k:r[columns[k]].get('value')
        rate=r[columns['% Weight']].get('sortValue')
        if rate is None:raise ValueError('Unrounded DWS weight missing')
        rows.append(position(get('ISIN'),get('Name'),float(rate)/100,get('Country'),get('Industry'),get('Asset class')))
    if not rows:raise ValueError('Empty DWS holdings')
    return day,rows,len(rows)

def parse_vanguard(pages):
    rows=[];dates=set();expected=None
    for payload in pages:
        if payload.get('errors'):raise ValueError('Vanguard GraphQL errors')
        entries=payload['data']['borHoldings']
        if len(entries)!=1:raise ValueError('Ambiguous Vanguard portfolio')
        h=entries[0]['holdings'];n=int(h['totalHoldings'])
        if expected is not None and n!=expected:raise ValueError('Vanguard count changed during pagination')
        expected=n
        for r in h['items']:
            dates.add(r['effectiveDate'][:10]);rows.append(position(r.get('isin'),r.get('securityLongDescription'),
                float(r['marketValuePercentage'])/100,r.get('bloombergIsoCountry'),r.get('gicsSectorDescription'),r.get('securityType'),r.get('issuerName')))
    if not rows or len(rows)!=expected or len(dates)!=1:raise ValueError('Incomplete or mixed-date Vanguard holdings')
    if pages[-1]['data']['borHoldings'][0]['holdings']['lastItemKey']:raise ValueError('Vanguard pagination not finished')
    return dates.pop(),rows,expected

class Fetcher:
    def __init__(self, directory):self.directory=Path(directory);self.evidence=[]
    def get(self,url,body=None,headers=None):
        if urlparse(url).scheme!='https' or urlparse(url).hostname not in HOSTS:raise ValueError('Unapproved issuer URL')
        # Explicit redirect validation before making the next request.
        for _ in range(6):
            with requests.request('POST' if body is not None else 'GET',url,json=body,headers=headers,
                                  timeout=(15,75),allow_redirects=False,stream=True) as response:
                if response.is_redirect:
                    from urllib.parse import urljoin
                    url=urljoin(url,response.headers['Location'])
                    if urlparse(url).scheme!='https' or urlparse(url).hostname not in HOSTS:raise ValueError('Unapproved redirect')
                    continue
                response.raise_for_status();chunks=[];size=0
                for chunk in response.iter_content(65536):
                    size+=len(chunk)
                    if size>40_000_000:raise ValueError('Issuer response too large')
                    chunks.append(chunk)
                raw=b''.join(chunks);break
        else:raise ValueError('Too many issuer redirects')
        sha=hashlib.sha256(raw).hexdigest();self.directory.mkdir(parents=True,exist_ok=True)
        path=self.directory/(sha+'.raw')
        if not path.exists():path.write_bytes(raw)
        record={'url':url,'method':'POST' if body is not None else 'GET','request':body,'sha256':sha,
                'path':str(path.resolve()),'retrieved_at':datetime.now(timezone.utc).isoformat()}
        side=self.directory/(sha+'.json')
        if not side.exists():side.write_text(json.dumps(record,indent=2)+'\n')
        self.evidence.append(record)
        return raw
    def json(self,*args,**kwargs):return json.loads(self.get(*args,**kwargs))

VANGUARD_QUERY='''query($portIds:[String!],$lastItemKey:String){funds(portIds:$portIds){profile{fundFullName fundCurrency}} borHoldings(portIds:$portIds){holdings(limit:1500,lastItemKey:$lastItemKey){items{isin sedol1 securityLongDescription issuerName gicsSectorDescription marketValuePercentage bloombergIsoCountry effectiveDate securityType} totalHoldings lastItemKey}}}'''

def acquire(asset, fetch):
    isin=asset['isin'];source=asset['source']
    match=re.search(r'/(?:products|prodotti|produkte)/(\d+)',source) if asset['name'].startswith('iShares') else None
    if isin in ISHARES or match:
        pid=ISHARES.get(isin) or match.group(1)
        if isin=='IE00B5BMR087':source='https://www.ishares.com/uk/individual/en/products/253743/ishares-sp-500-b-ucits-etf-acc-fund'
        elif '/products/'+pid not in source or 'ishares.com' not in source:
            source='https://www.ishares.com/it/investitori-privati/it/prodotti/'+pid
        html=fetch.get(source).decode('utf-8')
        if isin.lower() not in html.lower():raise ValueError('ISIN absent from issuer product page')
        props=[]
        for tag in BeautifulSoup(html,'html.parser').select('[componentprops]'):
            try:p=json.loads(tag['componentprops'])
            except (ValueError,TypeError):continue
            if p.get('componentId')=='holdings' and p.get('apiHost') and p.get('context'):props.append(p)
        if len(props)!=1:raise ValueError('Unique iShares holdings configuration not found')
        p=props[0];c=p['context']
        if str(c['productId'])!=pid:raise ValueError('Product page/config identity mismatch')
        params={'appSubType':c['appSubType'],'appType':'PRODUCT_PAGE','component':'holdings','locale':c['locale'],
                'portfolioId':pid,'targetSite':c['targetSite'],'userType':c['userType'],'excludeContent':'true',
                'asOfDate':str(p['initAsOfDates']['all']),'includeConfig':'true'}
        from urllib.parse import urlencode
        source=p['apiHost'].rstrip('?')+'?'+urlencode(params)
        data=fetch.json(source,headers={'Accept':'application/json','x-application-id':'pp-ui-csr'})
        day,rows,n=parse_ishares(data,pid)
    elif isin=='FR0014002H76':
        source='https://www.amundietf.it/mapi/ProductAPI/getProductsData'
        data=fetch.json(source,body={'productIds':[isin],'context':{'countryCode':'ITA','languageCode':'it','userProfileName':'RETAIL'},
            'composition':{'compositionFields':['date','type','bbg','isin','name','weight','currency','sector','countryOfRisk']}})
        day,rows,n=parse_amundi(data,isin)
    elif isin.startswith('LU') and 'Xtrackers' in asset['name']:
        source='https://etf.deutsche-am.com/api/pdp/en-gb/etf/'+isin+'/holdings'
        day,rows,n=parse_dws(fetch.json(source,headers={'client-id':'passive-frontend','Accept':'application/json'}),isin)
    elif isin=='IE00BK5BQT80' or 'vanguard.co.uk/professional/product/etf/' in source:
        match=re.search(r'/product/etf/[^/]+/(\d+)',source)
        port=match.group(1) if match else '9679'
        page=source if match else 'https://www.vanguard.co.uk/professional/product/etf/equity/9679/'+isin
        html=fetch.get(page).decode()
        if isin not in html:raise ValueError('Vanguard page ISIN mismatch')
        source='https://www.vanguard.co.uk/gpx/graphql';pages=[];cursor=None;seen=set()
        for _ in range(100):
            data=fetch.json(source,body={'query':VANGUARD_QUERY,'variables':{'portIds':[port],'lastItemKey':cursor}},headers={'X-Consumer-ID':'uk2'})
            if data.get('errors'):raise ValueError('Vanguard GraphQL error: '+str(data['errors'])[:180])
            pages.append(data);cursor=data['data']['borHoldings'][0]['holdings']['lastItemKey']
            if not cursor:break
            if cursor in seen:raise ValueError('Repeated Vanguard pagination cursor')
            seen.add(cursor)
        day,rows,n=parse_vanguard(pages)
    else:raise ValueError('Full official holdings adapter not yet verified for this issuer/product')
    rows=consolidate(rows);net=sum(r['weight'] for r in rows);gross=sum(abs(r['weight']) for r in rows)
    # Full API retrieval does not imply 100% NAV reconstruction or classification coverage.
    if not math.isfinite(net) or abs(net-1)>.02:raise ValueError(f'Full source NAV reconciliation failed: net={net:.8f}')
    snapshot={'schema_version':2,'fund_isin':isin,'holdings_date':day,'available_on':datetime.now(timezone.utc).isoformat(),
        'source':source,'positions':rows,'source_complete':True,'reported_count':n,'normalized_count':len(rows),
        'reported_net_weight':net,'reported_gross_weight':gross,'rounding_tolerance':.002,
        'identity_basis':'Official issuer product identifier/ISIN and full response; exact security ISINs only',
        'coverage_basis':'Identified absolute component value divided by max(1, total gross component value)',
        'classification_basis':'Published country of risk/domicile; provider sector labels not harmonized; issuer names are not issuer IDs',
        'raw_evidence':fetch.evidence}
    return validate(snapshot)

def collect(catalog,directory,raw_directory,*,offline=False,only=None):
    assets=json.loads(Path(catalog).read_text())['assets'];directory=Path(directory);directory.mkdir(parents=True,exist_ok=True);results=[]
    for a in assets:
        if not a.get('enabled',True) or (only and a['isin'] not in only):continue
        row={'isin':a['isin'],'ticker':a['ticker'],'product_type':a['product_type']}
        if a['product_type']!='ETF':
            row.update(status='not_corporate_fund',reason='Commodity ETC: company holdings overlap is not applicable; collateral/bar lists not acquired');results.append(row);continue
        try:
            if offline:
                choices=[]
                for path in directory.glob(a['isin']+'_full_*.json'):
                    s=validate(json.loads(path.read_text()))
                    if any(not Path(e['path']).exists() or hashlib.sha256(Path(e['path']).read_bytes()).hexdigest()!=e['sha256'] for e in s.get('raw_evidence',[])):raise ValueError('Raw evidence missing or changed')
                    choices.append((s['available_on'],s,path))
                if not choices:raise ValueError('No verified full holdings cache')
                _,s,path=max(choices,key=lambda x:x[0])
            else:
                s=acquire(a,Fetcher(raw_directory));encoded=json.dumps(s,sort_keys=True,allow_nan=False).encode();sha=hashlib.sha256(encoded).hexdigest()
                path=directory/(a['isin']+'_full_'+sha+'.json');path.write_bytes(encoded)
            row.update(status='acquired',holdings_date=s['holdings_date'],available_on=s['available_on'],positions=len(s['positions']),
                net_weight=s['reported_net_weight'],gross_weight=s['reported_gross_weight'],source=s['source'],path=str(path.resolve()))
        except (ValueError,KeyError,TypeError,OSError,requests.RequestException) as exc:row.update(status='requires_review',reason=str(exc)[:350])
        attempt=Path(raw_directory)/'attempts'/(a['isin']+'.json')
        if not offline:
            attempt.parent.mkdir(parents=True,exist_ok=True);attempt.write_text(json.dumps({**row,'checked_at':datetime.now(timezone.utc).isoformat()},indent=2)+'\n')
        elif row['status']=='requires_review' and attempt.is_file():
            previous=json.loads(attempt.read_text())
            if previous.get('status')=='requires_review':row['last_acquisition_failure']=previous;row['reason']+='; last acquisition: '+previous.get('reason','')
        results.append(row);print(a['ticker'],row['status'],row.get('positions',''),flush=True)
    return {'schema_version':1,'retrieved_at':datetime.now(timezone.utc).isoformat(),'coverage':results,
        'policy':'Current evidence only. Never backdate retrieval as historical availability; absent rows are unknown, not zero.'}

def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--catalog',type=Path,default=ROOT/'config/investment_catalog.json')
    p.add_argument('--directory',type=Path,default=ROOT/'data/holdings');p.add_argument('--raw-directory',type=Path,default=ROOT/'data/holdings/raw')
    p.add_argument('--output',type=Path,default=ROOT/'data/processed/fund_evidence/holdings_coverage.json');p.add_argument('--offline',action='store_true');p.add_argument('--isin',action='append')
    args=p.parse_args();r=collect(args.catalog,args.directory,args.raw_directory,offline=args.offline,only=args.isin)
    args.output.parent.mkdir(parents=True,exist_ok=True);args.output.write_text(json.dumps(r,indent=2)+'\n');print(args.output)
if __name__=='__main__':main()
