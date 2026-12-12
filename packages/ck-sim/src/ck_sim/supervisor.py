"""Sim supervisor — reads config/sim/accounts/*.yaml."""
from __future__ import annotations

from pathlib import Path

from ck_contracts.config_loader import load_yaml
from ck_contracts.logging import setup_service_logging
from loguru import logger

from ck_sim.engine import SimEngine


def _project_root() -> Path:
    for parent in Path(__file__).resolve().parents:
        if (parent / "config" / "storage.yaml").exists():
            return parent
    return Path.cwd()


def list_accounts() -> list[str]:
    accounts_dir = _project_root() / "config" / "sim" / "accounts"
    if not accounts_dir.exists():
        return []
    return sorted(p.stem for p in accounts_dir.glob("*.yaml"))


def run_supervisor() -> int:
    setup_service_logging("sim")
    accounts = list_accounts()
    if not accounts:
        logger.error("no sim accounts configured")
        return 1
    weights_path = _project_root() / "config" / "sim" / "supervisor.yaml"
    weights = load_yaml(weights_path).get("accounts", {}) if weights_path.exists() else {}
    rc = 0
    for account_id in accounts:
        engine = SimEngine.from_account(account_id)
        weight = float(weights.get(account_id, 1.0))
        base_capital = float(engine.config.get("initial_capital", 100_000))
        engine.config["initial_capital"] = base_capital * weight
        code = engine.run_once()
        rc = rc or code
    return rc
