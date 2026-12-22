import copy
from contextlib import closing
from datetime import date
from decimal import Decimal
import json
from pathlib import Path
import sqlite3
import tempfile
from types import SimpleNamespace
import unittest
import numpy as np
from src.brokers.documented_terms import quote,archive
from src.portfolio.execution_preflight import preflight
from src.portfolio.scalable_repair import repair,equal_target
from src.portfolio.profile_walk_forward import run_case
from src.portfolio.personalized_allocation import load_profile
from src.validation.backend_validation import paired_bootstrap,freeze_protocol
from src.data_collection.market_review import CashLedger,total_return_index,reconcile
from src.etf.catalog_sync import sync,trusted
from src.operations.backend_pipeline import run,redact
ROOT=Path(__file__).resolve().parents[1]

class BrokerEvidenceTests(unittest.TestCase):
    def q(self,**change):
        args=dict(broker='Trade Republic',plan='standard',venue='BROKER_DEFAULT',order_type='BUY',notional=1000,currency='EUR',as_of='2026-12-09',context={'execution_mode':'broker_default'})
        args.update(change);return quote(ROOT/'config/broker_terms.json',**args)
    def test_buy_sell_and_pac_are_distinct(self):
        for side in ('BUY','SELL','PAC_SELL'):self.assertEqual(Decimal(self.q(order_type=side)['order_fee']),1)
        for side in ('PAC_INITIAL','PAC_RECURRING'):self.assertEqual(Decimal(self.q(order_type=side,context={'pac_eligible':True})['order_fee']),0)
    def test_no_backdating_or_expired_sources(self):
        for day in ('2026-12-08','2027-02-01'):
            with self.assertRaises(ValueError):self.q(as_of=day)
    def test_missing_venue_currency_product_context_fail_closed(self):
        for change in ({'venue':'UNKNOWN'},{'currency':'USD'},{'product_type':'ETC'},{'context':{}},{'notional':0}):
            with self.assertRaises(ValueError):self.q(**change)
    def test_every_scoped_rule_prices_through_existing_engine(self):
        data=json.loads((ROOT/'config/broker_terms.json').read_text())
        brokers=set()
        for entry in data['entries']:
            context=dict(entry.get('required_context',{}))
            for field in entry.get('required_fields',[]):context.setdefault(field,False)
            value=max(Decimal('1000'),Decimal(entry.get('minimum_order_value','0')),Decimal(entry.get('minimum_order_value_exclusive','0'))+1)
            value=min(value,Decimal(entry.get('maximum_order_value',str(value))))
            q=quote(ROOT/'config/broker_terms.json',broker=entry['broker'],plan=entry['plan'],venue=entry['venues'][0],order_type=entry['order_types'][0],notional=value,currency='EUR',as_of='2026-12-09',context=context)
            self.assertGreaterEqual(Decimal(q['order_fee']),0);brokers.add(q['broker'])
        self.assertEqual(len(brokers),5)
    def test_archive_immutable_and_idempotent(self):
        with tempfile.TemporaryDirectory() as d:
            db=Path(d)/'fees.sqlite';p=Path(d)/'fees.json';p.write_bytes((ROOT/'config/broker_terms.json').read_bytes())
            archive(p,db);archive(p,db)
            data=json.loads(p.read_text());data['entries'][0]['components'][0]['fixed_fee']='999';p.write_text(json.dumps(data))
            with self.assertRaisesRegex(ValueError,'Conflicting'):archive(p,db)
            with closing(sqlite3.connect(db)) as c:self.assertEqual(c.execute('select count(*) from scoped_terms').fetchone()[0],16)

