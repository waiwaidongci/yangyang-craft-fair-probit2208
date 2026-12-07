"""Two-session co-training, late-data deduplication and standby call planning.

The raw stall ledgers stay in their own venue batches. When both sessions are
present, every published probability comes from the single pooled fit, so the
per-venue view can never drift from the merged sample by construction. Venue-only
fits are computed only as a diagnostic (see :mod:`src.domain.algorithm`).
"""

from src.domain.contract import EAST, PRIMARY_OUTPUT, VENUES, WEST


PRIMARY_OUTPUT_ALIAS = PRIMARY_OUTPUT


def venue_key(row):
    return row["venue"]


def present_venues(rows):
    """Venues that actually occur, in the canonical east/west order."""
    seen = {venue_key(row) for row in rows}
    return [venue for venue in VENUES if venue in seen]


def training_venues(rows):
    """Venues contributing labelled history (completed stalls) to the coefficients."""
    seen = {venue_key(row) for row in rows if row["observed"]}
    return [venue for venue in VENUES if venue in seen]


def dedupe_late_rows(rows):
    """Apply the round-scoped late-data rules.

    * Exact duplicate rows (same logical stall, round and attempt) are counted
      once, so a retried delivery is never double counted.
    * For the same venue / stall / round, only the highest ``attempt_no`` stays;
      late data is bound to the round it arrived in and never back-fills older rounds.
    """
    best = {}
    duplicates = 0
    for row in rows:
        key = (venue_key(row), row["id"], row["round_no"])
        current = best.get(key)
        if current is None:
            best[key] = row
            continue
        if current["attempt_no"] == row["attempt_no"]:
            # Same attempt delivered again: drop the repeated copy verbatim.
            duplicates += 1
            continue
        if row["attempt_no"] > current["attempt_no"]:
            best[key] = row
        # A retried delivery replaces or is ignored; either way it is one logical row.
        duplicates += 1
    deduped = sorted(best.values(), key=lambda row: (venue_key(row), row["round_no"], row["id"]))
    return deduped, {"input_rows": len(rows), "kept_rows": len(deduped), "dropped_rows": duplicates}


def call_candidates(records, threshold):
    """Stalls that should get a standby call, strongest first.

    Borderline stalls remain in the human review queue and are not auto-called.
    """
    callable_rows = [
        row for row in records
        if row["queue"] == "call_standby" and row[PRIMARY_OUTPUT_ALIAS] >= threshold
    ]
    return sorted(callable_rows, key=lambda row: (-row[PRIMARY_OUTPUT_ALIAS], row["id"]))


def plan_calls(records, threshold, retained, limit=None):
    """Build the next call sheet while keeping already-called stalls in place.

    ``retained`` maps stall id to the position it already holds. Those stalls keep
    their position across rounds and are never re-issued. New stalls take the next
    positions after the maximum retained one, ordered by probability.
    """
    if limit is not None and limit < 1:
        raise ValueError("Call limit must be positive.")
    retained_positions = {stall: int(position) for stall, position in retained.items()}
    next_position = (max(retained_positions.values()) + 1) if retained_positions else 1
    plan = []
    for row in call_candidates(records, threshold):
        stall = row["id"]
        if stall in retained_positions:
            continue
        if limit is not None and len(plan) >= limit:
            break
        plan.append({
            "id": stall,
            "venue": row["venue"],
            "position": next_position,
            PRIMARY_OUTPUT_ALIAS: row[PRIMARY_OUTPUT_ALIAS],
            "training_scope": row["training_scope"],
            "status": "called",
        })
        next_position += 1
    return plan
