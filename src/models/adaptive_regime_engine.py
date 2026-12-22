"""Monthly point-in-time macro regimes with chronological candidate selection."""

import argparse
import csv
import json
import re
from bisect import bisect_left
from collections import defaultdict
from dataclasses import dataclass
from datetime import date, timedelta
from math import isfinite
from pathlib import Path

import numpy as np
from sklearn.cluster import KMeans
from sklearn.decomposition import PCA
from sklearn.discriminant_analysis import LinearDiscriminantAnalysis
from sklearn.metrics import silhouette_score
from sklearn.preprocessing import StandardScaler
from threadpoolctl import threadpool_limits

from .regime_scoring import ShrunkGaussianClassifier
from .regime_dynamics import apply_markov


@dataclass(frozen=True)
class Vintage:
    month: date
    feature: str
    available_on: date
    value: float


def month_start(text):
    if not re.fullmatch(r"[0-9]{4}-[0-9]{2}", text):
        raise ValueError(f"Expected YYYY-MM, found {text!r}")
    return date.fromisoformat(text + "-01")


def next_month(month):
    return (month.replace(day=28) + timedelta(days=4)).replace(day=1)


@dataclass(frozen=True)
class Series:
    dates: tuple[date, ...]
    values: tuple[float, ...]

    def before(self, cutoff):
        index = bisect_left(self.dates, cutoff) - 1
        return (self.dates[index], self.values[index]) if index >= 0 else None


class VintagePanel:
    def __init__(self, observations, features):
        self.features = tuple(features)
        if not self.features or len(set(self.features)) != len(self.features):
            raise ValueError("Specify a fixed list of distinct macro features")
        grouped = defaultdict(dict)
        allowed = set(self.features)
        for row in observations:
            if row.feature not in allowed:
                continue
            if row.month.day != 1 or row.available_on < next_month(row.month) - timedelta(days=1):
                raise ValueError(f"Invalid availability for completed month {row.month}: {row.feature}")
            if not isfinite(row.value):
                raise ValueError(f"Non-finite value for {row.feature} on {row.available_on}")
            values = grouped[row.month, row.feature]
            if row.available_on in values:
                raise ValueError(f"Duplicate vintage: {row.feature}, {row.month}, {row.available_on}")
            values[row.available_on] = row.value

        self.months = sorted({month for month, _ in grouped})
        self.series = {}
        for key, values in grouped.items():
            ordered = sorted(values.items())
            self.series[key] = Series(tuple(day for day, _ in ordered), tuple(value for _, value in ordered))

    def snapshot(self, cutoff):
        rows = {}
        for month in self.months:
            if month >= cutoff:
                break
            sources = [self.series.get((month, feature)) for feature in self.features]
            values = [series.before(cutoff) if series is not None else None for series in sources]
            if all(value is not None for value in values):
                rows[month] = values
        return rows

    def first_complete(self, month):
        sources = [self.series[month, feature] for feature in self.features]
        available = max(series.dates[0] for series in sources)
        cutoff = available + timedelta(days=1)
        return available, [series.before(cutoff)[1] for series in sources]


def read_vintages(path):
    with path.open(newline="", encoding="utf-8") as stream:
        reader = csv.DictReader(stream)
        if not {"observation_month", "feature", "available_on", "value"}.issubset(reader.fieldnames or []):
            raise ValueError("CSV requires observation_month,feature,available_on,value")
        for row in reader:
            try:
                feature = row["feature"].strip()
                if not feature:
                    raise ValueError("Empty feature")
                yield Vintage(month_start(row["observation_month"]), feature,
                              date.fromisoformat(row["available_on"]), float(row["value"]))
            except (ValueError, TypeError, AttributeError) as exc:
                raise ValueError(f"{path}:{reader.line_num}: {exc}") from exc


@dataclass(frozen=True)
class Candidate:
    space: str
    clusters: int


def fit_candidate(values, candidate, components, *, allow_rare=True, shrinkage_observations=12.0):
    scaler = StandardScaler().fit(values)
    scaled = scaler.transform(values)
    pca = None
    if candidate.space == "PCA":
        if not np.any(np.var(scaled,axis=0) > 1e-12):
            raise ValueError("PCA training has no variance")
        n_components = min(components, scaled.shape[1], len(scaled) - 1)
        pca = PCA(n_components=n_components, svd_solver="full").fit(scaled)
        scaled = pca.transform(scaled)
    clusterer = KMeans(n_clusters=candidate.clusters, n_init=10, random_state=42)
    if len(np.unique(scaled, axis=0)) < candidate.clusters:
        raise ValueError("Too few distinct macro observations")
    labels = clusterer.fit_predict(scaled)
    support = np.bincount(labels, minlength=candidate.clusters)
    if min(support) < 3 and not allow_rare:
        raise ValueError("A fitted regime has fewer than three observations")
    if candidate.clusters == 1 or min(support) < 3:
        classifier = ShrunkGaussianClassifier(scaled, labels, candidate.clusters, shrinkage_observations)
    else:
        classifier = LinearDiscriminantAnalysis(solver="lsqr", shrinkage="auto").fit(scaled, labels)
    return scaler, pca, classifier, labels


