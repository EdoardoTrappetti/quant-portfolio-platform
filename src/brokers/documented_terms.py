"""Dated, scoped broker fee evidence; additive components reuse the 4.10 engine.

No routing/eligibility inference, no historical backdating, no execution claim.
"""
import argparse
from contextlib import closing
from datetime import date
from decimal import Decimal
import hashlib
import json
from pathlib import Path
import sqlite3
from urllib.parse import urlparse
from .broker_database import AppliedTariff,OrderCostRule
from .transaction_cost_engine import Order,price_order

ROOT=Path(__file__).resolve().parents[2]


def load(path):
    data=json.loads(Path(path).read_text());ids=set()
    if data.get('schema_version')!=1:raise ValueError('Unknown broker evidence schema')
    for e in data['entries']:
        if e['id'] in ids:raise ValueError('Duplicate scoped tariff ID')
        ids.add(e['id'])
        if urlparse(e['source']).scheme!='https':raise ValueError('Official HTTPS source required')
        if date.fromisoformat(e['valid_from'])<date.fromisoformat(e['observed_on']):
            raise ValueError('Current observations cannot be backdated without effective-date evidence')
        if e.get('valid_until') and e['valid_until']<=e['valid_from']:raise ValueError('Invalid tariff interval')
        if not e['components']:raise ValueError('Explicit fee components required, including zero fee')
        for c in e['components']:OrderCostRule('BUY',e['currency'],**c)
    return data


def quote(path,*,broker,plan,venue,order_type,notional,currency,as_of,product_type='ETF',country='IT',context=None):
    data=load(path);day=date.fromisoformat(str(as_of));context=context or {};amount=Decimal(str(notional))
    if not amount.is_finite() or amount<=0:raise ValueError('Positive finite order value required')
    matches=[];missing=set()
    for e in data['entries']:
        if (e['broker']!=broker or e['plan']!=plan or venue not in e['venues'] or order_type not in e['order_types']
            or currency!=e['currency'] or country!=e['country'] or product_type not in e['product_types']):continue
        if str(day)<e['valid_from'] or (e.get('valid_until') and str(day)>=e['valid_until']):continue
        if (day-date.fromisoformat(e['observed_on'])).days>data['max_source_age_days']:continue
        required=set(e.get('required_fields',[]))|set(e.get('required_context',{}))
        if not required<=set(context):missing|=required-set(context);continue
        if any(context[k]!=v or type(context[k]) is not type(v) for k,v in e.get('required_context',{}).items()):continue
        if e.get('minimum_order_value') and amount<Decimal(e['minimum_order_value']):continue
        if e.get('maximum_order_value') and amount>Decimal(e['maximum_order_value']):continue
        if e.get('minimum_order_value_exclusive') and amount<=Decimal(e['minimum_order_value_exclusive']):continue
        matches.append(e)
    if not matches:raise ValueError('No dated scoped tariff matches; missing context: '+','.join(sorted(missing)))
    priority=max(e.get('priority',0) for e in matches);matches=[e for e in matches if e.get('priority',0)==priority]
    if len(matches)!=1:raise ValueError('Ambiguous scoped tariffs')
    e=matches[0];fees=[]
    for component in e['components']:
        rule=OrderCostRule(order_type,currency,**component)
        tariff=AppliedTariff(0,broker,plan,'verified',e['valid_from'],e.get('valid_until'),e['source'],e['observed_on'],rule)
        fees.append(price_order(Order(order_type,amount),tariff).fee)
    return {'tariff_id':e['id'],'broker':broker,'plan':plan,'venue':venue,'order_type':order_type,
        'notional':str(amount),'currency':currency,'fee_components':list(map(str,fees)),'order_fee':str(sum(fees,Decimal(0))),
        'source':e['source'],'source_checked_on':e['observed_on'],'coverage_basis':e['coverage_basis'],
        'excluded_costs':e.get('excluded_costs',[]),'all_in_cost_verified':False,
        'scope_sha256':hashlib.sha256(json.dumps(e,sort_keys=True).encode()).hexdigest()}


def archive(path,database):
    data=load(path);database=Path(database);database.parent.mkdir(parents=True,exist_ok=True)
    with closing(sqlite3.connect(database)) as conn, conn:
        version=conn.execute('PRAGMA user_version').fetchone()[0]
        if version not in (0,1):raise ValueError('Unsupported scoped terms schema')
        conn.execute('CREATE TABLE IF NOT EXISTS scoped_terms (id TEXT, observed_on TEXT, sha256 TEXT, payload TEXT NOT NULL, PRIMARY KEY(id,observed_on))')
        columns={r[1] for r in conn.execute('PRAGMA table_info(scoped_terms)')}
        if 'state' not in columns:conn.execute("ALTER TABLE scoped_terms ADD COLUMN state TEXT NOT NULL DEFAULT 'active'")
        for e in data['entries']:
            if e.get('supersedes'):conn.execute("UPDATE scoped_terms SET state='withdrawn' WHERE id=?",(e['supersedes'],))
            text=json.dumps(e,sort_keys=True);sha=hashlib.sha256(text.encode()).hexdigest()
            prior=conn.execute('SELECT sha256 FROM scoped_terms WHERE id=? AND observed_on=?',(e['id'],e['observed_on'])).fetchone()
            if prior and prior[0]!=sha:raise ValueError('Conflicting evidence for same ID/date; create a new version')
            conn.execute('INSERT OR IGNORE INTO scoped_terms (id,observed_on,sha256,payload) VALUES (?,?,?,?)',(e['id'],e['observed_on'],sha,text))
        conn.execute('PRAGMA user_version=1')
    return {'brokers':sorted({e['broker'] for e in data['entries']}),'scoped_tariffs':len(data['entries']),'database':str(database)}


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--terms',type=Path,default=ROOT/'config/broker_terms.json')
    p.add_argument('--database',type=Path,default=ROOT/'data/brokers/documented_terms.sqlite')
    p.add_argument('--quote',type=Path,help='JSON with broker,plan,venue,order_type,notional,currency,as_of,context')
    a=p.parse_args()
    try:
        result=quote(a.terms,**json.loads(a.quote.read_text())) if a.quote else archive(a.terms,a.database)
        print(json.dumps(result,indent=2));return 0
    except (OSError,ValueError,KeyError,sqlite3.Error) as exc:p.exit(2,str(exc)+'\n')


if __name__=='__main__':raise SystemExit(main())
