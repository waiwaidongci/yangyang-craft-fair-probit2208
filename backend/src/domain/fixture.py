"""Sample observations for the documented workflow.

Two sessions are represented in the single sample batch so the co-training,
convergence and call-planning paths are all exercised by the demo. Each stall's
raw ledger row keeps its owning venue; rows stay unique per venue/round/attempt.
"""
import numpy as np

from src.domain.contract import EAST, WEST


def observation(i, rng):
    age = rng.uniform(0, 29)
    occupancy = rng.uniform(0.1, 1)
    unloading = rng.uniform(15, 90)
    latent = (age - 13) / 5 + (0.6 - occupancy) * 4 + (unloading - 50) / 25
    required = int(latent + rng.normal(0, 0.7) > 0)
    observed = int(not (i % 6 == 0 or i % 11 == 0))
    return {"confirmation_age_days": age, "past_occupancy": occupancy, "unload_minutes": unloading,
            "needs_standby": required if observed else 0, "observed": observed}


def sample_rows():
    rng = np.random.default_rng(760)
    rows = []
    for i in range(180):
        fields = observation(i, rng)
        values = {key: value.item() if isinstance(value, np.generic) else value for key, value in fields.items()}
        venue = EAST if i % 2 == 0 else WEST
        rows.append({
            "id": f"{venue}-{i + 1:03d}",
            "venue": venue,
            "round_no": 1,
            "attempt_no": 1,
            **values,
        })
    return rows
