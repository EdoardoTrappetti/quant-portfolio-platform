"""User journeys: simple language, explicit calculation, secondary analysis and honest errors."""
import copy
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock,patch
from streamlit.testing.v1 import AppTest
from src.api.service import ServiceError
from src.dashboard.presentation import euros,percent,summary,fingerprint,find_isin
ROOT=Path(__file__).resolve().parents[1]
A='IE00B5BMR087|XETRA|SXR8|EUR';B='LU0290355717|XETRA|XGLE|EUR'
CAT={'assets':[{'asset_id':A,'isin':A[:12],'ticker':'SXR8','name':'Example US fund','exposure':'us_equity','label':'Azioni USA'},
 {'asset_id':B,'isin':B[:12],'ticker':'XGLE','name':'Example bond fund','exposure':'eurozone_government_bonds','label':'Obbligazioni in euro'}]}

def proposal():
 rows=[]
 for a,w in zip(CAT['assets'],(.6,.4)):
  rows.append({**a,'weight':w,'amount_eur':9990*w,'annual_management_administration_percent':'.2','annual_internal_transaction_percent':'.01','kid_date':'2026-01-01','kid_source':'https://example.test/fixture.pdf'})
 return {'schema_version':1,'id':'a'*32,'as_of':'2026-12-10','profile':{'name':'bilanciato'},'portfolio':rows,'decision':'REBALANCE',
   'costs':{'scenario_trading_cost_eur':10,'scenario':{'fixed_fee_per_order':1,'full_bid_ask_spread_bps':10}},
   'similarity':{'alerts':[]},'annual_expected_return':.05,'annual_volatility':.1,'coverage':{},'methodology':{'price_date':'2026-12-09','information_before':'2026-12-01'}}

