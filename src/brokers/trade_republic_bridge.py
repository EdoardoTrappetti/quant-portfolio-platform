"""Trade Republic planning bridge: documented fees, explicit missing execution evidence."""
import argparse
from datetime import datetime,timezone
from decimal import Decimal
import json
from pathlib import Path
from .documented_terms import quote
from ..data_collection.etf_universe_pipeline import load_catalog,asset_id,digest
from ..portfolio.execution_preflight import preflight
ROOT=Path(__file__).resolve().parents[2]

def review(allocation,*,as_of,catalog_path,terms_path,execution_sources,order_mode='manual'):
    if allocation.get('status')!='ok':raise ValueError('Successful allocation required')
    if order_mode not in ('manual','pac'):raise ValueError('Unknown execution mode')
    stamp=datetime.fromisoformat(as_of.replace('Z','+00:00'))
    if stamp.tzinfo is None:raise ValueError('Timezone-aware broker review required')
    rules=json.loads((ROOT/'config/trade_republic_execution.json').read_text())
    age=(stamp.date()-datetime.fromisoformat(rules['observed_on']).date()).days
    if not 0<=age<=rules['max_age_days']:
        return {'status':'broker_evidence_unavailable_at_requested_time','broker':'Trade Republic','tariff_coverage_complete':False,'no_orders_submitted':True,'allocation_changed':False,'reason':'Current public execution rules cannot be backdated or used after their freshness limit'}
    assets={asset_id(a):a for a in load_catalog(catalog_path)['assets'] if a.get('enabled',True)}
    sources=json.loads(Path(execution_sources).read_text());result=[];subtotal=Decimal(0)
    if 'orders' not in allocation.get('allocation',{}):
        return {'status':'requires_explicit_model_orders','broker':'Trade Republic','no_orders_submitted':True,'allocation_changed':False}
    for order in allocation['allocation']['orders']:
        ident=order['asset_id'];side=order['side'];a=assets[ident]
        if side not in ('BUY','SELL'):raise ValueError('Unexpected allocation order side')
        notional=Decimal(str(order['execution_value']))
        if not notional.is_finite() or notional<=0:raise ValueError('Invalid model order value')
        typ='PAC_RECURRING' if order_mode=='pac' and side=='BUY' else side
        conditional=typ=='PAC_RECURRING'
        row={'asset_id':ident,'side':side,'planning_order_type':typ,'model_notional':str(notional),
            'notional_basis':'hypothetical execution value from model, not an executable broker quote',
            'documented_fee':None,'fee_conditional_on_pac_eligibility':conditional,
            'missing_execution_evidence':['per_ISIN_broker_availability','current_bid_ask','buy_sell_increments_and_minima','app_order_preview_additional_costs']}
        if conditional:row['missing_execution_evidence']+=['per_ISIN_pac_eligibility','scheduled_execution_date_and_price']
        try:
            rate=quote(terms_path,broker='Trade Republic',plan='standard',venue='BROKER_DEFAULT',order_type=typ,
                notional=notional,currency='EUR',as_of=stamp.date(),product_type=a.get('product_type','ETF'),
                context={'pac_eligible':True} if conditional else {'execution_mode':'broker_default'})
            row['documented_fee']=rate;subtotal+=Decimal(rate['order_fee'])
        except ValueError as exc:row['tariff_issue']=str(exc)
        row['execution_ready']=False;result.append(row)
    return {'schema_version':1,'broker':'Trade Republic','plan':'standard','as_of':as_of,'order_mode':order_mode,
        'status':'requires_execution_evidence' if result else 'hold_no_orders','orders':result,
        'known_fee_subtotal':str(subtotal),'subtotal_is_all_in_cost':False,
        'tariff_coverage_complete':all(r['documented_fee'] is not None for r in result),
        'savings_plan_fee_is_conditional':order_mode=='pac','no_orders_submitted':True,
        'broker_sources_sha256':digest(execution_sources),'public_execution_evidence':[e for e in sources['entries'] if e['broker']=='Trade Republic'],
        'current_public_rules':rules,
        'allocation_changed':False,'strategic_cash_target':0,
        'limitations':['Model values use hypothetical spreads: no live broker quote is inferred',
            'PAC orders are scheduled, not immediate rebalancing at known prices',
            'Additional charges for separate whole/fractional sale instructions require separate orders',
            'Current terms must not be used as historical backtest tariffs','Product costs already embedded in NAV are not charged twice',
            'Taxes and non-EUR FX execution are not priced by this bridge']}

