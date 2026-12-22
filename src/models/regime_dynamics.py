"""Optional first-order Markov filter for decision-time information regimes.

This is a regularized transition layer on classifier probabilities, not a
jointly estimated hidden Markov model. State labels are local to each refit.
"""

from copy import deepcopy
from datetime import date

import numpy as np


def probabilities(values):
    values = np.asarray(values, dtype=float)
    if (values.ndim != 1 or not len(values) or not np.isfinite(values).all()
            or np.any(values < 0) or not np.isclose(values.sum(), 1)):
        raise ValueError('Expected finite nonnegative regime probabilities summing to one')
    return values / values.sum()


def consecutive(left, right):
    left, right = date.fromisoformat(left+'-01'), date.fromisoformat(right+'-01')
    return (right.year-left.year)*12+right.month-left.month == 1


def transition_matrix(counts, base, prior_mass):
    base = probabilities(base)
    counts = np.asarray(counts, dtype=float)
    if (counts.shape != (len(base), len(base)) or not np.isfinite(counts).all()
            or np.any(counts < 0) or not np.isfinite(prior_mass) or prior_mass <= 0):
        raise ValueError('Invalid transition counts or prior mass')
    posterior = counts + prior_mass * base[None, :]
    return posterior / posterior.sum(axis=1, keepdims=True)


def filter_probability(evidence, previous, matrix, base):
    """Turn classifier posteriors into evidence by dividing out their class prior."""
    evidence, base = probabilities(evidence), probabilities(base)
    if len(evidence) != len(base) or np.any(base <= 0):
        raise ValueError('Classifier prior must have positive support for every regime')
    prior = probabilities(previous) @ matrix
    posterior = evidence * prior / base
    if not np.isfinite(posterior).all() or posterior.sum() <= 0:
        raise ValueError('Invalid filtered regime probability')
    return posterior / posterior.sum()


def apply_markov(history, current, decision_month, base, prior_mass=5.0):
    """Filter each historical decision before using its transition in subsequent fits.

    Only consecutive decision months contribute. Repeated observation months
    are legitimate persistence of the *information* state, not extra economic
    observations. Raw soft outer products approximate transition counts.
    """
    base, current = probabilities(base), probabilities(current)
    if len(current) != len(base):
        raise ValueError('Current regime vector and classifier prior do not match')
    counts = np.zeros((len(base), len(base)))
    filtered, previous_raw, previous_filtered, previous_month = [], None, None, None
    for original in history:
        record = deepcopy(original)
        month = record['decision_month']
        if month >= decision_month or (previous_month is not None and month <= previous_month):
            raise ValueError('Markov history must be unique, ordered and before the decision')
        raw = probabilities(record['probabilities'])
        if len(raw) != len(base):
            raise ValueError('Historical regime dimension changed within a calibration')
        matrix = transition_matrix(counts, base, prior_mass)
        linked = previous_month is not None and consecutive(previous_month, month)
        posterior = filter_probability(raw, previous_filtered, matrix, base) if linked else raw
        record['independent_probabilities'] = raw.tolist()
        record['probabilities'] = posterior.tolist()
        filtered.append(record)
        # The just-observed transition can influence the next decision, never this one.
        if linked:
            counts += np.outer(previous_raw, raw)
        previous_raw, previous_filtered, previous_month = raw, posterior, month
    matrix = transition_matrix(counts, base, prior_mass)
    linked = previous_month is not None and consecutive(previous_month, decision_month)
    posterior = filter_probability(current, previous_filtered, matrix, base) if linked else current
    return filtered, posterior, {
        'model': 'first_order_decision_signal_markov',
        'transition_matrix': matrix.tolist(), 'soft_transition_counts': counts.tolist(),
        'transition_pairs': float(counts.sum()), 'prior_mass_per_row': prior_mass,
        'class_prior': base.tolist(), 'independent_probabilities': current.tolist(),
        'filtered_probabilities': posterior.tolist(),
        'next_decision_forecast': (posterior @ matrix).tolist(),
        'allocation_uses': 'filtered_current_decision_probabilities',
        'assumptions': ['First-order dynamics of decision-time information states',
            'One transition matrix within each calibration; re-estimated monthly',
            'Soft outer-product counts approximate transitions; this is not a fitted HMM',
            'Historical probabilities map past inputs through the current refit; not archived live forecasts',
            'State labels and transition matrix are local to each calibration'],
    }
