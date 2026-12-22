"""Build an audited ALFRED macro universe frozen before an evaluation interval."""

import argparse
import csv
import hashlib
import json
import math
import os
import sys
from datetime import date, timedelta
from pathlib import Path

import numpy as np
import requests
from sklearn.decomposition import PCA
from sklearn.preprocessing import StandardScaler
from threadpoolctl import threadpool_limits
from dotenv import load_dotenv
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

from .collection_dates import month_start, next_month
from .fred_vintage_collector import ROOT, monthly_features, snapshot
from .macro_series_audit import AuditClient, identifier, inspect_series, numeric_observations
from ..models.adaptive_regime_engine import Vintage, VintagePanel, calibrate, window_history
from ..models.regime_conditional_estimates import ReturnPanel, estimate, read_returns


def months(start, end):
    while start <= end:
        yield start
        start = next_month(start)


def shift(month, amount):
    index = month.year * 12 + month.month - 1 + amount
    return date(index // 12, index % 12 + 1, 1)


def load_catalog(path):
    catalog = json.loads(path.read_text())
    if catalog.get('version') != 1 or not catalog.get('features'):
        raise ValueError('Catalog requires version=1 and a nonempty features list')
    seen = set()
    for spec in catalog['features']:
        name, series = identifier(spec['feature']), identifier(spec['series_id'])
        if name in seen or series in catalog.get('excluded_series', []):
            raise ValueError('Duplicate feature or explicitly excluded series in catalog')
        seen.add(name)
        if (spec['aggregation'] not in ('mean', 'last', 'carry')
                or spec['transform'] not in ('level', 'mom', 'yoy', 'delta')
                or not isinstance(spec.get('max_carry_months', 0), int)
                or not 0 <= spec.get('max_carry_months', 0) <= 12):
            raise ValueError('Unsupported aggregation, transformation or carry limit')
    return catalog


def interval_observations(client, series, start, end, observation_start):
    """Fetch all value-validity intervals, preserving withdrawals and revisions."""
    result, offset = [], 0
    while True:
        params = {'series_id': series, 'realtime_start': str(start), 'realtime_end': str(end),
                  'observation_start': str(observation_start), 'observation_end': str(end),
                  'output_type': 1, 'limit': 100000, 'offset': offset}
        if offset == 0 and (end-start).days >= 2000 and hasattr(client, 'cache'):
            request = {'endpoint':'series/observations','params':{**params,'file_type':'json'}}
            digest = hashlib.sha256(json.dumps(request,sort_keys=True).encode()).hexdigest()
            if not (client.cache/f'{digest}.json').exists():
                # At most one distinct vintage date per day: bound an uncached request
                # without repeating a known oversized call during an offline replay.
                middle = start + (end-start)//2
                return (interval_observations(client,series,start,middle,observation_start)
                        + interval_observations(client,series,middle+timedelta(days=1),end,observation_start))
        try:
            page = client.get('series/observations', params)
        except ValueError as exc:
            if 'maximum number of vintage dates' not in str(exc) or start >= end:
                raise
            middle = start + (end-start)//2
            return (interval_observations(client, series, start, middle, observation_start)
                    + interval_observations(client, series, middle+timedelta(days=1), end, observation_start))
        batch, count = page['observations'], int(page['count'])
        if not isinstance(batch, list) or offset + len(batch) > count:
            raise ValueError('Invalid real-time interval pagination')
        result.extend(batch)
        offset += len(batch)
        if offset == count:
            break
        if not batch:
            raise ValueError('Incomplete real-time interval pagination')
    grouped = {}
    for row in result:
        observed = date.fromisoformat(row['date'])
        first, last = date.fromisoformat(row['realtime_start']), date.fromisoformat(row['realtime_end'])
        if first > last or last < start or first > end or observed > end:
            raise ValueError('Invalid value-validity interval')
        if row['value'] != '.' and not math.isfinite(float(row['value'])):
            raise ValueError('Non-finite real-time observation')
        grouped.setdefault(observed, []).append((first, last))
    for intervals in grouped.values():
        ordered = sorted(intervals)
        if any(right[0] <= left[1] for left, right in zip(ordered, ordered[1:])):
            raise ValueError('Overlapping value-validity intervals')
    return result


def at_snapshot(intervals, day):
    day_text = str(day)
    rows = [row for row in intervals if row['date'] <= day_text
            and row['realtime_start'] <= day_text <= row['realtime_end']]
    numeric_observations(rows, day)  # date, finite and duplicate checks
    return rows


def transform_snapshot(rows, day, spec):
    aggregation = spec['aggregation']
    # Bound quarterly carry by distance from the latest known source observation.
    raw = monthly_features(rows, day, 'last' if aggregation == 'carry' else aggregation, 'level')
    if aggregation == 'carry' and raw:
        carried, last_month, last_value = {}, None, None
        for month in months(min(raw), day.replace(day=1)):
            if month in raw:
                last_month, last_value = month, raw[month]
            age = (month.year - last_month.year) * 12 + month.month - last_month.month
            if age <= spec.get('max_carry_months', 0):
                carried[month] = last_value
        raw = carried
    transform = spec['transform']
    if transform == 'level':
        return raw
    lag = 12 if transform == 'yoy' else 1
    result = {}
    for month, value in raw.items():
        previous = raw.get(shift(month, -lag))
        if previous is not None:
            if transform == 'delta':
                result[month] = value - previous
            elif previous > 0 and value > 0:
                result[month] = 100 * (value / previous - 1)
    return result


def monthly_snapshots(intervals, start, end):
    """Sweep validity events once, avoiding a full history scan for each month."""
    ordered = sorted(intervals, key=lambda row: (row['realtime_start'], row['date']))
    active, index = {}, 0
    for month in months(start, end):
        day = next_month(month) - timedelta(days=1)
        text = str(day)
        while index < len(ordered) and ordered[index]['realtime_start'] <= text:
            row = ordered[index]
            active[row['date']] = row
            index += 1
        active = {observed: row for observed, row in active.items() if row['realtime_end'] >= text}
        rows = [row for observed, row in active.items() if observed <= text]
        numeric_observations(rows, day)
        yield day, rows


def reconstruct(intervals, spec, start, end, first_archive):
    previous, rows, diagnostics = {}, [], []
    for day, snapshot_rows in monthly_snapshots(intervals, start, end):
        if day < first_archive:
            diagnostics.append({'as_of': str(day), 'status': 'before_archive'})
            continue
        values = transform_snapshot(snapshot_rows, day, spec)
        withdrawn = sorted(set(previous) - set(values))
        # CSV's vintage model cannot represent tombstones. Fail rather than retain stale values.
        if withdrawn:
            raise ValueError(f"Monthly observations withdrawn at {day}; tombstones unsupported")
        diagnostics.append({'as_of': str(day), 'status': 'ok', 'monthly_values': len(values)})
        for observed, value in sorted(values.items()):
            if observed not in previous or previous[observed] != value:
                rows.append(Vintage(observed, spec['feature'], day, value))
        previous = values
    return rows, diagnostics


def screen(panel, cutoff, training_months, min_train, validation_months, max_stale):
    known = panel.snapshot(cutoff)
    ordered = list(known)
    result = {'complete_observations': len(known)}
    if len(known) < min_train + validation_months + 1:
        return dict(result, status='excluded', reason='insufficient_complete_history')
    latest = ordered[-1]
    stale = (cutoff.year-latest.year)*12 + cutoff.month-latest.month
    tail = list(months(shift(cutoff, -training_months-1), shift(cutoff, -1)))
    missing = sum(month not in known for month in tail) / len(tail)
    result.update(latest_observation=str(latest), stale_months=stale, missing_fraction=missing)
    if stale > max_stale or missing > 0.05:
        return dict(result, status='excluded', reason='stale_or_incomplete_training_window')
    history = ordered[-training_months-1:-1]
    validation = history[-validation_months:]
    validation_start = min(panel.first_complete(month)[0] for month in validation)
    earlier = panel.snapshot(validation_start)
    train = [month for month in history[:-validation_months] if month in earlier]
    result.update(validation_information_before=str(validation_start), selection_train_months=len(train))
    if len(train) < min_train:
        return dict(result, status='excluded', reason='insufficient_history_before_validation')
    matrix = np.asarray([[value for _, value in earlier[month]] for month in train])
    if np.any(np.ptp(matrix, axis=0) <= 1e-12):
        return dict(result, status='excluded', reason='constant_training_feature')
    # Only ex-ante historical decision coverage counts, never retrospective backfills.
    historical = sum(bool(panel.snapshot(day)) for day in months(shift(cutoff, -24), shift(cutoff, -1)))
    result['historical_decisions_last_24'] = historical
    if historical < 24:
        return dict(result, status='excluded', reason='insufficient_historical_signal_coverage')
    return dict(result, status='eligible')


def select_features(rows, specs, cutoff, *, training_months=120, min_train=36,
                    validation_months=12, max_stale=3):
    selected, reports = [], []
    for spec in specs:
        feature = spec['feature']
        single = screen(VintagePanel(rows, [feature]), cutoff, training_months,
                        min_train, validation_months, max_stale)
        record = {'feature': feature, 'series_id': spec['series_id'], **single}
        if single['status'] == 'eligible':
            joint = screen(VintagePanel(rows, selected+[feature]), cutoff, training_months,
                           min_train, validation_months, max_stale)
            if joint['status'] == 'eligible':
                selected.append(feature)
                record['status'] = 'selected'
            else:
                record.update(status='excluded', reason='joint_'+joint['reason'], joint_check=joint)
        reports.append(record)
    return selected, reports


def reduce_snapshot(panel, cutoff, training_months=120, components=6, window="rolling", sample_start=None):
    """Export the decision-local PCA basis independently of regime selection."""
    known = panel.snapshot(cutoff)
    ordered = list(known)
    base = {'decision_month':str(cutoff)[:7], 'information_before':str(cutoff)}
    if len(ordered) < 3 or len(panel.features) < 2:
        return dict(base,status='unavailable',reason='insufficient_data_for_reduction')
    signal = ordered[-1]
    history = window_history(ordered,signal,training_months,window,sample_start)
    if len(history) < 2:
        return dict(base,status="unavailable",reason="insufficient_window_history")
    values = np.asarray([[value for _,value in known[month]] for month in history])
    if np.all(np.ptp(values,axis=0) <= 1e-12):
        return dict(base,status='unavailable',reason='constant_training_data')
    with threadpool_limits(limits=1):
        scaler = StandardScaler().fit(values)
        pca = PCA(n_components=min(components,len(panel.features),len(values)-1),svd_solver='full')
        projected = pca.fit_transform(scaler.transform(values))
        signal_values = [[value for _,value in known[signal]]]
        signal_scores = pca.transform(scaler.transform(signal_values))[0]
    return dict(base,status='ok',features=list(panel.features),components=pca.n_components_,
        explained_variance_ratio=pca.explained_variance_ratio_.tolist(),
        scaler_mean=scaler.mean_.tolist(),scaler_scale=scaler.scale_.tolist(),
        pca_center=pca.mean_.tolist(),loadings=pca.components_.tolist(),
        training=[{'observation_month':str(month)[:7],
                   'latest_input_available_on':str(max(day for day,_ in known[month])),
                   'scores':scores.tolist()} for month,scores in zip(history,projected)],
        signal={'observation_month':str(signal)[:7],
                'latest_input_available_on':str(max(day for day,_ in known[signal])),
                'scores':signal_scores.tolist()})


def write_json(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix('.tmp')
    temporary.write_text(json.dumps(value, indent=2, allow_nan=False)+'\n')
    temporary.replace(path)


def run(args, client):
    catalog = load_catalog(args.catalog)
    freeze = month_start(args.start)
    end_month = month_start(args.end)
    first_month = month_start(args.first_snapshot)
    end = next_month(end_month)-timedelta(days=1)
    before = freeze-timedelta(days=1)
    observation_start = date.fromisoformat(args.observation_start)
    if first_month >= freeze or freeze > end_month or end >= date.today() or observation_start > first_month:
        raise ValueError('Expected observation start <= first snapshot < evaluation start <= completed end')
    all_rows, sources, completed_specs = [], [], []
    for spec in catalog['features']:
        series = spec['series_id']
        print(f"Auditing and reconstructing {spec['feature']} ({series})", file=sys.stderr, flush=True)
        record = {'feature': spec['feature'], 'series_id': series}
        rejection_query = {'feature':spec['feature'],'series_id':series,'information_before':str(freeze)}
        rejection_digest = hashlib.sha256(json.dumps(rejection_query,sort_keys=True).encode()).hexdigest()
        rejection_path = client.cache/'rejections'/f'{rejection_digest}.json'
        if rejection_path.exists():
            cached = json.loads(rejection_path.read_text())
            if cached['query'] != rejection_query:
                raise ValueError('Rejected-series cache mismatch')
            sources.append(cached['record'])
            continue
        try:
            frozen_audit, _ = inspect_series(client, series, before, str(observation_start), [])
            record['selection_audit'] = frozen_audit
            if frozen_audit['status'] != 'ok':
                raise ValueError('No usable archive before evaluation')
            first_archive = date.fromisoformat(frozen_audit['first_archived_vintage'])
            intervals = interval_observations(client, series, max(first_month, first_archive), end, observation_start)
            # Independent endpoint spot checks certify interval reconstruction at historical boundaries.
            checks = []
            for day in sorted({before, end, next_month(max(first_month, first_archive.replace(day=1)))-timedelta(days=1)}):
                direct = numeric_observations(client.observations(series, day, str(observation_start)), day)[0]
                rebuilt = numeric_observations(at_snapshot(intervals, day), day)[0]
                if direct != rebuilt:
                    raise ValueError(f'Interval reconstruction differs from direct snapshot at {day}')
                checks.append({'as_of': str(day), 'status': 'identical', 'numeric_observations': len(direct)})
            frozen_rows, frozen_diagnostics = reconstruct(
                intervals, spec, first_month, shift(freeze, -1), first_archive)
            try:
                rows, diagnostics = reconstruct(intervals, spec, first_month, end_month, first_archive)
                record.update(status='ok')
            except ValueError as exc:
                # A later withdrawal must not change the universe chosen at the initial cutoff.
                # Future readiness will fail on staleness; retaining this prefix never fabricates values.
                rows, diagnostics = frozen_rows, frozen_diagnostics
                record.update(status='future_data_error', reason=str(exc))
            record.update(snapshot_checks=checks, monthly_snapshots=diagnostics, vintage_rows=len(rows))
            all_rows.extend(rows)
            completed_specs.append(spec)
        except (ValueError, KeyError, TypeError, requests.RequestException) as exc:
            # All client request errors are sanitized before reaching here.
            record.update(status='error', reason=str(exc) if not isinstance(exc, requests.RequestException)
                          else 'Connection failure')
            if 'does not exist in ALFRED' in record['reason']:
                # Preserve this dated research exclusion for an offline identical replay.
                # Authentication, transport and API-limit failures are never negative-cached.
                write_json(rejection_path,{'query':rejection_query,'record':record})
        sources.append(record)
    all_rows.sort(key=lambda row: (row.available_on, row.month, row.feature))
    selected, screening = select_features(all_rows, completed_specs, freeze,
        training_months=args.training_months, min_train=args.min_train,
        validation_months=args.validation_months, max_stale=args.max_stale_months)
    manifest = {
        'selection_policy': 'frozen_before_evaluation', 'information_before': str(freeze),
        'catalog_sha256': hashlib.sha256(args.catalog.read_bytes()).hexdigest(),
        'selected_features': selected, 'screening': screening,
        'excluded_by_catalog': catalog.get('excluded_series', []),
        'screening_policy': {'training_months':args.training_months, 'min_train':args.min_train,
            'validation_months':args.validation_months, 'max_stale_months':args.max_stale_months,
            'max_missing_fraction':0.05, 'required_historical_decisions':24,
            'joint_selection':'catalog order, coverage only; no return or future-performance selection'},
    }
    output = args.output_dir
    output.mkdir(parents=True, exist_ok=True)
    write_json(output/'macro_feature_manifest.json', manifest)
    write_json(output/'macro_expansion_audit.json', {
        'evaluation_start':str(freeze), 'evaluation_end':str(end), 'series':sources,
        'source':'FRED/ALFRED', 'status':'partial_failure' if any(r['status']!='ok' for r in sources) else 'ok',
        'availability_policy':'Conservative monthly snapshots; archived real-time intervals, no latest-value substitution',
        'limitations':['US-centric candidate catalog; suitability for ETF universe needs evaluation',
            'Three direct raw-snapshot checks per series; monthly transformed coverage checked throughout',
            'Candidate catalog is a present-day research choice, not proof of an historically chosen universe'],
    })
    for filename, wanted in [('macro_candidates_vintages.csv',None),('macro_selected_vintages.csv',set(selected))]:
        with (output/filename).open('w',newline='') as stream:
            writer=csv.writer(stream)
            writer.writerow(['observation_month','feature','available_on','value'])
            writer.writerows((str(row.month)[:7],row.feature,str(row.available_on),row.value)
                            for row in all_rows if wanted is None or row.feature in wanted)
    checks=[]
    reductions=[]
    if selected:
        panel=VintagePanel(all_rows, selected)
        return_panel=None
        if args.returns:
            values=list(read_returns(args.returns))
            ids=args.asset or list(dict.fromkeys(row.asset_id for row in values))
            return_panel=ReturnPanel(values,ids)
        for day in months(freeze,end_month):
            reductions.append(reduce_snapshot(panel,day,args.training_months,args.components,args.window))
            report=calibrate(panel,day,training_months=args.training_months,min_train=args.min_train,
                             validation_months=args.validation_months,spaces=('PCA',),components=args.components,
                             window=args.window,selection=args.selection,regime_dynamics=args.regime_dynamics,
                             max_stale_months=args.max_stale_months)
            record={'decision_month':str(day)[:7], 'calibration':report}
            record['coverage']=screen(panel,day,args.training_months,args.min_train,
                                      args.validation_months,args.max_stale_months)
            if record['coverage']['status']!='eligible':
                record['status']='unavailable'
            else:
                record['status']=report['status']
            if return_panel is not None:
                record['estimates']=estimate(report,return_panel,min_months=24)
                if record['estimates']['status']!='ok':
                    record['status']='unavailable'
            checks.append(record)
    write_json(output/'macro_pca_panels.json', {'basis_policy':'Separate training-only PCA basis for each decision; never a global fit',
        'selected_features':selected,'months':reductions})
    write_json(output/'macro_pca_readiness.json', {'selected_features':selected,'spaces':['PCA'],
        'components_max':args.components,'window':args.window,'selection':args.selection,
        'regime_dynamics':args.regime_dynamics,'months':checks,
        'ready_months':sum(row['status']=='ok' for row in checks),'evaluation_months':len(list(months(freeze,end_month))),
        'performance_backtest_executed':False,
        'returns_input': {'sha256':hashlib.sha256(args.returns.read_bytes()).hexdigest(),
                          'assets':list(return_panel.assets)} if args.returns and selected else None})
    for record in sources:
        if record['status'] != 'ok':
            print(f"{record['feature']}: {record['status']} — {record.get('reason', '')}")
    for record in screening:
        if record['status'] != 'selected':
            print(f"{record['feature']}: excluded — {record.get('reason', '')}")
    print(f"Selected {len(selected)}/{len(catalog['features'])}: {', '.join(selected)}")
    print(f"PCA and conditional estimates ready: {sum(row['status']=='ok' for row in checks)}/{len(list(months(freeze,end_month)))} months")
    print(f"Reports saved in {output}")
    return 0 if selected and checks and all(row['status']=='ok' for row in checks) else 1


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--catalog',type=Path,default=ROOT/'config/macro_candidates.json')
    parser.add_argument('--first-snapshot',default='2010-12')
    parser.add_argument('--start',default='2023-11')
    parser.add_argument('--end',default='2026-10')
    parser.add_argument('--observation-start',default='2000-01-01')
    parser.add_argument('--training-months',type=int,default=120)
    parser.add_argument('--window',choices=('rolling','expanding'),default='rolling')
    parser.add_argument('--selection',choices=('predictive','silhouette'),default='predictive')
    parser.add_argument('--regime-dynamics',choices=('independent','markov'),default='independent')
    parser.add_argument('--min-train',type=int,default=36)
    parser.add_argument('--validation-months',type=int,default=12)
    parser.add_argument('--components',type=int,default=6)
    parser.add_argument('--max-stale-months',type=int,default=3)
    parser.add_argument('--returns',type=Path)
    parser.add_argument('--asset',action='append')
    parser.add_argument('--cache',type=Path,default=ROOT/'data/raw/macro_expansion')
    parser.add_argument('--output-dir',type=Path,default=ROOT/'data/processed/expanded_macro')
    args=parser.parse_args()
    load_dotenv(ROOT/'.env')
    key=os.getenv('FRED_API_KEY')
    if not key:
        parser.error('FRED_API_KEY is required in the project .env or environment')
    if (args.min_train<6 or args.validation_months<3 or args.training_months<args.min_train+args.validation_months
            or args.components<1 or args.max_stale_months<1):
        parser.error('Invalid training, validation, PCA or staleness parameters')
    try:
        with requests.Session() as session:
            session.mount('https://',HTTPAdapter(max_retries=Retry(
                total=3,backoff_factor=1,status_forcelist=(429,500,502,503,504))))
            return run(args,AuditClient(key,args.cache,session))
    except (ValueError,KeyError,TypeError,OSError) as exc:
        parser.exit(2,f'Cannot prepare macro universe: {exc}\n')


if __name__=='__main__':
    raise SystemExit(main())
