from unittest.mock import patch

from click.testing import CliRunner

from ck_data.sources.registry import REGISTRY, get_source, list_sources
from ck_data.sources import baostock as _baostock  # noqa: F401


def test_registry_contains_baostock():
    assert "baostock" in REGISTRY
    src = get_source("baostock")
    assert src.name == "baostock"
    assert "daily" in src.supported_domains
    src.close()


def test_list_sources_includes_baostock():
    rows = list_sources()
    names = [row["name"] for row in rows]
    assert "baostock" in names


def test_source_list_cli():
    from ck_data.__main__ import main

    runner = CliRunner()
    result = runner.invoke(main, ["source", "list"])
    assert result.exit_code == 0
    assert "baostock" in result.output


def test_source_doctor_ok_with_mock():
    from ck_data.__main__ import main

    with patch(
        "ck_data.sources.baostock.BaoStockSource.doctor",
        return_value=(True, "login ok"),
    ):
        runner = CliRunner()
        result = runner.invoke(main, ["source", "doctor", "--source", "baostock"])
    assert result.exit_code == 0
    assert "ok" in result.output.lower()


def test_source_doctor_unknown_source():
    from ck_data.__main__ import main

    runner = CliRunner()
    result = runner.invoke(main, ["source", "doctor", "--source", "missing"])
    assert result.exit_code != 0
