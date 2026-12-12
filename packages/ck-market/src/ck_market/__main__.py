"""ck-market CLI."""
from __future__ import annotations

import click

from ck_market.feed import run_feed
from ck_market.quotes import merge_refresh_quotes
from ck_market.tracked import resolve_tracked_symbols
from ck_market.watchlist import add_symbol, list_symbols, remove_symbol


@click.group()
def main() -> None:
    """Intraday market quotes feed."""


@main.command("feed")
@click.option("--once", is_flag=True, help="Fetch once and exit")
def feed(once: bool) -> None:
    raise SystemExit(run_feed(once=once))


@main.command("refresh")
@click.argument("symbols", nargs=-1)
@click.option("--tracked", is_flag=True, help="Refresh tracked universe (watchlists + rankings)")
def refresh(symbols: tuple[str, ...], tracked: bool) -> None:
    if tracked:
        syms = resolve_tracked_symbols()
    else:
        syms = list(symbols) or ["600519.SH", "000001.SZ"]
    path = merge_refresh_quotes(syms)
    click.echo(str(path))


@main.group("watchlist")
def watchlist() -> None:
    """Manage runtime user watchlist."""


@watchlist.command("add")
@click.argument("symbol")
def watchlist_add(symbol: str) -> None:
    add_symbol(symbol)
    click.echo(f"added {symbol}")


@watchlist.command("remove")
@click.argument("symbol")
def watchlist_remove(symbol: str) -> None:
    remove_symbol(symbol)
    click.echo(f"removed {symbol}")


@watchlist.command("list")
def watchlist_list() -> None:
    for sym in list_symbols():
        click.echo(sym)


if __name__ == "__main__":
    main()