def check_fractional_rules(request):
    """An app preview must corroborate conditional public fractional-market rules."""
    for order in request.get('orders',[]):
        quantity=Decimal(str(order['quantity']))
        if quantity % 1 == 0:continue
        cap=request.get('capabilities',{}).get(order['asset_id'],{})
        if cap.get('fractional_eligible') is not True:raise ValueError('Per-ISIN fractional eligibility required')
        if order.get('order_kind')!='market':raise ValueError('Fractional order requires market execution')
        if order.get('side') in ('BUY','PAC_INITIAL','PAC_RECURRING'):
            q=request.get('quotes',{}).get(order['asset_id'])
            if q and quantity*Decimal(str(q['ask']))<1:raise ValueError('Fractional purchase below one EUR')
        if cap.get('actual_venue')!='LS Exchange' or not cap.get('order_preview_source'):raise ValueError('App routing/order-preview evidence required for fractions')
    return True


def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--allocation',type=Path);p.add_argument('--order-mode',choices=('manual','pac'),default='manual')
    p.add_argument('--as-of');p.add_argument('--execution-request',type=Path)
    p.add_argument('--output',type=Path,default=ROOT/'data/processed/similarity_tr/trade_republic.json')
    a=p.parse_args()
    if a.allocation:path=a.allocation
    else:
        from ..data_collection.fund_evidence_pipeline import latest_allocation
        path=latest_allocation(ROOT/'data/processed/operational_runs')
        if not path:p.error('No allocation available; provide --allocation')
    r=review(json.loads(path.read_text()),as_of=a.as_of or datetime.now(timezone.utc).isoformat(),catalog_path=ROOT/'config/investment_catalog.json',
        terms_path=ROOT/'config/broker_terms.json',execution_sources=ROOT/'config/broker_execution_sources.json',order_mode=a.order_mode)
    r['allocation_source']={'path':str(path.resolve()),'sha256':digest(path)}
    if a.execution_request:
        request=json.loads(a.execution_request.read_text())
        if request.get('broker')!='Trade Republic':p.error('Trade Republic request required')
        try:check_fractional_rules(request)
        except (ValueError,KeyError,ArithmeticError) as exc:
            r['separate_execution_preflight']={'status':'blocked','reason':str(exc),'no_orders_submitted':True}
        else:r['separate_execution_preflight']=preflight(request,catalog_path=ROOT/'config/investment_catalog.json',profiles_path=ROOT/'config/risk_profiles.json',terms_path=ROOT/'config/broker_terms.json')
        r['separate_execution_preflight']['target_matching']='Independent explicit order validation; model target matching is not certified'
    a.output.parent.mkdir(parents=True,exist_ok=True);a.output.write_text(json.dumps(r,indent=2,allow_nan=False)+'\n')
    print('Trade Republic:',r['status'])
    for row in r.get('orders',[]):print(row['asset_id'].split('|')[2],row['planning_order_type'],row['documented_fee']['order_fee']+' EUR' if row['documented_fee'] else 'TARIFFA NON VERIFICATA')
    print('Solo subtotale commissioni note/condizionate:',r.get('known_fee_subtotal','non disponibile'),'EUR; costi totali non certificati');print(a.output)
if __name__=='__main__':main()
