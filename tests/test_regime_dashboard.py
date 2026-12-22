import copy
import json
import math
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from src.dashboard.regime_data import load_dashboard, percent, snapshot, timeline
from src.dashboard.regime_charts import probability_chart,transition_chart,history_chart


def example_report():
    cases={}
    for window,k in [('rolling',2),('expanding',3)]:
        q=[.8,.2] if k==2 else [.1,.8,.1]
        filtered=[.9,.1] if k==2 else [.05,.9,.05]
        matrix=[[.8,.2],[.1,.9]] if k==2 else [[.8,.1,.1],[.1,.8,.1],[.1,.1,.8]]
        forecast=[sum(filtered[i]*matrix[i][j] for i in range(k)) for j in range(k)]
        for dynamics in ('independent','markov'):
            rows=[]
            for month in ('2023-11','2023-12','2024-01'):
                calibration={'decision_month':month,'information_before':month+'-01',
                    'window':window,'regime_dynamics':dynamics,'status':'ok',
                    'signal_observation_month':'2023-09',
                    'signal_inputs':{'FEATURE':{'available_on':'2023-10-31','value':1}},
                    'regime_probabilities':q if dynamics=='independent' else filtered,
                    'selected_model':f'PCA_K{k}','regime_scope':f'{month}:{window}:{dynamics}:PCA_K{k}',
                    'history_observation_start':'2013-09','history_observation_end':'2023-08',
                    'history_observations':120,'training_regime_counts':[60,60] if k==2 else [40,40,40],
                    'preprocessing':{'pca_components':1},
                    'training_regimes':[{'observation_month':'2023-08','probabilities':q}],
                    'markov':None}
                if dynamics=='markov':
                    calibration['markov']={'allocation_uses':'filtered_current_decision_probabilities',
                        'filtered_probabilities':filtered,'independent_probabilities':q,
                        'next_decision_forecast':forecast,'transition_matrix':matrix,'transition_pairs':54}
                if month=='2023-12':
                    calibration={'decision_month':month,'information_before':month+'-01',
                        'window':window,'regime_dynamics':dynamics,'status':'unavailable',
                        'reason':'Latest complete macro signal is stale'}
                rows.append({'decision_month':month,'calibration':calibration,'estimates':{'status':'ok'}})
            cases[f'{window}_{dynamics}']={'window':window,'regime_dynamics':dynamics,'calibrations':rows}
    return {'start':'2023-11-01','end':'2024-01-01','features':['FEATURE'],'cases':cases}