class PreflightTests(unittest.TestCase):
    def setUp(self):
        a=json.loads((ROOT/'config/investment_catalog.json').read_text())['assets'][0]
        self.ident='|'.join(a[k] for k in ('isin','exchange','ticker','trading_currency'))
        t='2026-12-09T12:00:00Z';i=self.ident
        self.request={'as_of':t,'profile':'dinamico','max_weight':1,'broker':'Trade Republic','plan':'standard','account':{'cash':'1001','currency':'EUR','positions':{}},'quotes':{i:{'timestamp':t,'bid':'99','ask':'100','currency':'EUR','source':'synthetic unit-test quote'}},'capabilities':{i:{'available':True,'source':'synthetic capability fixture','checked_at':t,'broker':'Trade Republic','venue':'BROKER_DEFAULT','buy_step':'1','sell_step':'1','minimum_quantity':'1','minimum_order_value':'1'}},'orders':[{'asset_id':i,'side':'BUY','quantity':'10','venue':'BROKER_DEFAULT','tariff_context':{'execution_mode':'broker_default'},'additional_costs':{'additional_third_party_costs_if_applicable':{'amount':'0','source':'fixture zero additional cost'}}}]}
    def call(self,r=None):return preflight(r or self.request,catalog_path=ROOT/'config/investment_catalog.json',profiles_path=ROOT/'config/risk_profiles.json',terms_path=ROOT/'config/broker_terms.json')
    def test_exact_self_financing_proposal(self):
        r=self.call();self.assertEqual(r['status'],'validated_proposal_not_submitted');self.assertEqual(Decimal(r['technical_cash_after']),0)
        self.assertEqual(Decimal(r['equity_before'])-Decimal(r['equity_after']),Decimal(r['commission_and_extra_costs'])+Decimal(r['spread_cost']))
    def test_missing_or_stale_quote_capability_costs_block(self):
        variants=[]
        for key,value in [('timestamp','2026-12-09T11:00:00Z'),('ask','98')]:
            r=copy.deepcopy(self.request);r['quotes'][self.ident][key]=value;variants.append(r)
        r=copy.deepcopy(self.request);r['capabilities'][self.ident]['available']=False;variants.append(r)
        r=copy.deepcopy(self.request);r['orders'][0]['additional_costs']={};variants.append(r)
        for r in variants:self.assertEqual(self.call(r)['status'],'blocked')
    def test_fractional_unsupported_oversell_budget_and_profile(self):
        for quantity,side,cash,profile in [('10.5','BUY','1100','dinamico'),('11','SELL','0','dinamico'),('10','BUY','1000','dinamico'),('10','BUY','1001','prudente')]:
            r=copy.deepcopy(self.request);r['orders'][0].update(quantity=quantity,side=side);r['account']['cash']=cash;r['profile']=profile
            self.assertEqual(self.call(r)['status'],'blocked')
    def test_strategic_cash_cannot_be_hidden_as_residual(self):
        r=copy.deepcopy(self.request);r['account']['cash']='2001';r['technical_cash_limit']='1000'
        self.assertEqual(self.call(r)['status'],'blocked')

