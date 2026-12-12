"""Tencent quote provider (port of quant_engine sim_trading.data core)."""
from __future__ import annotations

import time
from dataclasses import asdict, dataclass

import requests
from loguru import logger

TENCENT_BATCH_SIZE = 50
_TENCENT_REQ_GAP = 0.02


@dataclass
class Quote:
    symbol: str
    name: str = ""
    price: float = 0.0
    prev_close: float = 0.0
    open: float = 0.0
    high: float = 0.0
    low: float = 0.0
    volume: float = 0.0
    amount: float = 0.0
    change_pct: float = 0.0
    bid1: float = 0.0
    ask1: float = 0.0
    bid1_vol: int = 0
    ask1_vol: int = 0
    update_time: str = ""

    def to_dict(self) -> dict:
        return asdict(self)


def to_tencent_code(symbol: str) -> str:
    if "." in symbol:
        code, exchange = symbol.split(".", 1)
        return f"{exchange.lower()}{code}"
    return f"{'sh' if symbol.startswith(('5', '6', '9')) else 'sz'}{symbol}"


def from_tencent_code(tc: str) -> str:
    exchange = tc[:2].upper()
    code = tc[2:]
    return f"{code}.{exchange}"


def _parse_tencent_line(line: str) -> Quote | None:
    if not line.strip() or "~" not in line:
        return None
    parts = line.split("~")
    if len(parts) < 40:
        return None
    try:
        code = parts[2]
        # The response identifier disambiguates Shanghai indices and Shenzhen stocks.
        tc_code = line.partition("=")[0].strip().removeprefix("v_").lower()
        if tc_code[:2] not in {"sh", "sz", "bj"} or tc_code[2:] != code:
            return None
        symbol = from_tencent_code(tc_code)
        return Quote(
            symbol=symbol,
            name=parts[1],
            price=float(parts[3] or 0),
            prev_close=float(parts[4] or 0),
            open=float(parts[5] or 0),
            volume=float(parts[6] or 0),
            bid1=float(parts[9] or 0),
            bid1_vol=int(float(parts[10] or 0)),
            ask1=float(parts[19] or 0),
            ask1_vol=int(float(parts[20] or 0)),
            change_pct=float(parts[32] or 0),
            high=float(parts[33] or 0),
            low=float(parts[34] or 0),
            amount=float(parts[37] or 0),
            update_time=parts[30],
        )
    except (ValueError, IndexError) as exc:
        logger.debug(f"tencent parse failed: {exc}")
        return None


def fetch_quotes(symbols: list[str]) -> dict[str, Quote]:
    if not symbols:
        return {}
    tc_codes = [to_tencent_code(sym) for sym in symbols]
    results: dict[str, Quote] = {}
    for i in range(0, len(tc_codes), TENCENT_BATCH_SIZE):
        batch = tc_codes[i : i + TENCENT_BATCH_SIZE]
        url = "https://qt.gtimg.cn/q=" + ",".join(batch)
        try:
            response = requests.get(url, headers={"User-Agent": "Mozilla/5.0"}, timeout=10)
            response.encoding = "gbk"
            for line in response.text.strip().split("\n"):
                quote = _parse_tencent_line(line)
                if quote and quote.price > 0:
                    results[quote.symbol] = quote
        except requests.RequestException as exc:
            logger.warning(f"tencent request failed: {exc}")
        if i + TENCENT_BATCH_SIZE < len(tc_codes):
            time.sleep(_TENCENT_REQ_GAP)
    return results
