import tempfile,unittest
from pathlib import Path
from src.etf.kid_summary import parse_summary_text,verified_summary

class KIDSummaryTests(unittest.TestCase):
 def test_explicit_italian_and_english_sentences(self):
  for phrase in ('Abbiamo classificato questo prodotto al livello 4 su 7.','Abbiamo classificato questo Fondo al livello 4 su 7.','Il prodotto è stato classiﬁcato al livello 4 su 7.','We have classified this product as 4 out of 7.'):
   data=parse_summary_text([phrase+' Periodo di detenzione raccomandato: 5 anni.'])
   self.assertEqual(data['sri'],4);self.assertEqual(data['recommended_holding_period']['label'],'5 anni')
 def test_chart_numbers_and_conflicting_classifications_are_not_guesses(self):
  self.assertIsNone(parse_summary_text(['Indicatore di rischio: 1 2 3 4 5 6 7'])['sri'])
  self.assertIsNone(parse_summary_text(['We have classified this product as 3 out of 7. We have classified this product as 4 out of 7.'])['sri'])
 def test_holding_units_singular_and_ambiguous_values(self):
  for text,kind in [('1 anno','years'),('6 mesi','months'),('1 giorno','days')]:
   self.assertEqual(parse_summary_text(['Periodo di detenzione raccomandato: '+text])['recommended_holding_period']['unit'],kind)
  self.assertIsNone(parse_summary_text(['Recommended holding period: 3 years. Recommended holding period: 5 years.'])['recommended_holding_period'])
 def test_unverified_archives_remain_unavailable(self):
  with tempfile.TemporaryDirectory() as folder:
   record={'source':'https://www.ishares.com/example.pdf','local_path':str(Path(folder)/'outside.pdf'),'pdf_sha256':'0'*64,'document_date':'2026-01-01','annual_percent':'.2'}
   self.assertEqual(verified_summary(record,'IE00B4L5Y983',folder)['status'],'requires_review')
   self.assertIsNone(verified_summary(record,'IE00B4L5Y983',folder)['sri'])
