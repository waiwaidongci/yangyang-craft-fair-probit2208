from src.domain import algorithm, venues
from src.domain.contract import EAST, Parameters, WEST
from src.domain.fixture import sample_rows


def _params(**overrides):
    return Parameters(**overrides)


def test_two_session_pooled_view_matches_within_tolerance():
    rows = sample_rows()
    result = algorithm.evaluate(rows, _params())
    diagnostics = result["diagnostics"]
    assert diagnostics["both_sessions_present"] is True
    assert diagnostics["training_scope"] == "co_trained_pool"
    # The published venue view is the same pooled fit, so divergence is exactly zero.
    assert diagnostics["pooled_view_divergence"] == 0.0
    assert diagnostics["pooled_view_within_tolerance"] is True
    for record in result["records"]:
        assert record["training_scope"] == "co_trained_pool"
        assert record["venue_view_probability"] == record["standby_probability"]
        assert abs(record["venue_view_probability"] - record["standby_probability"]) <= 0.001
        assert record["training_venues"] == [EAST, WEST]


def test_late_duplicates_are_deduplicated_in_diagnostics():
    rows = sample_rows()
    repeated = dict(rows[0])
    result = algorithm.evaluate([*rows, repeated, repeated], _params())
    late = result["diagnostics"]["late_data"]
    assert late["input_rows"] == len(rows) + 2
    assert late["kept_rows"] == len(rows)
    assert late["dropped_rows"] == 2


def test_single_venue_run_is_marked_single_scope():
    rows = [row for row in sample_rows() if row["venue"] == EAST]
    result = algorithm.evaluate(rows, _params())
    assert result["diagnostics"]["training_scope"] == "single_venue"
    assert result["diagnostics"]["training_venues"] == [EAST]
    assert all(record["training_venues"] == [EAST] for record in result["records"])


def test_reference_fit_is_diagnostic_only_and_flagged():
    rows = sample_rows()
    result = algorithm.evaluate(rows, _params())
    fitted = [r for r in result["records"] if r["venue_reference_probability"] is not None]
    assert fitted, "expected at least one per-venue reference fit on the two-venue fixture"
    for record in fitted:
        # Reference can drift; the published number still comes from the pooled model.
        assert isinstance(record["convergence_within_tolerance"], bool)
        assert record["convergence_gap"] >= 0.0
        assert record["standby_probability"] == record["venue_view_probability"]


def test_present_venues_helper_on_fixture():
    assert venues.present_venues(sample_rows()) == [EAST, WEST]
