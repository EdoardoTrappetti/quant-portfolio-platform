"""Offline regression tests for issuer evidence, units, identities and honest coverage."""
from copy import deepcopy
from decimal import Decimal
from datetime import date
import hashlib
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from src.data_collection.fund_holdings_collector import (parse_ishares,parse_amundi,parse_vanguard,parse_dws,consolidate,collect,Fetcher,country)
from src.etf.etf_kid_parser import parse_kid_text,KIDParseError
from src.portfolio.lookthrough import validate,analyze
from src.etf.catalog_sync import sync
ROOT=Path(__file__).resolve().parents[1]
ISIN='IE00B5BMR087'
HEADER=f"Documento contenente le informazioni chiave\n{ISIN}\nData di produzione del documento contenente le informazioni chiave: 05/06/2026"

class ParserTests(unittest.TestCase):
    def test_split_column_management_never_becomes_transaction_rate(self):
        body="""Commissioni   di   gestione   e   altri      0,35% del valore dell'investimento all'anno.
costi amministrativi o di esercizio

 0,05%  del  valore  dell'investimento  all'anno. Stima
Costi di transazione     vendita degli investimenti sottostanti
Oneri accessori sostenuti
Commissioni di performance   Nessuna"""
        r=parse_kid_text([HEADER,body],ISIN)
        self.assertEqual(r.ongoing_percent,Decimal('.35'));self.assertEqual(r.transaction_percent,Decimal('.05'))
    def test_missing_management_rate_does_not_take_transaction_rate(self):
        body="Commissioni di gestione e altri costi amministrativi\n0,05% del valore dell'investimento all'anno.\nCosti di transazione"
        with self.assertRaises(KIDParseError):parse_kid_text([HEADER,body],ISIN)

    def test_numeric_date_unique_isin_and_kiid_rejected(self):
        body="Commissioni di gestione e    0,20% del valore dell'investimento all'anno."
        self.assertEqual(parse_kid_text([HEADER,body],ISIN).document_date,'2026-06-05')
        for first in (HEADER+' IE00B4L5Y983',HEADER.replace('05/06/2026','31/02/2026'),HEADER.replace('Documento contenente le informazioni chiave','Key Investor Information')):
            with self.assertRaises(KIDParseError):parse_kid_text([first,body],ISIN)
    def test_duplicate_cost_labels_are_ambiguous(self):
        line="Commissioni di gestione e altri costi amministrativi    0,20% del valore dell'investimento all'anno."
        with self.assertRaises(KIDParseError):parse_kid_text([HEADER,line+'\n'+line],ISIN)

