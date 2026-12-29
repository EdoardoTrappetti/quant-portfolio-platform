"""Weekly broker operations: scoped parsing, retries, expiry and isolation."""
from datetime import datetime,timezone,timedelta,date
import json
from pathlib import Path
import shutil
import tempfile
import unittest
from unittest.mock import Mock,patch
import requests
from src.brokers.official_sources import Document,FormatError,official
from src.brokers import source_parsers as parsers
from src.brokers.refresh_planning_sources import refresh,due,SOURCES,STATUS
from src.brokers.planning_catalog import fee_evidence,availability
ROOT=Path(__file__).resolve().parents[1]
NOW=datetime(2026,12,29,tzinfo=timezone.utc)
SC="Costi d'ordine - gettex e Xetra Per operazione 1,99 €"
FI='''Foglio informativo conto corrente trading Fineco
<table><tr><td></td><td>Azioni ETF (Euronext Milan - Xetra)</td><td>Canada</td></tr>
<tr><td>Commissioni</td><td>0,19% (min. 2,95€ - max 19€)</td><td>0,19% (min. 12,95€ - max 25€)</td></tr>
<tr><td>Clienti Under 30 1</td><td>2,95€</td><td>12,95€</td></tr></table>
<table><tr><td>Mercati Europa e USA</td><td>ETC -ETN</td><td>0,19% (min. 2,95€; max 19€)</td><td>2,95 euro (commissione fissa)</td></tr></table>'''
DE='Basic / Active / Trader Custody Trackers Core Selection di ETF1,2,3 € 0,00 Altre borse2,3 € 2,00 ETF quotati su Tradegate. Se un ordine viene effettuato si applica una commissione di gestione di 1,00 euro per tutti i prodotti.'

class TextDocument(Document):
 def text(self):return self.fixture


def docs():
 data={
 'directa_universe':json.dumps([{'isin':'IE'+str(i).zfill(10),'codice':'T'+str(i),'sezione':'ETF'} for i in range(101)]),
 'tr_tariff':'Investimenti Commissione sull’ordine Gratis Commissione di regolamento operazione 1,00 € se viene selezionata una Borsa con Direct Price, commissione di 2€',
 'sc_tariff':SC,'sc_universe':'Puoi cercare il nome o ISIN nella tua area clienti; non tutti i prodotti sono disponibili.',
 'directa_tariff':'Semplice ITALIA MTA 5 € per ordine eseguito; commissioni doppie per ordini > 500.000€',
 'fineco_trading_tariff':FI,'fineco_standard_tariff':'One, Classic e Max COMMISSIONI FISSE Fisse da 19€ a 2,95€ per operatività o asset',
 'degiro_tariff':DE,'degiro_custody_tariff':DE,
 'degiro_universe':'<table id="core-selection-list"><tr><th>Nome</th><th>ISIN</th><th>Ticker</th><th>Valuta</th></tr>'+''.join('<tr><td>Fixture</td><td>IE'+str(i).zfill(10)+'</td><td>T'+str(i)+'</td><td>EUR</td></tr>' for i in range(101))+'</table>',
 'fineco_universe':'Strumenti Xtrackers in promozione dal 01.12.2026 al 31.12.2026:\nLU0290355717 Fund\n'+''.join('IE'+str(i).zfill(10)+' Fund\n' for i in range(101)),
 'tr_universe':'ISIN '+ ' '.join('IE'+str(i).zfill(10) for i in range(1001))}
 for key in SOURCES:
  if key.startswith('fineco_promo_'):data[key]='Fineco conto selezione ETF in acquisto. L’iniziativa è prorogata fino al 31/12/2027.'
 result={}
 for key,(_,url,_) in SOURCES.items():
  raw=(b'%PDF-fixture' if key in ('tr_universe','fineco_universe','degiro_tariff','degiro_custody_tariff') else data[key].encode())
  doc=TextDocument(url,raw);doc.fixture=data[key];result[url]=doc
 return result