def predict(model, values):
    scaler, pca, classifier, _ = model
    features = scaler.transform(values)
    if pca is not None:
        features = pca.transform(features)
    return classifier.predict_proba(features)


def vector(row):
    return [value for _, value in row]


def historical_signals(panel, first_observation, cutoff, model, max_stale_months=3):
    """Replay inputs available at each older decision in the current model's regime space."""
    records = []
    values = []
    decision = next_month(first_observation)
    while decision < cutoff:
        snapshot = panel.snapshot(decision)
        if snapshot:
            observation = next(reversed(snapshot))
            age = (decision.year-observation.year)*12+decision.month-observation.month
            if observation >= first_observation and (max_stale_months is None or age <= max_stale_months):
                row = snapshot[observation]
                records.append({
                    "decision_month": decision.isoformat()[:7],
                    "observation_month": observation.isoformat()[:7],
                    "latest_input_available_on": max(day for day, _ in row).isoformat(),
                })
                values.append(vector(row))
        decision = next_month(decision)
    if values:
        for record, probabilities in zip(records, predict(model, values)):
            record["probabilities"] = probabilities.tolist()
    return records


def window_history(months, signal_month, training_months, window, sample_start=None):
    """Choose calendar rolling history or all expanding history, excluding the signal."""
    if window not in ("rolling", "expanding") or training_months < 1:
        raise ValueError("Expected rolling/expanding window and positive training months")
    start = sample_start
    if window == "rolling":
        index = signal_month.year*12 + signal_month.month-1-training_months
        rolling_start = date(index//12,index%12+1,1) if index >= 12 else date.min
        start = max(start,rolling_start) if start else rolling_start
    return [month for month in months if month < signal_month and (start is None or month >= start)]


def calibrate(panel, cutoff, *, training_months=120, min_train=36, validation_months=12,
              candidates=(1, 2, 3, 4, 5), components=6, spaces=("RAW", "PCA"),
              window="rolling", sample_start=None, selection="predictive",
              regime_dynamics="independent", shrinkage_observations=12.0,
              markov_prior_mass=5.0, max_stale_months=3):
    """Select a candidate on a chronological block and score the latest unseen row."""
    if (cutoff.day != 1 or min_train < 6 or validation_months < 3 or components < 1
            or not spaces or len(set(spaces)) != len(spaces) or set(spaces) - {"RAW", "PCA"}
            or not candidates or min(candidates) < 1 or training_months < 1
            or window not in ("rolling", "expanding")
            or (window == "rolling" and training_months < min_train + validation_months)
            or selection not in ("predictive", "silhouette")
            or regime_dynamics not in ("independent", "markov")
            or not isfinite(shrinkage_observations) or shrinkage_observations <= 0
            or not isfinite(markov_prior_mass) or markov_prior_mass <= 0
            or (max_stale_months is not None and max_stale_months < 1)
            or (sample_start is not None and (sample_start.day != 1 or sample_start >= cutoff))):
        raise ValueError("Invalid monthly calibration parameters")

    known = panel.snapshot(cutoff)
    months = list(known)
    result = {"decision_month": cutoff.isoformat()[:7], "information_before": cutoff.isoformat(),
              "engine_version":"2","window":window,"training_months":training_months if window == "rolling" else None,
              "sample_start":str(sample_start) if sample_start else None,
              "selection":selection,"regime_dynamics":regime_dynamics}
    if len(months) < min_train + validation_months + 1:
        return dict(result, status="unavailable", reason="Insufficient complete macro observations")
    signal_month = months[-1]
    stale_months = (cutoff.year-signal_month.year)*12+cutoff.month-signal_month.month
    if max_stale_months is not None and stale_months > max_stale_months:
        return dict(result,status="unavailable",reason="Latest complete macro signal is stale",
                    signal_observation_month=str(signal_month)[:7],stale_months=stale_months)
    history = window_history(months,signal_month,training_months,window,sample_start)
    if len(history) < min_train + validation_months:
        return dict(result,status="unavailable",reason="Insufficient history inside selected window")
    validation = history[-validation_months:]
    dated_validation = [panel.first_complete(month) for month in validation]
    validation_start = min(day for day, _ in dated_validation)
    earlier = panel.snapshot(validation_start)
    fit_months = [month for month in history[:-validation_months] if month in earlier]
    if len(fit_months) < min_train:
        return dict(result, status="unavailable", reason="Insufficient training history before validation releases")

    validation_values = np.asarray([values for _, values in dated_validation])
    selection_values = np.asarray([vector(earlier[month]) for month in fit_months])
    final_values = np.asarray([vector(known[month]) for month in history])
    evaluated = []
    ranked = []
    with threadpool_limits(limits=1):
        for space in spaces:
            for k in sorted(set(candidates)):
                candidate = Candidate(space, k)
                record = {"model": f"{space}_K{k}", "space": space, "clusters": k}
                evaluated.append(record)
                try:
                    model = fit_candidate(selection_values, candidate, components,
                        allow_rare=selection != "silhouette",shrinkage_observations=shrinkage_observations)
                    labels = predict(model, validation_values).argmax(axis=1)
                    record["validation_regimes_observed"] = len(set(labels))
                    record["training_regime_counts"] = np.bincount(model[3],minlength=k).tolist()
                    if selection == "silhouette":
                        if not 2 <= len(set(labels)) < len(labels):
                            raise ValueError("Validation reveals insufficient regime separation")
                        score = float(silhouette_score(model[0].transform(validation_values), labels))
                    else:
                        # All candidates are scored in the same original standardized feature space,
                        # even when their clustering used different PCA dimensions.
                        scorer = ShrunkGaussianClassifier(model[0].transform(selection_values),
                            model[3],k,shrinkage_observations)
                        score = float(scorer.score_samples(model[0].transform(validation_values)).mean())
                    if not isfinite(score):
                        raise ValueError("Non-finite validation score")
                except (ValueError, np.linalg.LinAlgError) as exc:
                    record.update(status="rejected", reason=str(exc))
                    continue
                record.update(status="eligible", validation_score=score,
                    score_metric="macro_predictive_log_density" if selection == "predictive" else "silhouette")
                ranked.append((score, candidate, record))

        ranked.sort(key=lambda entry: (-entry[0], entry[1].clusters, entry[1].space != "RAW"))
        for _, candidate, record in ranked:
            try:
                final_model = fit_candidate(final_values, candidate, components,
                    allow_rare=selection != "silhouette",shrinkage_observations=shrinkage_observations)
                probabilities = predict(final_model, [vector(known[signal_month])])[0]
                training_probabilities = predict(final_model, final_values)
                historical = historical_signals(panel, history[0], cutoff, final_model,max_stale_months)
                markov_report = None
                if regime_dynamics == "markov":
                    historical, probabilities, markov_report = apply_markov(historical,probabilities,
                        str(cutoff)[:7],final_model[2].priors_,markov_prior_mass)
            except (ValueError, np.linalg.LinAlgError) as exc:
                record.update(status="refit_rejected", reason=str(exc))
                continue
            record["status"] = "selected"
            return dict(
                result, status="ok", signal_observation_month=signal_month.isoformat()[:7],
                signal_inputs={
                    key: {"available_on": day.isoformat(), "value": value}
                    for key, (day, value) in zip(panel.features, known[signal_month])
                },
                selected_model=record["model"], candidate_results=evaluated,
                history_observation_start=str(history[0])[:7], history_observation_end=str(history[-1])[:7],
                history_observations=len(history),markov=markov_report,
                classifier=type(final_model[2]).__name__,
                training_regime_counts=np.bincount(final_model[3],minlength=candidate.clusters).tolist(),
                rare_regime_policy="regularized Gaussian classifier for singleton/two-month classes; ETF moment shrinkage",
                preprocessing={"fit_before": cutoff.isoformat(), "fit_observations": len(final_values),
                    "standardized_features": len(panel.features),
                    "pca_components": final_model[1].n_components_ if final_model[1] is not None else None,
                    "explained_variance_ratio": final_model[1].explained_variance_ratio_.tolist()
                        if final_model[1] is not None else None},
                validation_information_before=validation_start.isoformat(),
                validation_observation_months=[str(month)[:7] for month in validation],
                selection_training_observation_months=[str(month)[:7] for month in fit_months],
                regime_probabilities=probabilities.tolist(),
                historical_signals=historical,
                training_regimes_probability_kind="independent classification under current refit",
                training_regimes=[
                    {"observation_month": str(month)[:7],
                     "latest_input_available_on": max(day for day, _ in known[month]).isoformat(),
                     "probabilities": probs.tolist()}
                    for month, probs in zip(history, training_probabilities)
                ],
                regime_scope=f"{cutoff.isoformat()[:7]}:{window}:{regime_dynamics}:{record['model']}",
            )
    return dict(result, status="unavailable", reason="No candidate passed selection and refit",
                candidate_results=evaluated)


def demo_vintages():
    rng = np.random.default_rng(42)
    month = date(2011, 1, 1)
    features = ("growth", "inflation", "stress")
    centers = ((-3, -1, 2), (3, 1, -2), (0, 4, 4))
    for index in range(180):
        following = next_month(month)
        center = centers[(index // 4) % len(centers)]
        for position, (key, value) in enumerate(zip(features, center)):
            estimate = float(value + rng.normal(scale=0.4))
            yield Vintage(month, key, following + timedelta(days=4 + position * 6), estimate)
            yield Vintage(month, key, following + timedelta(days=44), estimate + 0.025)
        month = following


def read_feature_manifest(path, cutoff):
    """Load an ex-ante fixed universe; never select with later evaluation information."""
    report = json.loads(path.read_text())
    features = report.get("selected_features")
    if (report.get("selection_policy") != "frozen_before_evaluation"
            or date.fromisoformat(report.get("information_before", "")) > cutoff
            or not isinstance(features, list) or not features
            or any(not isinstance(feature, str) or not feature for feature in features)
            or len(set(features)) != len(features)):
        raise ValueError("Invalid feature manifest or selection after evaluation start")
    return features


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--vintages", type=Path)
    source.add_argument("--demo", action="store_true")
    parser.add_argument("--feature", action="append")
    parser.add_argument("--feature-manifest", type=Path)
    parser.add_argument("--space", choices=("RAW", "PCA"), action="append")
    parser.add_argument("--start", required=True, help="First decision month (YYYY-MM)")
    parser.add_argument("--end", required=True, help="Last decision month (YYYY-MM)")
    parser.add_argument("--training-months", type=int, default=120)
    parser.add_argument("--window",choices=("rolling","expanding"),default="rolling")
    parser.add_argument("--sample-start")
    parser.add_argument("--selection",choices=("predictive","silhouette"),default="predictive")
    parser.add_argument("--regime-dynamics",choices=("independent","markov"),default="independent")
    parser.add_argument("--markov-prior-mass",type=float,default=5.0)
    parser.add_argument("--max-stale-months",type=int,default=3)
    parser.add_argument("--min-train", type=int, default=36)
    parser.add_argument("--validation-months", type=int, default=12)
    parser.add_argument("--clusters", type=int, nargs="+", default=[1, 2, 3, 4, 5])
    parser.add_argument("--components", type=int, default=6)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    if args.vintages and not (args.feature or args.feature_manifest):
        parser.error("--vintages requires a fixed list of --feature names")
    if args.demo and (args.feature or args.feature_manifest or args.space):
        parser.error("--demo supplies its own synthetic features")
    try:
        start, end = month_start(args.start), month_start(args.end)
        if start > end:
            raise ValueError("Start month is after the end month")
        if args.feature and args.feature_manifest:
            raise ValueError("Choose --feature or --feature-manifest")
        features = (read_feature_manifest(args.feature_manifest, start) if args.feature_manifest
                    else args.feature or ("growth", "inflation", "stress"))
        rows = demo_vintages() if args.demo else read_vintages(args.vintages)
        panel = VintagePanel(rows, features)
        calibrations = []
        cutoff = start
        while cutoff <= end:
            calibrations.append(calibrate(
                panel, cutoff, training_months=args.training_months, min_train=args.min_train,
                validation_months=args.validation_months, candidates=args.clusters, components=args.components, spaces=args.space or ("RAW", "PCA"),
                window=args.window,sample_start=month_start(args.sample_start) if args.sample_start else None,
                selection=args.selection,regime_dynamics=args.regime_dynamics,
                markov_prior_mass=args.markov_prior_mass,max_stale_months=args.max_stale_months,
            ))
            cutoff = next_month(cutoff)
        report = json.dumps({
            "source": "synthetic demo" if args.demo else str(args.vintages),
            "features": list(features), "training_months": args.training_months,"window":args.window,
            "selection":args.selection,"regime_dynamics":args.regime_dynamics,
            "validation_months": args.validation_months, "components_max": args.components,
            "calibrations": calibrations,
        }, indent=2, allow_nan=False) + "\n"
        if args.output:
            args.output.write_text(report, encoding="utf-8")
        print(report, end="")
        return 0 if all(item["status"] == "ok" for item in calibrations) else 1
    except (OSError, ValueError) as exc:
        parser.exit(2, f"Cannot calibrate macro regimes: {exc}\n")


if __name__ == "__main__":
    raise SystemExit(main())
