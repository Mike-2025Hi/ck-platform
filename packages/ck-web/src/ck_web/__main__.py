"""ck-web CLI."""
from __future__ import annotations

import click
import uvicorn


@click.command()
@click.option("--host", default="127.0.0.1")
@click.option("--port", default=8787, type=int)
def main(host: str, port: int) -> None:
    uvicorn.run("ck_web.app:app", host=host, port=port, reload=False)


if __name__ == "__main__":
    main()
