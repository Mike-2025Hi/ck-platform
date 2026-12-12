import numpy as np
import pandas as pd

from ck_data.cleaner import DataCleaner


def make_raw_df():
    return pd.DataFrame([
        {"symbol": "600519.SH", "date": "2024-01-02", "open": 100, "high": 102,
         "low": 99, "close": 101, "volume": 1000000, "amount": 1e8},
        {"symbol": "600519.SH", "date": "2024-01-03", "open": 101, "high": 111,
         "low": 100, "close": 110, "volume": 2000000, "amount": 2e8},
        {"symbol": "600519.SH", "date": "2024-01-04", "open": 110, "high": 112,
         "low": 109, "close": 111, "volume": 1500000, "amount": 1.5e8},
    ])


def test_ohlc_logic_corrupt():
    cleaner = DataCleaner()
    df = make_raw_df()
    df.loc[1, "high"] = 95
    result = cleaner.process(df)
    assert result.iloc[1]["_is_corrupt"]


def test_price_zero_corrupt():
    cleaner = DataCleaner()
    df = make_raw_df()
    df.loc[0, "close"] = 0
    result = cleaner.process(df)
    assert result.iloc[0]["_is_corrupt"]


def test_nan_ohlcv_corrupt():
    cleaner = DataCleaner()
    df = make_raw_df()
    df.loc[1, "close"] = np.nan
    result = cleaner.process(df)
    assert result.iloc[1]["_is_corrupt"]


def test_limit_up_detection():
    cleaner = DataCleaner()
    df = pd.DataFrame([
        {"symbol": "600519.SH", "date": "2024-01-02", "open": 100, "high": 100,
         "low": 100, "close": 100, "volume": 1000000, "amount": 1e8},
        {"symbol": "600519.SH", "date": "2024-01-03", "open": 110, "high": 110,
         "low": 110, "close": 110, "volume": 1000000, "amount": 1e8},
    ])
    result = cleaner.process(df)
    assert result.iloc[1]["_limit_status"] == "limit_up"


def test_st_limit_up_uses_five_pct():
    cleaner = DataCleaner()
    df = pd.DataFrame([
        {"symbol": "600519.SH", "date": "2024-01-02", "open": 100, "high": 100,
         "low": 100, "close": 100, "volume": 1000000, "amount": 1e8, "name": "ST测试"},
        {"symbol": "600519.SH", "date": "2024-01-03", "open": 105, "high": 105,
         "low": 105, "close": 105, "volume": 1000000, "amount": 1e8, "name": "ST测试"},
    ])
    result = cleaner.process(df)
    assert result.iloc[1]["_is_st"]
    assert result.iloc[1]["_limit_status"] == "limit_up"


def test_st_marking_from_name():
    cleaner = DataCleaner()
    df = make_raw_df()
    df["name"] = "ST茅台"
    result = cleaner.process(df)
    assert result["_is_st"].all()


def test_quality_score_perfect():
    cleaner = DataCleaner()
    df = make_raw_df()
    result = cleaner.process(df)
    assert result["_quality_score"].iloc[-1] == 100.0


def test_low_liquidity():
    cleaner = DataCleaner()
    df = make_raw_df()
    df.loc[0, "amount"] = 100000
    result = cleaner.process(df)
    assert result.iloc[0]["_limit_status"] == "low_liquidity"


def test_cleaner_adds_all_columns():
    cleaner = DataCleaner()
    df = make_raw_df()
    result = cleaner.process(df)
    for col in [
        "_is_corrupt",
        "_is_suspicious",
        "_is_st",
        "_clean_price",
        "_limit_status",
        "_quality_score",
    ]:
        assert col in result.columns


def test_volume_zero_not_suspended_is_corrupt():
    cleaner = DataCleaner()
    df = make_raw_df()
    df.loc[1, "volume"] = 0
    result = cleaner.process(df)
    assert result.iloc[1]["_is_corrupt"]


def test_build_quality_snapshot():
    cleaner = DataCleaner()
    df = make_raw_df()
    result = cleaner.process(df)
    snap = cleaner.build_quality_snapshot(result)
    assert len(snap) == 1
    assert snap.iloc[0]["symbol"] == "600519.SH"
    assert snap.iloc[0]["quality_score"] == 100.0


def test_different_boards():
    cleaner = DataCleaner()
    df = pd.DataFrame([
        {"symbol": "688001.SH", "date": "2024-01-02", "open": 100, "high": 100,
         "low": 100, "close": 100, "volume": 1000000, "amount": 1e8},
        {"symbol": "688001.SH", "date": "2024-01-03", "open": 120, "high": 120,
         "low": 120, "close": 120, "volume": 1000000, "amount": 1e8},
    ])
    result = cleaner.process(df)
    assert result.iloc[1]["_limit_status"] == "limit_up"


