"""Validate user-supplied executable orders against broker evidence and live quotes.

Does not submit orders or infer instrument availability/fractional increments.
"""
import argparse
from datetime import datetime,timezone
from decimal import Decimal
import json
from pathlib import Path
from ..brokers.documented_terms import quote as fee_quote
from ..data_collection.etf_universe_pipeline import asset_id,load_catalog
from .personalized_allocation import load_profile,risk_constraints
from .profile_walk_forward import dump
import numpy as np

ROOT=Path(__file__).resolve().parents[2]
D=lambda x:Decimal(str(x))


def timestamp(value):
    parsed=datetime.fromisoformat(value.replace('Z','+00:00'))
    if parsed.tzinfo is None:raise ValueError('Timezone-aware timestamps required')
    return parsed.astimezone(timezone.utc)


def preflight(request,*,catalog_path,profiles_path,terms_path):
    errors=[];executed=[]
    try:
        when=timestamp(request['as_of']);day=when.date()
        by_id={asset_id(a):a for a in load_catalog(catalog_path)['assets']}
        p=load_profile(profiles_path,request['profile'],request.get('gamma'))
        account=request['account'];cash=D(account['cash'])
        if account['currency']!='EUR' or cash<0 or not cash.is_finite():raise ValueError('Invalid EUR account cash')
        positions={a:D(q) for a,q in account['positions'].items()}
        if any(not q.is_finite() or q<0 or a not in by_id for a,q in positions.items()):raise ValueError('Invalid holdings')
        quotes=request['quotes'];capabilities=request['capabilities'];before=dict(positions);initial_cash=cash
        def check_quote(ident):
            q=quotes[ident];age=(when-timestamp(q['timestamp'])).total_seconds()
            if not 0<=age<=request.get('max_quote_age_seconds',60):raise ValueError('Stale/future quote')
            if q['currency']!='EUR' or not q.get('source'):raise ValueError('Explicit EUR bid/ask and source required; no FX inference')
            bid,ask=D(q['bid']),D(q['ask'])
            if not bid.is_finite() or not ask.is_finite() or not 0<bid<=ask:raise ValueError('Invalid bid/ask')
            return bid,ask,(bid+ask)/2
        for ident,q in positions.items():
            if q>0:check_quote(ident)
        initial_equity=cash+sum(q*check_quote(a)[2] for a,q in positions.items() if q>0)
        fees=D(0);spread=D(0)
        orders=list(request['orders'])
        # Preserve the supplied execution sequence; do not assume future sales fund earlier buys.
        for order in orders:
            ident=order['asset_id'];quantity=D(order['quantity']);side=order['side']
            if ident not in by_id or not quantity.is_finite() or quantity<=0 or side not in ('BUY','SELL','PAC_INITIAL','PAC_RECURRING','PAC_SELL'):
                raise ValueError('Invalid explicit order')
            cap=capabilities[ident]
            if cap.get('available') is not True or not cap.get('source'):raise ValueError('Broker availability not verified')
            checked=timestamp(cap['checked_at'])
            if not 0<=(when-checked).total_seconds()<=30*86400:raise ValueError('Capability evidence expired/future')
            if cap['broker']!=request['broker'] or cap['venue']!=order['venue']:raise ValueError('Capability venue/broker mismatch')
            step=D(cap['buy_step'] if side in ('BUY','PAC_INITIAL','PAC_RECURRING') else cap['sell_step'])
            minimum=D(cap['minimum_quantity'])
            if step<=0 or minimum<0 or quantity<minimum or quantity%step!=0:raise ValueError('Quantity violates documented increment/minimum')
            bid,ask,mid=check_quote(ident)
            buy=side in ('BUY','PAC_INITIAL','PAC_RECURRING');price=ask if buy else bid
            value=quantity*price
            if value<D(cap['minimum_order_value']):raise ValueError('Order below broker minimum value')
            fee=fee_quote(terms_path,broker=request['broker'],plan=request['plan'],venue=order['venue'],order_type=side,
                notional=value,currency='EUR',as_of=day,product_type=by_id[ident].get('product_type','ETF'),
                context=order.get('tariff_context',{}))
            # Third-party/annual costs must be supplied, not silently counted as zero.
            missing=set(fee['excluded_costs'])-{'spread','product_costs','taxes'}
            extras=order.get('additional_costs',{})
            if any(k not in extras for k in missing):raise ValueError('Missing additional cost evidence: '+','.join(sorted(missing-set(extras))))
            additional=D(0)
            for k,extra in extras.items():
                amount=D(extra['amount'])
                if amount<0 or not amount.is_finite() or not extra.get('source'):raise ValueError('Invalid additional cost evidence')
                additional+=amount
            commission=D(fee['order_fee'])+additional
            if not buy and quantity>positions.get(ident,D(0)):raise ValueError('Sell exceeds holdings')
            cash+=-value-commission if buy else value-commission
            if cash<0:raise ValueError('Negative intermediate cash')
            positions[ident]=positions.get(ident,D(0))+(quantity if buy else -quantity)
            fees+=commission;spread+=quantity*(ask-mid if buy else mid-bid)
            executed.append({**order,'execution_price':str(price),'value':str(value),'commission':str(commission),'tariff':fee})
        active=[a for a,q in positions.items() if q>0]
        final_values={a:positions[a]*check_quote(a)[2] for a in active}
        final_equity=cash+sum(final_values.values())
        if final_equity<=0:raise ValueError('No remaining equity')
        upper,A,b=risk_constraints([by_id[a] for a in active],p,request.get('max_weight',.65))
        weights=np.array([float(final_values[a]/final_equity) for a in active])
        if np.any(weights>upper+1e-10) or np.any(A@weights>b+1e-10):raise ValueError('Final profile/weight constraints violated')
        limit=D(request.get('technical_cash_limit',0))
        if limit<0 or cash>limit or cash/final_equity>D('.01'):
            raise ValueError('Technical residual exceeds explicit user limit or 1% research policy cap')
        if abs(initial_equity-final_equity-fees-spread)>D('.0000001'):raise RuntimeError('Accounting reconciliation failed')
        return {'status':'validated_proposal_not_submitted','broker':request['broker'],'orders':executed,
            'positions_before':{a:str(q) for a,q in before.items()},'positions_after':{a:str(q) for a,q in positions.items()},
            'cash_before':str(initial_cash),'technical_cash_after':str(cash),'strategic_cash_target':0,
            'commission_and_extra_costs':str(fees),'spread_cost':str(spread),'equity_before':str(initial_equity),
            'equity_after':str(final_equity),'limitations':['Quotes and capability evidence are supplied by caller, not authenticated through a broker connection',
                'Tax calculation excluded; no order sent and no guarantee of fill at supplied quote']}
    except (ValueError,KeyError,TypeError,ArithmeticError,RuntimeError) as exc:
        return {'status':'blocked','reason':str(exc),'orders_requested':request.get('orders',[]),'no_orders_submitted':True}


def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--request',type=Path,required=True)
    p.add_argument('--catalog',type=Path,default=ROOT/'config/investment_catalog.json')
    p.add_argument('--profiles',type=Path,default=ROOT/'config/risk_profiles.json')
    p.add_argument('--terms',type=Path,default=ROOT/'config/broker_terms.json')
    p.add_argument('--output',type=Path,required=True);a=p.parse_args()
    result=preflight(json.loads(a.request.read_text()),catalog_path=a.catalog,profiles_path=a.profiles,terms_path=a.terms)
    dump(result,a.output);print(result['status'],result.get('reason',''));return 2 if result['status']=='blocked' else 0


if __name__=='__main__':raise SystemExit(main())
