"""Buyer flow data ingestion (R-27)."""
import pandas as pd
from pathlib import Path

BUYER_FIELDS = ["symbol", "date", "big_buy_volume", "big_sell_volume", "big_net_flow"]


class BuyerFlow:
    """Buyer flow data (大单流向)."""

    @staticmethod
    def ingest(source_file: Path, warehouse_dir: Path) -> dict:
        """Ingest buyer flow data from CSV/Parquet to warehouse."""
        warehouse_dir.mkdir(parents=True, exist_ok=True)

        if source_file.suffix == ".parquet":
            df = pd.read_parquet(source_file)
        else:
            df = pd.read_csv(source_file)

        # Validate columns
        missing = set(BUYER_FIELDS) - set(df.columns)
        if missing:
            return {"status": "error", "missing_fields": list(missing)}

        out_path = warehouse_dir / "buyer_flow.parquet"
        if out_path.exists():
            existing = pd.read_parquet(out_path)
            df = pd.concat([existing, df], ignore_index=True).drop_duplicates(
                subset=["symbol", "date"], keep="last"
            )

        df.to_parquet(out_path, index=False)
        return {
            "status": "ok",
            "records_written": len(df),
            "path": str(out_path),
        }

    @staticmethod
    def load(
        warehouse_dir: Path, start: str | None = None, end: str | None = None
    ) -> pd.DataFrame:
        """Load buyer flow data, optionally filtered by date range."""
        path = warehouse_dir / "buyer_flow.parquet"
        if not path.exists():
            return pd.DataFrame(columns=BUYER_FIELDS)

        df = pd.read_parquet(path)
        if start:
            df = df[df["date"] >= start]
        if end:
            df = df[df["date"] <= end]
        return df

    @staticmethod
    def top_net_inflow(df: pd.DataFrame, n: int = 10) -> pd.DataFrame:
        """Return top N stocks by net big-order inflow."""
        if df.empty:
            return df
        return df.groupby("symbol")["big_net_flow"].sum().nlargest(n).reset_index()
