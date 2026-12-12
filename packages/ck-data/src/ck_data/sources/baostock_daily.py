"""In-process Baostock daily fetch — login/logout per batch, per-symbol warehouse save."""
from __future__ import annotations

import os
import signal
import time
from collections.abc import Callable
from datetime import datetime, timezone
from typing import TYPE_CHECKING

import pandas as pd
from loguru import logger

from ck_data.trading_calendar import trading_day_range

if TYPE_CHECKING:
    from ck_data.warehouse import Warehouse

FIELD_LIST = (
    "date,open,high,low,close,preclose,volume,amount,turn,tradestatus,"
    "pctChg,peTTM,pbMRQ,psTTM"
)

BATCH_SIZE = 80
MAX_RETRY = 3
SLEEP_BETWEEN_BATCH = 2
QUERY_DELAY = 0.2
SYMBOL_TIMEOUT = 45
STALL_TIMEOUT = 60

HeartbeatFn = Callable[[str, int, int], None]


class QueryTimeout(Exception):
    pass


def _alarm_handler(_signum, _frame):
    raise QueryTimeout(f"单只查询超时 ({SYMBOL_TIMEOUT}s)")


if hasattr(signal, "SIGALRM"):
    signal.signal(signal.SIGALRM, _alarm_handler)


def _to_bs_code(symbol: str) -> str:
    code, exchange = symbol.split(".")
    return f"{exchange.lower()}.{code}"


def parse_daily_row(sym: str, row_data: list[str]) -> dict | None:
    if len(row_data) < 5:
        return None
    return {
        "symbol": sym,
        "date": row_data[0],
        "open": float(row_data[1]) if row_data[1] else 0,
        "high": float(row_data[2]) if row_data[2] else 0,
        "low": float(row_data[3]) if row_data[3] else 0,
        "close": float(row_data[4]) if row_data[4] else 0,
        "preclose": float(row_data[5]) if len(row_data) > 5 and row_data[5] else 0,
        "volume": float(row_data[6]) if len(row_data) > 6 and row_data[6] else 0,
        "amount": float(row_data[7]) if len(row_data) > 7 and row_data[7] else 0,
        "turnover": float(row_data[8]) if len(row_data) > 8 and row_data[8] else 0,
        "trade_status": int(float(row_data[9])) if len(row_data) > 9 and row_data[9] else 0,
        "pct_chg": float(row_data[10]) if len(row_data) > 10 and row_data[10] else 0,
        "pe_ttm": float(row_data[11]) if len(row_data) > 11 and row_data[11] else 0,
        "pb_mrq": float(row_data[12]) if len(row_data) > 12 and row_data[12] else 0,
        "ps_ttm": float(row_data[13]) if len(row_data) > 13 and row_data[13] else 0,
        "adj_factor": float(row_data[14]) if len(row_data) > 14 and row_data[14] else 1.0,
    }


def is_permanent_fail(exc: Exception, symbol: str = "") -> bool:
    msg = str(exc)
    if "incomplete days" in msg or "parsed 0 rows" in msg:
        return True
    if "returned 0 rows" in msg and symbol:
        code, exchange = symbol.split(".")
        # Baostock has no k-line for SH index codes (000xxx.SH).
        return exchange == "SH" and code.startswith("000") and len(code) == 6
    return False


def is_session_error(exc: Exception) -> bool:
    msg = str(exc)
    return "10001001" in msg or "未登录" in msg


def _ensure_login(bs) -> None:
    lg = bs.login()
    if lg.error_code != "0":
        raise RuntimeError(f"login failed: {lg.error_code} {lg.error_msg}")


def _relogin(bs) -> None:
    try:
        bs.logout()
    except Exception:
        pass
    time.sleep(1)
    _ensure_login(bs)