class SimpleFrontTests(unittest.TestCase):
 def setUp(self):
  self.updates=patch('src.dashboard.investment_app.update_status',return_value={'status':'idle'});self.updates.start();self.addCleanup(self.updates.stop)
  self.updated=patch('src.dashboard.investment_app.last_data_update',return_value='28 dicembre 2026');self.updated.start();self.addCleanup(self.updated.stop)
  self.backend=Mock();self.backend.plan.return_value=proposal()
  self.p1=patch('src.dashboard.investment_app.catalog',return_value=CAT);self.p2=patch('src.dashboard.investment_app.service',return_value=self.backend)
  self.p1.start();self.p2.start();self.addCleanup(self.p1.stop);self.addCleanup(self.p2.stop)
 def app(self):return AppTest.from_file(str(ROOT/'app.py'),default_timeout=30).run()
 def button(self,app,label):return next(b for b in app.button if b.label==label)
 def test_landing_does_not_compute_or_lead_with_performance(self):
  app=self.app();self.assertEqual(len(app.exception),0);self.backend.plan.assert_not_called();self.assertEqual(len(app.metric),0)
  self.assertTrue(any(r.label=='Da dove parti?' for r in app.radio));self.assertTrue(any(b.label=='Crea la mia proposta' for b in app.button))
  self.assertTrue(any('Come funziona' in x.value and 'La proposta si costruisce dopo le tue risposte' in x.value for x in app.markdown))
  self.assertFalse(any('Anteprima illustrativa' in x.value for x in app.markdown))
  self.assertNotIn('proposal',app.session_state)
  self.assertFalse(any(x.label=='Metodo da esplorare' for x in app.selectbox))
  self.assertFalse(any(b.label=='Aggiorna i dati' for b in app.button))
  self.assertTrue(any('Ultimo aggiornamento dei dati: **28 dicembre 2026**' in x.value for x in app.markdown))
 def test_educational_amount_does_not_change_investment_capital(self):
  fixture={'reference_backtest':{'start':'2024-06','end':'2024-07'},'indices':[{'month':'2024-06','index':100.},{'month':'2024-07','index':102.}],
   'source':'https://example.test/series','source_updated':'2024-08-01','fetched_at':'2024-08-02'}
  with patch('src.dashboard.savings_education.load_snapshot',return_value=fixture):
   app=self.app();next(w for w in app.number_input if w.key=='education_amount').set_value(2000).run()
   self.backend.plan.assert_not_called()
   self.button(app,'Crea la mia proposta').click().run()
   self.assertEqual(self.backend.plan.call_args.args[0]['capital'],10000)
 def test_explicit_submit_uses_backend_and_displays_distribution(self):
  app=self.app();self.button(app,'Crea la mia proposta').click().run()
  self.assertEqual(len(app.exception),0);request=self.backend.plan.call_args.args[0]
  self.assertEqual(request['mode'],'new');self.assertEqual(request['capital'],10000);self.assertEqual(request['profile'],'bilanciato');self.assertEqual(request['horizon_years'],5)
  self.assertTrue(any(h.value=='Una proposta da capire, prima di scegliere.' for h in app.get('header')) or 'proposal' in app.session_state)
  self.assertGreater(len(app.get('vega_lite_chart')),0)
  next(w for w in app.number_input if w.key=='amount_True').set_value(20000).run()
  self.assertEqual(self.backend.plan.call_count,1)
  self.assertEqual(app.session_state['proposal_request']['capital'],10000)
  self.assertTrue(any('10.000 €' in x.value for x in app.markdown))
 def test_existing_unlisted_holdings_disable_proposal(self):
  app=self.app();next(r for r in app.radio if r.label=='Da dove parti?').set_value('Ho già investimenti').run()
  next(c for c in app.checkbox if c.key=='other_holdings').set_value(True).run()
  self.assertTrue(self.button(app,'Crea la mia proposta').disabled);self.backend.plan.assert_not_called();self.assertEqual(len(app.exception),0)
 def test_existing_fractional_quantities_are_not_rounded_to_whole_shares(self):
  app=self.app();next(r for r in app.radio if r.label=='Da dove parti?').set_value('Ho già investimenti').run()
  next(w for w in app.multiselect if w.key=='held_ids').set_value([A]).run()
  next(w for w in app.number_input if w.key=='held_q_'+A[:12]).set_value(1.23456789)
  self.button(app,'Crea la mia proposta').click().run()
  self.assertEqual(len(app.exception),0);self.assertAlmostEqual(self.backend.plan.call_args.args[0]['account']['positions'][A],1.23456789,places=10)
 def test_cap_toggle_is_explicit_and_passed_through(self):
  app=self.app();next(c for c in app.number_input if c.key=='max_weight_percent').set_value(40.)
  self.button(app,'Crea la mia proposta').click().run()
  self.assertEqual(len(app.exception),0);self.assertEqual(self.backend.plan.call_args.args[0]['max_weight'],.4)
 def test_infeasible_and_stale_states_are_plain_language(self):
  self.backend.plan.side_effect=ServiceError(409,'ALLOCATION_NOT_FEASIBLE','solver details')
  app=self.app();self.button(app,'Crea la mia proposta').click().run()
  self.assertEqual(len(app.exception),0);self.assertTrue(any('non troviamo una proposta' in x.value for x in app.error));self.assertFalse(any('solver details' in x.value for x in app.error))
  self.p1.stop();self.p1=patch('src.dashboard.investment_app.catalog',side_effect=ServiceError(503,'DATA_REFRESH_REQUIRED','stale'));self.p1.start();self.addCleanup(self.p1.stop)
  app=self.app();self.assertTrue(self.button(app,'Crea la mia proposta').disabled);self.assertEqual(len(app.exception),0)
 def test_block_reason_is_next_to_disabled_submit_without_public_refresh(self):
  self.p1.stop();self.p1=patch('src.dashboard.investment_app.catalog',side_effect=ServiceError(503,'DATA_REFRESH_REQUIRED','stale'));self.p1.start();self.addCleanup(self.p1.stop)
  with patch('src.dashboard.investment_app.update_status',return_value={'status':'idle'}):
   app=self.app();self.assertEqual(len(app.exception),0)
   self.assertTrue(self.button(app,'Crea la mia proposta').disabled)
   self.assertTrue(any('L’aggiornamento è automatico: riprova più tardi' in w.value for w in app.warning))
   self.assertFalse(any(b.label=='Aggiorna i dati' for b in app.button))
   with patch('src.operations.frontend_update.start') as launch:
    self.button(app,'Ricontrolla la disponibilità').click().run()
    launch.assert_not_called();self.assertEqual(len(app.exception),0)
 def test_background_update_disables_calculations_and_recovers_without_public_refresh(self):
  state={'id':'job','status':'running','phase':'kid'}
  with patch('src.dashboard.investment_app.update_status',side_effect=lambda:state.copy()),patch('src.operations.frontend_update.start') as launch:
   app=self.app();self.assertEqual(len(app.exception),0);launch.assert_not_called()
   self.assertTrue(self.button(app,'Crea la mia proposta').disabled)
   self.assertFalse(any(b.label=='Aggiorna i dati' for b in app.button))
   self.assertTrue(any('Aggiornamento automatico in corso' in x.value for x in app.info))
   self.backend.plan.assert_not_called()
   state.update(status='succeeded',phase='complete',message='Dati aggiornati e verificati.')
   app.run();self.assertEqual(len(app.exception),0)
   self.assertFalse(self.button(app,'Crea la mia proposta').disabled)
 def test_missing_update_date_is_explicit_and_never_uses_today_as_a_substitute(self):
  with patch('src.dashboard.investment_app.last_data_update',return_value=None):
   app=self.app();self.assertEqual(len(app.exception),0)
   self.assertTrue(any('La data dell’ultimo aggiornamento non è disponibile.' in x.value for x in app.markdown))
 def test_recent_price_outage_is_explained_without_asking_user_to_refresh_sources(self):
  self.backend.plan.side_effect=ServiceError(503,'RECENT_QUOTES_UNAVAILABLE','provider details')
  app=self.app();self.button(app,'Crea la mia proposta').click().run()
  self.assertEqual(len(app.exception),0)
  self.assertTrue(any('I prezzi recenti non sono disponibili' in x.value for x in app.error))
  self.assertFalse(any(b.label=='Aggiorna i dati' for b in app.button))
 def test_active_identity_ignores_old_style_choice(self):
  app=AppTest.from_file(str(ROOT/'app.py'),default_timeout=30)
  app.session_state['visual_style']='Petrolio · naturale';app.run()
  self.assertEqual(len(app.exception),0)
  self.assertFalse(any(w.key=='visual_style' for w in app.radio))
  from src.dashboard.investment_app import palette
  self.assertEqual(palette()[0],'#125e68')
 def test_palette_switch_preserves_the_existing_proposal_and_does_not_recalculate(self):
  app=self.app();self.button(app,'Crea la mia proposta').click().run()
  request=copy.deepcopy(app.session_state['proposal_request'])
  next(r for r in app.radio if r.key=='site_palette').set_value('Base').run()
  self.assertEqual(len(app.exception),0);self.backend.plan.assert_called_once()
  self.assertEqual(app.session_state['proposal_request'],request)
  self.assertEqual(app.session_state['proposal']['id'],'a'*32)
  next(r for r in app.radio if r.key=='site_palette').set_value('Petrolio e salvia').run()
  self.assertEqual(len(app.exception),0);self.backend.plan.assert_called_once()
  self.assertNotIn('site_palette',request)
 def history(self,ident='a'*32,capital=2000):
  return {'status':'ok','proposal_id':ident,'start':'2024-06-01','end':'2026-11-01','first_execution':'2024-06-03','final_valuation':'2026-12-01',
   'period_shortened':True,'complete_months':30,'model_unavailable_months':['2025-12'],
   'strategy':{'assets':[A,B],'capital':capital,'profile':{'name':'bilanciato','gamma':10},'max_weight':.65,
    'horizon_years':7,'window':'rolling','dynamics':'markov','fee':1,'spread_bps':10,'inflation':None},
   'result':{'total_net_return':.1,'annualized_volatility_daily':.05,'maximum_drawdown_daily':.04,'trading_cost':12,
    'daily':[{'date':'2024-06-03','value':capital},{'date':'2024-07-01','value':capital*1.1}]}}
 def advanced_app(self,with_proposal=True):
  app=AppTest.from_string("import streamlit as st\nfrom src.dashboard.investment_app import strategy_statistics\np=st.session_state.get('proposal')\nif p: strategy_statistics(p)\nelse: st.info('Prima crea una proposta')",default_timeout=30)
  if with_proposal:app.session_state['proposal']=proposal()
  return app.run()
 def test_no_proposal_means_no_generic_performance(self):
  app=self.advanced_app(False)
  self.assertEqual(len(app.exception),0);self.assertEqual(len(app.metric),0)
  self.backend.proposal_performance.assert_not_called();self.backend.performance.assert_not_called()
  self.assertTrue(any('Prima crea una proposta' in x.value for x in app.info))
 def test_historical_stats_follow_saved_proposal_and_explain_shorter_period(self):
  self.backend.proposal_performance.return_value=self.history()
  app=self.advanced_app()
  self.assertEqual(len(app.exception),0);self.assertEqual(len(app.metric),4)
  self.backend.proposal_performance.assert_called_once_with('a'*32);self.backend.performance.assert_not_called()
  self.assertEqual(len(app.selectbox),0);self.assertEqual(len(app.multiselect),0)
  self.assertTrue(any('30 mesi' in x.value and 'history-period-note' in x.value for x in app.markdown))
  self.assertTrue(any('ricalcolati ogni mese' in x.value for x in app.markdown))
  self.assertTrue(any('history-promise' in x.value and 'non sono una garanzia per il futuro' in x.value for x in app.markdown))
  self.assertGreater(len(app.get('vega_lite_chart')),0)
  second=proposal();second['id']='b'*32;app.session_state['proposal']=second
  self.backend.proposal_performance.return_value=self.history('b'*32,12345)
  app.run();self.assertEqual(len(app.exception),0)
  self.backend.proposal_performance.assert_called_with('b'*32)
  self.assertTrue(any('12.345' in x.value for x in app.markdown))
 def test_history_unavailable_or_mismatched_cannot_show_other_strategy(self):
  self.backend.proposal_performance.side_effect=ServiceError(409,'STRATEGY_HISTORY_UNAVAILABLE','unavailable')
  app=self.advanced_app();self.assertEqual(len(app.exception),0);self.assertEqual(len(app.metric),0)
  self.backend.performance.assert_not_called()
  self.backend.proposal_performance.side_effect=None;self.backend.proposal_performance.return_value=self.history('b'*32)
  app=self.advanced_app();self.assertEqual(len(app.metric),0);self.assertGreater(len(app.error),0)
 def ledger(self):
  row={'sequence':1,'date':'2024-06-03','asset_id':A,'ticker':'SXR8','side':'BUY','quantity_model_units':2.5,'mid_price_eur':100,'execution_price_eur':100.05,
   'midpoint_value_eur':250,'execution_value_eur':250.125,'commission_eur':1,'spread_cost_eur':.125,'fx_cost_eur':0,'total_cost_eur':1.125,'cash_flow_eur':-251.125}
  return {'status':'ok','proposal_id':'a'*32,'simulation':True,'start':'2024-06-03','end':'2026-12-01','profile':'bilanciato','rows':[row],'months':[],
   'totals':{'orders':1,'volume_eur':250.125,'buy_volume_eur':250.125,'sell_volume_eur':0,'commissions_eur':1,'spread_eur':.125,'fx_eur':0,'total_cost_eur':1.125}}
 def test_statistics_now_follow_costs_on_the_journey(self):
  self.backend.proposal_performance.return_value=self.history()
  app=self.app();self.button(app,'Crea la mia proposta').click().run()
  self.assertEqual(len(app.exception),0);self.assertEqual(len(app.metric),4)
  headers=[w.value for w in app.get('subheader')]
  self.assertIn('La strategia del tuo percorso',headers)
  self.backend.proposal_performance.assert_called_with('a'*32)
 def test_advanced_page_shows_ledger_and_filter_can_yield_no_trades(self):
  self.backend.proposal_transactions.return_value=self.ledger()
  app=AppTest.from_string('from src.dashboard.investment_app import advanced\nadvanced()',default_timeout=30)
  app.session_state['proposal']=proposal();app.run()
  self.assertEqual(len(app.exception),0);self.assertEqual(len(app.metric),4)
  self.assertTrue(any('non transazioni effettuate' in w.value for w in app.info))
  self.assertEqual(len(app.get('vega_lite_chart')),0);self.assertEqual(len(app.dataframe),2)
  self.backend.proposal_transactions.assert_called_once_with('a'*32)
  next(w for w in app.selectbox if w.label=='Operazione').set_value('Vendite').run()
  self.assertEqual(len(app.exception),0);self.assertTrue(any('Nessuna operazione' in w.value for w in app.info))
  self.assertEqual(len(app.download_button),2)
 def test_advanced_rejects_another_proposals_ledger(self):
  wrong=self.ledger();wrong['proposal_id']='b'*32;self.backend.proposal_transactions.return_value=wrong
  app=AppTest.from_string('from src.dashboard.investment_app import advanced\nadvanced()',default_timeout=30)
  app.session_state['proposal']=proposal();app.run()
  self.assertEqual(len(app.exception),0);self.assertEqual(len(app.metric),0)
  self.assertTrue(any('non è disponibile' in w.value for w in app.info))
 def test_returning_to_journey_restores_calculated_preferences(self):
  app=AppTest.from_file(str(ROOT/'app.py'),default_timeout=30)
  app.session_state['proposal_request']={'mode':'new','capital':2000,'profile':'prudente','horizon_years':10,'remove_etf_cap':True,'asset_ids':[A,B]}
  app.run();self.assertEqual(len(app.exception),0)
  self.assertEqual(next(w for w in app.number_input if w.key=='amount_True').value,2000)
  self.assertEqual(next(w for w in app.number_input if w.key=='horizon').value,10)
  self.assertEqual(next(w for w in app.radio if w.key=='risk_profile').value,'prudente')
  self.assertEqual(next(w for w in app.number_input if w.key=='max_weight_percent').value,100.)
  self.assertTrue(next(w for w in app.toggle if w.key=='custom_areas').value)
  self.button(app,'Crea la mia proposta').click().run()
  self.assertEqual(len(app.exception),0)
  self.assertEqual(set(self.backend.plan.call_args.args[0]['asset_ids']),{A,B})
 def test_method_page_is_separate_and_no_orders_claim(self):
  app=AppTest.from_string('from src.dashboard.investment_app import method\nmethod()',default_timeout=30).run()
  self.assertEqual(len(app.exception),0);self.backend.plan.assert_not_called();self.assertTrue(any('Non ci colleghiamo al conto' in w.value for w in app.markdown))
 def test_explicit_multiselect_never_adds_unselected_funds(self):
  app=self.app();next(w for w in app.toggle if w.key=='custom_areas').set_value(True).run()
  next(w for w in app.multiselect if w.key=='selected_etfs_trade_republic').set_value([A,B]).run()
  self.button(app,'Crea la mia proposta').click().run()
  self.assertEqual(len(app.exception),0);self.assertEqual(self.backend.plan.call_args.args[0]['asset_ids'],[A,B])
 def test_empty_manual_selection_disables_submit_with_reason(self):
  app=self.app();next(w for w in app.toggle if w.key=='custom_areas').set_value(True).run()
  self.assertTrue(self.button(app,'Crea la mia proposta').disabled)
  self.assertTrue(any('Scegli almeno uno strumento' in x.value for x in app.warning))
 def test_broker_choice_is_sent_and_unknown_availability_requires_confirmation(self):
  data=copy.deepcopy(CAT);data['brokers']=[{'id':'trade_republic','label':'Trade Republic','available':True},{'id':'scalable_free_gettex','label':'Scalable FREE · gettex','available':True}]
  for a in data['assets']:a['broker_availability']={'scalable_free_gettex':{'status':'needs_account_confirmation'}}
  with patch('src.dashboard.investment_app.catalog',return_value=data):
   app=self.app();next(w for w in app.selectbox if w.key=='broker_profile').set_value('scalable_free_gettex').run()
   self.assertTrue(self.button(app,'Crea la mia proposta').disabled)
   next(w for w in app.toggle if w.key=='custom_areas').set_value(True).run()
   next(w for w in app.multiselect if w.key=='selected_etfs_scalable_free_gettex').set_value([A,B]).run()
   self.assertTrue(self.button(app,'Crea la mia proposta').disabled)
   next(w for w in app.checkbox if w.key=='confirm_availability_scalable_free_gettex').set_value(True).run()
   self.button(app,'Crea la mia proposta').click().run()
   self.assertEqual(len(app.exception),0);request=self.backend.plan.call_args.args[0]
   self.assertEqual(request['broker_profile'],'scalable_free_gettex');self.assertEqual(request['confirmed_asset_ids'],[A,B])

 def test_fineco_plan_selection_terms_and_numeric_limit(self):
  cat=copy.deepcopy(CAT)
  cat['brokers']=[{'id':'trade_republic','broker':'Trade Republic','label':'Trade Republic','plan':'standard','available':True},
   {'id':'fineco_trading','broker':'Fineco','label':'Fineco Trading','plan':'Trading','available':True},
   {'id':'fineco_trading_under30','broker':'Fineco','label':'Fineco Under 30','plan':'Trading Under 30','available':True,'requires_account_terms_confirmation':True}]
  for a in cat['assets']:a['broker_availability']={k:{'status':'public_listed'} for k in ('trade_republic','fineco_trading','fineco_trading_under30')}
  with patch('src.dashboard.investment_app.catalog',return_value=cat):
   app=self.app();next(w for w in app.selectbox if w.key=='broker_profile').set_value('fineco_trading').run()
   self.assertEqual(len(next(w for w in app.selectbox if w.key=='broker_profile').options),2)
   next(w for w in app.selectbox if w.key=='selected_plan_fineco_trading').set_value('fineco_trading_under30').run()
   self.assertTrue(self.button(app,'Crea la mia proposta').disabled)
   next(w for w in app.checkbox if w.key=='confirm_terms_fineco_trading_under30').set_value(True).run()
   next(w for w in app.number_input if w.key=='max_weight_percent').set_value(50.)
   self.button(app,'Crea la mia proposta').click().run()
   self.assertEqual(len(app.exception),0);request=self.backend.plan.call_args.args[0]
   self.assertEqual(request['broker_profile'],'fineco_trading_under30');self.assertTrue(request['account_terms_confirmed']);self.assertEqual(request['max_weight'],.5)




 def test_catalog_selection_restricts_the_request_without_automatic_calculation(self):
  app=self.app()
  for ident in (A,B):
   app.session_state['catalog_selection_pending']={'asset_id':ident,'broker':'trade_republic','action':'add'}
   app.run();self.assertEqual(len(app.exception),0);self.backend.plan.assert_not_called()
  chosen=next(w for w in app.multiselect if w.key=='selected_etfs_trade_republic')
  self.assertEqual(chosen.value,[A,B])
  self.button(app,'Crea la mia proposta').click().run()
  self.assertEqual(self.backend.plan.call_args.args[0]['asset_ids'],[A,B])
 def test_pdf_export_keeps_the_request_of_the_displayed_proposal(self):
  with patch('src.dashboard.investment_app.build_pdf',return_value=b'%PDF-fixture') as export:
   app=self.app();self.button(app,'Crea la mia proposta').click().run()
   next(w for w in app.number_input if w.key=='amount_True').set_value(20000).run()
   self.assertEqual(len(app.exception),0);self.assertEqual(self.backend.plan.call_count,1)
   self.assertEqual(export.call_args.args[1]['capital'],10000)
   self.assertTrue(any(b.label=='Scarica la proposta in PDF' for b in app.download_button))
 def test_unknown_catalog_trigger_does_not_open_an_instrument(self):
  with patch('src.dashboard.investment_app.render_catalog_carousel',return_value='not-a-catalog-asset'),patch('src.dashboard.investment_app.instrument_dialog') as dialog:
   app=self.app();self.assertEqual(len(app.exception),0);dialog.assert_not_called();self.backend.plan.assert_not_called()

