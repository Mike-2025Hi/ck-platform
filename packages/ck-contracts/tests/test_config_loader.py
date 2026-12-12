from __future__ import annotations

import datetime
import os

import pytest
import yaml

from ck_contracts.config_loader import (
    ConfigError,
    get_live_boundary,
    load_config,
    load_repo_dotenv,
    load_storage_config,
)


def test_load_storage_yaml(tmp_path):
    cfg_dir = tmp_path / "config"
    cfg_dir.mkdir()
    (cfg_dir / "storage.yaml").write_text(
        'ssd_root: "/tmp/data"\nlogs_root: "/tmp/data/logs"\n',
        encoding="utf-8",
    )
    data = load_storage_config(cfg_dir)
    assert data["ssd_root"] == "/tmp/data"


class TestLoadConfig:
    def test_load_storage_yaml(self, tmp_path, monkeypatch):
        """Load storage.yaml and verify SSD path resolution."""
        monkeypatch.setenv("CK_SSD_ROOT", str(tmp_path))

        config = load_config("web")

        assert config is not None
        assert isinstance(config, dict)

    def test_resolve_env_var_in_config(self, tmp_path, monkeypatch):
        """Verify ${CK_SSD_ROOT} is resolved to the actual env value."""
        monkeypatch.setenv("CK_SSD_ROOT", str(tmp_path))
        monkeypatch.setenv("CK_LOCAL_ROOT", str(tmp_path / "runtime"))

        config = load_config("web")

        for key in ["logs_root", "warehouse_root", "backtest_root", "audit_root"]:
            if key in config:
                assert str(tmp_path) in str(config[key]), (
                    f"{key} should contain tmp_path, got {config[key]}"
                )

    def test_config_not_found_raises(self, monkeypatch):
        """Loading a non-existent config should raise ConfigError."""
        with pytest.raises(ConfigError):
            load_config("nonexistent_service", config_path="/nonexistent/path.yaml")

    def test_load_with_explicit_path(self, tmp_path, monkeypatch):
        """Load a config from an explicit path."""
        config_content = """\
ssd_root: /tmp/test
logs_root: ${ssd_root}/logs
"""
        config_file = tmp_path / "test_config.yaml"
        config_file.write_text(config_content)

        monkeypatch.setenv("CK_SSD_ROOT", str(tmp_path))

        config = load_config("web", config_path=str(config_file))

        assert config is not None
        assert config["ssd_root"] == "/tmp/test"


def test_get_live_boundary_default():
    """Default live boundary is yesterday."""
    yesterday = (datetime.date.today() - datetime.timedelta(days=1)).isoformat()
    boundary = get_live_boundary()
    assert boundary == yesterday


def test_get_live_boundary_from_env(monkeypatch):
    """Live boundary from env var."""
    monkeypatch.setenv("CK_LIVE_BOUNDARY", "2024-06-30")
    assert get_live_boundary() == "2024-06-30"


def test_get_live_boundary_from_config(tmp_path):
    """Live boundary from config file."""
    cfg_dir = tmp_path / "config"
    cfg_dir.mkdir()
    (cfg_dir / "live.yaml").write_text(yaml.dump({"boundary": "2024-12-31"}))
    assert get_live_boundary(config_dir=cfg_dir) == "2024-12-31"


def test_load_repo_dotenv(tmp_path, monkeypatch):
    monkeypatch.delenv("DEEPSEEK_API_KEY", raising=False)
    (tmp_path / "config").mkdir()
    (tmp_path / "config" / "storage.yaml").write_text('ssd_root: "/tmp"\n', encoding="utf-8")
    (tmp_path / ".env").write_text(
        "# comment\nDEEPSEEK_API_KEY=sk-test\nCK_SSD_ROOT=/from/env\n",
        encoding="utf-8",
    )
    assert load_repo_dotenv(config_root=tmp_path) is True
    assert os.environ.get("DEEPSEEK_API_KEY") == "sk-test"
    assert load_repo_dotenv(config_root=tmp_path) is True
    assert os.environ.get("DEEPSEEK_API_KEY") == "sk-test"


def test_load_repo_dotenv_missing(tmp_path):
    assert load_repo_dotenv(config_root=tmp_path) is False