class FakeFetcher:
 browser=False
 def __init__(self,data=None,fail=None):self.data=data or docs();self.fail=fail or {};self.calls={}
 def get(self,url,render=False):
  self.calls[url]=self.calls.get(url,0)+1
  if self.calls[url]<=self.fail.get(url,0):raise requests.Timeout('fixture timeout')
  return self.data[url]

class WeeklyBrokerTests(unittest.TestCase):
 def setUp(self):
  self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup);self.root=Path(self.temp.name);(self.root/'config').mkdir()
  for name in ('broker_profiles.json','broker_terms_frontend.json','broker_universe.json','broker_universe_extended.json','investment_catalog_frontend.json'):
   shutil.copy2(ROOT/'config'/name,self.root/'config'/name)
 def run_refresh(self,fetcher,now=NOW):
  page=Mock();page.extract_text.return_value='ISIN fixture'
  with patch('pypdf.PdfReader',return_value=Mock(pages=[page])):
   return refresh(self.root,fetcher=fetcher,now=now,sleep=lambda _:None)
 def test_all_brokers_verified_from_scoped_sources_without_fred(self):
  result=self.run_refresh(FakeFetcher());self.assertEqual(result['status'],'verified');self.assertEqual(len(result['sources']),15)
  self.assertFalse(due(self.root,now=NOW+timedelta(days=1)));self.assertTrue(due(self.root,now=NOW+timedelta(days=3,hours=7)));self.assertEqual(result['next_check_at'],'2027-01-01T06:27:00+00:00')
  for plan,expected in [('trade_republic',1),('scalable_free_gettex',1.99),('directa_semplice',5),('fineco_trading',2.95),('fineco_one',19),('degiro_basic_core',1),('degiro_custody_standard',3)]:
   self.assertEqual(float(fee_evidence(plan,root=self.root,as_of=NOW.date())['order_fee']),expected)
 def test_transient_errors_retry_then_succeed_and_next_day_if_exhausted(self):
  url=SOURCES['sc_tariff'][1];fetcher=FakeFetcher(fail={url:2});result=self.run_refresh(fetcher)
  self.assertEqual(fetcher.calls[url],3);self.assertEqual(result['sources']['sc_tariff']['status'],'verified')
  good=json.loads((self.root/'config/broker_terms_frontend.json').read_text())
  fetcher=FakeFetcher(fail={url:99});result=self.run_refresh(fetcher,now=NOW+timedelta(days=1))
  self.assertEqual(result['sources']['sc_tariff']['status'],'retry_pending');self.assertEqual(fetcher.calls[url],3)
  after=json.loads((self.root/'config/broker_terms_frontend.json').read_text())
  row=lambda d:next(e for e in d['entries'] if e['id']=='sc_gettex_xetra_current')
  self.assertEqual(row(after),row(good));self.assertFalse(due(self.root,now=NOW+timedelta(days=1,hours=1)))
  self.assertTrue(due(self.root,now=NOW+timedelta(days=2,hours=7)))
 def test_changed_tariff_updates_model_and_bad_format_is_isolated(self):
  data=docs();url=SOURCES['sc_tariff'][1];data[url].fixture=SC.replace('1,99','2,49');data[url].raw=data[url].fixture.encode()
  result=self.run_refresh(FakeFetcher(data));self.assertEqual(float(fee_evidence('scalable_free_gettex',root=self.root,as_of=NOW.date())['order_fee']),2.49)
  self.assertTrue(any(c['profile']=='scalable_free_gettex' for c in result['changed_tariffs']))
  data[url].fixture='Changed unknown fee structure';data[url].raw=data[url].fixture.encode()
  result=self.run_refresh(FakeFetcher(data));self.assertEqual(result['sources']['sc_tariff']['status'],'review_required')
  with self.assertRaises(ValueError):fee_evidence('scalable_free_gettex',root=self.root,as_of=NOW.date())
  self.assertEqual(float(fee_evidence('directa_semplice',root=self.root,as_of=NOW.date())['order_fee']),5)
  self.assertEqual(self.run_refresh(FakeFetcher())['status'],'verified')
 def test_fineco_monthly_list_expires_before_longer_issuer_promotion(self):
  self.run_refresh(FakeFetcher())
  first=fee_evidence('fineco_trading',root=self.root,as_of=NOW.date(),isin='LU0290355717')
  self.assertEqual(float(first['order_fee']),0);self.assertEqual(first['promotion']['valid_until_exclusive'],'2027-01-01')
  later=fee_evidence('fineco_trading',root=self.root,as_of=date(2027,1,2),isin='LU0290355717')
  self.assertEqual(float(later['order_fee']),2.95)
  catalog=json.loads((self.root/'config/investment_catalog_frontend.json').read_text())
  asset=next(a for a in catalog['assets'] if a['isin']=='LU0290355717')
  self.assertEqual(availability(asset,'fineco_trading',root=self.root,as_of=date(2027,1,2))['status'],'needs_account_confirmation')
 def test_published_but_expired_monthly_list_is_retried_without_date_bump(self):
  self.run_refresh(FakeFetcher());path=self.root/'config/broker_universe_extended.json'
  observed=json.loads(path.read_text())['sources']['fineco']['observed_on']
  result=self.run_refresh(FakeFetcher(),now=datetime(2027,1,2,tzinfo=timezone.utc))
  self.assertEqual(result['sources']['fineco_universe']['status'],'retry_pending')
  self.assertEqual(json.loads(path.read_text())['sources']['fineco']['observed_on'],observed)
  self.assertEqual(result['next_check_at'],'2027-01-03T06:27:00+00:00')
 def test_official_domains_and_ambiguous_fee_are_rejected(self):
  for url in ('http://www.degiro.it','https://evil.test','https://www.degiro.it@localhost','https://127.0.0.1'):
   with self.assertRaises(ValueError):official(url)
  with self.assertRaises(FormatError):parsers.tariff('sc_tariff',Document(SOURCES['sc_tariff'][1],(SC+' '+SC.replace('1,99','3,99')).encode()))
 def test_distinct_etc_tariff_is_not_silently_copied_from_etfs(self):
  different=FI.replace('0,19% (min. 2,95€; max 19€)','0,29% (min. 2,95€; max 19€)')
  with self.assertRaises(FormatError):parsers.tariff('fineco_trading_tariff',Document(SOURCES['fineco_trading_tariff'][1],different.encode()))
 def test_scope_and_currency_are_preserved(self):
  self.assertEqual(parsers.tariff('fineco_trading_tariff',Document(SOURCES['fineco_trading_tariff'][1],FI.encode()))['under30'],[{'fixed_fee':'2.95'}])
  with self.assertRaises(FormatError):parsers.tariff('fineco_trading_tariff',Document(SOURCES['fineco_trading_tariff'][1],FI.replace('trading Fineco','Small Business').encode()))
  doc=docs()[SOURCES['degiro_universe'][1]];doc.raw=doc.raw.replace(b'<td>EUR</td>',b'<td>GBP</td>')
  self.assertTrue(all(r['currency']=='GBP' for r in parsers.degiro_universe(doc)))