class ViewModelTests(unittest.TestCase):
 def test_last_update_uses_verified_snapshot_date_with_italian_format(self):
  from src.dashboard.investment_app import last_data_update
  with tempfile.TemporaryDirectory() as temp:
   root=Path(temp);p=root/'data/processed/frontend_ready/monthly_snapshot.json';p.parent.mkdir(parents=True)
   self.assertIsNone(last_data_update(root))
   p.write_text(json.dumps({'status':'verified','completed_at':'2020-06-30T23:30:00+00:00','generated_at':'2099-01-01'}))
   self.assertEqual(last_data_update(root),'1 luglio 2020')
   for value in ({'status':'failed','completed_at':'2020-06-30T23:30:00+00:00'},
                 {'status':'verified','completed_at':'2099-01-01T00:00:00+00:00'},
                 {'status':'verified','completed_at':'2020-06-30'},[]):
    p.write_text(json.dumps(value));self.assertIsNone(last_data_update(root))
 def test_localized_format_and_export_preserve_cost_caveat(self):
  self.assertEqual(euros(1234.5,2),'1.234,50 €');self.assertEqual(percent(.654),'65,4%')
  text=summary(proposal());self.assertIn('nessun acquisto',text.lower());self.assertIn('10,00 €',text);self.assertIn('sono una simulazione',text.lower())
 def test_changed_preferences_have_a_different_identity(self):
  self.assertEqual(fingerprint({'capital':100,'profile':'a'}),fingerprint({'profile':'a','capital':100}))
  self.assertNotEqual(fingerprint({'capital':100}),fingerprint({'capital':101}))
 def test_isin_is_not_guessed_from_ambiguous_documents(self):
  with self.assertRaises(ValueError):find_isin(b'not a PDF')
  reader=Mock();reader.is_encrypted=False;reader.pages=[Mock()];reader.pages[0].extract_text.return_value='ISIN IE00B5BMR087 and IE00B4L5Y983'
  with patch('pypdf.PdfReader',return_value=reader):
   with self.assertRaises(ValueError):find_isin(b'%PDF-fixture')
   reader.pages[0].extract_text.return_value='ISIN IE00B5BMR087';self.assertEqual(find_isin(b'%PDF-fixture'),'IE00B5BMR087')
if __name__=='__main__':unittest.main()
