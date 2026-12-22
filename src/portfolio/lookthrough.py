"""Dated, partial-coverage look-through diagnostics; never infer holdings from fund names."""
import argparse
import csv
from datetime import datetime,timezone
import hashlib
import json
from pathlib import Path
from collections import defaultdict
from urllib.parse import urlparse
ROOT=Path(__file__).resolve().parents[2]


def instant(value):
    t=datetime.fromisoformat(str(value).replace('Z','+00:00'))
    if t.tzinfo is None:raise ValueError('Timezone-aware availability timestamp required')
    return t.astimezone(timezone.utc)


def validate(snapshot):
    if snapshot.get('schema_version') not in (1,2):raise ValueError('Unknown holdings schema')
    from ..data_collection.etf_universe_pipeline import valid_isin
    if not valid_isin(snapshot['fund_isin']):raise ValueError('Invalid fund ISIN')
    available=instant(snapshot['available_on']);day=datetime.fromisoformat(snapshot['holdings_date']).date()
    if available.date()<day:raise ValueError('Holdings available before their reference date')
    if urlparse(snapshot['source']).scheme!='https':raise ValueError('HTTPS source required')
    total=0.;seen=set()
    for row in snapshot['positions']:
        w=float(row['weight'])
        if not __import__('math').isfinite(w) or (snapshot['schema_version']==1 and not 0<=w<=1):raise ValueError('Unsupported signed/leverage/invalid holdings weights')
        if snapshot['schema_version']==2 and (abs(w)>2 or (w<0 and row.get('position_type','').upper() not in ('CT.SPOT','CT.FOREX','FI.MBS','DE.COMM') and not any(k in row.get('position_type','').upper() for k in ('CASH','FUTURE','FORWARD','SWAP','FX','DERIVATIVE')))):raise ValueError('Undocumented signed component')
        country=row.get('country')
        if country and (len(country)!=2 or not country.isalpha() or country!=country.upper()):raise ValueError('Country requires ISO alpha-2 classification')
        ident=row.get('security_id')
        if ident and ident in seen:raise ValueError('Duplicate security; consolidate source lots explicitly')
        if ident:seen.add(ident)
        total+=w
    tolerance=0. if snapshot['schema_version']==1 else float(snapshot.get('rounding_tolerance',0))
    if not 0<=tolerance<=.002:raise ValueError('Excessive rounding tolerance')
    if total>1+max(1e-8,tolerance):raise ValueError('Holdings exceed 100%; no silent renormalization')
    if snapshot['schema_version']==2:
        if total<0:raise ValueError('Negative net NAV components')
        gross=sum(abs(float(r['weight'])) for r in snapshot['positions'])
        # Issuer-reported hedging legs can exceed NAV in gross terms; keep them, never renormalize.
        if not __import__('math').isfinite(gross):raise ValueError('Invalid gross components')
        for field,value in [('reported_net_weight',total),('reported_gross_weight',gross)]:
            if field in snapshot and abs(float(snapshot[field])-value)>1e-8:raise ValueError('Component accounting mismatch: '+field)
    for kind,rows in snapshot.get('aggregate_exposures',{}).items():
        if kind not in ('country','sector'):raise ValueError('Only country/sector marginals supported')
        keys=[r['id'] for r in rows];weights=[float(r['weight']) for r in rows]
        if len(set(keys))!=len(keys) or any(not k for k in keys) or any(not __import__('math').isfinite(w) or not 0<=w<=1 for w in weights) or sum(weights)>1+1e-8:raise ValueError('Invalid marginal distribution')
        if kind=='country' and any(len(k)!=2 or k!=k.upper() or not k.isalpha() for k in keys):raise ValueError('Country requires ISO alpha-2 classification')
    return snapshot


def import_csv(path,*,fund_isin,holdings_date,available_on,source,weight_unit):
    if weight_unit not in ('fraction','percent'):raise ValueError('Explicit weight unit required')
    positions=[]
    with Path(path).open(newline='',encoding='utf-8-sig') as f:
        for row in csv.DictReader(f):
            if row.get('fund_isin')!=fund_isin:raise ValueError('Fund ISIN missing or mismatched in export')
            positions.append({'security_id':row.get('security_id') or None,'issuer_id':row.get('issuer_id') or None,
                'name':row.get('name') or None,'country':row.get('country') or None,'sector':row.get('sector') or None,
                'weight':float(row['weight'])/(100 if weight_unit=='percent' else 1)})
    return validate({'schema_version':1,'fund_isin':fund_isin,'holdings_date':holdings_date,'available_on':available_on,
        'source':source,'classification_basis':'ISO country; sector labels must use a consistent taxonomy across supplied sources',
        'identity_basis':'caller-declared fund ISIN in normalized official-export rows; not authenticated through issuer API',
        'raw_sha256':hashlib.sha256(Path(path).read_bytes()).hexdigest(),'positions':positions})