class WeeklyReleaseTests(unittest.TestCase):
 def test_export_preserves_both_schedules_and_public_audit(self):
  import test_cloud_deployment as fixtures
  from src.operations.cloud_bundle import export
  fixture=fixtures.CloudTests('test_relocation_checks_hashes_before_editing_paths');fixture.setUp();self.addCleanup(fixture.doCleanups)
  fixture.write('deployment/monthly-data.yml','name: monthly\non: workflow_dispatch\n')
  fixture.write('deployment/weekly-brokers.yml','name: weekly\non: workflow_dispatch\n')
  fixture.write(STATUS,{'schema_version':1,'sources':{}})
  fixture.write('requirements-brokers.txt','playwright>=1.50,<2\n')
  out=fixture.base/'weekly';export(fixture.root,output=out)
  manifest=json.loads((out/'cloud_manifest.json').read_text())
  for name in ('.github/workflows/monthly-data.yml','.github/workflows/weekly-brokers.yml',STATUS,'requirements-brokers.txt'):
   self.assertIn(name,manifest['files']);self.assertTrue((out/name).is_file())
 def test_owner_alert_is_single_issue_and_closes_after_recovery(self):
  import os
  from src.operations.weekly_broker_refresh import notify
  with tempfile.TemporaryDirectory() as tmp:
   root=Path(tmp);(root/'config').mkdir();path=root/STATUS
   report={'checked_at':'2026-12-29T00:00:00+00:00','next_check_at':'2026-12-30T00:00:00+00:00','pending_sources':['s'],
    'sources':{'s':{'broker':'Fineco','status':'retry_pending','attempts':3,'source':'https://landing.finecobank.com/conto-trading/'}}}
   path.write_text(json.dumps(report));session=Mock();session.get.side_effect=[Mock(json=lambda:{'private':True}),Mock(json=lambda:[])]
   session.post.return_value=Mock(json=lambda:{'html_url':'https://github.com/example/issues/1'})
   with patch.dict(os.environ,{'GITHUB_TOKEN':'test-not-public','GITHUB_REPOSITORY':'EdoardoTrappetti/quant-portfolio-platform-cloud'}):
    self.assertEqual(notify(root,session=session)['status'],'updated');session.post.assert_called_once()
    existing={'number':1,'body':'<!-- io-investo-broker-monitor -->'}
    session.get.side_effect=[Mock(json=lambda:{'private':True}),Mock(json=lambda:[existing])]
    session.patch.return_value=Mock(json=lambda:{'html_url':'https://github.com/example/issues/1'})
    notify(root,session=session);self.assertEqual(session.post.call_count,1);self.assertEqual(session.patch.call_count,1)
    report['pending_sources']=[];path.write_text(json.dumps(report))
    session.get.side_effect=[Mock(json=lambda:{'private':True}),Mock(json=lambda:[existing])]
    self.assertEqual(notify(root,session=session)['status'],'resolved');self.assertEqual(session.patch.call_args.kwargs['json']['state'],'closed')