class AdapterTests(unittest.TestCase):
    def ish(self):
        points={k:{'value':v} for k,v in {'asOfDate':20261208,'holdingPercent':[60,40],'isin':['US0378331005','US5949181045'],
              'issueName':['Apple','Microsoft'],'countryOfRisk':['United States']*2,'sectorName':['IT']*2,'assetClass':['Equity']*2}.items()}
        return {'productId':253743,'componentsByNameMap':{'holdings':{'containersByNameMap':{'all':{'dataPointsByNameMap':points}}}}}
    def test_ishares_exact_product_arrays_and_units(self):
        p=self.ish();day,rows,n=parse_ishares(p,'253743');self.assertEqual(day,'2026-12-08');self.assertEqual(rows[0]['weight'],.6);self.assertEqual(n,2)
        with self.assertRaises(ValueError):parse_ishares(p,'999')
        p['componentsByNameMap']['holdings']['containersByNameMap']['all']['dataPointsByNameMap']['isin']['value'].pop()
        with self.assertRaises(ValueError):parse_ishares(p,'253743')
    def test_ishares_response_cap_is_not_complete(self):
        p=self.ish();p['componentsByNameMap']['holdings']['containersByNameMap']['all']['dataPointsByNameMap']['holdingPercent']['value']=[.005]*20000
        with self.assertRaisesRegex(ValueError,'cap'):parse_ishares(p,'253743')
    def test_amundi_fraction_weights_signed_cash_and_count(self):
        p={'products':[{'productId':ISIN,'composition':{'totalNumberOfInstruments':2,'compositionData':[
            {'weight':1.04,'compositionCharacteristics':{'weight':1.04,'date':'2026-12-08','isin':'US0378331005','name':'Apple','type':'EQUITY_ORDINARY','countryOfRisk':'United States'}},
            {'weight':-.04,'compositionCharacteristics':{'weight':-.04,'date':'2026-12-08','name':'Cash','type':'CASH'}}]}}]}
        day,rows,n=parse_amundi(p,ISIN);self.assertEqual(rows[1]['weight'],-.04);self.assertAlmostEqual(sum(r['weight'] for r in rows),1)
        with self.assertRaises(ValueError):parse_amundi(p,'IE00B4L5Y983')
        p['products'][0]['composition']['totalNumberOfInstruments']=3
        with self.assertRaises(ValueError):parse_amundi(p,ISIN)
    def vg(self,cursor=None,date='2026-10-31',count=1):
        return {'data':{'borHoldings':[{'holdings':{'totalHoldings':count,'lastItemKey':cursor,'items':[
            {'isin':'US0378331005','securityLongDescription':'Apple','marketValuePercentage':50,'bloombergIsoCountry':'US','gicsSectorDescription':'IT','effectiveDate':date,'securityType':'EQ.STOCK','issuerName':'Apple'}]}}]}}
    def test_vanguard_requires_final_page_count_and_consistent_date(self):
        with self.assertRaises(ValueError):parse_vanguard([self.vg('next',count=2)])
        a=self.vg('next',count=2);b=self.vg(count=2);_,rows,n=parse_vanguard([a,b]);self.assertEqual(n,2);self.assertEqual(rows[0]['weight'],.5);self.assertIsNone(rows[0]['issuer_id'])
        with self.assertRaises(ValueError):parse_vanguard([a,self.vg(count=2,date='2026-11-30')])
    def test_dws_uses_unrounded_weight_and_labelled_source_date(self):
        fields=['ISIN','Name','% Weight','Country','Industry','Asset class'];keys=['header']+['column_'+str(i) for i in range(5)]
        row={k:{'value':v} for k,v in zip(keys,['US0378331005','Apple','0.164%','United States','Unknown','Equity'])};row['column_1']['sortValue']=.16403429
        p={'tables':[{'columns':[{'key':k,'value':v} for k,v in zip(keys,fields)],'disclaimers':[{'text':'<p>Source: DWS 08/12/2026</p>'}],'values':[row]}]}
        day,rows,_=parse_dws(p);self.assertEqual(day,'2026-12-08');self.assertAlmostEqual(rows[0]['weight'],.0016403429);self.assertIsNone(rows[0]['sector'])
        p['tables'][0]['disclaimers']=[]
        with self.assertRaises(ValueError):parse_dws(p)
    def test_consolidation_keeps_identity_and_exposes_classification_conflict(self):
        rows=consolidate([{'security_id':'S','weight':.2,'country':'US'},{'security_id':'S','weight':.3,'country':'GB'}])
        self.assertEqual(len(rows),1);self.assertEqual(rows[0]['weight'],.5);self.assertIsNone(rows[0]['country']);self.assertIsNone(country('Unknown Country'))
    def test_no_network_to_unapproved_host(self):
        with tempfile.TemporaryDirectory() as d,patch('requests.request') as request:
            with self.assertRaises(ValueError):Fetcher(d).get('https://unverified.test/data')
            request.assert_not_called()

