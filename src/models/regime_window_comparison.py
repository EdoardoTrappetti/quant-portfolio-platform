"""Compare rolling/expanding macro calibrations and optional Markov dynamics on real inputs."""

import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path

from .adaptive_regime_engine import (
    VintagePanel, calibrate, month_start, next_month, read_feature_manifest, read_vintages,
)
from .regime_conditional_estimates import ReturnPanel, estimate, read_returns


def compare(panel, returns, start, end, *, windows=('rolling','expanding'),
            dynamics=('independent',), **settings):
    if (start>end or not windows or not dynamics or len(set(windows))!=len(windows)
            or len(set(dynamics))!=len(dynamics) or set(windows)-{'rolling','expanding'}
            or set(dynamics)-{'independent','markov'}):
        raise ValueError('Expected ordered dates and distinct supported window/dynamics choices')
    cases={}
    for window in windows:
        for regime_dynamics in dynamics:
            rows=[]
            day=start
            while day<=end:
                calibration=calibrate(panel,day,window=window,regime_dynamics=regime_dynamics,**settings)
                record={'decision_month':str(day)[:7],'calibration':calibration}
                status=calibration['status']
                if returns is not None:
                    record['estimates']=estimate(calibration,returns)
                    status=record['estimates']['status']
                record['status']=status
                rows.append(record)
                day=next_month(day)
            key=f'{window}_{regime_dynamics}'
            cases[key]={
                'window':window,'regime_dynamics':regime_dynamics,'months':len(rows),
                'ready_months':sum(row['status']=='ok' for row in rows),
                'selected_models':dict(Counter(row['calibration']['selected_model']
                    for row in rows if row['calibration']['status']=='ok')),
                'unavailable':[{'decision_month':row['decision_month'],
                    'reason':row['calibration'].get('reason') or row.get('estimates',{}).get('reason')}
                    for row in rows if row['status']!='ok'],
                'calibrations':rows,
            }
    return {'start':str(start),'end':str(end),'features':list(panel.features),
            'performance_backtest_executed':False,
            'scope':'Monthly macro calibration and ETF moment readiness; not portfolio returns',
            'selection_uses':'Chronological macro predictive validation; no outer portfolio performance',
            'cases':cases}


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--vintages',type=Path,required=True)
    group=parser.add_mutually_exclusive_group(required=True)
    group.add_argument('--feature',action='append')
    group.add_argument('--feature-manifest',type=Path)
    parser.add_argument('--returns',type=Path)
    parser.add_argument('--asset',action='append')
    parser.add_argument('--start',required=True)
    parser.add_argument('--end',required=True)
    parser.add_argument('--window',choices=('rolling','expanding'),action='append')
    parser.add_argument('--regime-dynamics',choices=('independent','markov'),action='append')
    parser.add_argument('--training-months',type=int,default=120)
    parser.add_argument('--sample-start')
    parser.add_argument('--min-train',type=int,default=36)
    parser.add_argument('--validation-months',type=int,default=12)
    parser.add_argument('--components',type=int,default=6)
    parser.add_argument('--clusters',type=int,nargs='+',default=[1,2,3,4,5])
    parser.add_argument('--selection',choices=('predictive','silhouette'),default='predictive')
    parser.add_argument('--markov-prior-mass',type=float,default=5.0)
    parser.add_argument('--max-stale-months',type=int,default=3)
    parser.add_argument('--output',type=Path,required=True)
    args=parser.parse_args()
    try:
        start,end=month_start(args.start),month_start(args.end)
        features=read_feature_manifest(args.feature_manifest,start) if args.feature_manifest else args.feature
        panel=VintagePanel(read_vintages(args.vintages),features)
        returns=None
        if args.returns:
            rows=list(read_returns(args.returns))
            assets=args.asset or list(dict.fromkeys(row.asset_id for row in rows))
            returns=ReturnPanel(rows,assets)
        elif args.asset:
            raise ValueError('--asset requires --returns')
        report=compare(panel,returns,start,end,
            windows=args.window or ('rolling','expanding'),
            dynamics=args.regime_dynamics or ('independent',),
            training_months=args.training_months,
            sample_start=month_start(args.sample_start) if args.sample_start else None,
            min_train=args.min_train,validation_months=args.validation_months,
            components=args.components,spaces=('PCA',),candidates=args.clusters,
            selection=args.selection,markov_prior_mass=args.markov_prior_mass,
            max_stale_months=args.max_stale_months)
        report['input_sha256']={name:hashlib.sha256(path.read_bytes()).hexdigest()
            for name,path in [('vintages',args.vintages),('returns',args.returns),
                              ('manifest',args.feature_manifest)] if path is not None}
        args.output.parent.mkdir(parents=True,exist_ok=True)
        temporary=args.output.with_suffix('.tmp')
        temporary.write_text(json.dumps(report,indent=2,allow_nan=False)+'\n')
        temporary.replace(args.output)
        for name,case in report['cases'].items():
            print(f"{name:25} ready {case['ready_months']}/{case['months']} models {case['selected_models']}")
            for row in case['unavailable']:
                print(f"  {row['decision_month']}: {row['reason']}")
        print(f'Saved {args.output}; no investment performance has been calculated.')
        return 0 if all(case['ready_months']==case['months'] for case in report['cases'].values()) else 1
    except (OSError,ValueError,KeyError,TypeError) as exc:
        parser.exit(2,f'Cannot compare regime windows: {exc}\n')


if __name__=='__main__':
    raise SystemExit(main())
