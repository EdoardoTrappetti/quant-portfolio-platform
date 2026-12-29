"""Broker-specific planning universe and scoped, fixed official order fees.

Public listing, customer confirmation and executable order evidence are distinct.
Explicit fixed and percentage/min/max routes enter the continuous research optimizer.
"""
import argparse
from datetime import date
from decimal import Decimal
import json
from pathlib import Path
import re
from .documented_terms import quote
from ..data_collection.etf_universe_pipeline import asset_id,load_catalog,digest

ROOT=Path(__file__).resolve().parents[2]


def profiles(root=ROOT):
    data=json.loads((Path(root)/'config/broker_profiles.json').read_text())
    if data.get('schema_version')!=1:raise ValueError('Unknown broker profiles schema')
    rows=data['profiles']
    if len({r['id'] for r in rows})!=len(rows):raise ValueError('Duplicate broker profile')
    return rows


def profile(identifier,root=ROOT):
    matches=[p for p in profiles(root) if p['id']==identifier]
    if len(matches)!=1:raise ValueError('Piano broker non supportato.')
    return matches[0]


def fee_evidence(identifier,*,as_of,root=ROOT,product_type='ETF',side='BUY',notional=1000,isin=None):
    p=profile(identifier,root)
    if product_type not in p['product_types']:raise ValueError('Tipo di prodotto non supportato dal piano simulato.')
    terms=Path(root)/'config/broker_terms_frontend.json'
    q=quote(terms,broker=p['broker'],plan=p['plan'],venue=p['venue'],order_type=side,
        notional=notional,currency='EUR',as_of=as_of,product_type=product_type,context=p['context'])
    entry=next(e for e in json.loads(terms.read_text())['entries'] if e['id']==q['tariff_id'])
    if entry.get('review_required'):raise ValueError('Ultimo controllo del tariffario richiede una revisione.')
    expected=p.get('expected_components')
    if expected is not None:
        if entry['components']!=expected:raise ValueError('Tariffa modificata: revisione del piano necessaria.')
    elif any(set(c)-{'fixed_fee'} for c in entry['components']) or Decimal(q['order_fee'])!=Decimal(p['fee']):
        raise ValueError('Tariffa modificata o non fissa: ricalcolo del modello dei costi necessario.')
    q['components']=entry['components']
    if p.get('availability_key')=='fineco' and side=='BUY' and product_type=='ETF' and isin:
        source=extended_source('fineco',root);day=date.fromisoformat(str(as_of))
        rows=[r for r in source.get('entries',[]) if r['isin']==isin and not r.get('identity_review_required')]
        if fresh(source,day) and rows:
            promo=source.get('promotions',{}).get(rows[0]['issuer'])
            if promo and not promo.get('review_required') and (not promo.get('observed_on') or 0<=(day-date.fromisoformat(promo['observed_on'])).days<=30) and str(day)<promo['valid_until'] and (not rows[0].get('list_valid_from') or rows[0]['list_valid_from']<=str(day)<rows[0]['list_valid_until']):
                q.update(tariff_id=q['tariff_id']+'_promo_'+isin,order_fee='0',fee_components=['0'],
                    components=[{'fixed_fee':'0'}],promotion={'isin':isin,'valid_until_exclusive':min(promo['valid_until'],rows[0].get('list_valid_until',promo['valid_until'])),
                    'source':promo['source'],'list_source':source['source'],'list_sha256':source['source_sha256'],
                    'scope':'Ordinary online BUY only; no phone, margin or SELL discount'})
    return q


def extended_source(key,root=ROOT):
    path=Path(root)/'config/broker_universe_extended.json'
    if not path.exists():return {}
    return json.loads(path.read_text())['sources'].get(key,{})


def fresh(source,day):
    return bool(source and not source.get('review_required') and 0<=(day-date.fromisoformat(source['observed_on'])).days<=30)


def order_model(identifier,assets,*,as_of,root=ROOT):
    p=profile(identifier,root);rows=[]
    for asset in assets:
        row={'asset_id':asset_id(asset)}
        for side in ('BUY','SELL'):
            q=fee_evidence(identifier,as_of=as_of,root=root,side=side,isin=asset['isin'],product_type=asset.get('product_type','ETF'))
            row[side]={'components':q['components'],'evidence':q}
        rows.append(row)
    return {'schema_version':1,'broker_profile':identifier,'as_of':str(as_of),'assets':rows,
        'fee_description':p.get('fee_description',p.get('fee','')+' € per ordine'),
        'scope':'Current scoped EUR tariffs, continuous simulated units; no broker execution guarantee'}



