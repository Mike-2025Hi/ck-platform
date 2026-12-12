"""Combinatorial grid seeding for factor combos."""
from __future__ import annotations

import uuid
from itertools import combinations

from ck_research.kb import make_factors_key


def _factors_tuple(strategy_id: str, factors: list[str]) -> tuple[str, str]:
    return (strategy_id, make_factors_key(factors))


def grid_seed_combos(
    strategy_id: str,
    factor_pool: list[str],
    *,
    min_factors: int = 2,
    max_factors: int = 3,
    max_combos: int | None = None,
    pinned_combos: list[dict] | None = None,
    exploratory_scoring_mode: str = "raw",
) -> list[dict]:
    combos: list[dict] = []
    seen: set[tuple[str, str]] = set()

    for pinned in pinned_combos or []:
        factors = list(pinned.get("factors", []))
        key = _factors_tuple(strategy_id, factors)
        if key in seen:
            continue
        seen.add(key)
        combos.append({
            "combo_id": pinned.get("combo_id", str(uuid.uuid4())),
            "strategy_id": strategy_id,
            "factors": factors,
            "source": pinned.get("source", "pinned"),
            "scoring_mode": pinned.get("scoring_mode", "percentile"),
        })

    if len(factor_pool) >= min_factors:
        upper = min(max_factors, len(factor_pool))
        for k in range(min_factors, upper + 1):
            for picked in combinations(sorted(factor_pool), k):
                key = _factors_tuple(strategy_id, list(picked))
                if key in seen:
                    continue
                seen.add(key)
                combos.append({
                    "combo_id": str(uuid.uuid4()),
                    "strategy_id": strategy_id,
                    "factors": list(picked),
                    "source": "grid",
                    "scoring_mode": exploratory_scoring_mode,
                })

    if max_combos is not None and max_combos > 0:
        combos = combos[:max_combos]
    return combos
