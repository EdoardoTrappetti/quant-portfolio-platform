"""Descriptive out-of-sample statistics in consecutive twelve-month blocks."""

import numpy as np


def annual_blocks(initial_value, history, initial_date):
    if not history:
        return []
    previous = float(initial_value)
    if not np.isfinite(previous) or previous <= 0:
        raise ValueError('Initial equity must be positive and finite')
    reports = []
    for offset in range(0, len(history), 12):
        block = history[offset:offset+12]
        values = np.asarray([previous, *(float(row['value']) for row in block)])
        if not np.isfinite(values).all() or np.any(values <= 0):
            raise ValueError('Expected positive finite out-of-sample equity')
        returns = values[1:]/values[:-1]-1
        reports.append({
            'period':offset//12+1,
            'start':initial_date if offset == 0 else history[offset-1]['date'],
            'end':block[-1]['date'],'months':len(block),'complete_twelve_months':len(block)==12,
            'total_net_return':float(values[-1]/values[0]-1),
            'annualized_net_return':float((values[-1]/values[0])**(12/len(block))-1),
            'annualized_volatility':float(returns.std(ddof=1)*np.sqrt(12)) if len(block)>1 else None,
            'maximum_drawdown_monthly':float((1-values/np.maximum.accumulate(values)).max()),
            'positive_months':int(np.sum(returns>0)),
            'minimum_monthly_return':float(returns.min()),'maximum_monthly_return':float(returns.max()),
        })
        previous = values[-1]
    return reports
