"""Persistence for market splits, approved board versions and standby call sheets."""
from uuid import uuid4

from src.enums import BoardStatus, CallStatus


SPLIT_COLUMNS = "code, label, created_at"
BOARD_COLUMNS = "id, split_code, run_id, scope, status, selection_reason, selected_at, created_at"
CALL_COLUMNS = ("id, split_code, stall_id, venue, position, call_round, status, "
                "standby_probability, training_scope, board_version_id, called_by, created_at")


def create_split(conn, code, label, actor_id):
    inserted = conn.execute(
        f"""INSERT INTO market_splits(code,label,created_by) VALUES (%s,%s,%s)
        ON CONFLICT (code) DO NOTHING RETURNING {SPLIT_COLUMNS}""",
        (code, label, actor_id),
    ).fetchone()
    return inserted if inserted is not None else get_split(conn, code)


def get_split(conn, code):
    return conn.execute(
        f"SELECT {SPLIT_COLUMNS} FROM market_splits WHERE code=%s", (code,)
    ).fetchone()


def register_board(conn, split_code, run_id, scope):
    """Register an approved run as a candidate board version (no-op if already registered)."""
    inserted = conn.execute(
        f"""INSERT INTO board_versions(id,split_code,run_id,scope) VALUES (%s,%s,%s,%s)
        ON CONFLICT (split_code,run_id) DO NOTHING RETURNING {BOARD_COLUMNS}""",
        (uuid4(), split_code, run_id, scope),
    ).fetchone()
    return inserted if inserted is not None else get_board_by_run(conn, split_code, run_id)


def get_board(conn, board_id, lock=False):
    statement = f"SELECT {BOARD_COLUMNS} FROM board_versions WHERE id=%s"
    if lock:
        statement += " FOR UPDATE"
    return conn.execute(statement, (board_id,)).fetchone()


def get_board_by_run(conn, split_code, run_id):
    return conn.execute(
        f"SELECT {BOARD_COLUMNS} FROM board_versions WHERE split_code=%s AND run_id=%s",
        (split_code, run_id),
    ).fetchone()


def list_boards(conn, split_code):
    return conn.execute(
        f"SELECT {BOARD_COLUMNS} FROM board_versions WHERE split_code=%s ORDER BY created_at, id",
        (split_code,),
    ).fetchall()


def selected_board(conn, split_code):
    return conn.execute(
        f"SELECT {BOARD_COLUMNS} FROM board_versions WHERE split_code=%s AND status=%s",
        (split_code, BoardStatus.SELECTED.value),
    ).fetchone()


def select_board(conn, split_code, board_id, actor_id, reason):
    """Make exactly one version the call source, superseding any prior selection.

    A transaction-scoped advisory keyed on the split serializes concurrent
    selections so the partial unique index never observes two selected rows.
    """
    conn.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))", (split_code,))
    board = get_board(conn, board_id, lock=True)
    if board is None or board["split_code"] != split_code:
        return None
    conn.execute(
        """UPDATE board_versions SET status=%s, selection_reason=NULL, selected_by=NULL, selected_at=NULL
        WHERE split_code=%s AND status=%s""",
        (BoardStatus.SUPERSEDED.value, split_code, BoardStatus.SELECTED.value),
    )
    return conn.execute(
        """UPDATE board_versions SET status=%s, selection_reason=%s, selected_by=%s, selected_at=now()
        WHERE id=%s RETURNING *""",
        (BoardStatus.SELECTED.value, reason, actor_id, board_id),
    ).fetchone()


def retained_positions(conn, split_code):
    rows = conn.execute(
        "SELECT stall_id, position FROM standby_calls WHERE split_code=%s ORDER BY position",
        (split_code,),
    ).fetchall()
    return {row["stall_id"]: row["position"] for row in rows}


def list_calls(conn, split_code):
    return conn.execute(
        f"SELECT {CALL_COLUMNS} FROM standby_calls WHERE split_code=%s ORDER BY position",
        (split_code,),
    ).fetchall()


def insert_call(conn, split_code, item, board_version_id, round_no, actor_id):
    return conn.execute(
        f"""INSERT INTO standby_calls(id,split_code,stall_id,venue,position,call_round,status,
        board_version_id,standby_probability,training_scope,called_by)
        VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
        ON CONFLICT (split_code,stall_id) DO NOTHING RETURNING {CALL_COLUMNS}""",
        (uuid4(), split_code, item["id"], item["venue"], item["position"], round_no,
         CallStatus.CALLED.value, board_version_id, item["standby_probability"],
         item["training_scope"], actor_id),
    ).fetchone()