def fetch_one_symbol(bs, symbol: str, start_date: str, end_date: str) -> list[dict]:
    """Fetch one symbol; raise on API error or 0 rows."""
    if hasattr(signal, "SIGALRM"):
        signal.alarm(SYMBOL_TIMEOUT)
    try:
        bs_code = _to_bs_code(symbol)
        rs = bs.query_history_k_data_plus(
            code=bs_code,
            fields=FIELD_LIST,
            start_date=start_date,
            end_date=end_date,
            frequency="d",
            adjustflag="2",
        )
        if rs.error_code != "0":
            raise RuntimeError(f"{symbol} baostock error: {rs.error_code} {rs.error_msg}")

        adj_rows: list[list[str]] = []
        while rs.next():
            adj_rows.append(rs.get_row_data())
        if not adj_rows:
            raise RuntimeError(f"{symbol} returned 0 rows")

        try:
            rs2 = bs.query_history_k_data_plus(
                code=bs_code,
                fields="date,close",
                start_date=start_date,
                end_date=end_date,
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
                        row
                        + [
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

        rows: list[dict] = []
        for row_data in adj_rows:
            parsed = parse_daily_row(symbol, row_data)
            if parsed is not None:
                rows.append(parsed)
        if not rows:
            raise RuntimeError(f"{symbol} parsed 0 rows")
        return rows
    finally:
        if hasattr(signal, "SIGALRM"):
            signal.alarm(0)


def _pending_count(state: dict) -> int:
    done = set(state.get("done", []))
    skipped = {s for s in state.get("failed", {}) if s not in done}
    total = int(state.get("total") or 0)
    return max(total - len(done) - len(skipped), 0)


def _touch(
    state: dict,
    *,
    symbol: str,
    on_heartbeat: HeartbeatFn | None,
) -> None:
    if on_heartbeat is not None:
        on_heartbeat(symbol, len(state.get("done", [])), _pending_count(state))


def fetch_symbol_batch(
    batch: list[str],
    start_date: str,
    end_date: str,
    *,
    warehouse: Warehouse | None,
    state: dict,
    expected_days: int,
    on_heartbeat: HeartbeatFn | None = None,
    frames: list[pd.DataFrame] | None = None,
) -> tuple[list[str], list[str]]:
    """Login, fetch batch, save each symbol immediately. Returns (ok, failed)."""
    import baostock as bs

    ok: list[str] = []
    failed: list[str] = []
    last_activity_at = time.monotonic()
    done_set = set(state.get("done", []))

    range_mode = expected_days > 1 and os.getenv("CK_BAOSTOCK_RANGE") == "1"
    buffered: list[pd.DataFrame] = []
    _ensure_login(bs)

    try:
        for sym in batch:
            if sym in done_set:
                ok.append(sym)
                continue

            if time.monotonic() - last_activity_at > STALL_TIMEOUT:
                raise RuntimeError(
                    f"stall: no activity for {STALL_TIMEOUT}s "
                    f"(last ok={state.get('last_symbol')})"
                )

            relogin_attempts = 0
            while True:
                try:
                    rows = fetch_one_symbol(bs, sym, start_date, end_date)
                    df = pd.DataFrame(rows)
                    df["date"] = pd.to_datetime(df["date"])
                    if range_mode:
                        # Keep valid rows from recent listings, but flag gaps below.
                        if warehouse is not None:
                            buffered.append(df)
                        elif frames is not None:
                            frames.append(df)
                    if df["date"].nunique() < expected_days:
                        raise RuntimeError(
                            f"{sym} incomplete days: {df['date'].nunique()}/{expected_days}"
                        )

                    if not range_mode:
                        if warehouse is not None:
                            warehouse.save_daily(df)
                        elif frames is not None:
                            frames.append(df)

                    done_set.add(sym)
                    state["done"] = sorted(done_set)
                    state.get("failed", {}).pop(sym, None)
                    state["pending_count"] = _pending_count(state)
                    state["last_success_at"] = datetime.now(timezone.utc).isoformat()
                    state["last_symbol"] = sym
                    _touch(state, symbol=sym, on_heartbeat=on_heartbeat)
                    last_activity_at = time.monotonic()
                    ok.append(sym)
                    logger.debug(f"baostock ok {sym} {len(rows)} rows")
                    time.sleep(QUERY_DELAY)
                    break
                except QueryTimeout as exc:
                    logger.warning(f"baostock {sym}: {exc}")
                    failed.append(sym)
                    _touch(state, symbol=sym, on_heartbeat=on_heartbeat)
                    last_activity_at = time.monotonic()
                    break
                except Exception as exc:
                    if is_session_error(exc) and relogin_attempts < 2:
                        relogin_attempts += 1
                        logger.warning(
                            f"baostock session lost at {sym}, re-login ({relogin_attempts})"
                        )
                        _relogin(bs)
                        continue
                    logger.warning(f"baostock {sym}: {exc}")
                    failed.append(sym)
                    if is_permanent_fail(exc, sym):
                        state.setdefault("failed", {})[sym] = str(exc)
                    _touch(state, symbol=sym, on_heartbeat=on_heartbeat)
                    last_activity_at = time.monotonic()
                    break
    finally:
        try:
            bs.logout()
        except Exception:
            pass

    if buffered and warehouse is not None:
        warehouse.save_daily(pd.concat(buffered, ignore_index=True))
    return ok, failed


def _fetch_range(
    symbols: list[str],
    start_date: str,
    end_date: str,
    *,
    warehouse: Warehouse | None,
    batch_size: int,
    max_retries: int,
    state: dict,
    on_heartbeat: HeartbeatFn | None,
    frames: list[pd.DataFrame] | None,
) -> None:
    """Fetch one date window; mutates state."""
    expected_days = len(trading_day_range(start_date, end_date))
    if expected_days == 0:
        return

    done_wh: set[str] = set()
    if warehouse is not None:
        done_wh = warehouse.get_symbols_complete_for_range(symbols, start_date, end_date)
        if done_wh:
            logger.info(
                f"仓库已有完整区间数据 {len(done_wh)} 只 "
                f"({start_date}..{end_date})，跳过"
            )

    done = done_wh | set(state.get("done", []))
    skipped = set(state.get("failed", {}))
    pending = [s for s in symbols if s not in done and s not in skipped]
    state["done"] = sorted(done)
    state["pending_count"] = len(pending)
    state["total"] = len(symbols)

    if not pending:
        return

    n_days = expected_days
    logger.info(
        f"baostock 待拉取 {len(pending)}/{len(symbols)} 只 "
        f"(batch={batch_size}, days={n_days}, range={start_date}..{end_date})"
    )

    permanently_failed: list[str] = []

    for i in range(0, len(pending), batch_size):
        batch = pending[i : i + batch_size]
        batch_num = i // batch_size + 1
        total_batches = (len(pending) + batch_size - 1) // batch_size

        for attempt in range(1, max_retries + 1):
            try:
                logger.info(
                    f"baostock batch {batch_num}/{total_batches} "
                    f"{batch[0]}..{batch[-1]} attempt={attempt}"
                )
                _ok, failed = fetch_symbol_batch(
                    batch,
                    start_date,
                    end_date,
                    warehouse=warehouse,
                    state=state,
                    expected_days=expected_days,
                    on_heartbeat=on_heartbeat,
                    frames=frames,
                )
                retryable = [s for s in failed if s not in state.get("failed", {})]
                if retryable:
                    raise RuntimeError(
                        f"batch partial fail: {len(retryable)} symbols "
                        f"({len(failed) - len(retryable)} permanent skip)"
                    )
                logger.info(
                    f"baostock batch {batch_num}/{total_batches} ok "
                    f"saved={len(state['done'])}/{len(symbols)}"
                )
                break
            except Exception as exc:
                logger.warning(
                    f"baostock batch {batch_num}/{total_batches} "
                    f"attempt {attempt}: {exc}"
                )
                try:
                    import baostock as bs

                    bs.logout()
                except Exception:
                    pass
                time.sleep(5 * attempt)
        else:
            permanently_failed.extend(batch)
            for sym in batch:
                if sym not in state.get("failed", {}):
                    state.setdefault("failed", {})[sym] = "max retries"
            logger.warning(f"baostock batch {batch_num}/{total_batches} failed: {batch}")

        time.sleep(SLEEP_BETWEEN_BATCH)

    if permanently_failed:
        logger.warning(f"baostock 最终失败 {len(permanently_failed)} 只 ({start_date}..{end_date})")


def run_daily_fetch(
    symbols: list[str],
    start_date: str,
    end_date: str,
    *,
    warehouse: Warehouse | None = None,
    batch_size: int = BATCH_SIZE,
    max_retries: int = MAX_RETRY,
    progress_state: dict | None = None,
    on_heartbeat: HeartbeatFn | None = None,
) -> pd.DataFrame:
    """Fetch daily bars for symbols; save per symbol when warehouse is set."""
    days = trading_day_range(start_date, end_date)
    if len(days) == 0:
        return pd.DataFrame()

    state = progress_state if progress_state is not None else {"done": [], "failed": {}}
    state.setdefault("done", [])
    state.setdefault("failed", {})
    state["total"] = len(symbols)

    frames: list[pd.DataFrame] = [] if warehouse is None else None

    if len(days) == 1 or os.getenv("CK_BAOSTOCK_RANGE") == "1":
        _fetch_range(
            symbols,
            days[0].strftime("%Y-%m-%d"),
            days[-1].strftime("%Y-%m-%d"),
            warehouse=warehouse,
            batch_size=batch_size,
            max_retries=max_retries,
            state=state,
            on_heartbeat=on_heartbeat,
            frames=frames,
        )
    else:
        logger.info(
            f"baostock multi-day fetch: {len(days)} trading days "
            f"{start_date}..{end_date} (day-by-day)"
        )
        permanent_skip = set(state.get("permanent_skip", []))
        for day in days:
            day_str = day.strftime("%Y-%m-%d")
            day_state = {
                "done": [],
                "failed": {s: state["failed"][s] for s in permanent_skip if s in state.get("failed", {})},
                "total": len(symbols),
            }
            _fetch_range(
                symbols,
                day_str,
                day_str,
                warehouse=warehouse,
                batch_size=batch_size,
                max_retries=max_retries,
                state=day_state,
                on_heartbeat=on_heartbeat,
                frames=frames,
            )
            permanent_skip.update(
                s for s, err in day_state.get("failed", {}).items()
                if is_permanent_fail(RuntimeError(err), s)
            )
            state["permanent_skip"] = sorted(permanent_skip)
            if warehouse is not None:
                state["done"] = sorted(
                    warehouse.get_symbols_complete_for_range(symbols, start_date, end_date)
                )
            else:
                state["done"] = sorted(set(state.get("done", [])) | set(day_state.get("done", [])))
            state["failed"] = {
                s: state["failed"][s]
                for s in permanent_skip
                if s in state.get("failed", {})
            }
            for s in permanent_skip:
                if s in day_state.get("failed", {}):
                    state["failed"][s] = day_state["failed"][s]
            state["pending_count"] = len(symbols) - len(state["done"]) - len(
                [s for s in state["failed"] if s not in state["done"]]
            )

    done_final = set(state["done"])
    skipped_final = set(state.get("failed", {}))
    remaining = [s for s in symbols if s not in done_final and s not in skipped_final]
    if remaining:
        logger.warning(f"baostock 未完成 {len(remaining)} 只 (skipped={len(skipped_final)})")

    if warehouse is not None:
        return warehouse.load_daily(symbols, start_date, end_date)
    if not frames:
        return pd.DataFrame()
    return pd.concat(frames, ignore_index=True).sort_values(["symbol", "date"])
