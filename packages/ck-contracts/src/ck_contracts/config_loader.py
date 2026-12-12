from __future__ import annotations

import datetime
import os
import re
from pathlib import Path
from typing import Any

import yaml


class ConfigError(Exception):
    pass


_VAR_PATTERN = re.compile(r"\$\{([^}]+)\}")

# Per-service allow-list for load_config (relative to config/).
_SERVICE_ALLOWED: dict[str, list[str]] = {
    "web": ["storage.yaml", "web/server.yaml"],
    "data": ["storage.yaml", "data/cleaner.yaml", "data/ingest.yaml", "data/backfill.yaml"],
    "market": ["storage.yaml", "market/feed.yaml"],
    "validate": ["storage.yaml", "validate/defaults.yaml"],
    "research": ["storage.yaml", "research/defaults.yaml"],
    "sim": ["storage.yaml", "sim/defaults.yaml"],
    "logd": ["storage.yaml", "logd/quota.yaml"],
}

_DEFAULT_CONFIG_ROOT = Path(__file__).resolve().parent.parent.parent.parent.parent / "config"


def _resolve_env_refs(value: Any, env: dict[str, str]) -> Any:
    """Replace ``${VAR}`` patterns in *value* with environment values."""
    if not isinstance(value, str):
        return value

    def _replacer(match: re.Match[str]) -> str:
        var_name = match.group(1)
        return env.get(var_name, os.environ.get(var_name, match.group(0)))

    result = _VAR_PATTERN.sub(_replacer, value)
    if _VAR_PATTERN.search(result):
        return _resolve_env_refs(result, env)
    return result


def _resolve_value(value: Any, env: dict[str, str]) -> Any:
    """Recursively resolve env refs in strings, dicts, and lists."""
    if isinstance(value, str):
        return _resolve_env_refs(value, env)
    if isinstance(value, dict):
        return {k: _resolve_value(v, env) for k, v in value.items()}
    if isinstance(value, list):
        return [_resolve_value(item, env) for item in value]
    return value


def _build_resolve_env(raw: dict[str, Any]) -> dict[str, str]:
    env = dict(os.environ)
    if "CK_SSD_ROOT" in env:
        env["ssd_root"] = env["CK_SSD_ROOT"]
    elif "ssd_root" in raw:
        env.setdefault("ssd_root", str(raw["ssd_root"]))
    return env


def load_yaml(path: Path) -> dict[str, Any]:
    if not path.exists():
        raise ConfigError(f"Config not found: {path}")
    with path.open(encoding="utf-8") as f:
        data = yaml.safe_load(f) or {}
    if not isinstance(data, dict):
        raise ConfigError(f"Expected mapping in {path}")
    return data


def load_yaml_resolved(path: Path) -> dict[str, Any]:
    """Load a YAML file and resolve ``${VAR}`` references against the environment."""
    raw = load_yaml(path)
    return _resolve_value(raw, _build_resolve_env(raw))


def load_config(service: str, config_path: str | None = None) -> dict[str, Any]:
    """Load and resolve a YAML configuration file with per-service access control."""
    if config_path is not None:
        path = Path(config_path)
    else:
        allowed = _SERVICE_ALLOWED.get(service, [])
        if not allowed:
            raise ConfigError(f"Service '{service}' has no allowed config files")
        path = _DEFAULT_CONFIG_ROOT / allowed[0]

    if not path.exists():
        raise ConfigError(f"Config file not found: {path}")

    raw = load_yaml(path)
    return _resolve_value(raw, _build_resolve_env(raw))


def load_storage_config(config_root: Path) -> dict[str, Any]:
    return load_yaml_resolved(config_root / "storage.yaml")


def load_service_config(service: str, config_root: Path, *, lane_id: str | None = None) -> dict[str, Any]:
    """Load only configs allowed for a service (layer isolation)."""
    allowed: dict[str, list[Path]] = {
        "web": [config_root / "web" / "server.yaml", config_root / "storage.yaml"],
        "logd": [config_root / "logd" / "quota.yaml", config_root / "storage.yaml"],
        "data": [config_root / "data", config_root / "storage.yaml"],
        "research": [config_root / "research", config_root / "storage.yaml"],
        "sim": [config_root / "sim", config_root / "storage.yaml"],
        "validate": [config_root / "validate", config_root / "storage.yaml"],
        "market": [config_root / "market", config_root / "storage.yaml"],
    }
    if service not in allowed:
        raise ConfigError(f"Unknown service: {service}")

    merged: dict[str, Any] = {}
    for entry in allowed[service]:
        if entry.is_dir():
            for yaml_file in sorted(entry.rglob("*.yaml")):
                if lane_id and lane_id not in str(yaml_file):
                    continue
                key = str(yaml_file.relative_to(config_root))
                merged[key] = load_yaml(yaml_file)
        else:
            if entry.exists():
                loader = load_yaml_resolved if entry.name == "storage.yaml" else load_yaml
                merged[str(entry.relative_to(config_root))] = loader(entry)
    return merged


def get_live_boundary(config_dir: Path | None = None) -> str:
    """Return the live boundary date from environment, config, or default (yesterday)."""
    boundary = os.environ.get("CK_LIVE_BOUNDARY")
    if boundary:
        return boundary

    if config_dir:
        cfg_path = config_dir / "live.yaml"
        if cfg_path.exists():
            cfg = load_config("live", config_path=str(cfg_path))
            if cfg and "boundary" in cfg:
                return str(cfg["boundary"])

    return (datetime.date.today() - datetime.timedelta(days=1)).isoformat()


def repo_root(config_root: Path | None = None) -> Path:
    """Monorepo root (directory containing config/storage.yaml)."""
    if config_root is not None:
        return config_root
    return _DEFAULT_CONFIG_ROOT.parent


def load_repo_dotenv(
    *,
    config_root: Path | None = None,
    override: bool = False,
) -> bool:
    """Load repo-root ``.env`` into ``os.environ`` when present."""
    path = repo_root(config_root) / ".env"
    if not path.is_file():
        return False
    for raw_line in path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("export "):
            line = line[7:].strip()
        if "=" not in line:
            continue
        key, _, value = line.partition("=")
        key = key.strip()
        value = value.strip()
        if not key:
            continue
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
            value = value[1:-1]
        if not override and key in os.environ:
            continue
        os.environ[key] = value
    return True