class AccountingAndResearchTests(unittest.TestCase):
    def test_stale_hold_and_constraint_repair_without_forecast(self):
        kwargs=dict(upper=np.array([.65,.65]),A=np.zeros((0,2)),b=np.array([]),fee=1,spread_bps=10)
        held=repair(1000,[500,500],**kwargs);self.assertEqual(held['decision'],'HOLD');self.assertIsNone(held['utility'])
        fixed=repair(1000,[900,100],**kwargs);self.assertEqual(fixed['decision'],'REBALANCE');self.assertLessEqual(max(fixed['weights']),.65000001)
        self.assertAlmostEqual(fixed['post_equity']+fixed['cost'],1000)
        with self.assertRaises(ValueError):repair(1,[1,0],**kwargs)
    def fixture(self):
        dates=[date(2024,m,1) for m in (1,2,3,4)];ids=['A','B'];assets=[{'exposure':'us_equity','product_type':'ETF'},{'exposure':'eurozone_government_bonds','product_type':'ETF'}]
        record={'status':'ok','mu':[.08,.03],'cov':[[.04,0],[0,.01]],'latest_return_available_on':'2023-12-31'}
        return {'ids':ids,'assets':assets,'prices':{d:np.array([100.,100.]) for d in dates},'boundaries':{d:d for d in dates},'start':dates[0],'end':dates[-2],'forecasts':{str(d)[:7]:{'rolling_markov':copy.deepcopy(record)} for d in dates[:-1]}}
    def test_walk_forward_no_skipped_stale_months_and_deterministic(self):
        p=self.fixture();p['forecasts']['2024-02']['rolling_markov']={'status':'unavailable'}
        profile=load_profile(ROOT/'config/risk_profiles.json','dinamico')
        a=run_case(p,profile,strategy='rolling_markov');b=run_case(p,profile,strategy='rolling_markov')
        self.assertEqual(a,b);self.assertEqual(len(a['monthly']),3);self.assertEqual(a['decisions'][1]['decision'],'HOLD')
        self.assertTrue(all(x['cash']==0 for x in a['daily']))
        self.assertTrue(all(abs(x['accounting_residual'])<1e-7 for x in a['decisions']))
    def test_future_forecast_rejected(self):
        p=self.fixture();p['forecasts']['2024-01']['rolling_markov']['latest_return_available_on']='2024-01-01'
        with self.assertRaisesRegex(ValueError,'Future'):run_case(p,load_profile(ROOT/'config/risk_profiles.json','dinamico'),strategy='rolling_markov')
    def test_benchmarks_pay_initial_fees(self):
        r=run_case(self.fixture(),load_profile(ROOT/'config/risk_profiles.json','dinamico'),strategy='constrained_equal_buy_hold')
        self.assertEqual(r['order_count'],2);self.assertEqual(r['commissions'],2);self.assertGreater(r['spread_cost'],0)
    def test_paired_bootstrap_reproducibility_and_dates(self):
        c={'status':'ok','capital':100,'monthly':[{'date':str(m),'value':100+m} for m in range(12)]}
        x=paired_bootstrap(c,c,repetitions=100);self.assertEqual(x,paired_bootstrap(c,c,repetitions=100));self.assertEqual(x['bootstrap_95_percentile_interval'],[0.,0.])
        d=copy.deepcopy(c);d['monthly'][0]['date']='other'
        with self.assertRaises(ValueError):paired_bootstrap(c,d)
        self.assertEqual(paired_bootstrap({**c,'monthly':c['monthly'][:2]},{**c,'monthly':c['monthly'][:2]})['status'],'insufficient_months')
    def test_frozen_protocol_never_rewritten(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);(root/'config').mkdir();p=root/'config/risk_profiles.json';p.write_text('{}');out=root/'protocol.json'
            a=freeze_protocol(root,out,frozen_on=date(2026,12,9));raw=out.read_bytes();p.write_text('{"changed":true}')
            b=freeze_protocol(root,out);self.assertEqual(out.read_bytes(),raw);self.assertEqual(b['status'],'policy_changed_new_version_required');self.assertEqual(a['minimum_evaluation_end'],'2027-12-09')