class RegimeDashboardTests(unittest.TestCase):
    def setUp(self):
        self.directory=tempfile.TemporaryDirectory()
        self.path=Path(self.directory.name)/'report.json'
        self.raw=example_report()
        self.write()

    def tearDown(self):
        self.directory.cleanup()

    def write(self):
        self.path.write_text(json.dumps(self.raw))

    def test_first_oos_is_report_start_and_values_are_preserved(self):
        data=load_dashboard(self.path)
        view=snapshot(data,'rolling',data['first_oos_month'])
        self.assertEqual(view['month'],'2023-11')
        self.assertTrue(view['is_first_oos']); self.assertTrue(view['aligned'])
        self.assertEqual([row['probability'] for row in view['current'] if row['method']=='Classico'],[.8,.2])
        self.assertTrue(all(row['probability_month']=='2023-11' for row in view['current']))
        self.assertTrue(all(row['probability_month']=='2023-12' for row in view['forecast']))
        self.assertTrue(all(row['horizon']=='next_decision_forecast' for row in view['forecast']))

    def test_unavailable_month_is_not_filled_with_zero_or_previous_probabilities(self):
        data=load_dashboard(self.path)
        view=snapshot(data,'rolling','2023-12')
        self.assertEqual(view['current'],[]); self.assertEqual(view['forecast'],[])
        rows,gaps=timeline(data,'rolling')
        self.assertEqual(gaps,[{'start':'2023-12-01','end':'2024-01-01'}])
        for method in ('Classico','Markov'):
            values=[row for row in rows if row['method']==method]
            self.assertIsNone(values[1]['probability'])
            self.assertNotEqual(values[0]['segment'],values[2]['segment'])

    def test_missing_calendar_month_stays_visible(self):
        for case in self.raw['cases'].values():
            case['calibrations']=[row for row in case['calibrations'] if row['decision_month']!='2023-12']
        self.write()
        data=load_dashboard(self.path)
        self.assertIn('2023-12',data['months'])
        self.assertEqual(snapshot(data,'rolling','2023-12')['current'],[])

    def test_future_input_is_rejected(self):
        self.raw['cases']['rolling_independent']['calibrations'][0]['calibration']['signal_inputs']['FEATURE']['available_on']='2023-11-01'
        self.write()
        with self.assertRaisesRegex(ValueError,'unavailable'):
            load_dashboard(self.path)

    def test_invalid_probability_or_forecast_is_rejected(self):
        for values in ([.8,.8],[math.nan,.2],[-.1,1.1]):
            raw=example_report()
            raw['cases']['rolling_independent']['calibrations'][0]['calibration']['regime_probabilities']=values
            self.path.write_text(json.dumps(raw))
            with self.assertRaises(ValueError): load_dashboard(self.path)
        self.raw['cases']['rolling_markov']['calibrations'][0]['calibration']['markov']['next_decision_forecast']=[.5,.5]
        self.write()
        with self.assertRaisesRegex(ValueError,'forecast'):
            load_dashboard(self.path)

    def test_state_alignment_is_not_assumed_across_refits(self):
        self.raw['cases']['rolling_markov']['calibrations'][0]['calibration']['training_regimes'][0]['probabilities']=[.2,.8]
        self.write()
        view=snapshot(load_dashboard(self.path),'rolling','2023-11')
        self.assertFalse(view['aligned'])
        self.assertEqual(len(view['current']),4)

    def test_missing_etf_estimates_do_not_hide_valid_macro_probabilities(self):
        row=self.raw['cases']['rolling_independent']['calibrations'][0]
        row['status']='unavailable'; row['estimates']['status']='unavailable'
        self.write()
        view=snapshot(load_dashboard(self.path),'rolling','2023-11')
        self.assertEqual(len(view['current']),4)
        self.assertEqual(view['methods']['independent']['estimates_status'],'unavailable')

    def test_tiny_probabilities_are_neither_zero_nor_false_certainty(self):
        self.assertNotEqual(percent(1e-18),'0%')
        self.assertNotEqual(percent(.99999999999),'100%')
        self.assertEqual(percent(1),'100%')
        self.assertEqual(percent(0),'0%')

    def test_charts_validate_and_timeline_has_explicit_break_segments(self):
        data=load_dashboard(self.path); view=snapshot(data,'rolling','2023-11')
        for chart in (probability_chart(view['current']),probability_chart(view['forecast'],True),
                      transition_chart(view['transitions']),history_chart(*timeline(data,'rolling'),'2023-11')):
            spec=chart.to_dict(validate=True)
            self.assertIn('$schema',spec)
        spec=history_chart(*timeline(data,'rolling'),'2023-11').to_dict()
        self.assertTrue(any(layer.get('encoding',{}).get('detail',{}).get('field')=='segment' for layer in spec['layer']))

    def test_app_defaults_to_first_month_switches_window_and_handles_staleness(self):
        from streamlit.testing.v1 import AppTest
        app_path=Path(__file__).resolve().parents[1]/'src/dashboard/regime_app.py'
        with patch.dict(os.environ,{'REGIME_REPORT':str(self.path)}):
            app=AppTest.from_file(app_path,default_timeout=20).run()
            self.assertEqual(len(app.exception),0)
            self.assertEqual(app.selectbox(key='decision_month').value,'2023-11')
            self.assertEqual(len(app.get('vega_lite_chart')),4)
            app.selectbox(key='window').select('expanding').run()
            self.assertEqual(len(app.exception),0)
            table=app.dataframe[0].value
            self.assertEqual(len(table),3)
            app.selectbox(key='decision_month').select('2023-12').run()
            self.assertEqual(len(app.exception),0)
            self.assertTrue(any('non disponibili' in message.value for message in app.info))
            self.assertEqual(len(app.get('vega_lite_chart')),1)
            app.button[0].click().run()
            self.assertEqual(app.selectbox(key='decision_month').value,'2023-11')
            self.assertEqual(len(app.exception),0)


if __name__=='__main__': unittest.main()
