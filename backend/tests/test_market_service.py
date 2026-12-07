"""Service orchestration tests with an in-memory stand-in for psycopg connections.

These cover the two-session selection / call / readback flow without requiring a
live PostgreSQL. SQL strings are still asserted so the model layer and migration
stay aligned; the real database behaviour (partial unique index, advisory lock)
is exercised by the Compose workflow.
"""

import types
from datetime import datetime, timezone
from uuid import uuid4

import pytest

from src.enums import BoardStatus, RunState, Verdict
from src.errors import Problem
from src.services import market as market_service


def _now():
    return datetime.now(timezone.utc)
from src.errors import Problem


class FakeResult:
    def __init__(self, rows):
        self._rows = rows

    def fetchone(self):
        return self._rows[0] if self._rows else None

    def fetchall(self):
        return self._rows


class FakeConn:
    """Executes the small set of SQL verbs the market service relies on."""

    def __init__(self, state):
        self.state = state

    def execute(self, sql, args=()):
        state = self.state
        compact = " ".join(sql.split())
        if compact.startswith("SELECT") and "market_splits WHERE code" in compact:
            return FakeResult([s for s in state["splits"] if s["code"] == args[0]])
        if compact.startswith("INSERT INTO market_splits"):
            code, label, actor = args
            if any(s["code"] == code for s in state["splits"]):
                return FakeResult([])
            row = {"code": code, "label": label, "created_at": _now()}
            state["splits"].append(row)
            return FakeResult([row])
        if "FROM board_versions WHERE split_code=%s AND run_id=%s" in compact:
            return FakeResult([b for b in state["boards"]
                               if b["split_code"] == args[0] and b["run_id"] == args[1]])
        if "FROM board_versions WHERE id=%s" in compact:
            return FakeResult([b for b in state["boards"] if b["id"] == args[0]])
        if "FROM board_versions WHERE split_code=%s ORDER BY" in compact:
            return FakeResult([b for b in state["boards"] if b["split_code"] == args[0]])
        if "FROM board_versions WHERE split_code=%s AND status=%s" in compact:
            return FakeResult([b for b in state["boards"]
                               if b["split_code"] == args[0] and b["status"] == args[1]])
        if compact.startswith("INSERT INTO board_versions"):
            _id, split_code, run_id, scope = args
            if any(b["split_code"] == split_code and b["run_id"] == run_id for b in state["boards"]):
                return FakeResult([])
            board = {"id": _id, "split_code": split_code, "run_id": run_id, "scope": scope,
                     "status": BoardStatus.CANDIDATE.value, "selection_reason": None,
                     "selected_at": None, "created_at": _now()}
            state["boards"].append(board)
            return FakeResult([board])
        if compact.startswith("SELECT pg_advisory_xact_lock"):
            return FakeResult([])
        if compact.startswith("UPDATE board_versions SET status=%s, selection_reason=NULL"):
            for board in state["boards"]:
                if board["split_code"] == args[1] and board["status"] == args[2]:
                    board["status"] = BoardStatus.SUPERSEDED.value
            return FakeResult([])
        if compact.startswith("UPDATE board_versions SET status=%s, selection_reason=%s"):
            board = next(b for b in state["boards"] if b["id"] == args[3])
            board.update(status=args[0], selection_reason=args[1], selected_by=args[2], selected_at=_now())
            return FakeResult([board])
        if "FROM reviews r" in compact:
            return FakeResult([r for r in state["reviews"] if r["run_id"] == args[0]])
        if "FROM runs WHERE id=%s" in compact:
            return FakeResult([r for r in state["runs"] if r["id"] == args[0]])
        if "FROM standby_calls WHERE split_code=%s ORDER BY position" in compact:
            return FakeResult([c for c in state["calls"] if c["split_code"] == args[0]])
        if "stall_id, position FROM standby_calls" in compact:
            return FakeResult([{"stall_id": c["stall_id"], "position": c["position"]}
                               for c in state["calls"] if c["split_code"] == args[0]])
        if compact.startswith("INSERT INTO standby_calls"):
            stall = args[2]
            if any(c["split_code"] == args[1] and c["stall_id"] == stall for c in state["calls"]):
                return FakeResult([])
            call = {"id": args[0], "split_code": args[1], "stall_id": stall, "venue": args[3],
                    "position": args[4], "call_round": args[5], "status": args[6],
                    "standby_probability": args[8], "training_scope": args[9],
                    "board_version_id": args[7], "called_by": args[10], "created_at": _now()}
            state["calls"].append(call)
            return FakeResult([call])
        if compact.startswith("INSERT INTO audit_events"):
            state["audit"].append(args)
            return FakeResult([])
        raise AssertionError(f"Unhandled SQL: {compact}")


class FakePool:
    def __init__(self, state):
        self.state = state

    def connection(self):
        outer = self

        class _Ctx:
            def __enter__(self_inner):
                return FakeConn(outer.state)

            def __exit__(self_inner, *exc):
                return False

        return _Ctx()


def _record(stall, venue, probability, queue="call_standby", scope="co_trained_pool"):
    return {"id": stall, "venue": venue, "standby_probability": probability,
            "venue_view_probability": probability, "queue": queue,
            "training_scope": scope, "training_venues": ["east", "west"],
            "convergence_within_tolerance": True}


