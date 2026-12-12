#!/usr/bin/env python3
"""Record tier1-aroon-oos promotion from quant-engine OOS validation."""
from __future__ import annotations

from ck_sim.promotion import record_promotion


def main() -> None:
    entry = record_promotion(
        combo_id="tier1-aroon-oos",
        lane_id="trend",
        run_id="quant-engine-oos",
        audit_report_path=(
            "quant-engine/data/cache/combo_research/validation/candidates_validation.json"
        ),
        account_id="trend_main",
        promoted_by="quant-oos-trust",
        note="OOS Sharpe 0.728; ck-validate re-run skipped per 2026-06-14 decision",
    )
    print(entry)


if __name__ == "__main__":
    main()
