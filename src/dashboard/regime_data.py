"""Validated, compact presentation data for regime probabilities, without refitting models."""

import hashlib
import json
import math
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DEFAULT_REPORT = ROOT / 'data/processed/expanded_macro/window_comparison.json'
METHODS = {'independent': 'Classico', 'markov': 'Markov'}
WINDOWS = {'rolling': 'Mobile', 'expanding': 'Espansiva'}
MONTH_NAMES = ('Gennaio','Febbraio','Marzo','Aprile','Maggio','Giugno',
               'Luglio','Agosto','Settembre','Ottobre','Novembre','Dicembre')


def month_label(value):
    day = date.fromisoformat(value[:7]+'-01')
    return f'{MONTH_NAMES[day.month-1]} {day.year}'


def next_month(value):
    day = date.fromisoformat(value[:7]+'-01')
    return f'{day.year + (day.month == 12):04d}-{day.month % 12+1:02d}'


def percent(value):
    if value == 0:
        return '0%'
    number = value * 100
    decimals = 6 if number >= 99.95 else 2 if number >= 1 else 4 if number >= .01 else 8
    text = f'{number:.{decimals}f}'.rstrip('0').rstrip('.')
    if text == '0':
        text = f'{number:.2e}'
    if value < 1 and text == '100':
        return '>99,999999%'
    return text.replace('.', ',')+'%'


def vector(values, size=None):
    if not isinstance(values, list) or not values or (size is not None and len(values) != size):
        raise ValueError('Invalid regime vector dimension')
    if any(isinstance(value,bool) or not isinstance(value,(int,float)) or not math.isfinite(value)
           or not 0 <= value <= 1 for value in values):
        raise ValueError('Regime probabilities must be finite numbers between zero and one')
    if not math.isclose(sum(values),1,rel_tol=0,abs_tol=1e-8):
        raise ValueError('Regime probabilities must sum to one')
    return list(values)


def _same(left,right):
    return len(left)==len(right) and all(math.isclose(a,b,rel_tol=0,abs_tol=1e-10) for a,b in zip(left,right))


def _record(raw, month, window, dynamics):
    calibration = raw['calibration']
    cutoff = date.fromisoformat(calibration['information_before'])
    if (raw['decision_month'] != month or calibration['decision_month'] != month
            or cutoff.isoformat() != month+'-01' or calibration.get('window') != window
            or calibration.get('regime_dynamics') != dynamics):
        raise ValueError('Decision month, cutoff or case metadata do not match')
    result = {'month':month, 'status':calibration['status'],
              'reason':calibration.get('reason','Probabilità non disponibili'),
              'estimates_status':raw.get('estimates',{}).get('status'), 'cutoff':str(cutoff)}
    if calibration['status'] != 'ok':
        return result
    probabilities = vector(calibration['regime_probabilities'])
    observed = date.fromisoformat(calibration['signal_observation_month']+'-01')
    inputs = calibration['signal_inputs']
    if observed >= cutoff or not inputs:
        raise ValueError('Missing or future macro signal')
    availability = [date.fromisoformat(row['available_on']) for row in inputs.values()]
    if any(day >= cutoff for day in availability):
        raise ValueError('Macro input was unavailable at the decision cutoff')
    training_start = calibration['history_observation_start']
    training_end = calibration['history_observation_end']
    date.fromisoformat(training_start+'-01'); date.fromisoformat(training_end+'-01')
    if training_start > training_end or training_end >= str(observed)[:7]:
        raise ValueError('Signal overlaps model fitting history')
    result.update(probabilities=probabilities,model=calibration['selected_model'],
        scope=calibration['regime_scope'],signal_month=str(observed)[:7],
        latest_available_on=str(max(availability)),training_start=training_start,training_end=training_end,
        training_observations=calibration['history_observations'],
        counts=calibration['training_regime_counts'],preprocessing=calibration['preprocessing'],
        feature_names=list(inputs), feature_dates={key:row['available_on'] for key,row in inputs.items()},
        # A fingerprint verifies state identity within a paired refit. No identity across months is assumed.
        signal_fingerprint=hashlib.sha256(json.dumps(inputs,sort_keys=True).encode()).hexdigest(),
        state_fingerprint=hashlib.sha256(json.dumps(calibration['training_regimes'],sort_keys=True).encode()).hexdigest())
    if len(result['counts']) != len(probabilities):
        raise ValueError('Regime counts and probabilities have different dimensions')
    if dynamics == 'markov':
        markov = calibration.get('markov')
        if not markov or markov.get('allocation_uses') != 'filtered_current_decision_probabilities':
            raise ValueError('Unsupported or missing Markov probability semantics')
        if not _same(vector(markov['filtered_probabilities']),probabilities):
            raise ValueError('Filtered Markov probabilities differ from the decision probabilities')
        matrix = [vector(row,len(probabilities)) for row in markov['transition_matrix']]
        if len(matrix) != len(probabilities):
            raise ValueError('Markov transition matrix is not square')
        forecast = vector(markov['next_decision_forecast'],len(probabilities))
        expected = [sum(probabilities[i]*matrix[i][j] for i in range(len(probabilities)))
                    for j in range(len(probabilities))]
        if not _same(expected,forecast):
            raise ValueError('Markov forecast does not equal filtered probabilities times transition matrix')
        result.update(matrix=matrix,forecast=forecast,forecast_month=next_month(month),
                      independent_probabilities=vector(markov['independent_probabilities'],len(probabilities)),
                      transition_pairs=markov['transition_pairs'])
    return result