class PublicPagePayloadTests(unittest.TestCase):
 def test_trade_republic_uses_labelled_rows_not_hardcoded_positions(self):
  payload=[{'label':1,'value':2},'Commissione di regolamento operazione','1,00 €',{'label':4,'value':5},"Commissione sull'ordine",'Gratis']
  doc=Document('https://traderepublic.com/it-it?openModal=pricing-scheme',json.dumps(payload).encode(),'public_linked_page_data','https://traderepublic.com/it-it/_payload.json')
  self.assertEqual(parsers.tariff('tr_tariff',doc),{'default':[{'fixed_fee':'1.00'}]})
  payload[2]='1,50 €';doc.raw=json.dumps(payload).encode();self.assertEqual(parsers.tariff('tr_tariff',doc)['default'][0]['fixed_fee'],'1.50')
  payload[1]='Unrelated fee';doc.raw=json.dumps(payload).encode()
  with self.assertRaises(FormatError):parsers.tariff('tr_tariff',doc)

class LinkedOfficialDocumentTests(unittest.TestCase):
 def test_public_page_payload_is_discovered_from_actual_preload_link(self):
  from src.brokers.official_sources import Fetcher
  page=b'<html lang="it"><head><link rel="preload" as="fetch" href="/it-it/_payload.json?build=fixture"></head><body>Listino prezzi</body></html>'
  data=[{'label':1,'value':2},'Commissione di regolamento operazione','1,00 €',{'label':4,'value':5},"Commissione sull'ordine",'Gratis']
  responses=[]
  for body in (page,json.dumps(data).encode()):
   response=Mock(status_code=200);response.iter_content.return_value=[body];context=Mock();context.__enter__=Mock(return_value=response);context.__exit__=Mock(return_value=False);responses.append(context)
  session=Mock();session.get.side_effect=responses
  result=Fetcher(session=session).get('https://traderepublic.com/it-it?openModal=pricing-scheme')
  self.assertEqual(result.method,'public_linked_page_data');self.assertEqual(result.data_source,'https://traderepublic.com/it-it/_payload.json?build=fixture')
  self.assertEqual(parsers.tariff('tr_tariff',result)['default'],[{'fixed_fee':'1.00'}]);self.assertEqual(session.get.call_count,2)
