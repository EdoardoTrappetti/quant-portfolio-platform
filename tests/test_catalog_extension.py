import json
from datetime import date
from decimal import Decimal
from contextlib import closing
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import patch,Mock
import numpy as np
from src.data_collection.etf_universe_pipeline import load_catalog,asset_id
from src.portfolio.universe_selection import resolve,candidates,build_selection
from src.portfolio.personalized_allocation import risk_constraints,load_profile
from src.portfolio.profile_policy_checks import check
from src.etf.catalog_sync import sync,discover_from_product_page
from src.etf.kid_document_ingestion import ingest,official_pdf
from src.etf.etf_kid_parser import KIDCosts
ROOT=Path(__file__).resolve().parents[1]
ISIN='IE00BF4RFH31';URL='https://www.ishares.com/gls-download/literature/kiid/test.pdf'

class CatalogueExtensionTests(unittest.TestCase):
 def test_new_exposures_and_equity_risk_budget(self):
  c=load_catalog(ROOT/'config/investment_catalog.json')
  self.assertEqual(resolve(c,'small cap'),'developed_small_cap_equity')
  self.assertEqual(resolve(c,'bond inflazione'),'eurozone_inflation_linked_bonds')
  small=candidates(c,'small cap')[0];bond=candidates(c,'bond inflazione')[0]
  self.assertEqual((small['isin'],bond['isin']),(ISIN,'IE00B0M62X26'))
  _,A,_=risk_constraints([small,bond],load_profile(ROOT/'config/risk_profiles.json','prudente'),.65)
  np.testing.assert_array_equal(A[0],[1,0])
 def test_unresolved_instruments_disabled_and_italian_replacement_available(self):
  c=load_catalog(ROOT/'config/investment_catalog.json');disabled=[a for a in c['assets'] if not a.get('enabled',True)]
  self.assertEqual(len(disabled),9)
  self.assertEqual(candidates(c,'Italia')[0]['isin'],'FR0014002H76')
  with self.assertRaises(ValueError):build_selection(ROOT/'config/investment_catalog.json',['USA'],{'USA':'IE00B53SZB19'})
 def test_old_experiment_catalogue_is_unchanged(self):
  old=load_catalog(ROOT/'config/investment_catalog_research_v1.json');self.assertEqual(len(old['assets']),29)
  config=json.loads((ROOT/'config/backend_suite.json').read_text());self.assertEqual(config['catalog'],'config/investment_catalog_research_v1.json')
 def test_profile_mathematical_checks(self):
  a=check(ROOT/'config/risk_profiles.json');b=check(ROOT/'config/risk_profiles.json')
  self.assertEqual(a,b);self.assertEqual(len(a['cases']),24);self.assertEqual(a['independent_suitability_review'],'not_performed')

class KIDIngestionTests(unittest.TestCase):
 def setUp(self):
  self.tmp=tempfile.TemporaryDirectory();self.root=Path(self.tmp.name);self.db=self.root/'etf.sqlite';self.docs=self.root/'documents'
  sync(ROOT/'config/investment_catalog.json',self.db,as_of=date(2026,12,9),documents_dir=self.docs)
  self.file=self.root/'upload.pdf';self.file.write_bytes(b'%PDF-fixture')
  self.costs=KIDCosts('2026-09-01',Decimal('.35'),Decimal('.02'))
 def tearDown(self):self.tmp.cleanup()
 def call(self,**kw):return ingest(isin=ISIN,database=self.db,documents=self.docs,as_of=date(2026,12,9),**kw)
 def count(self):
  with closing(sqlite3.connect(self.db)) as c:return c.execute('select count(*) from etf_costs where isin=?',(ISIN,)).fetchone()[0]
 def test_upload_alone_not_authenticated_and_not_recorded(self):
  with patch('src.etf.kid_document_ingestion.parse_kid_pdf',return_value=self.costs):r=self.call(pdf_path=self.file)
  self.assertEqual(r['status'],'parsed_upload_requires_official_source_verification');self.assertEqual(self.count(),0)
 def test_official_document_archived_and_idempotent(self):
  with patch('src.etf.kid_document_ingestion.official_pdf',return_value=(URL,self.file.read_bytes())),patch('src.etf.kid_document_ingestion.parse_kid_pdf',return_value=self.costs):
   a=self.call(official_url=URL);b=self.call(official_url=URL,pdf_path=self.file)
  self.assertEqual(a,b);self.assertEqual(self.count(),1);self.assertTrue(Path(a['local_path']).exists())
  self.assertEqual(a['annual_internal_transaction_percent'],'.02' if False else '0.02')
 def test_uploaded_mismatch_and_future_date_rejected(self):
  with patch('src.etf.kid_document_ingestion.official_pdf',return_value=(URL,b'%PDF-other')):
   with self.assertRaisesRegex(ValueError,'match'):self.call(official_url=URL,pdf_path=self.file)
  with patch('src.etf.kid_document_ingestion.parse_kid_pdf',return_value=KIDCosts('2027-01-01',Decimal('.1'),None)):
   with self.assertRaisesRegex(ValueError,'Future'):self.call(pdf_path=self.file)
  self.assertEqual(self.count(),0)
 def test_untrusted_host_is_rejected_before_request(self):
  session=Mock()
  with self.assertRaises(ValueError):official_pdf('https://www.ishares.com.evil.test/x',session)
  session.get.assert_not_called()
 def test_issuer_html_discovers_exact_priips_document(self):
  a=next(x for x in load_catalog(ROOT/'config/investment_catalog.json')['assets'] if x['isin']==ISIN)
  url=f'https://www.ishares.com/gls-download/literature/kiid/eu-priips-test-{ISIN.lower()}-it.pdf'
  response=Mock(url=a['source'],content=b'small',text=f'<a href="{url}">KID</a>')
  with patch('src.etf.catalog_sync.requests.get',return_value=response):self.assertEqual(discover_from_product_page(a),url)
  response.text='<a href="https://www.ishares.com/wrong.pdf">other document</a>'
  with patch('src.etf.catalog_sync.requests.get',return_value=response):
   with self.assertRaises(ValueError):discover_from_product_page(a)

if __name__=='__main__':unittest.main()
