"""Two-session board selection, standby call issuance and lineage readback."""
from src.database import pool
from src.domain import venues
from src.enums import BoardStatus, Verdict
from src.errors import Problem
from src.models import audit, market, reviews, runs


def _load_run(conn, run_id):
    run = runs.retrieve(conn, run_id)
    if run is None:
        raise Problem(404, "run_missing", "Run was not found.")
    return run


def _require_approved(conn, run_id):
    review = reviews.retrieve(conn, run_id)
    if review is None or review["verdict"] != Verdict.APPROVE:
        raise Problem(409, "release_not_approved", "Only an approved run can back a board version.")
    return review


def create_split(data, actor_id):
    with pool.connection() as conn:
        split = market.create_split(conn, data.code, data.label, actor_id)
        audit.record(conn, actor_id, "split.created", data.code, {"label": data.label})
    return split


def register_board(split_code, data, actor_id):
    with pool.connection() as conn:
        if market.get_split(conn, split_code) is None:
            raise Problem(404, "split_missing", "Market split was not found.")
        _require_approved(conn, data.run_id)
        existing = market.get_board_by_run(conn, split_code, data.run_id)
        if existing is not None:
            board = existing
        else:
            board = market.register_board(conn, split_code, data.run_id, data.scope)
            audit.record(conn, actor_id, "board.registered", split_code,
                         {"run_id": str(data.run_id), "scope": data.scope})
    return board


def list_boards(split_code):
    with pool.connection() as conn:
        if market.get_split(conn, split_code) is None:
            raise Problem(404, "split_missing", "Market split was not found.")
        return market.list_boards(conn, split_code)


def select_board(split_code, board_id, data, actor_id):
    """Pick exactly one approved version to drive calls; the other becomes superseded."""
    with pool.connection() as conn:
        if market.get_split(conn, split_code) is None:
            raise Problem(404, "split_missing", "Market split was not found.")
        board = market.get_board(conn, board_id)
        if board is None or board["split_code"] != split_code:
            raise Problem(404, "board_missing", "Board version was not found in this split.")
        _require_approved(conn, board["run_id"])
        updated = market.select_board(conn, split_code, board_id, actor_id, data.reason)
        if updated is None:
            raise Problem(404, "board_missing", "Board version was not found in this split.")
        audit.record(conn, actor_id, "board.selected", split_code,
                     {"board_id": str(board_id), "reason": data.reason})
    return updated


def _published_records(conn, board):
    run = _load_run(conn, board["run_id"])
    return run["report"]["artifact"]["records"], run["report"]["diagnostics"]


def issue_calls(split_code, data, actor_id):
    """Call the next standbys from the selected board; already-called stalls stay put."""
    with pool.connection() as conn:
        if market.get_split(conn, split_code) is None:
            raise Problem(404, "split_missing", "Market split was not found.")
        board = market.selected_board(conn, split_code)
        if board is None:
            raise Problem(409, "no_board_selected", "Select one approved board version before calling standbys.")
        records, diagnostics = _published_records(conn, board)
        retained = market.retained_positions(conn, split_code)
        threshold = diagnostics["notify_probability"]
        plan = venues.plan_calls(records, threshold, retained, data.limit)
        created = []
        for item in plan:
            saved = market.insert_call(conn, split_code, item, board["id"], data.round_no, actor_id)
            if saved is not None:
                created.append(saved)
        audit.record(conn, actor_id, "standby.called", split_code,
                     {"round_no": data.round_no, "new_calls": len(created), "board_id": str(board["id"])})
        return {
            "split_code": split_code, "round_no": data.round_no,
            "board_id": board["id"], "new_calls": created,
            "roster": market.list_calls(conn, split_code),
        }


def list_calls(split_code):
    with pool.connection() as conn:
        if market.get_split(conn, split_code) is None:
            raise Problem(404, "split_missing", "Market split was not found.")
        return market.list_calls(conn, split_code)


def readback(split_code):
    """Reconstruct the probabilities, training scope and selection reason as decided."""
    with pool.connection() as conn:
        split = market.get_split(conn, split_code)
        if split is None:
            raise Problem(404, "split_missing", "Market split was not found.")
        boards = market.list_boards(conn, split_code)
        selected = next((b for b in boards if b["status"] == BoardStatus.SELECTED.value), None)
        calls = market.list_calls(conn, split_code)
        position_by_stall = {call["stall_id"]: call for call in calls}
        stalls = []
        if selected is not None:
            records, _diagnostics = _published_records(conn, selected)
            for row in records:
                call = position_by_stall.get(row["id"])
                stalls.append({
                    "stall_id": row["id"],
                    "venue": row["venue"],
                    "position": call["position"] if call else None,
                    "call_status": call["status"] if call else None,
                    "standby_probability": row["standby_probability"],
                    "venue_view_probability": row["venue_view_probability"],
                    "training_scope": row["training_scope"],
                    "training_venues": row["training_venues"],
                    "convergence_within_tolerance": row["convergence_within_tolerance"],
                })
        return {
            "split": split,
            "selected_board": selected,
            "boards": boards,
            "stalls": stalls,
            "calls": [dict(call) for call in calls],
        }
