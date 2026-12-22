"""Non-destructive data review, explicit corporate-action conventions and cash ledger."""
import argparse
import csv
from datetime import date
from decimal import Decimal
import hashlib
import json
from pathlib import Path
from .openbb_market_collector import normalize

ROOT=Path(__file__).resolve().parents[2]


def total_return_index(raw,*,price_basis):
    if price_basis not in ('split_adjusted','unadjusted'):raise ValueError('Declare price basis; do not guess split adjustment')
    bars=normalize(raw);wealth=1.;previous=None;result=[]
    for day,row in bars.items():
        ratio=row['split'] or 1
        if ratio!=1 and row['dividend']!=0 and price_basis=='unadjusted':
            raise ValueError('Simultaneous split/dividend needs an explicit per-share dividend basis')
        if previous is not None:
            factor=(row['close']+row['dividend'])/previous if price_basis=='split_adjusted' else (ratio*row['close']+row['dividend'])/previous
            wealth*=factor
        result.append({'date':str(day),'total_return_index':wealth,'close':row['close']})
        previous=row['close']
    return {'price_basis':price_basis,'dividend_convention':'ex-date reinvestment for statistical returns, not cash available for trading',
            'points':result,'usable_as_broker_cash_ledger':False}


class CashLedger:
    def __init__(self,cash,positions):
        self.cash=Decimal(str(cash));self.positions={a:Decimal(str(q)) for a,q in positions.items()};self.events=[];self.seen=set()
        if self.cash<0 or not self.cash.is_finite() or any(q<0 or not q.is_finite() for q in self.positions.values()):raise ValueError('Invalid account')
    def apply(self,event,as_of):
        ident=event['event_id']
        if ident in self.seen:raise ValueError('Corporate action already applied')
        day=date.fromisoformat(str(as_of));available=date.fromisoformat(event['available_on'])
        if not event.get('source'):raise ValueError('Corporate action source required')
        if available>day:raise ValueError('Event not yet known')
        if event['type']=='split':
            effective=date.fromisoformat(event['effective_on'])
            if effective>day:raise ValueError('Split not effective')
            ratio=Decimal(str(event['ratio']))
            if ratio<=0 or not ratio.is_finite():raise ValueError('Invalid split ratio')
            self.positions[event['asset_id']]=self.positions.get(event['asset_id'],Decimal(0))*ratio
        elif event['type']=='dividend_payment':
            payment=date.fromisoformat(event['payment_on'])
            if payment>day:raise ValueError('Dividend not payable yet; no ex-date cash borrowing')
            if event['currency']!='EUR':raise ValueError('Dividend FX requires explicit conversion evidence')
            # Entitled quantity is recorded at the actual record date, not today's holdings.
            quantity=Decimal(str(event['entitled_quantity']));per_share=Decimal(str(event['amount_per_share']))
            if quantity<0 or per_share<0 or not quantity.is_finite() or not per_share.is_finite():raise ValueError('Invalid dividend entitlement')
            self.cash+=quantity*per_share
        else:raise ValueError('Unsupported corporate action')
        self.seen.add(ident);self.events.append(event)
        return {'cash':str(self.cash),'positions':{a:str(q) for a,q in self.positions.items()},'events':self.events}


def review(audit):
    queue=[]
    for asset in audit['assets']:
        reasons=list(asset['selection_reasons'])
        issues=[*asset.get('training',{}).get('issues',[]),*asset.get('evaluation',{}).get('issues',[])]
        if reasons or issues:
            queue.append({'asset_id':asset['asset_id'],'reasons':reasons,'issues':issues,
                'source':asset.get('source'),'resolution_status':'unresolved_no_automatic_imputation',
                'next_action':'Obtain independent same-listing prices or documented corporate actions; do not relax thresholds to improve performance'})
    return {'schema_version':1,'unresolved_count':len(queue),'queue':queue,
        'ready_for_production':not queue,'policy':'Original prices/caches preserved; no automatic deletion, interpolation or review approval'}


def reconcile(cache_path,reference_csv,*,source,isin,provider_symbol,tolerance=.0001):
    if not source.startswith('https://'):raise ValueError('Independent source URL required')
    payload=json.loads(Path(cache_path).read_text())
    if payload['symbol']!=provider_symbol:raise ValueError('Reference listing identity mismatch')
    local=normalize(payload['bars']);references={}
    with Path(reference_csv).open(newline='') as stream:
        for r in csv.DictReader(stream):
            if r['isin']!=isin or r['provider_symbol']!=provider_symbol:raise ValueError('Reference ISIN/listing mismatch')
            day=date.fromisoformat(r['date']);value=Decimal(r['close'])
            if day in references or not value.is_finite() or value<=0:raise ValueError('Invalid reference prices')
            references[day]=value
    differences=[]
    for day,value in sorted(references.items()):
        original=local.get(day,{}).get('close')
        error=abs(Decimal(str(original))/value-1) if original is not None else None
        if error is None or error>Decimal(str(tolerance)):
            differences.append({'date':str(day),'provider_close':original,'reference_close':str(value),'relative_difference':str(error) if error is not None else None})
    return {'status':'requires_review' if differences else 'matched_reference','differences':differences,'source':source,
            'cache_sha256':hashlib.sha256(Path(cache_path).read_bytes()).hexdigest(),
            'reference_sha256':hashlib.sha256(Path(reference_csv).read_bytes()).hexdigest(),'prices_modified':False}


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--audit',type=Path,default=ROOT/'data/processed/investment_catalog_audit/admissibility_report.json')
    p.add_argument('--output',type=Path,default=ROOT/'data/processed/backend_validation/data_review.json')
    a=p.parse_args();r=review(json.loads(a.audit.read_text()));a.output.parent.mkdir(parents=True,exist_ok=True)
    a.output.write_text(json.dumps(r,indent=2)+'\n');print('Unresolved data cases:',r['unresolved_count']);print(a.output)
    return 0


if __name__=='__main__':raise SystemExit(main())
