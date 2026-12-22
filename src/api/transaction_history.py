"""Auditable historical model transactions, never a personal broker statement."""
import csv
from io import StringIO
import math
from pathlib import Path
import json
from ..data_collection.etf_universe_pipeline import digest

FIELDS=('sequence','date','asset_id','ticker','side','quantity_model_units','mid_price_eur',
        'execution_price_eur','midpoint_value_eur','execution_value_eur','commission_eur',
        'spread_cost_eur','fx_cost_eur','total_cost_eur','cash_flow_eur')


def build_history(report,raw):
    if report.get('status')!='ok' or raw.get('status')!='ok':raise ValueError('Successful saved strategy required')
    ids=report['strategy']['assets']
    if ids!=raw['selection']['selected_assets']:raise ValueError('History universe differs from saved proposal')
    quotes={};case=report['result'];rows=[];months=[]
    tolerance=max(1e-7,float(case['capital'])*1e-9)
    def price(ident,day):
        if ident not in quotes:
            source=raw['source']['price_sources'][ident];path=Path(source['cache']);sha=digest(path)
            if sha!=source['cache_sha256'] or sha!=report['source']['price_cache_sha256'][ident]:raise ValueError('Historical quote archive changed')
            payload=json.loads(path.read_text())
            if payload['symbol']!=source['symbol']:raise ValueError('Historical quote symbol mismatch')
            quotes[ident]={str(r['date'])[:10]:float(r['close']) for r in payload['bars']}
        value=quotes[ident][day]
        if not math.isfinite(value) or value<=0:raise ValueError('Missing valid historical quote')
        return value
    previous=''
    for decision in case['decisions']:
        day=decision['date']
        if day<=previous:raise ValueError('Unordered or duplicate historical decisions')
        previous=day;monthly=[]
        for order in decision['orders']:
            ident=order['asset_id']
            if ident not in ids or order['side'] not in ('BUY','SELL'):raise ValueError('Unknown historical instrument or side')
            mid=float(order['midpoint_value']);execution=float(order['execution_value']);commission=float(order['commission']);spread=float(order['spread_cost']);fx=float(order['fx_cost']);flow=float(order['cash_flow'])
            if not all(math.isfinite(v) for v in (mid,execution,commission,spread,fx,flow)) or min(mid,execution)<=0 or min(commission,spread,fx)<0:raise ValueError('Invalid historical order amounts')
            expected=(-execution if order['side']=='BUY' else execution)-commission-fx
            if abs(flow-expected)>tolerance or abs(abs(execution-mid)-spread)>tolerance:raise ValueError('Historical order accounting mismatch')
            quote=price(ident,day);quantity=mid/quote
            row={'sequence':len(rows)+1,'date':day,'asset_id':ident,'ticker':ident.split('|')[2],
                 'side':order['side'],'quantity_model_units':quantity,'mid_price_eur':quote,
                 'execution_price_eur':execution/quantity,'midpoint_value_eur':mid,'execution_value_eur':execution,
                 'commission_eur':commission,'spread_cost_eur':spread,'fx_cost_eur':fx,
                 'total_cost_eur':commission+spread+fx,'cash_flow_eur':flow}
            rows.append(row);monthly.append(row)
        cost=sum(r['total_cost_eur'] for r in monthly)
        if abs(cost-float(decision['cost']))>tolerance:raise ValueError('Monthly history cost mismatch')
        months.append({'month':decision['month'],'date':day,'decision':decision['decision'],'orders':len(monthly),
                       'volume_eur':sum(r['execution_value_eur'] for r in monthly),'cost_eur':cost,
                       'model_status':decision.get('model_status'),'reason':decision.get('reason')})
    totals={'orders':len(rows),'volume_eur':sum(r['execution_value_eur'] for r in rows),
            'buy_volume_eur':sum(r['execution_value_eur'] for r in rows if r['side']=='BUY'),
            'sell_volume_eur':sum(r['execution_value_eur'] for r in rows if r['side']=='SELL'),
            'commissions_eur':sum(r['commission_eur'] for r in rows),'spread_eur':sum(r['spread_cost_eur'] for r in rows),
            'fx_eur':sum(r['fx_cost_eur'] for r in rows),'total_cost_eur':sum(r['total_cost_eur'] for r in rows)}
    if len(rows)!=case['order_count'] or abs(totals['total_cost_eur']-case['trading_cost'])>tolerance:raise ValueError('History totals do not reconcile with strategy')
    for field,key in (('commissions_eur','commissions'),('spread_eur','spread_cost')):
        if abs(totals[field]-case[key])>tolerance:raise ValueError('History cost breakdown mismatch')
    return {'schema_version':1,'status':'ok','proposal_id':report['proposal_id'],'performance_binding_sha256':report['binding_sha256'],
            'simulation':True,'currency':'EUR','start':report['first_execution'],'end':report['final_valuation'],
            'profile':report['strategy']['profile']['name'],'rows':rows,'months':months,'totals':totals,
            'scope':'Historical walk-forward model transactions; not actual personal account operations or submitted broker orders',
            'units':'Continuous research units derived from each original observed execution-date close; not broker-supported fractions',
            'cost_policy':'Hypothetical commissions, spread and FX from each recorded order; ongoing fund costs embedded in prices, no second deduction'}


def export_csv(rows):
    stream=StringIO(newline='');writer=csv.DictWriter(stream,fieldnames=FIELDS);writer.writeheader()
    writer.writerows({k:r[k] for k in FIELDS} for r in rows)
    return stream.getvalue()