def availability(asset,identifier,*,root=ROOT,as_of=None):
    root=Path(root);today=as_of or date.today();p=profile(identifier,root)
    base={'broker_profile':identifier,'isin':asset['isin'],'reference_asset_id':asset_id(asset),
          'execution_venue':p['venue'],'account_confirmation_required':True,'execution_verified':False,
          'listing_currency':'EUR','status':'needs_account_confirmation','public_listed':False}
    if asset.get('product_type','ETF') not in p['product_types']:
        return {**base,'status':'unsupported_product','message':'Tipo di prodotto non supportato da questa simulazione.'}
    if identifier=='trade_republic':
        path=root/'data/brokers/official_universe/it_universe.json'
        try:
            data=json.loads(path.read_text());observed=date.fromisoformat(data['observed_at'][:10])
            listed=asset['isin'] in set(re.findall(r'\b[A-Z]{2}[A-Z0-9]{9}\d\b','\n'.join(r['text'] for r in data['pages'])))
            if 0<=(today-observed).days<=30 and listed:
                return {**base,'status':'public_listed','public_listed':True,'source':data['source'],
                        'observed_on':str(observed),'source_sha256':data['sha256'],'message':'Presente nell’elenco pubblico; confermare nel proprio conto.'}
        except (OSError,ValueError,KeyError):pass
    elif identifier=='directa_semplice':
        path=root/'config/broker_universe.json'
        try:
            data=json.loads(path.read_text());observed=date.fromisoformat(data['observed_on'])
            rows=[r for r in data['directa'] if r['isin']==asset['isin']]
            if not data.get('review_required') and 0<=(today-observed).days<=30 and rows:
                row=rows[0]
                return {**base,'status':'public_listed','public_listed':True,'broker_ticker':row['ticker'],
                        'source':data['source'],'observed_on':str(observed),'source_sha256':data['source_sha256'],
                        'message':'Presente nell’elenco ETF di Directa; ticker e sede possono differire dal prezzo di riferimento.'}
        except (OSError,ValueError,KeyError):pass
    elif p.get('availability_key'):
        source=extended_source(p['availability_key'],root)
        rows=[r for r in source.get('entries',[]) if r['isin']==asset['isin']]
        if fresh(source,today) and rows:
            row=next((r for r in rows if r.get('currency')=='EUR'),rows[0]);eur=row.get('currency')=='EUR';identity=not row.get('identity_review_required')
            in_period=not row.get('list_valid_from') or row['list_valid_from']<=str(today)<row['list_valid_until']
            if not in_period:return {**base,'source':source['source'],'observed_on':source['observed_on'],'message':'La lista promozionale disponibile riguarda un periodo precedente o successivo: conferma la disponibilità attuale nel conto.'}
            return {**base,'status':'public_listed' if eur and identity else 'needs_account_confirmation',
                'public_listed':bool(eur and identity),'source':source['source'],'observed_on':source['observed_on'],
                'evidence_sha256':source.get('evidence_sha256'),'source_sha256':source.get('source_sha256'),
                'broker_ticker':row.get('ticker'),'listing_currency':row.get('currency'),
                'identity_review_required':not identity,
                'message':row.get('identity_review_note') or ('ISIN presente nella lista ufficiale sulla sede indicata.' if eur else
                    'ISIN presente, ma la lista riporta '+str(row.get('currency'))+': conferma nel conto una quotazione in EUR sulla stessa sede. Nessun FX presunto.')}
    return {**base,'message':'Disponibilità non verificata nell’elenco pubblico attuale. Seleziona l’ISIN e confermalo nel tuo conto.'}


def review(allocation,identifier,*,as_of,root=ROOT):
    p=profile(identifier,root)
    if p.get('max_account_equity') and allocation['capital_before']>p['max_account_equity']:
        raise ValueError('Patrimonio oltre il limite supportato da questo piano broker.')
    catalog=load_catalog(Path(root)/'config/investment_catalog_frontend.json')
    assets={asset_id(a):a for a in catalog['assets']};orders=[]
    for order in allocation['allocation']['orders']:
        q=fee_evidence(identifier,as_of=as_of,root=root,product_type=assets[order['asset_id']].get('product_type','ETF'),
            side=order['side'],notional=order['execution_value'],isin=assets[order['asset_id']]['isin'])
        if abs(float(q['order_fee'])-order['commission'])>1e-8:raise ValueError('La commissione ottimizzata differisce dal tariffario documentato.')
        orders.append({'asset_id':order['asset_id'],'side':order['side'],'documented_fee':q,'execution_ready':False})
    return {'broker':p['broker'],'plan':p['plan'],'venue':p['venue'],'profile_id':identifier,
            'orders':orders,'known_fee_subtotal':str(sum((Decimal(o['documented_fee']['order_fee']) for o in orders),Decimal(0))),
            'tariff_coverage_complete':True,'all_in_cost_verified':False,'no_orders_submitted':True,
            'status':'requires_execution_evidence' if orders else 'hold_no_orders','note':p['note']}


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--broker-profile',default='trade_republic')
    parser.add_argument('--as-of',type=date.fromisoformat,default=date.today())
    parser.add_argument('--output',type=Path)
    args=parser.parse_args();catalog=load_catalog(ROOT/'config/investment_catalog_frontend.json')
    from ..portfolio.fund_descriptions import describe
    result={'broker':profile(args.broker_profile),'tariff':fee_evidence(args.broker_profile,as_of=args.as_of),
        'assets':[{**{k:a[k] for k in ('isin','ticker','name')},'description':describe(a),**availability(a,args.broker_profile,as_of=args.as_of)} for a in catalog['assets'] if a.get('enabled',True)]}
    if args.output:
        args.output.parent.mkdir(parents=True,exist_ok=True);args.output.write_text(json.dumps(result,indent=2,ensure_ascii=False)+'\n')
    print(json.dumps(result,indent=2,ensure_ascii=False))


if __name__=='__main__':main()
