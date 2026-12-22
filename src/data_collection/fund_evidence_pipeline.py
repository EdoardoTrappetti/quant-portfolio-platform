"""Refresh official KIDs/holdings and report exact-security overlaps, including missing coverage."""
import argparse
from datetime import datetime, timezone
from zoneinfo import ZoneInfo
import hashlib
import json
from pathlib import Path
from .fund_holdings_collector import collect, ROOT
from ..etf.catalog_sync import sync
from ..portfolio.lookthrough import analyze


def latest_allocation(directory):
    candidates=[]
    for path in Path(directory).glob('*/run_summary.json'):
        data=json.loads(path.read_text())
        if data.get('status')=='ok':
            target=Path(data['allocation']) if data.get('allocation') else path.parent/'allocation.json'
            if target.is_file():candidates.append((path.stat().st_mtime,str(path),target))
    return max(candidates)[2] if candidates else None


def reports(catalog, holdings, output, *, allocation=None, as_of=None):
    output=Path(output);output.mkdir(parents=True,exist_ok=True)
    when=as_of or datetime.now(timezone.utc).isoformat();assets=json.loads(Path(catalog).read_text())['assets']
    assets=[a for a in assets if a.get('enabled',True)];funds=[a for a in assets if a['product_type']=='ETF']
    ident=lambda a:'|'.join(a[k] for k in ('isin','exchange','ticker','trading_currency'))
    # Equal weights serve only to run pair diagnostics across the catalogue. They are not advice or model weights.
    universe=analyze([{'asset_id':ident(a),'weight':1/len(funds)} for a in funds],holdings,as_of=when)
    universe['purpose']='ETF-universe diagnostics; equal weights are a coverage convention, not a recommended portfolio'
    universe['pair_overlaps'].sort(key=lambda r:-r['known_security_overlap_lower_bound'])
    (output/'universe_overlaps.json').write_text(json.dumps(universe,indent=2,allow_nan=False)+'\n')
    if allocation:
        path=Path(allocation);raw=path.read_bytes();data=json.loads(raw)
        if data.get('as_of') and str(data['as_of'])[:10]>str(when)[:10]:raise ValueError('Allocation is later than diagnostic time')
        result=analyze(data['portfolio'],holdings,as_of=when)
        result['allocation_evidence']={'path':str(path.resolve()),'sha256':hashlib.sha256(raw).hexdigest(),'allocation_as_of':data.get('as_of')}
        result['purpose']='Current holdings diagnostic on supplied weights; does not revise or backdate the allocation decision'
        (output/'portfolio_overlaps.json').write_text(json.dumps(result,indent=2,allow_nan=False)+'\n')
    return universe


def print_summary(output):
    output=Path(output);kids=json.loads((output/'kid_coverage.json').read_text());h=json.loads((output/'holdings_coverage.json').read_text())
    active=[r for r in kids['coverage'] if r['status']!='excluded_instrument'];good=[r for r in active if r['status'] in ('verified_kid','cached_verified_cost')]
    funds=[r for r in h['coverage'] if r['product_type']=='ETF'];acquired=[r for r in funds if r['status']=='acquired']
    print(f'KID verificati/cache: {len(good)}/{len(active)} strumenti attivi')
    print(f'Composizioni complete dalla fonte: {len(acquired)}/{len(funds)} ETF; ETC separati: {len(h["coverage"])-len(funds)}')
    for r in active:
        if r.get('refresh_failed'):print('REFRESH NON RIUSCITO, CACHE VERIFICATA:',r['isin'],r.get('refresh_error',''))
        if r not in good:print('KID DA COMPLETARE:',r['isin'],r['status'],r.get('reason',''))
    for r in funds:
        if r['status']!='acquired':print('HOLDINGS DA COMPLETARE:',r['ticker'],r.get('reason',''))
    print('\nPrincipali sovrapposizioni note per ISIN (date delle fonti possono differire):')
    u=json.loads((output/'universe_overlaps.json').read_text())
    for row in u['pair_overlaps'][:12]:
        print(f"{row['left'].split('|')[2]:8} / {row['right'].split('|')[2]:8} {row['known_security_overlap_lower_bound']:7.2%}")
    path=output/'portfolio_overlaps.json'
    if path.exists():
        p=json.loads(path.read_text());print('\nPortafoglio:',p['allocation_evidence']['path'])
        for k,r in p['dimensions'].items():print(f"{k:10} copertura {r['known_portfolio_weight']:.2%}; non classificato {r['unknown_portfolio_weight']:.2%}")
    print('\nDati mancanti = sconosciuti. I limiti osservati non certificano la diversificazione completa.')
    print('Report:',output.resolve())


def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--refresh',action='store_true',help='Acquire current issuer evidence over HTTPS; default is offline cache verification')
    p.add_argument('--show',action='store_true',help='Display existing reports without network access or changes')
    p.add_argument('--catalog',type=Path,default=ROOT/'config/investment_catalog.json');p.add_argument('--directory',type=Path,default=ROOT/'data/holdings')
    p.add_argument('--output-directory',type=Path,default=ROOT/'data/processed/fund_evidence');p.add_argument('--allocation',type=Path)
    args=p.parse_args();out=args.output_directory
    if args.show:print_summary(out);return
    out.mkdir(parents=True,exist_ok=True);now=datetime.now(ZoneInfo('Europe/Rome'))
    k=sync(args.catalog,ROOT/'data/etf/catalog_metadata.sqlite',as_of=now.date(),documents_dir=ROOT/'data/etf/kid/catalog',refresh=args.refresh)
    (out/'kid_coverage.json').write_text(json.dumps(k,indent=2)+'\n')
    h=collect(args.catalog,args.directory,args.directory/'raw',offline=not args.refresh)
    (out/'holdings_coverage.json').write_text(json.dumps(h,indent=2)+'\n')
    allocation=args.allocation or latest_allocation(ROOT/'data/processed/operational_runs')
    reports(args.catalog,args.directory,out,allocation=allocation,as_of=datetime.now(timezone.utc).isoformat())
    print_summary(out)
if __name__=='__main__':main()
