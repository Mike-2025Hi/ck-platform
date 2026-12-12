#!/usr/bin/env python3
"""Subprocess worker: fetch a batch of Baostock daily data."""
from __future__ import annotations

import argparse
import json
import signal
import sys
import time as _time

FIELD_LIST = (
    "date,open,high,low,close,preclose,volume,amount,turn,tradestatus,"
    "pctChg,peTTM,pbMRQ,psTTM"
)

QUERY_DELAY = 1.0
SYMBOL_TIMEOUT = 45


class QueryTimeout(Exception):
    pass


def _alarm_handler(signum, frame):
    raise QueryTimeout("单只查询超时")


signal.signal(signal.SIGALRM, _alarm_handler)


def _to_bs_code(symbol: str) -> str:
    parts = symbol.split(".")
    return f"{parts[1].lower()}.{parts[0]}"


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--symbols", required=True)
    parser.add_argument("--start-date", required=True)
    parser.add_argument("--end-date", required=True)
    parser.add_argument("--output", required=True)
    args = parser.parse_args()

    symbols = [s.strip() for s in args.symbols.split(",") if s.strip()]
    import baostock as bs

    signal.alarm(SYMBOL_TIMEOUT)
    try:
        lg = bs.login()
    finally:
        signal.alarm(0)

    if lg.error_code != "0":
        with open(args.output, "w", encoding="utf-8") as f:
            json.dump({"_login_error": lg.error_msg}, f, ensure_ascii=False)
        sys.exit(1)

    results: dict[str, dict] = {}
    connection_broken = False

    for sym in symbols:
        if connection_broken:
            results[sym] = {"error": "skipped: connection broken earlier in batch"}
            continue

        signal.alarm(SYMBOL_TIMEOUT)
        try:
            bs_code = _to_bs_code(sym)
            rs = bs.query_history_k_data_plus(
                code=bs_code,
                fields=FIELD_LIST,
                start_date=args.start_date,
                end_date=args.end_date,
                frequency="d",
                adjustflag="2",
            )
            if rs.error_code != "0":
                results[sym] = {"error": rs.error_msg}
                if "网络" in rs.error_msg:
                    connection_broken = True
                continue

            adj_rows: list[list[str]] = []
            while rs.next():
                adj_rows.append(rs.get_row_data())
            if not adj_rows:
                continue

            try:
                rs2 = bs.query_history_k_data_plus(
                    code=bs_code,
                    fields="date,close",
                    start_date=args.start_date,
                    end_date=args.end_date,
                    frequency="d",
                    adjustflag="3",
                )
                if rs2.error_code == "0":
                    unadj_rows: list[list[str]] = []
                    while rs2.next():
                        unadj_rows.append(rs2.get_row_data())
                    if unadj_rows:
                        unadj_map = {
                            row[0]: float(row[1]) if row[1] else 0.0 for row in unadj_rows
                        }
                        adj_rows = [
                            row + [
                                str(
                                    (unadj_map.get(row[0], 0.0) / float(row[4]))
                                    if row[4] and unadj_map.get(row[0], 0.0) > 0
                                    else 1.0
                                )
                            ]
                            for row in adj_rows
                        ]
                    else:
                        adj_rows = [row + ["1.0"] for row in adj_rows]
                else:
                    adj_rows = [row + ["1.0"] for row in adj_rows]
            except Exception:
                adj_rows = [row + ["1.0"] for row in adj_rows]

            results[sym] = {"data": adj_rows}
            _time.sleep(QUERY_DELAY)
        except QueryTimeout:
            results[sym] = {"error": f"超时 ({SYMBOL_TIMEOUT}s)"}
            connection_broken = True
        except Exception as exc:
            results[sym] = {"error": str(exc)}
            if "网络" in str(exc) or "Broken" in str(exc) or "Connection" in str(exc):
                connection_broken = True
        finally:
            signal.alarm(0)

    bs.logout()
    with open(args.output, "w", encoding="utf-8") as f:
        json.dump(results, f, ensure_ascii=False)


if __name__ == "__main__":
    main()