def load_dashboard(path=DEFAULT_REPORT):
    path = Path(path)
    content = path.read_bytes()
    raw = json.loads(content)
    start,end = raw['start'][:7],raw['end'][:7]
    date.fromisoformat(start+'-01'); date.fromisoformat(end+'-01')
    if start > end or not raw.get('cases'):
        raise ValueError('Empty report or unordered evaluation dates')
    months=[]; month=start
    while month <= end:
        months.append(month); month=next_month(month)
    cases={}
    for case in raw['cases'].values():
        window,dynamics=case['window'],case['regime_dynamics']
        if window not in WINDOWS or dynamics not in METHODS or (window,dynamics) in cases:
            raise ValueError('Unsupported or duplicate window/dynamics case')
        records={}
        for item in case['calibrations']:
            month=item['decision_month']
            if month not in months or month in records:
                raise ValueError('Duplicate decision month or observation outside the evaluation interval')
            records[month]=_record(item,month,window,dynamics)
        for month in months:
            records.setdefault(month,{'month':month,'status':'unavailable',
                                      'reason':'Mese assente dal report','cutoff':month+'-01'})
        cases[window,dynamics]=records
    return {'start':start,'end':end,'first_oos_month':start,'months':months,
            'features':raw['features'],'cases':cases,'source_name':path.name,
            'source_sha256':hashlib.sha256(content).hexdigest()}


def snapshot(data,window,month):
    if month not in data['months'] or window not in WINDOWS:
        raise ValueError('Unknown month or window')
    records={method:data['cases'].get((window,method),{}).get(month)
             for method in METHODS}
    classic,markov=records['independent'],records['markov']
    aligned=False
    if classic and markov and classic['status']==markov['status']=='ok':
        aligned=(classic['model']==markov['model']
                 and classic['state_fingerprint']==markov['state_fingerprint']
                 and classic['feature_names']==markov['feature_names']
                 and classic['signal_month']==markov['signal_month']
                 and classic['signal_fingerprint']==markov['signal_fingerprint']
                 and classic['training_start']==markov['training_start']
                 and classic['training_end']==markov['training_end']
                 and _same(classic['probabilities'],markov['independent_probabilities']))
    current=[]; forecast=[]; transitions=[]
    for method,record in records.items():
        if not record or record['status']!='ok':
            continue
        for i,value in enumerate(record['probabilities']):
            current.append({'month':month,'probability_month':month,'horizon':'current_decision',
                'window':window,'method':METHODS[method],'state':f'Regime {i+1}',
                'state_index':i,'scope':record['scope'],'probability':value,'label':percent(value)})
    if markov and markov['status']=='ok':
        for i,value in enumerate(markov['forecast']):
            forecast.append({'month':month,'probability_month':markov['forecast_month'],
                'horizon':'next_decision_forecast','window':window,'method':'Previsione Markov',
                'state':f'Regime {i+1}','state_index':i,'scope':markov['scope'],
                'probability':value,'label':percent(value)})
        for i,row in enumerate(markov['matrix']):
            for j,value in enumerate(row):
                transitions.append({'from_state':f'Regime {i+1}','to_state':f'Regime {j+1}',
                                    'probability':value,'label':percent(value)})
    return {'month':month,'window':window,'is_first_oos':month==data['first_oos_month'],
            'aligned':aligned,'methods':records,'current':current,'forecast':forecast,'transitions':transitions}


def timeline(data,window):
    rows=[]
    for method,label in METHODS.items():
        segment=0
        for month in data['months']:
            record=data['cases'].get((window,method),{}).get(month)
            if not record or record['status']!='ok':
                segment+=1
                rows.append({'month':month,'date':month+'-01','method':label,'segment':str(segment),
                             'probability':None,'label':'Non disponibile','states':None})
                continue
            value=max(record['probabilities'])
            rows.append({'month':month,'date':month+'-01','method':label,'segment':str(segment),
                         'probability':value,'label':percent(value),'states':len(record['probabilities'])})
    gaps=[]
    for month in data['months']:
        values=[data['cases'].get((window,method),{}).get(month) for method in METHODS]
        if all(not record or record['status']!='ok' for record in values):
            gaps.append({'start':month+'-01','end':next_month(month)+'-01'})
    return rows,gaps