def test_limit_down_detection():
    cleaner = DataCleaner()
    df = pd.DataFrame([
        {"symbol": "600519.SH", "date": "2024-01-02", "open": 100, "high": 100,
         "low": 100, "close": 100, "volume": 1000000, "amount": 1e8},
        {"symbol": "600519.SH", "date": "2024-01-03", "open": 90, "high": 90,
         "low": 90, "close": 90, "volume": 1000000, "amount": 1e8},
    ])
    result = cleaner.process(df)
    assert result.iloc[1]["_limit_status"] == "limit_down"


def test_consecutive_limit_up_suspicious():
    cleaner = DataCleaner()
    df = pd.DataFrame([
        {"symbol": "600519.SH", "date": "2024-01-02", "open": 100, "high": 100,
         "low": 100, "close": 100, "volume": 1000000, "amount": 1e8},
        {"symbol": "600519.SH", "date": "2024-01-03", "open": 110, "high": 110,
         "low": 110, "close": 110, "volume": 1000000, "amount": 1e8},
        {"symbol": "600519.SH", "date": "2024-01-04", "open": 121, "high": 121,
         "low": 121, "close": 121, "volume": 1000000, "amount": 1e8},
    ])
    result = cleaner.process(df)
    assert result.iloc[2]["_limit_status"] == "limit_up"
    assert result.iloc[2]["_is_suspicious"]


def test_repair_corrupt_with_prev_day():
    cleaner = DataCleaner()
    df = pd.DataFrame([
        {"symbol": "600519.SH", "date": "2024-01-02", "open": 100, "high": 102,
         "low": 99, "close": 101, "volume": 1000000, "amount": 1e8},
        {"symbol": "600519.SH", "date": "2024-01-03", "open": 0, "high": 0,
         "low": 0, "close": 0, "volume": 1000000, "amount": 1e8},
    ])
    result = cleaner.process(df)
    assert result.iloc[1]["_is_corrupt"]
    assert result.iloc[1]["_clean_price"] == 101.0
    assert result.iloc[1]["close"] == 101.0


def test_multiple_symbols_independent():
    cleaner = DataCleaner()
    df = pd.DataFrame([
        {"symbol": "600519.SH", "date": "2024-01-02", "open": 100, "high": 102,
         "low": 99, "close": 101, "volume": 1000000, "amount": 1e8},
        {"symbol": "600519.SH", "date": "2024-01-03", "open": 0, "high": 0,
         "low": 0, "close": 0, "volume": 1000000, "amount": 1e8},
        {"symbol": "000001.SZ", "date": "2024-01-02", "open": 50, "high": 51,
         "low": 49, "close": 50, "volume": 1000000, "amount": 1e8},
        {"symbol": "000001.SZ", "date": "2024-01-03", "open": 51, "high": 52,
         "low": 50, "close": 51, "volume": 1000000, "amount": 1e8},
    ])
    result = cleaner.process(df)
    rows_000001 = result[result["symbol"] == "000001.SZ"]
    assert not rows_000001["_is_corrupt"].any()
    row_bad = result[(result["symbol"] == "600519.SH") & (result["date"] == "2024-01-03")]
    assert row_bad.iloc[0]["_is_corrupt"]


def test_adj_factor_nan_treated_as_one():
    cleaner = DataCleaner()
    df = make_raw_df()
    df["adj_factor"] = np.nan
    result = cleaner.process(df)
    expected = make_raw_df()["close"].astype(float)
    assert result["close"].notna().all()
    assert (result["close"] == expected).all()


def test_normal_data_no_false_positives():
    cleaner = DataCleaner()
    df = make_raw_df()
    result = cleaner.process(df)
    assert not result["_is_corrupt"].any()
    assert not result["_is_suspicious"].any()
    assert (result["_limit_status"] == "normal").all()


def test_yizi_limit_up():
    cleaner = DataCleaner()
    df = pd.DataFrame([
        {"symbol": "600519.SH", "date": "2024-01-02", "open": 100, "high": 100,
         "low": 100, "close": 100, "volume": 1000000, "amount": 1e8},
        {"symbol": "600519.SH", "date": "2024-01-03", "open": 110, "high": 110,
         "low": 110, "close": 110, "volume": 0, "amount": 0},
    ])
    result = cleaner.process(df)
    assert result.iloc[1]["_is_corrupt"]
