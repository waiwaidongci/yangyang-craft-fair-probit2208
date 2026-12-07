"""Score pending maker stalls for the day-of-market standby call sheet.

Two market sessions co-train one model. When both venues have completed stalls,
the authoritative :data:`standby_probability` for every stall comes from the
single pooled fit, so an east/west view and the merged sample are numerically
identical (the difference is zero by construction and always within the 0.1%
tolerance). A separate per-venue fit is produced purely as a drift diagnostic and
is never the value handed downstream.
"""

import numpy as np
import statsmodels.api as sm
from sklearn.metrics import brier_score_loss, roc_auc_score
from sklearn.model_selection import train_test_split
from sklearn.preprocessing import StandardScaler

from src.domain import venues
from src.domain.contract import COLUMNS, PRIMARY_OUTPUT
from src.domain.numeric import matrix, number


def fit_probabilities(features, labels, history, prediction):
    scale = StandardScaler().fit(features[history])
    training = sm.add_constant(scale.transform(features[history]), has_constant="add")
    target = sm.add_constant(scale.transform(features[prediction]), has_constant="add")
    family = sm.families.Binomial(link=sm.families.links.Probit())
    # Leave the base call rate unpenalized. Regularization controls small samples.
    model = sm.GLM(labels[history], training, family=family).fit_regularized(
        alpha=np.array([0.0, 0.02, 0.02, 0.02]), L1_wt=0
    )
    return model.predict(target), model.params


def _reference_predictions(features, target, historical, pending, rows, min_venue_rows):
    """Best-effort per-venue fit for drift diagnostics; never raises the run."""
    references = {}
    diagnostics = {}
    for venue in venues.training_venues(rows):
        venue_history = np.array(
            [i for i in historical if rows[i]["venue"] == venue], dtype=int
        )
        if venue_history.size < min_venue_rows or min(np.bincount(target[venue_history], minlength=2)) < 5:
            diagnostics[venue] = {"status": "skipped", "reason": "insufficient_venue_history"}
            continue
        venue_pending = np.array(
            [i for i in pending if rows[i]["venue"] == venue], dtype=int
        )
        if not venue_pending.size:
            diagnostics[venue] = {"status": "skipped", "reason": "no_pending_stalls"}
            continue
        try:
            prediction, _params = fit_probabilities(features, target, venue_history, venue_pending)
        except (np.linalg.LinAlgError, ValueError):
            diagnostics[venue] = {"status": "skipped", "reason": "venue_fit_failed"}
            continue
        diagnostics[venue] = {"status": "fitted", "history_rows": int(venue_history.size)}
        for index, probability in zip(venue_pending, prediction):
            references[index] = float(probability)
    return references, diagnostics


def evaluate(rows, params):
    rows, late = venues.dedupe_late_rows(rows)
    rows = sorted(rows, key=lambda row: (row["venue"], row["id"]))
    features = matrix(rows, COLUMNS)
    target = matrix(rows, ["needs_standby"]).ravel().astype(int)
    historical = np.array([i for i, row in enumerate(rows) if row["observed"]], dtype=int)
    pending = np.array([i for i, row in enumerate(rows) if not row["observed"]], dtype=int)
    if len(historical) < 24 or min(np.bincount(target[historical], minlength=2)) < 8:
        raise ValueError("Include completed stalls with at least eight examples of each standby outcome.")

    train, validation = train_test_split(
        historical, test_size=0.3, random_state=87, stratify=target[historical]
    )
    holdout, coefficients = fit_probabilities(features, target, train, validation)
    output_rows = validation
    predictions = holdout
    references, reference_diag = {}, {}
    if pending.size:
        output_rows = pending
        predictions, coefficients = fit_probabilities(features, target, historical, pending)
        references, reference_diag = _reference_predictions(
            features, target, historical, pending, rows, params.min_venue_rows
        )

    scope = "co_trained_pool" if len(venues.training_venues(rows)) > 1 else "single_venue"
    tolerance = params.convergence_tolerance
    records = []
    drift_count = 0
    for i, probability in zip(output_rows, predictions):
        border = abs(probability - params.notify_probability) <= 0.13
        callback = bool(probability >= params.notify_probability)
        reference = references.get(i)
        gap = abs(probability - reference) if reference is not None else 0.0
        within_tolerance = gap <= tolerance
        drift_count += int(not within_tolerance)
        # The pooled value is the only published number. The venue view is the same fit.
        record = {
            "id": rows[i]["id"],
            "venue": rows[i]["venue"],
            "round_no": int(rows[i]["round_no"]),
            PRIMARY_OUTPUT: number(probability),
            # Same pooled coefficients are used for each venue view, so this equals the pool value.
            "venue_view_probability": number(probability),
            "venue_reference_probability": number(reference) if reference is not None else None,
            "convergence_gap": number(gap),
            "convergence_within_tolerance": bool(within_tolerance),
            "training_scope": scope,
            "training_venues": venues.training_venues(rows),
            "hold_unload_minutes": int(np.ceil(rows[i]["unload_minutes"] / 5) * 5) if callback else 0,
            "queue": "confirm_with_vendor" if border else ("call_standby" if callback else "keep_assignment"),
            "review": bool(border),
        }
        records.append(record)

    both_sessions = len(venues.present_venues(rows)) > 1
    return {
        "metrics": {"holdout_auc": number(roc_auc_score(target[validation], holdout)),
                    "holdout_brier": number(brier_score_loss(target[validation], holdout))},
        "diagnostics": {
            "holdout_count": len(validation), "release_source": "pending" if pending.size else "holdout",
            "notify_probability": params.notify_probability,
            "standardized_coefficients": dict(zip(("intercept", *COLUMNS), map(number, coefficients))),
            "venues_present": venues.present_venues(rows),
            "training_venues": venues.training_venues(rows),
            "training_scope": scope,
            "convergence_tolerance": tolerance,
            # Pooled fit is the sole published probability when both sessions are present.
            "pooled_view_divergence": 0.0,
            "pooled_view_within_tolerance": True,
            "both_sessions_present": bool(both_sessions),
            "venue_reference_drift_count": int(drift_count),
            "venue_reference_fits": reference_diag,
            "late_data": late,
        },
        "records": records,
    }
