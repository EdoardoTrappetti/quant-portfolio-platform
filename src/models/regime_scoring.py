"""Regularized Gaussian mixture scores for chronological macro validation."""

import numpy as np
from scipy.special import logsumexp


class ShrunkGaussianClassifier:
    """Finite class densities even with singleton regimes; rare classes borrow moments."""
    def __init__(self, values, labels, clusters, prior_observations=12.0):
        values, labels = np.asarray(values, dtype=float), np.asarray(labels)
        if (values.ndim != 2 or not len(values) or len(labels) != len(values)
                or not np.isfinite(values).all() or prior_observations <= 0
                or not np.isfinite(prior_observations)):
            raise ValueError('Invalid density training data or shrinkage')
        self.support_ = np.bincount(labels, minlength=clusters)
        if len(self.support_) != clusters or np.any(self.support_ == 0):
            raise ValueError('Empty fitted regime')
        base_mean, base_var = values.mean(axis=0), values.var(axis=0)
        base_var = np.maximum(base_var, 1e-6)
        self.means_, self.variances_, self.strengths_ = [], [], []
        for regime, n in enumerate(self.support_):
            local = values[labels == regime]
            mean, var = local.mean(axis=0), local.var(axis=0)
            strength = float(n / (n + prior_observations))
            self.means_.append(strength*mean + (1-strength)*base_mean)
            variance = (strength*var + (1-strength)*base_var
                        + strength*(1-strength)*(mean-base_mean)**2)
            self.variances_.append(np.maximum(variance, 0.05*base_var))
            self.strengths_.append(strength)
        self.means_, self.variances_ = np.asarray(self.means_), np.asarray(self.variances_)
        self.priors_ = (self.support_ + 0.5) / (len(values) + 0.5*clusters)

    def log_joint(self, values):
        values = np.asarray(values, dtype=float)
        differences = values[:, None, :] - self.means_[None, :, :]
        scores = (-0.5*np.sum(np.log(2*np.pi*self.variances_)[None, :, :]
                             + differences**2/self.variances_[None, :, :], axis=2)
                  + np.log(self.priors_)[None, :])
        if not np.isfinite(scores).all():
            raise ValueError('Non-finite predictive density')
        return scores

    def score_samples(self, values):
        return logsumexp(self.log_joint(values), axis=1)

    def predict_proba(self, values):
        joint = self.log_joint(values)
        return np.exp(joint - logsumexp(joint, axis=1)[:, None])