class LookthroughTests(unittest.TestCase):
    def snapshot(self):
        return {'schema_version':2,'fund_isin':ISIN,'holdings_date':'2026-12-08','available_on':'2026-12-10T09:00:00Z','source':'https://www.ishares.com/test',
            'source_complete':True,'positions':[{'security_id':'ISIN:US0378331005','name':'Apple','country':'US','sector':'IT','weight':1.04,'position_type':'EQUITY'},
                {'weight':-.04,'position_type':'CASH'}],'reported_net_weight':1.,'reported_gross_weight':1.08}
    def test_signed_components_preserved_and_coverage_cannot_hide_unknown_cash(self):
        s=validate(self.snapshot());self.assertEqual(s['positions'][1]['weight'],-.04)
        with tempfile.TemporaryDirectory() as d:
            Path(d,'full.json').write_text(json.dumps(s));r=analyze([{'asset_id':ISIN+'|X|T|EUR','weight':1}],d,as_of='2026-12-10T10:00:00Z')
        self.assertAlmostEqual(r['dimensions']['security']['known_portfolio_weight'],1.04/1.08)
        self.assertAlmostEqual(r['dimensions']['security']['exposures'][0]['weight'],1.04)
        self.assertEqual(r['dimensions']['issuer']['known_portfolio_weight'],0)
    def test_unsigned_old_schema_and_undocumented_short_equity_blocked(self):
        s=self.snapshot();s['schema_version']=1
        with self.assertRaises(ValueError):validate(s)
        s=self.snapshot();s['positions'][1]['position_type']='EQUITY'
        with self.assertRaises(ValueError):validate(s)
        s=self.snapshot();s['reported_net_weight']=.9
        with self.assertRaises(ValueError):validate(s)
    def test_fresh_full_source_preferred_over_sector_only_but_not_future(self):
        with tempfile.TemporaryDirectory() as d:
            s=self.snapshot();Path(d,'full.json').write_text(json.dumps(s));m=deepcopy(s);m.update(schema_version=1,positions=[],holdings_date='2026-12-09',aggregate_exposures={'sector':[{'id':'IT','weight':1}]});m.pop('reported_net_weight');m.pop('reported_gross_weight');Path(d,'marginal.json').write_text(json.dumps(m))
            a=[{'asset_id':ISIN+'|X|T|EUR','weight':1}]
            self.assertGreater(analyze(a,d,as_of='2026-12-10T10:00:00Z')['dimensions']['security']['known_portfolio_weight'],.9)
            self.assertEqual(analyze(a,d,as_of='2026-12-09T10:00:00Z')['dimensions']['security']['known_portfolio_weight'],0)
    def test_offline_integrity_and_deterministic_replay(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);s=self.snapshot();raw=root/'source.raw';raw.write_bytes(b'actual immutable test evidence');s['raw_evidence']=[{'path':str(raw),'sha256':hashlib.sha256(raw.read_bytes()).hexdigest()}]
            s['reported_gross_weight']=1.08;path=root/(ISIN+'_full_test.json');path.write_text(json.dumps(s));catalog=root/'catalog.json';catalog.write_text(json.dumps({'assets':[{'isin':ISIN,'ticker':'T','product_type':'ETF','enabled':True}]}))
            a=collect(catalog,root,root,offline=True);b=collect(catalog,root,root,offline=True)
            self.assertEqual(a['coverage'],b['coverage']);self.assertEqual(a['coverage'][0]['status'],'acquired')
            raw.write_bytes(b'changed');self.assertEqual(collect(catalog,root,root,offline=True)['coverage'][0]['status'],'requires_review')


class CachedKIDTests(unittest.TestCase):
    def test_archived_pdf_reparsed_hash_checked_and_exact_database_cost_required(self):
        from src.etf.catalog_sync import cached_document
        from src.etf.etf_kid_parser import KIDCosts
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);pdf=root/(ISIN+'_2026-06-05_test.pdf');pdf.write_bytes(b'%PDF-fixture')
            metadata=pdf.with_suffix('.json');metadata.write_text(json.dumps({'source':'https://www.ishares.com/test.pdf','pdf_sha256':hashlib.sha256(pdf.read_bytes()).hexdigest()}))
            existing=('https://www.ishares.com/original.pdf','2026-06-05','.35')
            with patch('src.etf.catalog_sync.parse_kid_pdf',return_value=__import__('src.etf.etf_kid_parser',fromlist=['KIDCosts']).KIDCosts('2026-06-05',Decimal('.35'),Decimal('.05'))):
                r=cached_document({'isin':ISIN},existing,root);self.assertEqual(r['status'],'cached_verified_cost');self.assertEqual(r['internal_transaction_percent'],'0.05');self.assertEqual(r['database_source'],existing[0])
                self.assertEqual(cached_document({'isin':ISIN},(existing[0],existing[1],'.99'),root)['status'],'requires_document_review')
                pdf.write_bytes(b'changed');self.assertEqual(cached_document({'isin':ISIN},existing,root)['status'],'requires_document_review')
    def test_database_only_cost_is_not_verified_document_coverage(self):
        from src.etf.catalog_sync import cached_document
        with tempfile.TemporaryDirectory() as d:
            self.assertEqual(cached_document({'isin':ISIN},('https://www.ishares.com/old','2026-06-05','.35'),d)['status'],'requires_document_review')

if __name__=='__main__':unittest.main()
