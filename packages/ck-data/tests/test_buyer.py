"""Tests for buyer flow data (R-27)."""
import pandas as pd

from ck_data.buyer import BuyerFlow


def test_ingest_buyer_flow_parquet(tmp_path):
    """Ingest buyer flow from Parquet."""
    df = pd.DataFrame({
        "symbol": ["000001.SZ", "000002.SZ"],
        "date": ["2024-01-02", "2024-01-02"],
        "big_buy_volume": [100000, 200000],
        "big_sell_volume": [50000, 150000],
        "big_net_flow": [50000, 50000],
    })
    source = tmp_path / "source.parquet"
    df.to_parquet(source)

    wh = tmp_path / "warehouse"
    result = BuyerFlow.ingest(source, wh)
    assert result["status"] == "ok"
    assert result["records_written"] == 2


def test_ingest_missing_fields(tmp_path):
    """Reject data with missing fields."""
    df = pd.DataFrame({"symbol": ["000001.SZ"], "date": ["2024-01-02"]})
    source = tmp_path / "bad.csv"
    df.to_csv(source, index=False)

    wh = tmp_path / "warehouse"
    result = BuyerFlow.ingest(source, wh)
    assert result["status"] == "error"
    assert len(result["missing_fields"]) >= 3


def test_load_buyer_flow(tmp_path):
    """Load buyer flow with date filter."""
    df = pd.DataFrame({
        "symbol": ["000001.SZ", "000002.SZ"],
        "date": ["2024-01-02", "2024-01-05"],
        "big_buy_volume": [100000, 200000],
        "big_sell_volume": [50000, 150000],
        "big_net_flow": [50000, 50000],
    })
    wh = tmp_path / "warehouse"
    wh.mkdir()
    df.to_parquet(wh / "buyer_flow.parquet")

    loaded = BuyerFlow.load(wh)
    assert len(loaded) == 2

    filtered = BuyerFlow.load(wh, start="2024-01-03")
    assert len(filtered) == 1


def test_top_net_inflow(tmp_path):
    """Top N by net inflow."""
    df = pd.DataFrame({
        "symbol": ["A", "A", "B", "B", "C"],
        "date": ["2024-01-01"] * 5,
        "big_buy_volume": [100] * 5,
        "big_sell_volume": [50] * 5,
        "big_net_flow": [50, 50, 100, 100, 10],
    })

    top = BuyerFlow.top_net_inflow(df, n=1)
    assert len(top) == 1
    assert top.iloc[0]["symbol"] == "B"
    assert top.iloc[0]["big_net_flow"] == 200


def test_empty_warehouse(tmp_path):
    """Load from empty warehouse returns empty DataFrame."""
    wh = tmp_path / "warehouse"
    wh.mkdir()
    df = BuyerFlow.load(wh)
    assert df.empty
