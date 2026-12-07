from src.domain import venues


def _record(stall, venue, probability, queue="call_standby", scope="co_trained_pool"):
    return {
        "id": stall, "venue": venue, "standby_probability": probability,
        "queue": queue, "training_scope": scope,
    }


def test_plan_orders_by_probability_and_continues_position():
    records = [
        _record("s1", "east", 0.6),
        _record("s2", "west", 0.9),
        _record("s3", "east", 0.75),
    ]
    plan = venues.plan_calls(records, threshold=0.5, retained={})
    assert [item["id"] for item in plan] == ["s2", "s3", "s1"]
    assert [item["position"] for item in plan] == [1, 2, 3]


def test_retained_stalls_keep_position_and_are_not_reissued():
    records = [_record("s1", "east", 0.9), _record("s2", "west", 0.6)]
    plan = venues.plan_calls(records, threshold=0.5, retained={"s1": 1})
    assert [item["id"] for item in plan] == ["s2"]
    # New calls continue after the retained slot instead of restarting at one.
    assert plan[0]["position"] == 2
    assert plan[0]["status"] == "called"


def test_plan_respects_limit_and_skips_non_callable_queues():
    records = [
        _record("s1", "east", 0.9),
        _record("s2", "west", 0.8, queue="confirm_with_vendor"),
        _record("s3", "east", 0.7),
    ]
    plan = venues.plan_calls(records, threshold=0.5, retained={}, limit=1)
    assert [item["id"] for item in plan] == ["s1"]


def test_borderline_stall_is_not_auto_called():
    records = [_record("s1", "east", 0.51, queue="confirm_with_vendor")]
    assert venues.plan_calls(records, threshold=0.5, retained={}) == []


def test_plan_rejects_non_positive_limit():
    import pytest

    with pytest.raises(ValueError):
        venues.plan_calls([], 0.5, {}, limit=0)