def analyze(portfolio,directory,*,as_of,max_age_days=45,limits=None):
    import math
    when=instant(as_of)
    if max_age_days<0:raise ValueError('Invalid holdings age limit')
    limits=limits or {'country':.60,'sector':.35,'security':.10,'issuer':.10,'pair_overlap':.50}
    if any(not math.isfinite(float(x)) or not 0<float(x)<=1 for x in limits.values()):raise ValueError('Invalid concentration warning limits')
    active=[r for r in portfolio if float(r['weight'])>1e-10]
    if any(not math.isfinite(float(r['weight'])) or float(r['weight'])<0 for r in portfolio):raise ValueError('Invalid portfolio weights')
    if abs(sum(float(r['weight']) for r in active)-1)>1e-7:raise ValueError('Look-through requires fully invested portfolio weights')
    candidates=defaultdict(list);errors=[]
    for path in sorted(Path(directory).glob('*.json')):
        try:
            raw=path.read_bytes();s=validate(json.loads(raw))
            if s.get('raw_evidence') and any(not Path(e['path']).is_file() or hashlib.sha256(Path(e['path']).read_bytes()).hexdigest()!=e['sha256'] for e in s['raw_evidence']):raise ValueError('Raw holdings evidence missing or changed')
            if instant(s['available_on'])<=when and s['holdings_date']<=str(when.date()):
                candidates[s['fund_isin']].append((s,path,hashlib.sha256(raw).hexdigest()))
        except (ValueError,KeyError,TypeError) as exc:errors.append({'file':str(path),'reason':str(exc)})
    totals={k:defaultdict(float) for k in ('country','sector','security','issuer')};coverage={k:0. for k in totals}
    funds=[];maps={};evidence=[];security_names={}
    for fund in active:
        isin=fund['asset_id'].split('|')[0];w=float(fund['weight']);options=candidates.get(isin,[])
        fresh=[x for x in options if (when.date()-datetime.fromisoformat(x[0]['holdings_date']).date()).days<=max_age_days]
        if fresh:options=fresh
        # Prefer complete security-level evidence over a newer sector-only marginal.
        options.sort(key=lambda x:(bool(x[0].get('positions')),x[0]['holdings_date'],x[0]['available_on']))
        if not options:
            funds.append({'asset_id':fund['asset_id'],'portfolio_weight':w,'status':'missing_or_not_yet_available'});continue
        latest=options[-1]
        same=[x for x in options if (x[0]['holdings_date'],x[0]['available_on'])==(latest[0]['holdings_date'],latest[0]['available_on'])]
        if len({x[2] for x in same})>1:
            funds.append({'asset_id':fund['asset_id'],'portfolio_weight':w,'status':'conflicting_snapshots'});continue
        s,path,sha=latest
        age=(when.date()-datetime.fromisoformat(s['holdings_date']).date()).days
        if age>max_age_days:
            funds.append({'asset_id':fund['asset_id'],'portfolio_weight':w,'status':'stale','age_days':age});continue
        maps[fund['asset_id']]={};total=0.
        gross=sum(abs(float(r['weight'])) for r in s['positions']);coverage_denominator=max(1.,gross)
        for row in s['positions']:
            weight=float(row['weight']);total+=weight
            for kind,key in [('country','country'),('sector','sector'),('security','security_id'),('issuer','issuer_id')]:
                value=row.get(key)
                if kind=='security' and value and row.get('name'):security_names[value]=row['name']
                if value and kind not in s.get('aggregate_exposures',{}):
                    totals[kind][value]+=w*weight;coverage[kind]+=w*abs(weight)/coverage_denominator
            if row.get('security_id') and weight>0 and 'CASH' not in row.get('position_type','').upper():maps[fund['asset_id']][row['security_id']]=weight
        for kind,marginal in s.get('aggregate_exposures',{}).items():
            for row in marginal:
                totals[kind][row['id']]+=w*float(row['weight']);coverage[kind]+=w*float(row['weight'])
        funds.append({'asset_id':fund['asset_id'],'portfolio_weight':w,'status':'full_source' if s.get('source_complete') else 'complete' if total>=1-1e-8 else 'partial',
            'reported_gross_holdings_weight':gross,'coverage_denominator':coverage_denominator,
            'reported_holdings_weight':total,'holdings_date':s['holdings_date'],'available_on':s['available_on'],'source':s['source']})
        evidence.append({'path':str(path.resolve()),'sha256':sha})
    pairs=[];dates={r['asset_id']:r.get('holdings_date') for r in funds}
    ids=list(maps)
    for i,left in enumerate(ids):
        for right in ids[i+1:]:
            shared=[{'security_id':k,'name':security_names.get(k),'left_weight':value,'right_weight':maps[right][k],'overlap_weight':min(value,maps[right][k])} for k,value in maps[left].items() if maps[right].get(k,0)>0]
            shared.sort(key=lambda r:(-r['overlap_weight'],r['security_id']))
            overlap=sum(r['overlap_weight'] for r in shared)
            pairs.append({'left':left,'right':right,'known_security_overlap_lower_bound':overlap,
                'common_security_count':len(shared),'top_shared_securities':shared[:20],
                'left_holdings_date':dates[left],'right_holdings_date':dates[right],
                'reference_date_gap_days':abs((datetime.fromisoformat(dates[left])-datetime.fromisoformat(dates[right])).days),
                'interpretation':'Sum min positive exact-ISIN NAV weights; cash excluded. Lower bound, not correlation; can exceed 100% for internally leveraged funds',
                'warning':overlap>limits['pair_overlap']})
    dimensions={}
    for kind,values in totals.items():
        covered=min(1.,coverage[kind]);missing=max(0.,1-covered)
        dimensions[kind]={'known_portfolio_weight':covered,'unknown_portfolio_weight':missing,
            'exposures':[{'id':k,'weight':v,'exceeds_warning_limit':v>limits[kind]} for k,v in sorted(values.items(),key=lambda x:-x[1])],
            'assessment':'warnings_on_known_exposure' if any(v>limits[kind] for v in values.values()) else 'complete_no_warning' if missing<1e-7 else 'incomplete_cannot_clear_concentration'}
    return {'schema_version':1,'as_of':when.isoformat(),'status':'complete' if all(v['unknown_portfolio_weight']<1e-7 for v in dimensions.values()) else 'partial_coverage',
        'coverage_basis':'Absolute identified components / max(1, gross components); exposures remain signed NAV weights',
        'dimensions':dimensions,'funds':funds,'pair_overlaps':pairs,'evidence':evidence,'invalid_snapshots':errors,'warning_limits':limits,
        'allocation_changed':False,'limitations':['Diagnostic only; no new optimization constraint imposed','Country classification is not company revenue geography',
          'Sector labels must be aligned across providers','Security overlap requires stable identifiers; issuer/company exposure requires issuer IDs',
          'Missing snapshots, unclassified rows and unreported holdings remain unknown; zero observed overlap is only a lower bound']}


