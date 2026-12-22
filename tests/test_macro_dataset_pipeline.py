import json
import tempfile
import unittest
from datetime import date
from pathlib import Path
from src.data_collection.macro_dataset_pipeline import at_snapshot, interval_observations, load_catalog, reconstruct, select_features, transform_snapshot, monthly_snapshots, reduce_snapshot
from src.models.adaptive_regime_engine import Vintage, VintagePanel, calibrate, demo_vintages, read_feature_manifest


def observation(day,value,first='2000-01-01',last='2026-10-31'):
    return dict(date=day,value=str(value),realtime_start=first,realtime_end=last)


class MacroPipelineTests(unittest.TestCase):
    def test_intervals_respect_revision_dates_and_withdrawals(self):
        rows=[observation('2020-01-01',10,'2020-02-01','2020-03-09'),observation('2020-01-01',11,'2020-03-10','2020-04-01'),observation('2020-01-01','.','2020-04-02','2020-04-30')]
        self.assertEqual(at_snapshot(rows,date(2020,3,1))[0]['value'],'10')
        self.assertEqual(at_snapshot(rows,date(2020,3,10))[0]['value'],'11')
        self.assertEqual(at_snapshot(rows,date(2020,4,2))[0]['value'],'.')
        self.assertEqual(at_snapshot(rows,date(2020,1,31)),[])

    def test_sweep_matches_independent_snapshot_filter(self):
        rows=[observation('2020-01-01',10,'2020-02-01','2020-03-09'),
              observation('2020-01-01',11,'2020-03-10','2020-04-01'),
              observation('2020-01-01','.','2020-04-02','2020-04-30'),
              observation('2020-04-01',15,'2020-05-01','2020-05-31')]
        for day, values in monthly_snapshots(rows,date(2020,1,1),date(2020,6,1)):
            self.assertEqual(sorted(values,key=lambda row: row['date']),
                             sorted(at_snapshot(rows,day),key=lambda row: row['date']))

    def test_yoy_same_snapshot_and_no_interpolation(self):
        values=transform_snapshot([observation('2020-01-01',100),observation('2021-01-01',110)],date(2021,1,31),dict(aggregation='last',transform='yoy'))
        self.assertAlmostEqual(values[date(2021,1,1)],10)
        self.assertEqual(len(values),1)

    def test_carry_is_bounded_and_requires_known_value(self):
        values=transform_snapshot([observation('2020-01-01',1)],date(2020,6,30),dict(aggregation='carry',transform='level',max_carry_months=2))
        self.assertEqual(list(values),[date(2020,n,1) for n in (1,2,3)])

    def test_no_snapshot_before_archive(self):
        rows,_=reconstruct([observation('2019-01-01',1,'2020-02-15')],dict(feature='X',aggregation='last',transform='level'),date(2020,1,1),date(2020,3,1),date(2020,2,15))
        self.assertEqual(rows[0].available_on,date(2020,2,29))

    def test_withdrawal_fails_instead_of_retaining_old_value(self):
        rows=[observation('2020-01-01',1,'2020-01-31','2020-02-20'),observation('2020-01-01','.','2020-02-21')]
        with self.assertRaisesRegex(ValueError,'withdrawn'):
            reconstruct(rows,dict(feature='X',aggregation='last',transform='level'),date(2020,1,1),date(2020,2,1),date(2020,1,31))

    def test_future_revisions_cannot_change_feature_selection(self):
        cutoff=date(2025,11,1)
        rows=list(demo_vintages())
        specs=[dict(feature=name,series_id=name) for name in ('growth','inflation','stress')]
        expected=select_features(rows,specs,cutoff)
        actual=select_features(rows+[Vintage(date(2023,1,1),'growth',cutoff,100000),Vintage(date(2025,10,1),'inflation',date(2025,12,1),100000)],specs,cutoff)
        self.assertEqual(expected,actual)
        self.assertEqual(len(expected[0]),3)

    def test_constants_and_late_archive_are_excluded(self):
        rows=list(demo_vintages())
        for row in list(rows):
            if row.feature=='growth':
                rows.append(Vintage(row.month,'constant',row.available_on,1))
                if row.month < date(2025,10,1):
                    rows.append(Vintage(row.month,'late',date(2025,10,31),row.value))
        unique={(r.month,r.feature,r.available_on):r for r in rows}
        selected,reports=select_features(list(unique.values()),[dict(feature=x,series_id=x) for x in ('constant','late')],date(2025,11,1))
        self.assertEqual(selected,[])
        self.assertEqual(reports[0]['reason'],'constant_training_feature')
        self.assertIn(reports[1]['reason'],('insufficient_history_before_validation','insufficient_historical_signal_coverage'))

    def test_pca_only_and_future_revision_invariance(self):
        features=('growth','inflation','stress'); rows=list(demo_vintages()); cutoff=date(2025,11,1)
        first=calibrate(VintagePanel(rows,features),cutoff,spaces=('PCA',),components=2)
        second=calibrate(VintagePanel(rows+[Vintage(date(2023,1,1),'growth',cutoff,999)],features),cutoff,spaces=('PCA',),components=2)
        self.assertEqual(first,second)
        self.assertEqual(first['status'],'ok')
        self.assertTrue(first['selected_model'].startswith('PCA_'))
        self.assertEqual(first['preprocessing']['pca_components'],2)

    def test_exported_pca_is_training_only_and_independent_of_regime_acceptance(self):
        rows=list(demo_vintages()); cutoff=date(2025,11,1)
        features=('growth','inflation','stress')
        first=reduce_snapshot(VintagePanel(rows,features),cutoff,components=2)
        amended=reduce_snapshot(VintagePanel(rows+[
            Vintage(date(2023,1,1),'growth',cutoff,999)],features),cutoff,components=2)
        self.assertEqual(first,amended)
        self.assertEqual(first['status'],'ok')
        self.assertEqual(len(first['signal']['scores']),2)
        self.assertTrue(all(row['latest_input_available_on']<str(cutoff) for row in first['training']))
        self.assertTrue(all(row['observation_month']<first['signal']['observation_month'] for row in first['training']))

    def test_manifest_rejects_future_selection(self):
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/'manifest.json'
            path.write_text(json.dumps(dict(selection_policy='frozen_before_evaluation',information_before='2025-11-01',selected_features=['X'])))
            self.assertEqual(read_feature_manifest(path,date(2025,11,1)),['X'])
            with self.assertRaises(ValueError): read_feature_manifest(path,date(2025,10,1))

    def test_catalog_accepts_new_series_and_rejects_unknown_transform(self):
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/'catalog.json'
            data=dict(version=1,features=[dict(feature='NEW',series_id='NEW_FRED',aggregation='mean',transform='delta')])
            path.write_text(json.dumps(data))
            self.assertEqual(load_catalog(path)['features'][0]['series_id'],'NEW_FRED')
            data['features'][0]['transform']='magic'; path.write_text(json.dumps(data))
            with self.assertRaises(ValueError): load_catalog(path)

    def test_vintage_limit_splits_ranges_without_changing_information_dates(self):
        class Client:
            def get(self,endpoint,params):
                first=date.fromisoformat(params['realtime_start'])
                last=date.fromisoformat(params['realtime_end'])
                if (last-first).days > 2:
                    raise ValueError('FRED HTTP 400: maximum number of vintage dates exceeded')
                return dict(count=1,observations=[observation('2020-01-01',1,str(first),str(last))])
        rows=interval_observations(Client(),'ANY',date(2020,2,1),date(2020,2,10),date(2000,1,1))
        self.assertGreater(len(rows),1)
        for day in range(1,11):
            self.assertEqual(len(at_snapshot(rows,date(2020,2,day))),1)

    def test_uncached_long_requests_are_bounded_without_needing_a_live_error(self):
        with tempfile.TemporaryDirectory() as tmp:
            class Client:
                cache=Path(tmp)
                def get(self,endpoint,params):
                    first=date.fromisoformat(params['realtime_start'])
                    last=date.fromisoformat(params['realtime_end'])
                    self_outer.assertLess((last-first).days,2000)
                    return dict(count=1,observations=[observation(str(first),1,str(first),str(last))])
            self_outer=self
            rows=interval_observations(Client(),'ANY',date(2010,1,1),date(2026,10,31),date(2000,1,1))
            self.assertGreater(len(rows),1)

    def test_unrelated_api_error_is_not_silently_split_or_suppressed(self):
        class Client:
            def get(self,endpoint,params):
                raise ValueError('FRED HTTP 400: no archived data')
        with self.assertRaisesRegex(ValueError,'no archived data'):
            interval_observations(Client(),'ANY',date(2020,2,1),date(2020,2,10),date(2000,1,1))

    def test_interval_pagination_and_overlap_validation(self):
        class Client:
            def get(self,endpoint,params):
                return dict(count=2,observations=[observation('2020-01-01',params['offset'])])
        with self.assertRaisesRegex(ValueError,'Overlapping'):
            interval_observations(Client(),'ANY',date(2010,1,1),date(2026,10,31),date(2000,1,1))


if __name__=='__main__': unittest.main()
