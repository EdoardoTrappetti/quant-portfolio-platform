"""Auditable ETF catalogue, OpenBB acquisition and fixed-horizon data screening.

Selection uses pre-cutoff prices only. Future quality failures block the fixed
cohort rather than selecting a different universe using evaluation-period data.
No database, dashboard, broker tariff or prior experiment is modified.
"""
import argparse
import csv
from datetime import date, timedelta
import hashlib
import json
import math
from pathlib import Path
import re
import statistics
from urllib.parse import urlparse

from .openbb_market_collector import fetch_bars, normalize

ROOT = Path(__file__).resolve().parents[2]
VERSION = '2'


def digest(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def valid_isin(value):
    if not isinstance(value, str) or not re.fullmatch(r'[A-Z]{2}[A-Z0-9]{9}[0-9]', value):
        return False
    digits = ''.join(str(ord(c)-55) if c.isalpha() else c for c in value)
    numbers = [int(c) for c in digits[::-1]]
    return sum(n if i % 2 == 0 else (2*n)//10+(2*n)%10 for i,n in enumerate(numbers)) % 10 == 0


def asset_id(asset):
    return '|'.join(asset[k] for k in ('isin','exchange','ticker','trading_currency'))


def load_catalog(path):
    catalog = json.loads(Path(path).read_text())
    if catalog.get('schema_version') != 1 or not isinstance(catalog.get('assets'), list) or not catalog['assets']:
        raise ValueError('Expected schema_version=1 and a nonempty assets list')
    seen_isin, seen_symbol = set(), set()
    for asset in catalog['assets']:
        for field in ('isin','name','exposure','exchange','ticker','provider_symbol',
                      'trading_currency','fund_currency','distribution_policy','source','reviewed_on'):
            if not isinstance(asset.get(field), str) or not asset[field].strip():
                raise ValueError(f'Missing catalogue field: {field}')
        if not valid_isin(asset['isin']):
            raise ValueError(f"Invalid ISIN checksum: {asset['isin']}")
        if any('|' in asset[k] for k in ('exchange','ticker','trading_currency')):
            raise ValueError('Asset ID components cannot contain |')
        if not re.fullmatch(r'[A-Za-z0-9._^=-]+',asset['provider_symbol']):
            raise ValueError('Unsafe provider symbol')
        if any(not re.fullmatch(r'[A-Z]{3}',asset[k]) for k in ('trading_currency','fund_currency')):
            raise ValueError('Expected ISO-style currency codes')
        kind=asset.get('product_type','ETF')
        if kind not in ('ETF','ETC'):
            raise ValueError('Supported product types are ETF and ETC')
        policies=('Accumulating','Distributing') if kind=='ETF' else ('NoIncome',)
        if asset['distribution_policy'] not in policies:
            raise ValueError('Declare distribution_policy explicitly')
        if kind=='ETC' and asset.get('replication') not in ('physical_metal','futures_index'):
            raise ValueError('ETC must declare physical_metal or futures_index exposure')
        if asset.get('leverage',1)!=1 or asset.get('inverse',False):
            raise ValueError('Leveraged/inverse instruments are not supported')
        if type(asset.get('enabled',True)) is not bool:
            raise ValueError('enabled must be boolean')
        source = urlparse(asset['source'])
        if source.scheme != 'https' or not source.netloc:
            raise ValueError('An HTTPS official metadata source is required')
        if date.fromisoformat(asset['reviewed_on']) > date.today():
            raise ValueError('Metadata review cannot be in the future')
        if asset['isin'] in seen_isin or asset['provider_symbol'] in seen_symbol:
            raise ValueError('Duplicate ISIN or provider mapping: choose one listing per fund')
        seen_isin.add(asset['isin']); seen_symbol.add(asset['provider_symbol'])
    return catalog


def following_month(month):
    return date(month.year + (month.month == 12),month.month % 12 + 1,1)


def months_between(start,end):
    month=start.replace(day=1)
    while month <= end.replace(day=1):
        yield month
        month=following_month(month)


def weekdays_between(left,right):
    # Heuristic only: not an exchange holiday calendar.
    count=0; day=left+timedelta(days=1)
    while day < right:
        count += day.weekday()<5
        day += timedelta(days=1)
    return count


def boundaries(bars,max_delay=7):
    result={}
    for day in sorted(bars):
        month=day.replace(day=1)
        if month not in result and (day-month).days<=max_delay:
            result[month]=day
    return result


def inspect_rows(rows,start,end,*,max_gap_weekdays=5,max_daily_move=.25,max_flat_run=20):
    """Audit only [start,end). Large moves need review; never winsorize/impute."""
    selected=[]
    for raw in rows:
        day=date.fromisoformat(str(raw['date'])[:10])
        if start<=day<end:
            selected.append(raw)
    issues=[]
    if not selected:
        return {},{'sessions':0,'issues':[{'code':'no_prices'}]}
    if any('dividend' not in row or 'split_ratio' not in row for row in selected):
        issues.append({'code':'corporate_action_fields_missing'})
    try:
        bars=normalize(selected)
    except (ValueError,TypeError,KeyError,OverflowError) as exc:
        return {},{'sessions':len(selected),'issues':[{'code':'invalid_prices','detail':str(exc)}]}
    days=list(bars); prices=[bars[d]['close'] for d in days]
    if any(row['dividend']!=0 or row['split'] not in (0,1) for row in bars.values()):
        issues.append({'code':'corporate_action_requires_ledger'})
    run=1; largest_flat=1; returns=[]
    for left,right in zip(days,days[1:]):
        gap=weekdays_between(left,right)
        if gap>max_gap_weekdays:
            issues.append({'code':'weekday_gap','from':str(left),'to':str(right),'missing_weekdays':gap})
        change=bars[right]['close']/bars[left]['close']-1
        returns.append(change)
        if abs(change)>max_daily_move:
            issues.append({'code':'large_daily_move_review','date':str(right),'return':change})
        run=run+1 if bars[right]['close']==bars[left]['close'] else 1
        largest_flat=max(largest_flat,run)
    if largest_flat>max_flat_run:
        issues.append({'code':'flat_prices_review','consecutive_observations':largest_flat})
    if len(prices)>1 and statistics.pvariance(prices)==0:
        issues.append({'code':'zero_price_variance'})
    return bars,{'sessions':len(bars),'first_price':str(days[0]),'last_price':str(days[-1]),
                 'largest_flat_run':largest_flat,'issues':issues}


def acquire(asset,start,end,cache,*,offline=False,refresh=False,fetcher=None):
    """Legacy caches replayed; refreshes stored by content hash, never overwrite originals."""
    symbol=asset['provider_symbol']
    path=Path(cache)/f'{symbol}_{start}_{end}.json'
    if path.exists() and not refresh:
        payload=json.loads(path.read_text())
    elif offline:
        raise FileNotFoundError(f'No replay cache for {symbol}')
    else:
        rows=(fetcher or fetch_bars)(symbol,str(start),str(end))
        payload={'symbol':symbol,'start':str(start),'end':str(end),
                 'retrieved_on':str(date.today()),'provider':'OpenBB openbb-yfinance','bars':rows}
        content=json.dumps(payload,default=str,sort_keys=True,allow_nan=False)
        fingerprint=hashlib.sha256(content.encode()).hexdigest()[:16]
        # A refreshed snapshot never changes a cache used by an earlier experiment.
        if refresh:
            path=path.with_name(path.stem+'_'+fingerprint+'.json')
        path.parent.mkdir(parents=True,exist_ok=True)
        if not path.exists():
            temporary=path.with_suffix('.tmp'); temporary.write_text(content); temporary.replace(path)
    if (payload.get('symbol'),payload.get('start'),payload.get('end'))!=(symbol,str(start),str(end)):
        raise ValueError('Cache request identity differs from catalogue/request')
    if not isinstance(payload.get('bars'),list):
        raise ValueError('Invalid cache bars')
    retrieved=date.fromisoformat(payload['retrieved_on'])
    if retrieved>date.today():
        raise ValueError('Future cache retrieval date')
    return payload['bars'],{'asset_id':asset_id(asset),'symbol':symbol,'cache':str(path.resolve()),
        'retrieved_on':str(retrieved),'cache_sha256':digest(path),'provider':payload.get('provider','unspecified')}


def audit_asset(asset,rows,start,end,cutoff,evaluation_end,policy,min_training_months):
    training,train=inspect_rows(rows,start,cutoff,**policy)
    evaluation,ev=inspect_rows(rows,cutoff,end,**policy)
    reasons=[]
    train_bounds=boundaries(training)
    pairs=[month for month,day in train_bounds.items() if following_month(month) in train_bounds
           and train_bounds[following_month(month)]+timedelta(days=1)<cutoff]
    if len(pairs)<min_training_months:
        reasons.append('insufficient_training_months')
    reasons.extend(item['code'] for item in train['issues'])
    if training:
        if weekdays_between(max(training),cutoff)>policy['max_gap_weekdays']:
            reasons.append('stale_training_prices')
        first=next(iter(train_bounds),None)
        if first:
            absent=[str(m)[:7] for m in months_between(first,cutoff-timedelta(days=1)) if m not in train_bounds]
            if absent:
                reasons.append('missing_training_boundary'); train['missing_boundary_months']=absent
    required=list(months_between(cutoff,evaluation_end))
    eval_bounds=boundaries(evaluation)
    missing=[str(m)[:7] for m in required if m not in eval_bounds]
    if missing:
        ev['issues'].append({'code':'missing_evaluation_boundary','months':missing})
    train['usable_training_months']=len(pairs)
    # Cutoff admissibility is independent of observed evaluation-period failures.
    return {'asset_id':asset_id(asset),'ticker':asset['ticker'],'name':asset['name'],'exposure':asset['exposure'],
        'selection_status':'eligible' if not reasons else 'excluded',
        'selection_reasons':sorted(set(reasons)),'training':train,'evaluation':ev,
        'evaluation_status':'pass' if not ev['issues'] else 'blocked'}, {**training,**evaluation}


def run(catalog_path,*,start,end,cutoff,evaluation_end,cache,output,
        currency='EUR',min_training_months=36,max_gap_weekdays=5,max_daily_move=.25,
        max_flat_run=20,offline=False,refresh=False,fetcher=None,requested_assets=None,selection_sha256=None):
    if not (start<cutoff<=evaluation_end<end<=date.today()+timedelta(days=1)):
        raise ValueError('Expected download_start < cutoff <= evaluation_end_boundary < download_end <= tomorrow')
    if cutoff.day!=1 or evaluation_end.day!=1:
        raise ValueError('Cutoff and evaluation end boundary must be first-of-month dates')
    if (not re.fullmatch(r'[A-Z]{3}',currency) or min_training_months<1 or max_gap_weekdays<0
        or not math.isfinite(max_daily_move) or max_daily_move<=0 or max_flat_run<2):
        raise ValueError('Invalid audit thresholds/currency')
    if offline and refresh:
        raise ValueError('Offline replay cannot refresh prices')
    catalog=load_catalog(catalog_path)
    if requested_assets is not None:
        known={asset_id(a) for a in catalog['assets']}
        if not requested_assets or len(set(requested_assets))!=len(requested_assets) or not set(requested_assets)<=known:
            raise ValueError('Requested assets must be distinct known catalogue asset IDs')
    policy={'max_gap_weekdays':max_gap_weekdays,'max_daily_move':max_daily_move,'max_flat_run':max_flat_run}
    reports=[]; selected=[]; series={}; sources=[]
    for asset in catalog['assets']:
        ident=asset_id(asset)
        if requested_assets is not None and ident not in requested_assets:
            continue
        base={'asset_id':ident,'ticker':asset['ticker'],'name':asset['name'],'exposure':asset['exposure'],
              'product_type':asset.get('product_type','ETF'),'replication':asset.get('replication')}
        reason=('disabled' if not asset.get('enabled',True) else
                'fx_conversion_required' if asset['trading_currency']!=currency else
                'distribution_history_ledger_required' if asset.get('historical_distributions',False) else
                'distribution_ledger_required' if asset['distribution_policy'] not in ('Accumulating','NoIncome') else None)
        if reason:
            reports.append({**base,'selection_status':'excluded','selection_reasons':[reason],'evaluation_status':'not_checked'})
            continue
        try:
            rows,source=acquire(asset,start,end,cache,offline=offline,refresh=refresh,fetcher=fetcher)
            result,bars=audit_asset(asset,rows,start,end,cutoff,evaluation_end,policy,min_training_months)
            source.update(product_type=asset.get('product_type','ETF'),replication=asset.get('replication'))
            result.update(product_type=asset.get('product_type','ETF'),replication=asset.get('replication'))
            result['source']=source
            reports.append(result)
            if result['selection_status']=='eligible':
                selected.append(ident); series[ident]=bars; sources.append({**source,'sessions':len(bars)})
        except Exception as exc:
            # One provider outage must not conceal the other candidates' diagnostics.
            reports.append({**base,'selection_status':'unavailable','selection_reasons':['acquisition_or_cache_error'],
                            'error_type':type(exc).__name__,'error':str(exc)[:300],'evaluation_status':'not_checked'})
    common=[]; common_bounds={}; joint_errors=[]; returns=[]
    if requested_assets is not None and set(selected)!=set(requested_assets):
        joint_errors.append('explicit_user_choice_not_admissible')
    if any(r['selection_status']=='unavailable' for r in reports):
        joint_errors.append('candidate_acquisition_incomplete')
    if not selected:
        joint_errors.append('no_eligible_assets')
    elif any(r['evaluation_status']!='pass' for r in reports if r['asset_id'] in selected):
        joint_errors.append('selected_asset_has_evaluation_quality_failure')
    else:
        common=sorted(set.intersection(*(set(series[ident]) for ident in selected)))
        common_bounds=boundaries(dict.fromkeys(common))
        if not common:
            joint_errors.append('no_common_sessions')
        else:
            # No change to requested test dates and no silent shortening of training.
            first_common=common[0].replace(day=1)
            if (common[0]-first_common).days>7: first_common=following_month(first_common)
            missing=[str(m)[:7] for m in months_between(first_common,evaluation_end) if m not in common_bounds]
            if missing: joint_errors.append({'missing_common_boundaries':missing})
            gaps=[{'from':str(a),'to':str(b)} for a,b in zip(common,common[1:])
                  if weekdays_between(a,b)>max_gap_weekdays]
            if gaps: joint_errors.append({'common_session_gaps':gaps})
            for month,day in sorted(common_bounds.items()):
                next_day=common_bounds.get(following_month(month))
                if next_day is None: continue
                for ident in selected:
                    returns.append({'return_month':str(month)[:7],'asset_id':ident,
                        'available_on':str(next_day+timedelta(days=1)),
                        'total_return':series[ident][next_day]['close']/series[ident][day]['close']-1})
            common_training={r['return_month'] for r in returns if date.fromisoformat(r['available_on'])<cutoff}
            if len(common_training)<min_training_months:
                joint_errors.append('insufficient_common_training_months')
            if any(m not in common_bounds for m in months_between(cutoff,evaluation_end)):
                joint_errors.append('requested_evaluation_horizon_not_covered')
    ready=not joint_errors
    request={'download_start':str(start),'download_end_exclusive':str(end),'selection_cutoff':str(cutoff),
        'evaluation_end_boundary':str(evaluation_end),'currency':currency,'min_training_months':min_training_months,**policy}
    if requested_assets is not None:
        request['requested_assets']=list(requested_assets)
    if selection_sha256 is not None:
        request['selection_manifest_sha256']=selection_sha256
    cohort={'schema_version':1,'engine_version':VERSION,'catalog_sha256':digest(catalog_path),'request':request,
        'selection_basis':'pre-cutoff prices only; present-day manually sourced metadata, not a point-in-time universe',
        'selected_assets':selected,
        'selection_price_sha256':{ident:hashlib.sha256(json.dumps(
            [(str(d),v) for d,v in sorted(series[ident].items()) if d<cutoff],sort_keys=True).encode()).hexdigest() for ident in selected}}
    report={'schema_version':1,'engine_version':VERSION,'request':request,'catalog_sha256':digest(catalog_path),
        'ready_for_research':ready,'selected_assets':selected,'assets':reports,
        'common_sessions':len(common),'common_first_session':str(common[0]) if common else None,
        'common_last_session':str(common[-1]) if common else None,'joint_errors':joint_errors,
        'limitations':['Latest provider price history, not archived historical price vintages',
            'ISIN/listing mapping is manually documented in catalogue; not independently certified by price provider',
            'Weekday gaps are heuristics, not certified exchange-calendar coverage',
            'No imputation, FX assumptions, dividends/split ledger, tariff or historical bid/ask inference',
            'Current metadata/universe choices do not establish survivorship-bias-free selection',
            'Data eligibility is not broker availability, investment suitability, or optimizer scalability approval']}
    provenance={'sources':sources if ready else [],'ready_for_research':ready,'fixed_assets':selected,
        'catalog_sha256':digest(catalog_path),'request':request,
        'vintage_warning':'Latest provider history; historical revisions cannot be reconstructed',
        'execution_warning':'No observed bid/ask or broker fees acquired; no trading scenario generated',
        'ongoing_cost_policy':'ETF expenses embedded in price performance; do not subtract TER twice',
        'return_availability_policy':'First common close to next common monthly boundary; available the following day'}
    output=Path(output); output.mkdir(parents=True,exist_ok=True)
    for filename,value in [('admissibility_report.json',report),('selected_universe.json',cohort),('market_provenance.json',provenance)]:
        path=output/filename; temporary=path.with_suffix('.tmp')
        temporary.write_text(json.dumps(value,indent=2,allow_nan=False)+'\n'); temporary.replace(path)
    with (output/'admissibility_summary.csv').open('w',newline='') as stream:
        writer=csv.DictWriter(stream,fieldnames=['asset_id','exposure','selection_status','selection_reasons','training_months','evaluation_status'])
        writer.writeheader()
        for r in reports:
            writer.writerow({**{k:r[k] for k in ('asset_id','exposure','selection_status','evaluation_status')},
                'selection_reasons':';'.join(r['selection_reasons']),'training_months':r.get('training',{}).get('usable_training_months',0)})
    # A blocked run replaces any previous output with an empty data file: no stale usable exports.
    with (output/'etf_monthly_vintages.csv').open('w',newline='') as stream:
        writer=csv.DictWriter(stream,fieldnames=['return_month','asset_id','available_on','total_return']); writer.writeheader()
        if ready: writer.writerows(returns)
    return report


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--catalog',type=Path,default=ROOT/'config/etf_candidates.json')
    parser.add_argument('--download-start',type=date.fromisoformat,default=date(2010,1,1))
    parser.add_argument('--download-end',type=date.fromisoformat,default=date(2026,11,5))
    parser.add_argument('--selection-cutoff',type=date.fromisoformat,default=date(2023,11,1))
    parser.add_argument('--evaluation-end',type=date.fromisoformat,default=date(2026,11,1),help='Final valuation boundary, not last investment month')
    parser.add_argument('--currency',default='EUR')
    parser.add_argument('--min-training-months',type=int,default=36)
    parser.add_argument('--max-gap-weekdays',type=int,default=5)
    parser.add_argument('--max-daily-move',type=float,default=.25)
    parser.add_argument('--max-flat-run',type=int,default=20)
    parser.add_argument('--cache',type=Path,default=ROOT/'data/raw/openbb_bars')
    parser.add_argument('--output-dir',type=Path,default=ROOT/'data/processed/expanded_etf')
    parser.add_argument('--selection',type=Path,help='Selection JSON from src.portfolio.universe_selection')
    parser.add_argument('--offline',action='store_true')
    parser.add_argument('--refresh',action='store_true')
    args=parser.parse_args()
    try:
        requested=None
        if args.selection:
            selection=json.loads(args.selection.read_text())
            if selection.get('catalog_sha256')!=digest(args.catalog):
                raise ValueError('Selection catalogue hash differs: rebuild selection explicitly')
            requested=selection['selected_assets']
        report=run(args.catalog,start=args.download_start,end=args.download_end,cutoff=args.selection_cutoff,
            evaluation_end=args.evaluation_end,cache=args.cache,output=args.output_dir,currency=args.currency,
            min_training_months=args.min_training_months,max_gap_weekdays=args.max_gap_weekdays,
            max_daily_move=args.max_daily_move,max_flat_run=args.max_flat_run,offline=args.offline,refresh=args.refresh,requested_assets=requested,selection_sha256=digest(args.selection) if args.selection else None)
    except (OSError,ValueError,TypeError,KeyError) as exc:
        parser.exit(2,f'Cannot audit ETF universe: {exc}\n')
    for row in report['assets']:
        reasons=', '.join(row['selection_reasons']) or 'pre-cutoff checks passed'
        print(f"{row['ticker']:8} {row['selection_status']:12} evaluation={row['evaluation_status']:12} {reasons}")
    print(f"Fixed cohort: {len(report['selected_assets'])}; ready for research: {report['ready_for_research']}")
    print(f'Report: {args.output_dir / "admissibility_report.json"}')
    return 0 if report['ready_for_research'] else 2


if __name__=='__main__':
    raise SystemExit(main())