@pytest.fixture
def patched(monkeypatch):
    run_id = uuid4()
    second_run_id = uuid4()

    def _run(rid):
        return {"id": rid, "state": RunState.SUCCEEDED,
                "report": {"artifact": {"records": [
                    _record("w-1", "west", 0.91), _record("e-1", "east", 0.80),
                    _record("e-2", "east", 0.62),
                    _record("b-1", "east", 0.51, queue="confirm_with_vendor")]},
                    "diagnostics": {"notify_probability": 0.5}}}

    state = {
        "splits": [{"code": "sat-am", "label": "Saturday morning", "created_at": _now()}],
        "boards": [], "calls": [], "audit": [],
        "runs": [_run(run_id), _run(second_run_id)],
        "reviews": [{"run_id": run_id, "verdict": Verdict.APPROVE},
                    {"run_id": second_run_id, "verdict": Verdict.APPROVE}],
    }
    monkeypatch.setattr(market_service, "pool", FakePool(state))
    return types.SimpleNamespace(state=state, run_id=run_id, second_run_id=second_run_id)


def _board_input(run_id, scope):
    return types.SimpleNamespace(run_id=run_id, scope=scope)


def test_register_then_select_one_board(patched):
    board = market_service.register_board(
        "sat-am", _board_input(patched.run_id, "co_trained_pool"), actor_id=uuid4())
    assert board["status"] == BoardStatus.CANDIDATE.value
    reason = types.SimpleNamespace(reason="west network down; east roster must drive today's calls")
    selected = market_service.select_board("sat-am", board["id"], reason, uuid4())
    assert selected["status"] == BoardStatus.SELECTED.value
    assert selected["selection_reason"] == reason.reason


def test_register_requires_approval(patched, monkeypatch):
    patched.state["reviews"].clear()
    with pytest.raises(Problem) as exc:
        market_service.register_board("sat-am", _board_input(patched.run_id, "east_only"), uuid4())
    assert exc.value.status == 409


def test_selecting_second_board_supersedes_first(patched):
    first = market_service.register_board("sat-am", _board_input(patched.run_id, "east_only"), uuid4())
    market_service.select_board("sat-am", first["id"], types.SimpleNamespace(reason="east morning edition"), uuid4())
    second = market_service.register_board("sat-am", _board_input(patched.second_run_id, "co_trained_pool"), uuid4())
    market_service.select_board("sat-am", second["id"],
                                types.SimpleNamespace(reason="both sessions reconciled overnight"), uuid4())
    statuses = {b["id"]: b["status"] for b in patched.state["boards"]}
    assert statuses[first["id"]] == BoardStatus.SUPERSEDED.value
    assert statuses[second["id"]] == BoardStatus.SELECTED.value
    assert sum(1 for b in patched.state["boards"] if b["status"] == BoardStatus.SELECTED.value) == 1


def test_calls_retain_positions_across_rounds(patched):
    board = market_service.register_board("sat-am", _board_input(patched.run_id, "co_trained_pool"), uuid4())
    market_service.select_board("sat-am", board["id"], types.SimpleNamespace(reason="selected"), uuid4())
    first = market_service.issue_calls("sat-am", types.SimpleNamespace(round_no=1, limit=2), uuid4())
    positions = {c["stall_id"]: c["position"] for c in first["new_calls"]}
    assert list(positions) == ["w-1", "e-1"]  # probability order, borderline b-1 excluded
    assert positions == {"w-1": 1, "e-1": 2}
    second = market_service.issue_calls("sat-am", types.SimpleNamespace(round_no=2, limit=5), uuid4())
    new = {c["stall_id"]: c["position"] for c in second["new_calls"]}
    assert new == {"e-2": 3}  # continues after retained slots, never reissues w-1/e-1
    roster = {c["stall_id"]: c["position"] for c in second["roster"]}
    assert roster == {"w-1": 1, "e-1": 2, "e-2": 3}


def test_calls_require_a_selected_board(patched):
    market_service.register_board("sat-am", _board_input(patched.run_id, "east_only"), uuid4())
    with pytest.raises(Problem) as exc:
        market_service.issue_calls("sat-am", types.SimpleNamespace(round_no=1, limit=None), uuid4())
    assert exc.value.code == "no_board_selected"


def test_readback_reconstructs_probability_scope_and_reason(patched):
    board = market_service.register_board("sat-am", _board_input(patched.run_id, "co_trained_pool"), uuid4())
    reason = "hold the same stall per two-session track record"
    market_service.select_board("sat-am", board["id"], types.SimpleNamespace(reason=reason), uuid4())
    market_service.issue_calls("sat-am", types.SimpleNamespace(round_no=1, limit=1), uuid4())
    view = market_service.readback("sat-am")
    # The HTTP response_model must accept the full payload, including call foreign keys.
    from src.schemas.market import Readback
    validated = Readback.model_validate(view)
    assert validated.selected_board.selection_reason == reason
    by_stall = {s.stall_id: s for s in validated.stalls}
    assert by_stall["w-1"].position == 1
    assert by_stall["w-1"].training_scope == "co_trained_pool"
    assert by_stall["w-1"].training_venues == ["east", "west"]
    assert by_stall["w-1"].standby_probability == by_stall["w-1"].venue_view_probability
    assert by_stall["b-1"].position is None and by_stall["b-1"].call_status is None
    assert validated.calls[0].board_version_id == board["id"]


def test_split_missing_returns_404(patched):
    with pytest.raises(Problem) as exc:
        market_service.list_boards("nope")
    assert exc.value.status == 404