def main():
    p=argparse.ArgumentParser(description=__doc__);sub=p.add_subparsers(dest='command',required=True)
    a=sub.add_parser('import');a.add_argument('--csv',type=Path,required=True);a.add_argument('--isin',required=True);a.add_argument('--holdings-date',required=True);a.add_argument('--available-on',required=True);a.add_argument('--source',required=True);a.add_argument('--weight-unit',choices=('fraction','percent'),required=True);a.add_argument('--directory',type=Path,default=ROOT/'data/holdings')
    a=sub.add_parser('report');a.add_argument('--allocation',type=Path,required=True);a.add_argument('--directory',type=Path,default=ROOT/'data/holdings');a.add_argument('--as-of',required=True);a.add_argument('--output',type=Path,required=True)
    args=p.parse_args()
    if args.command=='import':
        r=import_csv(args.csv,fund_isin=args.isin,holdings_date=args.holdings_date,available_on=args.available_on,source=args.source,weight_unit=args.weight_unit)
        encoded=json.dumps(r,sort_keys=True,allow_nan=False).encode();args.directory.mkdir(parents=True,exist_ok=True);target=args.directory/(args.isin+'_'+hashlib.sha256(encoded).hexdigest()+'.json')
        if not target.exists():target.write_bytes(encoded)
    else:
        allocation=json.loads(args.allocation.read_text());r=analyze(allocation['portfolio'],args.directory,as_of=args.as_of);target=args.output;target.parent.mkdir(parents=True,exist_ok=True);target.write_text(json.dumps(r,indent=2,allow_nan=False)+'\n')
    print(target)
if __name__=='__main__':main()
