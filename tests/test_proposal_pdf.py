from io import BytesIO
import unittest
from unittest.mock import patch
from pypdf import PdfReader
from src.dashboard.proposal_pdf import build_pdf
from src.dashboard.instrument_details import apply_pending

A='IE00B5BMR087|XETRA|SXR8|EUR';B='IE00B4L5Y983|XETRA|EUNL|EUR'
def proposal():
 rows=[]
 for ident,w in ((A,.6),(B,.4)):
  rows.append({'asset_id':ident,'isin':ident[:12],'ticker':ident.split('|')[2],'name':'Fondo di esempio con accenti e qualità','label':'Azioni','exposure':'us_equity','weight':w,'amount_eur':9990*w,
   'annual_management_administration_percent':'.20','annual_internal_transaction_percent':'.01','kid_date':'2026-01-02','kid_source':'https://www.ishares.com/example.pdf',
   'description':{'tracks':'Indice verificato','summary':'Descrizione del fondo.','main_risk':'Il valore può diminuire.','distribution_policy':'Accumulating'},
   'kid_summary':{'sri':4,'recommended_holding_period':{'value':5,'unit':'years','label':'5 anni'},'pdf_sha256':'a'*64}})
 return {'id':'a'*32,'as_of':'2026-12-29','profile':{'name':'bilanciato'},'portfolio':rows,'costs':{'scenario_trading_cost_eur':10,'scenario':{'fixed_fee_per_order':1,'full_bid_ask_spread_bps':10}},'broker':{'name':'Broker di esempio','plan':'standard'}}

class PDFTests(unittest.TestCase):
 def test_branded_pdf_contains_frozen_allocation_costs_and_kid_details(self):
  with patch('requests.get',side_effect=AssertionError('No source refresh on export')):
   data=build_pdf(proposal(),{'horizon_years':5})
  self.assertTrue(data.startswith(b'%PDF'))
  reader=PdfReader(BytesIO(data));text='\n'.join(p.extract_text() for p in reader.pages)
  self.assertGreaterEqual(len(reader.pages),3)
  for value in ('io investo','60,0%','40,0%','10,00','0,20%','4 su 7','5 anni',A[:12],'Nessun ordine'):
   self.assertIn(value.lower(),text.lower())
  self.assertTrue(any('/Annots' in page for page in reader.pages))
 def test_stored_preferences_take_precedence_over_later_form_changes(self):
  source=proposal();source['preferences']={'horizon_years':3}
  text='\n'.join(p.extract_text() for p in PdfReader(BytesIO(build_pdf(source,{'horizon_years':50}))).pages)
  self.assertNotIn('50 anni',text);self.assertIn('3 anni',text)
 def test_unknown_risk_is_not_replaced_by_profile(self):
  source=proposal()
  for row in source['portfolio']:row.pop('kid_summary')
  text='\n'.join(p.extract_text() for p in PdfReader(BytesIO(build_pdf(source))).pages)
  self.assertIn('Dato non disponibile',text);self.assertNotIn('4 su 7',text)
 def test_invalid_or_short_allocations_fail_instead_of_a_misleading_report(self):
  for value in (-.1,float('nan')):
   source=proposal();source['portfolio'][0]['weight']=value
   with self.assertRaises(ValueError):build_pdf(source)
 def test_long_names_are_wrapped_without_truncating_their_isin(self):
  source=proposal()
  for row in source['portfolio']:row['name']='Nome molto lungo con molte parole per verificare la leggibilità del documento '*3
  text='\n'.join(p.extract_text() for p in PdfReader(BytesIO(build_pdf(source))).pages)
  self.assertIn(A[:12],text);self.assertIn(B[:12],text)

class CatalogSelectionTests(unittest.TestCase):
 def test_add_and_remove_are_explicit_and_broker_specific(self):
  catalog={'assets':[{'asset_id':A,'ticker':'SXR8'},{'asset_id':B,'ticker':'EUNL'}]}
  state={'selected_etfs_trade_republic':[B],'catalog_selection_pending':{'asset_id':A,'broker':'trade_republic','action':'add'}}
  apply_pending(catalog,'trade_republic',state)
  self.assertEqual(state['selected_etfs_trade_republic'],[B,A]);self.assertTrue(state['custom_areas'])
  state['catalog_selection_pending']={'asset_id':A,'broker':'trade_republic','action':'remove'};apply_pending(catalog,'trade_republic',state)
  self.assertEqual(state['selected_etfs_trade_republic'],[B])
 def test_unknown_broker_or_unsupported_asset_cannot_be_selected(self):
  catalog={'assets':[{'asset_id':A,'ticker':'SXR8','broker_availability':{'broker':{'status':'unsupported_product'}}}]}
  for broker in ('broker','another'):
   state={'catalog_selection_pending':{'asset_id':A,'broker':'broker','action':'add'}}
   apply_pending(catalog,broker,state);self.assertNotIn('selected_etfs_'+broker,state)