class DataIntegrityTests(unittest.TestCase):
    def test_cash_dividend_waits_until_payment_and_uses_entitlement(self):
        l=CashLedger(0,{'A':1});e={'event_id':'d','type':'dividend_payment','source':'fixture','available_on':'2024-01-01','payment_on':'2024-02-01','currency':'EUR','entitled_quantity':'10','amount_per_share':'2'}
        with self.assertRaises(ValueError):l.apply(e,'2024-01-02')
        self.assertEqual(l.cash,0);l.apply(e,'2024-02-01');self.assertEqual(l.cash,20)
        with self.assertRaises(ValueError):l.apply(e,'2024-02-01')
    def test_split_and_dividend_return_conventions(self):
        rows=[{'date':'2024-01-01','close':100,'dividend':0,'split_ratio':0},{'date':'2024-01-02','close':50,'dividend':0,'split_ratio':2}]
        self.assertEqual(total_return_index(rows,price_basis='unadjusted')['points'][-1]['total_return_index'],1)
        rows[0]['close']=50
        self.assertEqual(total_return_index(rows,price_basis='split_adjusted')['points'][-1]['total_return_index'],1)
        l=CashLedger(0,{'A':3});l.apply({'event_id':'s','type':'split','asset_id':'A','ratio':2,'source':'fixture','available_on':'2024-01-01','effective_on':'2024-01-02'},'2024-01-02');self.assertEqual(l.positions['A'],6)
    def test_independent_reconciliation_never_changes_cache(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/'raw.json';p.write_text(json.dumps({'symbol':'A','bars':[{'date':'2024-01-01','close':100,'dividend':0,'split_ratio':0}]}));raw=p.read_bytes()
            ref=Path(d)/'ref.csv';ref.write_text('isin,provider_symbol,date,close\nISIN,A,2024-01-01,101\n')
            r=reconcile(p,ref,source='https://example.test/fixture',isin='ISIN',provider_symbol='A');self.assertEqual(r['status'],'requires_review');self.assertEqual(p.read_bytes(),raw)
    def test_kid_missing_is_missing_and_catalog_registered(self):
        with tempfile.TemporaryDirectory() as d:
            r=sync(ROOT/'config/investment_catalog.json',Path(d)/'metadata.sqlite',as_of=date(2026,12,9),documents_dir=Path(d)/'pdf')
            self.assertEqual(len(r['coverage']),len(json.loads((ROOT/'config/investment_catalog.json').read_text())['assets']));self.assertFalse(r['ready_for_complete_cost_reporting']);self.assertTrue(all('annual_percent' not in x for x in r['coverage']))
        self.assertFalse(trusted('https://ishares.com.evil.test/kid.pdf'));self.assertFalse(trusted('http://ishares.com/kid.pdf'))

class WorkflowTests(unittest.TestCase):
    def test_resume_hashes_retries_and_redaction(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);(root/'config').mkdir();(root/'src').mkdir()
            config={'schema_version':1,'catalog':'config/cat.json','profiles':'config/profiles.json','frozen_market':'config/market.json','frozen_macro':'config/macro.json','feature_manifest':'config/features.json','start':'2023-11-01','end':'2026-10-01','capital':10000,'scenario_fee':1,'scenario_spread_bps':10,'stages':['market_audit','data_review']}
            for key in ('catalog','profiles','frozen_market','frozen_macro','feature_manifest'):(root/config[key]).write_text(json.dumps({'sources':[]}))
            cfg=root/'config/suite.json';cfg.write_text(json.dumps(config));calls=[]
            def executor(command,**kwargs):
                calls.append(command);self.assertIsInstance(command,list);self.assertNotIn('shell',kwargs)
                if '--output-dir' in command:
                    p=Path(command[command.index('--output-dir')+1])/'admissibility_report.json'
                else:p=Path(command[command.index('--output')+1])
                p.parent.mkdir(parents=True,exist_ok=True);p.write_text('{}')
                return SimpleNamespace(returncode=0,stdout='token=secret_value',stderr='')
            a=run(cfg,root=root,executor=executor);b=run(cfg,root=root,executor=executor,resume=True)
            self.assertEqual(len(calls),2);self.assertEqual(set(b['stages'].values()),{'reused'})
            (Path(a['folder'])/'market_audit/admissibility_report.json').unlink()
            run(cfg,root=root,executor=lambda *args,**kwargs:SimpleNamespace(returncode=0,stdout='',stderr=''),resume=True)
            # Exit success without the expected artifact must remain blocked and be retried.
            run(cfg,root=root,executor=executor,resume=True);self.assertEqual(len(calls),3)
            (Path(a['folder'])/'data_review.json').write_text('tampered');run(cfg,root=root,executor=executor,resume=True);self.assertEqual(len(calls),4)
            (root/'src/new.py').write_text('# change');c=run(cfg,root=root,executor=executor,resume=True);self.assertNotEqual(c['run_id'],a['run_id'])
            with closing(sqlite3.connect(root/'data/processed/backend_runs/runs.sqlite')) as conn:self.assertNotIn('secret_value',str(conn.execute('select log from stages').fetchall()))
            self.assertEqual(redact('api_key=xyz token:abc'),'api_key=[REDACTED] token:[REDACTED]')

if __name__=='__main__':unittest.main()
