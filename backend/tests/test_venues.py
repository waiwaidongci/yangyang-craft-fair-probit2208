from src.domain import venues
from src.domain.contract import EAST, WEST


def _row(stall, venue=EAST, round_no=1, attempt_no=1):
    return {"id": stall, "venue": venue, "round_no": round_no, "attempt_no": attempt_no}


def test_exact_retry_is_counted_once():
    rows = [_row("a"), _row("a"), _row("b", WEST)]
    deduped, stats = venues.dedupe_late_rows(rows)
    assert stats == {"input_rows": 3, "kept_rows": 2, "dropped_rows": 1}
    assert {(r["venue"], r["id"]) for r in deduped} == {(EAST, "a"), (WEST, "b")}


def test_retry_keeps_highest_attempt_only():
    rows = [
        _row("a", attempt_no=1),
        _row("a", attempt_no=2),
        _row("a", attempt_no=3),
    ]
    deduped, stats = venues.dedupe_late_rows(rows)
    assert len(deduped) == 1
    assert deduped[0]["attempt_no"] == 3
    assert stats["dropped_rows"] == 2


def test_rounds_are_scoped_independently():
    rows = [_row("a", round_no=1, attempt_no=1), _row("a", round_no=2, attempt_no=1)]
    deduped, stats = venues.dedupe_late_rows(rows)
    # Late data stays in its own round; an older round is never overwritten.
    assert len(deduped) == 2
    assert stats["dropped_rows"] == 0


def test_present_and_training_venues():
    rows = [
        {"id": "1", "venue": EAST, "observed": 1},
        {"id": "2", "venue": EAST, "observed": 0},
        {"id": "3", "venue": WEST, "observed": 1},
    ]
    assert venues.present_venues(rows) == [EAST, WEST]
    assert venues.training_venues(rows) == [EAST, WEST]


def test_training_venues_ignore_pending_only_sessions():
    rows = [
        {"id": "1", "venue": EAST, "observed": 1},
        {"id": "2", "venue": WEST, "observed": 0},
    ]
    assert venues.training_venues(rows) == [EAST]
