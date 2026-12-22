"""Presentation uses the four-ETF report and exposes real research views."""
import unittest
from pathlib import Path
from streamlit.testing.v1 import AppTest
ROOT=Path(__file__).resolve().parents[1]

class PresentationTest(unittest.TestCase):
    def test_all_pages_and_first_real_probability_month(self):
        app=AppTest.from_file(str(ROOT/'research_app.py'),default_timeout=30).run()
        self.assertEqual(len(app.exception),0)
        self.assertEqual(len(app.metric),4)
        for page in ['Regimi macro','Statistiche avanzate','Universo ETF','Metodo e stato del progetto','Portafoglio']:
            app.sidebar.radio[0].set_value(page).run()
            self.assertEqual(len(app.exception),0,page)
            if page=='Regimi macro':
                self.assertEqual(next(w for w in app.selectbox if w.label=='Mese di decisione fuori campione').value,'2023-11')
                self.assertGreater(len(app.get('vega_lite_chart')),0)
        app.sidebar.selectbox[0].set_value('Espansivo').run()
        app.sidebar.selectbox[1].set_value('Classiche').run()
        self.assertEqual(len(app.exception),0)
